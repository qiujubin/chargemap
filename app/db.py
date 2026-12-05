# -*- coding: utf-8 -*-
"""SQLite 数据层：建表与迁移、连接管理、每日自动备份、留痕。"""
import math
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    display_name  TEXT NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    avatar        TEXT,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token      TEXT PRIMARY KEY,
    user_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    last_seen  TEXT NOT NULL,
    ip         TEXT
);

CREATE TABLE IF NOT EXISTS stations (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT NOT NULL,
    lng              REAL NOT NULL,
    lat              REAL NOT NULL,
    province         TEXT DEFAULT '',
    city             TEXT DEFAULT '',
    district         TEXT DEFAULT '',
    address          TEXT DEFAULT '',
    brand            TEXT DEFAULT '',
    max_power        REAL,
    power_note       TEXT DEFAULT '',
    gun_count        INTEGER,
    corp_account     TEXT NOT NULL DEFAULT 'unknown',  -- yes / no / unknown
    corp_note        TEXT DEFAULT '',
    corp_confirmed_at TEXT,
    truck_ok         TEXT NOT NULL DEFAULT 'unknown',  -- yes / no / unknown
    truck_note       TEXT DEFAULT '',
    height_limit     REAL,
    parking          TEXT DEFAULT 'unknown',           -- free / paid / unknown
    price_note       TEXT DEFAULT '',
    open_hours       TEXT DEFAULT '',
    phone            TEXT DEFAULT '',
    remark           TEXT DEFAULT '',
    rating           REAL NOT NULL DEFAULT 0,
    review_count     INTEGER NOT NULL DEFAULT 0,
    status           TEXT NOT NULL DEFAULT 'ok',       -- ok / closed
    created_by_session TEXT,
    created_by_user    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_stations_geo  ON stations(lat, lng);
CREATE INDEX IF NOT EXISTS idx_stations_city ON stations(city);

CREATE TABLE IF NOT EXISTS reviews (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    station_id         INTEGER NOT NULL REFERENCES stations(id) ON DELETE CASCADE,
    stars              INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5),
    tags               TEXT NOT NULL DEFAULT '[]',   -- JSON 数组（标签 key）
    body               TEXT NOT NULL DEFAULT '',
    author_name        TEXT NOT NULL DEFAULT '匿名司机',
    created_by_session TEXT,
    created_by_user    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reviews_station ON reviews(station_id);

CREATE TABLE IF NOT EXISTS photos (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    station_id         INTEGER REFERENCES stations(id) ON DELETE CASCADE,
    review_id          INTEGER REFERENCES reviews(id) ON DELETE CASCADE,
    file               TEXT NOT NULL,
    thumb              TEXT NOT NULL,
    created_by_session TEXT,
    created_at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_photos_station ON photos(station_id);
CREATE INDEX IF NOT EXISTS idx_photos_review  ON photos(review_id);

CREATE TABLE IF NOT EXISTS favorites (
    session_token TEXT NOT NULL,
    station_id    INTEGER NOT NULL REFERENCES stations(id) ON DELETE CASCADE,
    created_at    TEXT NOT NULL,
    PRIMARY KEY (session_token, station_id)
);

CREATE TABLE IF NOT EXISTS station_history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    station_id INTEGER NOT NULL,
    actor      TEXT NOT NULL,
    action     TEXT NOT NULL,       -- create / update / status / delete
    detail     TEXT NOT NULL DEFAULT '',   -- JSON：变更的字段
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    actor      TEXT NOT NULL,
    action     TEXT NOT NULL,
    detail     TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def get_db():
    os.makedirs(config.DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    # 传统回滚日志模式：提交直接落盘，便于备份；WAL 会产生 -wal/-shm 旁文件
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def haversine(lng1, lat1, lng2, lat2):
    """两点球面距离（米）。"""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def log_audit(conn, actor, action, detail=""):
    conn.execute(
        "INSERT INTO audit_log(actor, action, detail, created_at) VALUES(?,?,?,?)",
        (actor, action, str(detail)[:2000], now_str()))


def get_meta(conn, key, default=""):
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(conn, key, value):
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


# ---------------- 管理员引导 ----------------

def _ensure_admin():
    if not (config.ADMIN_USERNAME and config.ADMIN_PASSWORD):
        return
    with get_db() as conn:
        if conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"] > 0:
            return
        from .auth import hash_password
        conn.execute(
            "INSERT INTO users(username, password_hash, display_name, is_admin, created_at) "
            "VALUES(?,?,?,1,?)",
            (config.ADMIN_USERNAME, hash_password(config.ADMIN_PASSWORD),
             config.ADMIN_USERNAME, now_str()))
        print("  已创建管理员账号: %s" % config.ADMIN_USERNAME, flush=True)


# ---------------- 每日自动备份 ----------------

def auto_backup(keep=30):
    os.makedirs(os.path.join(config.DATA_DIR, "backups"), exist_ok=True)
    today = datetime.now().strftime("%Y%m%d")
    dst = os.path.join(config.DATA_DIR, "backups", f"chargemap_{today}.db")
    if os.path.isfile(dst):
        return
    src = sqlite3.connect(config.DB_PATH)
    out = sqlite3.connect(dst)
    try:
        src.backup(out)
    finally:
        out.close()
        src.close()
    snaps = sorted(f for f in os.listdir(os.path.join(config.DATA_DIR, "backups"))
                   if f.startswith("chargemap_") and f.endswith(".db"))
    for old in snaps[:-keep]:
        try:
            os.remove(os.path.join(config.DATA_DIR, "backups", old))
        except OSError:
            pass


def _backup_loop():
    last = None
    while True:
        try:
            today = datetime.now().strftime("%Y%m%d")
            if last and today != last and os.path.isfile(config.DB_PATH):
                auto_backup()
            last = today
        except Exception:
            pass
        threading.Event().wait(1800)


def _start_backup_thread():
    t = threading.Thread(target=_backup_loop, daemon=True)
    t.start()


def init_db():
    os.makedirs(config.DATA_DIR, exist_ok=True)
    os.makedirs(config.PHOTO_DIR, exist_ok=True)
    os.makedirs(config.EXPORT_DIR, exist_ok=True)
    with get_db() as conn:
        conn.executescript(SCHEMA)
        # 旧库迁移：users.avatar（头像：JSON {"t":"preset"|"file",...}）
        cols = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
        if "avatar" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN avatar TEXT")
    _ensure_admin()
    if os.environ.get("CHARGEMAP_NO_BACKUP_THREAD") != "1":
        _start_backup_thread()
