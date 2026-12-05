# -*- coding: utf-8 -*-
"""接口冒烟测试：pytest -q"""
import io
import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image

H = {"X-Requested-With": "fetch"}


def png_bytes():
    img = Image.new("RGB", (8, 8), (0, 166, 81))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture()
def client():
    from app.main import app
    with TestClient(app) as c:
        yield c


def mk_station(client, name, lng=114.0579, lat=22.5431, **kw):
    payload = {"name": name, "lng": lng, "lat": lat, "city": "深圳市",
               "district": "南山区", "brand": "特来电", "max_power": 120,
               "corp_account": "unknown"}
    payload.update(kw)
    r = client.post("/api/stations", json=payload, headers=H)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_health(client):
    r = client.get("/api/now")
    assert r.status_code == 200
    assert "time" in r.json()


def test_write_requires_custom_header(client):
    r = client.post("/api/stations", json={"name": "x", "lng": 114, "lat": 22})
    assert r.status_code == 403


def test_anon_create_and_nearby_dedupe(client):
    sid = mk_station(client, " anonymous站A", lng=114.0600, lat=22.5400)
    r = client.get(f"/api/stations/{sid}")
    st = r.json()["station"]
    assert st["creator"] == "匿名司机"
    assert st["corp_account"] == "unknown"

    nr = client.get(f"/api/stations/nearby?lng=114.06001&lat=22.54001&radius=60").json()
    assert nr["items"], "附近应有已有站点提示"
    assert nr["items"][0]["id"] == sid

    # 坐标越界拒绝
    bad = client.post("/api/stations", json={"name": "bad", "lng": 500, "lat": 22}, headers=H)
    assert bad.status_code == 422


def test_review_updates_corp_and_rating(client):
    sid = mk_station(client, "企业账户联动站", lng=114.0700, lat=22.5500)
    r = client.post(f"/api/stations/{sid}/reviews", json={
        "stars": 5, "tags": ["corp_yes", "truck_ok"], "body": "能刷企业卡，货车进得去",
    }, headers=H)
    assert r.status_code == 200, r.text
    rid = r.json()["id"]

    st = client.get(f"/api/stations/{sid}").json()
    assert st["station"]["corp_account"] == "yes"
    assert st["station"]["truck_ok"] == "yes"
    assert st["station"]["corp_confirmed_at"]
    assert st["station"]["rating"] == 5
    assert st["reviews"][0]["mine"] is True

    # 删除自己的评价后评分归零
    d = client.delete(f"/api/reviews/{rid}", headers=H)
    assert d.status_code == 200
    st2 = client.get(f"/api/stations/{sid}").json()
    assert st2["station"]["review_count"] == 0
    assert st2["station"]["rating"] == 0


def test_upload_and_review_photo(client):
    up = client.post("/api/upload", files={"files": ("a.png", png_bytes(), "image/png")}, headers=H)
    assert up.status_code == 200, up.text
    item = up.json()["items"][0]
    assert item["url"].startswith("/media/")

    # 非图片拒绝
    bad = client.post("/api/upload", files={"files": ("a.txt", b"hello", "text/plain")}, headers=H)
    assert bad.status_code == 422

    sid = mk_station(client, "照片站", lng=114.0800, lat=22.5600)
    client.post(f"/api/stations/{sid}/reviews", json={
        "stars": 4, "tags": [], "body": "有图", "photo_ids": [item["id"]],
    }, headers=H)
    detail = client.get(f"/api/stations/{sid}").json()
    assert len(detail["photos"]) == 1
    assert detail["reviews"][0]["photos"]


def test_register_login_admin_flow(client):
    me = client.get("/api/auth/me").json()
    assert me["user"] is None

    reg = client.post("/api/auth/register", json={"username": "张司机01", "password": "secret1"}, headers=H)
    assert reg.status_code == 200, reg.text
    me = client.get("/api/auth/me").json()
    assert me["user"]["display_name"] == "张司机01"
    assert me["user"]["is_admin"] is False

    # 非管理员访问管理接口
    assert client.get("/api/admin/users").status_code == 403

    # 管理员登录
    lo = client.post("/api/auth/login", json={"username": "admin", "password": "admin123456"}, headers=H)
    assert lo.status_code == 200, lo.text
    me = client.get("/api/auth/me").json()
    assert me["user"]["is_admin"] is True

    users = client.get("/api/admin/users").json()["items"]
    target = next(u for u in users if u["username"] == "张司机01")
    assert client.post(f"/api/admin/users/{target['id']}/password",
                       json={"password": "newpass9"}, headers=H).status_code == 200

    # 登出后用新密码登录
    client.post("/api/auth/logout", headers=H)
    lo2 = client.post("/api/auth/login", json={"username": "张司机01", "password": "newpass9"}, headers=H)
    assert lo2.status_code == 200


