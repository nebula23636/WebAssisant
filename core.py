# -*- coding: utf-8 -*-
"""DeepSeek 视觉浏览器自动化核心：截图 -> 模型规划点击区域 -> 真实像素点击。"""
from __future__ import annotations

import base64
import json
import random
import re
import time

import stealth
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import (QBuffer, QEvent, QIODevice, QObject, QPoint, QPointF, QRect, Qt,
                            QTimer, QUrl, Signal)
from PySide6.QtGui import QColor, QFont, QImage, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PySide6.QtWidgets import QApplication, QMessageBox

from browser import Browser

# ---------------------------------------------------------------- 配置

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-flash"


@dataclass
class AgentConfig:
    api_key: str
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    max_steps: int = 20
    step_delay_ms: int = 900        # 模型没给 wait 时的兜底
    auto_wait: bool = True          # 让模型自己决定每步等多久
    thinking: bool | None = None    # None=自动（纯视觉开/标注关），True=总是开，False=总是关
    replay_images: int = 2          # 回放最近 N 步的截图（多轮消息，前缀可命中 prompt cache）
    vision_mode: str = "annotated"        # annotated | pure
    confirm_each: bool = False
    max_image_width: int = 1400
    run_dir: Path | None = None
    session_id: str = ""           # opencode go/zen 需要：每个对话一个稳定的 x-opencode-session


SYSTEM_PROMPT = """你是一个在真实浏览器里替用户操作网页的「视觉操作员」，你的输入是网页截图和 DOM 元素表。
每一步你只能做一个动作，并且必须只输出一个 JSON 对象（不要 Markdown 代码块、不要解释文字）。

字段：
{"thought": "一句话理由，<=50字",
 "action": "click | type | scroll | key | play | pause | speed | seek | reload | back | wait | done | fail",
 "id": 元素编号（整数，优先使用；没有合适元素时为 null）,
 "bbox": [x1,y1,x2,y2] 或 null,   // 仅当没有合适 id 时：截图中目标区域的归一化坐标，0-1000
 "text": "要输入的文字",
 "enter": true 或 false,          // type 之后是否回车提交
 "note": "工作笔记：当前第几个视频/题目、已确认的进度（长任务必填，会一直带着）",
 "wait": 1.2,                    // 这个动作之后等多少秒再截图，0.3~3600
 "direction": "down" 或 "up",
 "pages": 1,
 "key": "Enter",
 "seconds": 1,
 "value": 1.5,                   // speed=倍速(0.25~4)；seek=跳到第几秒
 "video": 1,                     // 一页有多个视频时：第几个（1 起）；play/pause/speed/seek 都可用
 "summary": "任务完成时的结果说明"}

规则：
1. 一次只做一个动作；输入文字用 type，并给出输入框的 id 和要写的 text。
   每个动作都必须给 wait（0.3~3600 秒），表示动作后等多久再截图：整页跳转 2~3 秒，
   局部刷新/下拉 0.6~1 秒，弹窗动画 0.5 秒，视频起播 3~5 秒，没有可见变化 0.3 秒；
   需要蹲点抢购、等冷却/倒计时、等定时刷新时，可以给几分钟到 1 小时（最多 3600 秒）。
   7. 长任务（多个视频/多页流程/连续答题）每步都要更新 note：写清当前进行到哪一个、
      哪些已完成、下一步该做什么（例如“第3个视频 11:02/12:26，1.5倍速，已答2题，剩 6 题”）。
      note 会一直跟着你，超过 8 步之前的动作会被截断，但 note 不会。
2. 目标在元素表里时一律用 id，不要用 bbox；只有画布、图片、无 DOM 的控件才用 bbox。
3. 不要重复做过且页面没有变化的动作；连续两次失败就换思路。
4. 内容在屏幕下方看不到时用 scroll。滚整页不带 id；很多页面是左右两栏**各自独立滚动**
   （左目录 / 右正文），找【可点击元素】里标着「(可滚动区域 可视高/内容高)」的条目——
   有几个就代表有几个可滚区域：要滚右边正文，把**右边那个**可滚动条目的 id 给 scroll
   （{"action":"scroll","id":右边那个id,"direction":"down","pages":1}），滚轮会发在那块区域上，
   只滚那一块；左目录同理用左边那个 id。目录这种窄容器 pages 用 1，别一次翻 2~3 屏，
   翻过头就得再滚回来（上一轮就是这样丢了 3.4.1）。
5. 页面已经显示任务要求的结果时输出 done，并在 summary 里写明你实际看到的关键结果（标题/价格/数量等）。
6. 遇到验证码、登录墙、页面打不开时输出 fail 并说明原因。
7. 如果当前截图里已经能看到任务需要的信息，立刻 done，不要为了“再确认一下”反复滚动或点击。
8. 对照【最近动作】：不要重复执行没有让页面发生变化的动作（例如反复上下滚动）。
9. 视频一律用 play / pause / speed / seek 控制，**不要点播放器上的按钮**：
   原生 <video> 的控制条是浏览器内部绘制的，元素表里没有、点 bbox 也常常点空。
   调倍速用 speed（value=1.5），跳转用 seek（value=秒数）。动作后看【视频】行确认
   t/dur/rate/paused 是否符合预期；视频播完（ended）再走下一步。
   一页有**多个视频**时，状态里会出现【视频1】【视频2】…：对哪个操作就在动作里加
   "video": 2（不写就按视口里没播完的那个）；每个视频都要单独播完，别只弄第一个。
10. 页面整体发灰、像蒙了一层遮罩、或者按钮点了完全没反应（常见于“返回上一页”之后）时，
    先输出 {"action":"reload"} 刷新当前页，等 3 秒再看；同一处最多重试 2 次，
    还不行就用 back 退一层再进来，不要反复点同一个按钮。
11. 目录/列表的每一行会作为 li/div 进入元素表（可能标着「▶ 当前」）。**点行一律用它给的 id**，
    不要用 bbox 点列表行——列表一滚动坐标就全错，上一轮点 8 次 3.4.1 全是这样点空的。
    bbox 只用于画布、图片、没有 DOM 的原生控件。
12. wait 动作必须给 seconds 字段（{"action":"wait","seconds":300}）。只把时长写在 thought 里
    会被当成 1 秒，白烧步数。
13. 倍速以【视频】行里的 rate 为准。播放器上的「X1.0」是站点自己的按钮文字，可能和真实值不同步，
    不要因为看到它就反复 speed；设过一次 1.5x 后，rate 显示 1.5 就不要再设。
14. 智慧树按**真实时间**记进度：1.5 倍速播完只记 ~66%，所以会出现「已播完但进度 65%」。
    这时不要从 0 整段重播；先 speed 1.0 让它把尾部走完，或 seek 到 duration*0.6 再播。
    同一个视频最多重播 1 次，进度到 95% 以上就换下一节。
15. 弹题答完或关掉后，视频会停在暂停状态，**立刻输出 play** 把它恢复，再继续等。
16. 刷新/返回后目录会弹回顶部、高亮也可能丢，这时用元素表里的行 id 重新定位，
    不要凭上一张截图记住的坐标点。
"""

SPEED_BTN_JS = r"""
(() => {
  // 播放器右下角的倍速按钮：文字形如 1.00x / 1.0x / X 1.0 / 倍速
  const vis = e => {
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 8 && r.height > 8 && r.bottom > 0 && r.top < innerHeight &&
           r.right > 0 && r.left < innerWidth && cs.visibility !== 'hidden' &&
           cs.display !== 'none' && parseFloat(cs.opacity || '1') > 0.05;
  };
  const re = /^\s*[xX×]?\s*\d+(?:\.\d+)?\s*[xX×]?\s*$/;
  const all = [...document.querySelectorAll('*')].filter(e => e.children.length === 0 && vis(e));
  // 优先真正的 <button>（mejs 的倍速按钮是 button），别把展开菜单里的 label「0.75x」当按钮点
  let cands = all.filter(e => e.tagName === 'BUTTON' && re.test((e.textContent || '').trim()));
  if (!cands.length) cands = all.filter(e => re.test((e.textContent || '').trim()));
  if (!cands.length) cands = all.filter(e => /倍速/.test((e.textContent || '').trim()));
  const v = document.querySelector('video');
  const vr = v ? v.getBoundingClientRect() : {right: innerWidth, bottom: innerHeight};
  cands.sort((a, b) => {
    const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
    return (Math.abs(ra.right - vr.right) + Math.abs(ra.bottom - vr.bottom)) -
           (Math.abs(rb.right - vr.right) + Math.abs(rb.bottom - vr.bottom));
  });
  const el = cands[0];
  if (!el) return JSON.stringify(null);
  const r = el.getBoundingClientRect();
  return JSON.stringify({x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2),
                         text: el.textContent.trim().slice(0, 20)});
})()
"""

RATE_ITEM_JS = r"""
(() => {
  const target = %s;
  const vis = e => {
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 8 && r.height > 8 && r.bottom > 0 && r.top < innerHeight &&
           r.right > 0 && r.left < innerWidth && cs.visibility !== 'hidden' &&
           cs.display !== 'none';
  };
  const items = [];
  for (const e of document.querySelectorAll('*')) {
    if (e.children.length > 2 || !vis(e)) continue;
    const t = (e.textContent || '').trim();
    const m = /^\s*[xX×]?\s*(\d+(?:\.\d+)?)\s*(?:[xX×]|倍)?\s*$/.exec(t);
    if (!m) continue;
    const val = parseFloat(m[1]);
    if (val < 0.25 || val > 5) continue;
    items.push({e, text: t, val, diff: Math.abs(val - target)});
  }
  if (!items.length) return JSON.stringify(null);
  items.sort((a, b) => a.diff - b.diff || a.e.children.length - b.e.children.length);
  const best = items[0], r = best.e.getBoundingClientRect();
  const cx = r.x + r.width / 2, cy = r.y + r.height / 2;
  let hit = null;
  try { hit = document.elementFromPoint(cx, cy); } catch (e) {}
  const covered = !(hit && (hit === best.e || best.e.contains(hit) || hit.contains(best.e)));
  return JSON.stringify({x: Math.round(cx), y: Math.round(cy), text: best.text, val: best.val,
                         covered: covered,
                         hit: hit ? (hit.tagName + '.' + String(hit.className || '').slice(0, 40)) : null});
})()
"""

