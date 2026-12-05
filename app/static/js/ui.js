// UI 工具：hyperscript、图标、提示、弹窗、底部抽屉、星级、标签、图片查看
// 移动端优先：抽屉可下拉关闭，控件触控目标 >= 44px

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(node.dataset, v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) {
    if (c == null || c === false) continue;
    node.append(c.nodeType ? c : document.createTextNode(c));
  }
  return node;
}

export function icon(name) {
  const i = document.createElement("i");
  i.dataset.lucide = name;
  return i;
}

export function refreshIcons(root) {
  if (window.lucide) window.lucide.createIcons();
}

export function fmtTime(t) {
  if (!t) return "";
  return t.slice(5, 16); // MM-DD HH:MM
}

export function toast(msg, kind = "info") {
  const root = document.getElementById("toastRoot");
  const t = el("div", { class: "toast" + (kind === "warn" ? " warn" : "") },
    icon(kind === "warn" ? "alert-triangle" : "check-circle-2"), el("span", {}, msg));
  root.append(t);
  refreshIcons(t);
  setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 350); }, 2600);
}

/* ---------------- 弹窗 ---------------- */

export function openModal({ title, ic = "info", warn = false, body, actions }) {
  const root = document.getElementById("modalRoot");
  const box = el("div", { class: "modal" },
    el("div", { class: "modal-title" + (warn ? " warn" : "") }, icon(ic), title),
    el("div", { class: "modal-body" }, body),
    actions ? el("div", { class: "modal-actions" }, actions) : null,
  );
  const ov = el("div", { class: "overlay", onclick: (e) => { if (e.target === ov) close(); } }, box);
  function close() { ov.remove(); }
  root.append(ov);
  refreshIcons(box);
  return { close, box };
}

export function confirmDialog({ title, body, okText = "确定", cancelText = "取消", warn = false }) {
  return new Promise((resolve) => {
    let closed = false;
    const finish = (v) => { if (!closed) { closed = true; m.close(); resolve(v); } };
    const m = openModal({
      title, warn, body,
      actions: [
        el("button", { class: "btn ghost", onclick: () => finish(false) }, cancelText),
        el("button", { class: "btn " + (warn ? "danger" : "primary"), onclick: () => finish(true) }, okText),
      ],
    });
  });
}

/* ---------------- 底部抽屉（移动端核心交互） ----------------
 * - 从底部滑入，半透明遮罩，点击遮罩或下拉关闭
 * - full=true 时近乎全屏（编辑表单）
 * 桌面端（>=960px）由 CSS 变为右侧固定面板
 */

export function openSheet({ title = "", body, actions = [], full = false, onClose }) {
  const root = document.getElementById("sheetRoot");
  root.innerHTML = "";
  const box = el("div", { class: "sheet" + (full ? " full" : "") },
    el("div", { class: "sheet-grip" }, el("div", { class: "sheet-handle" })),
    title ? el("div", { class: "sheet-title" }, title) : null,
    el("div", { class: "sheet-body" }, body),
    actions.length ? el("div", { class: "sheet-actions" }, actions) : null,
  );
  const ov = el("div", { class: "sheet-ov" + (full ? " dark" : "") }, box);
  root.append(ov);

  let closed = false;
  // 只有用户手势关闭（下拉/点遮罩）才触发 onClose（onClose 视为“取消”）
  function close(byUser = false) {
    if (closed) return;
    closed = true;
    ov.classList.remove("show");
    setTimeout(() => { ov.remove(); if (byUser && onClose) onClose(); }, 240);
  }

  ov.addEventListener("click", (e) => { if (e.target === ov && !full) close(true); });

  // 下拉关闭
  const grip = box.querySelector(".sheet-grip");
  let startY = null, dy = 0;
  grip.addEventListener("touchstart", (e) => {
    startY = e.touches[0].clientY; dy = 0;
    box.style.transition = "none";
  }, { passive: true });
  grip.addEventListener("touchmove", (e) => {
    if (startY == null) return;
    dy = Math.max(0, e.touches[0].clientY - startY);
    box.style.transform = `translateY(${dy}px)`;
  }, { passive: true });
  grip.addEventListener("touchend", () => {
    box.style.transition = "";
    box.style.transform = "";
    if (dy > 110) close(true);
    startY = null;
  });

  requestAnimationFrame(() => ov.classList.add("show"));
  refreshIcons(box);
  return { close, box };
}

/* ---------------- 小组件 ---------------- */

export function starInput(initial = 0) {
  let v = initial;
  const wrap = el("div", { class: "star-input" });
  const btns = [];
  for (let i = 1; i <= 5; i++) {
    const b = el("button", { type: "button", class: "star" + (i <= v ? " on" : "") }, "★");
    b.addEventListener("click", () => {
      v = i;
      btns.forEach((x, j) => x.classList.toggle("on", j < v));
    });
    btns.push(b);
    wrap.append(b);
  }
  return { node: wrap, get: () => v };
}

