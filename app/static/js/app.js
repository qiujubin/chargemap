// 应用入口：哈希路由 + 启动引导
// 路由：#/ 地图 | #/station/{id} 详情 | #/add 选点 | #/add/form 表单
//       #/station/{id}/edit 编辑 | #/station/{id}/move 调整位置
//       #/station/{id}/review 评价 | #/mine 我的 | #/admin 管理
import { state, reloadStations, reloadFavorites, reloadCities } from "./store.js";
import { api } from "./api.js";
import * as mapPage from "./pages/map.js";
import * as stationPage from "./pages/station.js";
import * as editorPage from "./pages/editor.js";
import * as reviewPage from "./pages/review.js";
import * as minePage from "./pages/mine.js";
import * as adminPage from "./pages/admin.js";

const $ = (id) => document.getElementById(id);
let activePage = ""; // 当前全屏页（我的/管理）

function parseHash() {
  const h = location.hash || "#/";
  let m;
  if ((m = h.match(/^#\/station\/(\d+)\/edit$/))) return { name: "edit", id: +m[1] };
  if ((m = h.match(/^#\/station\/(\d+)\/move$/))) return { name: "move", id: +m[1] };
  if ((m = h.match(/^#\/station\/(\d+)\/review$/))) return { name: "review", id: +m[1] };
  if ((m = h.match(/^#\/station\/(\d+)$/))) return { name: "station", id: +m[1] };
  if (h.startsWith("#/add/form")) return { name: "form" };
  if (h.startsWith("#/add")) return { name: "add" };
  if (h.startsWith("#/mine")) return { name: "mine" };
  if (h.startsWith("#/admin")) return { name: "admin" };
  return { name: "map" };
}

const PAGE_NAMES = ["mine", "admin"];
const PICKER_NAMES = ["add", "move"];

async function route() {
  const r = parseHash();

  // 标签栏 / 桌面导航高亮
  const tab = r.name === "mine" || r.name === "admin" ? "mine" : "map";
  document.querySelectorAll("#tabbar a").forEach((a) =>
    a.classList.toggle("active", a.dataset.tab === tab));
  const deskNav = r.name === "admin" ? "admin" : r.name === "mine" ? "mine" : "map";
  document.querySelectorAll("#deskBar .desk-nav a").forEach((a) =>
    a.classList.toggle("active", a.dataset.nav === deskNav));
  const deskAdmin = $("deskAdmin");
  if (deskAdmin) {
    deskAdmin.classList.toggle("hidden",
      !(state.me && state.me.user && state.me.user.is_admin));
  }

  // 全屏页
  if (PAGE_NAMES.includes(r.name)) {
    if (activePage !== r.name) {
      closePage();
      activePage = r.name;
      const root = $("pageRoot");
      root.classList.remove("hidden");
      (r.name === "mine" ? minePage : adminPage).render(root);
    }
    return;
  }
  closePage();

  // 选点模式（picker）
  if (PICKER_NAMES.includes(r.name)) {
    mapPage.exitPicker();
    editorPage.renderPicker(r.name === "move" ? r.id : null);
    return;
  }
  mapPage.exitPicker();
  // 离开站点相关页面时清除地图高亮
  if (!["station", "review", "edit", "move"].includes(r.name)) mapPage.clearHighlight();

  // 抽屉（每次路由都重新渲染，保持数据新鲜）
  $("sheetRoot").innerHTML = "";
  if (r.name === "station") await stationPage.render(r.id);
  else if (r.name === "review") await reviewPage.render(r.id);
  else if (r.name === "form") await editorPage.renderForm(null);
  else if (r.name === "edit") await editorPage.renderForm(r.id);
}

function closePage() {
  if (activePage) {
    $("pageRoot").classList.add("hidden");
    $("pageRoot").innerHTML = "";
    activePage = "";
  }
}

async function init() {
  // 配置先行（高德 key、标签等）
  state.config = await api("/config");
  window.__CM_TAGS__ = state.config.tags;

  // 身份 + 数据
  const meTask = api("/auth/me");
  const dataTask = Promise.all([reloadStations(), reloadFavorites(), reloadCities()]);
  state.me = await meTask;
  await dataTask;

  mapPage.wireChrome();
  window.addEventListener("hashchange", route);
  route();

  // 地图异步加载；启动画面最长 1.6s
  const mapTask = mapPage.init();
  const timeout = new Promise((r) => setTimeout(r, 1600));
  Promise.race([mapTask, timeout]).then(() => {
    const b = $("boot");
    b.classList.add("done");
    setTimeout(() => b.remove(), 400);
  });
}

init().catch((e) => {
  (window.__errs = window.__errs || []).push("init: " + ((e && e.stack) || (e && e.message) || String(e)));
  console.error(e);
  const b = $("boot");
  if (b) b.innerHTML = `<div style="padding:24px;text-align:center">启动失败：${e.message}</div>`;
});
