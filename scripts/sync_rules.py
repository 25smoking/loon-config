#!/usr/bin/env python3
"""
Auto-sync & normalize upstream proxy rule lists into clean iOS Loon native .list files.
Upstreams (all daily/actively maintained):
  - Repcz/Tool (branch X, native Loon rules)
  - TG-Twilight/AWAvenue-Ads-Rule (domestic app ad-blocking)
  - MetaCubeX/meta-rules-dat (branch meta, geosite domain lists)
"""

import ipaddress
import os
import re
import ssl
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
RULES_DIR = ROOT / 'rules'

REPCZ = 'https://raw.githubusercontent.com/Repcz/Tool/X/Loon/Rules'
METACUBEX = 'https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/meta/geo'
AWAVENUE = 'https://raw.githubusercontent.com/TG-Twilight/AWAvenue-Ads-Rule/main/Filters/AWAvenue-Ads-Rule-Surge-RULE-SET.list'

# Custom rules carried over from user's Bettbox / Mihomo setup
CUSTOM_ADBLOCK = [
    # 国内大厂 HTTPDNS 域名（防止绕过域名去广告）
    'DOMAIN,httpdns.alicdn.com',
    'DOMAIN,httpdns-api.aliyuncs.com',
    'DOMAIN,httpdns-sc.aliyuncs.com',
    'DOMAIN,httpdns.meituan.com',
    'DOMAIN,httpdns.baidu.com',
    'DOMAIN,httpsdns.baidu.com',
    'DOMAIN,httpdns.baidubce.com',
    'DOMAIN,httpdns.bilivideo.com',
    'DOMAIN,httpdns.c.cdnhwc2.com',
    'DOMAIN,httpdns.push.oppomobile.com',
    'DOMAIN,httpdns.volcengineapi.com',
    'DOMAIN,doh.iqiyi.com',
    'DOMAIN,lofter.httpdns.c.163.com',
    'DOMAIN,music.httpdns.c.163.com',
    # 国内大厂内置 HTTPDNS 纯 IP 端点（不影响 223.5.5.5 / 119.29.29.29 / 1.12.12.12）
    'IP-CIDR,203.107.1.0/24,no-resolve',
    'IP-CIDR,119.29.29.98/31,no-resolve',
    'IP-CIDR,180.76.76.112/32,no-resolve',
    'IP-CIDR,180.76.76.200/32,no-resolve',
    # 屏蔽哔哩哔哩 PCDN（防卡顿与偷跑上传）
    'DOMAIN-SUFFIX,mcdn.bilivideo.com',
    'DOMAIN-SUFFIX,mcdn.bilivideo.cn',
    'DOMAIN-SUFFIX,szbdyd.com',
    'DOMAIN-SUFFIX,edge.mountaintoys.cn',
    'DOMAIN-SUFFIX,h2.smtcdns.net',
]

CUSTOM_DIRECT_CN = [
    'DOMAIN,fsend.cn',
    'DOMAIN,international-gfe.download.nvidia.com',
    'DOMAIN-SUFFIX,ctaiot.com',
]

CUSTOM_AI = [
    'DOMAIN,cdn.usefathom.com',
    'DOMAIN-SUFFIX,intercom.io',
    'DOMAIN-SUFFIX,intercomcdn.com',
    'DOMAIN-SUFFIX,githubcopilot.com',
    'DOMAIN,copilot-proxy.githubusercontent.com',
]

CUSTOM_EMBY = [
    'DOMAIN-SUFFIX,mb3admin.com',
    'DOMAIN-SUFFIX,nubebelle.com',
    'DOMAIN-KEYWORD,emby',
]

CUSTOM_PREVENT_DNS_LEAKS = [
    'DOMAIN-SUFFIX,ip.net.coffee',
    'DOMAIN-SUFFIX,browserleaks.com',
    'DOMAIN-SUFFIX,ipleak.net',
    'DOMAIN-SUFFIX,dnsleaktest.com',
    'DOMAIN-SUFFIX,dnscheck.tools',
    'DOMAIN-SUFFIX,browserscan.net',
    'DOMAIN-SUFFIX,whoer.net',
]