RATE_CLICK_JS = r"""
(() => {
  // 兜底：对站点自己的倍速控件发 DOM click（不改 playbackRate）。
  // 优学院用的是 mediaelement.js：每个档位是 <li><input type=radio><label>1.50x</label></li>，
  // label 没有 for、且被播放遮罩层盖住 —— 坐标点击会点在遮罩上，只有点到 label/input 本身才触发 change。
  const target = %s;
  const re = /^\s*[xX×]?\s*(\d+(?:\.\d+)?)\s*(?:[xX×]|倍)?\s*$/;
  const pick = (nodes) => {
    let best = null;
    for (const e of nodes) {
      const t = (e.textContent || '').trim();
      const m = re.exec(t);
      if (!m) continue;
      if (e.children.length > 2) continue;
      const val = parseFloat(m[1]);
      if (val < 0.25 || val > 5) continue;
      const diff = Math.abs(val - target);
      if (!best || diff < best.diff) best = {e, val, diff, t};
    }
    return best;
  };
  const _tv = document.querySelector('video');
  const _scope = _tv ? _tv.closest('.mejs__container, .mejs-container, .video-js, [class*="player"], [class*="video"]') : null;
  let best = _scope ? pick(_scope.querySelectorAll('label.mejs__speed-selector-label')) : null;
  if (!best && _scope) best = pick(_scope.querySelectorAll('label.mejs__speed-selector-label, label'));
  if (!best) best = pick(document.querySelectorAll('label.mejs__speed-selector-label'));
  if (!best) best = pick(document.querySelectorAll('.mejs__speed-selector-label, label'));
  if (!best) {
    // 没有 label 就看 radio 的 value 是否正好是目标倍速
    for (const i of (_scope || document).querySelectorAll('input[type=radio]')) {
      const v = parseFloat(i.value);
      if (!isNaN(v) && Math.abs(v - target) < 0.06) { best = {e: i, val: v, diff: 0, t: i.value}; break; }
    }
  }
  if (!best) best = pick(document.querySelectorAll('li, div, span, button, a, p'));
  if (!best) return JSON.stringify(null);
  const el = best.e;
  try { el.click(); } catch (err) { return JSON.stringify({ok: false, err: String(err)}); }
  const v = document.querySelector('video');
  return JSON.stringify({ok: true, clicked: best.t, tag: el.tagName, cls: String(el.className || '').slice(0, 40),
                         rate: v ? (Math.round(v.playbackRate * 100) / 100) : 0});
})()
"""

SPEED_DIAG_JS = r"""
(() => {
  // 点完倍速没生效时，把菜单附近的情况记下来：标签在哪、中心点下面到底是什么
  const out = {labels: [], hits: []};
  for (const e of document.querySelectorAll('label, input[type=radio]')) {
    const t = (e.textContent || '').trim();
    const r = e.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    out.labels.push({tag: e.tagName, t: t.slice(0, 12), x: Math.round(r.x), y: Math.round(r.y),
                     w: Math.round(r.width), h: Math.round(r.height),
                     val: e.value || '', checked: !!e.checked, for: e.getAttribute('for') || ''});
  }
  for (const p of [[1072, 549], [1072, 599], [44, 600], [44, 570]]) {
    const h = document.elementFromPoint(p[0], p[1]);
    out.hits.push(p.join(',') + ' -> ' + (h ? (h.tagName + '.' + String(h.className || '').slice(0, 30)
              + ' "' + (h.textContent || '').trim().slice(0, 12) + '"') : 'null'));
  }
  const v = document.querySelector('video');
  out.rate = v ? v.playbackRate : 0;
  return JSON.stringify(out);
})()
"""

REVEAL_JS = r"""
(() => {
  // 把“正在播放/选中”的那一行滚回视野：刷新或站点重渲染后目录会跳回顶部，
  // 模型再按旧坐标点就会全部点空。
  const cands = [...document.querySelectorAll('[class*=active],[class*=current],[class*=playing],[aria-selected="true"]')];
  const box = cands.find(el => {
    const r = el.getBoundingClientRect();
    const t = (el.innerText || '').trim();
    return r.height > 16 && r.height < 120 && t.length > 2;
  });
  if (!box) return 'no-active';
  try { box.scrollIntoView({block: 'center'}); } catch (e) {}
  return 'reveal:' + (box.innerText || '').slice(0, 30);
})()
"""


def parse_duration(text: str) -> float:
    """从「再等 6 分 50 秒」「约300秒」「5分钟」这类文字里抠出秒数。"""
    if not text:
        return 0.0
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:小时|h)", text)
    total = float(m.group(1)) * 3600 if m else 0.0
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:分钟|分|min)", text)
    total += float(m.group(1)) * 60 if m else 0.0
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:秒钟|秒|s\b)", text)
    total += float(m.group(1)) if m else 0.0
    return total


USER_TAIL = "请输出下一步动作的 JSON。"


# ---------------------------------------------------------------- 页面探测器

