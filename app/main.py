# -*- coding: utf-8 -*-
"""充电站地图 · FastAPI 后端（API + 静态托管 + 照片）。

设计要点：
- 每个访问者自动获得匿名会话（Cookie），匿名与登录权限完全相同；
- 站点信息任何人可改，改动作进 station_history；评价只能删自己的（管理员除外）；
- 写操作要求自定义头 X-Requested-With: fetch（防跨站表单/简单请求伪造）。
"""
import io
import json
import os
import uuid
from typing import Optional

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel

from . import amap_proxy, config, db
from .auth import (current_user, get_session, hash_password, is_admin,
                   rate_limit, require_admin, user_of, verify_password,
                   write_session)
from .db import get_db, haversine, log_audit, now_str

os.makedirs(config.PHOTO_DIR, exist_ok=True)
os.makedirs(config.EXPORT_DIR, exist_ok=True)

app = FastAPI(title="充电站地图", docs_url=None, redoc_url=None)

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount("/media", StaticFiles(directory=config.PHOTO_DIR), name="media")
app.include_router(amap_proxy.router)

TAG_MAP = {t["k"]: t for t in config.REVIEW_TAGS}


def _user_avatar(conn, uid):
    if not uid:
        return None
    u = conn.execute("SELECT avatar FROM users WHERE id=?", (uid,)).fetchone()
    return u["avatar"] if u else None


def _set_avatar(conn, uid, value):
    """更新头像；旧的头像照片文件一并删除。"""
    old = conn.execute("SELECT avatar FROM users WHERE id=?", (uid,)).fetchone()["avatar"]
    if old:
        try:
            d = json.loads(old)
            if d.get("t") == "file":
                try:
                    os.remove(os.path.join(config.PHOTO_DIR, d["f"]))
                except OSError:
                    pass
        except Exception:
            pass
    conn.execute("UPDATE users SET avatar=? WHERE id=?", (value, uid))


def _avatar_file_save(uid, raw):
    """照片头像：校验 -> 居中方裁 -> 256px JPEG。"""
    try:
        img = Image.open(io.BytesIO(raw))
        img.verify()
        img = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception:
        raise HTTPException(422, "只支持 JPG/PNG/WebP 图片")
    w, h = img.size
    side = min(w, h)
    left, top = (w - side) // 2, (h - side) // 2
    img = img.crop((left, top, left + side, top + side)).resize((256, 256))
    name = f"av_{uid}_{uuid.uuid4().hex[:8]}.jpg"
    img.save(os.path.join(config.PHOTO_DIR, name), "JPEG", quality=85)
    return name


@app.on_event("startup")
def _startup():
    db.init_db()


