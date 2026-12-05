"""抓取《怪物猎人 荒野》的素材详情（下位掉落 + 采集地点）。

数据来源：<https://mhwilds.gamertw.com/zh-CN/...>

## 为什么需要它

Kiranico 的怪物页只给**上位素材**表，下位素材（如「辟兽的皮」「盔速龙黄铜」）
完全没有来源；采集物（「天堑芦荟」）则两边都没有地点。

gamertw 的道具页同时给出：

* ``取得方法`` 表：``<怪物> 下位 / 上位`` 为块标题，下面 ``<分类> <概率>``
* ``位置 | 数量`` 表：``天堑沙原 | 5``

所以由它补 kiranico 的两个缺口。

## 已知边界

* 部分行的分类显示成 ``????``（站点自己的本地化缺字），保留原文并归为「未知方式」。
* 采集点只到**区域 + 数量**，精确点位是 JS 互动地图，抓不到。
* 站点约有 628 个条目，比物品表少（票券/护符类通常没有详情页）。

用法::

    python tools/fetch_wilds_gamertw.py
    python tools/fetch_wilds_gamertw.py --cached     # 只用缓存
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://mhwilds.gamertw.com"
LIST_URL = f"{BASE}/zh-CN/item"
CACHE_DIR = Path(__file__).resolve().parent / "_wilds_cache" / "gamertw"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
DELAY = 0.35

# 分类名 → kind（与 fetch_wilds.py 保持一致，便于合并）
KIND_MAP: list[tuple[str, str]] = [
    ("剥取（腐坏的切断部位）", "rotten_severed_carve"),
    ("剥取（腐坏的尸体）", "rotten_carve"),
    ("剥取（切断部位）", "severed_carve"),
    ("剥取（结晶化尸体）", "crystallized_carve"),
    ("剥取", "body_carve"),
    ("历战伤口破坏报酬", "tempered_wound_break"),
    ("伤口破坏报酬", "wound_break"),
    ("部位破坏报酬", "parts_break"),
    ("目标报酬", "target_reward"),
    ("掉落物", "drop"),
    ("投射器采集", "slinger_gather"),
]

RANK_BY_SUFFIX = {"下位": ("Low", "下位"), "上位": ("High", "上位")}


def _get(url: str, cache_name: str, cached_only: bool = False) -> str:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / cache_name
    if path.exists():
        return path.read_text(encoding="utf-8")
    if cached_only:
        raise FileNotFoundError(cache_name)
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(request, timeout=40) as response:
        text = response.read().decode("utf-8", "replace")
    path.write_text(text, encoding="utf-8")
    time.sleep(DELAY)
    return text


def _text(fragment: str) -> str:
    fragment = re.sub(r"<[^>]+>", " ", fragment)
    fragment = fragment.replace("&amp;", "&").replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", fragment).strip()


def _cells(row: str) -> list[str]:
    return [_text(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.DOTALL)]


def parse_list(html: str) -> list[tuple[str, str]]:
    """列表页 → [(url_path, 中文名)]。"""
    pattern = re.compile(
        r'href="(/zh-CN/(?:item|material)/[^"]+)"[^>]*>\s*(?:<[^>]+>\s*)*([^<]{1,30})<',
    )
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for path, name in pattern.findall(html):
        name = name.strip()
        if name and name not in seen:
            seen.add(name)
            found.append((path, name))
    return found


def parse_page(html: str) -> tuple[list[dict], list[dict]]:
    """道具页 → (掉落记录, 采集地点)。"""
    drops: list[dict] = []
    places: list[dict] = []

    for table in re.findall(r"<table.*?</table>", html, re.DOTALL):
        rows = [_cells(r) for r in re.findall(r"<tr.*?</tr>", table, re.DOTALL)]
        rows = [r for r in rows if r]
        if not rows:
            continue

        # 采集地点：表头正好是 位置 | 数量
        if rows[0][:2] == ["位置", "数量"]:
            for row in rows[1:]:
                if len(row) >= 2 and row[0]:
                    count = re.search(r"\d+", row[1])
                    places.append(
                        {
                            "map": row[0],
                            "count": int(count.group()) if count else None,
                        }
                    )
            continue

        # 掉落：块标题形如「辟兽 下位」，数据行「剥取 | 35 %」
        current: tuple[str, str, str, str] | None = None
        for row in rows:
            if len(row) == 1:
                header = row[0]
                for suffix, (rank, rank_label) in RANK_BY_SUFFIX.items():
                    if header.endswith(" " + suffix):
                        current = (header[: -len(suffix)].strip(), rank, rank_label, "")
                        break
                else:
                    current = None
                continue
            if len(row) < 2 or current is None:
                continue
            label, chance_text = row[0], row[1]
            chance = re.search(r"(\d+(?:\.\d+)?)\s*%", chance_text)
            if not chance:
                continue
            monster, rank, rank_label, _ = current
            kind, kind_label = _kind_of(label)
            drops.append(
                {
                    "monster": monster,
                    "rank": rank,
                    "rank_label": rank_label,
                    "kind": kind,
                    "kind_label": kind_label,
                    "quantity": 1,
                    "chance": float(chance.group(1)),
                }
            )
    return drops, places


def _kind_of(label: str) -> tuple[str, str]:
    for text, kind in KIND_MAP:
        if text == label:
            return kind, text
    if label.strip("?"):
        return re.sub(r"[^\w]+", "_", label).strip("_") or "unknown", label
    return "unknown", "未知方式"


def fetch(cached_only: bool = False) -> dict:
    listing = _get(LIST_URL, "list.html", cached_only)
    entries = parse_list(listing)
    print(f"道具页 {len(entries)} 个")

    items: dict[str, dict] = {}
    failures: list[str] = []
    for index, (path, name) in enumerate(entries, 1):
        cache_name = re.sub(r"[^\w]+", "_", path.strip("/")) + ".html"
        # slug 里会出现非 ASCII 字符（如「锁刃龙狩猎证γ」→ 带 γ），
        # urllib 只接受 ASCII，必须百分号编码；'+' 在路径里是合法字符，保留。
        url = BASE + urllib.parse.quote(path, safe="/+")
        try:
            html = _get(url, cache_name, cached_only)
        except (urllib.error.URLError, FileNotFoundError, TimeoutError, OSError) as exc:
            failures.append(f"{name}: {exc}")
            continue
        drops, places = parse_page(html)
        if drops or places:
            items[name] = {"sources": drops, "places": places}
        if index % 50 == 0:
            print(f"  ... {index}/{len(entries)}")

    if failures:
        print(f"\n失败 {len(failures)} 个（前 5）：")
        for line in failures[:5]:
            print("  ", line)

    return {"items": items, "source": "gamertw"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="抓取荒野素材详情（gamertw）")
    parser.add_argument(
        "--out", type=Path, default=CACHE_DIR.parent / "wilds_detail.json"
    )
    parser.add_argument("--cached", action="store_true")
    args = parser.parse_args(argv)

    try:
        data = fetch(args.cached)
    except FileNotFoundError as exc:
        print(f"[失败] {exc}")
        return 2
    except urllib.error.URLError as exc:
        print(f"[失败] 联网失败：{exc}")
        return 2

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )

    drops = sum(len(v["sources"]) for v in data["items"].values())
    places = sum(len(v["places"]) for v in data["items"].values())
    low = sum(
        1
        for v in data["items"].values()
        for s in v["sources"]
        if s["rank_label"] == "下位"
    )
    print(
        f"\n道具 {len(data['items'])} 种 / 掉落 {drops} 条（下位 {low}） / "
        f"采集地点 {places} 条"
    )
    print(f"已写入 {args.out}（{args.out.stat().st_size / 1024:.1f} KB）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
