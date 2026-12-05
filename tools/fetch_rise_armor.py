"""抓取崛起防具的「技能」列（修补 armor.json 的缺口）。

## 为什么需要

``armor.json``（游戏文件转储）里防具的 ``skills`` 字段**不完整**：
1591 件防具里只出现了 110 个技能，而装备技能实际有 147 个。
最典型的是「攻击」——在 ``armor.json`` 里出现 **0 次**，但游戏里
猎人铠甲、火龙S头盔、神凪・洸、棘龙Z首脑、矜持头盔都带攻击。

所以这里从 Kiranico 的防具列表把「防具 → 技能」这一列抓下来，
用来覆盖 ``armor.json`` 里缺的部分。

数据来源：<https://mhrise.kiranico.com/zh/data/armors?view=0..9>

用法::

    python tools/fetch_rise_armor.py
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

BASE = "https://mhrise.kiranico.com"
CACHE_DIR = Path(__file__).resolve().parent / "_rise_cache"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
DELAY = 0.6
VIEWS = 10  # view=0..9，合计 1591 件（与站点首页标注的「防具 (1,591)」一致）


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
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fragment)).strip()


def parse_skills(text: str) -> list[dict]:
    """把「利刃 Lv2 弹丸节约 Lv2 翔虫使 Lv1」拆成结构化技能。

    技能名里不含空格（用「・」「【】」这类字符），所以按 ``名字 + LvN``
    成对切分即可；用 char span 推进，避免相邻条目互相吃掉。
    """
    skills: list[dict] = []
    pattern = re.compile(r"(\S+?)\s*Lv(\d+)")
    position = 0
    while True:
        match = pattern.search(text, position)
        if not match:
            break
        name = match.group(1).strip()
        if name:
            skills.append({"name": name, "level": int(match.group(2))})
        position = match.end()
    return skills


def parse_view(html: str) -> list[dict]:
    """一页防具列表 → [{name, defense, resist, skills}]。

    列约定（实测 7 列）：``['', '', 防具名, '', '防御 火 水', '雷 冰 龙', 技能列]``
    """
    tables = re.findall(r"<table.*?</table>", html, re.DOTALL)
    if not tables:
        return []
    rows = re.findall(r"<tr.*?</tr>", tables[0], re.DOTALL)
    pieces: list[dict] = []
    for row in rows:
        cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.DOTALL)
        if len(cells) < 7:
            continue
        name = _text(cells[2])
        if not name:
            continue
        head = _text(cells[4]).split()
        tail = _text(cells[5]).split()
        numbers = [int(x) for x in head + tail if re.fullmatch(r"-?\d+", x)]
        record = {"name": name, "skills": parse_skills(_text(cells[6]))}
        if len(numbers) >= 6:
            record["defense"] = numbers[0]
            record["resist"] = numbers[1:6]
        pieces.append(record)
    return pieces


def fetch(cached_only: bool = False) -> dict:
    out: dict[str, dict] = {}
    total_rows = 0
    for view in range(VIEWS):
        url = f"{BASE}/zh/data/armors?view={view}"
        try:
            html = _get(url, f"armors_view{view}.html", cached_only)
        except (urllib.error.URLError, FileNotFoundError, TimeoutError, OSError) as exc:
            print(f"  view={view} 失败：{exc}")
            continue
        pieces = parse_view(html)
        total_rows += len(pieces)
        for piece in pieces:
            existing = out.get(piece["name"])
            # 同名多件（男/女款）时保留技能更多的那一条
            if existing is None or len(piece["skills"]) > len(existing["skills"]):
                out[piece["name"]] = piece
        print(f"  view={view}: {len(pieces):3d} 件")
    print(f"\n合计 {total_rows} 行 / 去重后 {len(out)} 件防具")
    return {"armor": out, "source": "kiranico-mhrise"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="抓取崛起防具技能列（kiranico）")
    parser.add_argument("--out", type=Path, default=CACHE_DIR / "armor_skills.json")
    parser.add_argument("--cached", action="store_true")
    args = parser.parse_args(argv)

    data = fetch(args.cached)
    if not data["armor"]:
        print("[失败] 没有抓到任何防具")
        return 2

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    skills = {s["name"] for piece in data["armor"].values() for s in piece["skills"]}
    print(f"覆盖技能 {len(skills)} 个")
    print(f"已写入 {args.out}（{args.out.stat().st_size / 1024:.1f} KB）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