@app.middleware("http")
async def _no_cache_static(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static") or request.url.path == "/":
        # no-store：升级后浏览器绝不使用旧 JS/CSS（no-cache 会被 ES module 缓存绕过，
        # 曾导致新旧 JS 混用、直达详情聚焦失效一类"服务器正常用户异常"的疑难杂症）
        response.headers["Cache-Control"] = "no-store"
    return response


# ---------------- 请求模型 ----------------

class StationIn(BaseModel):
    name: str
    lng: float
    lat: float
    province: str = ""
    city: str = ""
    district: str = ""
    address: str = ""
    brand: str = ""
    max_power: Optional[float] = None
    power_note: str = ""
    gun_count: Optional[int] = None
    corp_account: str = "unknown"
    corp_note: str = ""
    truck_ok: str = "unknown"
    truck_note: str = ""
    height_limit: Optional[float] = None
    parking: str = "unknown"
    price_note: str = ""
    open_hours: str = ""
    phone: str = ""
    remark: str = ""


class StatusIn(BaseModel):
    status: str  # ok / closed


class ReviewIn(BaseModel):
    stars: int
    tags: list = []
    body: str = ""
    photo_ids: list = []


class AuthIn(BaseModel):
    username: str
    password: str


class RoleIn(BaseModel):
    is_admin: bool


class PasswordIn(BaseModel):
    password: str


# ---------------- 校验与序列化 ----------------

def _limit(v, n):
    return (v or "").strip()[:n]


def _check_station(d: StationIn, creating: bool):
    if not (1 <= len(d.name.strip()) <= 60):
        raise HTTPException(422, "名称需为 1-60 个字")
    if creating:
        # 中国范围概略校验，防止手滑点到大洋
        if not (73 < d.lng < 136 and 3.5 < d.lat < 54):
            raise HTTPException(422, "坐标不在中国范围内，请重新选点")
    if d.corp_account not in ("yes", "no", "unknown"):
        raise HTTPException(422, "企业账户取值不合法")
    if d.truck_ok not in ("yes", "no", "unknown"):
        raise HTTPException(422, "货车可进取值不合法")
    if d.parking not in ("free", "paid", "unknown"):
        raise HTTPException(422, "停车取值不合法")
    if d.max_power is not None and not (0 < d.max_power <= 1500):
        raise HTTPException(422, "功率数值不合法")
    if d.height_limit is not None and not (0 < d.height_limit <= 30):
        raise HTTPException(422, "限高数值不合法")
    if d.gun_count is not None and not (0 <= d.gun_count <= 500):
        raise HTTPException(422, "枪数不合法")


def _station_dict(conn, row):
    d = dict(row)
    d["creator"] = user_of(conn, row)
    d["creator_avatar"] = _user_avatar(conn, row["created_by_user"])
    return d


def _review_dict(conn, row, sess_token=""):
    tags = json.loads(row["tags"] or "[]")
    photos = [dict(p) for p in conn.execute(
        "SELECT id, file, thumb FROM photos WHERE review_id=? ORDER BY id", (row["id"],))]
    return {
        "id": row["id"], "station_id": row["station_id"], "stars": row["stars"],
        "tags": tags, "body": row["body"],
        "author": user_of(conn, row), "author_avatar": _user_avatar(conn, row["created_by_user"]),
        "created_at": row["created_at"],
        "mine": bool(sess_token) and row["created_by_session"] == sess_token,
        "photos": photos,
    }


def _recompute_station(conn, station_id):
    row = conn.execute(
        "SELECT AVG(stars) AS avg, COUNT(*) AS c FROM reviews WHERE station_id=?",
        (station_id,)).fetchone()
    conn.execute(
        "UPDATE stations SET rating=?, review_count=? WHERE id=?",
        (round(row["avg"] or 0, 2), row["c"], station_id))


def _station_history(conn, station_id, actor, action, detail=""):
    conn.execute(
        "INSERT INTO station_history(station_id, actor, action, detail, created_at) "
        "VALUES(?,?,?,?,?)",
        (station_id, actor, action, json.dumps(detail, ensure_ascii=False)[:1500], now_str()))


# ---------------- 基础 ----------------

@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/api/now")
def api_now():
    with get_db() as conn:
        n = conn.execute("SELECT COUNT(*) AS c FROM stations").fetchone()["c"]
    return {"time": now_str(), "stations": n, "port": config.PORT}


@app.get("/api/config")
def api_config():
    return {
        "app_name": "充电站地图",
        "amap_key": config.AMAP_KEY,
        "tags": config.REVIEW_TAGS,
        "brands": config.BRAND_SUGGESTIONS,
        "corp_options": config.CORP_OPTIONS,
        "yesno_options": config.YES_NO_OPTIONS,
        "parking_options": config.PARKING_OPTIONS,
        "power_presets": config.POWER_PRESETS,
    }


@app.get("/api/cities")
def api_cities():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT city, COUNT(*) AS c, AVG(lng) AS lng, AVG(lat) AS lat "
            "FROM stations WHERE city != '' GROUP BY city ORDER BY c DESC").fetchall()
    return [dict(r) for r in rows]


# ---------------- 站点 ----------------