JS_COLLECT = r"""
(() => {
  try {
    if (!window.__WP_PROBE__) {
      try {
        Object.defineProperty(window, '__WP_PROBE__',
          {value: {down: null, click: null}, writable: true, configurable: true, enumerable: false});
      } catch (e) { window.__WP_PROBE__ = {down: null, click: null}; }
      window.addEventListener('mousedown', e => { window.__WP_PROBE__.down = {x: e.clientX, y: e.clientY, t: Date.now()}; }, true);
      window.addEventListener('click', e => { window.__WP_PROBE__.click = {x: e.clientX, y: e.clientY, t: Date.now()}; }, true);
    }
    const vw = window.innerWidth, vh = window.innerHeight;
    document.querySelectorAll('[data-wp-id]').forEach(el => el.removeAttribute('data-wp-id'));
    const SEL = 'a,button,input,textarea,select,summary,label,[role="button"],[role="link"],[role="tab"],' +
                '[role="menuitem"],[role="option"],[role="checkbox"],[role="radio"],[role="switch"],' +
                '[role="combobox"],[role="searchbox"],[onclick],[contenteditable="true"],[tabindex]';
    const all = [];
    (function walk(root) {
      for (const el of root.querySelectorAll('*')) {
        all.push(el);
        if (el.shadowRoot) walk(el.shadowRoot);
      }
    })(document);
    const STYLE = new Map();
    const styleOf = (el) => { let s = STYLE.get(el); if (!s) { s = getComputedStyle(el); STYLE.set(el, s); } return s; };
    const items = [];
    let id = 0;
    // 先收可滚动容器（右侧列表、聊天框这类），让模型能对它 scroll
    let scrollers = 0;
    for (const el of all) {
      if (scrollers >= 8 || id >= 20) break;
      const cs0 = styleOf(el);
      if (!/(auto|scroll)/.test(cs0.overflowY)) continue;
      if (el.scrollHeight <= el.clientHeight + 20) continue;
      const r0 = el.getBoundingClientRect();
      if (r0.width < 80 || r0.height < 80 || r0.bottom <= 0 || r0.top >= vh) continue;
      id += 1; scrollers += 1;
      el.setAttribute('data-wp-id', String(id));
      el.setAttribute('data-wp-scroll', '1');
      items.push({
        id: id, tag: el.tagName.toLowerCase(), type: 'scroll', role: 'scrollable',
        label: '(可滚动区域 ' + Math.round(el.clientHeight) + '/' + Math.round(el.scrollHeight) + ')',
        x: Math.round(r0.left), y: Math.round(r0.top), w: Math.round(r0.width), h: Math.round(r0.height),
        cx: Math.round(Math.min(Math.max(r0.left + r0.width / 2, 1), vw - 2)),
        cy: Math.round(Math.min(Math.max(r0.top + r0.height / 2, 1), vh - 2)),
        disabled: false, covered: false, checked: false, href: null
      });
    }
    // 目录/列表行：滚动容器里“有文字、行高合适”的行单收一批。
    // 不做这步，模型只能靠 bbox 点智慧树的目录行，坐标一偏就点不中。
    let rows = 0;
    for (const sc of items.filter(i => i.type === 'scroll')) {
      const box = document.querySelector('[data-wp-id="' + sc.id + '"]');
      if (!box) continue;
      const seen = new Set();
      for (const el of box.querySelectorAll('li, [class*=item], [class*=row], [class*=section], [class*=chapter]')) {
        if (rows >= 70 || id >= 200) break;
        if (el.hasAttribute('data-wp-id')) continue;
        const r = el.getBoundingClientRect();
        if (r.height < 16 || r.height > 84) continue;
        if (r.width < Math.max(60, sc.w * 0.5)) continue;
        if (r.bottom <= 0 || r.top >= vh) continue;          // 只收屏幕里能看见的行
        if (r.bottom <= sc.y + 4 || r.top >= sc.y + sc.h - 4) continue;   // 还要在容器的可视区内，别收被裁掉的行
        const cs = styleOf(el);
        if (cs.visibility === 'hidden' || cs.display === 'none' || cs.pointerEvents === 'none') continue;
        const txt = (el.innerText || '').replace(/\s+/g, ' ').trim();
        if (txt.length < 3 || txt.length > 90) continue;
        if (seen.has(txt)) continue;                          // 嵌套行按文字去重
        seen.add(txt);
        const cls = String(el.className || '').toLowerCase().split(/\s+/);
        const active = cls.some(c => ['cur', 'current', 'active', 'playing', 'selected', 'on', 'is-active'].indexOf(c) >= 0) ||
                       el.getAttribute('aria-selected') === 'true';
        id += 1; rows += 1;
        el.setAttribute('data-wp-id', String(id));
        el.setAttribute('data-wp-row', '1');
        items.push({
          id: id, tag: el.tagName.toLowerCase(), type: 'row', role: 'listrow',
          label: (active ? '▶ 当前 · ' : '') + txt.slice(0, 80),
          x: Math.round(r.left), y: Math.round(r.top),
          w: Math.round(r.width), h: Math.round(r.height),
          cx: Math.round(Math.min(Math.max(r.left + r.width / 2, 1), vw - 2)),
          cy: Math.round(Math.min(Math.max(r.top + r.height / 2, 1), vh - 2)),
          disabled: false, covered: false, checked: false,
          href: el.getAttribute('href') || null
        });
      }
    }
    for (const el of all) {
      if (id >= 150) break;
      if (el.hasAttribute('data-wp-id')) continue;
      let matched = false;
      try { matched = el.matches(SEL); } catch (e) { matched = false; }
      if (!matched) continue;
      const r = el.getBoundingClientRect();
      if (r.width < 6 || r.height < 6) continue;
      if (r.bottom <= 0 || r.top >= vh || r.right <= 0 || r.left >= vw) continue;
      const cs = styleOf(el);
      if (cs.visibility === 'hidden' || cs.display === 'none' || cs.pointerEvents === 'none') continue;
      if (parseFloat(cs.opacity) < 0.05) continue;
      const tag = el.tagName.toLowerCase();
      const type = (el.getAttribute('type') || '').toLowerCase();
      if (tag === 'input' && (type === 'hidden' || type === 'file')) continue;
      const cx = Math.min(Math.max(r.left + r.width / 2, 1), vw - 2);
      const cy = Math.min(Math.max(r.top + r.height / 2, 1), vh - 2);
      let hit = null;
      try {
        const root = el.getRootNode();
        hit = (root.elementFromPoint ? root.elementFromPoint(cx, cy) : document.elementFromPoint(cx, cy));
      } catch (e) {}
      const covered = !(hit && (hit === el || el.contains(hit) || hit.contains(el)));
      const isField = (tag === 'input' || tag === 'textarea' || tag === 'select');
      const label = (isField
          ? (el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.getAttribute('title') ||
             el.value || el.name || '')
          : (el.getAttribute('aria-label') || el.getAttribute('title') || el.innerText ||
             el.getAttribute('alt') || el.name || ''))
        .replace(/\s+/g, ' ').trim().slice(0, 70);
      id += 1;
      el.setAttribute('data-wp-id', String(id));
      items.push({
        id: id, tag: tag, type: type || null,
        role: el.getAttribute('role') || null,
        label: label || '(无文字)',
        x: Math.round(r.left), y: Math.round(r.top),
        w: Math.round(r.width), h: Math.round(r.height),
        cx: Math.round(cx), cy: Math.round(cy),
        disabled: el.disabled === true || el.getAttribute('aria-disabled') === 'true',
        covered: covered,
        checked: el.checked === true,
        href: (tag === 'a' && el.href) ? String(el.href).slice(0, 120) : null
      });
    }
    // 兜底：cursor:pointer 的 div/li（JS 事件绑定的写法，智慧树右侧列表就是）+ <video>
    let extra = 0;
    for (const el of all) {
      if (extra >= 30 || id >= 150) break;
      if (el.hasAttribute('data-wp-id')) continue;
      // 父节点已经被收过就跳过，避免 span 之类的重复项
      try {
        const pe = el.parentElement;
        if (pe && pe.hasAttribute('data-wp-id') && !pe.hasAttribute('data-wp-scroll')) continue;
      } catch (e) {}
      const tag = el.tagName.toLowerCase();
      const isVideo = tag === 'video';
      if (!isVideo) {
        if (['html','body','a','button','input','textarea','select','label','summary','option'].indexOf(tag) >= 0) continue;
        const cs2 = styleOf(el);
        if (cs2.cursor !== 'pointer') continue;
        if (cs2.visibility === 'hidden' || cs2.display === 'none' || cs2.pointerEvents === 'none') continue;
        if (parseFloat(cs2.opacity) < 0.05) continue;
      }
      const r2 = el.getBoundingClientRect();
      if (r2.width < 14 || r2.height < 12) continue;
      if (r2.bottom <= 0 || r2.top >= vh || r2.right <= 0 || r2.left >= vw) continue;
      if (r2.width > vw * 0.98 && r2.height > vh * 0.9) continue;
      let label;
      if (isVideo) {
        const ct = Math.round(el.currentTime || 0), du = Math.round(el.duration || 0);
        label = 'video ' + ct + 's/' + du + 's' + (el.paused ? ' 暂停' : ' 播放中');
      } else {
        const t2 = (el.innerText || '').replace(/\s+/g, ' ').trim();
        if (t2.length > 90) continue;
        label = t2.slice(0, 70) || '(无文字)';
      }
      id += 1; extra += 1;
      el.setAttribute('data-wp-id', String(id));
      items.push({
        id: id, tag: tag, type: isVideo ? 'video' : null, role: null, label: label,
        x: Math.round(r2.left), y: Math.round(r2.top), w: Math.round(r2.width), h: Math.round(r2.height),
        cx: Math.round(Math.min(Math.max(r2.left + r2.width / 2, 1), vw - 2)),
        cy: Math.round(Math.min(Math.max(r2.top + r2.height / 2, 1), vh - 2)),
        disabled: false, covered: false, checked: false, href: null
      });
    }
    let text = '';
    try {
      const chunks = [], seen = new Set();
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      let n = 0;
      while (walker.nextNode() && n < 20000 && chunks.length < 70) {
        n++;
        const node = walker.currentNode;
        const t = (node.nodeValue || '').replace(/\s+/g, ' ').trim();
        if (t.length < 4) continue;
        if (t[0] === '<') continue;                 // <style>/<meta> 之类的源码文本
        if (t.includes('{') && t.includes('}')) continue;  // CSS/JS 代码块
        const pe = node.parentElement;
        if (!pe) continue;
        const tag = pe.tagName;
        if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'NOSCRIPT' || tag === 'TEMPLATE' ||
            tag === 'HEAD' || tag === 'TITLE' || tag === 'LINK' || tag === 'META') continue;
        const r = pe.getBoundingClientRect();
        if (r.bottom < 0 || r.top > vh || r.right < 0 || r.left > vw) continue;
        const key = t.slice(0, 40);
        if (seen.has(key)) continue;
        seen.add(key);
        chunks.push(t.slice(0, 120));
      }
      text = chunks.join(' / ');
      if (!text) text = (document.body ? document.body.innerText : '').slice(0, 1500);
    } catch (e) {}
    return JSON.stringify({
      ok: true, url: location.href, title: document.title,
      viewport: {w: vw, h: vh},
      scroll: {y: Math.round(window.scrollY), h: Math.round(document.documentElement.scrollHeight)},
      ready: document.readyState,
      videos: (() => {
        return [...document.querySelectorAll('video')].filter(v => {
          const r = v.getBoundingClientRect();
          return r.width >= 60 && r.height >= 40;
        }).map((v, i) => {
          const r = v.getBoundingClientRect();
          return {i: i + 1, t: Math.round((v.currentTime || 0) * 10) / 10, dur: Math.round((v.duration || 0) * 10) / 10,
                  rate: v.playbackRate || 1, paused: !!v.paused, ended: !!v.ended,
                  buf: Math.round((v.buffered.length ? v.buffered.end(v.buffered.length - 1) : 0) * 10) / 10,
                  inView: r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth};
        });
      })(),
      video: null,
      items: items, text: text.slice(0, 4000)
    });
  } catch (e) {
    return JSON.stringify({ok: false, error: String(e)});
  }
})()
"""


def js_click(x: float, y: float) -> str:
    return r"""
(() => {
  const x = %f, y = %f;
  const el = document.elementFromPoint(x, y);
  if (!el) return 'no-element';
  el.setAttribute('data-wp-hit', '1');
  const opt = {bubbles: true, cancelable: true, composed: true, view: window, button: 0, buttons: 1, clientX: x, clientY: y};
  try { el.dispatchEvent(new PointerEvent('pointerdown', Object.assign({pointerId: 1, pointerType: 'mouse', isPrimary: true}, opt))); } catch (e) {}
  el.dispatchEvent(new MouseEvent('mousedown', opt));
  opt.buttons = 0;
  try { el.dispatchEvent(new PointerEvent('pointerup', Object.assign({pointerId: 1, pointerType: 'mouse', isPrimary: true}, opt))); } catch (e) {}
  el.dispatchEvent(new MouseEvent('mouseup', opt));
  el.dispatchEvent(new MouseEvent('click', opt));
  if (typeof el.click === 'function') el.click();
  return 'ok';
})()
""" % (x, y)


JS_PROBE = r"""
(() => { const p = window.__WP_PROBE__;
  return JSON.stringify({hasProbe: !!p, down: (p && p.down) ? {x: p.down.x, y: p.down.y, t: p.down.t} : null}); })()
"""

JS_COLLECT = JS_COLLECT.replace("__WP_PROBE__", stealth.PROBE)
JS_PROBE = JS_PROBE.replace("__WP_PROBE__", stealth.PROBE)


def js_json(res):
    """runJavaScript 的返回值统一走 JSON 字符串，这里解析成 Python 对象。"""
    if res is None:
        return None
    if isinstance(res, (dict, list, bool, int, float)):
        return res
    if isinstance(res, str):
        s = res.strip()
        if not s or s == "null":
            return None
        try:
            return json.loads(s)
        except Exception:
            return None
    return None

JS_BLUR = r"""
(() => {
  const el = document.querySelector('[data-wp-hit="1"]');
  if (el) el.removeAttribute('data-wp-hit');
  return true;
})()
"""


def js_type(el_id: int | None, text: str) -> str:
    payload = json.dumps(text, ensure_ascii=False)
    sel = f'[data-wp-id="{el_id}"]' if el_id else None
    return r"""
(() => {
  const text = %s;
  const el = %s || document.activeElement;
  if (!el) return 'no-element';
  try { el.focus(); } catch (e) {}
  try { el.click(); } catch (e) {}
  if (el.tagName === 'SELECT') {
    let done = false;
    for (const opt of el.options) {
      if (opt.textContent.trim() === text || opt.textContent.includes(text) || opt.value === text) {
        el.value = opt.value;
        el.dispatchEvent(new Event('input', {bubbles: true}));
        el.dispatchEvent(new Event('change', {bubbles: true}));
        done = true;
        break;
      }
    }
    return done ? 'select-ok' : 'select-no-match';
  }
  if (el.isContentEditable) {
    el.textContent = text;
    el.dispatchEvent(new InputEvent('input', {bubbles: true, composed: true, data: text}));
  } else {
    const proto = (el.tagName === 'TEXTAREA') ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const desc = Object.getOwnPropertyDescriptor(proto, 'value');
    if (desc && desc.set) desc.set.call(el, text); else el.value = text;
    el.dispatchEvent(new InputEvent('input', {bubbles: true, composed: true, data: text}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
  }
  for (const t of ['keydown', 'keypress', 'keyup']) {
    try { el.dispatchEvent(new KeyboardEvent(t, {bubbles: true, cancelable: true, key: 'a', code: 'KeyA'})); } catch (e) {}
  }
  return 'ok';
})()
""" % (payload, 'document.querySelector(' + json.dumps(sel) + ')' if sel else 'null')


