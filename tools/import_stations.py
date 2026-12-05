# -*- coding: utf-8 -*-
"""充电桩清单 Excel 批量导入（workbuddy 账单分析产物）。

支持两种格式（自动检测 sheet）：
  ①「电站汇总(分车型)」：特来电/多运营商清单，无坐标 -> POI 搜索优先 + 地址地理编码兜底
  ②「电站汇总」且含「经纬度」列：非一等自带坐标清单 -> 直接用坐标，缺省市区用逆地理补

用法：
  python tools/import_stations.py <xlsx路径> <API地址> <用户名> <密码> [--dry-run] [--fix]
例：
  python tools/import_stations.py 充电桩清单.xlsx http://119.91.203.134:8510 admin **** --fix

--fix：按站名匹配已导入站点，原地修正（用于坐标纠偏）。
"""
import os
import re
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


def regeo(lng, lat):
    """逆地理：补省份/城市（自带坐标清单往往缺省市列）。注意 API 实际返回键是单数 regeocode。"""
    try:
        r = httpx.get("https://restapi.amap.com/v3/geocode/regeo",
                      params={"key": config.AMAP_WEB_KEY,
                              "location": f"{lng:.6f},{lat:.6f}"}, timeout=10)
        d = r.json()
        r0 = d.get("regeocode")
        if r0 is None:
            rcs = d.get("regeocodes") or []
            r0 = rcs[0] if rcs else None
        if r0:
            ac = r0.get("addressComponent", {})
            city = ac.get("city") or ""
            if isinstance(city, list) or city == ac.get("province", ""):
                city = ""
            return str(ac.get("province") or ""), str(city), str(ac.get("district") or "")
    except Exception:
        pass
    return "", "", ""


def clean_name(name):
    """去掉【重卡大巴可用】这类前缀和（重卡可充）这类后缀，提高 POI 命中率。"""
    return re.sub(r"【[^】]*】", "", re.sub(r"（[^）]*）", "", name)).strip()


def lcs_len(a, b):
    """最长公共连续子串长度（判断 POI 候选与站名是否真的同一个站）。"""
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


# ---------------- 两种 sheet 解析为统一 record ----------------

def parse_teled(wb):
    """①电站汇总(分车型)：特来电/多运营商清单（无坐标）。"""
    ws = wb["电站汇总(分车型)"]
    rows = list(ws.iter_rows(values_only=True))
    recs = []
    for r in rows[2:]:
        if not r or not r[4]:
            continue
        name = str(r[4]).strip()
        prov, city, dist = str(r[1] or "").strip(), str(r[2] or "").strip(), str(r[3] or "").strip()
        addr = str(r[20] or "").strip()
        conf = str(r[21] or "").strip()
        p42n, p42a, p42pk = num(r[5]), num(r[6]), num(r[7])
        p78n, p78a, p78pk, p78p90 = num(r[8]), num(r[9]), num(r[10]), num(r[11])
        judge = str(r[14] or "").strip()
        hwy = str(r[19] or "").strip() == "是"
        max_power = p78pk or p78p90 or p42pk
        parts = [p for p in [judge,
                             f"4.2米实测均值{p42a:g}kW" if p42a else "",
                             f"7.8米实测均值{p78a:g}kW" if p78a else "",
                             f"7.8米P90 {p78p90:g}kW" if p78p90 else ""] if p]
        remark = "⚡高速服务区站点" if hwy else ""
        if conf and conf != "高":
            remark = (remark + "；" if remark else "") + f"定位精度：{conf}"
        recs.append({
            "name": name, "prov": prov, "city": city, "dist": dist, "addr": addr,
            "lng": None, "lat": None, "gun_count": None,
            "brand": "特来电", "corp_note": "特来电企业账户实测可用（2026-11 账单口径）",
            "max_power": max_power, "power_note": "；".join(parts),
            "truck_ok": "yes" if (p78n or 0) > 0 else "unknown",
            "truck_note": ("7.8米中卡实测充电" if (p78n or 0) > 0
                           else ("4.2米轻卡实测充电" if (p42n or 0) > 0 else "")),
            "remark": remark,
        })
    return recs


