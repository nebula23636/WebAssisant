# -*- coding: utf-8 -*-
"""数据目录解析：设置 / cookie / 运行记录 / 浏览器 profile 都放这儿。

默认在 %LOCALAPPDATA%\\WebAssistant；想换地方按下面优先级来：

    1. 环境变量  WEBASSISTANT_DATA_DIR
    2. 程序目录下的 data_dir.txt（第一行写目录路径；界面上的「数据目录」按钮就是改这个文件）
    3. %LOCALAPPDATA%\\WebAssistant（默认）

数据目录里的内容：
    settings.json     界面设置、API Key
    data/cookies.json 登录态（cookie）
    data/wv2/         WebView2 的浏览器 profile（缓存、存储；可重建）
    runs/             每次运行的截图 / 提示词 / 日志
    update/           自动更新下载的包
    backup/           Edge 同步时的备份
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def app_dir() -> Path:
    """程序目录（打包后是 exe 所在目录；源码运行时是源码目录）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def config_file() -> Path:
    """数据目录配置文件：程序目录下的 data_dir.txt。"""
    return app_dir() / "data_dir.txt"


def default_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if base:
        return Path(base) / "WebAssistant"
    return Path.home() / ".webpilot"


def legacy_dir() -> Path:
    """改名前的默认目录（WebPilot）。"""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if base:
        return Path(base) / "WebPilot"
    return Path.home() / ".webpilot"


def user_dir() -> Path:
    env = (os.environ.get("WEBASSISTANT_DATA_DIR", "") or os.environ.get("WEBPILOT_DATA_DIR", "")).strip()
    if env:
        return Path(env).expanduser()
    cf = config_file()
    try:
        if cf.exists():
            lines = cf.read_text(encoding="utf-8", errors="ignore").splitlines()
            for ln in lines:
                ln = ln.strip()
                if ln and not ln.startswith("#"):
                    return Path(ln).expanduser()
    except Exception:
        pass
    return default_dir()


def source() -> str:
    """当前数据目录是从哪儿来的：env / file / default（界面显示用）。"""
    if os.environ.get("WEBASSISTANT_DATA_DIR", "").strip():
        return "env"
    cf = config_file()
    try:
        if cf.exists():
            for ln in cf.read_text(encoding="utf-8", errors="ignore").splitlines():
                if ln.strip() and not ln.strip().startswith("#"):
                    return "file"
    except Exception:
        pass
    return "default"


def save_data_dir(path: str | None) -> None:
    """写/清 data_dir.txt（path=None 表示恢复默认，删掉配置文件）。"""
    cf = config_file()
    if not path:
        try:
            cf.unlink()
        except FileNotFoundError:
            pass
        return
    cf.write_text(str(Path(path).expanduser().resolve()) + "\n", encoding="utf-8")


# ---- 旧版界面（方舟 UI）沿用的常量名 ----------------------------------------
HOME = user_dir()
DATA_DIR = HOME / "data"
SETTINGS = HOME / "settings.json"
RUNS = HOME / "runs"
PROFILE = DATA_DIR / "wv2"
CONFIG_FILE = config_file()
APP_DIR = app_dir()
COOKIES = DATA_DIR / "cookies.json"
