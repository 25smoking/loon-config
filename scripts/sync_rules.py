#!/usr/bin/env python3
"""
Auto-sync & normalize upstream proxy rule lists into clean iOS Loon native .list files.
Upstreams (100% aligned with AIsouler/MyClash & Bettbox, daily updated):
  - MetaCubeX/meta-rules-dat (branch meta: geosite & geoip)
  - TG-Twilight/AWAvenue-Ads-Rule (domestic app ad-blocking, zero false-positive)
"""

import ipaddress
import re
import ssl
import sys
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
RULES_DIR = ROOT / 'rules'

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
    'DOMAIN-SUFFIX,cn',
    'DOMAIN,fsend.cn',
    'DOMAIN,international-gfe.download.nvidia.com',
    'DOMAIN-SUFFIX,ctaiot.com',
    # Google FCM 推送直连（保障国内通知及时到达）
    'DOMAIN,mtalk.google.com',
    'DOMAIN,alt1-mtalk.google.com',
    'DOMAIN,alt2-mtalk.google.com',
    'DOMAIN,alt3-mtalk.google.com',
    'DOMAIN,alt4-mtalk.google.com',
    'DOMAIN,alt5-mtalk.google.com',
    'DOMAIN,alt6-mtalk.google.com',
    'DOMAIN,alt7-mtalk.google.com',
    'DOMAIN,alt8-mtalk.google.com',
]

CUSTOM_AI = [
    'DOMAIN,cdn.usefathom.com',
    'DOMAIN-SUFFIX,intercom.io',
    'DOMAIN-SUFFIX,intercomcdn.com',
    'DOMAIN-SUFFIX,antigravity.google',
    'DOMAIN-SUFFIX,antigravity-unleash.goog',
]

CUSTOM_EMBY = [
    'DOMAIN-SUFFIX,mb3admin.com',
    'DOMAIN-SUFFIX,nubebelle.com',
    'DOMAIN-KEYWORD,emby',
]

