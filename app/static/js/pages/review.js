// 写评价：星级 + 标签（自动更新站点信息）+ 文字 + 照片
import { api } from "../api.js";
import { state, reloadStations } from "../store.js";
import { el, toast, openSheet, starInput, chips } from "../ui.js";
import { photoPicker } from "../upload.js";

export async function render(id) {
  const stars = starInput(0);
  const selected = new Set();
  const chipsCtrl = chips(state.config.tags, selected);
  const bodyIn = el("textarea", { placeholder: "说说充电体验：功率到没到标称值、排队情况、企业账户怎么刷…" });
  const picker = photoPicker();

  const body = el("div", { class: "form" },
    el("div", { class: "field" }, el("label", { class: "req" }, "整体评价"), stars.node),
    el("div", { class: "field" },
      el("label", {}, "选择标签（带 ✓ 的标签会自动更新站点信息）"),
      chipsCtrl.node),
    el("div", { class: "field" }, el("label", {}, "想说的话"), bodyIn),
    el("div", { class: "field" }, el("label", {}, "现场照片（最多 6 张）"), picker.node),
  );

  const submitBtn = el("button", { class: "btn primary big", type: "button" }, "发布评价");
  submitBtn.addEventListener("click", async () => {
    if (!stars.get()) { toast("请先点星星打分", "warn"); return; }
    submitBtn.disabled = true;
    try {
      await api(`/stations/${id}/reviews`, {
        method: "POST",
        body: { stars: stars.get(), tags: [...selected], body: bodyIn.value.trim(), photo_ids: picker.get() },
      });
      toast("评价成功，感谢分享！");
      reloadStations();
      sheet.close();
      location.hash = `#/station/${id}`;
    } catch (e) {
      toast(e.message, "warn");
      submitBtn.disabled = false;
    }
  });

  const sheet = openSheet({
    title: "写评价", full: true, body, actions: [submitBtn],
    onClose: () => {
      if (location.hash.endsWith("/review")) {
        history.replaceState(null, "", location.pathname + `#/station/${id}`);
        window.dispatchEvent(new HashChangeEvent("hashchange"));
      }
    },
  });
}