@app.get("/api/stations")
def api_stations(q: str = "", city: str = "", status: str = ""):
    sql = "SELECT * FROM stations WHERE 1=1"
    args = []
    if q.strip():
        like = f"%{q.strip()}%"
        sql += " AND (name LIKE ? OR address LIKE ? OR brand LIKE ?)"
        args += [like, like, like]
    if city.strip():
        sql += " AND city=?"
        args.append(city.strip())
    if status in ("ok", "closed"):
        sql += " AND status=?"
        args.append(status)
    sql += " ORDER BY id DESC LIMIT 3000"
    with get_db() as conn:
        rows = conn.execute(sql, args).fetchall()
        return {"items": [_station_dict(conn, r) for r in rows]}


@app.get("/api/stations/nearby")
def api_stations_nearby(lng: float, lat: float, radius: float = 60):
    """选点去重提示：附近已有标记的站点。"""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, name, lng, lat, status FROM stations").fetchall()
    near = []
    for r in rows:
        d = haversine(lng, lat, r["lng"], r["lat"])
        if d <= max(radius, 10):
            near.append({"id": r["id"], "name": r["name"],
                         "status": r["status"], "distance": round(d)})
    near.sort(key=lambda x: x["distance"])
    return {"items": near[:5]}


@app.get("/api/stations/{sid}")
def api_station_detail(sid: int, sess=Depends(get_session)):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM stations WHERE id=?", (sid,)).fetchone()
        if not row:
            raise HTTPException(404, "站点不存在")
        reviews = conn.execute(
            "SELECT * FROM reviews WHERE station_id=? ORDER BY id DESC LIMIT 100",
            (sid,)).fetchall()
        photos = conn.execute(
            "SELECT id, file, thumb FROM photos WHERE station_id=? ORDER BY id DESC LIMIT 30",
            (sid,)).fetchall()
        return {
            "station": _station_dict(conn, row),
            "reviews": [_review_dict(conn, r, sess["token"]) for r in reviews],
            "photos": [dict(p) for p in photos],
        }


@app.post("/api/stations")
def api_station_create(request: Request, d: StationIn, sess=Depends(write_session)):
    u = current_user(sess)
    if not is_admin(sess):  # 管理员批量导入不受建站限流
        rate_limit("create_station", sess["token"])
    _check_station(d, creating=True)
    t = now_str()
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO stations(name, lng, lat, province, city, district, address, "
            "brand, max_power, power_note, gun_count, corp_account, corp_note, "
            "corp_confirmed_at, truck_ok, truck_note, height_limit, parking, price_note, "
            "open_hours, phone, remark, created_by_session, created_by_user, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (_limit(d.name, 60), d.lng, d.lat, _limit(d.province, 30), _limit(d.city, 30),
             _limit(d.district, 30), _limit(d.address, 200), _limit(d.brand, 40),
             d.max_power, _limit(d.power_note, 100), d.gun_count,
             d.corp_account, _limit(d.corp_note, 200),
             t if d.corp_account != "unknown" else None,
             d.truck_ok, _limit(d.truck_note, 200), d.height_limit,
             d.parking, _limit(d.price_note, 200), _limit(d.open_hours, 100),
             _limit(d.phone, 30), _limit(d.remark, 500),
             sess["token"], u["id"] if u else None, t, t))
        sid = cur.lastrowid
        _station_history(conn, sid, u["display_name"] if u else "匿名司机", "create")
        log_audit(conn, u["display_name"] if u else "匿名司机",
                  "station_create", f"#{sid} {d.name}")
    return {"id": sid}


