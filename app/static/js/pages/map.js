// 地图主页：高德地图 + 站点聚合标记 + 筛选 + 本地搜索 + 地区跳转 + 定位 + 添加入口
import { state, saveView, loadView } from "../store.js";
import { ipLocate, poiTips, loadAMap } from "../amap.js";
import { locate } from "../geo.js";
import { isWeChat } from "../nav.js";
import { el, refreshIcons, toast, openSheet } from "../ui.js";

let AMap = null;
let map = null;
let mapReadyResolve = null;
export const mapReady = new Promise((r) => { mapReadyResolve = r; });

const FILTER_DEFS = [
  { k: "corp", label: "✓ 企业账户" },
  { k: "truck", label: "✓ 货车可进" },
  { k: "fast", label: "快充 ≥60kW" },
  { k: "hideClosed", label: "隐藏已关闭" },
  { k: "favOnly", label: "★ 只看收藏" },
];

export function getMap() { return map; }
export function getAMap() { return AMap; }

export function panTo(lng, lat, zoom) {
  if (!map) return;
  map.setZoomAndCenter(zoom || 15, [lng, lat]);
}

/* ---------------- 初始化 ---------------- */

export async function init() {
  try {
    AMap = await loadAMap();
  } catch (e) {
    showFallback(e.message);
    mapReadyResolve(false);
    return;
  }
  const v = loadView();
  map = new AMap.Map("mapView", {
    zoom: v ? v.zoom : 11,
    center: v ? [v.lng, v.lat] : [114.0579, 22.5431], // 无记录时先落在深圳，随后自动适配/IP 纠偏
    viewMode: "2D",
    showIndoorMap: false,
    jogEnable: true,
  });
  map.addControl(new AMap.Scale({ position: "LB" }));
  if (!v) {
    // 优先：自动适配到能看到全部站点；一个站点都没有时按 IP 城市级居中
    if (state.stations.length) {
      const lgs = state.stations.map((s) => s.lng);
      const lts = state.stations.map((s) => s.lat);
      map.setBounds(new AMap.Bounds(
        [Math.min(...lgs), Math.min(...lts)],
        [Math.max(...lgs), Math.max(...lts)]), true);
    } else {
      try {
        const ip = await ipLocate();
        if (ip) map.setCenter([ip.lng, ip.lat], true);
      } catch { /* 保持默认中心 */ }
    }
  }
  // 地理锚定聚合：平移不改分组，只有缩放才重建（拖动地图时标记完全稳定）
  map.on("moveend", () => saveView(map.getCenter(), map.getZoom()));
  // 标签随缩放显隐：缩小到省/国家级时隐藏名称（标记和聚合气泡足够），放大到城市级才显示
  const updateLabels = () => {
    document.getElementById("mapView").classList.toggle("labels-off", map.getZoom() < 12);
  };
  map.on("zoomend", () => { updateLabels(); scheduleRebuild(); });
  updateLabels();
  try {
    rebuildMarkers();
  } catch (e) {
    (window.__errs = window.__errs || []).push("rebuildMarkers: " + e.message);
  }
  window.addEventListener("cm:stations", rebuildMarkers);
  window.addEventListener("cm:favs", rebuildMarkers);
  mapReadyResolve(true);
  // 补执行地图就绪前挂起的聚焦（刷新直达详情页）
  if (pendingFocus) {
    const p = pendingFocus;
    pendingFocus = null;
    if (location.hash.startsWith(`#/station/${p.st.id}`)) doFocus(p.st, p.sheetH);
  }
}

function showFallback(msg) {
  const fb = document.getElementById("mapFallback");
  fb.classList.remove("hidden");
  fb.innerHTML = "";
  const box = el("div", {},
    el("div", { class: "big" }, "🗺️"),
    el("div", { style: "font-weight:700;color:var(--ink)" }, "地图暂不可用"),
    el("div", { style: "font-size:13px;max-width:340px" }, msg),
    el("button", {
      class: "btn primary", style: "margin-top:10px", type: "button",
      onclick: () => location.reload(),
    }, "重试"),
  );
  fb.append(box);
}

