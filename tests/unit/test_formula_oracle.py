"""W2 公式差分 harness（P0-W2，REPLICATION_METHODOLOGY_COMPARISON §4-P2）：

官方 oracle 数值表（tests/data/oracle_tables.json，scripts/extract_oracle_tables.py
生成自 heat.csv / compbas.csv / Code/mech.cpp）钉测 + 单位表自洽 + 已知偏差清单钉住。
方法论口径：已对齐语义全等断言；未对齐语义以偏差清单显性化（防无声改动），
语义对齐收口在 R12（GAP/manifest target_wave）。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pymc2.domain.systems.ballistic import HIT_FALLOFF, MAX_SCATTER_PX, MIN_SCATTER_PX
from pymc2.domain.systems.heat import ACCURACY_PENALTY_MULTIPLIER, ACCURACY_PENALTY_THRESHOLD, MAX_HEAT

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def _load(name: str) -> dict[str, object]:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def oracle() -> dict[str, object]:
    return _load("oracle_tables.json")


@pytest.fixture(scope="module")
def units() -> dict[str, object]:
    return _load("units_baseline.json")["units"]


@pytest.fixture(scope="module")
def manifest() -> dict[str, object]:
    return _load("replication_deviation_manifest.json")


class TestHeatTableOracle:
    """F1 官方热效应全表（heat.csv 31 行 × 6 列）快照钉测。"""

    def test_full_table_shape(self, oracle: dict[str, object]) -> None:
        rows = oracle["heat_table"]
        assert len(rows) == 31
        assert all(len(row) == 6 for row in rows)

    def test_threshold_pins(self, oracle: dict[str, object]) -> None:
        rows = oracle["heat_table"]
        assert rows[0] == [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]  # 冷机全零
        assert rows[14][1] == pytest.approx(0.8)  # heat14 停机爬坡起点
        assert rows[19][2] == pytest.approx(0.8)  # heat19 弹药殉爆起点
        assert rows[15][5] == 1.0  # heat15 驾驶员热伤起点
        assert rows[30][1] == 100.0  # heat30 → 100% shutdown
        assert rows[30][3] == 180.0  # Move Mod 顶格
        assert rows[30][4] == pytest.approx(81.0)  # Fire Weapon Mod 顶格

    def test_shutdown_monotonic(self, oracle: dict[str, object]) -> None:
        shutdown = [row[1] for row in oracle["heat_table"]]
        assert shutdown == sorted(shutdown)

    def test_official_shutdown_threshold_vs_ours_recorded(self, oracle: dict[str, object]) -> None:
        """官方 heatShutdown=30 vs 我方 MAX_HEAT=100：量纲偏差必须留在 manifest（heat-scale）。"""
        assert float(oracle["heat_shutdown"]) == 30.0
        assert MAX_HEAT == 100.0
        entries = {entry["id"]: entry for entry in _load("replication_deviation_manifest.json")["entries"]}
        assert "MAX_HEAT=100" in entries["heat-scale"]["ours"]


class TestWeaponTableOracle:
    """F2 官方武器主表（compbas.csv 37 行）快照钉测。"""

    def test_table_shape_and_types(self, oracle: dict[str, object]) -> None:
        weapons = oracle["weapons"]
        assert len(weapons) == 37
        type_counts: dict[str, int] = {}
        for weapon in weapons.values():
            type_counts[weapon["type"]] = type_counts.get(weapon["type"], 0) + 1
        assert type_counts == {"EnergyWeapon": 16, "BallisticWeapon": 14, "MissileWeapon": 7}

    def test_clan_er_large_laser_pin(self, oracle: dict[str, object]) -> None:
        weapon = oracle["weapons"]["150"]
        assert weapon["name"] == "Clan ER Large Laser"
        assert weapon["range"] == "long"
        assert weapon["heat"] == "12.00"
        assert weapon["damage"] == "4.00"
        assert weapon["recycle"] == "4.00"  # 开火周期 s（官方直源）

    def test_clan_er_laser_pin(self, oracle: dict[str, object]) -> None:
        weapon = oracle["weapons"]["152"]
        assert weapon["name"] == "Clan ER Laser"
        assert weapon["range"] == "medium"
        assert weapon["heat"] == "5.00"
        assert weapon["damage"] == "2.50"

    def test_ranges_all_valid(self, oracle: dict[str, object]) -> None:
        assert all(weapon["range"] in ("short", "medium", "long") for weapon in oracle["weapons"].values())


class TestHitLocationOracle:
    """F3 官方部位命中表（mech.cpp MechHitLocationTable：12 弹着弧 × 11 部位）快照钉测。"""

    def test_table_shape(self, oracle: dict[str, object]) -> None:
        rows = oracle["hit_location_table"]
        assert len(rows) == 12
        assert all(len(row["values"]) == 11 for row in rows)

    def test_arc_pins(self, oracle: dict[str, object]) -> None:
        by_arc = {row["arc"]: row["values"] for row in oracle["hit_location_table"]}
        assert len(by_arc) == 12  # 弧名唯一
        assert by_arc["Top Front"] == [30, 20, 25, 25, 0, 0, 0, 0, 0, 0, 0]
        assert by_arc["Top Rear"] == [30, 0, 0, 0, 0, 0, 0, 0, 20, 25, 25]
        assert by_arc["Bottom Left"] == [0, 0, 0, 0, 0, 0, 100, 0, 0, 0, 0]

    def test_uniform_arc_aggregate_shares(self, oracle: dict[str, object]) -> None:
        """均匀弧向聚合 → 部位命中份额（对照我方近似权重的量化口径，实测
        grand=1200：Head 8.3%/LA 6.7%/RA 7.9%/LT 7.9%/RT 7.5%/CT 7.5%/LL 15.8%/
        RL 15.8%/后甲三列 6.7-7.9%——官方腿部为最高命中桶，与我方 CT 0.25 居首
        的近似权重分布不同，偏差已入 manifest hit-location-weights）。"""
        rows = oracle["hit_location_table"]
        totals = [sum(row["values"][col] for row in rows) for col in range(11)]
        assert sum(totals) == 1200  # 官方表总权重（12 弧 × 100）
        grand = float(sum(totals))
        head_share = totals[0] / grand
        assert head_share == pytest.approx(100 / 1200, abs=0.001)  # Head 8.3%
        legs_share = (totals[6] + totals[7]) / grand  # LL+RL = 官方最高命中桶
        assert legs_share == pytest.approx(380 / 1200, abs=0.001)  # 31.7%
        assert head_share * 2 < legs_share  # 腿部命中显著高于头部

    def test_our_weights_are_documented_approximation(self) -> None:
        """我方 HIT_WEIGHTS 与官方表差异必须留在 manifest（hit-location-weights）。"""
        entries = {entry["id"]: entry for entry in _load("replication_deviation_manifest.json")["entries"]}
        assert "HIT_WEIGHTS" in entries["hit-location-weights"]["ours"]


class TestBodyStateHeatOracle:
    """F4 官方状态产热 + 热常量（mech.cpp:386-398/458-463）快照钉测。"""

    def test_body_state_heat_pins(self, oracle: dict[str, object]) -> None:
        assert oracle["body_state_heat"] == [0.0, 0.0, 0.15, 0.3, 0.15, 0.1, 0.75, 0.0, 0.0]
        # 顺序：Parked/Standing/Walking/Running/Reverse/Limping/Jumping/FallenF/FallenB
        assert oracle["body_state_heat"][3] == 0.3  # Running 档产热

    def test_constants_pins(self, oracle: dict[str, object]) -> None:
        assert oracle["heat_shutdown"] == 30.0
        assert oracle["stand_up_heat"] == 15.0
        assert oracle["heat_check_frequency"] == 10.0
        assert oracle["heat_sink_efficiency"] == 1.0

    def test_movement_heat_gap_recorded(self, oracle: dict[str, object]) -> None:
        entries = {entry["id"]: entry for entry in _load("replication_deviation_manifest.json")["entries"]}
        assert "BodyStateHeat" in entries["body-state-heat"]["official"]


class TestUnitWeaponConsistency:
    """F5 数据自洽 oracle：单位 CSV 武器名 ⊆ compbas 主表名（34 单位全遍历）。"""

    def test_all_unit_weapons_exist_in_master_table(self, oracle: dict[str, object], units: dict[str, object]) -> None:
        master_names = {weapon["name"] for weapon in oracle["weapons"].values()}
        checked = 0
        for stem, unit in units.items():
            for weapon in unit["weapons"]:
                assert weapon["name"] in master_names, f"{stem}: {weapon['name']} 不在主表"
                checked += 1
        assert checked >= 100  # 官方载装规模下限（实测 ~180 行武器）

    def test_weapon_heat_damage_fields_nonempty(self, units: dict[str, object]) -> None:
        for stem, unit in units.items():
            for weapon in unit["weapons"]:
                assert weapon["heat"] and weapon["damage"], f"{stem}: {weapon['name']} 数值列缺失"


class TestDeviationManifest:
    """F6 已知偏差清单钉住：条目集与必填字段不可无声改动（语义对齐收口在 R12）。"""

    EXPECTED_IDS = {
        "heat-scale",
        "heat-move-mod",
        "heat-fire-mod",
        "heat-ammo-explosion",
        "heat-injuries",
        "hit-location-weights",
        "body-state-heat",
        "weapon-dual-layer",
    }

    def test_manifest_ids_stable(self, manifest: dict[str, object]) -> None:
        entries = manifest["entries"]
        assert {entry["id"] for entry in entries} == self.EXPECTED_IDS
        assert all(entry["status"] == "open" and entry["target_wave"] == "R12" for entry in entries)

    def test_our_heat_semantics_pinned_against_manifest(self, manifest: dict[str, object]) -> None:
        """我方热三常量（80 阈值 ×0.7 / MAX_HEAT 100）与 manifest 记录一致——改动需同步清单。"""
        entries = {entry["id"]: entry for entry in manifest["entries"]}
        assert "heat ≥ 80 → ×0.7" in entries["heat-fire-mod"]["ours"]
        assert str(ACCURACY_PENALTY_THRESHOLD) == "80.0"
        assert ACCURACY_PENALTY_MULTIPLIER == 0.7
        assert MAX_HEAT == 100.0

    def test_ballistic_constants_still_documented(self) -> None:
        """散布/衰减常量在场（未接官方散布公式的留痕锚点——R12 扩 manifest 时补条目）。"""
        assert HIT_FALLOFF == 0.75
        assert 0 < MIN_SCATTER_PX < MAX_SCATTER_PX