# Rule targets: name -> config dict
TARGETS = {
    'LAN': {
        'desc': '局域网与私有网段直连（强制 no-resolve）',
        'sources': [
            ('loon', f'{REPCZ}/Lan.list'),
        ],
        'extra': [
            'IP-CIDR,100.64.0.0/10,no-resolve',
            'IP-CIDR6,fc00::/7,no-resolve',
            'IP-CIDR6,fe80::/10,no-resolve',
        ],
        'force_no_resolve': True,
    },
    'AdBlock': {
        'desc': '秋风去广告 + Repcz Reject + MetaCubeX ads + 防国内HTTPDNS + B站PCDN屏蔽',
        'sources': [
            ('loon', AWAVENUE),
            ('loon', f'{REPCZ}/Reject.list'),
            ('meta_domain', f'{METACUBEX}/geosite/category-ads-all.list'),
        ],
        'extra': CUSTOM_ADBLOCK,
        'force_no_resolve': True,
    },
    'Prevent_DNS_Leaks': {
        'desc': 'DNS 泄露检测与 IP 检测站优先走代理（防触发本地 GEOIP 解析）',
        'sources': [
            ('loon', f'{REPCZ}/Prevent_DNS_Leaks.list'),
        ],
        'extra': CUSTOM_PREVENT_DNS_LEAKS,
    },
    'DirectCN': {
        'desc': '国内域名、AppleCN、游戏下载、群晖、Nvidia与个人直连',
        'sources': [
            ('loon', f'{REPCZ}/Direct.list'),
            ('loon', f'{REPCZ}/AppleCN.list'),
            ('loon', f'{REPCZ}/DownloadCDN_CN.list'),
            ('loon', f'{REPCZ}/ChinaDomain.list'),
            ('meta_domain', f'{METACUBEX}/geosite/category-games@cn.list'),
            ('meta_domain', f'{METACUBEX}/geosite/synology.list'),
            ('meta_domain', f'{METACUBEX}/geosite/nvidia@cn.list'),
            ('meta_domain', f'{METACUBEX}/geosite/microsoft@cn.list'),
        ],
        'extra': CUSTOM_DIRECT_CN,
    },
    'AI': {
        'desc': '海外 AI 服务（排在 Google / Microsoft 之前防抢匹配）',
        'sources': [
            ('loon', f'{REPCZ}/AI.list'),
            ('loon', f'{REPCZ}/OpenAI.list'),
            ('loon', f'{REPCZ}/Claude.list'),
            ('loon', f'{REPCZ}/xAI.list'),
            ('meta_domain', f'{METACUBEX}/geosite/category-ai-!cn.list'),
        ],
        'extra': CUSTOM_AI,
        'exclude_exact': {'DOMAIN,api.github.com'},
    },
    'YouTube': {
        'desc': 'YouTube 视频平台',
        'sources': [
            ('loon', f'{REPCZ}/YouTube.list'),
        ],
    },
    'Google': {
        'desc': 'Google 服务（含 Google 核心域名与 IP）',
        'sources': [
            ('loon', f'{REPCZ}/Google.list'),
            ('meta_domain', f'{METACUBEX}/geosite/googlefcm.list'),
        ],
    },
    'GitHub': {
        'desc': 'GitHub 代码托管平台',
        'sources': [
            ('loon', f'{REPCZ}/Github.list'),
            ('meta_domain', f'{METACUBEX}/geosite/github.list'),
        ],
    },
    'Microsoft': {
        'desc': 'Microsoft 与 OneDrive 服务',
        'sources': [
            ('loon', f'{REPCZ}/Microsoft.list'),
            ('loon', f'{REPCZ}/OneDrive.list'),
        ],
    },
    'Apple': {
        'desc': 'Apple 海外代理与媒体服务（国内部分已在 DirectCN 直连）',
        'sources': [
            ('loon', f'{REPCZ}/AppleProxy.list'),
            ('loon', f'{REPCZ}/AppleMedia.list'),
            ('loon', f'{REPCZ}/Apple.list'),
        ],
    },
    'Telegram': {
        'desc': 'Telegram 通讯（含域名与官方 IP 段）',
        'sources': [
            ('loon', f'{REPCZ}/Telegram.list'),
        ],
        'force_no_resolve': True,
    },
    'TikTok': {
        'desc': 'TikTok 短视频（独立分组避开香港节点锁区）',
        'sources': [
            ('loon', f'{REPCZ}/TikTok.list'),
        ],
    },
    'Social': {
        'desc': '海外社媒（Twitter/X、Facebook、Instagram、Reddit、Line）',
        'sources': [
            ('loon', f'{REPCZ}/Twitter.list'),
            ('loon', f'{REPCZ}/Facebook.list'),
            ('loon', f'{REPCZ}/Instagram.list'),
            ('loon', f'{REPCZ}/Reddit.list'),
            ('meta_domain', f'{METACUBEX}/geosite/line.list'),
        ],
    },
    'Streaming': {
        'desc': '国际流媒体（Netflix、Disney+、HBO、PrimeVideo、Bahamut）',
        'sources': [
            ('loon', f'{REPCZ}/Netflix.list'),
            ('loon', f'{REPCZ}/Disney.list'),
            ('loon', f'{REPCZ}/HBO.list'),
            ('loon', f'{REPCZ}/PrimeVideo.list'),
            ('loon', f'{REPCZ}/Bahamut.list'),
            ('loon', f'{REPCZ}/ProxyMedia.list'),
        ],
    },
    'Game': {
        'desc': '海外游戏平台（Steam、Epic、Nintendo、Xbox、EA、Blizzard）',
        'sources': [
            ('loon', f'{REPCZ}/Steam.list'),
            ('loon', f'{REPCZ}/Epic.list'),
            ('loon', f'{REPCZ}/Nintendo.list'),
            ('loon', f'{REPCZ}/Xbox.list'),
            ('loon', f'{REPCZ}/EA.list'),
            ('loon', f'{REPCZ}/Blizzard.list'),
            ('loon', f'{REPCZ}/Game.list'),
        ],
    },
    'Emby': {
        'desc': 'Emby 与 PikPak 影音网盘',
        'sources': [
            ('loon', f'{REPCZ}/Emby.list'),
            ('meta_domain', f'{METACUBEX}/geosite/category-emby.list'),
            ('meta_domain', f'{METACUBEX}/geosite/pikpak.list'),
        ],
        'extra': CUSTOM_EMBY,
    },
    'Spotify': {
        'desc': 'Spotify 音乐平台',
        'sources': [
            ('loon', f'{REPCZ}/Spotify.list'),
        ],
    },
    'Global': {
        'desc': '海外常见代理域名（含 Crypto、PayPal、Patreon、EHentai、GFW，在 GEOIP 前命中防本地查海外 DNS）',
        'sources': [
            ('loon', f'{REPCZ}/Proxy.list'),
            ('loon', f'{REPCZ}/ProxyGFW.list'),
            ('loon', f'{REPCZ}/Crypto.list'),
            ('loon', f'{REPCZ}/PayPal.list'),
            ('meta_domain', f'{METACUBEX}/geosite/patreon.list'),
            ('meta_domain', f'{METACUBEX}/geosite/ehentai.list'),
        ],
    },
    'ChinaIP': {
        'desc': '国内 IP 与 ASN 兜底直连',
        'sources': [
            ('loon', f'{REPCZ}/FILTER_REGION.list'),
            ('loon', f'{REPCZ}/ChinaASN.list'),
        ],
    },
}

