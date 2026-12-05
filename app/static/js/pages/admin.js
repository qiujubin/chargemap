// 管理后台（电脑端为主，手机也可用）：站点 / 评价 / 用户 / 修改记录 / 导出
import { api } from "../api.js";
import { state, reloadStations } from "../store.js";
import { el, toast, openModal, confirmDialog, fmtTime, renderStars } from "../ui.js";

export async function render(root) {
  root.innerHTML = "";
  if (!isAdminSafe()) {
    root.append(head("管理后台"), el("div", { class: "empty" },
      el("span", { class: "ic" }, "🔒"), "仅管理员可用。请先在「我的」页登录管理员账号。"));
    return;
  }

  let tab = "stations";
  const headEl = head("管理后台");
  const exportBtn = el("button", {
    class: "btn line", type: "button", style: "margin-left:auto;min-height:36px;padding:0 14px",
    onclick: () => window.open("/api/admin/export", "_blank"),
  }, "导出 Excel");
  headEl.append(exportBtn);
  root.append(headEl);

  const tabs = el("div", { class: "tabs" });
  const content = el("div", {});
  const TABS = [
    { k: "stations", label: "站点" },
    { k: "reviews", label: "评价" },
    { k: "users", label: "用户" },
    { k: "history", label: "修改记录" },
  ];
  function paintTabs() {
    tabs.innerHTML = "";
    for (const t of TABS) {
      const b = el("button", { class: tab === t.k ? "on" : "", type: "button" }, t.label);
      b.addEventListener("click", () => { tab = t.k; paintTabs(); load(); });
      tabs.append(b);
    }
  }
  async function load() {
    content.innerHTML = "";
    content.append(el("div", { style: "padding:20px;color:var(--mut)" }, "加载中…"));
    try {
      content.innerHTML = "";
      if (tab === "stations") await tabStations(content);
      else if (tab === "reviews") await tabReviews(content);
      else if (tab === "users") await tabUsers(content);
      else await tabHistory(content);
    } catch (e) {
      content.innerHTML = "";
      content.append(el("div", { class: "empty" }, e.message));
    }
  }
  paintTabs();
  root.append(tabs, content);
  load();
}

function isAdminSafe() {
  return !!(state.me && state.me.user && state.me.user.is_admin);
}

function head(title) {
  // 管理页是从「我的」进入的子页：返回回「我的」，标签栏保持可见
  return el("div", { class: "page-head" },
    el("button", { class: "back", type: "button", onclick: () => { location.hash = "#/mine"; } }, "←"),
    el("h2", {}, title));
}

function tbl(heads, rows) {
  const t = el("table", { class: "tbl" },
    el("tr", {}, heads.map((h) => el("th", {}, h))),
    rows);
  return el("div", { class: "tbl-wrap" }, t);
}

async function tabStations(content) {
  const qWrap = el("div", { style: "padding:12px 14px 0" },
    (() => {
      const i = el("input", { type: "search", class: "input", placeholder: "按名称/地址/品牌筛选…" });
      let t = null;
      i.addEventListener("input", () => {
        clearTimeout(t);
        t = setTimeout(() => paint(i.value.trim()), 250);
      });
      return i;
    })());
  content.append(qWrap);
  const box = el("div", {});
  content.append(box);
  await paint("");

  async function paint(q) {
    const r = await api("/stations" + (q ? `?q=${encodeURIComponent(q)}` : ""));
    box.innerHTML = "";
    if (!r.items.length) { box.append(el("div", { class: "empty" }, "没有站点")); return; }
    box.append(tbl(
      ["ID", "名称", "城市", "品牌", "企业账户", "评分", "状态", "操作"],
      r.items.slice(0, 300).map((s) => el("tr", {},
        el("td", {}, String(s.id)),
        el("td", {}, el("a", { href: `#/station/${s.id}` }, s.name)),
        el("td", {}, s.city || ""),
        el("td", {}, s.brand || ""),
        el("td", {}, { yes: "可用", no: "不可用", unknown: "—" }[s.corp_account]),
        el("td", {}, s.rating ? `${s.rating}(${s.review_count})` : "—"),
        el("td", {}, s.status === "ok" ? "正常" : "已关闭"),
        el("td", { class: "act" },
          el("button", { type: "button", onclick: () => { location.hash = `#/station/${s.id}/edit`; } }, "编辑"),
          el("button", {
            class: "warn", type: "button",
            onclick: async () => {
              if (!(await confirmDialog({
                title: `删除「${s.name}」？`, warn: true,
                body: "将同时删除它的全部评价与照片，不可恢复！",
              }))) return;
              await api(`/stations/${s.id}`, { method: "DELETE" });
              toast("已删除");
              await reloadStations();
              paint(q);
            },
          }, "删除")),
      ))));
  }
}

