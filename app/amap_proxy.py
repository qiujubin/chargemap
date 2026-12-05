# -*- coding: utf-8 -*-
"""高德安全密钥代理：/_AMapService/* -> restapi.amap.com / webapi.amap.com。

安全密钥只存在服务端；前端设置 serviceHost 指向本代理（高德官方推荐做法）。
搜索类接口（输入提示/POI 搜索）个人认证每月免费 5000 次，这里做
内存缓存 + 月度计数，接近上限自动停转发，避免账户被自动扣费。
"""
import time
from datetime import datetime

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from . import config
from .auth import client_ip, rate_limit
from .db import get_db, get_meta, set_meta

router = APIRouter()

_cache = {}          # cache_key -> (ts, content, content_type)
CACHE_TTL = 600      # 10 分钟
STYLES_PREFIX = "v4/map/styles"   # 图面样式走 webapi.amap.com，其余走 restapi
# 计入"搜索月额度"的路径片段（基础搜索服务：关键字/周边/输入提示）
SEARCH_MARKS = ("place/", "assistant/inputtips")
# 只做缓存不计数（基础 LBS 服务额度大：15 万次/月）
CHEAP_MARKS = ("geocode/regeo", "v3/ip", "geocode/geo")

_upstream = httpx.AsyncClient(timeout=8, headers={"User-Agent": "chargemap-proxy"})


def _month_key():
    return "amap_search_" + datetime.now().strftime("%Y%m")


def _is_public_ip(ip: str) -> bool:
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    try:
        a, b, _, _ = (int(p) for p in parts)
    except ValueError:
        return False
    private = (a == 10 or a == 127 or (a == 192 and b == 168)
               or (a == 172 and 16 <= b <= 31) or (a == 100 and 64 <= b <= 127))
    return not private


def _search_budget_ok(conn):
    used = int(get_meta(conn, _month_key(), "0"))
    return used < config.SEARCH_MONTHLY_CAP


def _bump_search(conn):
    key = _month_key()
    set_meta(conn, key, int(get_meta(conn, key, "0")) + 1)


@router.get("/_AMapService/{path:path}")
async def amap_service(path: str, request: Request):
    if not (config.AMAP_KEY and config.AMAP_SECRET):
        return JSONResponse({"status": "0", "info": "AMAP_NOT_CONFIGURED"}, status_code=503)
    rate_limit("proxy", client_ip(request))

    params = dict(request.query_params)
    if path.startswith(STYLES_PREFIX) or "key" in params:
        # JS API 自己的调用（图面样式/内部服务）：自带 JS Key，追加安全密钥（官方代理模式）
        params["jscode"] = config.AMAP_SECRET
        params.setdefault("key", config.AMAP_KEY)
    else:
        # 后端手工发起的 REST 调用：必须用「Web服务」平台的 Key（10009 平台不符），不带 jscode
        if not config.AMAP_WEB_KEY:
            return JSONResponse({
                "status": "0", "info": "AMAP_WEB_KEY_MISSING",
                "_hint": "在 .env 里补 AMAP_WEB_KEY（高德控制台的 Web服务 Key）"})
        params["key"] = config.AMAP_WEB_KEY
        # v3/ip 代查：把客户端公网 IP 显式传给高德（本机/内网地址则交给高德按来源判断）
        if path.rstrip("/") == "v3/ip" and "ip" not in params:
            cip = client_ip(request)
            if _is_public_ip(cip):
                params["ip"] = cip

    cacheable = any(m in path for m in SEARCH_MARKS + CHEAP_MARKS)
    ckey = path + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    now = time.time()
    if cacheable and ckey in _cache:
        ts, content, ctype = _cache[ckey]
        if now - ts < CACHE_TTL:
            return Response(content, media_type=ctype)

    if any(m in path for m in SEARCH_MARKS):
        with get_db() as conn:
            if not _search_budget_ok(conn):
                return JSONResponse({
                    "status": "0", "info": "SEARCH_QUOTA_SAVED", "infocode": "10021",
                    "_hint": "本月搜索额度已省着用完，请直接拖动地图选点"})
            _bump_search(conn)

    host = "https://webapi.amap.com" if path.startswith(STYLES_PREFIX) else "https://restapi.amap.com"
    try:
        r = await _upstream.get(f"{host}/{path}", params=params,
                                headers={"X-Forwarded-For": client_ip(request)})
    except Exception:
        return JSONResponse({"status": "0", "info": "PROXY_ERROR"}, status_code=502)

    content_type = r.headers.get("content-type", "application/json")
    if r.status_code == 200 and cacheable:
        _cache[ckey] = (now, r.content, content_type)
        if len(_cache) > 2000:
            for k in [k for k, (t, _, _) in _cache.items() if now - t > CACHE_TTL]:
                _cache.pop(k, None)
    return Response(r.content, status_code=r.status_code, media_type=content_type)