def parse_feiyi(wb):
    """②电站汇总（含经纬度列）：非一等自带坐标清单（单行表头）。"""
    ws = wb["电站汇总"]
    rows = list(ws.iter_rows(values_only=True))
    recs = []
    for r in rows[1:]:
        if not r or not r[1]:
            continue
        name_raw = str(r[1]).strip()
        srv = str(r[2] or "").strip()
        dist = str(r[3] or "").strip()
        guns = num(r[6])
        car_avg, car_peak = num(r[11]), num(r[14])
        gun_peak = num(r[16])
        price = num(r[10])
        # 名称列常被截断（如"…广州方"），用服务站列重组干净名称
        name = name_raw
        if not name.endswith("）"):
            loc = srv.split()[-1] if " " in srv else srv
            m = re.match(r"(.+?)（(.+)）", loc)
            if m:
                name = f"非一重卡超级充电站（{m.group(1)}{m.group(2)}）"
        # 自带坐标
        lng = lat = None
        raw = str(r[21] or "").replace("，", ",")
        if "," in raw:
            try:
                a, b = raw.split(",")
                lng, lat = float(a.strip()), float(b.strip())
            except ValueError:
                pass
        max_power = car_peak
        parts = [p for p in [
            f"车端峰值{car_peak:g}kW" if car_peak else "",
            f"车端均值{car_avg:g}kW" if car_avg else "",
            f"单枪峰值{gun_peak:g}kW" if gun_peak else "",
            f"电价约{price:g}元/度" if price else ""] if p]
        recs.append({
            "name": name, "prov": "", "city": "", "dist": dist,
            "addr": srv or name_raw, "lng": lng, "lat": lat,
            "gun_count": int(guns) if guns else None,
            "brand": "非一", "corp_note": "非一平台企业账户实测可用（2026-11~12 账单口径）",
            "max_power": max_power, "power_note": "；".join(parts),
            "truck_ok": "yes", "truck_note": "7.8米中卡实测充电",
            "remark": "⚡高速服务区站点",
        })
    return recs