export function renderStars(n) {
  const s = Math.round(n || 0);
  const span = el("span", { class: "stars-view" });
  for (let i = 1; i <= 5; i++) span.append(el("i", { class: i <= s ? "on" : "" }, "★"));
  span.append(el("b", {}, n ? Number(n).toFixed(1) : "暂无"));
  return span;
}

export function chips(options, selected = new Set(), onToggle) {
  // options: [{k,label}]；selected: Set(k)；onToggle(k, on)
  const wrap = el("div", { class: "chip-row" });
  for (const o of options) {
    const on = selected.has(o.k);
    const c = el("button", { type: "button", class: "chip" + (on ? " on" : "") }, o.label);
    c.addEventListener("click", () => {
      const now = !c.classList.contains("on");
      c.classList.toggle("on", now);
      if (now) selected.add(o.k); else selected.delete(o.k);
      onToggle && onToggle(o.k, now);
    });
    wrap.append(c);
  }
  return { node: wrap, selected };
}

export function segmented(options, value, onChange) {
  // options: [{k,label}]；单选分段控件
  const wrap = el("div", { class: "seg" });
  for (const o of options) {
    const b = el("button", { type: "button", class: "seg-item" + (value === o.k ? " on" : "") }, o.label);
    b.addEventListener("click", () => {
      wrap.querySelectorAll(".seg-item").forEach((x) => x.classList.remove("on"));
      b.classList.add("on");
      onChange && onChange(o.k);
    });
    wrap.append(b);
  }
  return wrap;
}

const CORP_LABEL = { yes: "企业账户可用", no: "企业账户不可用", unknown: "" };
const TRUCK_LABEL = { yes: "货车可进", no: "货车进不去", unknown: "" };

export function badges(st, { compact = false } = {}) {
  const out = el("div", { class: "badges" + (compact ? " compact" : "") });
  if (st.corp_account === "yes") out.append(el("span", { class: "badge ok" }, "✓ 企业账户"));
  if (st.corp_account === "no") out.append(el("span", { class: "badge no" }, "✗ 企业账户不可用"));
  if (st.truck_ok === "yes") out.append(el("span", { class: "badge ok" }, "✓ 货车可进"));
  if (st.truck_ok === "no") out.append(el("span", { class: "badge no" }, "✗ 货车进不去"));
  if (st.status === "closed") out.append(el("span", { class: "badge off" }, "已关闭"));
  if (!compact && st.max_power) out.append(el("span", { class: "badge pow" }, `${st.max_power}kW`));
  return out;
}

export function tagLabels(tagKeys) {
  const map = {};
  for (const t of (window.__CM_TAGS__ || [])) map[t.k] = t.label;
  return (tagKeys || []).map((k) => map[k] || k);
}

/* ---------------- 头像 ----------------
 * avatar 字段是 JSON：{"t":"preset","e":"🚛","c":"#00A651"} 或 {"t":"file","f":"av_1_x.jpg"}
 * 没设置时用 名字首字符 + 按名字哈希取色 兜底
 */

export const AVATAR_EMOJIS = ["🚛", "🚚", "🚐", "⚡", "🔋", "🧭", "🦁", "🐯", "🐼", "🦊", "🐮", "🐷", "🐸", "🐙", "🌟", "🔥", "🍀", "🌊", "🎯", "🛞"];
export const AVATAR_COLORS = ["#00A651", "#2E6BE6", "#E8930C", "#E5484D", "#8E44AD", "#0E6B8A", "#D81B60", "#3A3A3C"];

export function avatarEl(av, size = 32, name = "?") {
  let d = null;
  try { d = av ? JSON.parse(av) : null; } catch { }
  if (d && d.t === "file" && d.f) {
    return el("img", { class: "avatar", src: "/media/" + d.f, alt: "",
      style: `width:${size}px;height:${size}px` });
  }
  let e, c;
  if (d && d.t === "preset") {
    e = d.e; c = d.c;
  } else {
    const n = (name || "?").trim();
    const first = n[0] || "?";
    e = /[a-zA-Z0-9]/.test(first) ? first.toUpperCase() : first;
    let h = 0;
    for (const ch of n) h = (h * 31 + ch.codePointAt(0)) >>> 0;
    c = AVATAR_COLORS[h % AVATAR_COLORS.length];
  }
  return el("div", { class: "avatar",
    style: `width:${size}px;height:${size}px;background:${c};font-size:${Math.round(size * 0.48)}px` }, e);
}

export function viewImage(url) {
  const layer = document.getElementById("imgLayer");
  layer.innerHTML = "";
  layer.append(el("img", { src: url, alt: "" }), el("button", { class: "img-close", type: "button" }, "×"));
  layer.classList.remove("hidden");
  layer.querySelector(".img-close").onclick = () => layer.classList.add("hidden");
  layer.onclick = (e) => { if (e.target === layer) layer.classList.add("hidden"); };
}
