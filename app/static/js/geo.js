// 定位：HTTPS 下用高德浏览器定位（融合 GPS/网络/IP）；HTTP 下自动降级 IP 定位
import { ipLocate } from "./amap.js";

export async function locate(AMap) {
  if (window.isSecureContext && AMap) {
    try {
      return await new Promise((resolve, reject) => {
        AMap.plugin("AMap.Geolocation", () => {
          const geo = new AMap.Geolocation({
            enableHighAccuracy: true,
            timeout: 8000,
            convert: true, // 返回高德坐标（GCJ-02）
          });
          geo.getCurrentPosition((status, result) => {
            if (status === "complete" && result.position) {
              resolve({
                lng: result.position.getLng(),
                lat: result.position.getLat(),
                precise: result.location_type !== "ip",
              });
            } else {
              reject(new Error(result.message || "定位失败"));
            }
          });
        });
      });
    } catch { /* 落到 IP 定位 */ }
  }
  return ipLocate();
}
