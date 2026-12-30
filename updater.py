# -*- coding: utf-8 -*-
"""WebAssistant 自动更新。

发布结构（GitHub Releases）：
    tag:   v1.0.0
    资产:  WebAssistant-1.0.0.zip   —— 解压后是程序目录内容（WebAssistant.exe、_internal、使用说明.txt），不含源码

更新流程：
    1. 启动时（或手动点「检查更新」）请求 GitHub API 的 releases/latest
    2. 版本号比当前新 → 下载资产（渠道可选：GitHub 直连 / xget 镜像 / 自定义前缀）
    3. 解压到 %LOCALAPPDATA%\\WebAssistant\\update\\new
    4. 写 apply.bat：杀 WebAssistant.exe → robocopy 覆盖 → 重新启动
    5. 程序退出，bat 接管
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

APP_VERSION = "1.4.2"
REPO = "nebula23636/WebAssisant"
API_LATEST = "https://api.github.com/repos/%s/releases/latest" % REPO
ASSET_PREFIX = "WebAssistant"

# 更新渠道：base 用来把 https://github.com/<repo>/releases/download/... 换成镜像地址
CHANNELS = {
    "xget": "https://xget.xi-xu.me/gh/%s/releases/download/" % REPO,
    "github": "https://github.com/%s/releases/download/" % REPO,
}
CHANNEL_LABELS = {"xget": "xget 镜像（国内可用）", "github": "GitHub 直连"}

UA = "WebAssistant-Updater/1.0"


def ver_tuple(v: str):
    out = []
    for p in str(v).lstrip("vV").split("."):
        num = ""
        for ch in p:
            if ch.isdigit():
                num += ch
            else:
                break
        out.append(int(num) if num else 0)
    while len(out) < 3:
        out.append(0)
    return tuple(out[:4])


def _get_json(url: str, timeout: float = 12.0) -> dict:
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def check_latest(timeout: float = 12.0) -> dict:
    """返回 {ok, version, tag, assets, error}；assets 是 [{name, size, url}]。"""
    try:
        d = _get_json(API_LATEST, timeout)
    except Exception as exc:
        return {"ok": False, "error": "查询 GitHub Releases 失败：%s" % str(exc)[:120]}
    tag = d.get("tag_name") or ""
    assets = []
    for a in d.get("assets") or []:
        assets.append({
            "name": a.get("name") or "",
            "size": a.get("size") or 0,
            "url": a.get("browser_download_url") or "",
        })
    return {"ok": True, "version": tag.lstrip("vV"), "tag": tag, "assets": assets,
            "published": d.get("published_at") or "", "notes": d.get("body") or ""}


def pick_asset(info: dict) -> dict | None:
    """挑 WebAssistant 的 zip 资产。"""
    cands = [a for a in info.get("assets") or [] if a["name"].lower().endswith(".zip")
             and a["name"].lower().startswith(ASSET_PREFIX.lower())]
    if not cands:
        cands = [a for a in info.get("assets") or [] if a["name"].lower().endswith(".zip")]
    return cands[0] if cands else None


def asset_url(asset: dict, tag: str, channel: str = "xget") -> str:
    """按渠道把资产地址换成直连或镜像。"""
    if channel == "github":
        return asset["url"]
    base = CHANNELS.get(channel) or CHANNELS["xget"]
    name = asset["name"]
    if not tag:
        return base.replace("/releases/download/", "/releases/latest/download/") + name
    return base + tag + "/" + name


def download(url: str, dest: Path, progress=None, timeout: float = 60.0) -> Path:
    """下载（带进度回调 progress(done, total)）。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            buf = r.read(256 * 1024)
            if not buf:
                break
            f.write(buf)
            done += len(buf)
            if progress:
                try:
                    progress(done, total)
                except Exception:
                    pass
    return dest


def update_dir() -> Path:
    try:
        from paths import user_dir
        base = user_dir() / "update"
    except Exception:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "WebAssistant" / "update"
    base.mkdir(parents=True, exist_ok=True)
    return base


def prepare(zip_path: Path) -> Path:
    """把 zip 解压到 update/new（先清空旧内容）。"""
    new_dir = update_dir() / "new"
    if new_dir.exists():
        shutil.rmtree(new_dir, ignore_errors=True)
    new_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        # 如果压缩包里多套了一层目录（WebAssistant/xxx），剥掉这层
        prefix = ""
        parts = names[0].split("/") if names else []
        if parts and all(n.startswith(parts[0] + "/") for n in names if n.strip()):
            prefix = parts[0] + "/"
        for n in names:
            rel = n[len(prefix):] if prefix and n.startswith(prefix) else n
            if not rel or rel.endswith("/"):
                continue
            target = new_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(n) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
    return new_dir


def install_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def spawn_apply(new_dir: Path, install: Path) -> Path:
    """写 apply.bat 并脱离启动（它等主进程退掉后覆盖文件并重启程序）。

    注意：这里不能用 Python 的 % 格式化拼 bat —— 批处理里的 %date% / %time% /
    %~dp0 会被 Python 当成格式占位符（%d 报 "a real number is required"）。
    """
    bat = update_dir() / "apply.bat"
    exe = install / "WebAssistant.exe"
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        'echo [apply] start > "%~dp0apply.log"',
        "taskkill /F /IM WebAssistant.exe >nul 2>nul",
        "timeout /t 2 /nobreak >nul",
        'robocopy "%s" "%s" /E /IS /IT /NFL /NDL /NJH /NJS /NC /NS /NP >> "%%~dp0apply.log" 2>&1'
        % (str(new_dir), str(install)),
        'echo [apply] robocopy rc=%ERRORLEVEL% >> "%~dp0apply.log"',
        'start "" "%s"' % str(exe),
        'echo [apply] restarted >> "%~dp0apply.log"',
    ]
    bat.write_text("\n".join(lines) + "\r\n", encoding="utf-8")
    flags = 0x00000008 | 0x08000000        # DETACHED_PROCESS | CREATE_NO_WINDOW
    subprocess.Popen(["cmd", "/c", str(bat)], creationflags=flags, close_fds=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    return bat