# Ordered strictly in Loon [Remote Rule] evaluation order!
# Every IP rule in #1..#17 is enforced with `no-resolve` so NO premature local DNS query occurs before #18 ChinaIP.
TARGETS = OrderedDict([
    ('LAN', {
        'desc': '局域网与私有地址直连（no-resolve）',
        'sources': [
            ('meta_domain', f'{METACUBEX}/geosite/private.list'),
            ('meta_ip', f'{METACUBEX}/geoip/private.list'),
        ],
        'force_no_resolve': True,
    }),
    ('AdBlock', {
        'desc': '秋风去广告 + MetaCubeX category-ads-all + 防国内HTTPDNS + B站PCDN屏蔽',
        'sources': [
            ('loon', AWAVENUE),
            ('meta_domain', f'{METACUBEX}/geosite/category-ads-all.list'),
            ('meta_domain', f'{METACUBEX}/geosite/category-ads.list'),
        ],
        'extra': CUSTOM_ADBLOCK,
        'force_no_resolve': True,
    }),
    ('AI', {
        'desc': '海外 AI 服务（置于国内直连、Google、Microsoft 之前防抢匹配）',
        'sources': [
            ('meta_domain', f'{METACUBEX}/geosite/category-ai-!cn.list'),
        ],
        'extra': CUSTOM_AI,
        'force_no_resolve': True,
    }),
    ('DirectCN', {
        'desc': '国内域名直连（geolocation-cn + 游戏国服CDN + 群晖 + Nvidia@CN + Apple@CN + Microsoft@CN）',
        'sources': [
            ('meta_domain', f'{METACUBEX}/geosite/geolocation-cn.list'),
            ('meta_domain', f'{METACUBEX}/geosite/category-games@cn.list'),
            ('meta_domain', f'{METACUBEX}/geosite/synology.list'),
            ('meta_domain', f'{METACUBEX}/geosite/nvidia@cn.list'),
            ('meta_domain', f'{METACUBEX}/geosite/apple@cn.list'),
            ('meta_domain', f'{METACUBEX}/geosite/microsoft@cn.list'),
        ],
        'extra': CUSTOM_DIRECT_CN,
        'force_no_resolve': True,
    }),
    ('YouTube', {
        'desc': 'YouTube 视频平台',
        'sources': [
            ('meta_domain', f'{METACUBEX}/geosite/youtube.list'),
        ],
        'force_no_resolve': True,
    }),
    ('Google', {
        'desc': 'Google 服务（核心域名 + 公共 DNS IP）',
        'sources': [
            ('meta_domain', f'{METACUBEX}/geosite/google.list'),
            ('meta_domain', f'{METACUBEX}/geosite/googlefcm.list'),
        ],
        'extra': [
            'IP-CIDR,8.8.8.8/32,no-resolve',
            'IP-CIDR,8.8.4.4/32,no-resolve',
        ],
        'strip_earlier_duplicates': True,
        'force_no_resolve': True,
    }),
    ('GitHub', {
        'desc': 'GitHub 代码托管平台（置于 Microsoft 之前防被吞）',
        'sources': [
            ('meta_domain', f'{METACUBEX}/geosite/github.list'),
        ],
        'force_no_resolve': True,
    }),
    ('Game', {
        'desc': '海外游戏平台（Steam、Epic、Nintendo、Xbox、Blizzard、EA；置于 Microsoft 前防 Xbox/Bethesda/Steam云存档被吞）',
        'sources': [
            ('meta_domain', f'{METACUBEX}/geosite/steam.list'),
            ('meta_domain', f'{METACUBEX}/geosite/epicgames.list'),
            ('meta_domain', f'{METACUBEX}/geosite/nintendo.list'),
            ('meta_domain', f'{METACUBEX}/geosite/xbox.list'),
            ('meta_domain', f'{METACUBEX}/geosite/blizzard.list'),
            ('meta_domain', f'{METACUBEX}/geosite/ea.list'),
        ],
        'strip_earlier_duplicates': True,
        'force_no_resolve': True,
    }),
    ('Microsoft', {
        'desc': 'Microsoft 海外服务（国内部分已在 DirectCN 直连）',
        'sources': [
            ('meta_domain', f'{METACUBEX}/geosite/microsoft.list'),
        ],
        'strip_earlier_duplicates': True,
        'force_no_resolve': True,
    }),
    ('Apple', {
        'desc': 'Apple 全球域名（apple@cn 已在 DirectCN 直连，此组在 iOS 默认直连并支持一键切代理）',
        'sources': [
            ('meta_domain', f'{METACUBEX}/geosite/apple.list'),
        ],
        'strip_earlier_duplicates': True,
        'force_no_resolve': True,
    }),
    ('Telegram', {
        'desc': 'Telegram 通讯（域名 + 官方 IP 段 no-resolve）',
        'sources': [
            ('meta_domain', f'{METACUBEX}/geosite/telegram.list'),
            ('meta_ip', f'{METACUBEX}/geoip/telegram.list'),
        ],
        'force_no_resolve': True,
    }),
    ('TikTok', {
        'desc': 'TikTok 海外短视频（独立分组避开香港锁区）',
        'sources': [
            ('meta_domain', f'{METACUBEX}/geosite/tiktok.list'),
        ],
        'force_no_resolve': True,
    }),
    ('Social', {
        'desc': '海外社媒（Twitter/X、Meta/Facebook、Instagram、Reddit、Line）',
        'sources': [
            ('meta_domain', f'{METACUBEX}/geosite/twitter.list'),
            ('meta_domain', f'{METACUBEX}/geosite/meta.list'),
            ('meta_domain', f'{METACUBEX}/geosite/instagram.list'),
            ('meta_domain', f'{METACUBEX}/geosite/reddit.list'),
            ('meta_domain', f'{METACUBEX}/geosite/line.list'),
            ('meta_ip', f'{METACUBEX}/geoip/twitter.list'),
            ('meta_ip', f'{METACUBEX}/geoip/facebook.list'),
        ],
        'force_no_resolve': True,
    }),
    ('Spotify', {
        'desc': 'Spotify 音乐平台（置于通用流媒体之前避免被吞）',
        'sources': [
            ('meta_domain', f'{METACUBEX}/geosite/spotify.list'),
        ],
        'force_no_resolve': True,
    }),
    ('Emby', {
        'desc': 'Emby 与 PikPak 影音网盘',
        'sources': [
            ('meta_domain', f'{METACUBEX}/geosite/category-emby.list'),
            ('meta_domain', f'{METACUBEX}/geosite/pikpak.list'),
        ],
        'extra': CUSTOM_EMBY,
        'force_no_resolve': True,
    }),
    ('Streaming', {
        'desc': '国际流媒体（Netflix、Disney+、HBO、PrimeVideo、Bahamut）',
        'sources': [
            ('meta_domain', f'{METACUBEX}/geosite/netflix.list'),
            ('meta_domain', f'{METACUBEX}/geosite/disney.list'),
            ('meta_domain', f'{METACUBEX}/geosite/hbo.list'),
            ('meta_domain', f'{METACUBEX}/geosite/primevideo.list'),
            ('meta_domain', f'{METACUBEX}/geosite/bahamut.list'),
            ('meta_ip', f'{METACUBEX}/geoip/netflix.list'),
        ],
        'strip_earlier_duplicates': True,
        'force_no_resolve': True,
    }),
    ('Global', {
        'desc': '海外通用代理域名（geolocation-!cn + Crypto + PayPal + Patreon + EHentai，先于 GEOIP 命中）',
        'sources': [
            ('meta_domain', f'{METACUBEX}/geosite/geolocation-!cn.list'),
            ('meta_domain', f'{METACUBEX}/geosite/category-cryptocurrency.list'),
            ('meta_domain', f'{METACUBEX}/geosite/paypal.list'),
            ('meta_domain', f'{METACUBEX}/geosite/patreon.list'),
            ('meta_domain', f'{METACUBEX}/geosite/ehentai.list'),
        ],
        'strip_earlier_duplicates': True,
        'force_no_resolve': True,
    }),
    ('ChinaIP', {
        'desc': '国内 IP 归属地兜底直连（调用 Loon 内置高速二进制 MMDB，唯一允许触发解析的国内兜底项）',
        'sources': [],
        'extra': ['GEOIP,CN'],
        'force_no_resolve': False,
    }),
])

