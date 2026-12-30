# -*- coding: utf-8 -*-
"""从本机 Edge / Chrome 读取 cookie（解密后）合入 WebAssistant 的 cookies.json。

为什么：WebAssistant 用的是独立的 WebView2 profile，里面只有自己站点的那几条 cookie，
和用户真实浏览器的画像对不上（没历史、没别的站点 cookie），平台能看出是"空壳环境"。
把本机浏览器的 cookie 同步进来后，环境更接近用户平时用的浏览器，也省去重复登录。

只读、只在本机、不联网。Chrome/Edge 的 cookie：
  - 老版本：DPAPI 直接加密（v10 + DPAPI）
  - 新版本：v10/v20 + AES-256-GCM，密钥在 Local State 的 os_crypt.encrypted_key（DPAPI 保护）
  - v20（App-Bound，Chrome 127+）默认解不开，跳过并计数
"""
from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path

LOCAL = Path(os.environ.get("LOCALAPPDATA", ""))
BROWSERS = [
    ("Edge", LOCAL / "Microsoft" / "Edge" / "User Data"),
    ("Chrome", LOCAL / "Google" / "Chrome" / "User Data"),
    ("Brave", LOCAL / "BraveSoftware" / "Brave-Browser" / "User Data"),
]


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_unprotect(blob: bytes) -> bytes | None:
    try:
        buf = ctypes.create_string_buffer(blob, len(blob))
        inb = _Blob(len(blob), buf)
        out = _Blob()
        if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(inb), None, None, None, None, 0,
                                                        ctypes.byref(out)):
            return None
        data = ctypes.string_at(out.pbData, out.cbData)
        ctypes.windll.kernel32.LocalFree(out.pbData)
        return data
    except Exception:
        return None


def _master_key(user_data: Path) -> bytes | None:
    try:
        state = json.loads((user_data / "Local State").read_text(encoding="utf-8"))
        enc = base64.b64decode(state["os_crypt"]["encrypted_key"])
        if enc[:5] == b"DPAPI":
            return _dpapi_unprotect(enc[5:])
    except Exception:
        pass
    return None


def _decrypt(value: bytes, key: bytes | None) -> str | None:
    """返回明文；解不开返回 None。"""
    if not value:
        return ""
    if value[:3] == b"v10":
        body = value[3:]
        if key:
            try:
                from cryptography.hazmat.primitives.ciphers.aead import AESGCM
                nonce, ct = body[:12], body[12:]
                return AESGCM(key).decrypt(nonce, ct, None).decode("utf-8", "replace")
            except Exception:
                pass
        plain = _dpapi_unprotect(body)     # 老版本：整段 DPAPI
        if plain:
            try:
                return plain.decode("utf-8", "replace")
            except Exception:
                return None
        return None
    if value[:3] == b"v20":                 # App-Bound 加密，跳过
        return None
    try:
        return value.decode("utf-8", "replace")
    except Exception:
        return None


def _profiles(user_data: Path):
    """Default / Profile 1 / Profile 2 … 里带 Cookies 的那些。"""
    out = []
    for name in ("Default", "Profile 1", "Profile 2", "Profile 3", "Profile 4"):
        db = user_data / name / "Network" / "Cookies"
        if db.exists():
            out.append((name, db))
    return out


def read_browser(name: str, user_data: Path) -> tuple[list[dict], dict]:
    key = _master_key(user_data)
    cookies, stats = [], {"browser": name, "key": bool(key), "rows": 0, "ok": 0, "fail": 0, "skipped": 0}
    for prof, db in _profiles(user_data):
        try:
            tmp = Path(tempfile.gettempdir()) / ("wp_cookies_%s_%s.db" % (name, prof.replace(" ", "_")))
            try:
                shutil.copy2(db, tmp)
            except PermissionError:
                stats["locked"] = True          # 浏览器正在运行，cookie 库被独占
                continue
            con = sqlite3.connect(str(tmp))
            rows = con.execute(
                "select host_key, name, value, encrypted_value, path, expires_utc, is_secure, "
                "is_httponly, samesite, is_persistent from cookies").fetchall()
            con.close()
            tmp.unlink(missing_ok=True)
        except Exception:
            continue
        for host, cname, val, enc, path, exp, secure, http_only, samesite, persistent in rows:
            stats["rows"] += 1
            if val:
                plain = val
            else:
                plain = _decrypt(enc, key)
            if plain is None:
                stats["fail"] += 1
                continue
            if stats["ok"] >= 4000:
                stats["skipped"] += 1
                continue
            unix = 0
            try:
                if exp and int(exp) > 0:
                    unix = int(int(exp) / 1_000_000 - 11644473600)
            except Exception:
                unix = 0
            if unix and unix < 1_600_000_000:          # 早于 2020 年，视为无效
                unix = 0
            ck = {"name": cname, "value": plain, "domain": host, "path": path or "/",
                  "secure": bool(secure), "httpOnly": bool(http_only),
                  "sameSite": {1: "Lax", 2: "Strict", 0: "None"}.get(samesite) if samesite in (0, 1, 2) else None,
                  "session": not bool(persistent)}
            if unix:
                ck["expires"] = unix
            cookies.append(ck)
            stats["ok"] += 1
    return cookies, stats


def collect() -> tuple[list[dict], list[dict]]:
    allc, stats = [], []
    for name, ud in BROWSERS:
        if not ud.exists():
            continue
        try:
            c, s = read_browser(name, ud)
        except Exception as exc:
            stats.append({"browser": name, "error": str(exc)[:80]})
            continue
        allc.extend(c)
        stats.append(s)
    return allc, stats


def _key(c: dict):
    return (c.get("name"), c.get("domain"), c.get("path") or "/")