LOON_ALLOWED_TYPES = {
    'DOMAIN', 'DOMAIN-SUFFIX', 'DOMAIN-KEYWORD',
    'IP-CIDR', 'IP-CIDR6', 'IP-ASN', 'GEOIP',
    'USER-AGENT', 'URL-REGEX',
}

DOMAIN_RE = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9\-_]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9\-_]*[A-Za-z0-9])?)*$')

CTX = ssl.create_default_context()


def fetch_text(url: str) -> str:
    req = Request(url, headers={'User-Agent': 'loon-config-sync/1.0'})
    with urlopen(req, timeout=25, context=CTX) as resp:
        if resp.status != 200:
            raise RuntimeError(f'HTTP {resp.status} for {url}')
        return resp.read().decode('utf-8', errors='replace')


def normalize_loon_line(raw: str, force_no_resolve: bool = False):
    line = raw.strip()
    if not line or line.startswith(('#', ';', '//')):
        return None
    # Strip inline comments unless URL-REGEX
    if not line.upper().startswith('URL-REGEX,'):
        for marker in (' #', ' //', '\t#'):
            if marker in line:
                line = line.split(marker, 1)[0].strip()

    parts = [p.strip() for p in line.split(',')]
    rtype = parts[0].upper()
    if rtype not in LOON_ALLOWED_TYPES:
        return None
    if len(parts) < 2 or not parts[1]:
        return None

    val = parts[1]
    if rtype in ('DOMAIN', 'DOMAIN-SUFFIX'):
        val = val.lower().lstrip('.')
        if '*' in val or not val:
            return None
        return f'{rtype},{val}'

    if rtype == 'DOMAIN-KEYWORD':
        return f'{rtype},{val.lower()}'

    if rtype in ('IP-CIDR', 'IP-CIDR6'):
        try:
            net = ipaddress.ip_network(val, strict=False)
            norm_type = 'IP-CIDR6' if net.version == 6 else 'IP-CIDR'
            has_nr = force_no_resolve or any(p.lower() == 'no-resolve' for p in parts[2:])
            return f'{norm_type},{net.compressed},no-resolve' if has_nr else f'{norm_type},{net.compressed}'
        except ValueError:
            return None

    if rtype == 'IP-ASN':
        has_nr = force_no_resolve or any(p.lower() == 'no-resolve' for p in parts[2:])
        return f'IP-ASN,{val},no-resolve' if has_nr else f'IP-ASN,{val}'

    if rtype == 'GEOIP':
        has_nr = any(p.lower() == 'no-resolve' for p in parts[2:])
        return f'GEOIP,{val.upper()},no-resolve' if has_nr else f'GEOIP,{val.upper()}'

    # USER-AGENT / URL-REGEX
    return f'{rtype},{",".join(parts[1:])}'