def js_type_at(x: float, y: float, text: str) -> str:
    """按坐标找到元素并写值（不依赖窗口焦点，后台也能输入）。"""
    payload = json.dumps(text, ensure_ascii=False)
    return r"""
(() => {
  const text = %s;
  let el = document.elementFromPoint(%f, %f);
  if (!el || el === document.body || el === document.documentElement) el = document.activeElement;
  if (!el) return 'no-element';
  try { el.focus(); } catch (e) {}
  if (el.isContentEditable) {
    el.textContent = text;
    el.dispatchEvent(new InputEvent('input', {bubbles: true, composed: true, data: text}));
  } else if (el.value !== undefined) {
    const proto = (el.tagName === 'TEXTAREA') ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const desc = Object.getOwnPropertyDescriptor(proto, 'value');
    if (desc && desc.set) desc.set.call(el, text); else el.value = text;
    el.dispatchEvent(new InputEvent('input', {bubbles: true, composed: true, data: text}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
  } else {
    return 'not-editable:' + el.tagName;
  }
  return 'ok';
})()
""" % (payload, float(x), float(y))


def js_press(key: str, el_id: int | None = None, submit_form: bool = False) -> str:
    k = json.dumps(key)
    sel = f'[data-wp-id="{el_id}"]' if el_id else None
    return r"""
(() => {
  const key = %s;
  const el = %s || document.activeElement || document.body;
  try { el.focus(); } catch (e) {}
  const code = key === 'Enter' ? 13 : (key === 'Tab' ? 9 : 0);
  for (const t of ['keydown', 'keypress', 'keyup']) {
    el.dispatchEvent(new KeyboardEvent(t, {bubbles: true, cancelable: true, key: key, code: key, keyCode: code, which: code}));
  }
  let submitted = false;
  %s
  return JSON.stringify({ok: true, submitted: submitted});
})()
""" % (k, 'document.querySelector(' + json.dumps(sel) + ')' if sel else 'null',
       'try { if (el.form && el.form.requestSubmit) { el.form.requestSubmit(); submitted = true; } } catch (e) {}' if submit_form else '')


def fmt_clock(sec: float) -> str:
    """00:45 / 04:12 / 1:23:45 这种时钟格式。"""
    sec = int(max(0, sec))
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return ("%d:%02d:%02d" % (h, m, s)) if h else ("%02d:%02d" % (m, s))


def fmt_duration(sec: float) -> str:
    """把秒数写成 45 秒 / 12 分钟 / 1.5 小时。"""
    sec = float(sec)
    if sec >= 3600:
        return "%g 小时" % round(sec / 3600.0, 2 if sec % 3600 else 1)
    if sec >= 60:
        return "%g 分钟" % round(sec / 60.0, 1)
    return "%g 秒" % round(sec, 1)


def js_scroll_by(el_id: int, direction: str, pages: float) -> str:
    d = 1 if direction != "up" else -1
    return r"""
(() => {
  const el = document.querySelector('[data-wp-id="%d"]');
  const d = %d, k = %f;
  const step = (window.innerHeight || 800) * k;
  let node = el;
  while (node && node !== document.documentElement && node !== document.body) {
    const cs = getComputedStyle(node);
    if (/(auto|scroll)/.test(cs.overflowY) && node.scrollHeight > node.clientHeight + 10) {
      node.scrollBy(0, d * step);
      return JSON.stringify({box: 'element', y: Math.round(node.scrollTop), h: Math.round(node.scrollHeight)});
    }
    node = node.parentElement;
  }
  window.scrollBy(0, d * step);
  return JSON.stringify({box: 'window', y: Math.round(window.scrollY)});
})()
""" % (el_id, d, float(pages))


def js_scroll_px(direction: str, pages: float) -> str:
    d = 1 if direction != "up" else -1
    return ("(() => { const h = window.innerHeight * %f * %s; window.scrollBy(0, h);"
            " return JSON.stringify({y: Math.round(window.scrollY)}); })()" % (pages, d))


# ---------------------------------------------------------------- 截图与标注

def annotate(img: QImage, items: list[dict], view_w: int, view_h: int, max_w: int = 1400) -> QImage:
    img = img.copy()
    img.setDevicePixelRatio(1.0)
    if view_w <= 0 or view_h <= 0:
        return img
    if img.width() > max_w:
        img = img.scaledToWidth(max_w, Qt.SmoothTransformation)
        img.setDevicePixelRatio(1.0)
    s = img.width() / float(view_w)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.Antialiasing)
    font = QFont()
    font.setPixelSize(max(12, int(img.width() / 95)))
    font.setBold(True)
    painter.setFont(font)
    fm = painter.fontMetrics()
    drawn = 0
    for it in items:
        if it.get("type") != "scroll" and (it.get("w", 0) < 18 or it.get("h", 0) < 12):
            continue                      # 太小的框只会糊住页面
        drawn += 1
        if drawn > 90:
            break
        r = QRect(int(it["x"] * s), int(it["y"] * s),
                  max(2, int(it["w"] * s)), max(2, int(it["h"] * s)))
        if it.get("covered"):
            pen, fill = QPen(QColor(130, 130, 130, 190), 1.4, Qt.DashLine), QColor(0, 0, 0, 0)
        elif it.get("type") == "scroll":
            pen, fill = QPen(QColor(30, 120, 220, 210), 1.8, Qt.DashLine), QColor(30, 120, 220, 14)
        elif it.get("disabled"):
            pen, fill = QPen(QColor(235, 160, 0, 220), 2), QColor(235, 160, 0, 22)
        else:
            pen, fill = QPen(QColor(235, 45, 45, 235), 2), QColor(255, 40, 40, 20)
        painter.fillRect(r, fill)
        painter.setPen(pen)
        painter.drawRect(r)
        label = str(it["id"])
        tw = fm.horizontalAdvance(label) + 10
        th = fm.height() + 2
        bx = r.left()
        by = max(0, r.top() - th)
        painter.fillRect(QRect(bx, by, tw, th), QColor(200, 20, 20, 240))
        painter.setPen(QColor(255, 255, 255, 255))
        painter.drawText(QRect(bx, by, tw, th), Qt.AlignCenter, label)
    painter.end()
    return img


def img_to_jpeg_b64(img: QImage, quality: int = 82, max_w: int = 1400) -> str:
    if img.width() > max_w:
        img = img.scaledToWidth(max_w, Qt.SmoothTransformation)
    if img.format() != QImage.Format_RGB888:
        img = img.convertToFormat(QImage.Format_RGB888)
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "JPEG", quality)
    return base64.b64encode(bytes(buf.data())).decode("ascii")


# ---------------------------------------------------------------- 提示词

def build_user_prompt(task: str, page: dict, items: list[dict], mode: str,
                      history: list[str] | None = None, advisories: list[str] | None = None,
                      note: str = "") -> str:
    vp = page.get("viewport", {"w": 0, "h": 0})
    sc = page.get("scroll", {"y": 0, "h": 0})
    lines = [
        "【任务】" + task,
        "",
        "【页面】%s  %s" % (page.get("title") or "(无标题)", page.get("url") or ""),
        "【视口】%dx%d，滚动位置 %s/%s" % (vp.get("w"), vp.get("h"), sc.get("y"), sc.get("h")),
    ]
    vids = page.get("videos") or ([page["video"]] if page.get("video") else [])
    for _k, vd in enumerate(vids, 1):
        _tag = ("【视频%d】" % _k) if len(vids) > 1 else "【视频】"
        lines.append(_tag + "%.1f/%.1f 秒 · %.2fx · %s%s · 已缓冲 %.1f 秒%s" % (
            vd.get("t") or 0, vd.get("dur") or 0, vd.get("rate") or 1,
            "已暂停" if vd.get("paused") else "播放中", " · 已播完" if vd.get("ended") else "",
            vd.get("buf") or 0, "" if vd.get("inView", True) else " · 不在视野内"))
    if len(vids) > 1:
        lines.append("（本页有 %d 个视频：play/pause/speed/seek 都可用 \"video\" 字段指定第几个，"
                     "例 {\"action\":\"play\",\"video\":2}；不写就按视口里没播完的那个。每个都要弄完。）" % len(vids))
    if mode in ("annotated", "dom", "hybrid"):
        if mode == "annotated":
            lines.append("【截图说明】红框=可点击元素，框左上角红底数字是编号；蓝虚线=可滚动区域；虚线灰框=被遮挡，橙框=不可用。")
        elif mode == "hybrid":
            lines.append("【截图说明】图1=标注图（红框+编号，点哪个就用那个编号 id；蓝虚线=可滚动区域）；"
                         "图2=同一屏的原图（无框，用来看颜色/对勾/进度环/高亮等视觉状态）。"
                         "下面还有元素表，编号和图1一一对应。")
        else:
            lines.append("【截图说明】截图是原始页面，没有画框；可点目标全部在下面的元素表里，用编号 id 指定。")
        lines.append("【可点击元素】(编号 | 类型 | 文字 | 中心坐标 | 尺寸 | 状态)")
        for it in items[:110]:
            flags = []
            if it.get("disabled"):
                flags.append("不可用")
            if it.get("covered"):
                flags.append("被遮挡")
            if it.get("checked"):
                flags.append("已勾选")
            t = ("/" + it["type"]) if it.get("type") else ""
            lines.append("#%d %s%s | %s | (%d,%d) | %dx%d%s" % (
                it["id"], it["tag"], t, it["label"], it["cx"], it["cy"], it["w"], it["h"],
                (" | " + ",".join(flags)) if flags else ""))
    else:
        lines.append("【纯视觉模式】截图没有编号框，请直接给出目标区域的 bbox（归一化 0-1000）。"
                     "需要输入文字时直接用 type + bbox 一步完成，不要先单独 click 输入框。")
    if history:
        lines.append("【最近动作】")
        lines.extend(history[-20:])
    if note:
        lines.append("【工作笔记】" + note)
    if advisories:
        lines.append("【提示】")
        lines.extend(advisories)
    text = (page.get("text") or "").strip()
    if text:
        lines.append("【页面文字摘要】" + text[:1200].replace("\n", " / "))
    lines.append("")
    lines.append(USER_TAIL)
    return "\n".join(lines)


def action_failed_to_parse(act: dict) -> bool:
    return str(act.get("action", "")).lower() == "fail" and str(act.get("summary", "")).startswith("模型返回无法解析")


def _vid_js(js: str, vid: int = 1) -> str:
    """把模板里的 document.querySelector('video') 换成第 vid 个 <video>（1 起；越界退回第一个）。"""
    try:
        i = max(0, int(vid or 1) - 1)
    except Exception:
        i = 0
    if i <= 0:
        return js
    return js.replace("document.querySelector('video')",
                      "([...document.querySelectorAll('video')][%d] || document.querySelector('video'))" % i)


