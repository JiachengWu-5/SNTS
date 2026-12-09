"""Local Pixiv login session for style extraction.

Opens an official Pixiv page in a software-controlled browser window.
Cookies/session stay on this machine only. Never log cookie or token values.
"""

from __future__ import annotations

import json
import re
import logging
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from app.config import pixiv_session_dir

logger = logging.getLogger("novel_writer.pixiv_auth")

PIXIV_HOME = "https://www.pixiv.net/"
PIXIV_LOGIN_URL = (
    "https://accounts.pixiv.net/login?return_to=" + quote(PIXIV_HOME, safe="")
)
LOGIN_TIMEOUT_SEC = 600
POLL_INTERVAL_SEC = 1.5

# Session cookie names that indicate a Pixiv login. Values are never logged.
_SESSION_COOKIE_NAMES = frozenset({"PHPSESSID"})
# Logged-in PHPSESSID shape: "{userId}_{token}". Guest cookies must not match.
_PHPSESSID_LOGGED_IN_RE = re.compile(r"^\d+_[0-9A-Za-z]+$")

_lock = threading.RLock()  # re-entrant: avoid nested get_login_state deadlock
_state: dict[str, Any] = {
    "status": "idle",  # idle|opening|waiting|logged_in|closed|timeout|error
    "message": "",
    "return_url": "",
    "updated_at": 0.0,
}
_worker: threading.Thread | None = None


class PixivLoginRequiredError(ValueError):
    """Raised when a Pixiv work needs a logged-in session to read the body."""

    def __init__(self, message: str = "这篇 Pixiv 小说需要登录后才能阅读", url: str = "") -> None:
        super().__init__(message)
        self.url = url or ""
        self.code = "pixiv_login_required"


def _cookies_file() -> Path:
    return pixiv_session_dir() / "cookies.json"


def _browser_profile_dir() -> Path:
    return pixiv_session_dir() / "browser_profile"


def ensure_session_dirs() -> None:
    pixiv_session_dir().mkdir(parents=True, exist_ok=True)
    _browser_profile_dir().mkdir(parents=True, exist_ok=True)


def _set_state(status: str, message: str = "", return_url: str | None = None) -> None:
    with _lock:
        _state["status"] = status
        _state["message"] = message
        if return_url is not None:
            _state["return_url"] = return_url
        _state["updated_at"] = time.time()


def get_login_state() -> dict[str, Any]:
    # Snapshot quickly; avoid doing network or heavy work under the lock.
    logged = has_saved_session()
    with _lock:
        status = _state["status"]
        message = _state["message"]
        return_url = _state["return_url"]
        updated_at = _state["updated_at"]
        worker_alive = _worker is not None and _worker.is_alive()
    # If cookies already prove login, surface logged_in even if worker is still closing.
    if logged and status in {"opening", "waiting", "idle"}:
        status = "logged_in"
        message = message or "Pixiv 登录成功"
    return {
        "status": status,
        "message": message,
        "return_url": return_url,
        "updated_at": updated_at,
        "logged_in": logged,
        "worker_alive": worker_alive,
    }


def has_saved_session() -> bool:
    """True only when saved cookies look like a real logged-in Pixiv user."""
    purge_invalid_saved_session()
    path = _cookies_file()
    if not path.is_file():
        return False
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return _cookie_list_has_logged_in_user(raw)


def load_cookie_header() -> str:
    """Return a Cookie header value for Pixiv requests, or empty string."""
    path = _cookies_file()
    if not path.is_file():
        return ""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(raw, list):
        return ""
    parts: list[str] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        value = item.get("value")
        if not name or value is None:
            continue
        domain = str(item.get("domain") or "").lstrip(".").lower()
        if domain and "pixiv.net" not in domain and "pixiv" not in domain:
            continue
        parts.append(f"{name}={value}")
    return "; ".join(parts)


