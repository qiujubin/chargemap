// API 封装：JSON 请求 + 错误解析 + multipart 上传
// 所有写请求带 X-Requested-With（后端据此拦截跨站伪造）

async function parse(res) {
  let data = null;
  try { data = await res.json(); } catch { /* 空响应 */ }
  if (!res.ok) {
    const msg = (data && (data.detail || data.message)) || `请求失败（HTTP ${res.status}）`;
    const err = new Error(msg);
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

export async function api(path, { method = "GET", body } = {}) {
  const res = await fetch("/api" + path, {
    method,
    headers: {
      "Content-Type": "application/json",
      "X-Requested-With": "fetch",
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  return parse(res);
}

// 高德代理（不走 /api 前缀）：返回 JSON，调用方自行判 status 字段
export async function amapProxy(path, params) {
  const qs = new URLSearchParams(params).toString();
  const res = await fetch(`/_AMapService/${path}?${qs}`);
  const data = await parse(res); // 502/503 会抛错
  if (data.status !== "1") {
    const err = new Error(data._hint || "高德服务暂时不可用");
    err.code = data.infocode || data.info;
    throw err;
  }
  return data;
}

export async function uploadFiles(files, onProgress) {
  const fd = new FormData();
  for (const f of files) fd.append("files", f);
  const res = await fetch("/api/upload", {
    method: "POST",
    headers: { "X-Requested-With": "fetch" },
    body: fd,
  });
  if (onProgress) onProgress(); // 简化：无逐文件进度
  return parse(res);
}