def parse_quanju(wb):
    """③充电地点全景：车队全量历史清单（运营商多样、企业账户状态来自特来电垫付表）。
    仅收能对上 POI 的；特来电站的企业账户以垫付状态表为准。"""
    ws = wb["充电地点全景"]
    rows = list(ws.iter_rows(values_only=True))
    # 特来电垫付状态表 -> {电站名: (corp_account, corp_note)}
    corp_map = {}
    if "特来电垫付状态" in wb.sheetnames:
        st_ws = wb["特来电垫付状态"]
        status_note = {
            "已切企业": ("yes", "特来电企业账户已切换（此前有个人垫付，2026-12 状态）"),
            "并存": ("yes", "企业账户与个人垫付并存，以现场为准（2026-12 状态）"),
            "仍需个人垫付": ("no", "特来电暂未切企业账户，需扫码个人垫付（2026-12-05 状态）"),
        }
        for r in st_ws.iter_rows(min_row=2, values_only=True):
            if not r or not r[1]:
                continue
            sname = str(r[1]).strip()
            status = str(r[11] or "")
            for key, (acc, note) in status_note.items():
                if key in status:
                    corp_map[sname] = (acc, note)
                    break

    def find_corp(station_name):
        # 精确 -> 包含 -> LCS>=6（垫付表站名与全景站名可能有前后缀差异）
        if station_name in corp_map:
            return corp_map[station_name]
        best, best_score = None, 0
        for sname, val in corp_map.items():
            a = clean_name(station_name)
            b = clean_name(sname)
            score = lcs_len(a, b)
            if score > best_score:
                best, best_score = val, score
        if best and best_score >= 6:
            return best
        return None

    recs = []
    for r in rows[1:]:
        if not r or not r[1]:
            continue
        name = str(r[1]).strip()
        no_poi = name.startswith("（无充电站POI）")
        if no_poi:
            name = name.replace("（无充电站POI）", "").strip()
        prov, city, dist = str(r[3] or "").strip(), str(r[4] or "").strip(), str(r[5] or "").strip()
        hwy = str(r[6] or "").strip() == "是"
        brand = str(r[2] or "").strip() or "未知"
        cars = num(r[8])
        lcv_med, hcv_med, hcv_n = num(r[12]), num(r[13]), num(r[14])
        est_med, est_peak = num(r[15]), num(r[16])
        recon, recon_n = num(r[17]), num(r[18])
        max_power = recon or est_peak or est_med or hcv_med or lcv_med
        parts = [p for p in [
            f"估算峰值{est_peak:g}kW" if est_peak else "",
            f"重卡中位{hcv_med:g}kW" if hcv_med else "",
            f"轻卡中位{lcv_med:g}kW" if lcv_med else "",
            f"对账实测{recon:g}kW" if recon else ""] if p]
        # 企业账户：仅特来电有垫付状态数据；其他运营商未知
        if brand == "特来电":
            corp = find_corp(name)
            if corp:
                corp_account, corp_note = corp
            else:
                corp_account, corp_note = "unknown", "特来电企业账户状态未知，以现场为准"
        else:
            corp_account, corp_note = "unknown", ""
        remark = "⚡高速服务区站点" if hwy else ""
        recs.append({
            "name": name, "prov": prov, "city": city, "dist": dist,
            "addr": "", "lng": None, "lat": None, "gun_count": None,
            "brand": brand,
            "corp_account": corp_account, "corp_note": corp_note,
            "max_power": max_power, "power_note": "；".join(parts),
            "truck_ok": "yes" if (hcv_n or 0) > 0 else "unknown",
            "truck_note": "重卡实测充电" if (hcv_n or 0) > 0 else "",
            "remark": remark,
            "_no_poi": no_poi,
        })
    return recs


def parse_any(xlsx):
    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    if "充电地点全景" in wb.sheetnames:
        return parse_quanju(wb), "quanju(充电地点全景·POI匹配导入)"
    if "电站汇总(分车型)" in wb.sheetnames:
        return parse_teled(wb), "teled(电站汇总·分车型)"
    if "电站汇总" in wb.sheetnames:
        ws = wb["电站汇总"]
        head = " | ".join(str(c.value or "") for c in next(ws.iter_rows(min_row=1, max_row=1)))
        if "经纬度" in head:
            return parse_feiyi(wb), "feiyi(电站汇总·自带坐标)"
    sys.exit("未识别的 sheet 格式（需要「充电地点全景」「电站汇总(分车型)」或含经纬度列的「电站汇总」）")