/* ---------------- 标记 ---------------- */

let clusterMarkers = [];  // 自研网格聚合的标记（1.4 没有原生聚合插件，2.0 的要 HTTPS——自己实现，双版本一致）
let relayoutTimer = null;

function esc(s) {
  return String(s || "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function markerHtml(st) {
  const cls = ["mk", st.corp_account === "yes" ? "yes" : st.corp_account === "no" ? "no" : "unknown",
    st.status === "closed" ? "closed" : ""].join(" ");
  return `<div class="${cls}"><div class="mk-in"><span>⚡</span></div></div>`;
}

function passFilters(st) {
  const f = state.filters;
  if (f.favOnly && !state.favorites.has(st.id)) return false;
  if (f.hideClosed && st.status === "closed") return false;
  if (f.corp && st.corp_account !== "yes") return false;
  if (f.truck && st.truck_ok !== "yes") return false;
  if (f.fast && !(st.max_power && st.max_power >= 60)) return false;
  return true;
}

function rebuildMarkers() {
  if (!map || !AMap) return;
  if (clusterMarkers.length) { try { map.remove(clusterMarkers); } catch { } clusterMarkers = []; }
  const list = state.stations.filter(passFilters);
  if (!list.length) return;

  // 地理锚定网格聚合：格边界固定在地球上，同比例尺平移地图不改变分组（只有缩放才重新聚合）。
  // GRID_PX 越小越不容易聚合（更靠近才合并）。
  const GRID_PX = 40;
  const cellDeg = 360 / Math.pow(2, map.getZoom()) * (GRID_PX / 256);
  const groups = new Map();
  for (const st of list) {
    const key = Math.floor(st.lng / cellDeg) + "," + Math.floor(st.lat / cellDeg);
    const g = groups.get(key) || { count: 0, lngs: [], lats: [], items: [] };
    g.count += 1;
    g.lngs.push(st.lng);
    g.lats.push(st.lat);
    g.items.push(st);
    groups.set(key, g);
  }

  for (const g of groups.values()) {
    if (g.count === 1) {
      const st = g.items[0];
      const m = new AMap.Marker({
        position: [st.lng, st.lat],
        content: markerHtml(st),
        offset: new AMap.Pixel(-18, -38),
        label: {
          content: `<div class="mk-label">${esc(st.name)}</div>`,
          direction: "bottom",
          offset: new AMap.Pixel(0, 2),
        },
      });
      m.on("click", () => { location.hash = `#/station/${st.id}`; });
      clusterMarkers.push(m);
    } else {
      const clng = g.lngs.reduce((a, b) => a + b, 0) / g.count;
      const clat = g.lats.reduce((a, b) => a + b, 0) / g.count;
      const div = document.createElement("div");
      div.className = "mkc" + (g.count > 20 ? " many" : "");
      div.textContent = g.count;
      const m = new AMap.Marker({
        position: [clng, clat],
        content: div,
        offset: new AMap.Pixel(-15, -15),
      });
      m.on("click", () => {
        map.setZoomAndCenter(Math.min(17, map.getZoom() + 2), [clng, clat]);
      });
      clusterMarkers.push(m);
    }
  }
  map.add(clusterMarkers);
}

function scheduleRebuild() {
  clearTimeout(relayoutTimer);
  relayoutTimer = setTimeout(() => {
    try { rebuildMarkers(); } catch (e) {
      (window.__errs = window.__errs || []).push("rebuildMarkers: " + e.message);
    }
  }, 200);
}

/* ---------------- 搜索 / 筛选 / 浮钮 ---------------- */

export function wireChrome() {
  wireSearch();
  wireFilters();
  wireFabs();
  wireWxHint();
}

function matchQuery(st) {
  const q = state.query.toLowerCase();
  return !q
    || (st.name || "").toLowerCase().includes(q)
    || (st.address || "").toLowerCase().includes(q)
    || (st.brand || "").toLowerCase().includes(q)
    || (st.city || "").toLowerCase().includes(q);
}

function wireSearch() {
  const input = document.getElementById("searchInput");
  const clearBtn = document.getElementById("searchClear");
  const drop = document.getElementById("searchDrop");
  let timer = null;

  input.addEventListener("input", () => {
    state.query = input.value.trim();
    clearBtn.classList.toggle("hidden", !state.query);
    drop.classList.add("hidden");
    clearTimeout(timer);
    timer = setTimeout(() => {
      rebuildMarkers();
      if (state.query) renderSearchDrop();
    }, 200);
  });
  clearBtn.addEventListener("click", () => {
    input.value = ""; state.query = "";
    clearBtn.classList.add("hidden");
    drop.classList.add("hidden");
    rebuildMarkers();
    input.focus();
  });

  function renderSearchDrop() {
    const q = state.query.toLowerCase();
    const hits = state.stations.filter(matchQuery).slice(0, 12);
    drop.innerHTML = "";
    if (!hits.length) {
      drop.append(el("div", { class: "sd-item" },
        el("div", { class: "sd-sub" }, "没有找到。可以在地图上找找，或点右下角 ＋ 标记这个充电站。")));
      drop.classList.remove("hidden");
      return;
    }
    for (const st of hits) {
      drop.append(el("div", {
        class: "sd-item",
        onclick: () => {
          drop.classList.add("hidden");
          location.hash = `#/station/${st.id}`;
        },
      },
        el("div", { class: "sd-name" }, st.name, " ",
          st.corp_account === "yes" ? el("span", { style: "color:var(--pri-d);font-size:12px" }, "✓企业账户") : null),
        el("div", { class: "sd-sub" }, [st.city, st.district, st.address].filter(Boolean).join(" · ")),
      ));
    }
    drop.classList.remove("hidden");
  }

  document.addEventListener("click", (e) => {
    if (!drop.classList.contains("hidden")
      && !drop.contains(e.target) && e.target !== input) {
      drop.classList.add("hidden");
    }
  });
}

function wireFilters() {
  const row = document.getElementById("filterRow");
  row.innerHTML = "";
  const regionChip = el("button", { type: "button", class: "chip" }, "📍 地区");
  regionChip.addEventListener("click", openRegionSheet);
  row.append(regionChip);
  for (const d of FILTER_DEFS) {
    const c = el("button", {
      type: "button", class: "chip" + (state.filters[d.k] ? " on" : ""),
    }, d.label);
    c.addEventListener("click", () => {
      state.filters[d.k] = !state.filters[d.k];
      c.classList.toggle("on", state.filters[d.k]);
      rebuildMarkers();
    });
    row.append(c);
  }
  refreshIcons(row);
}

function openRegionSheet() {
  const cities = state.cities;
  const body = el("div", {});
  if (!cities.length) {
    body.append(el("div", { class: "empty" },
      el("span", { class: "ic" }, "🏙️"), "还没有任何站点标记，点右下角 ＋ 添加第一个"));
  } else {
    body.append(el("div", { class: "chip-row" }, cities.map((c) =>
      el("button", {
        type: "button", class: "chip",
        onclick: () => {
          sheet.close();
          panTo(c.lng, c.lat, 13);
        },
      }, `${c.city || "未知"} ${c.c}`))));
  }
  body.append(el("div", { class: "nav-note" }, "按已标记站点的城市聚合；点击后地图跳到该城市。"));
  const sheet = openSheet({ title: "按地区查看", body });
}

function wireFabs() {
  document.getElementById("addBtn").addEventListener("click", () => {
    location.hash = "#/add";
  });
  const locateBtn = document.getElementById("locateBtn");
  locateBtn.addEventListener("click", async () => {
    if (!map) { toast("地图还没有准备好", "warn"); return; }
    locateBtn.classList.add("loading");
    try {
      const pos = await locate(AMap);
      if (!pos) { toast("定位服务暂不可用", "warn"); return; }
      map.setZoomAndCenter(pos.precise ? 16 : 12, [pos.lng, pos.lat]);
      if (!pos.precise) toast("已按网络位置定位到城市级（HTTPS 部署后可用精确 GPS）");
    } catch {
      toast("定位失败，请检查手机定位权限", "warn");
    } finally {
      locateBtn.classList.remove("loading");
    }
  });
}

/* ---------------- 高亮与聚焦（供详情页使用） ---------------- */

let hlMarker = null;
let pendingFocus = null; // 地图未就绪时挂起的聚焦请求（刷新/直达链接场景）

function doFocus(st, sheetH) {
  try {
    const z = map.getZoom();
    if (z < 11) {
      // 当前视野太远（如全国/省级）：放大到能看清桩的位置
      map.setZoomAndCenter(13, [st.lng, st.lat]);
    } else {
      // 已有合适视野：只把站点平移到“抽屉上方可见区域”的中心
      const targetY = Math.max(150, Math.round((window.innerHeight - sheetH) / 2));
      const px = map.lngLatToContainer([st.lng, st.lat]);
      map.panBy(0, targetY - px.y);
    }
  } catch (e) {
    (window.__errs = window.__errs || []).push("doFocus view: " + e.message);
    map.setCenter([st.lng, st.lat]);
  }
  try {
    clearHighlight();
    hlMarker = new AMap.Marker({
      position: [st.lng, st.lat],
      content: '<div class="mk-hl"></div>',
      offset: new AMap.Pixel(-23, -23),
      zIndex: 220,
      bubble: true,
    });
    map.add(hlMarker);
  } catch (e) {
    (window.__errs = window.__errs || []).push("doFocus marker: " + e.message);
  }
}

// 详情打开：把站点平移到“抽屉上方可见区域”的中心 + 脉冲高亮环
export function focusStation(st, sheetH = 0) {
  if (!map) {
    // 地图还没建好（首屏直达详情）：挂起，init 完成后补执行
    pendingFocus = { st, sheetH };
    return;
  }
  doFocus(st, sheetH);
}

export function clearHighlight() {
  if (hlMarker && map) map.remove(hlMarker);
  hlMarker = null;
}

function wireWxHint() {
  const hint = document.getElementById("wxHint");
  if (isWeChat() && !localStorage.getItem("cm_wx_ok")) hint.classList.remove("hidden");
  document.getElementById("wxHintOk").addEventListener("click", () => {
    hint.classList.add("hidden");
    localStorage.setItem("cm_wx_ok", "1");
  });
}

/* ---------------- 选点模式（供 editor 使用） ---------------- */

let pickerActive = false;
let pickerHandler = null;
let pickerDebounce = null;

export function enterPicker({ onUpdate, locateFirst = false }) {
  if (!map) return;
  pickerActive = true;
  document.getElementById("crosshair").classList.remove("hidden");
  document.getElementById("pickerBar").classList.remove("hidden");
  pickerHandler = () => {
    clearTimeout(pickerDebounce);
    pickerDebounce = setTimeout(() => {
      if (!pickerActive) return;
      const c = map.getCenter();
      onUpdate({ lng: +c.getLng().toFixed(6), lat: +c.getLat().toFixed(6) });
    }, 500);
  };
  map.on("dragend", pickerHandler);
  map.on("zoomend", pickerHandler);
  if (locateFirst) {
    locate(AMap).then((pos) => {
      if (pos && pickerActive) map.setZoomAndCenter(15, [pos.lng, pos.lat]);
    }).catch(() => { });
  }
  // 立即触发一次
  const c = map.getCenter();
  onUpdate({ lng: +c.getLng().toFixed(6), lat: +c.getLat().toFixed(6) });
}

export function exitPicker() {
  if (!pickerActive) return;
  pickerActive = false;
  if (map && pickerHandler) {
    map.off("dragend", pickerHandler);
    map.off("zoomend", pickerHandler);
  }
  pickerHandler = null;
  document.getElementById("crosshair").classList.add("hidden");
  document.getElementById("pickerBar").classList.add("hidden");
}

export function pickerCenter() {
  if (!map) return null;
  const c = map.getCenter();
  return { lng: +c.getLng().toFixed(6), lat: +c.getLat().toFixed(6) };
}