LOON_ALLOWED_TYPES = {
    'DOMAIN', 'DOMAIN-SUFFIX', 'DOMAIN-KEYWORD',
    'IP-CIDR', 'IP-CIDR6', 'IP-ASN', 'GEOIP',
    'USER-AGENT', 'URL-REGEX',
}

DOMAIN_RE = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9\-_]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9\-_]*[A-Za-z0-9])?)*$')
CTX = ssl.create_default_context()


def fetch_text(url: str) -> str:
    req = Request(url, headers={'User-Agent': 'loon-config-sync/2.0'})
    with urlopen(req, timeout=25, context=CTX) as resp:
        if resp.status != 200:
            raise RuntimeError(f'HTTP {resp.status} for {url}')
        return resp.read().decode('utf-8', errors='replace')


def normalize_loon_line(raw: str, force_no_resolve: bool = False):
    line = raw.strip()
    if not line or line.startswith(('#', ';', '//')):
        return None
    if not line.upper().startswith('URL-REGEX,'):
        for marker in (' #', ' //', '\t#'):
            if marker in line:
                line = line.split(marker, 1)[0].strip()

    parts = [p.strip() for p in line.split(',')]
    rtype = parts[0].upper()
    if rtype not in LOON_ALLOWED_TYPES or len(parts) < 2 or not parts[1]:
        return None

    val = parts[1]
    if rtype in ('DOMAIN', 'DOMAIN-SUFFIX'):
        val = val.lower().lstrip('.')
        if '*' in val or not DOMAIN_RE.match(val):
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
        has_nr = force_no_resolve or any(p.lower() == 'no-resolve' for p in parts[2:])
        return f'GEOIP,{val.upper()},no-resolve' if has_nr else f'GEOIP,{val.upper()}'

    return f'{rtype},{",".join(parts[1:])}'


def normalize_meta_domain_line(raw: str):
    line = raw.strip()
    if not line or line.startswith(('#', ';', '//')):
        return None
    for prefix in ('+.', '*.', '.'):
        if line.startswith(prefix):
            dom = line[len(prefix):].strip().lower()
            return f'DOMAIN-SUFFIX,{dom}' if ('*' not in dom and DOMAIN_RE.match(dom)) else None
    if '*' in line:
        return None
    dom = line.lower()
    return f'DOMAIN,{dom}' if DOMAIN_RE.match(dom) else None


