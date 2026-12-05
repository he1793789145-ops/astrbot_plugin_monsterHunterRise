"""把防具与荒野的数据并入快照（rebuild_snapshot.py 的第 3 步）。

## 为什么单独一步，而不是塞进 extract.py

``extract.py`` 只认 mhrice.json / items.json 两个源，且**会重写整个快照**。
防具来自 ``armor.json``、荒野来自三个抓取产物，混进去会让那个脚本的
参数与职责都变糊。放在它后面单独叠加，各步来源清晰，也方便单独重跑。

## 输入

* ``armor.json``            崛起防具（1586 件）
* ``items (1).json``        荒野物品图鉴（775 条，含说明/稀有度/售价）
* ``_wilds_cache/wilds_drops.json``   kiranico 抓的**上位**掉落
* ``_wilds_cache/wilds_detail.json``  gamertw 抓的**下位 + 上位 + 采集地点**

## 输出

往 ``tables`` 下写入四张表：

* ``armor``         —— 防具件
* ``wilds_items``   —— 荒野物品（含来源与采集地点）
* ``wilds_monsters``—— 荒野怪物（含掉落表）
* ``extra_meta``    —— 这四张表的来源与边界说明

用法::

    python tools/merge_extra.py --snapshot <路径> --source-dir "D:\\下载"
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
CACHE = TOOLS / "_wilds_cache"

PART_LABELS = {
    "head": "头",
    "chest": "胸",
    "arm": "腕",
    "waist": "腰",
    "leg": "脚",
}
GENDER_LABELS = {"both": "", "male": "♂", "female": "♀"}

# 荒野物品的 type 字段（来自 items 图鉴）
WILDS_TYPE_LABELS = {
    0: "消耗品",
    1: "工具",
    2: "素材",
    3: "弹药",
    4: "瓶",
    5: "采集品/特产",
    6: "宝珠与碎片",
}

# kind → 展示顺序（越靠前越"确定"，目标报酬放最后）
KIND_ORDER = [
    "body_carve",
    "severed_carve",
    "rotten_carve",
    "rotten_severed_carve",
    "crystallized_carve",
    "drop",
    "parts_break",
    "wound_break",
    "tempered_wound_break",
    "slinger_gather",
    "target_reward",
]
KIND_RANK = {kind: index for index, kind in enumerate(KIND_ORDER)}

# 两个抓取源的分类词表不一样（kiranico 写「本体剥取」、gamertw 写「剥取」），
# 同一张卡上会并排出两种说法。这里按 kind 统一成一套中文标签。
KIND_LABELS = {
    "body_carve": "本体剥取",
    "severed_carve": "切断部位剥取",
    "rotten_carve": "腐坏尸体剥取",
    "rotten_severed_carve": "腐坏切断部位剥取",
    "crystallized_carve": "结晶化尸体剥取",
    "drop": "掉落物",
    "parts_break": "部位破坏",
    "wound_break": "伤口破坏",
    "tempered_wound_break": "历战伤口破坏",
    "slinger_gather": "投射器采集",
    "target_reward": "目标报酬",
    "unknown": "方式未标注",
}


def _canonical_label(kind: str, fallback: str) -> str:
    """按 kind 给出统一的中文标签。"""
    return KIND_LABELS.get(kind or "", fallback or KIND_LABELS["unknown"])


def build_armor(path: Path, skills_path: Path | None = None) -> tuple[dict, int]:
    """armor.json → ({键: 防具记录}, 用外部技能列补正的件数)。

    键用列表下标：源数据里 ``id`` 并不唯一（同一 ``id`` 会出现在不同部位），
    而且 45 组「男/女同名」防具也只能靠位置区分。

    ## 为什么要外部补技能

    ``armor.json`` 的 ``skills`` 字段不完整：1591 件防具里只出现 110 个技能，
    而装备技能有 147 个。「攻击」在 armor.json 里出现 **0 次**，但游戏里
    猎人铠甲、火龙S头盔、神凪・洸、棘龙Z首脑都带攻击。
    所以用 ``fetch_rise_armor.py`` 抓的 Kiranico 技能列覆盖它。
    """
    raw = json.loads(path.read_text(encoding="utf-8")).get("armor") or []
    override: dict[str, list] = {}
    if skills_path is not None and skills_path.exists():
        parsed = json.loads(skills_path.read_text(encoding="utf-8"))
        for name, record in (parsed.get("armor") or {}).items():
            skills = record.get("skills") or []
            if skills:
                override[name] = skills

    out: dict[str, dict] = {}
    patched = 0
    for index, row in enumerate(raw):
        skills = [
            {"name": s.get("name") or "", "level": int(s.get("level") or 1)}
            for s in (row.get("skills") or [])
            if s.get("name")
        ]
        name = (row.get("name") or "").strip()
        better = override.get(name)
        if better:
            skills = [
                {"name": s.get("name") or "", "level": int(s.get("level") or 1)}
                for s in better
                if s.get("name")
            ]
            patched += 1
        materials = [
            {"name": m.get("name") or "", "count": int(m.get("count") or 1)}
            for m in ((row.get("product") or {}).get("materials") or [])
            if m.get("name")
        ]
        resist = row.get("resistances") or {}
        out[str(index)] = {
            "name": name,
            "part": row.get("part") or "",
            "part_label": PART_LABELS.get(row.get("part") or "", ""),
            "series": row.get("series_name") or "",
            "rarity": int(row.get("rarity") or 0),
            "defense": int(row.get("defense") or 0),
            "value": int(row.get("value") or 0),
            "gender": row.get("gender") or "both",
            "gender_label": GENDER_LABELS.get(row.get("gender") or "both", ""),
            "resistances": {
                "fire": int(resist.get("fire") or 0),
                "water": int(resist.get("water") or 0),
                "ice": int(resist.get("ice") or 0),
                "thunder": int(resist.get("thunder") or 0),
                "dragon": int(resist.get("dragon") or 0),
            },
            # 装饰品槽：list[int]，每项是槽位等级
            "slots": [int(s) for s in (row.get("decorations") or [])],
            "skills": skills,
            "materials": materials,
            "description": (row.get("description") or "").strip(),
        }
    return out, patched


def _source_key(record: dict) -> tuple:
    return (
        record.get("monster") or "",
        record.get("rank") or "",
        record.get("kind") or "",
    )


def build_wilds(
    catalog_path: Path, drops_path: Path, detail_path: Path
) -> tuple[dict, dict]:
    """图鉴 + 两路抓取 → (items, monsters)。"""
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    drops = {}
    if drops_path.exists():
        drops = json.loads(drops_path.read_text(encoding="utf-8"))
    detail = {}
    if detail_path.exists():
        detail = json.loads(detail_path.read_text(encoding="utf-8"))

    kiranico_items = drops.get("items") or {}
    gamertw_items = detail.get("items") or {}

    items: dict[str, dict] = {}
    for entry in catalog:
        name = (entry.get("name") or "").strip()
        if not name:
            continue
        record = {
            "name": name,
            "rarity": int(entry.get("rarity") or 0),
            "type": int(entry.get("type") or 0),
            "type_label": WILDS_TYPE_LABELS.get(int(entry.get("type") or 0), ""),
            "description": (entry.get("description") or "").strip(),
            "sell": int(entry.get("sellPrice") or 0),
            "carry": int(entry.get("hunterCarryLimit") or 0),
            "sources": [],
            "places": [],
        }
        # 合并两路来源，按 (怪物, 等级, 分类) 去重。
        # kiranico 先入，它的上位表结构最规整；gamertw 再补下位与差额。
        merged: dict[tuple, dict] = {}
        for source in (kiranico_items.get(name) or {}).get("sources") or []:
            merged.setdefault(_source_key(source), source)
        for source in (gamertw_items.get(name) or {}).get("sources") or []:
            merged.setdefault(_source_key(source), source)
        ordered = sorted(
            merged.values(),
            key=lambda r: (
                KIND_RANK.get(r.get("kind") or "", 99),
                0 if r.get("rank_label") == "下位" else 1,
                -float(r.get("chance") or 0),
            ),
        )
        for source in ordered:
            source["kind_label"] = _canonical_label(
                source.get("kind") or "", source.get("kind_label") or ""
            )
        record["sources"] = ordered
        record["places"] = (gamertw_items.get(name) or {}).get("places") or []
        items[name] = record

    # ---- 怪物：把「素材→来源」反过来，并合并两源的怪物名录 ----
    monsters: dict[str, dict] = {}
    for name, monster in (drops.get("monsters") or {}).items():
        monsters[name] = {
            "name": name,
            "kind": monster.get("kind") or "large",
            "species": monster.get("species") or "",
            "drops": [],
        }
    known = set(monsters)
    for item_name, record in items.items():
        for source in record["sources"]:
            monster_name = source.get("monster") or ""
            if not monster_name:
                continue
            monster = monsters.setdefault(
                monster_name,
                {
                    "name": monster_name,
                    # kiranico 的怪物页覆盖了全部大型怪与常见小型怪，
                    # 只在这里出现的是 gamertw 记的鱼类/环境生物（咬鱼、
                    # 黄金鱼、大王旗鱼…），一律按小型处理。
                    "kind": "small" if monster_name not in known else "large",
                    "species": "",
                    "drops": [],
                },
            )
            monster["drops"].append(
                {
                    "item": item_name,
                    "rank": source.get("rank") or "High",
                    "rank_label": source.get("rank_label") or "上位",
                    "kind": source.get("kind") or "",
                    "kind_label": source.get("kind_label") or "",
                    "quantity": int(source.get("quantity") or 1),
                    "chance": float(source.get("chance") or 0),
                }
            )
    for monster in monsters.values():
        monster["drops"].sort(
            key=lambda r: (
                KIND_RANK.get(r.get("kind") or "", 99),
                0 if r.get("rank_label") == "下位" else 1,
                -float(r.get("chance") or 0),
            )
        )
    return items, monsters


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="并入防具与荒野数据")
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, default=Path(r"D:\下载"))
    parser.add_argument(
        "--armor-skills",
        type=Path,
        default=TOOLS / "_rise_cache" / "armor_skills.json",
        help="Kiranico 抓的崛起防具技能列（修补 armor.json 的缺口）",
    )
    parser.add_argument("--drops", type=Path, default=CACHE / "wilds_drops.json")
    parser.add_argument("--detail", type=Path, default=CACHE / "wilds_detail.json")
    args = parser.parse_args(argv)

    if not args.snapshot.exists():
        print(f"[失败] 快照不存在：{args.snapshot}", file=sys.stderr)
        return 2

    snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
    tables = snapshot.setdefault("tables", {})

    # ---- 崛起防具 ----
    armor_path = args.source_dir / "armor.json"
    skills_path = args.armor_skills
    if armor_path.exists():
        armor_table, patched = build_armor(armor_path, skills_path)
        tables["armor"] = armor_table
        skill_names = {
            s.get("name") for piece in armor_table.values() for s in piece["skills"]
        }
        print(
            f"[merge] 崛起防具：{len(armor_table)} 件 / {len(skill_names)} 个技能"
            f"（其中 {patched} 件用 Kiranico 的技能列补正）"
        )
    else:
        print(f"[merge] 跳过防具（缺 {armor_path}）")

    # ---- 荒野 ----
    catalog = args.source_dir / "items (1).json"
    if catalog.exists():
        items, monsters = build_wilds(catalog, args.drops, args.detail)
        tables["wilds_items"] = items
        tables["wilds_monsters"] = monsters
        sourced = sum(1 for v in items.values() if v["sources"])
        placed = sum(1 for v in items.values() if v["places"])
        low = sum(
            1
            for v in items.values()
            for s in v["sources"]
            if s.get("rank_label") == "下位"
        )
        print(
            f"[merge] 荒野：{len(items)} 种物品（{sourced} 种有掉落来源，"
            f"{placed} 种有采集地点，其中下位记录 {low} 条）/ {len(monsters)} 只怪物"
        )
    else:
        print(f"[merge] 跳过荒野（缺 {catalog}）")

    tables["extra_meta"] = {
        "armor_source": "armor.json（游戏文件转储）",
        "wilds_sources": [
            "items (1).json（物品图鉴：名称/说明/稀有度/售价/持有上限）",
            "kiranico 怪物页（上位掉落）",
            "gamertw 道具页（下位掉落、采集区域）",
        ],
        "wilds_notes": [
            "掉落概率来自第三方图鉴，非游戏内直读",
            "目标报酬分属不同任务，站点未提供任务名，只能并列档位",
            "部位破坏/伤口破坏不带具体部位名",
            "采集地点只到区域与数量，没有具体点位",
            "kiranico 只提供上位表，下位由 gamertw 补齐",
        ],
    }

    args.snapshot.write_text(
        json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    size_kb = args.snapshot.stat().st_size / 1024
    print(f"[merge] 已写入 {args.snapshot}（{size_kb:.1f} KB）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
