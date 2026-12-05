# -*- coding: utf-8 -*-
"""充电站地图 · 启动入口：端口探测 + 横幅 + uvicorn。"""
import socket
import sys


def lan_ips():
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.append(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    return ips or ["127.0.0.1"]


def check_port_free(host, port):
    """Windows 允许启动后再绑定同端口造成静默打架，先探测一次。"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if sys.platform == "win32":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind((host, port))
        s.close()
    except OSError:
        print("  端口 %d 已被占用：可能已有一个实例在运行，或换一个端口（.env 里 CHARGEMAP_PORT）。" % port)
        sys.exit(1)


def main():
    from app import config
    check_port_free(config.HOST, config.PORT)

    import uvicorn
    print("=" * 56, flush=True)
    print("  充电站地图 · 司机共享充电站指南 已启动", flush=True)
    print("  本机访问:   http://127.0.0.1:%d" % config.PORT, flush=True)
    for ip in lan_ips():
        print("  局域网访问: http://%s:%d  （手机连同一 WiFi 可开）" % (ip, config.PORT), flush=True)
    if not config.AMAP_KEY:
        print("  提示: 尚未配置高德 Key，地图不可用；复制 .env.example 为 .env 填写。", flush=True)
    print("  按 Ctrl+C 停止服务", flush=True)
    print("=" * 56, flush=True)
    uvicorn.run("app.main:app", host=config.HOST, port=config.PORT, log_level="warning")


if __name__ == "__main__":
    main()