def load_httpx_cookies() -> dict[str, str]:
    """Simple name->value map for httpx cookies= keyword (host-only send)."""
    path = _cookies_file()
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, list):
        return {}
    out: dict[str, str] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        value = item.get("value")
        if not name or value is None:
            continue
        domain = str(item.get("domain") or "").lstrip(".").lower()
        if domain and "pixiv.net" not in domain:
            continue
        out[name] = str(value)
    return out


def save_cookies_from_playwright(cookies: list[dict[str, Any]]) -> int:
    """Persist Playwright cookies for later httpx use. Returns count saved."""
    ensure_session_dirs()
    cleaned: list[dict[str, Any]] = []
    for item in cookies or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        domain = str(item.get("domain") or "")
        if domain and "pixiv" not in domain.lower():
            continue
        cleaned.append(
            {
                "name": name,
                "value": item.get("value"),
                "domain": domain,
                "path": item.get("path") or "/",
                "expires": item.get("expires"),
                "httpOnly": bool(item.get("httpOnly")),
                "secure": bool(item.get("secure")),
                "sameSite": item.get("sameSite") or "Lax",
            }
        )
    path = _cookies_file()
    path.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
    # Never log cookie values — only counts and names present.
    names = sorted({c["name"] for c in cleaned})
    logger.info("pixiv session saved (%s cookies; names=%s)", len(cleaned), ",".join(names))
    return len(cleaned)


def clear_saved_session() -> None:
    path = _cookies_file()
    if path.is_file():
        path.unlink()
    meta = _verified_meta_file()
    if meta.is_file():
        meta.unlink()
    _set_state("idle", "已清除本机 Pixiv 登录会话")


def _verified_meta_file() -> Path:
    return pixiv_session_dir() / "session_meta.json"


def _phpsessid_is_logged_in_shape(value: str) -> bool:
    """Logged-in PHPSESSID is typically '{userId}_{token}'. Guest cookies are not."""
    value = (value or "").strip()
    if not value:
        return False
    # Real sessions observed as digits + underscore + token. Guest is often a bare token.
    return bool(_PHPSESSID_LOGGED_IN_RE.match(value))


def _extract_phpsessid(cookies: list[dict[str, Any]] | None) -> str:
    for item in cookies or []:
        if isinstance(item, dict) and str(item.get("name") or "") == "PHPSESSID":
            return str(item.get("value") or "")
    return ""


def _cookie_list_has_logged_in_user(cookies: list[dict[str, Any]] | None) -> bool:
    return _phpsessid_is_logged_in_shape(_extract_phpsessid(cookies))


def _numeric_user_id(value: Any) -> str:
    text = str(value or "").strip()
    if text.isdigit() and text != "0":
        return text
    return ""


def _body_has_real_user(body: Any) -> bool:
    """Backward-compatible helper for older ajax payloads that used body.userId."""
    if not isinstance(body, dict):
        return False
    user_id = body.get("userId") or body.get("user_id") or body.get("id")
    if not user_id and isinstance(body.get("user"), dict):
        user_id = body["user"].get("userId") or body["user"].get("user_id") or body["user"].get("id")
    return bool(_numeric_user_id(user_id))


def _response_has_real_user(data: Any) -> tuple[bool, int]:
    """Detect a real Pixiv login from /ajax/user/self JSON.

    Newer Pixiv responses expose the account under top-level userData.id and may
    leave body as null. Older responses used body.userId.
    """
    if not isinstance(data, dict):
        return False, 0
    if data.get("error"):
        return False, 0
    user_data = data.get("userData")
    if isinstance(user_data, dict):
        user_id = _numeric_user_id(user_data.get("id") or user_data.get("userId") or user_data.get("user_id"))
        if user_id:
            return True, len(user_id)
    body = data.get("body")
    if _body_has_real_user(body):
        if isinstance(body, dict):
            raw = body.get("userId") or body.get("user_id") or body.get("id")
            if raw is None and isinstance(body.get("user"), dict):
                raw = body["user"].get("userId") or body["user"].get("user_id")
            return True, len(_numeric_user_id(raw) or str(raw or ""))
    return False, 0


