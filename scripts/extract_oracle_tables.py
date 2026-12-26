#!/usr/bin/env python3
"""W2 公式差分 oracle 提取（P0-W2，REPLICATION_METHODOLOGY_COMPARISON §4-P2）。

官方三源 → tests/data/oracle_tables.json：
- Data/Objects/heat.csv：热效应全表（heat/%Shutdown/%AmmoExplosion/MoveMod/FireWeaponMod/Injuries）。
- Data/Objects/compbas.csv：武器主表（Type ∈ EnergyWeapon/Ballistic/MissileWeapon 全 37 行）。
- Code/mech.cpp：MechHitLocationTable（12 弹着弧 × 11 部位命中分布，char 数组字面量）、
  BodyStateHeat（9 状态产热）、heatShutdown/StandUpHeat/HeatCheckFrequency 常量
  （mech.cpp:386-398/401-414/458-463 实测行号）。

用法：`.venv/bin/python scripts/extract_oracle_tables.py [--out tests/data/oracle_tables.json]`
官方资产/源码零入库：产物为派生数值快照。
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

DEFAULT_ASSET_ROOT = Path.home() / ".pymc2" / "mc2-assets"
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "tests" / "data" / "oracle_tables.json"

WEAPON_TYPES = {"EnergyWeapon", "BallisticWeapon", "MissileWeapon"}
NUM_ARRAY_RE = re.compile(r"-?\d+(?:\.\d+)?")


def extract_heat_table(objects_dir: Path) -> list[list[float]]:
    """heat.csv 全表：跳过 // 注释头，逐行 6 列数值。"""
    rows: list[list[float]] = []
    for raw in (objects_dir / "heat.csv").read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        values = [float(field) for field in line.split(",") if field.strip()]
        if len(values) == 6:
            rows.append(values)
    return rows


def extract_weapon_table(objects_dir: Path) -> dict[str, dict[str, str]]:
    """compbas.csv 武器行：id → {type/name/recycle/heat/weight/damage/br/rp/range}。"""
    weapons: dict[str, dict[str, str]] = {}
    lines = (objects_dir / "compbas.csv").read_text(encoding="utf-8", errors="replace").splitlines()
    for raw in lines[1:]:  # 首行表头
        fields = [field.strip() for field in raw.split(",")]
        if len(fields) < 11 or fields[1] not in WEAPON_TYPES:
            continue
        weapons[fields[0]] = {
            "type": fields[1],
            "name": fields[2],
            "crit_hits": fields[3],
            "recycle": fields[4],
            "heat": fields[5],
            "weight": fields[6],
            "damage": fields[7],
            "br": fields[8],
            "rp": fields[9],
            "range": fields[10],
        }
    return weapons


def _extract_char_array(source: str, name: str) -> list[tuple[str, list[int]]]:
    """mech.cpp char 数组字面量 → [(弧注释, 11 值)]（MechHitLocationTable 专形）。"""
    start = source.index(f"{name}[")
    body = source[start : source.index("};", start)]
    rows: list[tuple[str, list[int]]] = []
    for line in body.splitlines():
        comment = ""
        if "//" in line:
            line, comment = line.split("//", 1)
            comment = comment.strip()
        values = [int(value) for value in NUM_ARRAY_RE.findall(line)]
        if values:
            rows.append((comment, values))
    return rows


def _extract_float_array(source: str, name: str) -> list[float]:
    start = source.index(f"{name}[")
    body = source[start : source.index("};", start)]
    return [float(value) for value in NUM_ARRAY_RE.findall(body)]


def _extract_constant(source: str, pattern: str) -> float:
    match = re.search(pattern, source)
    if match is None:
        raise ValueError(f"mech.cpp 常量未命中: {pattern}")
    return float(match.group(1))


def extract_mech_cpp(code_dir: Path) -> dict[str, object]:
    """mech.cpp 直源：部位命中表 + 状态产热 + 热阈值常量。"""
    source = (code_dir / "mech.cpp").read_text(encoding="utf-8", errors="replace")
    return {
        "hit_location_table": [
            {"arc": arc, "values": values} for arc, values in _extract_char_array(source, "MechHitLocationTable")
        ],
        "body_state_heat": _extract_float_array(source, "BodyStateHeat"),
        "heat_shutdown": _extract_constant(source, r"long heatShutdown = ([\d.]+);"),
        "stand_up_heat": _extract_constant(source, r"float StandUpHeat = ([\d.]+);"),
        "heat_check_frequency": _extract_constant(source, r"float HeatCheckFrequency = ([\d.]+);"),
        "heat_sink_efficiency": _extract_constant(source, r"float heatSinkEfficiency = ([\d.]+);"),
    }


def extract(asset_root: Path) -> dict[str, object]:
    objects_dir = asset_root / "Data" / "Objects"
    heat_rows = extract_heat_table(objects_dir)
    return {
        "source_mech_cpp": "Code/mech.cpp:386-463",
        "source_heat_csv": "Data/Objects/heat.csv",
        "source_compbas_csv": "Data/Objects/compbas.csv",
        "heat_table": heat_rows,
        "weapons": extract_weapon_table(objects_dir),
        **extract_mech_cpp(asset_root / "Code"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    default_root = Path(os.environ.get("PYMC2_MC2_ASSETS", str(DEFAULT_ASSET_ROOT)))
    parser.add_argument("--asset-root", type=Path, default=default_root)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    oracle = extract(args.asset_root)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(oracle, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    print(
        f"heat_rows={len(oracle['heat_table'])} weapons={len(oracle['weapons'])} "
        f"hit_arcs={len(oracle['hit_location_table'])} -> {args.out}"
    )


if __name__ == "__main__":
    main()