@app.put("/api/stations/{sid}")
def api_station_update(sid: int, d: StationIn, sess=Depends(write_session)):
    u = current_user(sess)
    _check_station(d, creating=False)
    with get_db() as conn:
        row = conn.execute("SELECT * FROM stations WHERE id=?", (sid,)).fetchone()
        if not row:
            raise HTTPException(404, "站点不存在")
        fields = {
            "name": _limit(d.name, 60), "lng": d.lng, "lat": d.lat,
            "province": _limit(d.province, 30), "city": _limit(d.city, 30),
            "district": _limit(d.district, 30), "address": _limit(d.address, 200),
            "brand": _limit(d.brand, 40), "max_power": d.max_power,
            "power_note": _limit(d.power_note, 100), "gun_count": d.gun_count,
            "corp_account": d.corp_account, "corp_note": _limit(d.corp_note, 200),
            "truck_ok": d.truck_ok, "truck_note": _limit(d.truck_note, 200),
            "height_limit": d.height_limit, "parking": d.parking,
            "price_note": _limit(d.price_note, 200), "open_hours": _limit(d.open_hours, 100),
            "phone": _limit(d.phone, 30), "remark": _limit(d.remark, 500),
        }
        changed = {}
        sets, args = [], []

        def norm(v):
            return None if v in (None, "") else v

        for k, v in fields.items():
            old = row[k]
            if norm(v) != norm(old):
                changed[k] = v
                sets.append(f"{k}=?")
                args.append(v)
        if d.corp_account != "unknown" and d.corp_account != row["corp_account"]:
            sets.append("corp_confirmed_at=?")
            args.append(now_str())
        if not sets:
            return {"id": sid, "changed": 0}
        sets.append("updated_at=?")
        args.append(now_str())
        args.append(sid)
        conn.execute(f"UPDATE stations SET {', '.join(sets)} WHERE id=?", args)
        actor = u["display_name"] if u else "匿名司机"
        _station_history(conn, sid, actor, "update", changed)
        log_audit(conn, actor, "station_update", f"#{sid} {row['name']} 改动 {len(changed)} 项")
    return {"id": sid, "changed": len(changed)}


@app.post("/api/stations/{sid}/status")
def api_station_status(sid: int, d: StatusIn, sess=Depends(write_session)):
    if d.status not in ("ok", "closed"):
        raise HTTPException(422, "状态取值不合法")
    u = current_user(sess)
    with get_db() as conn:
        row = conn.execute("SELECT id, name, status FROM stations WHERE id=?", (sid,)).fetchone()
        if not row:
            raise HTTPException(404, "站点不存在")
        if row["status"] == d.status:
            return {"id": sid, "status": d.status}
        conn.execute("UPDATE stations SET status=?, updated_at=? WHERE id=?",
                     (d.status, now_str(), sid))
        actor = u["display_name"] if u else "匿名司机"
        _station_history(conn, sid, actor, "status", {"from": row["status"], "to": d.status})
        log_audit(conn, actor, "station_status", f"#{sid} {row['name']} -> {d.status}")
    return {"id": sid, "status": d.status}


@app.delete("/api/stations/{sid}")
def api_station_delete(sid: int, sess=Depends(write_session)):
    require_admin(sess)
    with get_db() as conn:
        row = conn.execute("SELECT * FROM stations WHERE id=?", (sid,)).fetchone()
        if not row:
            raise HTTPException(404, "站点不存在")
        for p in conn.execute("SELECT file, thumb FROM photos WHERE station_id=?", (sid,)):
            for f in (p["file"], p["thumb"]):
                try:
                    os.remove(os.path.join(config.PHOTO_DIR, f))
                except OSError:
                    pass
        conn.execute("DELETE FROM stations WHERE id=?", (sid,))
        log_audit(conn, current_user(sess)["display_name"], "station_delete",
                  f"#{sid} {row['name']}")
    return {"ok": True}


# ---------------- 评价 ----------------

