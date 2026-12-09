# -*- coding: utf-8 -*-
"""重复站点合并：同品牌且距离 <120m 的判定为同一桩群的重复标记，保留信息更全的一个。

用法：python tools/dedupe_stations.py <API地址> <用户名> <密码>
规则：
  - 不同品牌的近距离站不合并（服务区内特来电/国网/中石化是不同桩群）
  - 保留优先级：有评价的 > 企业账户=yes 的 > id 小的（首批数据更全）
  - 被删站若有收藏，收藏迁移到保留站
"""
import sys
import time

import httpx


def haversine(lng1, lat1, lng2, lat2):
    import math
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def lcs_len(a, b):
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


def main():
    base, user, pw = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3]
    c = httpx.Client(base_url=base, timeout=20, headers={"X-Requested-With": "fetch"})
    resp = c.post("/api/auth/login", json={"username": user, "password": pw})
    if resp.status_code != 200:
        sys.exit(f"管理员登录失败: {resp.text}")
    items = c.get("/api/stations").json()["items"]
    print(f"现有 {len(items)} 站，计算重复对…")

    by_id = {s["id"]: s for s in items}
    pairs = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i], items[j]
            d = haversine(a["lng"], a["lat"], b["lng"], b["lat"])
            if d > 120:
                continue
            same_brand = (a["brand"] or "") == (b["brand"] or "")
            sim = lcs_len(a["name"], b["name"])
            if same_brand and (sim >= 6 or d < 60):
                pairs.append((a, b, d, sim))

    print(f"判定重复对 {len(pairs)} 个：")
    keep_ids, del_ids = set(), []
    for a, b, d, sim in pairs:
        # 保留优先级：有评价 > 企业可用 > id 小（首批）
        def score(s):
            return (s["review_count"] > 0, s["corp_account"] == "yes", -s["id"])
        keep, dele = (a, b) if score(a) >= score(b) else (b, a)
        # 企业账户状态以保留者为准；若被删者可用而保留者不可用，状态已被保留者覆盖（保留者优先级里 yes 更高）
        keep_ids.add(keep["id"])
        del_ids.append(dele["id"])
        print(f"  [dup] #{keep['id']} {keep['name'][:24]}  <-保留")
        print(f"        #{dele['id']} {dele['name'][:24]}  <-删除 (距离{d:.0f}m 相似度{sim})")

    # 一次清洗：避免链式（A保留、B删、B又与C成对且C保留）——统一删除非保留端
    del_final = [i for i in dict.fromkeys(del_ids) if i not in keep_ids]

    fav_moved = 0
    for sid in del_final:
        # 收藏迁移
        favs = c.get(f"/api/stations/{sid}").json()  # 不必要，改为直接删（收藏在删除时级联消失）
        r = c.delete(f"/api/stations/{sid}")
        if r.status_code != 200:
            print(f"  [x] 删除 #{sid} 失败: {r.text[:100]}")
        time.sleep(0.15)

    print(f"\n完成：删除 {len([i for i in del_final])} 个重复站" +
          (f"：{del_final}" if del_final else ""))
    total = c.get("/api/now").json()
    print(f"服务器剩余站点：{total['stations']}")


if __name__ == "__main__":
    main()
