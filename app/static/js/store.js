import { api } from "./api.js";

// 全局状态单例（同冷运评分 store.js 的做法）
export const state = {
  config: null,        // /api/config：标签、品牌、高德 key
  me: null,            // {user: null | {...}}
  stations: [],
  cities: [],
  favorites: new Set(),// 站点 id
  filters: { corp: "", truck: "", fast: false, hideClosed: true, favOnly: false },
  query: "",
};

export function myName() {
  return (state.me && state.me.user && state.me.user.display_name) || "匿名司机";
}

export function isAdmin() {
  return !!(state.me && state.me.user && state.me.user.is_admin);
}

export async function reloadStations() {
  const r = await api("/stations");
  state.stations = r.items;
  window.dispatchEvent(new CustomEvent("cm:stations"));
}

export async function reloadFavorites() {
  const r = await api("/favorites");
  state.favorites = new Set(r.items.map((s) => s.id));
  window.dispatchEvent(new CustomEvent("cm:favs"));
}

export async function reloadCities() {
  const r = await api("/cities");
  state.cities = r;
}

// ---- 本地偏好 ----

export function loadView() {
  try { return JSON.parse(localStorage.getItem("cm_view") || "null"); }
  catch { return null; }
}
export function saveView(center, zoom) {
  try {
    localStorage.setItem("cm_view", JSON.stringify(
      { lng: +center.getLng().toFixed(6), lat: +center.getLat().toFixed(6), zoom }));
  } catch { /* 忽略 */ }
}

export function getNavChoice() { return localStorage.getItem("cm_nav") || ""; }
export function setNavChoice(k) { localStorage.setItem("cm_nav", k); }