def parse_action(raw: str) -> dict:
    raw = (raw or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        return json.loads(raw)
    except Exception:
        pass
    m = re.search(r"\{.*\}", raw, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    return {"action": "fail", "summary": "模型返回无法解析：" + raw[:200]}


# ---------------------------------------------------------------- DeepSeek 客户端

class DeepSeekClient(QObject):
    done = Signal(dict)
    fail = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.nam = QNetworkAccessManager(self)
        self.reply = None

    def cancel(self):
        if self.reply is not None:
            try:
                self.reply.abort()
            except Exception:
                pass
            self.reply = None

    def ask(self, cfg: AgentConfig, messages: list[dict]):
        self.cancel()
        req = QNetworkRequest(QUrl(cfg.base_url.rstrip("/") + "/chat/completions"))
        req.setHeader(QNetworkRequest.ContentTypeHeader, "application/json")
        req.setRawHeader(b"Authorization", ("Bearer " + cfg.api_key).encode("utf-8"))
        # opencode go/zen 要求客户端带上自己的 UA + 每个对话一个稳定的会话 id（x-opencode-session），
        # 不带直接 400 MissingSessionID（见 https://opencode.ai/docs/console/go/）
        try:
            from updater import APP_VERSION as _ver
        except Exception:
            _ver = "1.0"
        req.setRawHeader(b"User-Agent", ("WebAssistant/" + _ver).encode("utf-8"))
        if "opencode.ai" in (cfg.base_url or "") and cfg.session_id:
            req.setRawHeader(b"x-opencode-session", cfg.session_id.encode("utf-8"))
        req.setTransferTimeout(180000)
        think = cfg.thinking
        if think is None:
            think = (cfg.vision_mode == "pure")
        body = {
            "model": cfg.model,
            "messages": messages,
            "temperature": 0.1,
            # 思考会吃掉输出预算，开着时要把 max_tokens 放大，否则回来是空内容
            "max_tokens": 4000 if think else (2500 if cfg.vision_mode == "pure" else 1500),
            "response_format": {"type": "json_object"},
        }
        if not think:
            body["thinking"] = {"type": "disabled"}
        self.reply = self.nam.post(req, json.dumps(body, ensure_ascii=False).encode("utf-8"))
        self.reply.finished.connect(self._on_finished)

    def _on_finished(self):
        reply = self.reply
        if reply is None:
            return
        self.reply = None
        try:
            raw = bytes(reply.readAll()).decode("utf-8", "replace")
            status = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute)
            err = reply.errorString()
        finally:
            reply.deleteLater()
        if status is None:
            self.fail.emit("网络错误：%s（检查网络/代理与 base_url）" % err)
            return
        if int(status) >= 400:
            detail = raw.strip()[:400] or err or "（响应体为空，检查代理/网络）"
            self.fail.emit("HTTP %s：%s" % (status, detail))
            return
        try:
            data = json.loads(raw)
            content = data["choices"][0]["message"]["content"]
        except Exception as exc:
            self.fail.emit("响应解析失败(%s)：%s" % (exc, raw[:300]))
            return
        usage = data.get("usage") or {}
        choice0 = data["choices"][0]
        reasoning = choice0["message"].get("reasoning_content") or ""
        self.done.emit({"content": content or "", "usage": usage, "reasoning": reasoning,
                        "finish_reason": choice0.get("finish_reason") or "",
                        "model": data.get("model", "")})


# ---------------------------------------------------------------- 控制器

ALLOWED = {"click", "type", "scroll", "key", "play", "pause", "speed", "seek",
           "reload", "back", "wait", "done", "fail"}


class Agent(QObject):
    log = Signal(str, str)               # text, level
    status = Signal(str)
    step_changed = Signal(int, int)      # current, total
    preview = Signal(str)                # 标注截图路径
    wait_started = Signal(float)         # 开始等待（总秒数）
    wait_tick = Signal(float)            # 剩余秒数
    wait_end = Signal()
    finished = Signal(bool, str)         # success, message

    def __init__(self, browser: Browser, parent=None):
        super().__init__(parent)
        self.browser = browser
        self.client = DeepSeekClient(self)
        self.client.done.connect(self._on_model_done)
        self.client.fail.connect(self._on_model_fail)
        self.cfg: AgentConfig | None = None
        self.task = ""
        self.running = False
        self.step = 0
        self.page_state: dict = {}
        self.items: list[dict] = []
        self.index: dict[int, dict] = {}
        self.last_seen: list[str] = []
        self.seq = 0
        self.history: list[str] = []
        self.note = ""
        self.shot_history: list[dict] = []
        self.last_action_text = ""
        self._last_url = ""
        self._pending = None
        self.run_dir: Path | None = None
        self._t0 = 0.0
        self._shots: list[str] = []
        self._wait_until = 0.0
        self._wait_id = 0
        self._watch_seen = -1
        self._wake_pending = False
        self._watch_timer = QTimer(self)
        self._watch_timer.setInterval(700)
        self._watch_timer.timeout.connect(self._watch_poll)

    # ---------- 生命周期

    def start(self, task: str, cfg: AgentConfig):
        if self.running:
            return
        self.cfg = cfg
        if not self.cfg.session_id:
            import uuid as _uuid
            self.cfg.session_id = str(_uuid.uuid4())
        self.task = task.strip()
        self.running = True
        self.step = 0
        self.page_state = {}
        self.items = []
        self.index = {}
        self.last_seen = []
        self.seq = 0
        self.history = []
        self.note = ""
        self.shot_history = []
        self.last_action_text = ""
        self._last_url = ""
        self._shots = []
        self._t0 = time.time()
        self.run_dir = cfg.run_dir
        if self.run_dir:
            self.run_dir.mkdir(parents=True, exist_ok=True)
        self.log.emit("开始任务：%s" % self.task, "ok")
        mode_name = {"annotated": "视觉标注", "hybrid": "混合（标注图+原图）",
                     "dom": "DOM 元素表", "pure": "纯视觉坐标"}.get(
            cfg.vision_mode, cfg.vision_mode)
        self.log.emit("模型 %s  模式 %s  最大步数 %d" % (cfg.model, mode_name, cfg.max_steps), "info")
        try:
            self.browser.page_changed.connect(self._on_page_changed)
        except Exception:
            pass
        self._watch_seen = -1
        self._watch_timer.start()
        self._advance()

    def stop(self, reason: str = "用户停止"):
        if not self.running:
            return
        self.running = False
        self.wait_end.emit()
        self.client.cancel()
        self.status.emit("已停止")
        self.log.emit("已停止：%s" % reason, "warn")
        self.finished.emit(False, reason)

    # ---------- 调度

    def _advance(self):
        self.wait_end.emit()
        if not self.running:
            return
        self.step += 1
        if self.step > self.cfg.max_steps:
            self._end(False, "达到最大步数 %d，任务未完成" % self.cfg.max_steps)
            return
        self.step_changed.emit(self.step, self.cfg.max_steps)
        self.status.emit("第 %d/%d 步：读取页面…" % (self.step, self.cfg.max_steps))
        self._schedule(self._gather, 150)   # 先等当前加载/渲染稳定

    def _schedule(self, fn, delay_ms: int):
        self._pending = fn
        QTimer.singleShot(delay_ms, self._run_pending)

    def _run_pending(self):
        if not self.running:
            return
        if self.browser.is_loading():
            QTimer.singleShot(300, self._run_pending)
            return
        fn = self._pending
        self._pending = None
        if fn:
            fn()

    # ---------- 读取页面

    def _gather(self):
        if not self.running:
            return
        self.status.emit("第 %d/%d 步：解析 DOM 与截图…" % (self.step, self.cfg.max_steps))
        self.browser.js_async(JS_COLLECT, self._on_page_state, self._on_io_error)

    def _on_page_state(self, state):
        state = js_json(state)
        if not self.running:
            return
        if not state or not state.get("ok"):
            self._gather_fail = getattr(self, "_gather_fail", 0) + 1
            err = (state or {}).get("error") or "脚本返回空"
            if self._gather_fail < 3:
                self.log.emit("读取页面失败(%d/3)：%s，重试…" % (self._gather_fail, err), "warn")
                QTimer.singleShot(900, self._gather)
            else:
                self.log.emit("读取页面失败：%s" % err, "err")
                self._end(False, "页面无法读取：%s" % err)
            return
        self._gather_fail = 0
        if state.get("ready") not in (None, "complete"):
            self._ready_wait = getattr(self, "_ready_wait", 0) + 1
            if self._ready_wait <= 3:
                self.log.emit("页面尚未就绪(%s)，等待…" % state.get("ready"), "dim")
                QTimer.singleShot(600, self._gather)
                return
        self._ready_wait = 0
        self.page_state = state
        items = [i for i in state.get("items", []) if not i.get("disabled")]
        self.items = items[:110]
        self.index = {int(i["id"]): i for i in state.get("items", [])}
        self.log.emit("页面：%s | 候选元素 %d 个 | 滚动 %s/%s" % (
            (state.get("title") or "")[:40], len(state.get("items", [])),
            state.get("scroll", {}).get("y"), state.get("scroll", {}).get("h")), "info")
        # 给渲染/字体/图片一点时间落定，再截图（刚跳转的页面常出现半帧）
        step_now = self.step
        QTimer.singleShot(250, lambda: self._capture_and_ask(state, step_now))

    def _on_io_error(self, msg: str):
        if not self.running:
            return
        self.log.emit("浏览器调用失败：%s" % msg, "err")
        self._end(False, "浏览器调用失败：%s" % msg)

    def _capture_and_ask(self, state: dict, step_now: int):
        if not self.running or self.step != step_now:
            return
        self.browser.shot_async(lambda img: (self._save_raw(img),
                                             self._build_and_send(state, step_now, img))[1],
                                self._on_io_error)

    def _save_raw(self, img):
        try:
            self._raw_img = img.copy()
        except Exception:
            self._raw_img = img

    def _build_and_send(self, state: dict, step_now: int, img):
        if not self.running or self.step != step_now:
            return
        img = self.page_state_image(img)
        b64_clean = None
        if self.cfg.vision_mode == "hybrid":
            b64_clean = img_to_jpeg_b64(self.clean_image(self._raw_img), 82, self.cfg.max_image_width)
        path = ""
        if self.run_dir:
            img.save(str(self.run_dir / ("step_%02d.png" % self.step)))
            path = str(self.run_dir / ("step_%02d.png" % self.step))
            self._shots.append(path)
            if path:
                self.preview.emit(path)
        b64 = img_to_jpeg_b64(img, 82, self.cfg.max_image_width)

        url = state.get("url") or ""
        if self.history and url and url != self._last_url:
            self.history[-1] += " → 页面跳转到《%s》" % (state.get("title") or url)[:40]
        self._last_url = url
        advisories = []
        scrolls = sum(1 for h in self.history if " scroll " in h)
        if scrolls >= 4:
            advisories.append("- 你已经滚动 %d 次了；如果当前截图里已经有答案，直接 done。" % scrolls)
        if len(self.history) >= 6 and len({h.split(" → ")[0].split(". ", 1)[-1].split(" ")[0] for h in self.history[-6:]}) == 1:
            advisories.append("- 连续多步动作类型相同且页面没有跳转，换个思路或直接给出结论。")
        sy = (state.get("scroll") or {}).get("y") or 0
        if sy > 200:
            advisories.append("- 当前视口从页面 y=%d px 开始，不在顶部；若需要“第一条/最上面”的信息，先 scroll up。" % sy)
        prompt = build_user_prompt(self.task, state, self.items, self.cfg.vision_mode,
                                   self.history, advisories, self.note)
        if self.run_dir:
            (self.run_dir / ("step_%02d.prompt.txt" % self.step)).write_text(prompt, encoding="utf-8")
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        # 回放最近 N 步：图片 + 简短说明 + 当时的动作，放在当前请求前面，前缀稳定才能命中 prompt cache
        n_replay = max(0, int(self.cfg.replay_images or 0))
        for turn in self.shot_history[-n_replay:]:
            messages.append({"role": "user", "content": [
                {"type": "text", "text": turn["text"]},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + turn["img"], "detail": "high"}},
            ]})
            if turn.get("action"):
                messages.append({"role": "assistant", "content": turn["action"]})
        parts = [{"type": "text", "text": prompt},
                 {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64, "detail": "high"}}]
        if b64_clean:
            parts.append({"type": "text", "text": "图2：同一屏的原图（无框，用来看颜色/对号/进度环等状态）"})
            parts.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64_clean, "detail": "high"}})
        messages.append({"role": "user", "content": parts})
        self.shot_history.append({
            "step": self.step,
            "text": "第 %d 步 · 页面：%s" % (self.step, (state.get("title") or "")[:40]),
            "img": b64,
            "action": "",
        })
        self.shot_history = self.shot_history[-8:]
        if n_replay and len(self.shot_history) > 1:
            self.log.emit("回放最近 %d 步截图（多轮消息）" % min(n_replay, len(self.shot_history) - 1), "dim")

        self.status.emit("第 %d/%d 步：DeepSeek 规划点击区域…" % (self.step, self.cfg.max_steps))
        self._last_messages = messages
        self._parse_retry = 0
        self.client.ask(self.cfg, messages)

    def page_state_image(self, img: QImage) -> QImage:
        vp = self.page_state.get("viewport") or {}
        vw = vp.get("w") or img.width()
        vh = vp.get("h") or img.height()
        if self.cfg.vision_mode in ("annotated", "hybrid"):
            return annotate(img, self.items, vw, vh, self.cfg.max_image_width)
        if img.width() > self.cfg.max_image_width:
            img = img.scaledToWidth(self.cfg.max_image_width, Qt.SmoothTransformation)
        return img

    def clean_image(self, img: QImage) -> QImage:
        if img.width() > self.cfg.max_image_width:
            img = img.scaledToWidth(self.cfg.max_image_width, Qt.SmoothTransformation)
        return img

    # ---------- 模型返回

    def _on_model_done(self, payload: dict):
        if not self.running:
            return
        raw_content = payload.get("content", "") or ""
        act = parse_action(raw_content)
        # 模型偶尔返回空内容/不是 JSON（尤其刚刷新完页面那一拍）：原样再问一次，最多 2 次，
        # 别因为一次接口抽风就把整轮任务判死。
        if action_failed_to_parse(act):
            tries = getattr(self, "_parse_retry", 0)
            if tries < 2 and getattr(self, "_last_messages", None):
                self._parse_retry = tries + 1
                why = "空内容" if not raw_content.strip() else "返回不是 JSON"
                self.log.emit("模型%s（finish=%s，推理 %d 字），重试第 %d 次…" % (
                    why, payload.get("finish_reason") or "?", len(payload.get("reasoning") or ""), tries + 1), "warn")
                self.client.ask(self.cfg, self._last_messages)
                return
            self._end(False, "模型连续返回无法解析的内容（%s），已停止" % (
                "空内容" if not raw_content.strip() else "不是 JSON"))
            return
        if self.shot_history:
            self.shot_history[-1]["action"] = raw_content
        usage = payload.get("usage") or {}
        action = str(act.get("action", "")).lower().strip()
        thought = str(act.get("thought") or act.get("summary") or "")[:160]
        if action not in ALLOWED:
            self.log.emit("模型动作无效：%r（原始：%s）" % (action, payload.get("content", "")[:200]), "err")
            self._after(1200)
            return
        self.log.emit("思考：%s" % (thought or "-"), "model")
        note = str(act.get("note") or "").strip()
        if note and note != self.note:
            self.note = note[:500]
            self.log.emit("笔记：%s" % self.note[:120], "dim")
            if self.run_dir:
                try:
                    (self.run_dir / "note.txt").write_text(self.note, encoding="utf-8")
                except Exception:
                    pass
        self.log.emit("动作：%s %s" % (action, self._describe(act)), "model")
        if usage:
            hit = usage.get("prompt_cache_hit_tokens", 0) or 0
            miss = usage.get("prompt_cache_miss_tokens", 0) or 0
            self.log.emit("tokens=%s（推理 %s，cache 命中 %s / 未命中 %s）" % (
                usage.get("total_tokens", "?"),
                (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0),
                hit, miss), "dim")

        sig = json.dumps({k: act.get(k) for k in ("action", "id", "bbox", "text", "direction", "pages", "key")},
                         ensure_ascii=False, sort_keys=True)
        # 熔断只看“真会改变页面”的动作；speed/play/pause/seek/reload 是幂等的，
        # 重复设置倍速不该把整轮任务判死（上次 48 步就是这样被误杀的）
        if action in ("click", "type", "scroll", "key"):
            self.last_seen.append(sig)
            self.last_seen = self.last_seen[-3:]
            if len(self.last_seen) == 3 and len(set(self.last_seen)) == 1:
                if getattr(self, "_recover", 0) < 2:
                    self._recover = getattr(self, "_recover", 0) + 1
                    self.last_seen = []
                    self.log.emit("同一动作连续 3 次没进展 → 刷新续跑（第 %d 次）" % self._recover, "warn")
                    self.browser.reload()
                    self._after(3200)
                    return
                self._end(False, "同一动作连续 3 次没进展，刷新续跑也无效，已停止")
                return
            if len(set(self.last_seen)) > 1:
                self._recover = 0

        if action == "done":
            self._end(True, str(act.get("summary") or "任务完成"))
            return
        if action == "fail":
            self._end(False, str(act.get("summary") or "模型判断无法完成"))
            return
        if self.cfg.confirm_each and action in ("click", "type"):
            q = QMessageBox(QMessageBox.Question, "确认动作",
                            "下一步：%s\n%s\n\n是否执行？" % (action, self._describe(act)),
                            QMessageBox.Yes | QMessageBox.No, self.parent())
            if q.exec() != QMessageBox.Yes:
                self.log.emit("已跳过该动作", "warn")
                self._after(400)
                return
        self._execute(act)

    def _on_model_fail(self, msg: str):
        if not self.running:
            return
        self.log.emit("DeepSeek 调用失败：%s" % msg, "err")
        self._end(False, msg)

    def _describe(self, act: dict) -> str:
        if act.get("action") in ("done", "fail"):
            return str(act.get("summary") or "")[:120]
        bits = []
        if act.get("id") is not None:
            it = self.index.get(int(act["id"])) if str(act.get("id")).isdigit() else None
            bits.append("#%s%s" % (act["id"], (" " + it["label"][:24]) if it else ""))
        if act.get("bbox"):
            bits.append("bbox=%s" % act["bbox"])
        if act.get("text"):
            bits.append("text=%r" % str(act["text"])[:40])
        if act.get("enter"):
            bits.append("回车")
        if act.get("direction"):
            bits.append("%s %s屏" % (act["direction"], act.get("pages", 1)))
        if act.get("value") is not None:
            bits.append("值=%s" % act["value"])
        if act.get("key"):
            bits.append("键=%s" % act["key"])
        if act.get("action") == "wait":
            sec = act.get("seconds") or act.get("wait") or 1
            bits.append("%ss" % sec)
        elif act.get("seconds"):
            bits.append("%ss" % act["seconds"])
        return " ".join(bits) or "-"

    # ---------- 动作执行

    def _execute(self, act: dict):
        action = act["action"]
        th = str(act.get("thought") or "").strip()[:46]
        self.seq += 1
        # 用独立序号而不是步号：步号偶尔会重复（reload 等异步路径），模型会以为动作没执行
        line = "%d. %s %s" % (self.seq, action, self._describe(act))
        if th:
            line += " · 想法：" + th
        self.history.append(line)
        self.history = self.history[-30:]
        try:
            if action == "click":
                self._do_click(act)
            elif action == "type":
                self._do_type(act)
            elif action == "scroll":
                self._do_scroll(act)
            elif action == "key":
                self._do_key(act)
            elif action in ("play", "pause", "speed", "seek"):
                self._do_video(action, act)
            elif action == "reload":
                self.log.emit("刷新页面", "dim")
                self.browser.reload()
                QTimer.singleShot(2600, lambda: self.browser.js_async(
                    REVEAL_JS, lambda r: self._after(600), self._on_io_error))
            elif action == "back":
                self.log.emit("后退一页", "dim")
                self.browser.go_back()
            elif action == "wait":
                sec = act.get("seconds") or act.get("wait")
                if not sec:
                    # 模型常把时长写进 thought 却忘了给字段（上次连发 9 次 wait 1s）
                    sec = parse_duration(str(act.get("thought") or "")) or 1
                sec = max(0.3, min(3600.0, float(sec)))
                self.log.emit("等待 %s" % fmt_duration(sec), "dim")
                self._start_wait(int(sec * 1000))
        except Exception as exc:
            self.log.emit("执行异常：%s" % exc, "err")
            self._after(800)

    def _point_of(self, act: dict):
        """返回 CSS 像素坐标 (x, y)。"""
        aid = act.get("id")
        if aid is not None and str(aid).strip() not in ("", "null", "None"):
            try:
                it = self.index.get(int(aid))
            except Exception:
                it = None
            if it:
                return float(it["cx"]), float(it["cy"]), it
        bbox = act.get("bbox")
        # bbox 四种写法都要扛住：归一化点 / 归一化框[4] / CSS 像素点 / CSS 像素框[4]
        if bbox:
            try:
                vals = [float(v) for v in (bbox if isinstance(bbox, (list, tuple)) else [bbox])]
            except Exception:
                vals = []
            vw = self.page_state.get("viewport", {}).get("w", 1200)
            vh = self.page_state.get("viewport", {}).get("h", 800)
            x = y = None
            if len(vals) == 2:
                x, y = vals
                if max(x, y) <= 1000:                      # 归一化点
                    x, y = x / 1000.0 * vw, y / 1000.0 * vh
            elif len(vals) >= 4:
                x1, y1, x2, y2 = vals[:4]
                if max(vals[:4]) <= 1000:                  # 归一化框
                    x = (x1 + x2) / 2.0 / 1000.0 * vw
                    y = (y1 + y2) / 2.0 / 1000.0 * vh
                else:                                      # 当成 CSS 像素框
                    x = (x1 + x2) / 2.0
                    y = (y1 + y2) / 2.0
            if x is not None and y is not None:
                x = min(max(x, 2), vw - 3)
                y = min(max(y, 2), vh - 3)
                return x, y, None
        return None, None, None

    def _do_click(self, act: dict):
        x, y, it = self._point_of(act)
        if x is None:
            self.log.emit("没有可点击目标（无 id 也无 bbox）", "err")
            self._after(800)
            return
        if it:
            jx = min(4.0, max(0.0, (it.get("w") or 0) * 0.2))
            jy = min(4.0, max(0.0, (it.get("h") or 0) * 0.2))
            x += random.uniform(-jx, jx)
            y += random.uniform(-jy, jy)
        self.status.emit("第 %d 步：点击 (%.0f, %.0f)" % (self.step, x, y))
        self._url_before_click = self.page_state.get("url") or self.browser.current_url()
        self.browser.click_async(x, y,
                                 lambda ok: QTimer.singleShot(200, lambda: self._verify_click(x, y, it, act)),
                                 self._on_io_error)

    def _verify_click(self, x: float, y: float, it, act=None):
        if not self.running:
            return

        def cb(res):
            data = js_json(res) or {}
            if not self.running:
                return
            down = data.get("down") or {}
            hit = bool(down) and abs(float(down.get("x", -99)) - x) <= 6 and abs(float(down.get("y", -99)) - y) <= 6
            label = ("[" + it["label"][:26] + "] ") if it else ""
            url_now = self.browser.current_url()
            navigated = bool(url_now) and url_now != getattr(self, "_url_before_click", "")
            if hit:
                self.log.emit("视觉点击命中 %s(%.0f, %.0f)" % (label, x, y), "ok")
                # 弹题选项/关闭按钮点完，视频通常停在暂停，这里顺手恢复，省掉「答完忘了 play」
                if it and re.search(r"(对|错|确定|关闭|提交|下一题|答题|继续)", str(it.get("label") or "")):
                    self.browser.js_async(
                        "(() => { let n = 0; for (const v of document.querySelectorAll('video')) {"
                        " if (v.paused && !v.ended) { try { v.play(); n++; } catch (e) {} } }"
                        " return n ? 'resume:' + n : 'noop'; })()",
                        lambda r2: self._after_action(act or {}), self._on_io_error)
                    return
                self._after_action(act or {})
            elif not data.get("hasProbe", True) or navigated:
                self.log.emit("点击已生效，页面已%s" % ("跳转" if navigated else "重新加载"), "ok")
                self._after_action(act or {})
            else:
                self.log.emit("点击未到达页面，改用 DOM 事件点击", "warn")
                self.browser.js_async(js_click(x, y),
                                      lambda r: self._report_hit(x, y, act), self._on_io_error)
        self.browser.js_async(JS_PROBE, cb, self._on_io_error)

    def _report_hit(self, x, y, act):
        """点空时把「这个坐标下面到底是什么」记一笔，模型才知道自己点歪了。"""
        js = ("(() => { const e = document.elementFromPoint(%d, %d); if (!e) return 'none';"
              " const t = (e.innerText || e.value || e.getAttribute('aria-label') || '')"
              "   .replace(/\\s+/g, ' ').trim().slice(0, 40);"
              " return e.tagName.toLowerCase() + '|' + t; })()") % (int(x), int(y))

        def cb(res):
            txt = str(res or "").strip().strip('"')
            if txt and txt != "none":
                tag, _, label = txt.partition("|")
                self.history.append("   ↳ 该坐标实际落在：%s「%s」" % (tag, label))
                self.log.emit("点空：坐标下面是 %s「%s」" % (tag, label[:20]), "warn")
            self._after_action(act or {})

        self.browser.js_async(js, cb, self._on_io_error)

    def _do_type(self, act: dict):
        text = "" if act.get("text") is None else str(act.get("text"))
        aid = act.get("id")
        el_id = None
        try:
            if aid is not None and str(aid).strip() not in ("", "null", "None"):
                el_id = int(aid)
        except Exception:
            el_id = None
        if el_id is None:
            # 纯视觉模式：先点到目标框，再按坐标把文字写进去（不依赖窗口焦点）
            x, y, it = self._point_of(act)
            if x is not None:
                self.browser.click_async(
                    x, y, lambda ok: QTimer.singleShot(220, lambda: self._type_keys(x, y, text, act)),
                    self._on_io_error)
            else:
                self.log.emit("type 缺少 id 与 bbox", "err")
                self._after(600)
            return
        self.status.emit("第 %d 步：输入文字" % self.step)
        self.browser.js_async(js_type(el_id, text),
                              lambda r: self._on_typed(text, el_id, act, r), self._on_io_error)

    def _on_typed(self, text: str, el_id: int, act: dict, res=None):
        self.status.emit("第 %d 步：已输入，等待页面响应" % self.step)
        if res in ("ok", "select-ok"):
            self.log.emit("已写入 %r -> #%s" % (text[:30], el_id), "ok")
        else:
            self.log.emit("写入可能失败（%s）：%r -> #%s" % (res, text[:30], el_id), "warn")
        if act.get("enter"):
            self.browser.key_async("Enter",
                                   lambda r: self._after_action(act, 500),
                                   self._on_io_error)
        else:
            self._after_action(act)

    def _read_value(self, el_id: int, then):
        self.browser.js_async(
            "(() => { const el = document.querySelector('[data-wp-id=\"%d\"]');"
            " return el ? String(el.value !== undefined ? el.value : el.textContent).slice(0,60) : null; })()"
            % el_id, then, self._on_io_error)

    def _type_keys(self, x: float, y: float, text: str, act: dict):
        """纯视觉模式：点完输入框后，按坐标定位元素写值，再用 CDP 补一次按键。"""
        def done(res):
            if res != "ok":
                # 不是标准输入框（富文本编辑器等），退回 CDP insertText
                self.browser.type_async(text, bool(act.get("enter")),
                                        lambda ok: (self.log.emit("CDP 输入 %r" % text[:30], "ok"),
                                                    self._after_action(act, 300))[1],
                                        self._on_io_error)
                return
            self.log.emit("输入 %r" % text[:30], "ok")
            if act.get("enter"):
                self.browser.key_async("Enter", lambda r: self._after_action(act, 400),
                                       self._on_io_error)
            else:
                self._after_action(act, 200)
        self.browser.js_async(js_type_at(x, y, text), done, self._on_io_error)

    def _pick_video(self, act: dict) -> int:
        """一页多个视频时：act["video"] 指定第几个（1 起）；没写就挑视口里没播完的那个。"""
        v = act.get("video")
        if v:
            try:
                return max(1, int(v))
            except Exception:
                pass
        vids = (self.page_state or {}).get("videos") or []
        for vv in vids:
            if vv.get("inView", True) and not vv.get("ended"):
                return int(vv.get("i") or 1)
        for vv in vids:
            if vv.get("inView", True):
                return int(vv.get("i") or 1)
        return 1

    def _do_video(self, action: str, act: dict):
        """直接控制 <video>：原生控制条没有 DOM，别让模型去点。"""
        vid = self._pick_video(act)
        head = _vid_js("(() => { const v = document.querySelector('video'); if (!v) return 'no-video';", vid)
        if action == "speed":
            rate = max(0.25, min(4.0, float(act.get("value") or act.get("rate") or 1.5)))
            self._do_speed_ui(rate, vid)
            return
        if action == "play":
            js = head + " try { v.play(); } catch (e) { return 'err:' + e; } return 'play'; })()"
        elif action == "pause":
            js = head + " v.pause(); return 'pause'; })()"
        else:
            t = max(0.0, float(act.get("value") or act.get("seconds") or 0))
            js = (head + " v.currentTime = %s; return 'seek:' + v.currentTime; })()") % t
        self.status.emit("第 %d 步：视频 %s" % (self.step, action))
        wait_ms = max(500, min(3000, int((float(act.get("wait") or 1)) * 1000)))
        self.browser.js_async(js, lambda r: (self.log.emit("视频 → %s" % (str(r)[:60]), "dim"),
                                             self._after(wait_ms)),
                              self._on_io_error)

    def _do_speed_ui(self, rate: float, vid: int = 1, attempt: int = 1):
        """倍速只走点击：点播放器上的倍速按钮（1.00x / X 1.0）→ 点菜单里最接近目标的那一档。
        绝不用视频 API 改 playbackRate（站点按自己认的倍速记进度）。

        优学院（mediaelement.js）实测：档位是 <li><input type=radio><label>1.50x</label></li>，
        label 没有 for，而且被 mejs__overlay 盖住 —— 坐标点击全点在遮罩上；
        必须对 label 本身发 DOM click（label.click() 会触发 mejs 的 change）。
        所以：档位被遮挡就直接走控件点击；没被遮挡先坐标点，失败再退回控件点击。"""
        self.status.emit("第 %d 步：倍速（点界面）" % self.step)
        # 整个「点倍速按钮 → 点档位」期间冻结虚拟鼠标微动（微动会把菜单晃没）
        try:
            self.browser.hold_mouse(True)
        except Exception:
            pass

        def release():
            try:
                self.browser.hold_mouse(False)
            except Exception:
                pass

        def fail(msg):
            release()
            self.log.emit(msg, "warn")
            self._after(700)

        def read_rate(cb):
            self.browser.js_async(
                _vid_js("(() => { const v = document.querySelector('video');"
                        " return v ? (Math.round(v.playbackRate * 100) / 100) : 0; })()", vid),
                cb, self._on_io_error)

        def finish(rvf, how):
            release()
            self.log.emit("倍速 → %s（%s）" % (rvf, how), "ok")
            self._after(800)

        def after_verify(rv):
            try:
                rvf = float(rv or 0)
            except Exception:
                rvf = 0.0
            if rvf and abs(rvf - rate) < 0.06:
                finish(rvf, "点界面")
            elif attempt < 2:
                self.log.emit("倍速没生效（当前 %s，目标 %.2f），换一种点法再来" % (rvf, rate), "warn")
                QTimer.singleShot(400, lambda: self._do_speed_ui(rate, vid, attempt + 1))
            else:
                self.log.emit("倍速两种点法都没生效（当前 %s），先用着" % rvf, "warn")
                self.browser.js_async(_vid_js(SPEED_DIAG_JS, vid), lambda r: (self.log.emit(
                    "倍速诊断：" + str(r)[:600], "warn"), release(), self._after(800)),
                    self._on_io_error)

        def dom_click():
            """对站点自己的倍速档位（label / radio）发 DOM click。"""
            def after_dom(r2):
                info2 = js_json(r2) or {}
                self.log.emit("控件点击 %s「%s」→ rate %s" % (
                    info2.get("tag"), info2.get("clicked"), info2.get("rate")), "dim")
                def after_read(r3):
                    rv = js_json(r3)
                    try:
                        rvf = float(rv or 0)
                    except Exception:
                        rvf = 0.0
                    if rvf and abs(rvf - rate) < 0.06:
                        finish(rvf, "控件点击")
                    elif attempt < 2:
                        self.log.emit("控件点击没生效（当前 %s），再来一轮" % rvf, "warn")
                        QTimer.singleShot(400, lambda: self._do_speed_ui(rate, vid, attempt + 1))
                    else:
                        after_verify(rvf)
                QTimer.singleShot(500, lambda: read_rate(after_read))

            self.browser.js_async(_vid_js(RATE_CLICK_JS % rate, vid), after_dom, self._on_io_error)

        def after_pick(res):
            info = js_json(res)
            if not info:
                fail("倍速菜单里没找到 %.2fx 这一档（菜单可能没展开）" % rate)
                return
            covered = bool(info.get("covered"))
            self.log.emit("菜单档位 %s @ (%.0f,%.0f)%s" % (
                info.get("text"), info["x"], info["y"], "（被遮挡）" if covered else ""), "dim")
            # 第一轮：被遮挡就直接点控件；没被遮挡先坐标点。第二轮：无条件先点控件
            if covered or attempt >= 2:
                dom_click()
                return

            def clicked(ok):
                QTimer.singleShot(350, lambda: read_rate(after_verify))

            self.browser.click_async(info["x"], info["y"], clicked, self._on_io_error)

        def after_open(res):
            info = js_json(res)
            if not info:
                fail("没找到播放器上的倍速按钮（界面上的 1.0x / 倍速）")
                return
            self.log.emit("点倍速按钮 %s @ (%.0f,%.0f)" % (info.get("text"), info["x"], info["y"]), "dim")
            self.browser.click_async(
                info["x"], info["y"],
                lambda ok: QTimer.singleShot(800, lambda: self.browser.js_async(
                    _vid_js(RATE_ITEM_JS % rate, vid), after_pick, self._on_io_error)),
                self._on_io_error)

        self.browser.js_async(_vid_js(SPEED_BTN_JS, vid), after_open, self._on_io_error)

    def _do_scroll(self, act: dict):
        direction = str(act.get("direction") or "down")
        pages = float(act.get("pages") or 1)
        pages = max(0.2, min(5.0, pages))
        x, y, it = self._point_of(act)
        if x is not None:
            # 窄容器（目录可视高 676px）不能按 600px/屏 滚，一次就翻过头，模型会来回找
            unit = 600.0
            if it and it.get("h"):
                unit = max(120.0, min(900.0, float(it["h"]) * 0.8))
                pages = min(pages, 3.0)
            dy = (1 if direction != "up" else -1) * pages * unit
            label = ("[" + it["label"][:20] + "] ") if it else ""
            self.browser.wheel_async(
                x, y, dy,
                lambda ok: (self.log.emit("在 %s(%.0f,%.0f) 发滚轮 %+.0f" % (label, x, y, dy), "dim"),
                            self._after_action(act))[1],
                self._on_io_error)
            self.status.emit("第 %d 步：滚动（目标区域）" % self.step)
            return
        self.browser.js_async(js_scroll_px(direction, pages),
                              lambda r: (self.log.emit("滚动到 y=%s" % (js_json(r) or {}).get("y"), "dim"),
                                         self._after_action(act)),
                              self._on_io_error)
        self.status.emit("第 %d 步：滚动整页" % self.step)

    def _do_key(self, act: dict):
        key = str(act.get("key") or "Enter")
        aid = act.get("id")
        el_id = None
        try:
            if aid is not None and str(aid).strip() not in ("", "null", "None"):
                el_id = int(aid)
        except Exception:
            el_id = None
        self.browser.js_async(js_press(key, el_id, False),
                              lambda r: self.browser.key_async(
                                  key, lambda k: self._after_action(act), self._on_io_error),
                              self._on_io_error)
        self.log.emit("按键 %s" % key, "dim")

    def _delay_for(self, act: dict) -> int:
        """优先用模型给的 wait；没给或关掉“自动等待”时用兜底值。"""
        if self.cfg.auto_wait:
            try:
                sec = float(act.get("wait"))
            except (TypeError, ValueError):
                sec = None
            if sec is not None:
                sec = max(0.3, min(3600.0, sec))
                if sec < 300:
                    sec = max(0.3, sec * random.uniform(0.85, 1.15))   # 别每一步都精确一样
                self.log.emit("等 %s（模型判断）" % fmt_duration(sec), "dim")
                return int(sec * 1000)
        return int(self.cfg.step_delay_ms * random.uniform(0.7, 1.35))

    def _after_action(self, act: dict, extra_ms: int = 0):
        """动作后等待：如果触发了跳转，先等加载完成，再补模型要求的稳定时间。"""
        if not self.running:
            return
        base = self._delay_for(act) + extra_ms
        if self.browser.is_loading():
            self._wait_load_then(base, 0)
        else:
            self._start_wait(base)

    def _wait_load_then(self, base_ms: int, tries: int):
        if not self.running:
            return
        if self.browser.is_loading() and tries < 100:
            QTimer.singleShot(200, lambda: self._wait_load_then(base_ms, tries + 1))
            return
        # 页面已加载完：短等待收敛一下，长等待（蹲点/冷却）原样保留
        settle = base_ms if base_ms > 5000 else min(base_ms, 1500) + 300
        self._start_wait(settle)

    def _watch_poll(self):
        if not self.running:
            return
        self.browser.js_async("JSON.stringify(window.%s || null)" % stealth.WATCH,
                              self._on_watch, lambda e: None)

    def _on_page_changed(self, kind: str):
        if kind == "native":
            self._wake("原生弹窗（已自动确认）")

    def _on_watch(self, raw):
        w = js_json(raw)
        if not isinstance(w, dict):
            return
        n = int(w.get("n") or 0)
        if n <= self._watch_seen:
            return
        first = self._watch_seen < 0
        self._watch_seen = n
        if first:
            return
        kind = str(w.get("kind") or "")
        if kind not in ("dialog", "video_end", "video_error", "nav", "native"):
            return
        self._wake("页面变化（%s）" % kind)

    def _wake(self, why: str):
        """页面发生显著变化时打断等待，立刻重新看一屏。"""
        if not self.running:
            return
        left = getattr(self, "_wait_until", 0.0) - time.time()
        if left > 0.5:
            self._wait_id += 1
            self._wait_until = 0.0
            self.log.emit("%s，提前唤醒（原剩 %s）" % (why, fmt_duration(left)), "warn")
            self.wait_end.emit()
            self._gather()
        else:
            self._wake_pending = True

    def _start_wait(self, ms: int):
        """开始等待；超过 30 秒时在状态栏显示剩余时间，点“停止”可立即中断。"""
        if not self.running:
            return
        ms = max(0, int(ms))
        self._wait_until = time.time() + ms / 1000.0
        if ms >= 1000:
            self.wait_started.emit(ms / 1000.0)
            self.status.emit("等待 %s…（可点“停止”中断）" % fmt_duration(ms / 1000.0))
            self._tick_wait()
        self._wait_id += 1
        wid = self._wait_id
        QTimer.singleShot(ms, lambda: self._advance_if(wid))

    def _advance_if(self, wid: int):
        if wid != self._wait_id:
            return                      # 已被提前唤醒，这次定时器作废
        self._advance()

    def _tick_wait(self):
        if not self.running:
            self.wait_end.emit()
            return
        left = getattr(self, "_wait_until", 0.0) - time.time()
        if left <= 0:
            return
        self.wait_tick.emit(left)
        self.status.emit("等待中…剩余 %s" % fmt_duration(left))
        QTimer.singleShot(1000, self._tick_wait)

    def _after(self, delay_ms: int):
        if not self.running:
            return
        if getattr(self, "_wake_pending", False):
            self._wake_pending = False
            delay_ms = min(delay_ms, 150)      # 页面刚变过，别再等
        self._next_at = time.time() + delay_ms / 1000.0
        QTimer.singleShot(int(delay_ms), self._advance)

    # ---------- 结束

    def _end(self, ok: bool, msg: str):
        if not self.running and not ok:
            return
        self.running = False
        try:
            self._watch_timer.stop()
        except Exception:
            pass
        self.wait_end.emit()
        self.client.cancel()
        self.status.emit(("完成" if ok else "失败") + "：" + msg)
        self.log.emit(("【完成】" if ok else "【失败】") + msg, "ok" if ok else "err")
        self.log.emit("用时 %.1fs，共 %d 步" % (time.time() - self._t0, max(0, self.step)), "dim")
        if self.run_dir:
            try:
                (self.run_dir / "result.txt").write_text(
                    ("%s\n%s\n步数=%d\n" % ("OK" if ok else "FAIL", msg, self.step)), encoding="utf-8")
            except Exception:
                pass
        self.finished.emit(ok, msg)