def normalize_meta_domain_line(raw: str):
    line = raw.strip()
    if not line or line.startswith(('#', ';', '//')):
        return None
    if line.startswith('+.'):
        dom = line[2:].strip().lower()
        if '*' not in dom and DOMAIN_RE.match(dom):
            return f'DOMAIN-SUFFIX,{dom}'
        return None
    if line.startswith('.'):
        dom = line[1:].strip().lower()
        if '*' not in dom and DOMAIN_RE.match(dom):
            return f'DOMAIN-SUFFIX,{dom}'
        return None
    if line.startswith('*.'):
        dom = line[2:].strip().lower()
        if '*' not in dom and DOMAIN_RE.match(dom):
            return f'DOMAIN-SUFFIX,{dom}'
        return None
    if '*' in line:
        return None
    dom = line.lower()
    if DOMAIN_RE.match(dom):
        return f'DOMAIN,{dom}'
    return None


def dedupe_and_sort(rules):
    # If DOMAIN-SUFFIX,example.com exists, drop redundant DOMAIN,example.com
    suffixes = {r.split(',', 1)[1] for r in rules if r.startswith('DOMAIN-SUFFIX,')}
    cleaned = []
    seen = set()
    for r in rules:
        if r in seen:
            continue
        if r.startswith('DOMAIN,'):
            dom = r.split(',', 1)[1]
            if dom in suffixes:
                continue
        seen.add(r)
        cleaned.append(r)

    order = {
        'DOMAIN': 1,
        'DOMAIN-SUFFIX': 2,
        'DOMAIN-KEYWORD': 3,
        'URL-REGEX': 4,
        'USER-AGENT': 5,
        'IP-CIDR': 6,
        'IP-CIDR6': 7,
        'IP-ASN': 8,
        'GEOIP': 9,
    }
    cleaned.sort(key=lambda x: (order.get(x.split(',', 1)[0], 99), x))
    return cleaned


def main():
    RULES_DIR.mkdir(parents=True, exist_ok=True)

    # Collect unique URLs to fetch concurrently
    all_urls = {url for cfg in TARGETS.values() for _, url in cfg['sources']}
    fetched = {}
    print(f'Fetching {len(all_urls)} upstream rule files...')
    with ThreadPoolExecutor(max_workers=10) as ex:
        fut_map = {ex.submit(fetch_text, u): u for u in sorted(all_urls)}
        for fut in as_completed(fut_map):
            u = fut_map[fut]
            fetched[u] = fut.result()

    total_rules = 0
    for name, cfg in TARGETS.items():
        force_nr = cfg.get('force_no_resolve', False)
        exclude_exact = cfg.get('exclude_exact', set())
        items = []

        for kind, url in cfg['sources']:
            text = fetched[url]
            for raw in text.splitlines():
                norm = normalize_loon_line(raw, force_nr) if kind == 'loon' else normalize_meta_domain_line(raw)
                if norm and norm not in exclude_exact:
                    items.append(norm)

        for raw in cfg.get('extra', []):
            norm = normalize_loon_line(raw, force_nr)
            if norm and norm not in exclude_exact:
                items.append(norm)

        final_rules = dedupe_and_sort(items)
        if not final_rules:
            raise RuntimeError(f'Rule set {name} produced 0 rules!')

        out_path = RULES_DIR / f'{name}.list'
        header = [
            f'# Rule Set: {name}',
            f'# Description: {cfg["desc"]}',
            f'# Total Rules: {len(final_rules)}',
            '',
        ]
        out_path.write_text('\n'.join(header + final_rules) + '\n', encoding='utf-8', newline='\n')
        total_rules += len(final_rules)
        print(f'  [OK] {name:18s} -> {len(final_rules):6d} rules ({out_path.stat().st_size // 1024:3d} KB)')

    print(f'Done! Generated {len(TARGETS)} rule files, {total_rules} total rules.')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        sys.exit(1)
