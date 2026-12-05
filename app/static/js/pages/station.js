// 站点详情：底部抽屉展示信息 + 评价列表 + 导航/收藏/编辑/写评价
import { api } from "../api.js";
import { state, reloadStations, reloadFavorites } from "../store.js";
import {
  el, refreshIcons, toast, openSheet, confirmDialog, renderStars, badges,
  tagLabels, viewImage, fmtTime, avatarEl,
} from "../ui.js";
import { openNavSheet } from "../nav.js";
import { focusStation, clearHighlight } from "./map.js";

export async function render(id) {
  let data;
  try {
    data = await api(`/stations/${id}`);
  } catch (e) {
    toast(e.message, "warn");
    history.replaceState(null, "", location.pathname + "#/");
    return;
  }
  const { station: st, reviews, photos } = data;

  const body = el("div", {});
  body.append(...[headSection(st, id), photosSection(photos), infoSection(st),
    reviewsSection(id, reviews)].filter(Boolean));

  const sheet = openSheet({
    body,
    actions: [
      navSplit(st, id),
      el("button", {
        class: "btn line", type: "button",
        onclick: () => { sheet.close(); location.hash = `#/station/${id}/review`; },
      }, "写评价"),
      el("button", {
        class: "btn ghost", type: "button",
        onclick: () => { sheet.close(); location.hash = `#/station/${id}/edit`; },
      }, "编辑"),
    ],
    onClose: () => {
      clearHighlight();
      if (location.hash.startsWith(`#/station/${id}`)) {
        history.replaceState(null, "", location.pathname + "#/");
      }
    },
  });
  // 抽屉展开后再聚焦：让站点落在抽屉上方可见区的中心
  focusStation(st, sheet.box.offsetHeight);
}

function navSplit(st, id) {
  const go = el("button", {
    class: "btn primary big go", type: "button",
    onclick: () => openNavSheet(st),
  }, "🧭 导航");
  const more = el("button", {
    class: "btn line big more", type: "button", title: "选择导航软件",
    onclick: () => openNavSheet(st, true),
  }, "▾");
  return el("div", { class: "navbtn" }, go, more);
}

function headSection(st, id) {
  const fav = state.favorites.has(st.id);
  const favBtn = el("button", {
    class: "st-fav" + (fav ? " on" : ""), type: "button", title: "收藏",
  }, fav ? "❤" : "♡");
  favBtn.addEventListener("click", async () => {
    try {
      const r = await api(`/favorites/${st.id}`, { method: "PUT" });
      if (r.fav) state.favorites.add(st.id); else state.favorites.delete(st.id);
      favBtn.classList.toggle("on", r.fav);
      favBtn.textContent = r.fav ? "❤" : "♡";
      toast(r.fav ? "已收藏，可在「我的」里找到" : "已取消收藏");
      reloadFavorites();
    } catch (e) { toast(e.message, "warn"); }
  });

  const box = el("div", { class: "st-head" },
    el("div", {},
      el("div", { class: "st-name" }, st.name),
      el("div", { class: "st-sub" },
        [st.brand, st.city, st.district].filter(Boolean).join(" · ")
        + ` · ${fmtTime(st.created_at)} 标记`)),
    favBtn);
  const meta = el("div", { style: "margin-top:8px" },
    renderStars(st.rating), badges(st));
  return el("div", {}, box, meta);
}

function photosSection(photos) {
  if (!photos.length) return null;
  return el("div", { class: "st-photos" }, photos.map((p) =>
    el("img", {
      src: "/media/" + p.thumb, loading: "lazy", alt: "",
      onclick: () => viewImage("/media/" + p.file),
    })));
}

function infoRows(st) {
  const rows = [];
  const add = (k, v, link) => {
    if (v === null || v === undefined || v === "") return;
    const val = el("span", { class: "v" });
    if (link) val.append(el("a", { href: link }, v));
    else val.textContent = String(v);
    rows.push(el("div", { class: "row" }, el("span", { class: "k" }, k), val));
  };
  const corpLabel = { yes: "可用 ✓", no: "不可用 ✗", unknown: "不确定" }[st.corp_account];
  const truckLabel = { yes: "可以 ✓", no: "不行 ✗", unknown: "不确定" }[st.truck_ok];
  const parkLabel = { free: "免费", paid: "收费", unknown: "不确定" }[st.parking];
  add("品牌", st.brand);
  add("最大功率", st.max_power ? `${st.max_power} kW` : "");
  add("充电枪数", st.gun_count ? `${st.gun_count} 把` : "");
  add("功率说明", st.power_note);
  add("企业账户", corpLabel + (st.corp_confirmed_at ? `（${fmtTime(st.corp_confirmed_at)} 确认）` : ""));
  add("账户说明", st.corp_note);
  add("货车可进", truckLabel + (st.height_limit ? `，限高 ${st.height_limit}m` : ""));
  add("货车说明", st.truck_note);
  add("停车", parkLabel);
  add("电价", st.price_note);
  add("营业时间", st.open_hours);
  add("地址", st.address);
  add("电话", st.phone, st.phone ? `tel:${st.phone}` : null);
  add("备注", st.remark);
  add("状态", st.status === "closed" ? "已关闭（仅供参考）" : "正常");
  return rows;
}

function infoSection(st) {
  return el("div", { class: "st-info" }, infoRows(st),
    el("div", { style: "font-size:12px;color:var(--faint);margin-top:8px" },
      `由 ${st.creator || "匿名司机"} 标记 · 信息来自司机互助，仅供参考`));
}

function reviewsSection(id, reviews) {
  const wrap = el("div", {});
  wrap.append(el("div", { class: "sec-title" }, `司机评价（${reviews.length}）`));
  if (!reviews.length) {
    wrap.append(el("div", { class: "empty" },
      el("span", { class: "ic" }, "💬"), "还没有评价，点下方「写评价」分享充电体验"));
    return wrap;
  }
  const tagCls = (label) =>
    label.includes("不可用") || label.includes("进不去") || label.includes("坏") || label.includes("占位") || label === "已关闭"
      ? "no" : "ok";
  for (const r of reviews) {
    const card = el("div", { class: "review-card" },
      el("div", { class: "rc-head" },
        avatarEl(r.author_avatar, 22, r.author),
        el("span", { class: "rc-author" }, r.author),
        renderStars(r.stars),
        el("span", { class: "rc-time" }, fmtTime(r.created_at))),
      r.body ? el("div", { class: "rc-body" }, r.body) : null,
      r.tags.length ? el("div", { class: "rc-tags" }, tagLabels(r.tags).map((t) =>
        el("span", { class: "rc-tag " + tagCls(t) }, t))) : null,
      r.photos && r.photos.length ? el("div", { class: "rc-photos" }, r.photos.map((p) =>
        el("img", { src: "/media/" + p.thumb, loading: "lazy", alt: "",
          onclick: () => viewImage("/media/" + p.file) }))) : null,
    );
    if (r.mine) {
      card.append(el("button", {
        class: "rc-del", type: "button",
        onclick: async () => {
          if (!(await confirmDialog({ title: "删除这条评价？", warn: true, body: "删除后不可恢复" }))) return;
          try {
            await api(`/reviews/${r.id}`, { method: "DELETE" });
            toast("已删除");
            reloadStations();
            render(id);
          } catch (e) { toast(e.message, "warn"); }
        },
      }, "删除我的评价"));
    }
    wrap.append(card);
  }
  return wrap;
}