async function tabReviews(content) {
  const r = await api("/admin/reviews");
  if (!r.items.length) { content.append(el("div", { class: "empty" }, "还没有评价")); return; }
  content.append(tbl(
    ["时间", "站点", "作者", "星级", "内容", "操作"],
    r.items.map((rv) => el("tr", {},
      el("td", {}, fmtTime(rv.created_at)),
      el("td", {}, el("a", { href: `#/station/${rv.station_id}` }, rv.station_name || "#" + rv.station_id)),
      el("td", {}, rv.author),
      el("td", {}, "★".repeat(rv.stars)),
      el("td", {}, el("div", { class: "hist-detail" },
        (rv.body || "").slice(0, 60) + (rv.tags && rv.tags.length ? ` [${rv.tags.join(",")}]` : ""))),
      el("td", { class: "act" },
        el("button", {
          class: "warn", type: "button",
          onclick: async () => {
            if (!(await confirmDialog({ title: "删除这条评价？", warn: true }))) return;
            await api(`/reviews/${rv.id}`, { method: "DELETE" });
            toast("已删除");
            await reloadStations();
            render(document.getElementById("pageRoot"));
          },
        }, "删除")),
    ))));
}

async function tabUsers(content) {
  const r = await api("/admin/users");
  content.append(tbl(
    ["ID", "用户名", "站点", "评价", "角色", "注册时间", "操作"],
    r.items.map((u) => el("tr", {},
      el("td", {}, String(u.id)),
      el("td", {}, u.display_name + ` (@${u.username})`),
      el("td", {}, String(u.stations)),
      el("td", {}, String(u.reviews)),
      el("td", {}, u.is_admin ? "管理员" : "用户"),
      el("td", {}, fmtTime(u.created_at)),
      el("td", { class: "act" },
        el("button", {
          type: "button",
          onclick: async () => {
            await api(`/admin/users/${u.id}/role`, { method: "POST", body: { is_admin: !u.is_admin } });
            toast(u.is_admin ? "已取消管理员" : "已设为管理员");
            render(document.getElementById("pageRoot"));
          },
        }, u.is_admin ? "取消管理" : "设为管理"),
        el("button", {
          type: "button",
          onclick: () => {
            const inp = el("input", { type: "text", class: "input", placeholder: "输入新密码（至少 6 位）" });
            const m = openModal({
              title: `重置 ${u.display_name} 的密码`,
              body: el("div", { class: "form" }, el("div", { class: "field" }, inp)),
              actions: [
                el("button", { class: "btn ghost", type: "button", onclick: () => m.close() }, "取消"),
                el("button", {
                  class: "btn primary", type: "button",
                  onclick: async () => {
                    if (inp.value.length < 6) { toast("至少 6 位", "warn"); return; }
                    await api(`/admin/users/${u.id}/password`, { method: "POST", body: { password: inp.value } });
                    toast("已重置");
                    m.close();
                  },
                }, "确定"),
              ],
            });
          },
        }, "重置密码")),
    ))));
}

async function tabHistory(content) {
  const r = await api("/admin/history");
  if (!r.items.length) { content.append(el("div", { class: "empty" }, "暂无修改记录")); return; }
  const ACT = { create: "标记", update: "修改", status: "状态", delete: "删除" };
  content.append(tbl(
    ["时间", "操作人", "站点", "动作", "详情"],
    r.items.map((h) => el("tr", {},
      el("td", {}, fmtTime(h.created_at)),
      el("td", {}, h.actor),
      el("td", {}, h.station_name || ("#" + h.station_id)),
      el("td", {}, ACT[h.action] || h.action),
      el("td", {}, el("div", { class: "hist-detail" }, h.detail)),
    ))));
}
