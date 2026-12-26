#!/usr/bin/env python3
"""W1 原版数值快照门禁：直读官方单位表 → 基线 JSON（REPLICATION_METHODOLOGY_COMPARISON §4-P1）。

直源依据：~/.pymc2/mc2-assets/Data/Objects/*.csv（Shared Source 2006 资产）。
CSV 结构（mech_talon.csv 实测）：
- 底盘块行 `label,value,,key,value,,key,value,,,...`（Identification 行起）：
  f0/f1 = 左对（MechName/DescIndex/...），f3/f4 = 中列（Tonnage/MaxRunSpeed/...），
  f6/f7 = 右列（Advanced Sensor/Optics/...）。
- 装甲行：`Base Armor Values,Head,...` 表头 + `BaseInternalStructure,...` +
  `BaseArmorPoints,...`（8 部位 + 3 后甲）。
- 武器行：`MasterComponentID,Load#,...` 表头 + `ItemNMasterId,...`（Range ∈
  short/medium/long 为武器；N/A 为结构件）。

用法：`.venv/bin/python scripts/extract_units_baseline.py [--out tests/data/units_baseline.json]`
官方资产零入库：脚本只读资产根，产物为派生数值快照（非资产本体）。
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

DEFAULT_ASSET_ROOT = Path.home() / ".pymc2" / "mc2-assets"
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "tests" / "data" / "units_baseline.json"

# 非单位表（混在同一目录的规则表/表驱动数据）：不入单位基线（heat/compbas 由 W2 提取）。
NON_UNIT_CSVS = {"Effects.csv", "heat.csv", "compbas.csv", "variants.csv", "Pilots.csv", "BadPilots.csv", "HBSTATZ.csv"}

# 官方几何：tile 32px = 10 m → 3.2 px/m（mech.py R10-③ 直源注释同源）。
PX_PER_M = 32 / 10

ARMOR_PART_HEADER = "Base Armor Values"
STRUCTURE_ROW = "BaseInternalStructure"
ARMOR_ROW = "BaseArmorPoints"
WEAPON_HEADER = "MasterComponentID"
WEAPON_RANGE_KINDS = {"short", "medium", "long"}


def _parse_pair_rows(lines: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """解析底盘块三列对：返回 (左对 f0/f1, 中右列 f3/f4+f6/f7 合并)。"""
    left: dict[str, str] = {}
    mid_right: dict[str, str] = {}
    for line in lines:
        fields = line.split(",")
        if len(fields) >= 8 and fields[3]:
            if fields[6]:
                mid_right[fields[3]] = fields[4]
                mid_right[fields[6]] = fields[7]
            else:
                mid_right[fields[3]] = fields[4]
        elif len(fields) >= 2 and fields[0] and fields[1]:
            left[fields[0]] = fields[1]
    return left, mid_right


def _parse_unit_csv(path: Path, structure_keys: list[str], armor_keys: list[str]) -> dict[str, object] | None:
    """解析单张单位 CSV → 快照 dict；结构不识别（非单位表）返回 None。"""
    lines = [raw.strip() for raw in path.read_text(encoding="utf-8", errors="replace").splitlines() if raw.strip()]
    if not any(raw.startswith("Base Armor Values") or raw.startswith("BaseInternalStructure") for raw in lines):
        return None

    left, stats = _parse_pair_rows(lines)

    structure: dict[str, int] = {}
    armor: dict[str, int] = {}
    weapons: list[dict[str, str]] = []
    in_weapons = False
    for line in lines:
        fields = line.split(",")
        if fields[0] == STRUCTURE_ROW:
            for key, value in zip(structure_keys, fields[1:], strict=False):
                if value and value.strip().isdigit():
                    structure[key] = int(value)
        elif fields[0] == ARMOR_ROW:
            for key, value in zip(armor_keys, fields[1:], strict=False):
                if value and value.strip().isdigit():
                    armor[key] = int(value)
        elif fields[0] == WEAPON_HEADER:
            in_weapons = True
        elif in_weapons and fields[0].startswith("Item") and len(fields) >= 13 and fields[6] in WEAPON_RANGE_KINDS:
            weapons.append(
                {
                    "name": fields[5],
                    "range": fields[6],
                    "heat": fields[7],
                    "damage": fields[9],
                }
            )

    return {
        "mech_name": left.get("MechName", path.stem),
        "tonnage": stats.get("Tonnage", ""),
        "max_run_speed_mps": stats.get("MaxRunSpeed", ""),
        "total_armor": stats.get("Total Armor", ""),
        "heat_index": stats.get("Heat Index", ""),
        "chassis_br": stats.get("ChassisBR", ""),
        "chassis_c_bills": stats.get("ChassisC-Bills", ""),
        "advanced_sensor": stats.get("Advanced Sensor", ""),
        "structure": structure,
        "armor": armor,
        "weapons": weapons,
    }


def extract(asset_root: Path) -> dict[str, object]:
    """扫描 Data/Objects/*.csv → 单位基线 dict（键 = 文件 stem）。"""
    objects_dir = asset_root / "Data" / "Objects"
    units: dict[str, object] = {}
    for path in sorted(objects_dir.glob("*.csv")):
        if path.name in NON_UNIT_CSVS:
            continue
        global structure_keys, armor_keys  # 由表头行注入（每文件同构，取首个命中）
        lines = [raw.strip() for raw in path.read_text(encoding="utf-8", errors="replace").splitlines() if raw.strip()]
        structure_keys, armor_keys = [], []
        for line in lines:
            fields = line.split(",")
            if fields[0] == ARMOR_PART_HEADER:
                structure_keys = [key.strip() for key in fields[1:12]]
                armor_keys = structure_keys
                break
        if not structure_keys:
            structure_keys = [
                "Head",
                "LeftArm",
                "RightArm",
                "LeftTorso",
                "RightTorso",
                "CenterTorso",
                "LeftLeg",
                "RightLeg",
            ]
            armor_keys = structure_keys
        snapshot = _parse_unit_csv(path, structure_keys, armor_keys)
        if snapshot is not None:
            units[path.stem] = snapshot
    return {
        "source": "Data/Objects/*.csv",
        "asset_root_env": "PYMC2_MC2_ASSETS",
        "px_per_m": PX_PER_M,
        "unit_count": len(units),
        "units": units,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    default_root = Path(os.environ.get("PYMC2_MC2_ASSETS", str(DEFAULT_ASSET_ROOT)))
    parser.add_argument("--asset-root", type=Path, default=default_root)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    baseline = extract(args.asset_root)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(baseline, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    print(f"units={baseline['unit_count']} -> {args.out}")


if __name__ == "__main__":
    main()