def purge_invalid_saved_session() -> bool:
    """Delete guest/fake cookies.json so extract does not think we are logged in."""
    path = _cookies_file()
    if not path.is_file():
        return False
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        path.unlink(missing_ok=True)
        return True
    if _cookie_list_has_logged_in_user(raw if isinstance(raw, list) else []):
        return False
    path.unlink(missing_ok=True)
    meta = _verified_meta_file()
    if meta.is_file():
        meta.unlink()
    logger.info("cleared invalid/guest Pixiv cookie file (not a real login)")
    return True


def _cookies_look_like_login_candidate(cookies: list[dict[str, Any]]) -> bool:
    """Hint only: logged-in-shaped PHPSESSID. Never enough alone to declare success."""
    return _cookie_list_has_logged_in_user(cookies)


def _mark_verified_session(user_id_len: int) -> None:
    ensure_session_dirs()
    payload = {
        "verified": True,
        "user_id_len": int(user_id_len),
        "verified_at": time.time(),
    }
    _verified_meta_file().write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _verify_login_with_context(context: Any) -> dict[str, Any]:
    """Confirm a real logged-in user via Playwright request API (shares cookies, no CORS)."""
    try:
        response = context.request.get(
            "https://www.pixiv.net/ajax/user/self?lang=zh",
            headers={
                "Accept": "application/json",
                "Referer": PIXIV_HOME,
            },
            timeout=15000,
        )
        if response.status >= 400:
            return {"ok": False, "status": response.status}
        data = response.json()
        ok, user_id_len = _response_has_real_user(data)
        return {
            "ok": ok,
            "user_id_len": user_id_len,
            "body_is_null": not isinstance((data or {}).get("body"), dict) if isinstance(data, dict) else True,
        }
    except Exception as exc:
        logger.info("pixiv context.request verify failed: %s", type(exc).__name__)
        return {"ok": False, "request_error": True}


def _verify_login_with_page(page: Any) -> dict[str, Any]:
    """In-page check using Chromium TLS (more reliable than context.request on some PCs)."""
    try:
        result = page.evaluate(
            """async () => {
                try {
                    const res = await fetch('/ajax/user/self?lang=zh', {
                        credentials: 'include',
                        headers: { 'Accept': 'application/json' },
                    });
                    if (!res.ok) return { ok: false, status: res.status };
                    const data = await res.json();
                    if (data && data.error) return { ok: false, error: true, user_id_len: 0 };
                    const userData = data && data.userData;
                    let userId = userData && (userData.id || userData.userId || userData.user_id);
                    const body = data && data.body;
                    if (!userId && body) {
                        userId = body.userId || body.user_id || body.id;
                        if (!userId && body.user) userId = body.user.userId || body.user.user_id;
                    }
                    const idText = (userId === 0 || userId) ? String(userId) : '';
                    const hasUser = !!(idText && /^[0-9]+$/.test(idText) && idText !== '0');
                    return {
                        ok: hasUser,
                        error: !!(data && data.error),
                        user_id_len: hasUser ? idText.length : 0,
                        body_is_null: body == null,
                        has_user_data: !!(userData && typeof userData === 'object'),
                    };
                } catch (e) {
                    return { ok: false, error: true, user_id_len: 0 };
                }
            }"""
        )
        if not isinstance(result, dict):
            return {"ok": False}
        ok = bool(result.get("ok")) and int(result.get("user_id_len") or 0) > 0
        return {
            "ok": ok,
            "user_id_len": int(result.get("user_id_len") or 0),
            "body_is_null": bool(result.get("body_is_null")),
        }
    except Exception:
        return {"ok": False}