def merge_into(path: Path, cookies: list[dict]) -> int:
    """把本机浏览器的 cookie 合进 WebAssistant 的 cookies.json（已存在的不覆盖）。"""
    try:
        cur = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    except Exception:
        cur = []
    have = {_key(c) for c in cur}
    added = 0
    for c in cookies:
        if _key(c) in have:
            continue
        cur.append(c)
        have.add(_key(c))
        added += 1
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
    return added


# ---------------------------------------------------------------- 解锁浏览器

def _browser_window_open() -> bool:
    """是否有可见的浏览器窗口（Chrome_WidgetWin_1 + 有标题）。只剩后台进程时返回 False。"""
    try:
        user32 = ctypes.windll.user32
        found = [False]
        PROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

        def cb(hwnd, lparam):
            try:
                if not user32.IsWindowVisible(hwnd):
                    return True
                cls = ctypes.create_unicode_buffer(64)
                user32.GetClassNameW(hwnd, cls, 64)
                if cls.value == "Chrome_WidgetWin_1":
                    title = ctypes.create_unicode_buffer(128)
                    user32.GetWindowTextW(hwnd, title, 128)
                    if title.value.strip():
                        found[0] = True
                        return False
            except Exception:
                pass
            return True

        user32.EnumWindows(PROC(cb), 0)
        return found[0]
    except Exception:
        return True


def release_background_browsers() -> list[str]:
    """Edge/Chrome 关窗后常留后台进程（启动增强/后台扩展），独占锁着 cookie 和 History 库。
    只要没有可见窗口，就把这些后台进程结束掉，锁就松了。"""
    killed = []
    if _browser_window_open():
        return killed
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, timeout=10).stdout
    except Exception:
        return killed
    for exe in ("msedge.exe", "chrome.exe", "brave.exe"):
        if exe.encode("ascii", "ignore") in out.lower() or exe.lower().encode() in out.lower():
            try:
                subprocess.run(["taskkill", "/F", "/IM", exe], capture_output=True, timeout=15)
                killed.append(exe)
            except Exception:
                pass
    return killed


# ---------------------------------------------------------------- 浏览历史

HISTORY_PROFILES = ("Default", "Profile 1", "Profile 2", "Profile 3", "Profile 4")


def _history_dbs(user_data: Path):
    out = []
    for name in HISTORY_PROFILES:
        db = user_data / name / "History"
        if db.exists():
            out.append((name, db))
    return out


def sync_history(wv_history: Path) -> dict:
    """把本机 Edge/Chrome 的浏览历史合进 WebView2 的 History 库（只补缺，不覆盖）。
    WebView2 的 History 在 data/wv2/EBWebView/Default/History，必须在本程序启动浏览器之前做。"""
    res = {"ok": False, "added_urls": 0, "added_visits": 0, "sources": [], "locked": False}
    if not wv_history.exists():
        return res
    srcs = []
    for name, ud in BROWSERS:
        if not ud.exists():
            continue
        for prof, db in _history_dbs(ud):
            srcs.append((name, prof, db))
    if not srcs:
        return res
    try:
        con = sqlite3.connect(str(wv_history), timeout=5)
    except Exception as exc:
        res["error"] = str(exc)[:80]
        return res
    try:
        for name, prof, db in srcs:
            tmp = Path(tempfile.gettempdir()) / ("wp_hist_%s_%s.db" % (name, prof.replace(" ", "_")))
            try:
                shutil.copy2(db, tmp)
            except PermissionError:
                res["locked"] = True
                continue
            try:
                con.execute("ATTACH DATABASE ? AS s", (str(tmp),))
                before = con.execute("select count(*) from urls").fetchone()[0]
                con.execute("INSERT OR IGNORE INTO urls (url, title, visit_count, typed_count, "
                            "last_visit_time, hidden) SELECT url, title, visit_count, typed_count, "
                            "last_visit_time, hidden FROM s.urls")
                con.execute(
                    "INSERT INTO visits (url, visit_time, from_visit, transition, visit_duration) "
                    "SELECT v.url, v.visit_time, 0, v.transition, v.visit_duration FROM s.visits v "
                    "WHERE NOT EXISTS (SELECT 1 FROM visits x WHERE x.url = v.url AND x.visit_time = v.visit_time)")
                con.commit()
                after = con.execute("select count(*) from urls").fetchone()[0]
                con.execute("DETACH DATABASE s")
                res["added_urls"] += after - before
                res["sources"].append("%s/%s" % (name, prof))
            except Exception as exc:
                res.setdefault("errors", []).append(str(exc)[:80])
                try:
                    con.execute("DETACH DATABASE s")
                except Exception:
                    pass
            finally:
                tmp.unlink(missing_ok=True)
        res["ok"] = True
        res["added_visits"] = con.execute("select count(*) from visits").fetchone()[0]
    finally:
        con.close()
    return res


def sync(path: Path) -> dict:
    cookies, stats = collect()
    locked = any(s.get("locked") for s in stats)
    freed = []
    if locked and not cookies:
        # cookie 库被后台浏览器进程锁着 → 结束无窗口的后台进程再试
        freed = release_background_browsers()
        if freed:
            import time as _t
            _t.sleep(1.5)
            cookies, stats = collect()
            locked = any(s.get("locked") for s in stats)
    added = merge_into(path, cookies)
    return {"added": added, "read": len(cookies), "stats": stats, "locked": locked, "freed": freed}


if __name__ == "__main__":
    import sys
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.gettempdir()) / "wp_cookies_test.json"
    res = sync(target)
    print(json.dumps({"added": res["added"], "read": res["read"], "stats": res["stats"]}, ensure_ascii=False))
