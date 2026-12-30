# -*- coding: utf-8 -*-
"""WebAssistant 启动入口。

用法：
    python run.py                        # 打开图形界面
    python run.py --selftest             # 无人值守自检（跑完自动退出）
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
        _h = _k.OpenProcess(0x00100000 | 0x0001, False, _pid)  # SYNCHRONIZE | TERMINATE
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
BASE_DIR = Path(sys.executable if FROZEN else __file__).resolve().parent
if sys.stdout is None or sys.stderr is None:
    output = open(os.devnull, "w", encoding="utf-8")
    sys.stdout = sys.stdout or output
    sys.stderr = sys.stderr or output

from PySide6.QtCore import QCoreApplication, Qt, QTimer

QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)

from PySide6.QtNetwork import QNetworkProxyFactory  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

if (
    "--selftest" in sys.argv
    and "WEBASSISTANT_DATA_DIR" not in os.environ
    and "WEBPILOT_DATA_DIR" not in os.environ
):
    import tempfile

    os.environ["WEBASSISTANT_DATA_DIR"] = tempfile.mkdtemp(prefix="webassistant-check-")
from ui import MainWindow  # noqa: E402


def _single_instance() -> bool:
    """同一个程序只允许开一个：第二个实例直接退出，避免多个进程抢 WebView2 用户目录。"""
    try:
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.restype = ctypes.c_void_p
        h = k32.CreateMutexW(None, False, "Global\\WebAssistant_SingleInstance")
        if k32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return False
        globals()["_MUTEX"] = h
        return True
    except Exception:
        return True


def _spawn_watchdog(win) -> None:
    """另起一个自己（--watch-pid）盯着主窗口：窗口一没就 TerminateProcess 主进程。"""
    try:
        import subprocess

        hwnd = int(win.winId())
        flags = 0x00000008 | 0x08000000  # DETACHED_PROCESS | CREATE_NO_WINDOW
        subprocess.Popen(
            [sys.executable, "--watch-pid", str(os.getpid()), str(hwnd)],
            creationflags=flags,
            close_fds=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )
    except Exception:
        pass


def hard_exit(code: int):
    """真正硬退：os._exit 会走 ExitProcess → CLR/WebView2 的 DLL 卸载可能挂住，
    TerminateProcess 由内核直接杀，不给 .NET 收尾的机会。"""
    try:
        k32 = ctypes.windll.kernel32
        # HANDLE is pointer-sized. Without a signature the -1 pseudo-handle can
        # be widened to 0x00000000ffffffff and fail on a 64-bit host.
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        k32.TerminateProcess(k32.GetCurrentProcess(), int(code))
    except Exception:
        pass
    try:
        os._exit(code)
    except Exception:
        pass


def main() -> int:
    QNetworkProxyFactory.setUseSystemConfiguration(True)
    app = QApplication(sys.argv)
    app.setApplicationName("webassistant")
    app.setApplicationDisplayName("webassistant")
    if "--selftest" not in sys.argv and not _single_instance():
        from PySide6.QtWidgets import QMessageBox

        box = QMessageBox(
            QMessageBox.Information, "WebAssistant", "WebAssistant 已经在运行了，请用已经打开的窗口。"
        )
        box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        QTimer.singleShot(2500, box.accept)  # 2.5 秒后自动关，避免又卡一个进程
        box.exec()
        return 0

    win = MainWindow()
    if "--selftest" in sys.argv and (os.getenv("WEBASSISTANT_CAPTURE") or os.getenv("WEBPILOT_ARK_CAPTURE")):
        win.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    win.show()
    if "--selftest" in sys.argv:
        win.self_check()
    elif FROZEN:
        _spawn_watchdog(win)
    app.exec()
    rc = int("--selftest" in sys.argv and not win.last_ok)
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    hard_exit(rc)


if __name__ == "__main__":
    sys.exit(main())