@app.post("/api/stations/{sid}/reviews")
def api_review_create(sid: int, d: ReviewIn, sess=Depends(write_session)):
    u = current_user(sess)
    rate_limit("review", sess["token"])
    if not (1 <= d.stars <= 5):
        raise HTTPException(422, "星级需为 1-5")
    tags = [t for t in d.tags if t in TAG_MAP][:8]
    body = _limit(d.body, 1000)
    with get_db() as conn:
        st = conn.execute("SELECT id FROM stations WHERE id=?", (sid,)).fetchone()
        if not st:
            raise HTTPException(404, "站点不存在")
        cur = conn.execute(
            "INSERT INTO reviews(station_id, stars, tags, body, author_name, "
            "created_by_session, created_by_user, created_at) VALUES(?,?,?,?,?,?,?,?)",
            (sid, d.stars, json.dumps(tags, ensure_ascii=False), body,
             u["display_name"] if u else "匿名司机",
             sess["token"], u["id"] if u else None, now_str()))
        rid = cur.lastrowid

        # 挂照片（仅限本人本次会话上传且未关联的照片）
        if d.photo_ids:
            marks = ",".join("?" * len(d.photo_ids))
            conn.execute(
                f"UPDATE photos SET station_id=?, review_id=? "
                f"WHERE id IN ({marks}) AND created_by_session=? AND station_id IS NULL",
                [sid, rid, *d.photo_ids, sess["token"]])

        # 标签联动站点状态（以最新一次为准）
        for k in tags:
            meta = TAG_MAP[k]
            if meta.get("corp"):
                conn.execute("UPDATE stations SET corp_account=?, corp_confirmed_at=? WHERE id=?",
                             (meta["corp"], now_str(), sid))
            if meta.get("truck"):
                conn.execute("UPDATE stations SET truck_ok=? WHERE id=?", (meta["truck"], sid))
            if meta.get("parking"):
                conn.execute("UPDATE stations SET parking=? WHERE id=?", (meta["parking"], sid))
            if meta.get("status"):
                conn.execute("UPDATE stations SET status=? WHERE id=?", (meta["status"], sid))

        _recompute_station(conn, sid)
        conn.execute("UPDATE stations SET updated_at=? WHERE id=?", (now_str(), sid))
        actor = u["display_name"] if u else "匿名司机"
        log_audit(conn, actor, "review_create", f"站点#{sid} 评价#{rid} {d.stars}星")
    return {"id": rid}


@app.delete("/api/reviews/{rid}")
def api_review_delete(rid: int, sess=Depends(write_session)):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM reviews WHERE id=?", (rid,)).fetchone()
        if not row:
            raise HTTPException(404, "评价不存在")
        u = current_user(sess, conn)
        mine = row["created_by_session"] == sess["token"]
        if not (mine or (u and u["is_admin"])):
            raise HTTPException(403, "只能删除自己的评价")
        for p in conn.execute("SELECT file, thumb FROM photos WHERE review_id=?", (rid,)):
            for f in (p["file"], p["thumb"]):
                try:
                    os.remove(os.path.join(config.PHOTO_DIR, f))
                except OSError:
                    pass
        conn.execute("DELETE FROM reviews WHERE id=?", (rid,))
        _recompute_station(conn, row["station_id"])
        log_audit(conn, u["display_name"] if u else "匿名司机",
                  "review_delete", f"站点#{row['station_id']} 评价#{rid}")
    return {"ok": True}


# ---------------- 照片上传 ----------------

@app.post("/api/upload")
async def api_upload(request: Request, files: list[UploadFile] = File(...),
                     sess=Depends(write_session)):
    rate_limit("upload", sess["token"])
    out = []
    for f in files[:6]:
        raw = await f.read()
        if len(raw) > config.PHOTO_MAX_BYTES:
            raise HTTPException(422, "单张照片请小于 5MB")
        try:
            import io
            img = Image.open(io.BytesIO(raw))
            img.verify()
            img = Image.open(io.BytesIO(raw)).convert("RGB")
        except Exception:
            raise HTTPException(422, "只支持 JPG/PNG/WebP 图片")
        fid = uuid.uuid4().hex
        name = fid + ".jpg"
        thumb_name = fid + "_t.jpg"
        img.thumbnail((config.PHOTO_LONG_EDGE, config.PHOTO_LONG_EDGE))
        img.save(os.path.join(config.PHOTO_DIR, name), "JPEG", quality=85)
        img.thumbnail((config.PHOTO_THUMB_EDGE, config.PHOTO_THUMB_EDGE))
        img.save(os.path.join(config.PHOTO_DIR, thumb_name), "JPEG", quality=80)
        with get_db() as conn:
            conn.execute(
                "INSERT INTO photos(station_id, review_id, file, thumb, created_by_session, created_at) "
                "VALUES(NULL, NULL, ?, ?, ?, ?)",
                (name, thumb_name, sess["token"], now_str()))
            row = conn.execute("SELECT id FROM photos WHERE file=?", (name,)).fetchone()
        out.append({"id": row["id"], "file": name,
                    "url": "/media/" + name, "thumb_url": "/media/" + thumb_name})
    return {"items": out}


