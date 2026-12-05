# -*- coding: utf-8 -*-
"""身份：匿名会话 Cookie + 可选注册登录（权限与匿名完全相同，仅署名）。"""
import hashlib
import hmac
import secrets
import time
from datetime import datetime

from fastapi import HTTPException, Request, Response

from . import config
from .db import get_db, now_str

COOKIE = "cmsid"
SESSION_TTL = 3600 * 24 * 365 * 2


def hash_password(pw):
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), 120_000)
    return f"pbkdf2${salt}${dk.hex()}"


def verify_password(pw, stored):
    try:
        _, salt, hexdk = stored.split("$")
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), 120_000)
    return hmac.compare_digest(dk.hex(), hexdk)


# ---------------- 进程内限流 ----------------
_rate = {}


def rate_limit(bucket, ident):
    mx, win = config.RATE_LIMITS.get(bucket, (60, 60))
    now = time.time()
    key = (bucket, ident)
    cnt, start = _rate.get(key, (0, now))
    if now - start > win:
        cnt, start = 0, now
    cnt += 1
    _rate[key] = (cnt, start)
    if len(_rate) > 20000:
        for k in [k for k, (_, s) in _rate.items() if now - s > win]:
            _rate.pop(k, None)
    if cnt > mx:
        raise HTTPException(429, "操作太频繁，请稍后再试")


def client_ip(request: Request):
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "?"


# ---------------- 会话 ----------------

def _load_or_create(request: Request, response: Response):
    """从 Cookie 取会话；没有则新建匿名会话并种 Cookie（HttpOnly）。"""
    token = request.cookies.get(COOKIE) or ""
    row = None
    if token:
        with get_db() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE token=?", (token,)).fetchone()
    if row is None:
        token = secrets.token_hex(32)
        with get_db() as conn:
            conn.execute(
                "INSERT INTO sessions(token, user_id, created_at, last_seen, ip) "
                "VALUES(?, NULL, ?, ?, ?)",
                (token, now_str(), now_str(), client_ip(request)))
        response.set_cookie(
            COOKIE, token, max_age=SESSION_TTL, httponly=True,
            samesite="lax", path="/")
        return {"token": token, "user_id": None}
    # 偶尔刷新 last_seen（每 10 分钟最多一次）
    try:
        seen = datetime.strptime(row["last_seen"], "%Y-%m-%d %H:%M:%S").timestamp()
    except Exception:
        seen = 0
    if time.time() - seen > 600:
        with get_db() as conn:
            conn.execute("UPDATE sessions SET last_seen=? WHERE token=?",
                         (now_str(), token))
    return {"token": token, "user_id": row["user_id"]}


def get_session(request: Request, response: Response):
    return _load_or_create(request, response)


def write_session(request: Request, response: Response):
    """写操作的会话依赖：会话 + 防跨站（要求自定义头，浏览器跨站表单带不了）。"""
    if request.headers.get("x-requested-with", "") != "fetch":
        raise HTTPException(403, "非法请求来源")
    return _load_or_create(request, response)


def current_user(sess, conn=None):
    """会话对应的用户（可能为 None=匿名）。"""
    if not sess.get("user_id"):
        return None
    own = conn is None
    if own:
        with get_db() as conn_:
            return _user(conn_, sess["user_id"])
    return _user(conn, sess["user_id"])


def _user(conn, uid):
    row = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    return dict(row) if row else None


def user_of(conn, row):
    """由 station/review 行解析署名：登录用户优先，否则匿名。"""
    if row["created_by_user"]:
        u = _user(conn, row["created_by_user"])
        if u:
            return u["display_name"]
    return row["author_name"] if "author_name" in row.keys() else "匿名司机"


def is_admin(sess, conn=None):
    u = current_user(sess, conn)
    return bool(u and u["is_admin"])


def require_admin(sess):
    if not is_admin(sess):
        raise HTTPException(403, "需要管理员权限")
