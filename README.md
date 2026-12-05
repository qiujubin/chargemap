# 充电站地图 ⚡

司机互助的充电站标记与评价地图。手机浏览器打开即可用：看到好的充电站标一针，写清楚
**品牌、功率、能不能刷企业账户、货车进不进得去**，一键跳高德/百度/腾讯/Apple 地图导航过去。

- **手机优先**：底部抽屉、大按钮、可添加到手机主屏幕（类 App 使用）
- **免登录可用**：打开就能标记、评价、传照片；注册登录只为署名，权限与匿名完全相同
- **电脑端维护**：宽屏自动变右侧面板 + 管理后台表格

## 功能

| 模块 | 说明 |
|---|---|
| 地图 | 高德 JS API 2.0，站点聚合标记（绿=企业账户可用，红=不可用，灰=不确定），筛选、本地搜索、按城市跳转 |
| 标记站点 | 拖动地图选点 → 自动识别地址 → 自动提示 60 米内重复 → 填品牌/功率/企业账户/货车限高等 |
| 评价 | 1-5 星 + 固定标签（企业账户可用/不可用、货车可进/进不去、要排队、有坏桩…）+ 照片（手机端自动压缩） |
| 信息保鲜 | 带「企业账户可用/不可用」「货车可进/进不去」「已关闭」标签的评价会自动更新站点信息并记确认时间 |
| 导航 | 高德（官方 URI，App/网页自动兜底）、百度、腾讯（scheme 失败自动落网页版）、iPhone 另有 Apple 地图；微信内提示"用浏览器打开" |
| 我的 | 登录/注册、收藏夹、我标记的、我的评价 |
| 管理 | 站点/评价/用户/修改记录表格 + 导出 Excel（仅管理员） |
| 安全 | 写操作限流、输入校验、上传图片服务端重转码、管理员初始密码走 .env |

## 快速开始（本机 / Windows）

```bat
copy .env.example .env
:: 编辑 .env：填高德 Key/安全密钥 与管理员密码
pip install -r requirements.txt
python run.py
```

打开 `http://127.0.0.1:8510`。手机连同一 WiFi 访问启动横幅里的局域网地址。

## 高德 Key 申请（必须做一次，需要两把 Key）

1. 打开 [lbs.amap.com](https://lbs.amap.com) 注册并完成**个人实名认证**（未认证配额为 0）
2. 控制台 → 应用管理 → 创建新应用
3. 应用里「添加 Key」**两次**：
   - 服务平台选 **Web端(JS API)** → 得到 **Key + 安全密钥** → 填 `.env` 的 `AMAP_KEY` / `AMAP_SECRET`
   - 服务平台选 **Web服务** → 得到 **Key** → 填 `.env` 的 `AMAP_WEB_KEY`（选点时的搜索/地址识别用它，平台必须匹配）
4. 重启服务。网页域名白名单**留空**即可（用 IP 访问）
5. 两把 Key 挂在同一个应用下，共享账号月配额；安全密钥只存在服务器，不进浏览器

**额度提醒（2025-05 新计费，个人认证免费额度按月）**：地图加载 150 万次/月（用不完）；
逆地理/IP 定位 15 万次/月；**搜索/输入提示仅 5,000 次/月**——本项目已做缓存 + 月度计数，
到 `SEARCH_MONTHLY_CAP`（默认 4500）自动停用搜索提示。**不要在高德账户里存余额**，防止超额被自动扣费。

## 服务器部署（OpenCloudOS / 任意 Linux）

### 方式一：venv + systemd（推荐，与冷运评分一致）

```bash
cd /opt && git clone <你的仓库> chargemap && cd chargemap
cp .env.example .env && vim .env          # 填高德 Key 与管理员密码
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp deploy/chargemap.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now chargemap
curl http://127.0.0.1:8510/api/now        # 验证
```

云服务器**安全组**放行 TCP 8510。升级：`git pull && systemctl restart chargemap`（data/ 不在 git 里，绝不碰数据）。

### 方式二：Docker

```bash
cd /opt/chargemap && vim .env
docker compose up -d --build
docker compose logs -f
```

### 备份

数据库每日自动快照到 `data/backups/`（保留 30 份）；手动备份 = 拷贝 `data/chargemap.db`。
照片在 `data/photos/`，一并备份即可。

## 常见问题

- **微信里打不开导航？** 微信官方禁止网页唤起任意 App。页面会提示司机点右上角「···」→「在浏览器打开」。
- **网页里定位不准/不能定位？** 手机浏览器只允许 HTTPS 页面用 GPS。当前用 IP 估算到城市级；
  以后绑域名 + HTTPS（如 Caddy 自动证书）后自动变成精确 GPS，代码无需改动。
- **搜索提示停用？** 月度搜索额度保护触发，次月 1 号自动恢复；也可调大 `.env` 的 `SEARCH_MONTHLY_CAP`。
- **忘记管理员密码？** 服务器上直接改库：`sqlite3 data/chargemap.db "UPDATE users SET password_hash='' WHERE username='admin'"` 后重启（空 hash 启动时若 users 表只有这一行会重建——更简单的方式：删掉该行重启，会用 .env 里的 ADMIN_PASSWORD 重新创建）。

## 目录结构

```
run.py                 启动入口（端口 8510）
app/config.py          配置（.env 优先）
app/db.py              建表/连接/每日备份
app/auth.py            匿名会话 + 注册登录 + 限流
app/amap_proxy.py      高德安全密钥代理（含搜索额度保护）
app/main.py            全部 API
app/static/            前端（原生 JS，无构建步骤）
data/                  数据库 + 照片 + 备份（gitignore，绝不入库）
deploy/chargemap.service  systemd 单元
tests/                 pytest 接口测试
```

## 测试

```bash
python -m pytest tests/ -q
```
