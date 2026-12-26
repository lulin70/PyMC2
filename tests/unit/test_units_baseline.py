"""W1 原版数值快照门禁（P0-W1，REPLICATION_METHODOLOGY_COMPARISON §4-P1）：

官方单位表直读快照（tests/data/units_baseline.json，scripts/extract_units_baseline.py
生成自 ~/.pymc2/mc2-assets/Data/Objects/*.csv）↔ 域模型常量绑定。目的：杜绝「手感
偏差」复发（R10 速度 96 px/s 教训制度化）——常量改动或官方数据再提取失配即 CI 红。

换算链直源：官方 MaxRunSpeed 单位 m/s；tile 32px = 10 m → PX_PER_M = 3.2 px/m；
跑速 px/s = MaxRunSpeed × 3.2；走/跑 = 2/3 档（main.RUN_SPEED_FACTOR 1.5）。
快照口径：weapons 为该 CSV 全部 Variant 块武器行累计（talon 2 变体/atlas 3 变体）。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts.extract_units_baseline import PX_PER_M

import pymc2.main as main_module
from pymc2.domain.entities.mech import MOVE_SPEED_PX_S
from pymc2.domain.entities.vehicle import VEHICLE_MOVE_SPEED_PX_S

BASELINE_PATH = Path(__file__).resolve().parents[1] / "data" / "units_baseline.json"


def _load_baseline() -> dict[str, object]:
    return json.loads(BASELINE_PATH.read_text(encoding="utf-8"))


def _run_px_s(mps: float) -> float:
    """官方跑速换算：m/s × 3.2 px/m → px/s（R10-③ 直源链）。"""
    return mps * PX_PER_M


class TestBaselinePresence:
    def test_baseline_file_exists_with_units(self) -> None:
        data = _load_baseline()
        units = data["units"]
        assert data["source"] == "Data/Objects/*.csv"
        assert isinstance(units, dict)
        assert len(units) >= 30  # 官方在场 34 张单位表（除规则表/表驱动 CSV）

    def test_px_per_m_matches_tile_geometry(self) -> None:
        # tile 32px / 10m（mech.py R10-③ 注释同源）——几何改动必须连带重提取
        assert PX_PER_M == 32 / 10


class TestSpeedChainBinding:
    """速度常量 ↔ 官方数据绑定：常量失配（如 R10 前 96 px/s）即本类拦下。"""

    def test_mech_walk_run_matches_madcat_chassis(self) -> None:
        data = _load_baseline()
        units = data["units"]
        # mech_talon.csv = Mad Cat 底盘（Total Armor 397 实测）+ bushwacker/madcat 同 23 m/s
        for stem in ("mech_talon", "bushwacker", "madcat"):
            unit = units[stem]
            assert float(unit["max_run_speed_mps"]) == 23.0
        run_px_s = main_module.RUN_SPEED_FACTOR * MOVE_SPEED_PX_S
        assert run_px_s == pytest.approx(_run_px_s(23.0), abs=0.5)  # 73.5 ≈ 73.6

    def test_vehicle_speed_matches_scout_copter(self) -> None:
        data = _load_baseline()
        unit = data["units"]["scoutcopter"]
        assert float(unit["max_run_speed_mps"]) == 31.0
        run_px_s = main_module.RUN_SPEED_FACTOR * VEHICLE_MOVE_SPEED_PX_S
        assert run_px_s == pytest.approx(_run_px_s(31.0), abs=0.5)  # 99 ≈ 99.2

    def test_official_speed_spectrum_pins(self) -> None:
        """谱系钉测（慢档 Atlas/Urbanmech 15 → 48 px/s；快档 Anubis 35 → 112 px/s）
        ——逐单位速度谱（R11 候选）的上界与下界留痕。"""
        data = _load_baseline()
        units = data["units"]
        assert _run_px_s(float(units["atlas"]["max_run_speed_mps"])) == pytest.approx(48.0, abs=0.1)
        assert _run_px_s(float(units["urbanmech"]["max_run_speed_mps"])) == pytest.approx(48.0, abs=0.1)
        assert _run_px_s(float(units["anubis"]["max_run_speed_mps"])) == pytest.approx(112.0, abs=0.1)
        speeds = {float(unit["max_run_speed_mps"]) for unit in units.values() if unit["max_run_speed_mps"]}
        assert min(speeds) >= 10.0 and max(speeds) <= 40.0


class TestSnapshotIntegrity:
    def test_every_unit_has_full_part_structure(self) -> None:
        data = _load_baseline()
        for stem, unit in data["units"].items():
            structure = unit["structure"]
            assert len(structure) == 8, f"{stem} 部位结构应 8 项（HEAD/LA/RA/LT/RT/CT/LL/RL）"
            assert all(value > 0 for value in structure.values()), stem
            assert int(unit["total_armor"]) >= 0
            tonnage = float(unit["tonnage"])
            assert 5.0 <= tonnage <= 100.0, f"{stem} 噸位越界 {tonnage}"

    def test_madcat_chassis_weapon_snapshot(self) -> None:
        """武器快照样例（Mad Cat 底盘：官方 2×Clan ER Large Laser + 2×Clan ER Laser
        起，多 Variant 累计）：快照被无声改动即拦下。"""
        data = _load_baseline()
        weapons = data["units"]["mech_talon"]["weapons"]
        assert len(weapons) >= 4
        names = [weapon["name"] for weapon in weapons]
        assert names.count("Clan ER Large Laser") >= 2
        assert names.count("Clan ER Laser") >= 2
        large = next(weapon for weapon in weapons if weapon["name"] == "Clan ER Large Laser")
        assert large["range"] == "long"
        assert large["heat"] == "10"  # 官方 Item 行 Heat 列（compbas.csv 主表同源）
        assert large["damage"] == "6"

    def test_light_copter_single_weapon(self) -> None:
        data = _load_baseline()
        weapons = data["units"]["scoutcopter"]["weapons"]
        assert len(weapons) == 1
        assert weapons[0]["range"] in ("short", "medium", "long")