def normalize_meta_ip_line(raw: str, force_no_resolve: bool = True):
    line = raw.strip()
    if not line or line.startswith(('#', ';', '//')):
        return None
    try:
        net = ipaddress.ip_network(line, strict=False)
        norm_type = 'IP-CIDR6' if net.version == 6 else 'IP-CIDR'
        return f'{norm_type},{net.compressed},no-resolve' if force_no_resolve else f'{norm_type},{net.compressed}'
    except ValueError:
        return None


def dedupe_and_sort(rules, covered_suffixes=None, covered_exact=None):
    suffixes = {r.split(',', 1)[1] for r in rules if r.startswith('DOMAIN-SUFFIX,')}
    if covered_suffixes:
        all_cov_suf = suffixes | covered_suffixes
    else:
        all_cov_suf = suffixes

    cleaned = []
    seen = set()
    for r in rules:
        if r in seen:
            continue
        if covered_exact and r in covered_exact:
            continue
        if r.startswith('DOMAIN,'):
            dom = r.split(',', 1)[1]
            # Drop DOMAIN,foo.bar.com if foo.bar.com or bar.com is already covered by DOMAIN-SUFFIX
            parts = dom.split('.')
            if any('.'.join(parts[i:]) in all_cov_suf for i in range(len(parts))):
                continue
        elif r.startswith('DOMAIN-SUFFIX,'):
            dom = r.split(',', 1)[1]
            parts = dom.split('.')
            # Drop DOMAIN-SUFFIX,sub.bar.com if parent bar.com is already in suffixes (or covered_suffixes)
            if any('.'.join(parts[i:]) in suffixes for i in range(1, len(parts))):
                continue
            if covered_suffixes and any('.'.join(parts[i:]) in covered_suffixes for i in range(len(parts))):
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

    # Remove obsolete files not in TARGETS (e.g. Prevent_DNS_Leaks.list)
    valid_filenames = {f'{name}.list' for name in TARGETS}
    for existing in RULES_DIR.glob('*.list'):
        if existing.name not in valid_filenames:
            print(f'  [CLEAN] Removing obsolete rule file: {existing.name}')
            existing.unlink()

    all_urls = {url for cfg in TARGETS.values() for _, url in cfg['sources']}
    fetched = {}
    print(f'Fetching {len(all_urls)} upstream rule files...')
    with ThreadPoolExecutor(max_workers=12) as ex:
        fut_map = {ex.submit(fetch_text, u): u for u in sorted(all_urls)}
        for fut in as_completed(fut_map):
            u = fut_map[fut]
            fetched[u] = fut.result()

    earlier_suffixes = set()
    earlier_exact = set()
    total_rules = 0

    for name, cfg in TARGETS.items():
        force_nr = cfg.get('force_no_resolve', True)
        items = []

        for kind, url in cfg['sources']:
            text = fetched[url]
            for raw in text.splitlines():
                if kind == 'loon':
                    norm = normalize_loon_line(raw, force_nr)
                elif kind == 'meta_domain':
                    norm = normalize_meta_domain_line(raw)
                elif kind == 'meta_ip':
                    norm = normalize_meta_ip_line(raw, force_nr)
                else:
                    raise ValueError(f'Unknown source kind: {kind}')
                if norm:
                    items.append(norm)

        for raw in cfg.get('extra', []):
            norm = normalize_loon_line(raw, force_nr)
            if norm:
                items.append(norm)

        if cfg.get('strip_earlier_duplicates'):
            final_rules = dedupe_and_sort(items, covered_suffixes=earlier_suffixes, covered_exact=earlier_exact)
        else:
            final_rules = dedupe_and_sort(items)

        if not final_rules:
            raise RuntimeError(f'Rule set {name} produced 0 rules!')

        for r in final_rules:
            earlier_exact.add(r)
            if r.startswith('DOMAIN-SUFFIX,'):
                earlier_suffixes.add(r.split(',', 1)[1])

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