def _verify_login_with_httpx_cookies(cookies: list[dict[str, Any]]) -> dict[str, Any]:
    """Verify using exported cookies via httpx (system TLS)."""
    try:
        import httpx
    except Exception:
        return {"ok": False}
    parts: list[str] = []
    for item in cookies or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        value = item.get("value")
        if not name or value is None:
            continue
        domain = str(item.get("domain") or "").lower()
        if domain and "pixiv" not in domain:
            continue
        parts.append(f"{name}={value}")
    if not parts:
        return {"ok": False}
    try:
        with httpx.Client(timeout=15.0, follow_redirects=True) as client:
            response = client.get(
                "https://www.pixiv.net/ajax/user/self?lang=zh",
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/120.0.0.0 Safari/537.36"
                    ),
                    "Accept": "application/json",
                    "Referer": PIXIV_HOME,
                    "Cookie": "; ".join(parts),
                },
            )
            if response.status_code >= 400:
                return {"ok": False, "status": response.status_code}
            data = response.json()
            ok, user_id_len = _response_has_real_user(data)
            return {"ok": ok, "user_id_len": user_id_len}
    except Exception:
        return {"ok": False}
        ok = bool(result.get("ok")) and int(result.get("user_id_len") or 0) > 0
        return {
            "ok": ok,
            "user_id_len": int(result.get("user_id_len") or 0),
            "body_is_null": bool(result.get("body_is_null")),
        }
    except Exception:
        return {"ok": False}


def _pick_browser_channel() -> str | None:
    # Prefer installed Chrome on the writing PC; fall back to bundled Chromium.
    for channel in ("chrome", "msedge"):
        return channel
    return None


def _login_worker(return_url: str) -> None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        _set_state(
            "error",
            "本机尚未安装 Playwright。请在写作软件环境执行：pip install playwright",
        )
        return

    ensure_session_dirs()
    target = (return_url or "").strip() or PIXIV_LOGIN_URL
    if "pixiv.net" not in target and "accounts.pixiv.net" not in target:
        target = PIXIV_LOGIN_URL

    _set_state("opening", "正在打开 Pixiv 登录窗口…", return_url=target)
    try:
        with sync_playwright() as playwright:
            channel = "chrome"
            try:
                context = playwright.chromium.launch_persistent_context(
                    user_data_dir=str(_browser_profile_dir()),
                    channel=channel,
                    headless=False,
                    viewport={"width": 1100, "height": 820},
                    locale="zh-CN",
                    ignore_https_errors=True,
                    args=["--disable-blink-features=AutomationControlled"],
                )
            except Exception:
                # Fall back to bundled Chromium if channel launch fails.
                logger.info("chrome channel unavailable; trying bundled chromium")
                context = playwright.chromium.launch_persistent_context(
                    user_data_dir=str(_browser_profile_dir()),
                    headless=False,
                    viewport={"width": 1100, "height": 820},
                    locale="zh-CN",
                    ignore_https_errors=True,
                )

            try:
                page = context.pages[0] if context.pages else context.new_page()
                page.goto(target, wait_until="domcontentloaded", timeout=60000)
                _set_state("waiting", "请在弹出的 Pixiv 官方页面登录（验证码/二次验证也在该页面完成）")
                deadline = time.time() + LOGIN_TIMEOUT_SEC
                logged_in = False
                ticks = 0
                while time.time() < deadline:
                    if not context.pages:
                        _set_state("closed", "登录窗口已关闭，未完成登录")
                        return
                    try:
                        cookies = context.cookies()
                        current_url = ""
                        try:
                            current_url = page.url or ""
                        except Exception:
                            current_url = ""
                    except Exception:
                        _set_state("closed", "登录窗口已关闭，未完成登录")
                        return

                    ticks += 1
                    on_accounts = "accounts.pixiv.net" in current_url
                    on_www = ("www.pixiv.net" in current_url) and (not on_accounts)
                    candidate = _cookies_look_like_login_candidate(cookies)

                    # Every few seconds, probe with the browser cookie jar even if still on
                    # accounts page — after password submit cookies may already be logged-in.
                    should_probe = candidate or on_www or (ticks % 2 == 0)
                    if should_probe:
                        if on_accounts and (candidate or ticks % 4 == 0):
                            # Nudge back to www so storage/cookies settle on the main site.
                            try:
                                page.goto(PIXIV_HOME, wait_until="domcontentloaded", timeout=60000)
                            except Exception:
                                pass
                        verified = {"ok": False}
                        if on_www or ("www.pixiv.net" in (page.url or "")) or candidate:
                            verified = _verify_login_with_page(page)
                        if not verified.get("ok"):
                            verified = _verify_login_with_context(context)
                        if not verified.get("ok"):
                            try:
                                verified = _verify_login_with_httpx_cookies(context.cookies())
                            except Exception:
                                verified = {"ok": False}
                        if verified.get("ok"):
                            try:
                                cookies = context.cookies()
                            except Exception:
                                pass
                            if not _cookies_look_like_login_candidate(cookies):
                                logger.info(
                                    "pixiv login verified via user/self (user_id_len=%s); cookie shape unexpected",
                                    verified.get("user_id_len") or 0,
                                )
                            save_cookies_from_playwright(cookies)
                            _mark_verified_session(int(verified.get("user_id_len") or 0))
                            logged_in = True
                            _set_state("logged_in", "Pixiv 登录成功，正在继续提取…")
                            # Give the UI a moment to observe logged_in before closing.
                            time.sleep(1.0)
                            break

                    _set_state("waiting", "尚未检测到已登录账号，请在窗口内完成 Pixiv 登录…")
                    time.sleep(POLL_INTERVAL_SEC)
                if not logged_in:
                    _set_state("timeout", "登录等待超时，请重新打开登录窗口")
            finally:
                try:
                    context.close()
                except Exception:
                    pass
    except Exception as exc:
        logger.exception("pixiv login window failed")
        _set_state("error", f"无法打开登录窗口：{exc}")


