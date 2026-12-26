# -*- coding: utf-8 -*-
"""WebPilot 启动入口。

用法：
    python run.py                        # 打开图形界面
    python run.py --selftest URL TASK    # 无人值守自检（跑完自动退出）
"""
import ctypes
import os
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))

# 看门狗模式：主窗口消失 0.5 秒后强杀主进程（WebView2/.NET 收尾偶尔会挂成只剩 1 线程的壳）
if "--watch-pid" in sys.argv:
    try:
        _i = sys.argv.index("--watch-pid")
        _pid = int(sys.argv[_i + 1])
        _hwnd = int(sys.argv[_i + 2])
        import ctypes as _c
        import time as _t
        _u = _c.windll.user32
        _k = _c.windll.kernel32
        _h = _k.OpenProcess(0x00100000 | 0x0001, False, _pid)   # SYNCHRONIZE | TERMINATE
        if _h:
            while True:
                _t.sleep(0.5)
                if not _u.IsWindow(_hwnd):
                    _k.TerminateProcess(_h, 0)
                    break
                if _k.WaitForSingleObject(_h, 0) == 0:
                    break
    except Exception:
        pass
    sys.exit(0)
BASE_DIR = (Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent)

# 打包成无控制台程序时 stdout/stderr 是 None，print 会抛异常——先兜底成 selftest.log 或 devnull
if sys.stdout is None or sys.stderr is None:
    _log = None
    if "--selftest" in sys.argv:
        _log = open(BASE_DIR / "selftest.log", "w", encoding="utf-8", buffering=1)
    else:
        _log = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = _log
    if sys.stderr is None:
        sys.stderr = _log

# 窗口被遮挡/最小化时 Chromium 会停止渲染，截图就会是半帧——关掉遮挡节流
os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS",
    "--disable-backgrounding-occluded-windows --disable-renderer-backgrounding "
    "--disable-features=CalculateNativeWinOcclusion",
)

from PySide6.QtCore import QCoreApplication, Qt, QTimer

QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)

from PySide6.QtNetwork import QNetworkProxyFactory  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui import MainWindow  # noqa: E402


def _single_instance() -> bool:
    """同一个程序只允许开一个：第二个实例直接退出，避免多个进程抢 WebView2 用户目录。"""
    try:
        k32 = ctypes.windll.kernel32
        h = k32.CreateMutexW(None, False, "Global\\WebPilot_SingleInstance")
        if k32.GetLastError() == 183:      # ERROR_ALREADY_EXISTS
            return False
        globals()["_MUTEX"] = h
        return True
    except Exception:
        return True


def main() -> int:
    QNetworkProxyFactory.setUseSystemConfiguration(True)
    app = QApplication(sys.argv)
    app.setApplicationName("WebPilot")
    if "--selftest" not in sys.argv and not _single_instance():
        from PySide6.QtWidgets import QMessageBox
        box = QMessageBox(QMessageBox.Information, "WebPilot", "WebPilot 已经在运行了，请用已经打开的窗口。")
        box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        QTimer.singleShot(2500, box.accept)      # 2.5 秒后自动关，避免又卡一个进程
        box.exec()
        return 0

    win = MainWindow()
    args = sys.argv[1:]
    if args and args[0] == "--selftest":
        url = args[1] if len(args) > 1 else "https://www.baidu.com"
        task = args[2] if len(args) > 2 else "在搜索框输入“今日天气”，点搜索，读出第一条结果标题"
        mode = args[3] if len(args) > 3 else "annotated"
        win.run_selftest(url, task, mode)
        QTimer.singleShot(600_000, lambda: (print("[SELFTEST] TIMEOUT", flush=True), win.close()))
    else:
        win.show()
        _spawn_watchdog(win)
    app.exec()
    rc = 3 if win.last_ok is None else (0 if win.last_ok else 1)
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    hard_exit(rc)


def _spawn_watchdog(win) -> None:
    """另起一个自己（--watch-pid）盯着主窗口：窗口一没就 TerminateProcess 主进程。"""
    try:
        import subprocess
        hwnd = int(win.winId())
        flags = 0x00000008 | 0x08000000      # DETACHED_PROCESS | CREATE_NO_WINDOW
        subprocess.Popen([sys.executable, "--watch-pid", str(os.getpid()), str(hwnd)],
                         creationflags=flags, close_fds=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    except Exception:
        pass


def hard_exit(code: int):
    """真正硬退：os._exit 会走 ExitProcess → CLR/WebView2 的 DLL 卸载可能挂住，
    TerminateProcess 由内核直接杀，不给 .NET 收尾的机会。"""
    try:
        k32 = ctypes.windll.kernel32
        k32.TerminateProcess(k32.GetCurrentProcess(), int(code))
    except Exception:
        pass
    try:
        os._exit(code)
    except Exception:
        pass


if __name__ == "__main__":
    sys.exit(main())
