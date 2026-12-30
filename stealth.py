# -*- coding: utf-8 -*-
"""反检测公共常量：注入页面的全局名/属性名加随机后缀，避免固定 "__wp*" 被按名字扫出来。

每次启动随机 6 位十六进制（每个进程不同）：
    WATCH   页面变化监视器（browser.py 注入，core.py 轮询）
    PROBE   点击命中探针（core.py JS_COLLECT 注入 / JS_PROBE 读取）
    KEEP_CTL / KEEP_CSS   保持视频控制条常显用的 interval id / style 元素 id
"""
from __future__ import annotations

import secrets

_TAG = secrets.token_hex(3)
WATCH = "__w%s_w" % _TAG
PROBE = "__w%s_p" % _TAG
KEEP_CTL = "__w%s_k" % _TAG
KEEP_CSS = "__w%s_c" % _TAG
OPEN_SHIM = "__w%s_o" % _TAG     # window.open 垫片标记
OPENED = "__w%s_u" % _TAG        # 最近一次 window.open 的地址（调试用）
SHIM_ERR = "__w%s_e" % _TAG      # 垫片写表单失败时的错误
FROM_URL = "__w%s_f" % _TAG      # sessionStorage 里记的“作业/考试列表”地址
