# -*- coding: utf-8 -*-
"""充电桩清单 Excel 批量导入（针对「电站汇总(分车型)」sheet，workbuddy 账单分析产物）。

用法：
  python tools/import_stations.py <xlsx路径> <API地址> <用户名> <密码> [--dry-run]
例：
  python tools/import_stations.py 充电桩清单_20261205_v3.xlsx http://119.91.203.134:8510 admin ****

流程：解析行 -> 拼省市区地址调高德地理编码（Web服务 Key，读项目 .env）->
近距同名去重 -> POST /api/stations。约 0.4s/站（地理编码 QPS 限制）。
"""
import os
import sys
import time

import httpx
import openpyxl

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import config  # noqa: E402  复用 .env 的 AMAP_WEB_KEY


def num(v):
    try:
        return float(str(v))
    except (TypeError, ValueError):
        return None


def haversine(lng1, lat1, lng2, lat2):
    import math
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def geocode(query):
    r = httpx.get("https://restapi.amap.com/v3/geocode/geo",
                  params={"key": config.AMAP_WEB_KEY, "address": query}, timeout=10)
    d = r.json()
    if d.get("status") == "1" and d.get("geocodes"):
        g = d["geocodes"][0]
        loc = g.get("location", "")
        if "," in loc:
            lng, lat = loc.split(",")
            return float(lng), float(lat), g.get("level", "")
    return None


def main():
    xlsx, base, user, pw = sys.argv[1], sys.argv[2].rstrip("/"), sys.argv[3], sys.argv[4]
    dry = "--dry-run" in sys.argv

    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    ws = wb["电站汇总(分车型)"]
    rows = list(ws.iter_rows(values_only=True))
    data = [r for r in rows[2:] if r and r[4]]
    print(f"解析到 {len(data)} 个电站")

    c = httpx.Client(base_url=base, timeout=20, headers={"X-Requested-With": "fetch"})
    if not dry:
        resp = c.post("/api/auth/login", json={"username": user, "password": pw})
        if resp.status_code != 200:
            sys.exit(f"管理员登录失败: {resp.text}")
        print("管理员登录 OK")

    existing = c.get("/api/stations").json()["items"]
    print(f"现有站点 {len(existing)} 个（用于去重）")

    ok = skip = fail = 0
    failures = []
    for i, r in enumerate(data, start=3):
        name = str(r[4]).strip()
        prov, city, dist = str(r[1] or "").strip(), str(r[2] or "").strip(), str(r[3] or "").strip()
        addr = str(r[20] or "").strip()
        p42n, p42a, p42pk = num(r[5]), num(r[6]), num(r[7])
        p78n, p78a, p78pk, p78p90 = num(r[8]), num(r[9]), num(r[10]), num(r[11])
        judge = str(r[14] or "").strip()
        hwy = str(r[19] or "").strip() == "是"
        conf = str(r[21] or "").strip()

        max_power = p78pk or p78p90 or p42pk
        parts = [p for p in [judge,
                             f"4.2米实测均值{p42a:g}kW" if p42a else "",
                             f"7.8米实测均值{p78a:g}kW" if p78a else "",
                             f"7.8米P90 {p78p90:g}kW" if p78p90 else ""] if p]
        truck_ok = "yes" if (p78n or 0) > 0 else "unknown"
        truck_note = ("7.8米中卡实测充电" if truck_ok == "yes"
                      else ("4.2米轻卡实测充电" if (p42n or 0) > 0 else ""))
        remark = "⚡高速服务区站点" if hwy else ""
        if conf and conf != "高":
            remark = (remark + "；" if remark else "") + f"定位精度：{conf}"

        # 去重：与现有站 80m 内且同名 -> 跳过
        dup = None
        geo = geocode(f"{prov}{city}{dist}{addr}")
        if geo is None:
            fail += 1
            failures.append((i, name, "地理编码失败"))
            print(f"  [x] 行{i} {name}: 地理编码失败")
            continue
        lng, lat, level = geo
        for s in existing:
            if s["name"] == name and haversine(lng, lat, s["lng"], s["lat"]) < 80:
                dup = s
                break
        if dup:
            skip += 1
            print(f"  = 行{i} {name}: 已存在 #{dup['id']}，跳过")
            continue
        if dry:
            ok += 1
            print(f"  [+] 行{i} {name}: ({lng:.4f},{lat:.4f}) level={level} power={max_power}")
            time.sleep(0.4)
            continue

        resp = c.post("/api/stations", json={
            "name": name, "lng": lng, "lat": lat,
            "province": prov, "city": city, "district": dist, "address": addr,
            "brand": "特来电", "corp_account": "yes",
            "corp_note": "特来电企业账户实测可用（2026-11 账单口径）",
            "corp_confirmed_at": None,
            "max_power": max_power, "power_note": "；".join(parts),
            "truck_ok": truck_ok, "truck_note": truck_note,
            "remark": remark,
        })
        if resp.status_code == 200:
            ok += 1
            print(f"  [+] 行{i} {name}: #{resp.json()['id']} ({lng:.4f},{lat:.4f}) level={level}")
            existing.append(resp.json() | {"name": name, "lng": lng, "lat": lat})
        else:
            fail += 1
            failures.append((i, name, resp.text[:120]))
            print(f"  [x] 行{i} {name}: {resp.text[:120]}")
        time.sleep(0.4)

    print(f"\n完成：新建 {ok}，跳过 {skip}，失败 {fail}")
    for i, name, why in failures:
        print(f"  失败 行{i} {name}: {why}")


if __name__ == "__main__":
    main()