def start_login_window(return_url: str = "") -> dict[str, Any]:
    """Open (or reuse) the software-controlled Pixiv login window."""
    global _worker
    purge_invalid_saved_session()
    reuse = False
    with _lock:
        alive = _worker is not None and _worker.is_alive()
        status = _state["status"]
        reuse = bool(alive and status in {"opening", "waiting", "logged_in"})
    if reuse:
        # Do not open a second window; report current state.
        return get_login_state()
    # If a prior worker died while holding UI in a bad state, allow a fresh start.
    _set_state("opening", "正在打开 Pixiv 登录窗口…", return_url=return_url or "")
    worker = threading.Thread(
        target=_login_worker,
        args=(return_url or "",),
        name="pixiv-login",
        daemon=True,
    )
    with _lock:
        _worker = worker
    worker.start()
    return get_login_state()


async def check_session_online() -> dict[str, Any]:
    """Confirm local cookies belong to a real logged-in Pixiv user."""
    purge_invalid_saved_session()
    local = has_saved_session()
    if not local:
        return {"logged_in": False, "local_session": False, "message": "尚未登录 Pixiv"}
    header = load_cookie_header()
    if not header:
        return {"logged_in": False, "local_session": False, "message": "尚未登录 Pixiv"}
    try:
        import httpx

        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
            response = await client.get(
                "https://www.pixiv.net/ajax/user/self?lang=zh",
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/120.0.0.0 Safari/537.36"
                    ),
                    "Accept": "application/json",
                    "Referer": PIXIV_HOME,
                    "Cookie": header,
                },
            )
            if response.status_code >= 400:
                clear_saved_session()
                return {
                    "logged_in": False,
                    "local_session": False,
                    "message": "本机会话无效，请重新登录",
                }
            data = response.json()
            ok, _user_id_len = _response_has_real_user(data)
            if not ok:
                clear_saved_session()
                return {
                    "logged_in": False,
                    "local_session": False,
                    "message": "尚未登录 Pixiv（访客会话已忽略）",
                }
            return {"logged_in": True, "local_session": True, "message": "已登录 Pixiv"}
    except Exception:
        # Network failure: only trust cookies that already look like a real login.
        if has_saved_session():
            return {
                "logged_in": True,
                "local_session": True,
                "message": "已有本机 Pixiv 会话（在线校验未完成）",
            }
        return {"logged_in": False, "local_session": False, "message": "尚未登录 Pixiv"}
