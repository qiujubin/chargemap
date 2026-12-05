// 添加 / 编辑站点：两段式流程
//   选点（picker）：拖动地图中心十字准星 -> 自动逆地理 + 附近去重提示
//   表单（form）：全屏抽屉填写品牌/功率/企业账户/货车等
import { api } from "../api.js";
import { state, reloadStations, reloadCities } from "../store.js";
import { el, toast, openSheet, segmented } from "../ui.js";
import { regeo, poiTips } from "../amap.js";
import { locate } from "../geo.js";
import { mapReady, enterPicker, exitPicker, pickerCenter } from "./map.js";

let pick = null; // {lng, lat, address, province, city, district, suggestName, editId}

/* ================= 选点 ================= */

export async function renderPicker(editId = null) {
  await mapReady;
  if (!pickerCenter()) { toast("地图尚未就绪，请稍候再试", "warn"); return; }
  pick = { lng: null, lat: null, address: "", province: "", city: "", district: "", suggestName: "", editId };

  const bar = document.getElementById("pickerBar");
  const locEl = document.getElementById("pickerLoc");
  const nextBtn = document.getElementById("pickerNext");
  nextBtn.textContent = editId ? "完成" : "下一步";
  bar.classList.remove("hidden");

  const upd = async (pos) => {
    pick.lng = pos.lng; pick.lat = pos.lat;
    locEl.innerHTML = `${pos.lng}, ${pos.lat}<br><span style="color:var(--faint)">正在识别地址…</span>`;
    let r = null;
    try { r = await regeo(pos.lng, pos.lat); } catch { /* 离线/额度时不影响选点 */ }
    if (pick.lng !== pos.lng || pick.lat !== pos.lat) return; // 已继续拖动
    if (r) {
      Object.assign(pick, { address: r.address, province: r.province, city: r.city, district: r.district });
      if (r.suggestName && !pick.suggestName) pick.suggestName = r.suggestName;
    }
    const addrText = pick.address ? `<b>${pick.address}</b>` : "（地址识别失败，不影响标记）";
    locEl.innerHTML = `${addrText}<br><span style="color:var(--faint)">${pick.lng}, ${pick.lat}</span>`;
    checkNearby(pos, locEl);
  };

  enterPicker({ onUpdate: upd, locateFirst: !editId });

  document.getElementById("pickerCancel").onclick = () => { location.hash = "#/"; };
  document.getElementById("pickerSearch").onclick = openSearchSheet;
  document.getElementById("pickerHere").onclick = async () => {
    try {
      const AMap = (await import("./map.js")).getAMap();
      const pos = await locate(AMap);
      if (!pos) { toast("定位服务暂不可用", "warn"); return; }
      const map = (await import("./map.js")).getMap();
      map.setZoomAndCenter(16, [pos.lng, pos.lat]);
      if (!pos.precise) toast("已按网络位置定位（城市级）");
    } catch { toast("定位失败", "warn"); }
  };
  nextBtn.onclick = () => {
    if (pick.editId) location.hash = `#/station/${pick.editId}/edit`;
    else location.hash = "#/add/form";
  };
}

function checkNearby(pos, locEl) {
  api(`/stations/nearby?lng=${pos.lng}&lat=${pos.lat}&radius=60`).then((r) => {
    const others = r.items.filter((x) => !pick.editId || x.id !== pick.editId);
    if (others.length && pick.lng === pos.lng) {
      locEl.append(el("div", { style: "color:var(--amber);font-weight:600;margin-top:4px" },
        `⚠ 附近${others[0].distance}米内已有「${others[0].name}」`,
        el("a", {
          href: `#/station/${others[0].id}`,
          style: "margin-left:6px", onclick: () => exitPicker(),
        }, "去查看")));
    }
  }).catch(() => { });
}