# ---------------- 收藏 ----------------

@app.get("/api/favorites")
def api_favorites(sess=Depends(get_session)):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT s.* FROM favorites f JOIN stations s ON s.id=f.station_id "
            "WHERE f.session_token=? ORDER BY f.created_at DESC", (sess["token"],)).fetchall()
        return {"items": [_station_dict(conn, r) for r in rows]}


@app.put("/api/favorites/{sid}")
def api_favorite_toggle(sid: int, sess=Depends(write_session)):
    with get_db() as conn:
        if not conn.execute("SELECT id FROM stations WHERE id=?", (sid,)).fetchone():
            raise HTTPException(404, "站点不存在")
        existing = conn.execute(
            "SELECT 1 FROM favorites WHERE session_token=? AND station_id=?",
            (sess["token"], sid)).fetchone()
        if existing:
            conn.execute("DELETE FROM favorites WHERE session_token=? AND station_id=?",
                         (sess["token"], sid))
            fav = False
        else:
            conn.execute(
                "INSERT INTO favorites(session_token, station_id, created_at) VALUES(?,?,?)",
                (sess["token"], sid, now_str()))
            fav = True
    return {"fav": fav}


# ---------------- 我的 ----------------

@app.get("/api/mine")
def api_mine(sess=Depends(get_session)):
    with get_db() as conn:
        sts = conn.execute(
            "SELECT * FROM stations WHERE created_by_session=? OR created_by_user=? "
            "ORDER BY id DESC LIMIT 200", (sess["token"], sess["user_id"] or -1)).fetchall()
        rvs = conn.execute(
            "SELECT * FROM reviews WHERE created_by_session=? OR created_by_user=? "
            "ORDER BY id DESC LIMIT 200", (sess["token"], sess["user_id"] or -1)).fetchall()
        names = {r["id"]: r["name"] for r in
                 conn.execute("SELECT id, name FROM stations").fetchall()}
        reviews = [_review_dict(conn, r, sess["token"]) for r in rvs]
        for rv in reviews:
            rv["station_name"] = names.get(rv["station_id"], "")
        return {"stations": [_station_dict(conn, r) for r in sts], "reviews": reviews}


# ---------------- 登录注册 ----------------

@app.get("/api/auth/me")
def api_me(sess=Depends(get_session)):
    u = current_user(sess)
    return {"user": {"id": u["id"], "username": u["username"], "display_name": u["display_name"],
                     "is_admin": bool(u["is_admin"]), "avatar": u["avatar"]} if u else None}


@app.post("/api/auth/register")
def api_register(request: Request, d: AuthIn, sess=Depends(write_session)):
    from .auth import client_ip
    rate_limit("register", client_ip(request))
    name = d.username.strip()
    if not (2 <= len(name) <= 20):
        raise HTTPException(422, "用户名需为 2-20 个字符")
    if len(d.password) < 6:
        raise HTTPException(422, "密码至少 6 位")
    with get_db() as conn:
        if conn.execute("SELECT 1 FROM users WHERE username=?", (name,)).fetchone():
            raise HTTPException(422, "用户名已被占用")
        cur = conn.execute(
            "INSERT INTO users(username, password_hash, display_name, created_at) "
            "VALUES(?,?,?,?)", (name, hash_password(d.password), name, now_str()))
        conn.execute("UPDATE sessions SET user_id=? WHERE token=?",
                     (cur.lastrowid, sess["token"]))
        log_audit(conn, name, "register", "")
    return {"ok": True}


