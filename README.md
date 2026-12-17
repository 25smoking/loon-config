# Loon 个人深度定制配置（纯加密 DNS + 同源 AIsouler/MyClash 架构 + 每日自动同步）

自用 iOS **Loon 3.2.3+** 配置文件与自动同步规则仓库，不含任何个人机场订阅与凭证。

## 一键导入链接（Loon 配置 URL）

```text
https://raw.githubusercontent.com/25smoking/loon-config/main/Loon.lcf
```

### iOS Loon 使用步骤
1. 打开 **Loon** → 点击顶部当前配置名进入配置管理 → 点击右上角 **`+`** → **`从 URL 下载配置`**。
2. 粘贴上方 `Loon.lcf` 链接下载并切换启用（若已导入，直接在配置页下拉更新即可）。
3. 在 **`配置 → 节点 → 订阅`** 中添加你自己的机场订阅（不要写入公开仓库）。
4. 切到 **`配置 → 规则`** 刷新一次远程规则，重启 Loon 主开关刷新 DNS 缓存即可生效。

---

## 核心架构与设计细节

- **纯 IP 加密 DNS（零 `system` 明文泄露，无任何应试探测白名单）**：
  - 移除 `dns-server = system`（Loon 官方机制：不配置 `dns-server` 即完全禁用明文 UDP 53 与系统运营商 DNS），启用 **4 家异构大厂纯 IP 加密通道**：阿里云 HTTP/3（`h3://223.5.5.5/dns-query`）、腾讯云 DNSPod（`https://1.12.12.12/dns-query`）、360 联通骨干安全 DNS（`https://123.125.81.6/dns-query`）、IBM Quad9 ECS 版（`https://9.9.9.11/dns-query`，支持国内就近 CDN）。
  - `disconnect-on-policy-change = false` + `interval = 1800`（30 分钟低频后台测速），保障日常长连接不断流、低功耗无感运行。
  - `ip-mode = v4-only` + `ipv6-vif = off` + `disable-stun = true`，阻断双栈 IPv6 与 WebRTC STUN 旁路泄露。
  - `#1 ~ #17` 规则集内所有 IP 规则均强制携带 `no-resolve`，在命中 `#17 Global (geolocation-!cn)` 之前**零提前 DNS 解析**。
- **100% 纯正 `MetaCubeX/meta-rules-dat` + `TG-Twilight/AWAvenue-Ads-Rule` 上游（与 `AIsouler/MyClash` 同源）**：
  1. `LAN` 局域网与私有网段直连（`no-resolve`）
  2. `AdBlock` 提权至国内直连之前（**秋风去广告 + MetaCubeX category-ads-all + B站下行 PCDN 屏蔽**，零误杀国内视频；防国内 App HTTPDNS 与广告联盟 SDK 交由内置置顶插件 `Block_HTTPDNS.lpx` + `BlockAdvertisers.lpx` 原生处理）
  3. `AI` 置顶（排在 `DirectCN` / `Google` / `Microsoft` 之前，防 Gemini、Copilot 等被抢匹配，默认 `美国`）
  4. `DirectCN` 国内直连（`geolocation-cn` + 游戏国服下载 CDN + 群晖 + Nvidia@CN + Apple@CN + Microsoft@CN + Google FCM 推送 + `fsend.cn` / `ctaiot.com`）
  5. 精选 14 组分流（`GitHub` 与 `游戏` 排在 `Microsoft` 前防 Xbox/Bethesda/Steam云存档被吞，`Spotify` 排在 `流媒体` 前防被吞，`Apple` 在 iOS 默认 `DIRECT` 省流量保推送并支持一键切代理）
  6. `Global`（`geolocation-!cn` + Crypto/PayPal/Patreon/EHentai）先于 `GEOIP` 命中海外域名
  7. `ChinaIP`（调用内置高速二进制 MMDB `GEOIP,CN` 兜底未知国内站点）→ `FINAL 漏网之鱼`
- **无环 DAG 策略组 + 100% 不重不漏节点筛选**：
  - `自动选择` 及五大地区 `-自动` 测速组使用 `http://www.gstatic.com/generate_204`，并自动剔除 **2x+ 高倍率节点**、**垃圾公告提示节点** 与 **大陆回国节点**。
  - 精准处理 `[香港中转] / [香港BGP]` 与 `隧道-他国` 命名，五大地区 + `其他地区` 对海外节点实现不重不漏划分，且所有策略组均带非空回退兜底。
- **全自动每日跟随上游同步**：
  - GitHub Actions 每天北京时间 `04:00` 自动运行 [`scripts/sync_rules.py`](scripts/sync_rules.py)，拉取上游标准化去重并消除跨文件冗余，有变更时自动提交。