function openSearchSheet() {
  let input, drop;
  const doSearch = async () => {
    const kw = input.value.trim();
    if (!kw) return;
    drop.innerHTML = "搜索中…";
    try {
      const tips = await poiTips(kw, pick && pick.city);
      drop.innerHTML = "";
      if (!tips.length) { drop.textContent = "没有结果，试试更简短的关键词"; return; }
      for (const t of tips) {
        drop.append(el("div", {
          class: "sd-item",
          onclick: () => {
            import("./map.js").then(async (m) => {
              m.getMap().setZoomAndCenter(16, [t.lng, t.lat]);
              pick.suggestName = t.name;
              sheet.close();
            });
          },
        },
          el("div", { class: "sd-name" }, t.name),
          el("div", { class: "sd-sub" }, [t.district, t.address].filter(Boolean).join(" · ")),
        ));
      }
    } catch (e) {
      drop.textContent = e.message || "搜索失败";
    }
  };
  input = el("input", { type: "search", class: "input", placeholder: "输入地点名，如：XX产业园充电站" });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") doSearch(); });
  drop = el("div", { class: "sd-item", style: "padding:8px 0;color:var(--faint);font-size:13px" }, "输入关键词后回车");
  const sheet = openSheet({
    title: "搜索地点", full: false,
    body: el("div", { class: "form" },
      el("div", { class: "form-row" },
        el("div", { class: "field", style: "flex:3" }, input),
        el("div", { class: "field", style: "flex:1" },
          el("button", { class: "btn primary", type: "button", style: "width:100%", onclick: doSearch }, "搜索"))),
      drop),
  });
  setTimeout(() => input.focus(), 350);
}

/* ================= 表单 ================= */