@app.post("/api/auth/login")
def api_login(request: Request, d: AuthIn, sess=Depends(write_session)):
    from .auth import client_ip
    rate_limit("login", client_ip(request) + "|" + d.username[:40])
    with get_db() as conn:
        urow = conn.execute("SELECT * FROM users WHERE username=?", (d.username.strip(),)).fetchone()
        if not urow or not verify_password(d.password, urow["password_hash"]):
            raise HTTPException(401, "用户名或密码不对")
        conn.execute("UPDATE sessions SET user_id=? WHERE token=?",
                     (urow["id"], sess["token"]))
        log_audit(conn, urow["username"], "login", "")
    return {"ok": True}


@app.post("/api/auth/logout")
def api_logout(sess=Depends(write_session)):
    with get_db() as conn:
        conn.execute("UPDATE sessions SET user_id=NULL WHERE token=?", (sess["token"],))
    return {"ok": True}


# ---------------- 头像 ----------------

class AvatarPresetIn(BaseModel):
    e: str  # emoji
    c: str  # 背景色 #RRGGBB


@app.post("/api/avatar")
async def api_avatar_upload(request: Request, file: UploadFile = File(...),
                            sess=Depends(write_session)):
    u = current_user(sess)
    if not u:
        raise HTTPException(401, "匿名身份没有头像，先登录或注册")
    rate_limit("upload", sess["token"])
    raw = await file.read()
    if len(raw) > config.PHOTO_MAX_BYTES:
        raise HTTPException(422, "图片请小于 5MB")
    name = _avatar_file_save(u["id"], raw)
    value = json.dumps({"t": "file", "f": name}, ensure_ascii=False)
    with get_db() as conn:
        _set_avatar(conn, u["id"], value)
        log_audit(conn, u["display_name"], "avatar_update", "photo")
    return {"ok": True, "avatar": value}


@app.post("/api/avatar/preset")
def api_avatar_preset(request: Request, d: AvatarPresetIn, sess=Depends(write_session)):
    import re
    u = current_user(sess)
    if not u:
        raise HTTPException(401, "匿名身份没有头像，先登录或注册")
    e = d.e.strip()[:8]
    if not e or not re.fullmatch(r"#[0-9a-fA-F]{6}", d.c.strip()):
        raise HTTPException(422, "头像参数不合法")
    value = json.dumps({"t": "preset", "e": e, "c": d.c.strip()}, ensure_ascii=False)
    with get_db() as conn:
        _set_avatar(conn, u["id"], value)
        log_audit(conn, u["display_name"], "avatar_update", f"preset {e}")
    return {"ok": True, "avatar": value}


# ---------------- 管理 ----------------

@app.get("/api/admin/users")
def api_admin_users(sess=Depends(get_session)):
    require_admin(sess)
    with get_db() as conn:
        rows = conn.execute(
            "SELECT u.id, u.username, u.display_name, u.is_admin, u.created_at, "
            "(SELECT COUNT(*) FROM stations s WHERE s.created_by_user=u.id) AS stations, "
            "(SELECT COUNT(*) FROM reviews r WHERE r.created_by_user=u.id) AS reviews "
            "FROM users u ORDER BY u.id").fetchall()
    return {"items": [dict(r) for r in rows]}


@app.post("/api/admin/users/{uid}/role")
def api_admin_role(uid: int, d: RoleIn, sess=Depends(write_session)):
    require_admin(sess)
    with get_db() as conn:
        if not conn.execute("SELECT id FROM users WHERE id=?", (uid,)).fetchone():
            raise HTTPException(404, "用户不存在")
        conn.execute("UPDATE users SET is_admin=? WHERE id=?", (1 if d.is_admin else 0, uid))
        log_audit(conn, current_user(sess, conn)["display_name"],
                  "user_role", f"#{uid} -> {'admin' if d.is_admin else 'user'}")
    return {"ok": True}


