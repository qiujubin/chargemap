// 我的：小程序式 Tab 页 —— 渐变头卡 + 统计 + 分区列表 + 头像编辑
import { api } from "../api.js";
import { state, isAdmin } from "../store.js";
import { el, toast, fmtTime, renderStars, openSheet, avatarEl, AVATAR_EMOJIS, AVATAR_COLORS } from "../ui.js";
import { compress } from "../upload.js";

export async function render(root) {
  root.innerHTML = "";
  const me = state.me && state.me.user;
  const [mine, favs] = await Promise.all([
    api("/mine"),
    api("/favorites").then((r) => r.items).catch(() => []),
  ]);

  const wrap = el("div", { class: "mine-wrap" });
  wrap.append(hero(me, mine, favs));
  if (!me) wrap.append(authBox());

  wrap.append(sectionTitle("我的收藏", favs.length));
  wrap.append(favs.length
    ? el("div", {}, favs.map((s) => stationItem(s)))
    : emptyHint("♡", "还没有收藏，去站点详情里点 ♡"));

  wrap.append(sectionTitle("我标记的站点", mine.stations.length));
  wrap.append(mine.stations.length
    ? el("div", {}, mine.stations.map((s) => stationItem(s, "标记")))
    : emptyHint("📍", "在地图上点 ＋ 标记第一个充电站"));

  wrap.append(sectionTitle("我的评价", mine.reviews.length));
  wrap.append(mine.reviews.length
    ? el("div", {}, mine.reviews.map(reviewItem))
    : emptyHint("💬", "还没有评价过站点"));

  root.append(wrap);
}

/* ---------- 渐变头卡 ---------- */

function hero(me, mine, favs) {
  const name = me ? me.display_name : "匿名司机";
  const hero = el("div", { class: "mine-hero" });

  const av = avatarEl(me ? me.avatar : null, 62, name);
  const avWrap = el("div", { class: "avatar-wrap" }, av);
  if (me) {
    avWrap.style.cursor = "pointer";
    avWrap.title = "点击更换头像";
    avWrap.addEventListener("click", () =>
      avatarSheet(me, async () => {
        state.me = await api("/auth/me");
        toast("头像已更新");
        render(document.getElementById("pageRoot"));
      }));
    avWrap.append(el("span", { class: "avatar-cam" }, "📷"));
  }

  hero.append(
    el("div", { class: "top" },
      avWrap,
      el("div", {},
        el("div", { class: "mine-name" }, name),
        el("div", { class: "mine-sub" },
          me ? `@${me.username}${me.is_admin ? " · 管理员" : ""}` : "未登录 · 功能与登录完全相同"))),
    el("div", { class: "mine-stats" },
      stat(favs.length, "收藏"), stat(mine.stations.length, "标记"), stat(mine.reviews.length, "评价")),
  );

  if (me && isAdmin()) {
    hero.append(el("button", {
      class: "btn wline big", type: "button",
      onclick: () => { location.hash = "#/admin"; },
    }, "🛠 管理后台"));
  }
  return hero;
}

function stat(n, label) {
  return el("div", { class: "stat" }, el("b", {}, String(n)), el("span", {}, label));
}

/* ---------- 登录 / 注册 ---------- */

function authBox(initial = "login") {
  const box = el("div", { class: "auth-box" });
  let kind = initial;
  const chipsRow = el("div", { class: "auth-tabs" });
  const b1 = el("button", { class: "chip" + (kind === "login" ? " on" : ""), type: "button" }, "登录");
  const b2 = el("button", { class: "chip" + (kind === "register" ? " on" : ""), type: "button" }, "注册新账号");
  const paint = () => {
    box.innerHTML = "";
    box.append(kind === "login" ? loginForm() : registerForm());
    b1.classList.toggle("on", kind === "login");
    b2.classList.toggle("on", kind === "register");
  };
  b1.addEventListener("click", () => { kind = "login"; paint(); });
  b2.addEventListener("click", () => { kind = "register"; paint(); });
  chipsRow.append(b1, b2);
  const wrap = el("div", { class: "auth-wrap" }, chipsRow);
  paint();
  return wrap;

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

/* ---------- 头像编辑抽屉 ---------- */

function avatarSheet(me, onDone) {
  let curE = AVATAR_EMOJIS[0];
  let curC = AVATAR_COLORS[0];
  const prevWrap = el("div", { class: "av-preview" });
  const setPrev = (av) => { prevWrap.innerHTML = ""; prevWrap.append(avatarEl(av, 56, me.display_name)); };
  setPrev(me.avatar);

  const applyPreset = async (payload) => {
    try {
      const r = await api("/avatar/preset", { method: "POST", body: payload });
      setPrev(r.avatar);
    } catch (e) { toast(e.message, "warn"); }
  };

  const emojiRow = el("div", { class: "av-row" },
    AVATAR_EMOJIS.map((e) => el("button", {
      type: "button", class: "av-cell",
      onclick: () => { curE = e; applyPreset({ e: curE, c: curC }); },
    }, e)));
  const colorRow = el("div", { class: "av-row" },
    AVATAR_COLORS.map((c) => el("button", {
      type: "button", class: "av-color", style: `background:${c}`,
      onclick: () => { curC = c; applyPreset({ e: curE, c: curC }); },
    })));

  const fileInput = document.createElement("input");
  fileInput.type = "file";
  fileInput.accept = "image/*";
  fileInput.style.display = "none";
  fileInput.addEventListener("change", async () => {
    const f = fileInput.files[0];
    fileInput.value = "";
    if (!f) return;
    try {
      const small = await compress(f);
      const fd = new FormData();
      fd.append("file", small);
      const res = await fetch("/api/avatar", {
        method: "POST", headers: { "X-Requested-With": "fetch" }, body: fd,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "上传失败");
      setPrev(data.avatar);
    } catch (e) { toast(e.message || "上传失败", "warn"); }
  });

  const sheet = openSheet({
    title: "更换头像", full: false,
    body: el("div", { class: "form" },
      el("div", { style: "display:flex;align-items:center;gap:14px" },
        prevWrap,
        el("div", { style: "font-size:12px;color:var(--mut)" },
          "点头像或颜色立即生效；", el("br"), "也可上传一张照片做头像。")),
      el("div", { class: "field" }, el("label", {}, "选一个图标"), emojiRow),
      el("div", { class: "field" }, el("label", {}, "选一个底色"), colorRow),
      el("button", {
        class: "btn line big", type: "button",
        onclick: () => fileInput.click(),
      }, "📷 上传照片做头像"),
      fileInput),
    actions: [el("button", { class: "btn primary big", type: "button", onclick: () => { sheet.close(); onDone(); } }, "完成")],
  });
}

/* ---------- 分区与列表 ---------- */

function sectionTitle(text, n) {
  return el("div", { class: "sec-title", style: "margin:20px 2px 10px" },
    text, el("span", { class: "sec-count" }, String(n)));
}

function emptyHint(ic, text) {
  return el("div", { class: "empty small" }, el("span", { class: "ic" }, ic), text);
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

function reviewItem(rv) {
  return el("div", { class: "list-item", onclick: () => { location.hash = `#/station/${rv.station_id}`; } },
    el("div", { class: "li-top" },
      avatarEl(rv.author_avatar, 26, rv.author),
      el("span", { class: "li-name" }, rv.station_name || "站点 #" + rv.station_id),
      renderStars(rv.stars)),
    el("div", { class: "li-sub" }, (rv.body || "").slice(0, 40) + ` · ${fmtTime(rv.created_at)}`));
}
