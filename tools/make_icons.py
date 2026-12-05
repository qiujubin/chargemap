# -*- coding: utf-8 -*-
"""一次性生成 PWA 图标（192/512/180）。改完图标样式重跑即可：python tools/make_icons.py"""
import os
from PIL import Image, ImageDraw

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, "app", "static", "icons")
os.makedirs(OUT, exist_ok=True)

# 64 格 lightning 矢量路径，按尺寸缩放
BOLT = [(36, 8), (19, 36), (30, 36), (26, 56), (46, 26), (33, 26)]


def make(size):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=int(size * 0.24), fill=(0, 166, 81, 255))
    pts = [(x * size / 64, y * size / 64) for x, y in BOLT]
    d.polygon(pts, fill=(255, 255, 255, 255))
    return img


for s, name in [(512, "icon-512.png"), (192, "icon-192.png"), (180, "icon-180.png")]:
    make(s).save(os.path.join(OUT, name))
    print("ok", name)
