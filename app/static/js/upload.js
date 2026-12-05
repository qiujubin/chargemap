// 照片：本地压缩（长边 1600 / JPEG 85）后上传，省手机流量
import { uploadFiles } from "./api.js";

function loadImg(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => { URL.revokeObjectURL(url); resolve(img); };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("图片读取失败")); };
    img.src = url;
  });
}

export async function compress(file) {
  if (!file.type || !file.type.startsWith("image/")) {
    throw new Error("请选择图片文件");
  }
  if (file.type === "image/gif") return file; // 动图不压
  const img = await loadImg(file);
  const long = Math.max(img.width, img.height);
  const scale = Math.min(1, 1600 / long);
  if (scale >= 1 && file.size < 900 * 1024) return file; // 够小不压
  const cv = document.createElement("canvas");
  cv.width = Math.round(img.width * scale);
  cv.height = Math.round(img.height * scale);
  cv.getContext("2d").drawImage(img, 0, 0, cv.width, cv.height);
  const blob = await new Promise((r) => cv.toBlob(r, "image/jpeg", 0.85));
  return new File([blob], file.name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" });
}

// 建一个"添加照片"入口（input file 隐藏），返回 {node, get()}：
// node 渲染到表单；get() 在提交时返回已上传照片 id 数组
export function photoPicker() {
  const uploaded = []; // {id, thumb_url}
  const input = document.createElement("input");
  input.type = "file";
  input.accept = "image/*";
  input.multiple = true;
  input.style.display = "none";

  const strip = document.createElement("div");
  strip.className = "photo-strip";
  const addBtn = document.createElement("button");
  addBtn.type = "button";
  addBtn.className = "photo-add";
  addBtn.innerHTML = "<span style='font-size:22px'>＋</span>添加照片";
  strip.append(input, addBtn);

  addBtn.addEventListener("click", () => input.click());
  input.addEventListener("change", async () => {
    const files = [...input.files].slice(0, 6 - uploaded.length);
    if (!files.length) return;
    addBtn.disabled = true;
    addBtn.innerHTML = "上传中…";
    try {
      const compressed = [];
      for (const f of files) compressed.push(await compress(f));
      const r = await uploadFiles(compressed);
      for (const it of r.items) uploaded.push(it);
      renderThumbs();
    } catch (e) {
      import("./ui.js").then(({ toast }) => toast(e.message || "上传失败", "warn"));
    }
    input.value = "";
    addBtn.disabled = false;
    addBtn.innerHTML = uploaded.length >= 6 ? "已达上限" : "<span style='font-size:22px'>＋</span>添加照片";
  });

  function renderThumbs() {
    [...strip.querySelectorAll(".ph")].forEach((n) => n.remove());
    uploaded.forEach((it, i) => {
      const ph = document.createElement("div");
      ph.className = "ph";
      const img = document.createElement("img");
      img.src = it.thumb_url;
      img.onclick = () => import("./ui.js").then(({ viewImage }) => viewImage(it.url || it.thumb_url));
      const del = document.createElement("button");
      del.type = "button";
      del.className = "ph-del";
      del.textContent = "×";
      del.onclick = () => { uploaded.splice(i, 1); renderThumbs(); };
      ph.append(img, del);
      strip.append(ph);
    });
  }

  return { node: strip, get: () => uploaded.map((u) => u.id) };
}
