// 一键跳转导航：高德 / 百度 / 腾讯 / Apple 地图
// 官方 URI / scheme：
//  高德  https://uri.amap.com/navigation?...&callnative=1（一条链接自动“App 或网页”）
//  百度  baidumap://map/direction?destination=纬,经|name:...&coord_type=gcj02
//  腾讯  qqmap://map/routeplan?type=drive&tocoord=纬,经
//  苹果  https://maps.apple.com/?daddr=纬,经&dirflg=d
// 注意：百度/腾讯坐标是「纬度在前」，高德是「经度在前」——统一存 GCJ-02，无需换算
import { el, openSheet, toast } from "./ui.js";
import { getNavChoice, setNavChoice } from "./store.js";

const UA = navigator.userAgent;
export const isWeChat = () => /MicroMessenger/i.test(UA);
export const isIOS = () => /iP(hone|ad|od)/i.test(UA);
export const isMobile = () => /Android|iPhone|iPad|iPod|Mobile/i.test(UA);

function enc(s) { return encodeURIComponent(s || ""); }

export function navTargets(st) {
  const lng = (+st.lng).toFixed(6), lat = (+st.lat).toFixed(6), name = enc(st.name);
  const srcP = isIOS() ? "ios" : "andr";
  return {
    amap: {
      label: "高德地图", color: "#2E6BE6",
      // callnative=1：能调起 App 就进 App，否则显示网页路线（官方兜底）
      web: `https://uri.amap.com/navigation?to=${lng},${lat},${name}&mode=car&policy=0&src=chargemap&callnative=${isMobile() && !isWeChat() ? 1 : 0}`,
    },
    baidu: {
      label: "百度地图", color: "#D43030",
      scheme: `baidumap://map/direction?destination=${lat},${lng}%7Cname:${name}&mode=driving&coord_type=gcj02&src=${srcP}.chargemap`,
      web: `https://api.map.baidu.com/marker?location=${lat},${lng}&title=${name}&content=${enc(st.address || st.city || "")}&coord_type=gcj02&output=html&src=webapp.chargemap`,
    },
    tencent: {
      label: "腾讯地图", color: "#E8A400",
      scheme: `qqmap://map/routeplan?type=drive&to=${name}&tocoord=${lat},${lng}&policy=0&referer=chargemap`,
      web: `https://apis.map.qq.com/uri/v1/routeplan?type=drive&to=${name}&tocoord=${lat},${lng}&policy=0&referer=chargemap`,
    },
    apple: {
      label: "Apple 地图", color: "#3A3A3C", iosOnly: true,
      web: `https://maps.apple.com/?daddr=${lat},${lng}&dirflg=d`,
    },
  };
}

function launch(kind, st) {
  setNavChoice(kind);
  const t = navTargets(st);
  const tgt = t[kind];
  if (!tgt) return;
  // 微信内置浏览器无法唤起任意 App（微信官方限制）→ 一律走网页路线
  if (isWeChat()) { location.href = tgt.web; return; }
  if (kind === "amap" || kind === "apple") {
    location.href = tgt.web; // 官方链接自带 App/网页双兜底
    return;
  }
  if (!isMobile()) { window.open(tgt.web, "_blank"); return; }
  // 百度/腾讯 App：先试 scheme，1.6s 内页面没切走就落网页版
  let left = true;
  const onVis = () => { left = false; };
  document.addEventListener("visibilitychange", onVis, { once: true });
  const t0 = Date.now();
  location.href = tgt.scheme;
  setTimeout(() => {
    document.removeEventListener("visibilitychange", onVis);
    if (left && document.visibilityState !== "hidden" && Date.now() - t0 < 3000) {
      location.href = tgt.web;
    }
  }, 1600);
}

const CHOICES = ["amap", "baidu", "tencent", "apple"];

export function openNavSheet(st, forceChoose = false) {
  const saved = getNavChoice();
  if (saved && CHOICES.includes(saved) && !forceChoose) {
    launch(saved, st);
    return;
  }
  const t = navTargets(st);
  const opts = CHOICES.filter((k) => !(t[k].iosOnly && !isIOS()))
    .map((k) => ({ k, ...t[k] }));

  const body = el("div", {},
    isWeChat() ? el("div", { class: "nav-note warn" },
      "微信内无法直接唤起导航 App（微信限制），将以网页路线打开。要导航请在右上角「···」里选「在浏览器打开」。") : null,
    el("div", { class: "nav-opts" },
      opts.map((o) => el("button", {
        type: "button", class: "nav-opt",
        onclick: () => { sheet.close(); launch(o.k, st); },
      },
        el("span", { class: "nav-ic", style: `background:${o.color}` }, o.label[0]),
        o.label,
        el("span", { class: "sub" }, saved === o.k ? "上次使用" : (isMobile() ? "" : "网页版新窗口"))))),
    el("div", { class: "nav-note" },
      "以「当前位置」为起点规划驾车路线；进入导航 App 后可改出行方式。手机没装对应 App 时会自动打开网页版。"),
  );
  const sheet = openSheet({ title: `导航到「${st.name}」`, body });
}
