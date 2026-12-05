// 我的：身份（匿名可升级为登录）、收藏、我标记的、我的评价
import { api } from "../api.js";
import { state, reloadFavorites, isAdmin } from "../store.js";
import { el, toast, fmtTime, renderStars, openModal } from "../ui.js";

export async function render(root) {
  root.innerHTML = "";
  root.append(pageHead("我的"));

  const me = state.me && state.me.user;
  const wrap = el("div", { style: "padding:14px" });
  wrap.append(identityCard(me));
  wrap.append(el("div", { class: "sec-title", style: "padding:0 4px" }, "我的收藏"));
  wrap.append(await listFavorites());
  wrap.append(el("div", { class: "sec-title", style: "padding:0 4px" }, "我标记的站点"));
  wrap.append(await listMine());
  root.append(wrap);
}

function pageHead(title) {
  const head = el("div", { class: "page-head" },
    el("button", {
      class: "back", type: "button", onclick: () => { location.hash = "#/"; },
    }, "←"),
    el("h2", {}, title));
  if (isAdmin()) {
    head.append(el("button", {
      class: "btn line", type: "button", style: "margin-left:auto;min-height:36px;padding:0 14px",
      onclick: () => { location.hash = "#/admin"; },
    }, "管理后台"));
  }
  return head;
}

function identityCard(me) {
  const card = el("div", { class: "list-item" });
  if (me) {
    card.append(
      el("div", { class: "li-top" },
        el("span", { style: "font-size:26px" }, "👤"),
        el("div", {},
          el("div", { class: "li-name" }, me.display_name),
          el("div", { class: "li-sub" }, `@${me.username}` + (me.is_admin ? " · 管理员" : "")))),
      el("button", {
        class: "btn ghost", type: "button", style: "min-height:38px;padding:0 14px",
        onclick: async () => {
          await api("/auth/logout", { method: "POST" });
          state.me = await api("/auth/me");
          toast("已退出，回到匿名身份");
          render(document.getElementById("pageRoot"));
        },
      }, "退出登录"),
    );
    card.append(el("div", { class: "li-sub", style: "margin-top:8px" },
      "登录后你标记和评价的内容会显示你的名字。"));
  } else {
    card.append(
      el("div", { class: "li-name" }, "当前为匿名身份"),
      el("div", { class: "li-sub", style: "margin-bottom:12px" },
        "匿名即可使用全部功能（标记、评价、上传）。登录注册只是为了署名，不影响任何权限。"),
      authTabs(),
    );
  }
  return card;
}

function authTabs() {
  const row = el("div", { style: "display:flex;gap:14px;margin-bottom:10px" });
  const b1 = el("button", { class: "chip on", type: "button" }, "登录");
  const b2 = el("button", { class: "chip", type: "button" }, "注册新账号");
  const box = el("div", {}, loginForm());
  b1.addEventListener("click", () => {
    box.innerHTML = ""; box.append(loginForm());
    b1.classList.add("on"); b2.classList.remove("on");
  });
  b2.addEventListener("click", () => {
    box.innerHTML = ""; box.append(registerForm());
    b2.classList.add("on"); b1.classList.remove("on");
  });
  row.append(b1, b2);
  return el("div", {}, row, box);
  function loginForm() {
    const u = el("input", { type: "text", class: "input", placeholder: "用户名" });
    const p = el("input", { type: "password", class: "input", placeholder: "密码" });
    const btn = el("button", { class: "btn primary big", type: "button" }, "登录");
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      try {
        await api("/auth/login", { method: "POST", body: { username: u.value.trim(), password: p.value } });
        state.me = await api("/auth/me");
        toast("欢迎回来，" + state.me.user.display_name);
        render(document.getElementById("pageRoot"));
      } catch (e) { toast(e.message, "warn"); btn.disabled = false; }
    });
    return el("div", { class: "form" },
      el("div", { class: "field" }, el("label", {}, "用户名"), u),
      el("div", { class: "field" }, el("label", {}, "密码"), p), btn);
  }
  function registerForm() {
    const u = el("input", { type: "text", class: "input", placeholder: "用户名（2-20 字）" });
    const p = el("input", { type: "password", class: "input", placeholder: "密码（至少 6 位）" });
    const btn = el("button", { class: "btn primary big", type: "button" }, "注册并登录");
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      try {
        await api("/auth/register", { method: "POST", body: { username: u.value.trim(), password: p.value } });
        state.me = await api("/auth/me");
        toast("注册成功，欢迎 " + state.me.user.display_name);
        render(document.getElementById("pageRoot"));
      } catch (e) { toast(e.message, "warn"); btn.disabled = false; }
    });
    return el("div", { class: "form" },
      el("div", { class: "field" }, el("label", {}, "用户名"), u),
      el("div", { class: "field" }, el("label", {}, "密码"), p), btn);
  }
}

async function listFavorites() {
  try {
    const r = await api("/favorites");
    if (!r.items.length) return el("div", { class: "empty" }, "还没有收藏，在站点详情里点 ♡");
    return el("div", {}, r.items.map((s) => stationItem(s)));
  } catch { return el("div", { class: "empty" }, "加载失败"); }
}

async function listMine() {
  try {
    const r = await api("/mine");
    const mine = el("div", {});
    if (!r.stations.length && !r.reviews.length) {
      mine.append(el("div", { class: "empty" }, "还没有贡献。在地图上点 ＋ 标记第一个充电站吧"));
      return mine;
    }
    for (const s of r.stations) mine.append(stationItem(s, "我标记的"));
    for (const rv of r.reviews) {
      mine.append(el("div", { class: "list-item", onclick: () => { location.hash = `#/station/${rv.station_id}`; } },
        el("div", { class: "li-top" },
          el("span", { class: "li-name" }, `评价：${rv.station_name || ("站点 #" + rv.station_id)}`),
          renderStars(rv.stars)),
        el("div", { class: "li-sub" }, (rv.body || "").slice(0, 40) + ` · ${fmtTime(rv.created_at)}`)));
    }
    return mine;
  } catch { return el("div", { class: "empty" }, "加载失败"); }
}

function stationItem(s, tag) {
  const corp = s.corp_account === "yes" ? " ✓企业账户" : s.corp_account === "no" ? " ✗企业账户" : "";
  return el("div", { class: "list-item", onclick: () => { location.hash = `#/station/${s.id}`; } },
    el("div", { class: "li-top" },
      el("span", { class: "li-name" }, s.name),
      renderStars(s.rating)),
    el("div", { class: "li-sub" },
      (tag ? tag + " · " : "") + [s.city, s.district].filter(Boolean).join("·")
      + corp + (s.status === "closed" ? " · 已关闭" : "")));
}