def test_favorites_toggle(client):
    sid = mk_station(client, "收藏站", lng=114.0900, lat=22.5700)
    r1 = client.put(f"/api/favorites/{sid}", headers=H).json()
    assert r1["fav"] is True
    ids = [s["id"] for s in client.get("/api/favorites").json()["items"]]
    assert sid in ids
    r2 = client.put(f"/api/favorites/{sid}", headers=H).json()
    assert r2["fav"] is False


def test_mine_lists_session_contributions(client):
    sid = mk_station(client, "我的贡献站", lng=114.1000, lat=22.5800)
    mine = client.get("/api/mine").json()
    assert any(s["id"] == sid for s in mine["stations"])


def test_status_and_edit_history(client):
    sid = mk_station(client, "状态站", lng=114.1100, lat=22.5900)
    r = client.put(f"/api/stations/{sid}", json={
        "name": "状态站改", "lng": 114.1100, "lat": 22.5900,
        "brand": "星星充电", "max_power": 240, "corp_account": "no",
    }, headers=H)
    assert r.status_code == 200 and r.json()["changed"] >= 2
    r2 = client.post(f"/api/stations/{sid}/status", json={"status": "closed"}, headers=H)
    assert r2.status_code == 200
    st = client.get(f"/api/stations/{sid}").json()["station"]
    assert st["status"] == "closed"
    # status=ok 参数过滤掉已关闭（前端默认勾选“隐藏已关闭”）
    lst = client.get("/api/stations?status=ok").json()["items"]
    assert st["id"] not in [s["id"] for s in lst]
    assert st["id"] in [s["id"] for s in client.get("/api/stations").json()["items"]]


def test_admin_export_xlsx(client):
    mk_station(client, "导出站", lng=114.1200, lat=22.6000)
    client.post("/api/auth/login", json={"username": "admin", "password": "admin123456"}, headers=H)
    r = client.get("/api/admin/export")
    assert r.status_code == 200
    assert r.content[:2] == b"PK"  # xlsx 是 zip


def test_amap_proxy_guards(client, monkeypatch):
    from app import config
    # 未配 JS Key/密钥 -> 整个代理 503
    monkeypatch.setattr(config, "AMAP_KEY", "")
    monkeypatch.setattr(config, "AMAP_SECRET", "")
    assert client.get("/_AMapService/v3/ip").status_code == 503

    # 配了 JS Key 但没配 Web服务 Key -> 手工 REST 调用被拒（平台匹配保护）
    monkeypatch.setattr(config, "AMAP_KEY", "k")
    monkeypatch.setattr(config, "AMAP_SECRET", "s")
    monkeypatch.setattr(config, "AMAP_WEB_KEY", "")
    r = client.get("/_AMapService/v3/ip")
    assert r.json()["info"] == "AMAP_WEB_KEY_MISSING"


def test_cities_endpoint(client):
    mk_station(client, "城市聚合站", lng=114.1300, lat=22.6100, city="东莞市")
    r = client.get("/api/cities").json()
    assert any(c["city"] == "东莞市" for c in r)


def test_avatar_preset_upload_and_display(client):
    client.post("/api/auth/register", json={"username": "货车老李", "password": "secret1"}, headers=H)
    assert client.get("/api/auth/me").json()["user"]["avatar"] is None

    # 预设头像
    r = client.post("/api/avatar/preset", json={"e": "🚛", "c": "#00A651"}, headers=H)
    assert r.status_code == 200, r.text
    av = r.json()["avatar"]
    assert "preset" in av and "🚛" in av
    assert client.get("/api/auth/me").json()["user"]["avatar"] == av

    # 非法颜色拒绝
    bad = client.post("/api/avatar/preset", json={"e": "🚛", "c": "red"}, headers=H)
    assert bad.status_code == 422

    # 该用户的站点/评价带出头像
    st = client.post("/api/stations", json={"name": "头像站", "lng": 114.14, "lat": 22.62},
                     headers=H).json()["id"]
    client.post(f"/api/stations/{st}/reviews", json={"stars": 5, "tags": [], "body": "好"}, headers=H)
    detail = client.get(f"/api/stations/{st}").json()
    assert detail["station"]["creator_avatar"] == av
    assert detail["reviews"][0]["author_avatar"] == av

    # 上传照片头像（服务端居中方裁 + 转码）
    up = client.post("/api/avatar", files={"file": ("me.png", png_bytes(), "image/png")}, headers=H)
    assert up.status_code == 200, up.text
    fname = json.loads(up.json()["avatar"])["f"]
    assert client.get(f"/media/{fname}").status_code == 200
    assert client.get("/api/auth/me").json()["user"]["avatar"] == up.json()["avatar"]

    # 垃圾图片拒绝
    badup = client.post("/api/avatar", files={"file": ("x.txt", b"hello", "text/plain")}, headers=H)
    assert badup.status_code == 422

    # 登出后匿名不能设头像
    client.post("/api/auth/logout", headers=H)
    assert client.post("/api/avatar/preset", json={"e": "⚡", "c": "#00A651"},
                       headers=H).status_code == 401