export async function renderForm(id = null) {
  await mapReady;
  let st = null;
  if (id) {
    try { st = (await api(`/stations/${id}`)).station; }
    catch (e) { toast(e.message, "warn"); location.hash = "#/"; return; }
    pick = {
      lng: st.lng, lat: st.lat, address: st.address, province: st.province,
      city: st.city, district: st.district, suggestName: st.name, editId: st.id,
    };
  } else if (!pick || pick.lng == null) {
    location.hash = "#/add";
    return;
  }

  const cfg = state.config;
  const f = (label, node, opts = {}) => {
    const wrap = el("div", { class: "field" }, el("label", { class: opts.req ? "req" : "" }, label), node);
    if (opts.hint) wrap.append(el("div", { class: "hint" }, opts.hint));
    return wrap;
  };
  const input = (val, ph, type = "text") => {
    const i = el("input", { type, placeholder: ph || "" });
    if (val != null && val !== "") i.value = String(val);
    return i;
  };

  // 名称
  const nameIn = input(st ? st.name : (pick.suggestName || ""), "如：XX产业园充电站");
  // 品牌（datalist 建议）
  const brandIn = input(st ? st.brand : "", "选择或输入");
  const dl = el("datalist", { id: "brandDL" }, cfg.brands.map((b) => el("option", { value: b })));
  brandIn.setAttribute("list", "brandDL");
  // 功率 / 枪数
  const powerIn = input(st && st.max_power != null ? st.max_power : "", "如 120", "number");
  const powerRow = el("div", { class: "chip-row", style: "margin-top:6px" },
    cfg.power_presets.map((p) => el("button", {
      type: "button", class: "chip", onclick: () => { powerIn.value = String(p); },
    }, `${p}kW`)));
  const gunIn = input(st && st.gun_count != null ? st.gun_count : "", "如 8", "number");
  const powerNoteIn = input(st ? st.power_note : "", "选填，如：实际只有2把能到120kW");
  // 企业账户
  let corp = st ? st.corp_account : "unknown";
  const corpSeg = segmented(cfg.corp_options, corp, (k) => { corp = k; });
  const corpNoteIn = input(st ? st.corp_note : "", "选填，如：需报车牌、找站员登记");
  // 货车
  let truck = st ? st.truck_ok : "unknown";
  const truckSeg = segmented(cfg.yesno_options, truck, (k) => { truck = k; });
  const heightIn = input(st && st.height_limit != null ? st.height_limit : "", "如 2.5", "number");
  const truckNoteIn = input(st ? st.truck_note : "", "选填，如：地库入口限高2.2m，地面临时桩可进");
  // 停车 / 电价 / 时间 / 电话 / 备注
  let parking = st && st.parking !== "unknown" ? st.parking : "unknown";
  const parkSeg = segmented(cfg.parking_options, parking, (k) => { parking = k; });
  const priceIn = input(st ? st.price_note : "", "选填，如：峰谷电价、服务费0.5/度");
  const hoursIn = input(st ? st.open_hours : "", "如：24小时 / 7:00-22:00");
  const phoneIn = input(st ? st.phone : "", "站点或客服电话", "tel");
  const remarkIn = el("textarea", { placeholder: "选填，其他司机需要知道的（厕所在哪、出入路线…）" });
  if (st && st.remark) remarkIn.value = st.remark;
  // 状态
  let status = st ? st.status : "ok";
  const statusSeg = segmented([{ k: "ok", label: "正常营业" }, { k: "closed", label: "已关闭" }], status,
    (k) => { status = k; });

  const coordLine = el("div", { class: "hint", id: "formCoord" },
    `坐标：${pick.lng}, ${pick.lat}`,
    el("a", {
      href: pick.editId ? `#/station/${pick.editId}/move` : "#/add",
      style: "margin-left:8px", onclick: () => { },
    }, "调整位置"));
  const addrLine = el("div", { class: "hint" }, pick.address || "地址未识别（仍可保存）");
  if (!pick.editId && pick.address) {
    const addrIn = input(pick.address, "");
    addrIn.addEventListener("input", () => { pick.address = addrIn.value; addrLine.textContent = addrIn.value || "地址未识别（仍可保存）"; });
    var addrField = f("地址", addrIn, { hint: "自动带出，可修改" });
  }

  // 新建时去重提示
  let dupWarn = null;
  if (!id) {
    try {
      const r = await api(`/stations/nearby?lng=${pick.lng}&lat=${pick.lat}&radius=80`);
      if (r.items.length) {
        dupWarn = el("div", { class: "dup-warn" },
          `附近 ${r.items[0].distance} 米内已有「${r.items[0].name}」。`,
          el("a", { href: `#/station/${r.items[0].id}` }, "去查看/评价"),
          "　如果是不同的桩群，继续填写即可。");
      }
    } catch { /* 忽略 */ }
  }

  const body = el("div", { class: "form" },
    dupWarn,
    coordLine, addrLine,
    f("充电站名称", nameIn, { req: true, hint: pick.suggestName && !st ? `附近POI：${pick.suggestName}，可参考` : "" }),
    addrField || null,
    f("品牌 / 运营商", brandIn),
    el("div", { class: "form-row" },
      f("最大功率 (kW)", powerIn), f("充电枪数", gunIn)),
    powerRow,
    f("功率说明", powerNoteIn),
    f("企业账户", corpSeg, { hint: "公司充电卡/企业账户在这家能不能刷——司机最关心的一项" }),
    f("企业账户说明", corpNoteIn),
    f("货车能否进入", truckSeg),
    el("div", { class: "form-row" },
      f("限高 (米)", heightIn), f("货车说明", truckNoteIn)),
    f("停车费", parkSeg),
    f("电价说明", priceIn),
    el("div", { class: "form-row" },
      f("营业时间", hoursIn), f("电话", phoneIn)),
    f("备注", remarkIn),
    f("站点状态", statusSeg),
  );

  const saveBtn = el("button", { class: "btn primary big", type: "button" },
    id ? "保存修改" : "保存站点");
  saveBtn.addEventListener("click", async () => {
    const name = nameIn.value.trim();
    if (!name) { toast("请填写站点名称", "warn"); nameIn.focus(); return; }
    const payload = {
      name,
      lng: pick.lng, lat: pick.lat,
      province: pick.province || "", city: pick.city || "", district: pick.district || "",
      address: addrField ? addrField.querySelector("input").value.trim() : (pick.address || ""),
      brand: brandIn.value.trim(),
      max_power: powerIn.value ? parseFloat(powerIn.value) : null,
      gun_count: gunIn.value ? parseInt(gunIn.value, 10) : null,
      power_note: powerNoteIn.value.trim(),
      corp_account: corp, corp_note: corpNoteIn.value.trim(),
      truck_ok: truck, height_limit: heightIn.value ? parseFloat(heightIn.value) : null,
      truck_note: truckNoteIn.value.trim(),
      parking, price_note: priceIn.value.trim(),
      open_hours: hoursIn.value.trim(), phone: phoneIn.value.trim(),
      remark: remarkIn.value.trim(),
      status,
    };
    saveBtn.disabled = true;
    try {
      let sid;
      if (id) {
        await api(`/stations/${id}`, { method: "PUT", body: payload });
        sid = id;
        toast("已保存修改");
      } else {
        const r = await api("/stations", { method: "POST", body: payload });
        sid = r.id;
        toast("已标记！感谢贡献 🎉");
      }
      await Promise.all([reloadStations(), reloadCities()]);
      sheet.close();
      location.hash = `#/station/${sid}`;
    } catch (e) {
      toast(e.message, "warn");
      saveBtn.disabled = false;
    }
  });

  const sheet = openSheet({
    title: id ? `编辑「${st.name}」` : "标记充电站",
    full: true,
    body,
    actions: [saveBtn],
    onClose: () => {
      if (location.hash === "#/add/form" || location.hash.endsWith("/edit")) {
        history.replaceState(null, "", location.pathname + (id ? `#/station/${id}` : "#/"));
        window.dispatchEvent(new HashChangeEvent("hashchange"));
      }
    },
  });
}

/* 编辑页调整位置（move picker）返回编辑表单 */
export function getPick() { return pick; }
