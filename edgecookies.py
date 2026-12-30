# -*- coding: utf-8 -*-
"""从本机 Edge 的 v20 cookie 里取登录态：用 Edge 自己（msedge.exe）配临时 profile 启动，
连它的 CDP 端口用 Storage.getCookies 拿明文 cookie。

为什么绕这么大一圈：Edge 127+ 的 cookie 是 v20（App-Bound 加密），密钥只有 msedge.exe
找 Elevation Service 才能解开；Python / WebView2 都解不开（实测复制 Cookies+Local State 进
WebView2 后一条都读不到）。所以让 msedge.exe 自己来解。

流程：
1) 结束正在运行的 Edge（含后台进程）——用户点按钮时确认过；
2) 把 Edge 的 Local State + <profile>/Network/Cookies 拷到临时目录；
3) 用这个临时 profile 启动 msedge.exe --remote-debugging-port=9222（不碰用户真实配置）；
4) CDP Storage.getCookies 拿全部 cookie（已经是明文）；
5) 关掉临时 Edge、删临时目录。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request
import winreg
from pathlib import Path

EDGE_USER_DATA = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Edge" / "User Data"
PORT = 9222


def find_edge() -> str | None:
    """找 msedge.exe（注册表 → 常见安装路径）。"""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe") as k:
            v, _ = winreg.QueryValueEx(k, None)
            if v and Path(v).exists():
                return v
    except Exception:
        pass
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if Path(p).exists():
            return p
    return None


def edge_running() -> bool:
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq msedge.exe", "/NH"],
                             capture_output=True, timeout=8).stdout
        return b"msedge" in out.lower()
    except Exception:
        return False


def kill_edge() -> None:
    subprocess.run(["taskkill", "/F", "/IM", "msedge.exe"], capture_output=True, timeout=15)


def pick_profile() -> str | None:
    """挑 cookie 库最新的那个 profile（Default / Profile 1 …）。"""
    best, best_t = None, 0
    for name in ("Default", "Profile 1", "Profile 2", "Profile 3", "Profile 4"):
        db = EDGE_USER_DATA / name / "Network" / "Cookies"
        if db.exists():
            t = db.stat().st_mtime
            if t > best_t:
                best, best_t = name, t
    return best


def _wait_port(port: int, timeout: float = 40.0) -> dict | None:
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/json/version" % port, timeout=2) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception:
            time.sleep(0.7)
    return None


def pull_cookies(port: int = PORT, profile: str | None = None, timeout: float = 45.0) -> tuple[list[dict], str]:
    """启动临时 Edge，拿 cookie。返回 (cookies, 说明/错误)。"""
    edge = find_edge()
    if not edge:
        return [], "没找到 msedge.exe"
    if not EDGE_USER_DATA.exists():
        return [], "没找到 Edge 用户数据目录"
    profile = profile or pick_profile()
    if not profile:
        return [], "Edge 里没有可用的 profile"
    cookie_db = EDGE_USER_DATA / profile / "Network" / "Cookies"
    local_state = EDGE_USER_DATA / "Local State"
    if not cookie_db.exists():
        return [], "没找到 Edge cookie 库"

    tmp = Path(tempfile.mkdtemp(prefix="wp_edge_sync_"))
    prof_dir = tmp / profile / "Network"
    prof_dir.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copy2(local_state, tmp / "Local State")
        shutil.copy2(cookie_db, prof_dir / "Cookies")
        for extra in ("Cookies-journal", "Cookies-wal", "Cookies-shm"):
            src = cookie_db.parent / extra
            if src.exists():
                try:
                    shutil.copy2(src, prof_dir / extra)
                except Exception:
                    pass
    except Exception as exc:
        shutil.rmtree(tmp, ignore_errors=True)
        return [], "复制 Edge 配置失败：%s" % str(exc)[:80]

    proc = None
    try:
        args = [edge, "--user-data-dir=" + str(tmp), "--profile-directory=" + profile,
                "--remote-debugging-port=%d" % port, "--no-first-run", "--no-default-browser-check",
                "--disable-features=msEdgeFirstRun,msEdgeOnRamp", "--window-size=420,320",
                "--window-position=-2400,-2400", "about:blank"]
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ver = _wait_port(port, timeout)
        if not ver:
            return [], "临时 Edge 的调试端口没起来（可能被安全策略拦了）"
        ws_url = ver.get("webSocketDebuggerUrl")
        if not ws_url:
            return [], "调试端口没返回 websocket 地址"

        import websocket  # 项目已装 websocket-client
        ws = websocket.create_connection(ws_url, timeout=25, max_size=128 * 1024 * 1024)
        try:
            ws.send(json.dumps({"id": 1, "method": "Storage.getCookies", "params": {}}))
            while True:
                m = json.loads(ws.recv())
                if m.get("id") == 1:
                    cookies = (m.get("result") or {}).get("cookies") or []
                    break
        finally:
            try:
                ws.close()
            except Exception:
                pass
        return cookies, "ok（profile=%s）" % profile
    except Exception as exc:
        return [], "取 cookie 失败：%s" % str(exc)[:100]
    finally:
        try:
            if proc:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                               capture_output=True, timeout=15)
        except Exception:
            pass
        try:
            kill_edge()
        except Exception:
            pass
        time.sleep(0.5)
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- 一键：临时关 App-Bound → 读 → 恢复

ABE_KEY = r"Software\Policies\Microsoft\Edge"
ABE_VAL = "ApplicationBoundEncryptionEnabled"


def edge_window_open() -> bool:
    """有没有可见的 Edge 窗口（最小化也算开着）。"""
    import ctypes
    import ctypes.wintypes as wt
    try:
        u = ctypes.windll.user32
        found = [False]
        PROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

        def cb(hwnd, lparam):
            if u.IsWindowVisible(hwnd):
                b = ctypes.create_unicode_buffer(64)
                u.GetClassNameW(hwnd, b, 64)
                if b.value == "Chrome_WidgetWin_1":
                    t = ctypes.create_unicode_buffer(128)
                    u.GetWindowTextW(hwnd, t, 128)
                    if t.value.strip():
                        found[0] = True
                        return False
            return True

        u.EnumWindows(PROC(cb), 0)
        return found[0]
    except Exception:
        return True


def close_edge_graceful():
    """先温柔关 Edge 窗口（会保存会话），等它退，再清掉后台残留进程。"""
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Get-Process msedge -ErrorAction SilentlyContinue | "
                    "Where-Object { $_.MainWindowHandle -ne 0 } | ForEach-Object { $_.CloseMainWindow() }"],
                   capture_output=True, timeout=20)
    for _ in range(12):
        if not edge_window_open():
            break
        time.sleep(0.6)
    time.sleep(1.0)
    subprocess.run(["taskkill", "/F", "/IM", "msedge.exe"], capture_output=True, timeout=15)
    time.sleep(1.2)


def launch_edge(url: str = "about:blank") -> bool:
    exe = find_edge()
    if not exe:
        return False
    try:
        subprocess.Popen([exe, "--no-first-run", url], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def get_abe_policy():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ABE_KEY) as k:
            v, _ = winreg.QueryValueEx(k, ABE_VAL)
            return int(v)
    except Exception:
        return None


def _elevated_ps(body: str, timeout: int = 90) -> bool:
    """用 UAC 提权跑一段 PowerShell（HKCU\Software\Policies 普通权限写不了）。"""
    ps1 = Path(tempfile.gettempdir()) / "wp_abe_policy.ps1"
    ps1.write_text(body, encoding="utf-8")
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList "
             "'-NoProfile','-ExecutionPolicy','Bypass','-File','%s'" % ps1],
            capture_output=True, timeout=timeout)
        return r.returncode == 0
    except Exception:
        return False


def set_abe_policy(value):
    """value=0 关闭 App-Bound；value=None 恢复（删掉值）。写完后回读校验。"""
    base = "$k='HKCU:\\Software\\Policies\\Microsoft\\Edge';"
    if value is None:
        body = base + ("if (Test-Path $k) { Remove-ItemProperty -Path $k -Name '%s' "
                       "-ErrorAction SilentlyContinue }" % ABE_VAL)
    else:
        body = base + ("if (-not (Test-Path $k)) { New-Item -Path $k -Force | Out-Null }; "
                       "New-ItemProperty -Path $k -Name '%s' -Value %d -PropertyType DWord -Force | Out-Null"
                       % (ABE_VAL, int(value)))
    _elevated_ps(body)
    return get_abe_policy() == value


if __name__ == "__main__":
    t0 = time.time()
    cs, msg = pull_cookies()
    print("result:", msg, "cookies:", len(cs), "%.1fs" % (time.time() - t0))
    if cs:
        from collections import Counter
        print("domains:", Counter(".".join((c.get("domain") or "").lstrip(".").split(".")[-2:]) for c in cs).most_common(6))
