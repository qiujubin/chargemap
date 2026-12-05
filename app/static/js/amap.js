// 高德 JS API 2.0 加载与轻封装
// 安全密钥不进前端：浏览器只配 serviceHost 指向本站代理（高德官方推荐方式）
import { state } from "./store.js";
import { amapProxy } from "./api.js";

let _AMap = null;
let _loading = null;

export function amapConfigured() {
  return !!(state.config && state.config.amap_key);
}

export function loadAMap() {
  if (_AMap) return Promise.resolve(_AMap);
  if (_loading) return _loading;
  _loading = (async () => {
    if (!amapConfigured()) throw new Error("尚未配置高德 Key：复制 .env.example 为 .env，填入 AMAP_KEY 与 AMAP_SECRET");
    // 必须在 JS API 加载前设置
    window._AMapSecurityConfig = { serviceHost: location.origin + "/_AMapService" };
    await injectScript("https://webapi.amap.com/loader.js");
    // 1.4.15：栅格瓦片，HTTP 部署下正常渲染（2.0 矢量图面要求 HTTPS 安全上下文，
    // 纯 IP 部署会灰屏"param version not valid"；以后上了 HTTPS 可升回 2.0）
    const AMap = await window.AMapLoader.load({
      key: state.config.amap_key,
      version: "1.4.15",
      // 插件随 JS API 一次性预载：1.4 下 map.plugin 的回调偶发不触发，
      // 预载由 loader 保证加载完成才返回，避免依赖回调时序
      plugins: ["AMap.Scale", "AMap.MarkerCluster", "AMap.Geolocation"],
    });
    _AMap = AMap;
    return AMap;
  })();
  _loading.catch(() => { _loading = null; });
  return _loading;
}

export function loadCluster(map) {
  // loader 已预载 MarkerCluster；这里只做兜底（回调不触发时 4s 超时放行）
  if (window.AMap && window.AMap.MarkerCluster) return Promise.resolve();
  return new Promise((resolve) => {
    let done = false;
    const fin = () => { if (!done) { done = true; resolve(); } };
    map.plugin(["AMap.MarkerCluster"], fin);
    setTimeout(fin, 4000);
  });
}

function injectScript(src) {
  return new Promise((resolve, reject) => {
    if (document.querySelector(`script[src="${src}"]`)) return resolve();
    const s = document.createElement("script");
    s.src = src;
    s.onload = () => resolve();
    s.onerror = () => reject(new Error("高德脚本加载失败，请检查网络"));
    document.head.append(s);
  });
}

function parseLoc(loc) {
  if (!loc) return null;
  if (typeof loc === "string") {
    const [a, b] = loc.split(",");
    if (!a || !b) return null;
    return { lng: +a, lat: +b };
  }
  const lng = loc.lng || loc.x, lat = loc.lat || loc.y;
  return lng && lat ? { lng: +lng, lat: +lat } : null;
}

// 输入提示（选点搜地点）——走代理，服务端有缓存与月额度保护
export async function poiTips(kw, city) {
  const d = await amapProxy("v3/assistant/inputtips", { keywords: kw, city: city || "" });
  const tips = (d.tips || []).map((t) => {
    const loc = parseLoc(t.location);
    return loc ? { name: t.name, district: t.district || "", address: t.address || "", ...loc } : null;
  }).filter(Boolean);
  return tips.slice(0, 8);
}

// 逆地理：坐标 -> 地址 / 区划 / 附近POI名（用于自动填表）
export async function regeo(lng, lat) {
  const d = await amapProxy("v3/geocode/regeo", {
    location: `${(+lng).toFixed(6)},${(+lat).toFixed(6)}`, extensions: "all",
  });
  const r = d.regeocode || {};
  const ac = r.addressComponent || {};
  let city = ac.city || "";
  if (city.startsWith("[")) city = ""; // 直辖市返回 []
  const pois = Array.isArray(r.pois) ? r.pois : [];
  return {
    province: ac.province || "",
    city: city === ac.province ? "" : city, // 直辖市 city 与 province 相同时不重复填
    district: ac.district || "",
    address: typeof r.formatted_address === "string" ? r.formatted_address : "",
    suggestName: pois.length ? pois[0].name : "",
  };
}

// IP 定位（HTTP 环境的兜底；精度到城市级）
export async function ipLocate() {
  const d = await amapProxy("v3/ip", {});
  const rect = d.rectangle || "";
  if (!rect) return null;
  const [a, b] = rect.split(";");
  const [lng1, lat1] = a.split(",").map(Number);
  const [lng2, lat2] = b.split(",").map(Number);
  return { lng: (lng1 + lng2) / 2, lat: (lat1 + lat2) / 2, city: d.city || "", precise: false };
}