def main():
    xlsx, base, user, pw = sys.argv[1], sys.argv[2].rstrip("/"), sys.argv[3], sys.argv[4]
    dry = "--dry-run" in sys.argv
    fix = "--fix" in sys.argv  # 按站名匹配已导入站点，原地修正

    recs, fmt = parse_any(xlsx)
    quanju = fmt.startswith("quanju")
    print(f"格式[{fmt}] 解析到 {len(recs)} 个电站")

    c = httpx.Client(base_url=base, timeout=20, headers={"X-Requested-With": "fetch"})
    if not dry:
        resp = c.post("/api/auth/login", json={"username": user, "password": pw})
        if resp.status_code != 200:
            sys.exit(f"管理员登录失败: {resp.text}")
        print("管理员登录 OK")

    existing = c.get("/api/stations").json()["items"]
    print(f"现有站点 {len(existing)} 个（用于去重/修正）")

    ok = skip = fail = updated = 0
    failures = []
    unmatched = []
    for i, rec in enumerate(recs, start=3):
        name = rec["name"]

        # 全景模式：只收能对上 POI 的站
        if quanju:
            if rec.get("_no_poi"):
                unmatched.append((i, name, "平台已标注无充电站POI"))
                print(f"  [-] 行{i} {name}: 无POI，跳过")
                continue
            res = poi_search(name, rec["city"])
            if res is None:
                unmatched.append((i, name, "高德POI未匹配到同名充电站"))
                print(f"  [?] 行{i} {name}: POI未匹配")
                continue
            lng, lat, src = res
        elif rec["lng"] and rec["lat"]:
            lng, lat, src = rec["lng"], rec["lat"], "自带坐标"
        else:
            res = resolve_location(name, rec["prov"], rec["city"], rec["dist"], rec["addr"])
            if res is None:
                fail += 1
                failures.append((i, name, "POI 搜索与地理编码均失败"))
                print(f"  [x] 行{i} {name}: 定位失败")
                continue
            lng, lat, src = res

        # 自带坐标清单常缺省市 -> 逆地理补全
        rec.setdefault("district", rec.get("dist", ""))
        if not rec["city"]:
            rec["prov"], rec["city"], rec["district"] = regeo(lng, lat)
            time.sleep(0.35)
        if not rec["district"]:
            rec["district"] = rec.get("dist", "")
        rec["lng"], rec["lat"] = lng, lat

        payload = {
            "name": name, "lng": lng, "lat": lat,
            "province": rec["prov"], "city": rec["city"], "district": rec["district"],
            "address": rec["addr"], "brand": rec["brand"], "corp_account": rec["corp_account"],
            "corp_note": rec["corp_note"], "corp_confirmed_at": None,
            "max_power": rec["max_power"], "power_note": rec["power_note"],
            "gun_count": rec["gun_count"], "truck_ok": rec["truck_ok"],
            "truck_note": rec["truck_note"], "remark": rec["remark"],
        }

        # --fix：同名站已存在 -> 原地修正（全量字段）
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

        # 全景模式：同名站已存在 -> 特来电按最新垫付状态更新企业账户；其余跳过
        if quanju and match:
            if rec["corp_account"] != "unknown":
                if not dry:
                    detail = c.get(f"/api/stations/{match['id']}").json()["station"]
                    fields = ["name", "lng", "lat", "province", "city", "district", "address",
                              "brand", "max_power", "power_note", "gun_count", "corp_account",
                              "corp_note", "truck_ok", "truck_note", "height_limit", "parking",
                              "price_note", "open_hours", "phone", "remark"]
                    payload_full = {k: detail[k] for k in fields}
                    payload_full["corp_account"] = rec["corp_account"]
                    payload_full["corp_note"] = rec["corp_note"]
                    resp = c.put(f"/api/stations/{match['id']}", json=payload_full)
                    if resp.status_code == 200:
                        updated += 1
                        print(f"  [u] 行{i} {name}: #{match['id']} 企业账户状态 -> {rec['corp_account']}")
                    else:
                        fail += 1
                        failures.append((i, name, resp.text[:120]))
                        print(f"  [x] 行{i} {name}: {resp.text[:120]}")
                    time.sleep(0.4)
                else:
                    updated += 1
                    print(f"  [u] 行{i} {name}: 已存在，将更新企业账户 -> {rec['corp_account']}")
            else:
                skip += 1
                print(f"  [=] 行{i} {name}: 已存在 #{match['id']}，跳过")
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
            print(f"  [+] 行{i} {name}: ({lng:.4f},{lat:.4f}) {src} power={rec['max_power']}")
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

    print(f"\n完成：处理 {ok}，更新 {updated}，跳过 {skip}，失败 {fail}")
    for i, name, why in failures:
        print(f"  失败 行{i} {name}: {why}")
    if unmatched:
        print(f"\n未匹配 POI 的 {len(unmatched)} 个站（未导入）：")
        for i, name, why in unmatched:
            print(f"  行{i} {name} —— {why}")


if __name__ == "__main__":
    main()
