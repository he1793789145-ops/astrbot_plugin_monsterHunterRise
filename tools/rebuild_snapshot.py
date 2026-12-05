#!/usr/bin/env python3
"""按正确顺序重建快照，并在最后校验各数据块都在。

## 为什么需要这个脚本

快照由三步依次叠加而成，**顺序不能乱**：

1. ``extract.py``      —— 从 mhrice.json / items.json 生成基础表（**会重写整个快照**）
2. ``fetch_gathering.py`` —— 并入采集点（Kiranico），写入 ``items[].gathering``
3. ``fetch_habitats.py``  —— 并入栖息地图（gamecat），写入 ``monsters[].map_names``

踩过的坑：只跑 1 + 3 而漏掉 2，``extract.py`` 已经把快照重写干净，
于是采集点数据全部丢失，但**没有任何报错**——卡片上只是安静地少了一节。
所以这里把三步串起来，并做存在性校验。

用法::

    python rebuild_snapshot.py                      # 重建到插件自带位置
    python rebuild_snapshot.py --out <路径>
    python rebuild_snapshot.py --skip-fetch         # 只跑 extract（离线可用）
    python rebuild_snapshot.py --loglevel quiet
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
PLUGIN_ROOT = TOOLS.parent
DEFAULT_OUT = PLUGIN_ROOT / "data" / "plugin_data" / "mh_material" / "snapshot.json"
CACHE_DIR = PLUGIN_ROOT / "data" / "plugin_data" / "mh_material"

# 每个数据块至少要有一条，否则说明对应那一步没生效
EXPECTED = {
    "items": 1000,
    "monsters": 50,
    "small_monsters": 20,
    "quests": 500,
    "maps": 10,
    # V1.3.0 新增数据块。武器有配方的实测 3924 把、装饰珠 278 个、
    # 怪异炼化共享表 19 张、繁简映射 200 对——这里取下限留出余量。
    "weapons": 3500,
    "decorations": 250,
    "qurious_tables": 10,
    "trad_simp": 100,
    # V2.0.0：崛起防具 1586 件、荒野物品 774 种与 62 只怪（含鱼类/环境生物）
    "armor": 1500,
    "wilds_items": 700,
    "wilds_monsters": 50,
}


def run(script: str, args: list[str]) -> int:
    cmd = [sys.executable, str(TOOLS / script), *args]
    print(f"[rebuild] {' '.join(cmd[1:])}")
    result = subprocess.run(cmd, check=False)
    if result.returncode != 0:
        print(f"[rebuild] {script} 失败（退出码 {result.returncode}）", file=sys.stderr)
    return result.returncode


def verify(path: Path, skip_fetch: bool = False) -> bool:
    """校验快照各数据块与两个附加数据源。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    tables = data.get("tables") or {}

    ok = True
    print("\n[rebuild] 数据块校验")
    for table, minimum in EXPECTED.items():
        count = len(tables.get(table) or {})
        flag = "OK " if count >= minimum else "不足"
        if count < minimum:
            ok = False
        print(f"  {flag} {table}: {count}（期望 >= {minimum}）")

    items = tables.get("items") or {}
    with_nodes = sum(1 for v in items.values() if v.get("gathering_nodes"))
    monsters = tables.get("monsters") or {}
    small = tables.get("small_monsters") or {}
    with_map = sum(
        1 for v in list(monsters.values()) + list(small.values()) if v.get("map_names")
    )
    with_part = sum(
        1
        for v in monsters.values()
        for d in (v.get("drops") or [])
        if d.get("source_detail")
    )

    print("\n[rebuild] 附加数据校验")
    with_anomaly = sum(1 for v in items.values() if v.get("anomaly_rewards"))
    with_weakness = sum(1 for v in monsters.values() if v.get("weakness"))
    # 部位名必须是官方简中（parts_type 按 em_type.Em 取 text_for_monster_list）。
    # 这里顺带守住「不许漏日文」这条底线。
    japanese = re.compile(r"[\u3040-\u30ff]")
    part_labels = [
        d.get("kind_label") or ""
        for v in monsters.values()
        for d in (v.get("drops") or [])
        if d.get("kind") == "parts_break_reward"
    ]
    leaked = sum(1 for label in part_labels if japanese.search(label))
    # V1.5.1：结算奖励也曾因键类型不一致整片变空，这里一并守住
    quests = tables.get("quests") or []
    with_rewards = sum(1 for q in quests if q.get("rewards"))
    # V2.0.0：荒野的三类物品都不能整批丢失（曾经真实发生过）。
    # 这里分别守住「采集物」「小特产」「小动物素材」三条。
    wilds_items = tables.get("wilds_items") or {}
    wilds_monsters = tables.get("wilds_monsters") or {}
    with_place = sum(1 for v in wilds_items.values() if v.get("places"))
    with_source = sum(1 for v in wilds_items.values() if v.get("sources"))
    low_rank = sum(
        1
        for v in wilds_items.values()
        for s in v.get("sources") or []
        if s.get("rank_label") == "下位"
    )
    small = sum(1 for v in wilds_monsters.values() if v.get("kind") == "small")
    # 「采集品/特产」与「素材」这两类都必须有数据，否则就是又漏了一批
    gathering = [
        v for v in wilds_items.values() if v.get("type") == 5 or v.get("places")
    ]
    gathering_ok = sum(1 for v in gathering if v.get("places") or v.get("sources"))
    armor = tables.get("armor") or {}
    armor_skills = sum(1 for v in armor.values() if v.get("skills"))
    checks = [
        # 野外采集点与傀异调查报酬都来自游戏本体数据，不联网。
        # `item_pop_lot` 覆盖 180 个物品，但快照只收素材类，实测约 82 个。
        ("野外采集点（含节点）", with_nodes, 75),
        ("任务结算奖励", with_rewards, 600),
        ("部位破坏/剥取细分", with_part, 900),
        ("傀异调查报酬", with_anomaly, 50),
        # V1.3.0：弱点汇总。肉质表覆盖全部大型怪，实测 78/78。
        ("怪物弱点汇总", with_weakness, 70),
        # V2.0.0
        ("崛起防具带技能", armor_skills, 1000),
        ("荒野物品有掉落来源", with_source, 380),
        ("荒野物品有采集地点", with_place, 30),
        ("荒野下位掉落记录", low_rank, 400),
        ("荒野小型怪", small, 20),
        ("荒野采集物/特产有数据", gathering_ok, 30),
    ]
    if not skip_fetch:
        # 栖息地图来自联网抓取；--skip-fetch 时本次没跑它，不该判为失败
        # （否则 --skip-fetch 永远报「不足」，掩盖真正的问题）。
        checks = [("栖息地图（gamecat）", with_map, 90), *checks]
    for label, count, minimum in checks:
        flag = "OK " if count >= minimum else "不足"
        if count < minimum:
            ok = False
        print(f"  {flag} {label}: {count} 条素材/怪物（期望 >= {minimum}）")
    # 部位名绝不能把日文原文漏给用户（这条曾经真实发生过）
    flag = "OK " if leaked == 0 else "泄漏"
    if leaked:
        ok = False
    print(f"  {flag} 部位名日文泄漏: {leaked} 条（期望 0）")
    if skip_fetch:
        print("  （--skip-fetch：跳过联网数据项的校验）")
    return ok


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="按正确顺序重建快照")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=Path(r"D:\下载"),
        help="mhrice.json / items.json 所在目录",
    )
    parser.add_argument(
        "--skip-fetch",
        action="store_true",
        help="只跑 extract，不联网抓取（附加数据会缺失）",
    )
    parser.add_argument(
        "--skip-wilds",
        action="store_true",
        help="跳过荒野的两个抓取步骤（约 700 页；缓存已在时会很快）",
    )
    args = parser.parse_args(argv)

    out = args.out
    out.parent.mkdir(parents=True, exist_ok=True)

    # 1) 基础表（会重写整个快照）。
    # 野外采集点、傀异调查报酬、部位/剥取细分都在这一步产出——全部来自游戏本体
    # 数据，不联网。早先采集点靠 fetch_gathering.py 抓 Kiranico，现在已由
    # `item_pop_lot` 取代（既有节点类型如「骨冢」，也是逐地图的，且覆盖更全）。
    if run("extract.py", ["--source-dir", str(args.source_dir), "--out", str(out)]):
        return 1

    # 2) 栖息地图（小动物在地图数据里缺失，只能外部补）
    if not args.skip_fetch and run(
        "fetch_habitats.py",
        [
            "--out",
            str(out),
            "--cache",
            str(CACHE_DIR / "habitat_cache.json"),
        ],
    ):
        return 1

    # 3) 荒野掉落（kiranico 怪物页，只给上位表）与素材详情（gamertw，补下位与采集地点）。
    #    两者都缓存到 tools/_wilds_cache/，重跑不会重新下载。
    if not args.skip_fetch and not args.skip_wilds:
        if run("fetch_wilds.py"):
            return 1
        if run("fetch_wilds_gamertw.py"):
            return 1

    # 4) 并入崛起防具与荒野数据。这一步只读本地文件，离线也能跑。
    if run(
        "merge_extra.py", ["--snapshot", str(out), "--source-dir", str(args.source_dir)]
    ):
        return 1

    ok = verify(out, skip_fetch=args.skip_fetch)
    print(f"\n[rebuild] 快照：{out}")
    print(
        "[rebuild] 校验通过" if ok else "[rebuild] 校验未通过，请检查上面的『不足』项"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
