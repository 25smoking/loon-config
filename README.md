# Loon 个人深度定制配置（纯加密 DNS + 每日自动同步上游）

自用 iOS **Loon 3.2+** 配置文件与自动同步规则仓库，不含任何个人机场订阅与凭证。

## 一键导入链接（Loon 配置 URL）

```text
https://raw.githubusercontent.com/25smoking/loon-config/main/Loon.lcf
```

### iOS Loon 使用步骤
1. 打开 **Loon** → 点击顶部当前配置名进入配置管理 → 点击右上角 **`+`** → **`从 URL 下载配置`**。
2. 粘贴上方 `Loon.lcf` 链接下载并切换启用。
3. 在 **`配置 → 节点 → 订阅`** 中添加你自己的机场订阅（不要写入公开仓库）。
4. 切到 **`配置 → 规则`** 确认远程规则拉取完成，重启一次 Loon 开关刷新 DNS 缓存即可生效。

---

## 核心设计亮点

- **纯 IP 加密 DNS（零 `system` 明文泄露）**：
  - 彻底移除 `dns-server = system`，仅使用纯 IP 加密通道 `doh-server`（阿里 `223.5.5.5` / 腾讯 `1.12.12.12`）与 `doh3-server`，防止运营商明文窥探与 DNS 劫持。
  - 关闭 IPv6 虚拟网卡 + 禁用 STUN，避免双栈 IPv6 与 WebRTC 旁路泄露。
- **严谨的分流优先级**：
  1. `LAN` 局域网与私有网段直连（`no-resolve`）
  2. `AdBlock` 提权至国内直连之前（**秋风去广告 + Repcz Reject + MetaCubeX ads + 18 条防国内 App HTTPDNS + B站 PCDN 屏蔽**）
  3. `Prevent_DNS_Leaks` 探测站直走代理
  4. `AI` 置顶（排在国内直连 / Google / Microsoft 之前，防止 Trae、Coze、Gemini、Copilot 被抢匹配，默认走 `美国`）
  5. `DirectCN` 国内直连（含 `AppleCN`、游戏国内下载、群晖、Nvidia@CN、`fsend.cn`、`ctaiot.com`）
  6. 精选 14 组分流（`AI`、`YouTube`、`Google`、`GitHub`、`Microsoft`、`Apple`、`Telegram`、`TikTok`、`社媒`、`流媒体`、`游戏`、`Emby`、`Spotify`、`AdBlock`）
  7. `Global` 海外通用域名提前于 IP 规则匹配，避免海外站点触发本地 DNS 查询
  8. `ChinaIP` 国内 IP / ASN 兜底直连 → `FINAL 漏网之鱼`
- **智能节点筛选与防偷跑流量**：
  - 自动测速组（`自动选择` 及五大地区 `-自动`）默认排除 **2x 及以上高倍率节点** 与垃圾公告提示节点。
  - 独立提供 **家宽节点 / 低倍率节点 / 高倍率节点 / 其他地区** 策略组。
- **全自动每日更新上游**：
  - GitHub Actions 每天北京时间 `04:00` 自动运行 [`scripts/sync_rules.py`](scripts/sync_rules.py)，拉取 [`Repcz/Tool`](https://github.com/Repcz/Tool)、[`TG-Twilight/AWAvenue-Ads-Rule`](https://github.com/TG-Twilight/AWAvenue-Ads-Rule) 与 [`MetaCubeX/meta-rules-dat`](https://github.com/MetaCubeX/meta-rules-dat)，标准化去重为 Loon 原生 `.list` 并在有变更时自动提交。
  - 也可在仓库 **Actions** 页面点击 **Run workflow** 手动立即同步。

## 如何自定义私藏规则

- **临时快速加一条**：直接在 Loon App 本地 `[Rule]` 里添加（优先级高于远程规则）。
- **长期托管同步**：修改 `scripts/sync_rules.py` 顶部的 `CUSTOM_ADBLOCK` / `CUSTOM_DIRECT_CN` / `CUSTOM_AI` / `CUSTOM_EMBY`，提交后手动触发一次 Actions 即可生效。
