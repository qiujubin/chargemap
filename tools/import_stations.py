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
            return float(lng), float(lat), "geocode:" + g.get("level", "")
    return None


def clean_name(name):
    """去掉【重卡大巴可用】这类前缀和（重卡可充）这类后缀，提高 POI 命中率。"""
    import re
    return re.sub(r"【[^】]*】", "", re.sub(r"（[^）]*）", "", name)).strip()


def lcs_len(a, b):
    """最长公共连续子串长度（用于判断 POI 候选与站名是否真的同一个站）。"""
    import re as _re
    if not a or not b:
        return 0
    m = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    best = 0
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                m[i][j] = m[i - 1][j - 1] + 1
                best = max(best, m[i][j])
    return best


def poi_search(name, city):
    """按站名在高德 POI 库搜充电站——桩的真实位置，精度远高于地址地理编码。
    候选必须与站名高度相似（最长公共子串 >= 6），防止「易速达」误配到「丹竹头」。"""
    base_kw = clean_name(name)
    seen = set()
    best = None  # (lcs, lng, lat, poi_name)
    for kw in (base_kw, base_kw[:12], name):
        if not kw or kw in seen:
            continue
        seen.add(kw)
        try:
            r = httpx.get("https://restapi.amap.com/v3/place/text", params={
                "key": config.AMAP_WEB_KEY, "keywords": kw, "city": city,
                "citylimit": "true", "offset": 5, "page": 1,
                "types": "011100"}, timeout=10)  # 011100=充电站
            d = r.json()
        except Exception:
            time.sleep(0.5)
            continue
        pois = d.get("pois") or [] if d.get("status") == "1" else []
        for p in pois:
            loc = p.get("location", "")
            if "," not in loc:
                continue
            pname = p.get("name", "")
            score = lcs_len(base_kw, pname)
            if best is None or score > best[0]:
                best = (score, float(loc.split(",")[0]), float(loc.split(",")[1]), pname)
        if best and best[0] >= len(base_kw):  # 完全包含，不必再试
            break
        time.sleep(0.35)
    if best and best[0] >= 6:
        return best[1], best[2], f"poi:{best[3]}"
    return None


def resolve_location(name, prov, city, dist, addr):
    """POI 搜索优先（精确），地址地理编码兜底（粗）。返回 (lng, lat, 来源)。"""
    return poi_search(name, city) or geocode(f"{prov}{city}{dist}{addr}")


def main():
    xlsx, base, user, pw = sys.argv[1], sys.argv[2].rstrip("/"), sys.argv[3], sys.argv[4]
    dry = "--dry-run" in sys.argv
    fix = "--fix" in sys.argv  # 按站名匹配已导入站点，原地修正坐标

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
    print(f"现有站点 {len(existing)} 个（用于去重/修正）")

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

        res = resolve_location(name, prov, city, dist, addr)
        if res is None:
            fail += 1
            failures.append((i, name, "POI 搜索与地理编码均失败"))
            print(f"  [x] 行{i} {name}: 定位失败")
            continue
        lng, lat, src = res

        payload = {
            "name": name, "lng": lng, "lat": lat,
            "province": prov, "city": city, "district": dist, "address": addr,
            "brand": "特来电", "corp_account": "yes",
            "corp_note": "特来电企业账户实测可用（2026-11 账单口径）",
            "corp_confirmed_at": None,
            "max_power": max_power, "power_note": "；".join(parts),
            "truck_ok": truck_ok, "truck_note": truck_note,
            "remark": remark,
        }

        # --fix：同名站已存在 -> 原地修正坐标
        match = next((s for s in existing if s["name"] == name), None)
        if fix and match and not dry:
            resp = c.put(f"/api/stations/{match['id']}", json=payload)
            if resp.status_code == 200:
                d = haversine(match["lng"], match["lat"], lng, lat)
                ok += 1
                print(f"  [fix] 行{i} {name}: #{match['id']} 移动 {d:.0f}m ({lng:.4f},{lat:.4f}) {src}")
            else:
                fail += 1
                failures.append((i, name, resp.text[:120]))
                print(f"  [x] 行{i} {name}: {resp.text[:120]}")
            time.sleep(0.4)
            continue

        # 新建：与现有站 80m 内且同名 -> 跳过
        dup = None
        for s in existing:
            if s["name"] == name and haversine(lng, lat, s["lng"], s["lat"]) < 80:
                dup = s
                break
        if dup:
            skip += 1
            print(f"  [=] 行{i} {name}: 已存在 #{dup['id']}，跳过")
            continue
        if dry:
            ok += 1
            print(f"  [+] 行{i} {name}: ({lng:.4f},{lat:.4f}) {src} power={max_power}")
            time.sleep(0.4)
            continue

        resp = c.post("/api/stations", json=payload)
        if resp.status_code == 200:
            ok += 1
            print(f"  [+] 行{i} {name}: #{resp.json()['id']} ({lng:.4f},{lat:.4f}) {src}")
            existing.append(resp.json() | {"name": name, "lng": lng, "lat": lat})
        else:
            fail += 1
            failures.append((i, name, resp.text[:120]))
            print(f"  [x] 行{i} {name}: {resp.text[:120]}")
        time.sleep(0.4)

    print(f"\n完成：处理 {ok}，跳过 {skip}，失败 {fail}")
    for i, name, why in failures:
        print(f"  失败 行{i} {name}: {why}")


if __name__ == "__main__":
    main()
