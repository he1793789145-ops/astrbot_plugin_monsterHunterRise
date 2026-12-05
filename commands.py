"""子命令注册表与卡片构建。

命令表是「单一事实源」：``/mh help`` 的文本、参数校验、未知子命令的提示
全部从这张表生成。以后加 ``/mh 配装``、``/mh 技能`` 只需在 COMMANDS 里追加一项，
不必改命令解析、帮助文本或渲染入口。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .data import MaterialInfo, MonsterInfo, QuestInfo, Snapshot
from .render import Card, Line, Section

# 每只怪物最多显示几条获取方式（与 render 里的上限不同：那是怪物数上限）
MAX_ENTRIES_PER_MONSTER = 6
MAX_MONSTERS = 8
MAX_QUESTS = 5
MAX_GATHERING_MAPS = 6
MAX_GATHERING_PER_MAP = 4
# 结算奖励：每类来源最多列几条（四类分开列，避免主要目标被素材报酬淹没）
MAX_REWARDS_PER_SOURCE = 8
REWARD_SOURCE_ORDER = ("主要目标", "附加任务", "兑换券", "素材")
# 怪物卡：一个素材一个方块
MAX_MATERIALS_PER_MONSTER = 10
MAX_ENTRIES_PER_MATERIAL = 5
# 稀有素材阈值（稀有度 >= 该值的方块转金色高亮）
RARE_RARITY = 7

# 同地图同名节点的多个采集点编号（矿脉①②…）
CIRCLED = {1: "①", 2: "②", 3: "③", 4: "④", 5: "⑤", 6: "⑥"}


@dataclass
class CommandResult:
    """一次子命令执行的结果。"""

    card: Card | None = None
    text: str | None = None


@dataclass
class Command:
    """一个子命令。"""

    name: str
    usage: str
    summary: str
    handler: Callable[[Snapshot, str], CommandResult]
    examples: tuple[str, ...] = ()


# --------------------------------------------------------------------------
# 卡片构建
# --------------------------------------------------------------------------


def build_material_card(snapshot: Snapshot, material: MaterialInfo) -> Card:
    """素材卡：可做武器/装饰品摘要 + 来源怪物 + 傀异调查 + 采集点 + 可刷任务。"""
    # 稀有度改用卡片上的菱形刻度显示，副标题不再重复；类型名由右上角标签承载。
    # 副标题改成指标条（A25 改动二）。
    metrics: list[tuple[str, str]] = []
    if material.monster_count:
        metrics.append(("来源怪物", f"{material.monster_count} 只"))
    else:
        # 没有怪物掉落来源：多半是野外采集，明确写出来，避免读成「数据缺失」
        metrics.append(("来源", "非怪物掉落"))
    if material.is_rare:
        metrics.append(("稀有度", "稀有素材"))
    type_label = _type_label(material.item_type) if material.item_type else ""

    # 「这份素材能做什么」——A1/A13：摘要放素材卡，完整列表用 /mh 武器、/mh 技能
    specific_weapons, _category_weapons = snapshot.weapons_for_material(
        material.item_id
    )
    decorations = snapshot.decorations_for_material(material.item_id)
    if specific_weapons or decorations:
        if specific_weapons:
            metrics.append(("可做武器", f"{len(specific_weapons)} 件"))
        if decorations:
            metrics.append(("可做装饰珠", f"{len(decorations)} 个"))

    sections: list[Section] = []
    groups = material.grouped_by_monster(MAX_MONSTERS)

    # 傀异调查（怪异调查）报酬。怪异化素材只在这里出现——`monster_lot` 里
    # 完全没有它们，早先不读这张表，导致「怪异化的凶刚角」这类稀有度 9 的
    # 素材查询结果显示「暂无掉落记录」。
    if material.has_anomaly:
        lines = []
        for entry in material.anomaly_rewards[:MAX_MONSTERS]:
            # 同一只怪在不同等级段概率可能不同（雷狼龙 161-199 是 35%、201+ 是 40%），
            # 所以按段列出，不合并成一个数字
            segments = entry.get("segments") or []
            shown = segments[:4]
            parts = []
            for seg in shown:
                low, high = seg.get("low"), seg.get("high")
                level = f"Lv{low}" if low == high else f"Lv{low}–{high}"
                parts.append(f"{level} {_fmt_chance(seg.get('chance'))}")
            more = f" 等{len(segments)}段" if len(segments) > len(shown) else ""
            lines.append(
                Line.of(
                    (entry.get("monster") or "", "body"),
                    ("　", "muted"),
                    ("，".join(parts), "chance"),
                    (more, "muted"),
                )
            )
        hidden = len(material.anomaly_rewards) - len(lines)
        footer = "傀异调查（怪异调查）中剥取或部位破坏获得"
        if hidden > 0:
            footer += f"；另有 {hidden} 只怪异化怪物"
        sections.append(Section(title="傀异调查", lines=lines, footer=footer))

    for group in groups:
        lines: list[Line] = []
        for entry in group["entries"][:MAX_ENTRIES_PER_MONSTER]:
            rank = entry.get("rank_label") or ""
            # kind_label 已由提取层组合好具体部位/剥取来源
            # （例如「头部破坏」「尾巴剥取」「本体剥取」）
            kind = entry.get("kind_label") or ""
            quantity = entry.get("quantity") or 0
            chance = entry.get("chance") or 0
            segments = [
                (f"{rank} · ", "rank"),
                (f"{kind} ", "body"),
                (f"{quantity}个 ", "body"),
                (f"{_fmt_chance(chance)}", "chance"),
            ]
            lines.append(Line.of(*segments))
        hidden = len(group["entries"]) - MAX_ENTRIES_PER_MONSTER
        footer_parts = []
        if hidden > 0:
            footer_parts.append(f"另有 {hidden} 条获取方式")
        # 标出这只怪去哪些地图打（来自栖息地数据）
        maps = material.maps_for(group["name"])
        if maps:
            shown = "、".join(maps[:5])
            more = f" 等 {len(maps)} 张" if len(maps) > 5 else ""
            footer_parts.append(f"出现于 {shown}{more}")
        sections.append(
            Section(
                title=group["name"],
                lines=lines,
                highlight=material.is_rare,
                footer=" · ".join(footer_parts),
            )
        )

    # 可刷任务：走任务目标报酬推导
    tops, total = snapshot.top_quests_dropping(material, limit=MAX_QUESTS)
    if tops:
        lines = []
        for quest in tops:
            tag = "【活动】" if quest["is_event"] else ""
            level = quest["level"] or ""
            lines.append(
                Line.of(
                    (tag, "event"),
                    (quest["name"], "body"),
                    (f"  {level}", "rank"),
                    (f"  {quest['map'] or '未知地图'}", "muted"),
                    (f"  打{quest['monster']} ", "muted"),
                    (f"{_fmt_chance(quest['chance'])}", "chance"),
                )
            )
        footer = (
            f"共 {total} 个任务可刷，此处列出概率最高的 {len(tops)} 个"
            if total > len(tops)
            else f"共 {total} 个任务可刷"
        )
        sections.append(Section(title="可刷任务", lines=lines, footer=footer))

    # 任务通用素材报酬（只覆盖小部分消耗品，有才显示）
    reward_tops, reward_total = snapshot.top_quests_rewarding(
        material.item_id, limit=MAX_QUESTS
    )
    if reward_tops:
        lines = []
        for quest in reward_tops:
            tag = "【活动】" if quest["is_event"] else ""
            lines.append(
                Line.of(
                    (tag, "event"),
                    (quest["name"], "body"),
                    (f"  {quest['level']}", "rank"),
                    (f"  {quest['map'] or '未知地图'}", "muted"),
                    (f"  {_fmt_chance(quest['chance'])}", "chance"),
                )
            )
        sections.append(
            Section(
                title="任务报酬",
                lines=lines,
                footer=f"共 {reward_total} 个任务的结算奖励含该素材",
            )
        )

    # 采集点。
    #
    # 优先用「地图 · 节点」数据（来自游戏本体 item_pop_lot）：能明确写出
    # 「水没林 · 骨冢」这种具体采集点，而不只是地图名。
    # 旧快照没有这部分数据时，退回 Kiranico 的地图级采集点。
    node_groups = material.gathering_node_groups(MAX_GATHERING_MAPS)
    if node_groups:
        lines = []
        for group in node_groups:
            site = group.get("site") or 1
            label = group["node"] + (CIRCLED.get(site, str(site)) if site > 1 else "")
            for rank in group["ranks"]:
                outcomes = rank["outcomes"]
                shown = outcomes[:MAX_GATHERING_PER_MAP]
                segments = [
                    (group["map"], "body"),
                    (" · ", "muted"),
                    (label, "accent"),
                    (f" {rank['rank']}", "rank"),
                    ("　", "muted"),
                ]
                for index, outcome in enumerate(shown):
                    if index:
                        segments.append(("  ", "muted"))
                    segments.append((f"{_fmt_chance(outcome.get('chance'))}", "chance"))
                    segments.append(("→x", "muted"))
                    segments.append((f"{outcome.get('quantity') or 0}", "body"))
                if len(outcomes) > len(shown):
                    segments.append((f" 等{len(outcomes)}条", "muted"))
                lines.append(Line.of(*segments))
        sections.append(
            Section(
                title="采集点",
                lines=lines,
                footer="难度分下位/上位/大师；同地图同名节点的多个采集点用①②区分",
            )
        )
    else:
        map_groups = material.gathering_grouped(MAX_GATHERING_MAPS)
        if map_groups:
            lines = []
            for group in map_groups:
                for rank in group["ranks"]:
                    outcomes = rank["outcomes"]
                    shown = outcomes[:MAX_GATHERING_PER_MAP]
                    segments = [
                        (group["map"], "body"),
                        (f" {rank['rank']}", "rank"),
                        ("　", "muted"),
                    ]
                    for index, outcome in enumerate(shown):
                        if index:
                            segments.append(("  ", "muted"))
                        segments.append((f"{outcome.get('chance') or ''}", "chance"))
                        segments.append(("→", "muted"))
                        segments.append((f"{outcome.get('quantity') or ''}", "body"))
                    if len(outcomes) > len(shown):
                        segments.append((f" 等{len(outcomes)}条", "muted"))
                    lines.append(Line.of(*segments))
            sections.append(
                Section(
                    title="采集点",
                    lines=lines,
                    footer="采集点分下位/上位/大师等级",
                )
            )

    has_monster_source = bool(groups) or material.has_anomaly
    if not has_monster_source and not sections:
        sections.append(
            Section(
                title="暂无掉落记录",
                lines=[
                    Line.of(("源数据里没有该素材的怪物掉落或任务报酬记录。", "muted")),
                    Line.of(("它通常来自野外采集、交易或特定获取途径。", "muted")),
                ],
            )
        )
    elif not has_monster_source:
        # 没有怪物掉落，但还有别的途径：按实际存在的途径写说明，
        # 不要写死成「见任务信息」——采集类素材可能只有采集点。
        ways = []
        if material.gathering_nodes or material.gathering:
            ways.append("采集点")
        if material.has_anomaly:
            ways.append("傀异调查")
        if any(section.title == "任务报酬" for section in sections):
            ways.append("任务报酬")
        if any(section.title == "可刷任务" for section in sections):
            ways.append("可刷任务")
        hint = "、".join(ways) if ways else "其它途径"
        sections.append(
            Section(
                title="说明",
                lines=[
                    Line.of(
                        (f"该素材没有怪物掉落记录，获取途径见上面的{hint}。", "muted")
                    )
                ],
            )
        )

    # 「可做武器 / 可做装饰珠」摘要块（A1/A13）：只给名字与系统标签，
    # 完整列表交给 /mh 武器 与 /mh 技能 —— 素材卡放不下几十件武器。
    if specific_weapons:
        rows = []
        for weapon in specific_weapons[:MAX_WEAPON_LIST]:
            rows.append(
                Line.of(
                    (_systems_text(weapon), "tag"),
                    (weapon.get("name") or "", "body"),
                    (f"R{weapon.get('rarity') or '?'}", "value"),
                )
            )
        hidden = len(specific_weapons) - len(rows)
        sections.append(
            Section(
                title="可做武器",
                lines=rows,
                glyph="weapon",
                count=f"共 {len(specific_weapons)} 件",
                footer=(
                    f"另有 {hidden} 件；完整列表用 /mh 武器 {material.name}"
                    if hidden
                    else f"完整列表用 /mh 武器 {material.name}"
                ),
            )
        )
    if decorations:
        sections.append(
            Section(
                title="可做装饰珠",
                lines=[
                    Line.of(
                        (f"{item.get('slot')}孔", "tag"),
                        (item.get("name") or "", "body"),
                        (item.get("skill") or "", "value"),
                    )
                    for item in decorations[:MAX_DECO_LIST]
                ],
                glyph="skill",
                count=f"共 {len(decorations)} 个",
                footer=f"完整列表用 /mh 技能 {material.name}",
            )
        )

    return Card(
        title=material.name,
        metrics=metrics,
        sections=sections,
        footnote=_footnote(snapshot),
        rarity=material.rarity or None,
        badge=type_label,
    )


def build_monster_card(snapshot: Snapshot, monster: MonsterInfo) -> Card:
    """怪物卡：兽种 + 弱点 + 出现地图 + 按素材分块的掉落表。"""
    # 副标题改成指标条（A25 改动二）：中缀点串是最像生成式模板的一处写法，
    # 竖线分隔的指标条更省高度、也更容易扫读。
    metrics: list[tuple[str, str]] = []
    if monster.is_small:
        metrics.append(("类别", "小动物"))
    # 兽种放在最前面：它是「这是什么怪」的第一层信息（V1.4.2）。
    # 小动物在官方分类里不细分兽种，所以这里只在有值时显示。
    if monster.species:
        metrics.append(("兽种", monster.species))
    metrics.append(("掉落记录", f"{len(monster.drops)} 条"))
    if monster.alias:
        metrics.append(("别名", monster.alias))

    sections: list[Section] = []

    # 小动物的出现地图放在最上面——「去哪找它」比掉落率更常用
    if monster.is_small:
        if monster.map_names:
            lines = []
            for index in range(0, len(monster.map_names), 4):
                lines.append(
                    Line.of(("、".join(monster.map_names[index : index + 4]), "body"))
                )
            sections.append(Section(title="出现地图", lines=lines, glyph="map"))
        else:
            sections.append(
                Section(
                    title="出现地图",
                    lines=[Line.of(("源数据里没有记录栖息地图。", "muted"))],
                    glyph="map",
                )
            )

    # 弱点方块（A6：位置在出现地图之后、素材方块之前；A7：只做汇总一行）
    weakness_section = build_weakness_section(snapshot, monster)
    if weakness_section is not None:
        sections.append(weakness_section)

    # 一个素材一个方块，方块内是该素材的各种获取方式与概率。
    # 这样读起来是「这份素材怎么拿」，而不是在按难度铺开的长表里来回找同名素材。
    material_groups = monster.grouped_by_material(MAX_MATERIALS_PER_MONSTER)
    for group in material_groups:
        entries = group["entries"]
        name = _item_name(snapshot, entries[0]) or "未知素材"
        rarity = _item_rarity(snapshot, group["item_id"])

        lines = []
        for entry in entries[:MAX_ENTRIES_PER_MATERIAL]:
            # 概率必须留在**段末**：渲染器会把末尾的 chance 段右对齐成列并配量条
            lines.append(
                Line.of(
                    (f"{entry.get('rank_label') or ''} · ", "rank"),
                    (f"{entry.get('kind_label') or ''} ", "body"),
                    (f"{entry.get('quantity') or 0}个  ", "body"),
                    (f"{_fmt_chance(entry.get('chance'))}", "chance"),
                )
            )
        hidden = len(entries) - MAX_ENTRIES_PER_MATERIAL
        footer = f"另有 {hidden} 条获取方式" if hidden > 0 else ""
        sections.append(
            Section(
                title=name,
                lines=lines,
                footer=footer,
                # 稀有素材（稀有度 >= 7）的方块转金色，一眼看出值得刷的
                highlight=rarity >= RARE_RARITY,
            )
        )

    # 超出上限的素材不能静默丢掉，用一个小方块把名字列出来
    shown = len(material_groups)
    total_materials = monster.material_count()
    if total_materials > shown:
        rest = monster.grouped_by_material(total_materials)[shown:]
        names = "、".join(
            _item_name(snapshot, group["entries"][0]) or "未知素材" for group in rest
        )
        sections.append(
            Section(
                title="其它素材",
                lines=[Line.of((names, "muted"))],
                footer=f"另有 {len(rest)} 种素材，可用 /mh 素材 <名> 查详情",
            )
        )

    if not sections:
        sections.append(
            Section(
                title="暂无数据", lines=[Line.of(("没有查到该怪物的掉落。", "muted"))]
            )
        )

    return Card(
        title=monster.name,
        metrics=metrics,
        sections=sections,
        footnote=_footnote(snapshot),
        badge="小动物" if monster.is_small else "怪物",
    )


def build_quest_card(snapshot: Snapshot, quest: QuestInfo) -> Card:
    """任务卡：基本属性 + 奖励明细。"""
    parts = []
    if quest.enemy_level_label:
        parts.append(quest.enemy_level_label)
    if quest.level:
        parts.append(f"{quest.level}（★{quest.level_num}）")
    if quest.quest_type:
        parts.append(quest.quest_type)
    if quest.map_name:
        parts.append(quest.map_name)
    if quest.is_event:
        parts.append("活动任务")
    subtitle = " · ".join(parts)

    sections = []
    if quest.bosses:
        lines = []
        for index in range(0, len(quest.bosses), 4):
            chunk = "、".join(quest.bosses[index : index + 4])
            lines.append(Line.of((chunk, "body")))
        sections.append(Section(title="出场怪物", lines=lines))

    if quest.rewards:
        # 四类来源分开列（素材 / 主要目标 / 附加任务 / 兑换券）。
        # 混在一起时「主要目标」的稀有素材会被素材报酬淹没，而它恰恰是最该看到的。
        grouped: dict[str, list[dict]] = {}
        for reward in quest.rewards:
            grouped.setdefault(reward.get("source") or "素材", []).append(reward)
        for source in REWARD_SOURCE_ORDER:
            items = grouped.pop(source, None)
            if not items:
                continue
            lines = []
            for reward in sorted(items, key=lambda r: -float(r.get("chance") or 0))[
                :MAX_REWARDS_PER_SOURCE
            ]:
                style = "accent" if int(reward.get("rarity") or 0) >= 7 else "body"
                lines.append(
                    Line.of(
                        (reward.get("name") or "", style),
                        (f"  {reward.get('quantity') or 0}个 ", "body"),
                        (f"{_fmt_chance(reward.get('chance'))}", "chance"),
                    )
                )
            hidden = len(items) - len(lines)
            # 只有一类来源时不加后缀（避免「结算奖励·素材」这种冗余标题）
            multi = len({r.get("source") or "素材" for r in quest.rewards}) > 1
            sections.append(
                Section(
                    title=f"结算奖励·{source}" if multi else "结算奖励",
                    lines=lines,
                    footer=(
                        f"共 {len(items)} 项，另有 {hidden} 项未列出"
                        if hidden > 0
                        else f"共 {len(items)} 项"
                    ),
                )
            )
        # 未列入已知顺序的来源（理论上不会有，但别静默丢）
        for source, items in grouped.items():
            sections.append(
                Section(
                    title=f"结算奖励·{source}",
                    lines=[
                        Line.of(
                            (reward.get("name") or "", "body"),
                            (f"  {reward.get('quantity') or 0}个 ", "body"),
                            (f"{_fmt_chance(reward.get('chance'))}", "chance"),
                        )
                        for reward in items[:MAX_REWARDS_PER_SOURCE]
                    ],
                    count=f"{len(items)} 项",
                )
            )
    else:
        sections.append(
            Section(
                title="结算奖励",
                lines=[Line.of(("该任务没有记录到结算奖励。", "muted"))],
            )
        )

    return Card(
        title=quest.name,
        subtitle=subtitle,
        sections=sections,
        footnote=_footnote(snapshot),
        badge="任务",
    )


# --------------------------------------------------------------------------
# 各子命令的处理函数
# --------------------------------------------------------------------------


def handle_material(snapshot: Snapshot, argument: str) -> CommandResult:
    if not argument:
        return CommandResult(text="用法：/mh 素材 <素材名>\n例如：/mh 素材 龙玉")

    matches = snapshot.search_materials(argument, limit=12)
    if not matches:
        # 2.0.0：崛起优先，没命中再落到荒野（「辟兽的皮」这类荒野独有素材
        # 不必先知道它属于哪一作）。仍没命中才报错。
        if snapshot.has_wilds():
            wilds = handle_wilds_material(snapshot, argument)
            if wilds.card is not None:
                return wilds
        return CommandResult(
            text=f"没有找到名为「{argument}」的素材。可以只输入名字的一部分再试试。"
        )

    # 精确命中一条就直接出卡
    exact = [m for m in matches if m.score == 0]
    if len(exact) == 1:
        material = snapshot.material(exact[0].key)
        if material:
            return CommandResult(
                card=_with_wilds_hint(
                    snapshot, build_material_card(snapshot, material), exact[0].name
                )
            )

    if len(matches) == 1:
        material = snapshot.material(matches[0].key)
        if material:
            return CommandResult(
                card=_with_wilds_hint(
                    snapshot, build_material_card(snapshot, material), matches[0].name
                )
            )

    # 多条候选：列出来让用户挑
    lines = [f"「{argument}」匹配到 {len(matches)} 个素材，请回复更具体的名字："]
    for match in matches:
        material = snapshot.material(match.key)
        suffix = f"（稀有度 {material.rarity}）" if material else ""
        note = f"  {match.note}" if match.note else ""
        lines.append(f"· {match.name}{suffix}{note}")
    lines.append("")
    lines.append("例如：/mh 素材 " + matches[0].name)
    return CommandResult(text="\n".join(lines))


def handle_monster(snapshot: Snapshot, argument: str) -> CommandResult:
    if not argument:
        return CommandResult(text="用法：/mh 怪物 <怪物名>\n例如：/mh 怪物 爵银龙")

    matches = snapshot.search_monsters(argument, limit=12)
    if not matches:
        # 2.0.0：思路同上——崛起没命中就落到荒野
        if snapshot.has_wilds():
            wilds = handle_wilds_monster(snapshot, argument)
            if wilds.card is not None:
                return wilds
        return CommandResult(
            text=f"没有找到名为「{argument}」的怪物。可以只输入名字的一部分再试试。"
        )

    exact = [m for m in matches if m.score == 0]
    if len(exact) == 1 or len(matches) == 1:
        target = exact[0] if exact else matches[0]
        monster = snapshot.monster(target.key)
        if monster:
            return CommandResult(card=build_monster_card(snapshot, monster))

    lines = [f"「{argument}」匹配到 {len(matches)} 只怪物，请回复更具体的名字："]
    for match in matches:
        note = f"  {match.note}" if match.note else ""
        lines.append(f"· {match.name}{note}")
    lines.append("")
    lines.append("例如：/mh 怪物 " + matches[0].name)
    return CommandResult(text="\n".join(lines))


def handle_quest(snapshot: Snapshot, argument: str) -> CommandResult:
    if not argument:
        return CommandResult(text="用法：/mh 任务 <任务名>\n例如：/mh 任务 撕裂寂静者")

    matches = snapshot.search_quests(argument, limit=12)
    if not matches:
        return CommandResult(
            text=f"没有找到名为「{argument}」的任务。可以只输入名字的一部分再试试。"
        )

    exact = [m for m in matches if m.score == 0]
    if len(exact) == 1 or len(matches) == 1:
        target = exact[0] if exact else matches[0]
        quest = snapshot.quest(int(target.key))
        if quest:
            return CommandResult(card=build_quest_card(snapshot, quest))

    lines = [f"「{argument}」匹配到 {len(matches)} 个任务，请回复更具体的名字："]
    for match in matches:
        lines.append(f"· {match.name}")
    lines.append("")
    lines.append("例如：/mh 任务 " + matches[0].name)
    return CommandResult(text="\n".join(lines))


def handle_help(snapshot: Snapshot, argument: str) -> CommandResult:
    """`/mh help` 出图片；`/mh help <指令>` 出该指令的短文本。

    整页帮助必须出图——手机 QQ 是非等宽字体，19 行纯文本会被重排成一团。
    但指定指令时仍是文本，方便直接复制那条指令。
    """
    topic = (argument or "").strip()
    if not topic:
        return CommandResult(card=build_help_card(snapshot))
    return CommandResult(text=render_help(snapshot, topic))


# --------------------------------------------------------------------------
# V1.3.0 新增：武器 / 技能 / 弱点
# --------------------------------------------------------------------------

# 武器类型的中文名 -> 武器表键。用户可以在指令里追加类型来收窄结果
# （A14：「/mh 武器 <素材名> <武器类别>」显示该类型全部）。
WEAPON_TYPE_LABELS = {
    "大剑": "great_sword",
    "太刀": "long_sword",
    "片手剑": "short_sword",
    "单手剑": "short_sword",
    "双剑": "dual_blades",
    "双刀": "dual_blades",
    "大锤": "hammer",
    "锤": "hammer",
    "狩猎笛": "horn",
    "笛": "horn",
    "长枪": "lance",
    "铳枪": "gun_lance",
    "斩击斧": "slash_axe",
    "斩斧": "slash_axe",
    "盾斧": "charge_axe",
    "充能斧": "charge_axe",
    "操虫棍": "insect_glaive",
    "虫棍": "insect_glaive",
    "弓": "bow",
    "轻弩": "light_bowgun",
    "重弩": "heavy_bowgun",
}

# 配方系统 -> 行内标签
SYSTEM_LABELS = {
    "product": "生产",
    "process": "强化",
    "change": "百龙强化",
    "qurious": "怪异炼化",
}

# 「怪物系列 + 武器类型」的复合查询（例：伞鸟枪 / 雷神龙盾斧）。
# 按后缀长度降序匹配，保证「铳枪」不会被「枪」抢先命中。
COMPOUND_SUFFIXES = sorted(
    (
        ("大剑", "great_sword"),
        ("太刀", "long_sword"),
        ("片手剑", "short_sword"),
        ("片手", "short_sword"),
        ("双剑", "dual_blades"),
        ("双刀", "dual_blades"),
        ("大锤", "hammer"),
        ("锤", "hammer"),
        ("狩猎笛", "horn"),
        ("笛", "horn"),
        ("长枪", "lance"),
        ("铳枪", "gun_lance"),
        ("枪", "lance"),
        ("铳", "gun_lance"),
        ("斩击斧", "slash_axe"),
        ("斩斧", "slash_axe"),
        ("充能斧", "charge_axe"),
        ("盾斧", "charge_axe"),
        ("操虫棍", "insect_glaive"),
        ("虫棍", "insect_glaive"),
        ("棍", "insect_glaive"),
        ("弓", "bow"),
        ("轻弩", "light_bowgun"),
        ("重弩", "heavy_bowgun"),
        ("弩", "light_bowgun"),
    ),
    key=lambda pair: -len(pair[0]),
)


def _type_zh_of(weapon_type: str | None) -> str:
    """武器表键 -> 中文名（取最短别名，如 lance -> 长枪）。"""
    if not weapon_type:
        return ""
    candidates = [
        label for label, key in WEAPON_TYPE_LABELS.items() if key == weapon_type
    ]
    return min(candidates, key=len) if candidates else ""


def _split_series_query(query: str) -> tuple[str, str | None]:
    """把「伞鸟枪」拆成 (`伞鸟`, 长枪)；拆不出类型时返回 (`伞鸟枪`, None)。

    只有在**去掉后缀后还剩内容**时才认（否则「弓」这类单字类型会被整段吃掉）。
    """
    for suffix, weapon_type in COMPOUND_SUFFIXES:
        if query.endswith(suffix) and len(query) > len(suffix):
            return query[: -len(suffix)], weapon_type
    return query, None


# 武器类型专属信息（A22 追加：盾斧的瓶、斩斧的瓶、铳枪的炮击都要显示）
SPECIAL_LABELS = {
    "bottle": "瓶",
    "fire": "炮击",
    "fire_lv": "炮击等级",
    "insect_lv": "猎虫等级",
    "charge_lv": "蓄力等级",
}

ELEMENT_LABELS = {
    "Fire": "火",
    "Water": "水",
    "Thunder": "雷",
    "Ice": "冰",
    "Dragon": "龙",
    "Poison": "毒",
    "Sleep": "睡眠",
    "Paralyze": "麻痹",
    "Bomb": "爆破",
    "None": "—",
    # 肉质表用的是小写键，且雷写作 elect
    "fire": "火",
    "water": "水",
    "ice": "冰",
    "elect": "雷",
    "dragon": "龙",
}

MOTION_LABELS = {"slash": "斩", "strike": "打", "shell": "射"}

# 没有武器类型的「武器名 -> 详情」上限
MAX_WEAPON_LIST = 4  # 不带类型时按稀有度降序只列 4 件（A14）
MAX_WEAPONS_PER_TYPE = 0  # 0 = 不截断（A14/A24：带类型时显示该类型全部）
MAX_DECO_LIST = 8  # 装饰品列表上限（A24）
MAX_ACHIEVEMENT_SEARCH = 12  # 成就搜索结果上限
MAX_ACHIEVEMENT_LIST = 6  # 搜索结果卡里展开几条（每条带描述，占两行）
MAX_SUGGESTIONS = 3  # 上下文帮助最多给几条建议


def _weapon_type_zh(snapshot: Snapshot, weapon: dict) -> str:
    return (weapon.get("type_zh") or "").strip() or weapon.get("type") or "武器"


def _slot_text(slots: list) -> str:
    """`slot_num_list` 的读法：下标 = 等级-1，值 = 该等级孔的个数。"""
    parts = []
    for level, count in enumerate(slots or [], start=1):
        if count:
            parts.append(f"Lv{level}×{count}")
    return " + ".join(parts)


def _systems_text(weapon: dict) -> str:
    systems = weapon.get("systems") or []
    if not systems:
        return ""
    labels = [SYSTEM_LABELS.get(system, system) for system in systems]
    return "[" + "/".join(labels) + "]"


def build_weakness_section(snapshot: Snapshot, monster: MonsterInfo) -> Section | None:
    """弱点方块：汇总一行（A6 放在出现地图之后、素材方块之前；A7 只做汇总）。"""
    weakness = monster.weakness or {}
    elements = weakness.get("elements") or {}
    motion = weakness.get("motion") or {}
    if not elements and not motion:
        return None

    element_line = " · ".join(
        f"{ELEMENT_LABELS.get(key, key)} {elements.get(key, 0)}"
        for key in ("fire", "water", "elect", "ice", "dragon")
        if key in elements
    )
    motion_line = " · ".join(
        f"{MOTION_LABELS.get(key, key)} {motion.get(key, 0)}"
        for key in ("slash", "strike", "shell")
        if key in motion
    )
    immune = "、".join(
        ELEMENT_LABELS.get(key, key) for key in (weakness.get("immune") or [])
    )

    lines = [
        Line.of(("属性", "tag"), (element_line, "body")),
        Line.of(("肉质", "tag"), (motion_line, "body")),
    ]
    if immune:
        # 免疫单独一行：它是「完全打不动」的信息，比数值更该被看见
        lines.append(Line.of(("免疫", "tag"), (immune, "body")))

    return Section(
        title="弱点",
        lines=lines,
        glyph="note",
        count="通常状态",
        # 这一块只给「全部位最高值」，具体到每个部位看 /mh 肉质
        footer=(f"各项取全部位最高值；查具体部位肉质用 /mh 肉质 {monster.name}"),
    )


def build_series_card(
    snapshot: Snapshot,
    label: str,
    series_names: list[str],
    weapons: list[dict],
    weapon_type: str | None = None,
) -> Card:
    """武器系列卡：某只怪衍生系列里的武器（例：伞鸟枪 → 伞鸟衍生的长枪）。"""
    type_zh = _type_zh_of(weapon_type)
    metrics = [
        ("系列", " / ".join(series_names)),
        ("武器", f"{len(weapons)} 把"),
    ]
    if type_zh:
        metrics.append(("类型", type_zh))

    rows = [
        Line.of(
            (f"R{weapon.get('rarity') or '?'}", "rank"),
            (weapon.get("name") or "", "body"),
            (_systems_text(weapon), "tag"),
        )
        for weapon in weapons
    ]
    # 标题用系列名而不是用户的原文——「伞鸟枪 的长枪」会重复，
    # 「伞鸟衍生的长枪」才读得通。
    base = series_names[0] if series_names else label
    title = f"{base}的{type_zh}" if type_zh else f"{base}的武器"
    return Card(
        title=label,
        sections=[
            Section(
                title=title,
                lines=rows,
                glyph="weapon",
                count=f"共 {len(weapons)} 把",
                # 系列里的武器往往十几到几十把，两列排版控高度
                kind="grid",
                footer="同一系列即同一只怪衍生的整条武器树",
            )
        ],
        badge="武器系列",
        metrics=metrics,
        footnote=_footnote(snapshot),
    )


def build_weapon_list_card(
    snapshot: Snapshot,
    material_name: str,
    material: MaterialInfo | None,
    specific: list[dict],
    category: list[dict],
    weapon_type: str | None = None,
) -> Card:
    """「素材 -> 可做武器」（A12/A14）。"""
    type_zh = ""
    if weapon_type:
        for label, key in WEAPON_TYPE_LABELS.items():
            if key == weapon_type:
                type_zh = label
                break

    metrics = [("可做武器", f"{len(specific)} 件")]
    if category:
        # 类别命中只给汇总数字（A20）——它动辄几百件，逐条列会把重点淹掉
        metrics.append(("可拿它顶", f"{len(category)} 件"))
    if type_zh:
        metrics.append(("限定", type_zh))

    sections: list[Section] = []
    if specific:
        head = specific[: MAX_WEAPONS_PER_TYPE or len(specific)]
        if not weapon_type:
            head = specific[:MAX_WEAPON_LIST]
        rows = []
        for weapon in head:
            rows.append(
                Line.of(
                    (_systems_text(weapon), "tag"),
                    (weapon.get("name") or "", "body"),
                    (f"R{weapon.get('rarity') or '?'}", "value"),
                )
            )
        rest = len(specific) - len(rows)
        footer = f"另有 {rest} 件" if rest else ""
        if not weapon_type and len(specific) > MAX_WEAPON_LIST:
            footer = (
                f"另有 {rest} 件；加武器类型看全部，例如 /mh 武器 {material_name} 太刀"
            )
        sections.append(
            Section(
                title="可做武器" + (f" · {type_zh}" if type_zh else ""),
                lines=rows,
                glyph="weapon",
                count="按稀有度" if not weapon_type else "全部",
                footer=footer,
                # 带类型时语义是「该类型全部」，件数可能几十，走两列压高度
                kind="grid" if weapon_type else "rows",
            )
        )

    if category:
        sections.append(
            Section(
                title="类别需求",
                lines=[
                    Line.of(
                        ("这些武器要求的是类别，不是点名要它", "muted"),
                    )
                ],
                glyph="note",
                footer=f"共 {len(category)} 件武器的类别槽可以拿它顶，此处不逐条列出",
            )
        )

    if not sections:
        sections.append(
            Section(
                title="可做武器",
                lines=[Line.of(("没有武器会用到它", "muted"))],
                glyph="weapon",
            )
        )

    return Card(
        title=material_name,
        sections=sections,
        rarity=material.rarity if material else None,
        badge="素材",
        metrics=metrics,
        footnote=_footnote(snapshot),
    )


def build_weapon_detail_card(snapshot: Snapshot, weapon_key: str) -> Card | None:
    """武器详情卡（A14 + A22）：攻击/会心/属性/防御 + 锋利度 + 孔位（含百龙孔）+ 固有属性 + 派生 + 素材。"""
    weapon = snapshot.weapon(weapon_key)
    if not weapon:
        return None

    element = weapon.get("element") or {}
    element_text = "—"
    if element.get("type") and element.get("type") != "None":
        label = ELEMENT_LABELS.get(element["type"], element["type"])
        element_text = f"{label} {element.get('val') or 0}"

    metrics = [
        ("攻击", str(weapon.get("atk") if weapon.get("atk") is not None else "—")),
        ("会心", f"{weapon.get('crit') or 0}%"),
        ("属性", element_text),
    ]
    if weapon.get("def"):
        metrics.append(("防御", f"+{weapon['def']}"))

    sections: list[Section] = []

    # 锋利度：弓与弩没有这个字段（源数据里就是缺键），整块不画
    sharpness = weapon.get("sharpness")
    if sharpness:
        footer = ""
        if weapon.get("takumi"):
            footer = f"匠：共 +{weapon['takumi']}"
        sections.append(
            Section(
                title="锋利度",
                kind="sharpness",
                data={"values": sharpness},
                footer=footer,
            )
        )

    slots = weapon.get("slots") or []
    if any(slots) or any(weapon.get("hyakuryu_slots") or []):
        sections.append(
            Section(
                title="孔位",
                kind="slots",
                data={"normal": slots, "rampage": weapon.get("hyakuryu_slots") or []},
                footer="Lv 为孔位等级，×N 为该等级的孔数",
            )
        )

    special = weapon.get("special") or {}
    if special:
        rows = []
        for key, value in special.items():
            label = SPECIAL_LABELS.get(key, key)
            if isinstance(value, list):
                value = " ".join(str(item) for item in value)
            rows.append(Line.of((label, "tag"), (str(value), "body")))
        sections.append(
            Section(
                title="固有属性",
                lines=rows,
                glyph="weapon",
                footer="武器类型决定的信息（盾斧/斩击斧的瓶、铳枪的炮击等）",
            )
        )

    # 派生：父（由什么强化而来）与子（能强化成什么）都要显示。
    # V1.3.1 之前只有父，用户看不到这把武器还能往哪升。
    derive_rows: list[Line] = []
    parent_key = weapon.get("parent")
    if parent_key:
        parent = snapshot.weapon(parent_key)
        parent_name = (parent or {}).get("name") or parent_key
        derive_rows.append(
            Line.of(("来源", "tag"), (parent_name, "body"), ("强化而来", "muted"))
        )
    for child in snapshot.children_of(weapon_key):
        derive_rows.append(
            Line.of(
                ("可强化为", "tag"),
                (child.get("name") or "", "body"),
                (f"R{child.get('rarity') or '?'}", "value"),
            )
        )
    if derive_rows:
        sections.append(
            Section(
                title="派生",
                lines=derive_rows,
                glyph="weapon",
                footer="" if parent_key else "这是这条派生树的起点",
            )
        )

    recipe_rows: list[Line] = []
    recipe_footer = ""
    for system, recipe in snapshot.recipes_of(weapon_key).items():
        label = SYSTEM_LABELS.get(system, system)
        for item_id, count in (recipe.get("materials") or [])[:4]:
            recipe_rows.append(
                Line.of(
                    (f"[{label}]", "tag"),
                    (_item_name(snapshot, {"item_id": str(item_id)}), "body"),
                    (f"×{count}", "value"),
                )
            )
        category = recipe.get("category")
        if isinstance(category, list) and len(category) >= 3:
            recipe_rows.append(
                Line.of(
                    (f"[{label}]", "tag"),
                    (f"（类别）{category[2]}", "muted"),
                    (f"×{category[1]}", "value"),
                )
            )
    if recipe_rows:
        sections.append(
            Section(
                title="所需素材",
                lines=recipe_rows[:10],
                glyph="note",
                footer=recipe_footer or "同一系统内多条配方按行列出",
            )
        )

    # 解锁条件（V1.5.0）：武器可能「生产」一套门槛、「强化」另一套，
    # 相同文案合并、不同则按系统标注。
    unlock_rows = _weapon_unlock_rows(snapshot, weapon)
    if unlock_rows:
        sections.append(
            _unlock_section(
                snapshot, unlock_rows, footer="来自游戏数据的进度/怪物/素材门槛"
            )
        )

    return Card(
        title=weapon.get("name") or weapon_key,
        sections=sections,
        rarity=weapon.get("rarity"),
        badge=_weapon_type_zh(snapshot, weapon),
        metrics=metrics,
        footnote=_footnote(snapshot),
    )


def build_skill_card(snapshot: Snapshot, skill: str, decorations: list[dict]) -> Card:
    """技能卡：**效果（总述 + 逐等级）** + 装饰珠与配方（V1.4.1）。

    一个技能最多对应 4 颗珠（实测 161 个技能里最大的就是 4），
    所以配方行最多 4 行、约 +124px，且实测 788px 宽度内不会换行。
    """
    metrics = [("可用装饰珠", f"{len(decorations)} 个")]
    if decorations:
        metrics.append(
            (
                "孔位范围",
                f"Lv{decorations[0].get('slot')}–Lv{decorations[-1].get('slot')}",
            )
        )

    sections: list[Section] = []

    # ---- 效果（V1.4.1）----
    effect = snapshot.skill_effect(skill)
    levels = [text for text in (effect.get("levels") or []) if text]
    explain = effect.get("explain") or ""
    if explain or levels:
        effect_lines: list[Line] = []
        if explain:
            effect_lines.append(Line.of((explain, "body")))
        # 等级从 1 开始（源数据的下标是 0 基，已在提取时 +1 对齐）
        for index, text in enumerate(effect.get("levels") or [], start=1):
            if text:
                effect_lines.append(Line.of((f"Lv{index}", "tag"), (text, "body")))
        sections.append(
            Section(
                title="效果",
                lines=effect_lines,
                glyph="skill",
                count=f"{len(levels)} 级" if len(levels) > 1 else "",
                footer="" if levels else "百龙技能固定 Lv1，没有分级效果",
            )
        )
        if levels:
            metrics.append(("最高等级", f"Lv{len(effect.get('levels') or [])}"))

    # ---- 装饰珠（含配方）----
    lines: list[Line] = []
    for item in decorations[:MAX_DECO_LIST]:
        lines.append(
            Line.of(
                (f"{item.get('slot')}孔", "tag"),
                (item.get("name") or "", "body"),
                (f"技能 Lv{item.get('skill_lv')}", "value"),
            )
        )
        recipe = _deco_recipe_text(snapshot, item)
        if recipe:
            lines.append(Line.of((f"　素材：{recipe}", "muted")))
        # 解锁条件（A17=B）：每颗珠单独一行。
        # 实测普通珠 244/244 都有至少一条门槛，所以「有没有门槛」没有区分度，
        # 直接写出来比让用户再去查一次更省事。
        unlock_rows = _unlock_rows(
            snapshot,
            item.get("unlock"),
            recipe_items=item.get("materials") or [],
            show_monster=_show_monster_unlock(item.get("kind")),
        )
        if unlock_rows:
            joined = "，".join(detail for _label, detail in unlock_rows)
            lines.append(Line.of((f"　解锁：{joined}", "muted")))
    sections.append(
        Section(
            title="提供该技能的装饰珠",
            lines=lines,
            glyph="skill",
            count="按孔位",
            footer="孔位等级即珠子能镶嵌的最小孔；技能等级是单颗珠提供的等级",
        )
    )

    # ---- 提供该技能的防具（2.0.0）----
    # 放在装饰珠之后：查技能的人先看怎么配珠，再看哪套防具自带。
    armor_section = build_armor_skill_section(snapshot, skill)
    if armor_section is not None:
        if armor_section.count != "0 件":
            metrics.append(("可用防具", armor_section.count.replace("共 ", "")))
        sections.append(armor_section)

    return Card(
        title=skill,
        sections=sections,
        badge="技能",
        metrics=metrics,
        footnote=_footnote(snapshot),
    )


def build_material_deco_card(
    snapshot: Snapshot,
    material_name: str,
    material: MaterialInfo | None,
    decorations: list[dict],
) -> Card:
    """「素材 -> 可做装饰珠」（每颗珠附一行配方，V1.4.0 起）。"""
    lines: list[Line] = []
    for item in decorations[:MAX_DECO_LIST]:
        lines.append(
            Line.of(
                (f"{item.get('slot')}孔", "tag"),
                (item.get("name") or "", "body"),
                (f"{item.get('skill')}", "value"),
            )
        )
        recipe = _deco_recipe_text(snapshot, item)
        if recipe:
            lines.append(Line.of((f"　素材：{recipe}", "muted")))
    return Card(
        title=material_name,
        sections=[
            Section(
                title="可做装饰珠",
                lines=lines,
                glyph="skill",
                count=f"共 {len(decorations)} 个",
                footer=(
                    f"另有 {len(decorations) - MAX_DECO_LIST} 个"
                    if len(decorations) > MAX_DECO_LIST
                    else ""
                ),
            )
        ],
        rarity=material.rarity if material else None,
        badge="素材",
        metrics=[("可做装饰珠", f"{len(decorations)} 个")],
        footnote=_footnote(snapshot),
    )


def _deco_recipe_text(snapshot: Snapshot, deco: dict) -> str:
    """一颗珠的配方写成一行：`修罗原珠×5、金狮子的黑毛×3`。

    百龙珠的类别需求也带上——它只记「评价值」不记个数，所以写「评价值 N」。
    """
    pieces = []
    for item_id, count in deco.get("materials") or []:
        pieces.append(f"{_item_name(snapshot, {'item_id': str(item_id)})}×{count}")
    category = deco.get("category") or {}
    if category.get("name"):
        point = category.get("point")
        pieces.append(
            f"{category['name']}（评价值 {point}）" if point else category["name"]
        )
    return "、".join(pieces)


def handle_weapon(snapshot: Snapshot, argument: str) -> CommandResult:
    """`/mh 武器 <素材名或武器名> [武器类型]` —— 同命令双向自动识别（A12）。"""
    if not argument:
        return CommandResult(
            text=(
                "用法：/mh 武器 <素材名或武器名> [武器类型]\n"
                "例如：/mh 武器 怪异化的皮\n"
                "      /mh 武器 怪异化的皮 太刀\n"
                "      /mh 武器 炎火杰大剑"
            )
        )

    tokens = argument.split()
    weapon_type = None
    if len(tokens) >= 2 and tokens[-1] in WEAPON_TYPE_LABELS:
        weapon_type = WEAPON_TYPE_LABELS[tokens[-1]]
        tokens = tokens[:-1]
    query = " ".join(tokens).strip()

    # 先试「怪物系列 + 武器类型」（V1.3.1）：例「伞鸟枪」「雷神龙盾斧」。
    # 这类说法指的是「这只怪衍生出来的那条武器树里的某类武器」。
    if query:
        prefix, compound_type = _split_series_query(query)
        effective_type = weapon_type or compound_type
        series_names = snapshot.series_matching(prefix)
        if series_names:
            weapons = snapshot.weapons_in_series(series_names, effective_type)
            if weapons:
                return CommandResult(
                    card=build_series_card(
                        snapshot, query, series_names, weapons, effective_type
                    )
                )

    # 素材与武器都查一遍，再按**匹配质量**决定走哪条分支。
    #
    # 不能简单地「素材优先」：实测查「钢剑」（武器精确名）会被素材侧的
    # 模糊匹配抢走——「钢剑」与素材「钢蛋」编辑距离为 1，于是返回了「钢蛋」的
    # 武器列表。规则改成：**精确的武器名胜过模糊的素材名**，
    # 只有素材也精确命中（或两边命中质量相同）时才让素材优先（A12）。
    material_matches = snapshot.search_materials(query, limit=6)
    weapon_matches = snapshot.search_weapons(query, limit=12)
    best_material = next((m for m in material_matches if not m.ambiguous), None)
    best_weapon = next((m for m in weapon_matches if not m.ambiguous), None)

    use_weapon = best_weapon is not None and (
        best_material is None or best_weapon.score < best_material.score
    )

    if not use_weapon and best_material is not None:
        material = snapshot.material(best_material.key)
        specific, category = snapshot.weapons_for_material(
            best_material.key, weapon_type
        )
        card = build_weapon_list_card(
            snapshot, best_material.name, material, specific, category, weapon_type
        )
        if best_material.note:
            card.subtitle = best_material.note
        return CommandResult(card=card)

    if best_weapon is not None:
        card = build_weapon_detail_card(snapshot, best_weapon.key)
        if card:
            if best_weapon.note:
                card.subtitle = best_weapon.note
            return CommandResult(card=card)

    # 没命中：如果两边都有模糊候选，把候选列出来让用户挑
    if material_matches:
        lines = [f"「{query}」同时接近几个素材，请回复更具体的名字："]
        lines.extend(f"· {m.name}" for m in material_matches)
        return CommandResult(text="\n".join(lines))
    if not weapon_matches:
        return CommandResult(
            text=f"没有找到名为「{query}」的素材或武器。可以只输入名字的一部分再试试。"
        )

    lines = [f"「{query}」匹配到 {len(weapon_matches)} 把武器，请回复更具体的名字："]
    for match in weapon_matches:
        note = f"  {match.note}" if match.note else ""
        lines.append(f"· {match.name}{note}")
    lines.append("")
    lines.append("例如：/mh 武器 " + weapon_matches[0].name)
    return CommandResult(text="\n".join(lines))


def handle_skill(snapshot: Snapshot, argument: str) -> CommandResult:
    """`/mh 技能 <技能名 / 装饰珠名 / 素材名>` —— 三向自动识别。

    ## 为什么必须「精确名优先」

    实测 **161 个技能名里有 20 个是某个珠名的前缀**（`心眼`→`心眼珠`、
    `匠`→`匠珠`、`快吃`、`合气`、`激励`…）。如果按「先试技能、再试素材」的顺序
    一路模糊下去，`/mh 技能 心眼` 会在「技能心眼」和「心眼珠系列」之间摇摆。
    好在装饰珠名与技能名、素材名三者的交集为空，所以：
    **谁精确命中就用谁**，都只有模糊命中时再按匹配质量排序。
    """
    if not argument:
        return CommandResult(
            text=(
                "用法：/mh 技能 <技能名 / 装饰珠名 / 素材名>\n"
                "例如：/mh 技能 攻击\n"
                "      /mh 技能 攻击珠\n"
                "      /mh 技能 修罗原珠"
            )
        )

    query = argument.strip()
    skill_matches = snapshot.search_skills(query, limit=6)
    deco_matches = snapshot.search_decorations(query, limit=6)
    material_matches = snapshot.search_materials(query, limit=6)

    def _exact(matches):
        return next((m for m in matches if m.score == 0 and not m.ambiguous), None)

    # 1) 精确命中：技能 > 装饰珠 > 素材（三者名字本来不重叠，顺序只是兜底）
    target = _exact(skill_matches)
    if target is not None:
        decorations = snapshot.decorations_for_skill(target.name)
        if decorations:
            return CommandResult(
                card=build_skill_card(snapshot, target.name, decorations)
            )

    target = _exact(deco_matches)
    if target is not None:
        deco = snapshot.decoration(target.key)
        if deco:
            return CommandResult(card=build_decoration_card(snapshot, deco))

    target = _exact(material_matches)
    if target is not None:
        return _skill_material_result(snapshot, target)

    # 2) 没有精确命中，按匹配质量挑最接近的一类
    candidates = []
    for rank, matches in enumerate((skill_matches, deco_matches, material_matches)):
        best = next((m for m in matches if not m.ambiguous), None)
        if best is not None:
            candidates.append((best.score, rank, best, matches))
    if candidates:
        candidates.sort(key=lambda item: (item[0], item[1]))
        _score, rank, best, matches = candidates[0]
        if len(matches) == 1 or best.score <= 2:
            if rank == 0:
                decorations = snapshot.decorations_for_skill(best.name)
                if decorations:
                    card = build_skill_card(snapshot, best.name, decorations)
                    if best.note:
                        card.subtitle = best.note
                    return CommandResult(card=card)
            elif rank == 1:
                deco = snapshot.decoration(best.key)
                if deco:
                    card = build_decoration_card(snapshot, deco)
                    if best.note:
                        card.subtitle = best.note
                    return CommandResult(card=card)
            else:
                return _skill_material_result(snapshot, best)

    # 3) 都不确定：把候选列出来让用户挑
    for label, matches in (
        ("技能", skill_matches),
        ("装饰珠", deco_matches),
        ("素材", material_matches),
    ):
        if matches:
            lines = [f"「{query}」同时接近几个{label}，请回复更具体的名字："]
            lines.extend(f"· {m.name}" for m in matches)
            return CommandResult(text="\n".join(lines))

    return CommandResult(
        text=f"没有找到名为「{query}」的技能、装饰珠或素材。可以只输入名字的一部分再试试。"
    )


def _skill_material_result(snapshot: Snapshot, target) -> CommandResult:
    """「素材 -> 可做装饰珠」分支。"""
    decorations = snapshot.decorations_for_material(target.key)
    material = snapshot.material(target.key)
    if not decorations:
        return CommandResult(
            text=(
                f"没有装饰珠需要「{target.name}」。"
                f"可以用 /mh 素材 {target.name} 看它的其他用途。"
            )
        )
    card = build_material_deco_card(snapshot, target.name, material, decorations)
    if target.note:
        card.subtitle = target.note
    return CommandResult(card=card)


# --------------------------------------------------------------------------
# V1.4.0：分部位肉质 / 装饰品
# --------------------------------------------------------------------------

# 肉质表的列（游戏内猎人笔记的顺序：物理三列 -> 五属性 -> 晕）。
# 注意**雷在冰之前**，与 mhrice 的键序（fire/water/ice/elect/dragon）不同。
MEAT_HEADERS = ("斩", "打", "弹", "火", "水", "雷", "冰", "龙", "晕")
MEAT_GROUPS = (
    {"start": 0, "end": 2, "name": "物理"},
    {"start": 3, "end": 7, "name": "属性"},
)
MEAT_WEAK_THRESHOLD = 45  # 物理肉质 ≥45 可触发「弱点特效」
MEAT_STATE_DELTA = 10  # 与通常状态相差多少才算「有变化」
MEAT_STATE_MAX = 4  # 最多展示几个变化状态
MEAT_STATE_FIELDS = 3  # 每个状态最多写几处变化


def _meat_state_lines(parts: list[dict]) -> tuple[list[Line], str]:
    """把「状态变体」整理成几行说明。

    ## 为什么叫「变化状态 N」而不是「愤怒时」

    源数据里**没有任何字段**把变体下标关联到状态名（1788 个肉质 group 的键集合
    完全一致，`parts_break_data` / `anger_data` 都对不上）。外部图鉴同样只把它们
    编号成「变化状态 1/2/3」，所以沿用这个说法——这是玩家在图鉴里能看到的
    同一套编号，不是我们编的标签。

    ## 只列变化明显的

    与通常状态相差 <10 的格子视为无变化（同一部位常有几份几乎相同的冗余变体）。
    状态按「变化格数」降序，最多取 4 个，其余在脚注里说明。
    """
    if not parts:
        return [], ""
    variant_count = max(len(part["v"]) for part in parts)
    if variant_count <= 1:
        return [], ""

    candidates = []
    identical = 0
    for variant in range(1, variant_count):
        changes = []
        for part in parts:
            values = part["v"]
            if variant >= len(values):
                continue
            base = values[0]
            current = values[variant]
            for column, new_value in enumerate(current):
                old_value = base[column] if column < len(base) else 0
                if abs(new_value - old_value) >= MEAT_STATE_DELTA:
                    changes.append((part["n"], column, old_value, new_value))
        if not changes:
            identical += 1
            continue
        candidates.append((variant, changes))

    if not candidates:
        return [], "所有状态变体的肉质与通常状态一致"

    candidates.sort(key=lambda item: -len(item[1]))
    candidates = candidates[:MEAT_STATE_MAX]

    lines = []
    for variant, changes in candidates:
        changes.sort(key=lambda item: -abs(item[3] - item[2]))
        pieces = [
            f"{name} {MEAT_HEADERS[column]} {old}→{new}"
            for name, column, old, new in changes[:MEAT_STATE_FIELDS]
        ]
        if len(changes) > MEAT_STATE_FIELDS:
            pieces.append(f"等 {len(changes)} 处")
        lines.append(
            Line.of((f"变化状态{variant}", "tag"), ("、".join(pieces), "body"))
        )

    notes = []
    hidden_states = variant_count - 1 - len(candidates)
    if hidden_states > 0:
        notes.append(f"另有 {hidden_states} 个状态的差异小于 {MEAT_STATE_DELTA}")
    if identical:
        notes.append(f"{identical} 个状态与通常状态完全一致")
    return lines, "；".join(notes)


def build_meat_card(snapshot: Snapshot, monster: MonsterInfo) -> Card:
    """分部位肉质卡。"""
    parts = list(monster.meat or [])
    rows = [[part["n"], *(part["v"][0] if part["v"] else [])] for part in parts]
    sections = [
        Section(
            title="肉质（通常状态）",
            kind="table",
            count=f"{len(parts)} 个部位",
            data={
                "headers": list(MEAT_HEADERS),
                "groups": list(MEAT_GROUPS),
                "rows": rows,
                "highlight": {"from": 0, "to": 2, "min": MEAT_WEAK_THRESHOLD},
            },
            footer=(
                f"物理肉质 ≥{MEAT_WEAK_THRESHOLD}（橙色）可触发「弱点特效」；"
                "0 表示完全无效"
            ),
        )
    ]

    state_lines, state_note = _meat_state_lines(parts)
    if state_lines:
        sections.append(
            Section(
                title="状态变化",
                lines=state_lines,
                glyph="note",
                count="部分状态" if state_note else "",
                footer=state_note or "状态名在源数据里没有记录，只能按图鉴的编号称呼",
            )
        )
    elif state_note:
        sections.append(
            Section(
                title="状态变化",
                lines=[Line.of((state_note, "muted"))],
                glyph="note",
            )
        )

    variant_count = max((len(part["v"]) for part in parts), default=1)
    # 兽种放在最前面，与怪物卡保持一致（同一种怪的卡在两处可对照）
    metrics: list[tuple[str, str]] = []
    if monster.species:
        metrics.append(("兽种", monster.species))
    metrics.append(("部位", f"{len(parts)} 个"))
    metrics.append(("状态", f"{variant_count} 种" if variant_count > 1 else "无变化"))
    return Card(
        title=monster.name,
        sections=sections,
        metrics=metrics,
        badge="肉质",
        footnote=_footnote(snapshot),
    )


def build_decoration_card(snapshot: Snapshot, deco: dict) -> Card:
    """单颗装饰珠的详情卡（V1.4.0 加回 `/mh 装饰品`）。"""
    slot = deco.get("slot")
    skill = deco.get("skill") or ""
    skill_lv = deco.get("skill_lv")
    metrics = [("孔位", f"{slot}孔" if slot else "—")]
    if skill:
        metrics.append(("技能", f"{skill} Lv{skill_lv}" if skill_lv else skill))
    if deco.get("rarity"):
        metrics.append(("稀有度", f"R{deco['rarity']}"))

    rows = []
    for item_id, count in deco.get("materials") or []:
        rows.append(
            Line.of(
                (_item_name(snapshot, {"item_id": str(item_id)}), "body"),
                (f"×{count}", "value"),
            )
        )
    category = deco.get("category") or {}
    if category.get("name"):
        point = category.get("point")
        rows.append(
            Line.of(
                ("另需", "tag"),
                (category["name"], "body"),
                (f"评价值 {point}" if point else "任一", "value"),
            )
        )

    sections = [
        Section(
            title="所需素材",
            lines=rows or [Line.of(("源数据里没有这颗珠的配方", "muted"))],
            glyph="note",
            footer=(
                "百龙珠的类别需求只记「评价值」，不记个数"
                if category.get("name")
                else ""
            ),
        )
    ]

    # 解锁条件（V1.5.0）。三个字段并列，逐条列出。
    unlock_rows = _unlock_rows(
        snapshot,
        deco.get("unlock"),
        recipe_items=deco.get("materials") or [],
        show_monster=_show_monster_unlock(deco.get("kind")),
    )
    if unlock_rows:
        sections.append(
            _unlock_section(
                snapshot,
                unlock_rows,
                footer="来自游戏数据的进度/怪物/素材门槛",
            )
        )

    return Card(
        title=deco.get("name") or "",
        sections=sections,
        metrics=metrics,
        badge="百龙装饰品" if deco.get("kind") == "rampage" else "装饰品",
        footnote=_footnote(snapshot),
    )


def handle_meat(snapshot: Snapshot, argument: str) -> CommandResult:
    """`/mh 肉质 <怪物名>` —— 分部位肉质表。"""
    if not argument:
        return CommandResult(text="用法：/mh 肉质 <怪物名>\n例如：/mh 肉质 爵银龙")
    matches = snapshot.search_monsters(argument.strip(), limit=12)
    if not matches:
        return CommandResult(
            text=f"没有找到名为「{argument}」的怪物。可以只输入名字的一部分再试试。"
        )
    exact = [m for m in matches if m.score == 0]
    target = (
        exact[0] if len(exact) == 1 else (matches[0] if len(matches) == 1 else None)
    )
    if target is not None:
        monster = snapshot.monster(target.key)
        if monster and monster.meat:
            return CommandResult(card=build_meat_card(snapshot, monster))
        if monster:
            return CommandResult(
                text=f"源数据里没有「{monster.name}」的肉质数据（小动物没有肉质表）。"
            )

    lines = [f"「{argument}」匹配到 {len(matches)} 只怪物，请回复更具体的名字："]
    for match in matches:
        note = f"  {match.note}" if match.note else ""
        lines.append(f"· {match.name}{note}")
    lines.append("")
    lines.append("例如：/mh 肉质 " + matches[0].name)
    return CommandResult(text="\n".join(lines))


def handle_decoration(snapshot: Snapshot, argument: str) -> CommandResult:
    """`/mh 装饰品 <珠名>` —— 单颗装饰珠的配方。"""
    if not argument:
        return CommandResult(
            text=(
                "用法：/mh 装饰品 <装饰珠名>\n"
                "例如：/mh 装饰品 攻击珠\n"
                "      /mh 装饰品 痛恨龙珠"
            )
        )
    matches = snapshot.search_decorations(argument.strip(), limit=12)
    if not matches:
        return CommandResult(
            text=f"没有找到名为「{argument}」的装饰珠。可以只输入名字的一部分再试试。"
        )
    exact = [m for m in matches if m.score == 0]
    target = (
        exact[0] if len(exact) == 1 else (matches[0] if len(matches) == 1 else None)
    )
    if target is not None:
        deco = snapshot.decoration(target.key)
        if deco:
            card = build_decoration_card(snapshot, deco)
            if target.note:
                card.subtitle = target.note
            return CommandResult(card=card)

    lines = [f"「{argument}」匹配到 {len(matches)} 颗装饰珠，请回复更具体的名字："]
    for match in matches:
        note = f"  {match.note}" if match.note else ""
        lines.append(f"· {match.name}{note}")
    lines.append("")
    lines.append("例如：/mh 装饰品 " + matches[0].name)
    return CommandResult(text="\n".join(lines))


# --------------------------------------------------------------------------
# V1.5.0：解锁条件 / 勋章（成就）/ 帮助系统
# --------------------------------------------------------------------------

# 上下文帮助里只接受「精确 / 前缀 / 包含 / 归一化」这几档匹配（0–3），
# 不接受编辑距离模糊匹配——否则「阿巴阿巴」也会被硬凑出一条建议。
_SUGGEST_MAX_SCORE = 3

# 是否显示「需狩猎 X」这一条门槛（A18 = 只对百龙珠显示）。
#
# 普通装饰珠的 `enemy_flag` 有一小簇异常：120 条里只有 60 条的配方素材含该怪物名，
# 且有 10 条指向雷神龙、而配方用的是**风神龙**素材（两只是成对古龙），
# 部分低稀有度珠子还被标了终盘古龙——无法排除是上游数据错。所以普通珠不显示。
#
# 百龙珠的同一字段已逐条与外部图鉴核对（痛恨龙珠 = 土砂龙 + 大师进度 ≥1，完全一致），
# 所以照实显示。
_MONSTER_UNLOCK_KINDS = {"normal": False, "rampage": True}


def _show_monster_unlock(kind: str | None) -> bool:
    return _MONSTER_UNLOCK_KINDS.get(kind or "normal", True)


def _monster_name_of(snapshot: Snapshot, em: int) -> str:
    entry = snapshot.monsters.get(str(em))
    if entry:
        return entry.get("name") or ""
    entry = snapshot.small_monsters.get(f"-{em}")
    return (entry or {}).get("name") or ""


def _unlock_rows(
    snapshot: Snapshot,
    unlock: dict | None,
    *,
    recipe_items=None,
    show_monster: bool = True,
) -> list[tuple[str, str]]:
    """把 `unlock` 字典展开成 ``[(标签, 文本)]``。

    ## 三个字段是**并列**的，不是互斥的

    实测有「进度 + 素材」同时成立的对象，所以逐项判断、各自成行。

    ## `item_flag` 的两种语义要分开写

    它指向的素材**如果也在配方里**（装饰品 66/66 都是），说明是「入手该素材
    后才解锁」——素材本身既是触发器又是消耗品，不能重复算成额外需求。
    如果**不在配方里**（防具里有 19 行如此），那才是真的「另需」。
    """
    rows: list[tuple[str, str]] = []
    if not unlock:
        return rows

    progress = snapshot.progress_label(unlock.get("p"))
    if progress:
        rows.append(("进度", progress))

    if show_monster:
        em = unlock.get("e")
        name = _monster_name_of(snapshot, em) if isinstance(em, int) else ""
        if name:
            rows.append(("怪物", f"需狩猎 {name}"))

    item_id = unlock.get("i")
    if isinstance(item_id, int):
        name = _item_name(snapshot, {"item_id": str(item_id)})
        in_recipe = recipe_items is not None and any(
            str(pair[0]) == str(item_id) for pair in recipe_items
        )
        if recipe_items is None or in_recipe:
            rows.append(("素材", f"入手 {name} 后解锁"))
        else:
            rows.append(("素材", f"另需 {name}"))
    return rows


def _unlock_section(
    snapshot: Snapshot,
    rows: list[tuple[str, str]],
    *,
    footer: str = "",
) -> Section:
    return Section(
        title="解锁条件",
        lines=[Line.of((label, "tag"), (text, "body")) for label, text in rows],
        glyph="note",
        footer=footer,
    )


def _weapon_unlock_rows(snapshot: Snapshot, weapon: dict) -> list[tuple[str, str]]:
    """武器：把各配方系统的解锁门槛合并去重。

    同一把武器可能「生产」有一套门槛、「强化」又是另一套；相同文案只留一条，
    不同的按 `[系统]` 前缀区分。
    """
    merged: list[tuple[str, str]] = []
    seen: set[str] = set()
    for system, recipe in (weapon.get("recipes") or {}).items():
        if not isinstance(recipe, dict):
            continue
        unlock = recipe.get("unlock")
        if not unlock:
            continue
        rows = _unlock_rows(
            snapshot, unlock, recipe_items=recipe.get("materials") or []
        )
        label = SYSTEM_LABELS.get(system, system)
        for tag, text in rows:
            fingerprint = f"{tag}|{text}"
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            merged.append((f"{label}·{tag}", text))
    return merged


def build_achievement_list_card(snapshot: Snapshot, matches: list) -> Card:
    """勋章搜索结果卡：每条给出名称 + 解锁条件描述。"""
    lines: list[Line] = []
    for match in matches[:MAX_ACHIEVEMENT_LIST]:
        award = snapshot.achievement(match.key) or {}
        lines.append(Line.of((award.get("name") or match.name, "body")))
        desc = (award.get("desc") or "").strip()
        if desc:
            lines.append(Line.of((f"　{desc}", "muted")))
    return Card(
        title="成就",
        sections=[
            Section(
                title="匹配的勋章",
                lines=lines,
                glyph="skill",
                count=f"{len(matches)} 枚",
                footer="条件是游戏内原文；勋章即 Steam 成就，共 100 枚",
            )
        ],
        metrics=[("匹配", f"{len(matches)} 枚")],
        badge="成就",
        footnote=_footnote(snapshot),
    )


def build_achievement_overview_card(snapshot: Snapshot) -> Card:
    """勋章总览：只列名称（两列），分「基础 / 大师」两组。

    100 枚带上描述要 6000px 以上，所以总览只给名称，详情靠关键词搜。
    """
    sections: list[Section] = []
    for kind, title in (("base", "基础勋章"), ("mr", "大师勋章")):
        names = [
            award.get("name") or ""
            for award in snapshot.achievements.values()
            if award.get("kind") == kind and award.get("name")
        ]
        if not names:
            continue
        sections.append(
            Section(
                title=title,
                lines=[Line.of((name, "body")) for name in sorted(names)],
                glyph="skill",
                count=f"{len(names)} 枚",
                kind="grid",
            )
        )
    sections.append(
        Section(
            title="怎么查条件",
            lines=[
                Line.of(("/mh 成就 <关键词>", "tag"), ("按名称或条件文本搜索", "body")),
                Line.of(
                    ("例", "tag"),
                    ("/mh 成就 护符　/mh 成就 百龙　/mh 成就 讨伐", "body"),
                ),
            ],
            glyph="note",
            footer="勋章 = Steam 成就，共 100 枚；游戏里的「称号」不在此列",
        )
    )
    return Card(
        title="成就",
        sections=sections,
        metrics=[("勋章", f"{len(snapshot.achievements)} 枚")],
        badge="成就",
        footnote=_footnote(snapshot),
    )


def handle_achievement(snapshot: Snapshot, argument: str) -> CommandResult:
    """`/mh 成就 [关键词]` —— 勋章（Steam 成就）查询。"""
    query = (argument or "").strip()
    if not query:
        return CommandResult(card=build_achievement_overview_card(snapshot))

    matches = snapshot.search_achievements(query, limit=MAX_ACHIEVEMENT_SEARCH)
    if not matches:
        # 用户很可能是把游戏里的「称号」当成成就了（称号 1788 条不在本指令范围内），
        # 所以这里把范围说明白，而不是只回「没找到」。
        return CommandResult(
            text=(
                f"没有匹配「{query}」的勋章。\n"
                "本指令只覆盖 100 枚勋章（Steam 成就）；"
                "游戏里的「称号」（如「妖狐」「空战」）不在这个范围。\n\n"
                "全部勋章：/mh 成就"
            )
        )
    return CommandResult(card=build_achievement_list_card(snapshot, matches))


def build_help_card(snapshot: Snapshot, topic: str = "") -> Card:
    """整页帮助卡（图片）。

    ## 为什么要出图

    手机 QQ 是非等宽字体，纯文本里任何对齐/缩进都会被字体重排掉，
    19 行的帮助在手机上会糊成一块。图片在所有端上都是同一份排版。
    但图片里的指令**不能复制**，所以「针对本次输入的建议」仍然用文本。
    """
    sections: list[Section] = []
    for title, names in HELP_GROUPS:
        group = [
            COMMAND_INDEX[name.lower()]
            for name in names
            if name.lower() in COMMAND_INDEX
        ]
        if not group:
            continue
        lines: list[Line] = []
        for command in group:
            lines.append(Line.of((command.usage, "body")))
            lines.append(Line.of((f"　{command.summary}", "muted")))
        sections.append(Section(title=title, lines=lines, glyph="note"))

    stats = snapshot.stats()
    sections.append(
        Section(
            title="看示例",
            lines=[
                Line.of(("/mh help <指令>", "tag"), ("显示该指令的用法与示例", "body")),
                Line.of(
                    ("例", "tag"),
                    ("/mh help 武器　/mh help 肉质", "body"),
                ),
            ],
            glyph="note",
            footer=(
                f"数据：{stats['materials']} 素材 / {stats['monsters']} 怪物 / "
                f"{stats['quests']} 任务 / {stats['armor']} 防具 / "
                f"荒野 {stats['wilds_items']} 物品·{stats['wilds_monsters']} 怪"
            ),
        )
    )
    return Card(
        title="可用指令",
        sections=sections,
        metrics=[("指令", f"{len(COMMANDS)} 条")],
        badge="帮助",
        footnote=_footnote(snapshot),
    )


def _contextual_suggestions(snapshot: Snapshot, text: str) -> list[str]:
    """把输入当作实体名，给出具体指令建议（最多 3 条）。

    这是「帮助优化」的核心：用户发 `/mh 怨虎龙` 时，与其甩一整页指令表，
    不如直接告诉他 `/mh 怪物 怨虎龙` 和 `/mh 肉质 怨虎龙`。

    只接受 `_SUGGEST_MAX_SCORE` 以内的匹配（精确/前缀/包含/归一化）；
    编辑距离模糊匹配不参与——否则会把不相干的词硬凑成建议。
    """
    query = (text or "").strip()
    if not query:
        return []

    def best(matches):
        for match in matches:
            if match.ambiguous:
                continue
            if match.score <= _SUGGEST_MAX_SCORE:
                return match
        return None

    # (优先级, 分数, 建议列表)；优先级用来在同分时决定取舍
    found: list[tuple[int, int, list[str]]] = []

    monster = best(snapshot.search_monsters(query, limit=6))
    if monster:
        found.append(
            (
                0,
                monster.score,
                [f"/mh 怪物 {monster.name}", f"/mh 肉质 {monster.name}"],
            )
        )

    material = best(snapshot.search_materials(query, limit=6))
    if material:
        found.append(
            (
                1,
                material.score,
                [
                    f"/mh 素材 {material.name}",
                    f"/mh 武器 {material.name}",
                    f"/mh 技能 {material.name}",
                ],
            )
        )

    decoration = best(snapshot.search_decorations(query, limit=6))
    if decoration:
        found.append((2, decoration.score, [f"/mh 装饰品 {decoration.name}"]))

    weapon = best(snapshot.search_weapons(query, limit=6))
    if weapon:
        found.append((3, weapon.score, [f"/mh 武器 {weapon.name}"]))
    elif snapshot.series_matching(_split_series_query(query)[0]):
        # 「伞鸟枪」这类是**系列 + 类型**查询，不是武器名，武器索引里搜不到。
        # 要先按 handle_weapon 那套逻辑把类型后缀拆掉，再去匹配系列。
        found.append((3, 0, [f"/mh 武器 {query}"]))

    skill = best(snapshot.search_skills(query, limit=6))
    if skill:
        found.append((4, skill.score, [f"/mh 技能 {skill.name}"]))

    quest = best(snapshot.search_quests(query, limit=6))
    if quest:
        found.append((5, quest.score, [f"/mh 任务 {quest.name}"]))

    award = best(snapshot.search_achievements(query, limit=6))
    if award:
        found.append((6, award.score, [f"/mh 成就 {award.name}"]))

    found.sort(key=lambda item: (item[1], item[0]))
    suggestions: list[str] = []
    for _priority, _score, items in found:
        for item in items:
            if item not in suggestions:
                suggestions.append(item)
            if len(suggestions) >= MAX_SUGGESTIONS:
                return suggestions
    return suggestions


# --------------------------------------------------------------------------
# 命令表
# --------------------------------------------------------------------------

# --------------------------------------------------------------------------
# V2.0.0 新增：崛起防具 / 荒野素材与怪物
# --------------------------------------------------------------------------

# 防具系列卡最多列几件（一套通常 5 件，多出来的说明数据异常）
MAX_SERIES_PIECES = 8
# 技能卡里「提供该技能的防具」最多列几件最高等级的
MAX_ARMOR_FOR_SKILL = 8
# 荒野卡里按怪物分块的数量上限
MAX_WILDS_MONSTERS = 8


# 孔位用怪猎原生的 ①②③ 记法：表格里一列只有 42px，
# 「Lv1×2」这种写法会把右边的「龙」耐性挤到一起（实测 -5Lv1×2）。
SLOT_MARKS = {1: "①", 2: "②", 3: "③", 4: "④"}


def _armor_slots_compact(slots: list) -> str:
    """孔位的紧凑写法：`[1,1]` → `①①`，`[2,1]` → `②①`。"""
    marks = []
    for level in slots or []:
        try:
            value = int(level)
        except (TypeError, ValueError):
            continue
        if value > 0:
            marks.append(SLOT_MARKS.get(value, str(value)))
    return "".join(marks) if marks else "—"


def _armor_slots_text(slots: list) -> str:
    """防具孔位：`decorations` 是「槽位等级」的列表，如 [1,1] = 两个 Lv1 孔。

    注意与武器不同：武器的 `slot_num_list` 是「下标=等级、值=个数」。
    """
    if not slots:
        return "无"
    counts: dict[int, int] = {}
    for level in slots:
        try:
            value = int(level)
        except (TypeError, ValueError):
            continue
        if value > 0:
            counts[value] = counts.get(value, 0) + 1
    if not counts:
        return "无"
    return " + ".join(f"Lv{level}×{count}" for level, count in sorted(counts.items()))


def _resist_text(piece: dict) -> str:
    resist = piece.get("resistances") or {}
    return " ".join(
        f"{label}{int(resist.get(key) or 0):+d}"
        for key, label in (
            ("fire", "火"),
            ("water", "水"),
            ("thunder", "雷"),
            ("ice", "冰"),
            ("dragon", "龙"),
        )
    )


def build_armor_card(snapshot: Snapshot, piece: dict) -> Card:
    """单件防具卡：技能 / 耐性 / 生产素材 / 说明。"""
    part_label = piece.get("part_label") or piece.get("part") or ""
    metrics = [
        ("部位", part_label or "—"),
        ("稀有度", f"{piece.get('rarity') or 0}"),
        ("防御", f"{piece.get('defense') or 0}"),
        ("孔位", _armor_slots_text(piece.get("slots") or [])),
    ]
    if piece.get("gender_label"):
        metrics.append(("限定", piece["gender_label"]))

    sections: list[Section] = []

    # ---- 技能 ----
    skill_lines: list[Line] = []
    for skill in piece.get("skills") or []:
        name = skill.get("name") or ""
        level = skill.get("level") or 1
        if name:
            skill_lines.append(Line.of((f"Lv{level}", "tag"), (name, "body")))
    sections.append(
        Section(
            title="技能",
            lines=skill_lines,
            glyph="skill",
            count=f"{len(skill_lines)} 项" if skill_lines else "",
            footer="" if skill_lines else "这件防具不提供技能",
        )
    )

    # ---- 耐性 ----
    # 必须整行写成一段：渲染器会把「末段看起来像数值」的内容右对齐，
    # 拆成多段时最后一个属性（龙）的值会被甩到行尾，和它自己的标签分开。
    resist = piece.get("resistances") or {}
    resist_lines = [
        Line.of(
            (
                "　".join(
                    f"{label}{int(resist.get(key) or 0):+d}"
                    for key, label in (
                        ("fire", "火"),
                        ("water", "水"),
                        ("thunder", "雷"),
                        ("ice", "冰"),
                        ("dragon", "龙"),
                    )
                ),
                "body",
            )
        )
    ]
    sections.append(Section(title="耐性", lines=resist_lines, glyph="note"))

    # ---- 生产素材 ----
    material_lines: list[Line] = []
    for entry in piece.get("materials") or []:
        name = entry.get("name") or ""
        if name:
            material_lines.append(
                Line.of((name, "body"), (f"×{entry.get('count') or 1}", "value"))
            )
    if material_lines:
        sections.append(
            Section(
                title="生产素材",
                lines=material_lines,
                glyph="note",
                count=f"{len(material_lines)} 种",
                footer="素材掉落用 /mh 素材 <素材名> 查",
            )
        )

    if piece.get("description"):
        sections.append(
            Section(
                title="说明",
                lines=[Line.of((piece["description"], "muted"))],
                glyph="note",
            )
        )

    return Card(
        title=piece.get("name") or "",
        subtitle=piece.get("series") or "",
        sections=sections,
        badge="防具",
        rarity=piece.get("rarity"),
        metrics=metrics,
        footnote=_footnote(snapshot),
    )


def build_armor_series_card(
    snapshot: Snapshot, series: str, pieces: list[dict]
) -> Card:
    """整套防具卡：五件并排对比 + 穿齐能凑出的技能等级。"""
    metrics = [
        ("部位", f"{len(pieces)} 件"),
        ("最高防御", f"{max((p.get('defense') or 0) for p in pieces)}"),
        (
            "技能",
            f"{len({s.get('name') for p in pieces for s in (p.get('skills') or [])})} 种",
        ),
    ]

    sections: list[Section] = []

    # ---- 五件一览（表格）----
    rows = []
    for piece in pieces[:MAX_SERIES_PIECES]:
        resist = piece.get("resistances") or {}
        rows.append(
            [
                piece.get("part_label") or piece.get("part") or "",
                piece.get("defense") or 0,
                int(resist.get("fire") or 0),
                int(resist.get("water") or 0),
                int(resist.get("thunder") or 0),
                int(resist.get("ice") or 0),
                int(resist.get("dragon") or 0),
                _armor_slots_compact(piece.get("slots") or []),
            ]
        )
    if rows:
        sections.append(
            Section(
                title="五件一览",
                kind="table",
                data={
                    # 表头只对应「数值列」，行名（头/胸/腕/腰/脚）由 row[0] 负责。
                    # 早先这里多写了一个「部位」表头，整列被推左一格，
                    # 「孔位」的 ①② 反而落在「龙」下面（用户看到的就是这个）。
                    "headers": ["防御", "火", "水", "雷", "冰", "龙", "孔位"],
                    # ①② 在正文字号下正好占满 42px，紧贴邻列；孔位列单独放宽。
                    "widths": [42, 38, 38, 38, 38, 38, 64],
                    "rows": rows,
                },
                glyph="note",
                footer="行首为部位；耐性正数为抗性、负数为易伤；孔位用 ①②③ 表示等级，— 表示无孔",
            )
        )

    # ---- 穿齐能凑出的技能等级（这是查系列时最想知道的事）----
    combined: dict[str, int] = {}
    per_part: dict[str, list[tuple[str, int]]] = {}
    for piece in pieces:
        part = piece.get("part_label") or piece.get("part") or ""
        for skill in piece.get("skills") or []:
            name = skill.get("name") or ""
            if not name:
                continue
            level = int(skill.get("level") or 1)
            combined[name] = combined.get(name, 0) + level
            per_part.setdefault(name, []).append((part, level))

    skill_lines: list[Line] = []
    for name, total in sorted(combined.items(), key=lambda kv: (-kv[1], kv[0])):
        max_level = snapshot.skill_effect(name).get("levels") or []
        cap = f"/{len(max_level)}" if max_level else ""
        parts = "、".join(f"{part}Lv{level}" for part, level in per_part.get(name, []))
        # 技能名与「哪几件提供」之间要有分隔，否则会出现
        # 「墙面移动脚Lv1」这种连读（技能名末字恰好是「移动」）。
        detail = f"（{parts}）" if parts else ""
        skill_lines.append(
            Line.of((f"Lv{total}{cap}", "tag"), (name, "body"), (detail, "muted"))
        )
    sections.append(
        Section(
            title="穿齐后的技能等级",
            lines=skill_lines,
            glyph="skill",
            count=f"{len(combined)} 种" if combined else "",
            footer="按本系列各件提供的等级直接相加；上限以技能最大等级为准",
        )
    )

    # ---- 生产素材合计 ----
    totals: dict[str, int] = {}
    for piece in pieces:
        for entry in piece.get("materials") or []:
            name = entry.get("name") or ""
            if name:
                totals[name] = totals.get(name, 0) + int(entry.get("count") or 1)
    if totals:
        material_lines = [
            Line.of((name, "body"), (f"×{count}", "value"))
            for name, count in sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
        ]
        sections.append(
            Section(
                title="五件合计所需素材",
                lines=material_lines,
                glyph="note",
                count=f"{len(totals)} 种",
            )
        )

    return Card(
        title=series,
        subtitle="防具系列",
        sections=sections,
        badge="防具",
        metrics=metrics,
        footnote=_footnote(snapshot),
    )


def build_armor_skill_section(snapshot: Snapshot, skill: str) -> Section | None:
    """「提供该技能的防具」分栏。

    实测单个技能最多被 112 件防具提供（「看破」），全列会把卡片撑爆。
    所以只把**最高等级**的全部列出，低等级的汇总成计数——用户查这个，
    真正想知道的就是「哪里能弄到最高级」。
    """
    rows = snapshot.armor_for_skill(skill)
    if not rows:
        # 不能静默省略：数据里没有 ≠ 游戏里没有，必须说清楚是我们的数据缺。
        # 实测 armor.json 里没有「攻击」「连击」「狂化」等 37 个大师位技能，
        # 这属于源数据缺口，不是查询失败。
        return Section(
            title="提供该技能的防具",
            lines=[Line.of(("本插件的防具数据里没有提供该技能的防具", "muted"))],
            glyph="skill",
            count="0 件",
            footer="该技能可能只来自装饰珠或护石；防具数据为游戏文件转储，部分大师位技能未收录",
        )

    top_level = max(row["level"] for row in rows)
    top = [row for row in rows if row["level"] == top_level]
    rest = [row for row in rows if row["level"] < top_level]

    lines: list[Line] = []
    for row in top[:MAX_ARMOR_FOR_SKILL]:
        name = row.get("name") or ""
        series = row.get("series") or ""
        # 系列名通常已经含在件名里（久爱腕甲 / 久爱），再拼一次就成「久爱腕甲久爱」。
        # 只在确实不含时才补上，且带括号隔开。
        detail = f"（{series}）" if series and series not in name else ""
        lines.append(
            Line.of((f"Lv{row['level']}", "tag"), (name, "body"), (detail, "muted"))
        )
    if len(top) > MAX_ARMOR_FOR_SKILL:
        lines.append(
            Line.of((f"　…另有 {len(top) - MAX_ARMOR_FOR_SKILL} 件同级防具", "muted"))
        )

    if rest:
        counts: dict[int, int] = {}
        for row in rest:
            counts[row["level"]] = counts.get(row["level"], 0) + 1
        summary = "、".join(
            f"Lv{level} {count} 件"
            for level, count in sorted(counts.items(), reverse=True)
        )
        lines.append(Line.of((f"　更低等级：{summary}", "muted")))

    return Section(
        title="提供该技能的防具",
        lines=lines,
        glyph="skill",
        count=f"共 {len(rows)} 件",
        footer=f"按等级降序；只展开最高等级 Lv{top_level}，其余折叠成计数",
    )


# ---- 荒野 ----------------------------------------------------------------


def _group_wilds_sources(sources: list[dict]) -> list[dict]:
    """把同怪物、同等级、同方式的记录合并成一条。

    「目标报酬」在数据里会有多个档位（3% / 7% / 100%），它们分属不同任务，
    站点没给任务名，所以这里**并列档位**而不是取平均或取最大。
    """
    buckets: dict[tuple[str, str, str], dict] = {}
    order: list[tuple[str, str, str]] = []
    for source in sources:
        key = (
            source.get("monster") or "",
            source.get("rank_label") or "",
            source.get("kind_label") or "",
        )
        if key not in buckets:
            buckets[key] = {
                "monster": key[0],
                "rank_label": key[1],
                "kind_label": key[2],
                "chances": [],
                "quantity": 1,
            }
            order.append(key)
        entry = buckets[key]
        entry["chances"].append(float(source.get("chance") or 0))
        entry["quantity"] = max(entry["quantity"], int(source.get("quantity") or 1))
    out = []
    for key in order:
        entry = buckets[key]
        entry["chances"] = sorted(set(entry["chances"]), reverse=True)
        out.append(entry)
    return out


def _chance_list_text(chances: list[float]) -> str:
    if len(chances) <= 1:
        return _fmt_chance(chances[0]) if chances else ""
    return " / ".join(_fmt_chance(value) for value in chances) + "（分属不同任务）"


def build_wilds_material_card(snapshot: Snapshot, item: dict) -> Card:
    """荒野素材卡：获取方式（按怪物分块）+ 采集地点。"""
    name = item.get("name") or ""
    generated = _group_wilds_sources(item.get("sources") or [])

    by_monster: dict[str, list[dict]] = {}
    for entry in generated:
        by_monster.setdefault(entry["monster"], []).append(entry)

    metrics = [
        ("稀有度", f"{item.get('rarity') or 0}"),
        ("类型", item.get("type_label") or "—"),
        ("售价", f"{item.get('sell') or 0}z"),
        ("持有", f"{item.get('carry') or 0}"),
    ]

    sections: list[Section] = []

    # ---- 获取方式 ----
    shown = 0
    for monster, entries in by_monster.items():
        if shown >= MAX_WILDS_MONSTERS:
            break
        lines: list[Line] = []
        for entry in entries:
            lines.append(
                Line.of(
                    (entry["rank_label"], "rank"),
                    (entry["kind_label"], "body"),
                    (_chance_list_text(entry["chances"]), "chance"),
                )
            )
        sections.append(
            Section(
                title=monster,
                lines=lines,
                glyph="claw",
                count=f"{len(entries)} 种方式",
            )
        )
        shown += 1
    if len(by_monster) > shown:
        sections.append(
            Section(
                title="其它怪物",
                lines=[
                    Line.of(
                        (
                            f"另有 {len(by_monster) - shown} 只怪物也会给这个素材",
                            "muted",
                        )
                    )
                ],
                glyph="note",
            )
        )

    if not by_monster:
        sections.append(
            Section(
                title="获取方式",
                lines=[Line.of(("暂无掉落记录", "muted"))],
                glyph="note",
                footer="该素材没有怪物掉落，请看下面的采集地点或自行调和/购买",
            )
        )

    # ---- 采集地点 ----
    places = item.get("places") or []
    if places:
        place_lines = [
            Line.of(
                (place.get("map") or "", "body"),
                (
                    f"约 {place['count']} 处" if place.get("count") else "可采集",
                    "value",
                ),
            )
            for place in places
        ]
        sections.append(
            Section(
                title="采集地点",
                lines=place_lines,
                glyph="map",
                count=f"{len(places)} 个区域",
                footer="只到区域与数量，精确点位由互动地图提供",
            )
        )

    # ---- 说明 ----
    if item.get("description"):
        sections.append(
            Section(
                title="说明",
                lines=[Line.of((item["description"], "muted"))],
                glyph="note",
            )
        )

    return Card(
        title=name,
        sections=sections,
        badge="荒野",
        masthead="MONSTER HUNTER WILDS",
        rarity=item.get("rarity"),
        metrics=metrics,
        footnote="荒野 · 数据来自第三方图鉴（非游戏内直读）",
    )


def build_wilds_monster_card(snapshot: Snapshot, monster: dict) -> Card:
    """荒野怪物卡：按下位 / 上位分块列出掉落表。"""
    drops = monster.get("drops") or []
    by_rank: dict[str, list[dict]] = {}
    for drop in drops:
        by_rank.setdefault(drop.get("rank_label") or "上位", []).append(drop)

    metrics = [
        ("种类", "小型怪" if monster.get("kind") == "small" else "大型怪"),
        ("掉落素材", f"{len({d.get('item') for d in drops})} 种"),
        ("记录", f"{len(drops)} 条"),
    ]
    if monster.get("species"):
        metrics.insert(0, ("兽种", monster["species"]))

    sections: list[Section] = []
    for rank_label in ("下位", "上位"):
        entries = by_rank.get(rank_label)
        if not entries:
            continue
        lines = [
            Line.of(
                (drop.get("kind_label") or "", "tag"),
                (drop.get("item") or "", "body"),
                (_fmt_chance(drop.get("chance")), "chance"),
            )
            for drop in entries
        ]
        sections.append(
            Section(
                title=f"{rank_label}素材",
                lines=lines,
                glyph="note",
                count=f"{len(entries)} 条",
            )
        )

    if not sections:
        sections.append(
            Section(
                title="掉落",
                lines=[Line.of(("暂无掉落记录", "muted"))],
                glyph="note",
                footer="该目标没有可采集的素材掉落",
            )
        )

    return Card(
        title=monster.get("name") or "",
        sections=sections,
        badge="荒野",
        masthead="MONSTER HUNTER WILDS",
        metrics=metrics,
        footnote="荒野 · 同一分类下的多个概率分属不同任务；部位破坏不细分部位名",
    )


def handle_armor(snapshot: Snapshot, argument: str) -> CommandResult:
    """`/mh 防具 <全名>` 出单件卡；`/mh 防具 <系列名>` 出整套对比卡。"""
    if not snapshot.has_armor():
        return CommandResult(
            text="防具数据尚未就绪。请用 tools/rebuild_snapshot.py 重新生成快照。"
        )
    if not argument:
        return CommandResult(
            text="用法：/mh 防具 <防具名 或 系列名>\n"
            "例如：/mh 防具 炎火装束【头巾】\n"
            "　　　/mh 防具 炎火装束（看整套）"
        )

    # 先按全名找
    matches = snapshot.search_armor(argument, limit=12)
    exact = [m for m in matches if m.score == 0]
    if len(exact) >= 1:
        # 同名男女款会命中多条，出第一件并提示另一性别
        piece = snapshot.armor.get(exact[0].key)
        if piece:
            return CommandResult(card=build_armor_card(snapshot, piece))

    # 再按系列名找
    series_list = snapshot.match_armor_series(argument)
    if len(series_list) == 1:
        pieces = snapshot.armor_in_series(series_list[0])
        if pieces:
            return CommandResult(
                card=build_armor_series_card(snapshot, series_list[0], pieces)
            )

    if len(matches) == 1:
        piece = snapshot.armor.get(matches[0].key)
        if piece:
            return CommandResult(card=build_armor_card(snapshot, piece))

    # 仍有多个候选
    candidates = [m.name for m in matches[:8]]
    if series_list:
        candidates += [f"{name}（系列）" for name in series_list[:4]]
    if candidates:
        lines = [f"「{argument}」匹配到多个防具/系列，请回复更具体的名字："]
        lines += [f"· {name}" for name in candidates]
        lines.append("")
        lines.append("查整套用系列名，查单件用全名")
        return CommandResult(text="\n".join(lines))

    return CommandResult(
        text=f"没有找到名为「{argument}」的防具。可以只输入系列名（如「炎火装束」）再试试。"
    )


def handle_wilds_material(snapshot: Snapshot, argument: str) -> CommandResult:
    if not snapshot.has_wilds():
        return CommandResult(
            text="荒野数据尚未就绪。请用 tools/rebuild_snapshot.py 重新生成快照。"
        )
    if not argument:
        return CommandResult(
            text="用法：/mh 荒野素材 <素材名>\n例如：/mh 荒野素材 辟兽的皮"
        )

    matches = snapshot.search_wilds_items(argument, limit=12)
    if not matches:
        return CommandResult(
            text=f"没有找到名为「{argument}」的荒野素材。可以只输入名字的一部分再试试。"
        )

    exact = [m for m in matches if m.score == 0]
    target = exact[0] if exact else (matches[0] if len(matches) == 1 else None)
    if target is not None:
        item = snapshot.wilds_item(target.name)
        if item:
            return CommandResult(card=build_wilds_material_card(snapshot, item))

    lines = [f"「{argument}」匹配到 {len(matches)} 个荒野物品，请回复更具体的名字："]
    for match in matches:
        item = snapshot.wilds_item(match.name) or {}
        lines.append(f"· {match.name}（{item.get('type_label') or '—'}）")
    lines.append("")
    lines.append("例如：/mh 荒野素材 " + matches[0].name)
    return CommandResult(text="\n".join(lines))


def handle_wilds_monster(snapshot: Snapshot, argument: str) -> CommandResult:
    if not snapshot.has_wilds():
        return CommandResult(
            text="荒野数据尚未就绪。请用 tools/rebuild_snapshot.py 重新生成快照。"
        )
    if not argument:
        return CommandResult(
            text="用法：/mh 荒野怪物 <怪物名>\n例如：/mh 荒野怪物 辟兽"
        )

    matches = snapshot.search_wilds_monsters(argument, limit=12)
    if not matches:
        return CommandResult(
            text=f"没有找到名为「{argument}」的荒野怪物。可以只输入名字的一部分再试试。"
        )

    exact = [m for m in matches if m.score == 0]
    target = exact[0] if exact else (matches[0] if len(matches) == 1 else None)
    if target is not None:
        monster = snapshot.wilds_monster(target.name)
        if monster:
            return CommandResult(card=build_wilds_monster_card(snapshot, monster))

    lines = [f"「{argument}」匹配到 {len(matches)} 只荒野怪物，请回复更具体的名字："]
    for match in matches:
        monster = snapshot.wilds_monster(match.name) or {}
        kind = "小型怪" if monster.get("kind") == "small" else "大型怪"
        lines.append(f"· {match.name}（{kind}）")
    lines.append("")
    lines.append("例如：/mh 荒野怪物 " + matches[0].name)
    return CommandResult(text="\n".join(lines))


COMMANDS: list[Command] = [
    Command(
        name="素材",
        usage="/mh 素材 <素材名>",
        summary="素材的获取方式（怪物、部位/方式、概率、数量、地图、任务）",
        handler=handle_material,
        examples=("/mh 素材 龙玉", "/mh 素材 火龙的天鳞"),
    ),
    Command(
        name="怪物",
        usage="/mh 怪物 <怪物名>",
        summary="怪物的弱点与完整掉落表",
        handler=handle_monster,
        examples=("/mh 怪物 爵银龙",),
    ),
    Command(
        name="肉质",
        usage="/mh 肉质 <怪物名>",
        summary="分部位肉质（斩打弹 + 五属性 + 晕），含状态变化",
        handler=handle_meat,
        examples=("/mh 肉质 爵银龙", "/mh 肉质 泡狐龙"),
    ),
    Command(
        name="任务",
        usage="/mh 任务 <任务名>",
        summary="任务的星级、地图、出场怪物与结算奖励",
        handler=handle_quest,
        examples=("/mh 任务 撕裂寂静者",),
    ),
    Command(
        name="武器",
        usage="/mh 武器 <素材名或武器名> [类型]",
        summary="素材能做的武器 / 武器详情；也可写「伞鸟枪」这种「怪物+类型」",
        handler=handle_weapon,
        examples=(
            "/mh 武器 怪异化的皮",
            "/mh 武器 怪异化的皮 太刀",
            "/mh 武器 伞鸟枪",
            "/mh 武器 炎火杰大剑",
        ),
    ),
    Command(
        name="技能",
        usage="/mh 技能 <技能名或素材名>",
        summary="某个技能有哪些装饰珠（含配方）、哪些防具自带该技能 / 某素材能做哪些装饰珠",
        handler=handle_skill,
        examples=("/mh 技能 攻击", "/mh 技能 修罗原珠"),
    ),
    Command(
        name="装饰品",
        usage="/mh 装饰品 <珠名>",
        summary="单颗装饰珠的孔位、技能、所需素材与解锁条件",
        handler=handle_decoration,
        examples=("/mh 装饰品 攻击珠", "/mh 装饰品 痛恨龙珠"),
    ),
    Command(
        name="成就",
        usage="/mh 成就 [关键词]",
        summary="勋章（Steam 成就）的解锁条件；不带参数看全部 100 枚",
        handler=handle_achievement,
        examples=("/mh 成就", "/mh 成就 护符", "/mh 成就 百龙"),
    ),
    Command(
        name="荒野素材",
        usage="/mh 荒野素材 <素材名>",
        summary="《怪物猎人 荒野》素材的获取方式（下位/上位、方式、概率）与采集地点",
        handler=handle_wilds_material,
        examples=("/mh 荒野素材 辟兽的皮", "/mh 荒野素材 天堑芦荟"),
    ),
    Command(
        name="荒野怪物",
        usage="/mh 荒野怪物 <怪物名>",
        summary="《怪物猎人 荒野》怪物的掉落表（含小型怪）",
        handler=handle_wilds_monster,
        examples=("/mh 荒野怪物 辟兽", "/mh 荒野怪物 盔速龙"),
    ),
    Command(
        name="防具",
        usage="/mh 防具 <防具名 或 系列名>",
        summary="防具的防御/耐性/技能/孔位/生产素材；写系列名看整套五件与合计技能",
        handler=handle_armor,
        examples=("/mh 防具 炎火装束【头巾】", "/mh 防具 炎火装束"),
    ),
    Command(
        name="help",
        usage="/mh help [指令]",
        summary="显示全部指令；加指令名看示例",
        handler=handle_help,
        examples=("/mh help", "/mh help 武器"),
    ),
]

COMMAND_INDEX: dict[str, Command] = {
    command.name.lower(): command for command in COMMANDS
}

# 帮助列表的分组（只影响展示顺序，不影响指令注册）
HELP_GROUPS = (
    ("查素材与怪物", ("素材", "怪物", "肉质", "任务")),
    ("查装备", ("武器", "技能", "装饰品", "防具")),
    ("查荒野（Wilds）", ("荒野素材", "荒野怪物")),
    ("查成就与帮助", ("成就", "help")),
)

HELP_TITLE = "怪物猎人素材查询 —— 可用指令"


def render_help(snapshot: Snapshot, topic: str = "") -> str:
    """帮助文本。

    ## 为什么重做过

    旧版每条指令后面都跟一行示例，9 条指令就是 20 多行，手机上要滑好几屏——
    实际上没人会读完。现在：

    * 默认只列「指令 — 一句话」，并按「查素材与怪物 / 查装备」分组；
    * 示例移到 `/mh help <指令>`，只在需要时展开。
    """
    topic = (topic or "").strip()
    if topic:
        command = COMMAND_INDEX.get(topic.lower())
        if command is None:
            parts = topic.split()
            command = COMMAND_INDEX.get(parts[0].lower()) if parts else None
        if command is None:
            return f"没有名为「{topic}」的指令。\n\n{render_help(snapshot)}"
        lines = [command.usage, "", command.summary]
        if command.examples:
            lines.append("")
            lines.extend(f"  {example}" for example in command.examples)
        return "\n".join(lines)

    lines = [HELP_TITLE, ""]
    for title, names in HELP_GROUPS:
        group = [
            COMMAND_INDEX[name.lower()]
            for name in names
            if name.lower() in COMMAND_INDEX
        ]
        if not group:
            continue
        lines.append(f"【{title}】")
        for command in group:
            lines.append(f"{command.usage}  —  {command.summary}")
        lines.append("")

    stats = snapshot.stats()
    lines.append(
        f"数据：{stats['materials']} 素材 / {stats['monsters']} 怪物 / "
        f"{stats['quests']} 任务 / {stats['armor']} 防具 / "
        f"荒野 {stats['wilds_items']} 物品·{stats['wilds_monsters']} 怪"
    )
    sample = snapshot.rare_material_names(2)
    if sample:
        lines.append("试试：" + "、".join(f"/mh 素材 {name}" for name in sample))
    lines.append("想看示例：/mh help 武器")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# 工具
# --------------------------------------------------------------------------


def _fmt_chance(chance) -> str:
    """概率显示：整数不带小数点，小数保留一位。"""
    try:
        value = float(chance)
    except (TypeError, ValueError):
        return ""
    if value == int(value):
        return f"{int(value)}%"
    return f"{value:.1f}%"


def _item_name(snapshot: Snapshot, entry: dict) -> str:
    """从一条掉落记录里取素材名。

    快照里怪物的 drops 记录只带 item_id（不带名字），所以这里按 id 反查；
    查不到时退回记录里可能存在的 name 字段。
    """
    item_id = entry.get("item_id")
    if item_id is not None:
        item = snapshot.items.get(str(item_id))
        if item and item.get("name"):
            return item["name"]
    return entry.get("name") or ""


def _item_rarity(snapshot: Snapshot, item_id) -> int:
    """按物品 id 取稀有度；查不到返回 0。"""
    item = snapshot.items.get(str(item_id))
    if item:
        try:
            return int(item.get("rarity") or 0)
        except (TypeError, ValueError):
            return 0
    return 0


# 素材类型的中文标签（覆盖 items.json 里实际出现的类型）
TYPE_LABELS = {
    "Material": "素材",
    "OffcutsMaterial": "边角料",
    "Antique": "古董",
    "PayOff": "换金道具",
    "CarryPayOff": "搬运换金道具",
    "Consume": "消耗品",
    "Bullet": "弹药",
    "Bottle": "瓶",
    "Tool": "道具",
    "Weapon": "武器",
    "Armor": "防具",
}


def _type_label(item_type: str) -> str:
    if not item_type:
        return ""
    return TYPE_LABELS.get(item_type, item_type)


def _with_wilds_hint(snapshot: Snapshot, card: Card, name: str) -> Card:
    """两作同名素材时，在脚注里提示荒野也有一条。

    实测崛起 1487 条素材与荒野 774 条之间有 **108 个重名**（大地结晶、
    火药草、打消果实…）。默认先给崛起（向后兼容老用户），但不能让用户
    以为荒野没有这条——所以提示放在脚注里，不额外多发一条消息。
    """
    if not snapshot.has_wilds():
        return card
    if not snapshot.wilds_item(name):
        return card
    hint = f"荒野也有同名素材，用 /mh 荒野素材 {name} 查看"
    card.footnote = f"{card.footnote} · {hint}" if card.footnote else hint
    return card


def _footnote(snapshot: Snapshot) -> str:
    """卡片底部的数据来源标注。

    地图 12/13 是推断值，这里如实说明，避免用户以为是官方数据。
    """
    parts = []
    inferred_maps = [
        entry["name"]
        for entry in snapshot.maps.values()
        if entry.get("origin") == "inferred"
    ]
    if inferred_maps:
        parts.append("地图 " + "、".join(inferred_maps) + " 为推断值")
    if snapshot.generated_at:
        parts.append("数据更新于 " + snapshot.generated_at[:10])
    return " · ".join(parts)


def dispatch(snapshot: Snapshot, argument_text: str) -> CommandResult:
    """解析 ``/mh`` 后面的参数并执行。"""
    text = (argument_text or "").strip()
    if not text:
        return handle_help(snapshot, "")

    parts = text.split(maxsplit=1)
    name = parts[0].lower()
    rest = parts[1].strip() if len(parts) > 1 else ""

    command = COMMAND_INDEX.get(name)
    if command is not None:
        return command.handler(snapshot, rest)

    # 认不出子命令时，先看这段文字是不是某个实体名（怪物 / 素材 / 武器 …）。
    # 是的话直接给出具体指令——比甩一整页帮助有用得多，手机上也读得完。
    suggestions = _contextual_suggestions(snapshot, text)
    if suggestions:
        lines = [f"「{text}」不是指令。你是想查："]
        lines.extend(f"· {item}" for item in suggestions)
        lines.append("")
        lines.append("全部指令：/mh help")
        return CommandResult(text="\n".join(lines))

    # 完全认不出：一行说明 + 帮助图片（图片在手机端才读得清）
    return CommandResult(text=f"没认出「{text}」。", card=build_help_card(snapshot))