@app.post("/api/admin/users/{uid}/password")
def api_admin_password(uid: int, d: PasswordIn, sess=Depends(write_session)):
    require_admin(sess)
    if len(d.password) < 6:
        raise HTTPException(422, "密码至少 6 位")
    with get_db() as conn:
        if not conn.execute("SELECT id FROM users WHERE id=?", (uid,)).fetchone():
            raise HTTPException(404, "用户不存在")
        conn.execute("UPDATE users SET password_hash=? WHERE id=?",
                     (hash_password(d.password), uid))
        log_audit(conn, current_user(sess, conn)["display_name"], "user_password", f"#{uid}")
    return {"ok": True}


@app.get("/api/admin/history")
def api_admin_history(station_id: int = 0, sess=Depends(get_session)):
    require_admin(sess)
    sql = ("SELECT h.*, s.name AS station_name FROM station_history h "
           "LEFT JOIN stations s ON s.id=h.station_id ")
    args = []
    if station_id:
        sql += "WHERE h.station_id=? "
        args.append(station_id)
    sql += "ORDER BY h.id DESC LIMIT 300"
    with get_db() as conn:
        rows = conn.execute(sql, args).fetchall()
    return {"items": [dict(r) for r in rows]}


@app.get("/api/admin/reviews")
def api_admin_reviews(sess=Depends(get_session)):
    require_admin(sess)
    with get_db() as conn:
        rows = conn.execute(
            "SELECT r.*, s.name AS station_name FROM reviews r "
            "JOIN stations s ON s.id=r.station_id ORDER BY r.id DESC LIMIT 200").fetchall()
        items = []
        for r in rows:
            d = _review_dict(conn, r)
            d["station_name"] = r["station_name"]
            items.append(d)
    return {"items": items}


@app.get("/api/admin/export")
def api_admin_export(sess=Depends(get_session)):
    require_admin(sess)
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    corp_label = {"yes": "可用", "no": "不可用", "unknown": "不确定"}
    yn = {"yes": "可以", "no": "不行", "unknown": "不确定"}
    pk = {"free": "免费", "paid": "收费", "unknown": "不确定"}
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM stations ORDER BY city, id").fetchall()
        data = [[
            r["id"], r["name"], r["city"], r["district"], r["address"], r["brand"],
            r["max_power"], r["gun_count"], corp_label.get(r["corp_account"]), r["corp_note"],
            r["corp_confirmed_at"], yn.get(r["truck_ok"]), r["height_limit"],
            pk.get(r["parking"]), r["price_note"], r["open_hours"], r["phone"],
            r["rating"], r["review_count"], "正常" if r["status"] == "ok" else "已关闭",
            user_of(conn, r), r["created_at"], r["remark"],
        ] for r in rows]
    wb = Workbook()
    ws = wb.active
    ws.title = "充电站"
    head = ["ID", "名称", "城市", "区", "地址", "品牌", "最大功率kW", "枪数",
            "企业账户", "企业账户说明", "确认时间", "货车可进", "限高m",
            "停车", "电价说明", "营业时间", "电话", "评分", "评价数", "状态",
            "标记人", "标记时间", "备注"]
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="00A651")
    for row in data:
        ws.append(row)
    widths = [6, 30, 12, 14, 40, 14, 12, 8, 10, 24, 20, 10, 8, 8, 20, 16, 16, 6, 8, 8, 12, 20, 30]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[chr(64 + i) if i <= 26 else "A"].width = w
    path = os.path.join(config.EXPORT_DIR, f"充电站导出_{now_str().replace(' ', '_').replace(':', '')}.xlsx")
    wb.save(path)
    return FileResponse(path, filename=os.path.basename(path))
