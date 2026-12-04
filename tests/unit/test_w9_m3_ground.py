"""W9 M3 移动与地形扩展单测（W9_TEST_PLAN §2.2 批 A 部分：U7-U9，3 例）。

设计（docs/W9_DESIGN_20261204.md §1 M3）：2.23 道路加速（_climb_multiplier 同点
×1.25、高程乘法复合）+ is_road_tile 统一判定 + 2.15 框选散开 3×3 网格。
U10-JumpJet/crater 属批 B，勿在本文件实现。
"""

from __future__ import annotations

import math

import pytest

from pymc2.domain.elevation import ElevationGrid
from pymc2.domain.entities.mech import (
    MAP_TILES,
    TILE_SIZE_PX,
    Faction,
    Mech,
    Weapon,
)
from pymc2.domain.terrain_rules import is_road_tile
from pymc2.services.battle_service import BattleService
from pymc2.services.order_dispatcher import (
    _SPREAD_GRID,
    SPREAD_CELL_STEP_TILES,
    SPREAD_MIN_UNITS,
    OrderDispatcher,
)


def _tile_center(tile: tuple[int, int]) -> tuple[float, float]:
    return (tile[0] * TILE_SIZE_PX + TILE_SIZE_PX / 2, tile[1] * TILE_SIZE_PX + TILE_SIZE_PX / 2)


def _mech(mech_id: str, tile: tuple[int, int], faction: Faction = Faction.PLAYER) -> Mech:
    return Mech(mech_id, faction, *_tile_center(tile), weapon=Weapon("ppc", 25, 420.0, 2.0))


class TestRoadSpeed:
    def test_u7_road_multiplier_and_elevation_composition(self) -> None:
        """U7：道路 tile 速度 ×1.25（96→120 基线 DOD）；高程加成乘法复合。"""
        road_tiles = frozenset({(6, 10), (7, 10)})
        # 基线（无道路集合）：flat 恒 96 px/s（存量公式）
        baseline = BattleService()
        baseline.add_mech(_mech("px-01", (6, 10)))
        assert baseline.move_mech("px-01", *_tile_center((8, 10)))
        baseline.tick(0.1)
        base_mech = baseline.get("px-01")
        assert base_mech is not None
        assert base_mech.x == pytest.approx(208.0 + 96.0 * 0.1)

        # 道路：所在 tile ∈ road_tiles → 120 px/s
        service = BattleService(road_tiles=road_tiles)
        service.add_mech(_mech("px-01", (6, 10)))
        assert service.move_mech("px-01", *_tile_center((8, 10)))
        service.tick(0.1)
        mech = service.get("px-01")
        assert mech is not None
        assert mech.x == pytest.approx(208.0 + 96.0 * 1.25 * 0.1)  # 96→120 px/s（DOD）

        # 复合：道路 ×1.25 与上坡 ×1/1.5 同时生效（本帧将进入 1 级高程 tile）
        rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
        rows[10][7] = 1
        hills = BattleService(road_tiles=road_tiles, elevation=ElevationGrid(rows))
        hills.add_mech(_mech("px-01", (6, 10)))
        hills_mech = hills.get("px-01")
        assert hills_mech is not None
        hills_mech.x = 220.0  # 本帧推进将跨入 tile(7,10)（224px 边界）
        assert hills.move_mech("px-01", *_tile_center((8, 10)))
        hills.tick(0.1)
        assert hills_mech.x == pytest.approx(220.0 + 96.0 * 1.25 / 1.5 * 0.1)


class TestRoadTileRule:
    def test_u8_is_road_tile_unified(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """U8：is_road_tile 统一判定——pak terrain_type 有值优先 / 无值十字回退。"""
        # 回退路径（无 pak / terrain_type 缺省）：默认地图道路十字
        assert is_road_tile((0, 10)) is True  # 行 10
        assert is_road_tile((25, 0)) is True  # 列 25
        assert is_road_tile((5, 5)) is False
        # pak 有值优先：非道路枚举 → 不回退十字（行 10 也不再判路）
        assert is_road_tile((5, 10), terrain_type=7) is False
        # pak 枚举命中官方道路码 → 判路（枚举集逆向确认后全链生效的路径）
        import pymc2.domain.terrain_rules as terrain_rules

        monkeypatch.setattr(terrain_rules, "ROAD_TERRAIN_TYPES", frozenset({7}))
        assert is_road_tile((5, 5), terrain_type=7) is True
        assert is_road_tile((5, 5), terrain_type=8) is False


class TestBoxSelectSpread:
    def test_u9_spread_3x3_spacing_and_occupancy(self) -> None:
        """U9：4 单位散开后两两间距 ≥2 tile（DOD）；占位校验不重叠。"""
        service = BattleService()
        for index, tile in enumerate(((8, 10), (6, 10), (6, 8), (8, 8))):
            service.add_mech(_mech(f"px-{index + 1:02d}", tile))
        service.add_mech(_mech("ex-01", (10, 8), Faction.ENEMY))  # 占位校验：静态敌占 (10,8)
        dispatcher = OrderDispatcher()
        assert dispatcher.issue_move(("px-01", "px-02", "px-03", "px-04"), (10, 10), service) is True
        targets: dict[str, tuple[float, float] | None] = {}
        for index in range(1, 5):
            mech = service.get(f"px-{index:02d}")
            assert mech is not None
            targets[mech.id] = mech.move_target
        assert all(target is not None for target in targets.values())
        # 最近优先：px-01（距目标最近）恰得中心格
        assert targets["px-01"] == _tile_center((10, 10))
        # 两两间距 ≥ 2 tile（64px，格距构造性满足）
        points = [target for target in targets.values() if target is not None]
        for first in range(len(points)):
            for second in range(first + 1, len(points)):
                dist = math.hypot(points[first][0] - points[second][0], points[first][1] - points[second][1])
                assert dist >= 2 * TILE_SIZE_PX
        # 占位校验：无单位被派往静态敌占据的 (10,8)；落点互异（不重叠）
        assert _tile_center((10, 8)) not in points
        assert len(set(points)) == len(points)

    def test_u9_spread_grid_geometry_is_two_tile_pitch(self) -> None:
        """U9 补充锚点：3×3 格位偏移恒 2 tile 格距、近目标优先序确定。"""
        assert len(_SPREAD_GRID) == 9
        assert _SPREAD_GRID[0] == (0, 0)  # 中心最近优先
        for dx, dy in _SPREAD_GRID[1:]:
            assert (dx, dy) != (0, 0)
            assert dx % SPREAD_CELL_STEP_TILES == 0 and dy % SPREAD_CELL_STEP_TILES == 0
        assert SPREAD_MIN_UNITS == 3  # 散开生效下限（2 单位保存量堆叠回归钉）
