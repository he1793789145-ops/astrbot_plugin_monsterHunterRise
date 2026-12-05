"""抓取《怪物猎人 荒野》的素材掉落数据（一次性的建快照步骤）。

数据来源：<https://mhwilds.kiranico.com/zh/data/monsters>

## 为什么从「怪物页」抓，而不是从「素材页」

Kiranico 的素材详情页**只有名字和描述**，没有任何表格；掉落数据全部挂在
怪物页上。所以这里的做法是：遍历全部怪物页，把主线表格（「上位素材」）
反演成「素材 → 来源」索引。

## 已知边界（不要在别处当成完整数据）

* 站点每只怪物只给出**上位素材**表，没有下位表。这里如实标记 ``rank_label="上位"``。
* 部位破坏 / 伤口破坏**不带具体部位名**（曙光的快照是带的），所以
  ``source_detail`` 留空。
* 目标报酬**不带任务名**（站点任务页没有报酬表），多档概率只能并列。
* 采集物 / 特产没有怪物掉落，来源需另抓（见 ``fetch_wilds_gathering.py``）。

用法::

    python tools/fetch_wilds.py                    # 输出到临时目录
    python tools/fetch_wilds.py --out wilds.json   # 指定输出
    python tools/fetch_wilds.py --cached           # 只用缓存，不联网

抓取结果会缓存在 ``_wilds_cache/``，重复运行不会重新下载。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://mhwilds.kiranico.com"
MONSTERS_URL = f"{BASE}/zh/data/monsters"
CACHE_DIR = Path(__file__).resolve().parent / "_wilds_cache"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
DELAY = 0.4

# Kiranico 的来源分类 → 快照里的 kind / 中文标签。
# 顺序有意义：先匹配更长的标签，避免「剥取（腐坏的尸体）」被「剥取」吃掉。
KIND_MAP: list[tuple[str, str, str]] = [
    ("剥取（腐坏的切断部位）", "rotten_severed_carve", "腐坏切断部位剥取"),
    ("剥取（腐坏的尸体）", "rotten_carve", "腐坏尸体剥取"),
    ("剥取（切断部位）", "severed_carve", "切断部位剥取"),
    ("剥取", "body_carve", "本体剥取"),
    ("历战伤口破坏报酬", "tempered_wound_break", "历战伤口破坏"),
    ("伤口破坏报酬", "wound_break", "伤口破坏"),
    ("部位破坏报酬", "parts_break", "部位破坏"),
    ("目标报酬", "target_reward", "目标报酬"),
    ("掉落物", "drop", "掉落物"),
]


def _get(url: str, cache_name: str, cached_only: bool = False) -> str:
    """取一个页面，带本地缓存。"""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / cache_name
    if path.exists():
        return path.read_text(encoding="utf-8")
    if cached_only:
        raise FileNotFoundError(f"缓存缺失：{cache_name}")
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(request, timeout=40) as response:
        text = response.read().decode("utf-8", "replace")
    path.write_text(text, encoding="utf-8")
    time.sleep(DELAY)
    return text


def _text(fragment: str) -> str:
    """去掉标签、压缩空白。"""
    fragment = re.sub(r"<[^>]+>", " ", fragment)
    fragment = fragment.replace("&amp;", "&").replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", fragment).strip()


def parse_monster_list(html: str) -> list[tuple[str, str]]:
    """怪物列表页 → [(slug, 中文名), ...]。"""
    pattern = re.compile(
        r'href="/zh/data/monsters/([^"]+)"[^>]*>\s*<span>([^<]+)</span>',
        re.DOTALL,
    )
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for slug, name in pattern.findall(html):
        name = name.strip()
        if name and name not in seen:
            seen.add(name)
            found.append((slug, name))
    return found


def _kind_of(label: str) -> tuple[str, str]:
    for text, kind, kind_label in KIND_MAP:
        if text == label:
            return kind, kind_label
    # 兜底：保留原文当作标签，kind 用 slug 化
    fallback = re.sub(r"[^\w]+", "_", label).strip("_") or "unknown"
    return fallback, label


def parse_drop_table(html: str) -> list[dict]:
    """怪物页 → 掉落记录列表。

    结构化程度很低：三列，第二列只在**块的第一行**出现分类名，
    后续行留空。所以按“带分类名 = 新块”往后沿用。

    列约定：``物品名 [x数量] | 分类 | 概率``。
    """
    tables = re.findall(r"<table.*?</table>", html, re.DOTALL)
    if not tables:
        return []

    # 掉落表是最后一张；用「上位素材」标题兜底确认
    target = ""
    for table in tables:
        if "上位素材" in _text(table) or "掉落" in _text(table):
            target = table
    if not target:
        target = tables[-1]

    rows = re.findall(r"<tr.*?</tr>", target, re.DOTALL)
    records: list[dict] = []
    current: tuple[str, str] | None = None
    for row in rows:
        cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.DOTALL)
        if len(cells) < 3:
            continue
        raw_name, raw_kind, raw_chance = cells[0], cells[1], cells[2]
        name = _text(raw_name)
        if not name:
            continue
        label = _text(raw_kind)
        if label:
            current = _kind_of(label)
        if current is None:
            continue
        kind, kind_label = current

        # 「炎尾龙的上等鳞 x2」→ 数量 2
        quantity = 1
        match = re.search(r"\s*x\s*(\d+)\s*$", name)
        if match:
            quantity = int(match.group(1))
            name = name[: match.start()].strip()

        chance_text = _text(raw_chance)
        chance_match = re.search(r"(\d+(?:\.\d+)?)\s*%", chance_text)
        if not chance_match:
            continue
        records.append(
            {
                "item": name,
                "kind": kind,
                "kind_label": kind_label,
                "quantity": quantity,
                "chance": float(chance_match.group(1)),
            }
        )
    return records


def parse_meta(html: str) -> dict:
    """取物种与基础血量，用于区分大怪 / 小怪。"""
    meta: dict = {}
    species = re.search(r"Species</?[^>]*>?\s*</?[^>]*>?\s*([^<]+)</", html)
    if species:
        meta["species"] = species.group(1).strip()
    health = re.search(r"BaseHealth[^<]*</[^>]+>\s*<[^>]+>\s*([\d,]+)", html)
    if health:
        meta["health"] = int(health.group(1).replace(",", ""))
    meta["has_meat_table"] = "肉质" in html or html.count("<table") >= 5
    return meta


def fetch(cached_only: bool = False) -> dict:
    listing = _get(MONSTERS_URL, "monsters.html", cached_only)
    monsters = parse_monster_list(listing)
    print(f"怪物页 {len(monsters)} 只")

    items: dict[str, dict] = {}
    monster_table: dict[str, dict] = {}
    failures: list[str] = []

    for index, (slug, name) in enumerate(monsters, 1):
        try:
            html = _get(
                f"{BASE}/zh/data/monsters/{slug}",
                f"monster_{slug}.html",
                cached_only,
            )
        except (urllib.error.URLError, FileNotFoundError, TimeoutError) as exc:
            failures.append(f"{name}({slug}): {exc}")
            continue

        records = parse_drop_table(html)
        meta = parse_meta(html)
        # 血量低且有肉质表缺失的按小怪处理；这条规则在 selftest 里会被核对
        is_small = bool(meta.get("health") and meta["health"] < 1200)
        kind = "small" if is_small else "large"

        drops = []
        for record in records:
            drops.append(
                {
                    "item": record["item"],
                    "monster": name,
                    "kind": record["kind"],
                    "kind_label": record["kind_label"],
                    "source_detail": "",
                    "rank": "High",
                    "rank_label": "上位",
                    "quantity": record["quantity"],
                    "chance": record["chance"],
                }
            )
            entry = items.setdefault(record["item"], {"sources": []})
            entry["sources"].append(dict(drops[-1]))

        monster_table[name] = {
            "name": name,
            "kind": kind,
            "drops": drops,
            "species": meta.get("species", ""),
            "health": meta.get("health"),
        }
        print(f"  [{index:2d}/{len(monsters)}] {name:12s} {kind:5s} {len(drops):3d} 条")

    if failures:
        print("\n失败：")
        for line in failures:
            print("  ", line)

    return {
        "monsters": monster_table,
        "items": items,
        "source": "kiranico",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="抓取荒野素材掉落（kiranico）")
    parser.add_argument("--out", type=Path, default=CACHE_DIR / "wilds_drops.json")
    parser.add_argument("--cached", action="store_true", help="只用缓存")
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
        json.dumps(data, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    total = sum(len(m["drops"]) for m in data["monsters"].values())
    print(
        f"\n怪物 {len(data['monsters'])} 只 / 素材 {len(data['items'])} 种 / "
        f"掉落记录 {total} 条"
    )
    print(f"已写入 {args.out}（{args.out.stat().st_size / 1024:.1f} KB）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
