"""W4 光照单测：法线亮度系数（纯函数，docs/W4_TEST_PLAN_20261129.md §1）。"""

from __future__ import annotations

from pymc2.domain.elevation import ElevationGrid
from pymc2.domain.entities.mech import MAP_TILES
from pymc2.presentation.lighting import LIGHT_DIR, LIGHT_STRENGTH_PER_LEVEL, tile_light_add, tile_light_factor


def _grid(elev: dict[tuple[int, int], int]) -> ElevationGrid:
    rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
    for (x, y), value in elev.items():
        rows[y][x] = value
    return ElevationGrid(rows)


class TestLightFactor:
    def test_flat_is_neutral(self) -> None:
        """flat 网格 factor 恒 1.0（FR-1.3 回归钉）。"""
        grid = ElevationGrid.flat()
        for tile in [(0, 0), (10, 10), (39, 39)]:
            assert tile_light_factor(grid, tile) == 1.0
            assert tile_light_add(grid, tile) == 0

    def test_local_flat_tile_in_hills_is_neutral(self) -> None:
        """丘陵网格中的局部平地（四邻同高）factor = 1.0。"""
        grid = _grid({(5, 5): 2, (5, 6): 2, (5, 7): 2, (6, 5): 2, (6, 6): 0, (6, 7): 2})
        # (5,6) 东西同高（2/2）、南北同高（2/2）→ 梯度 0
        assert tile_light_factor(grid, (5, 6)) == 1.0

    def test_west_facing_slope_is_lit(self) -> None:
        """东高西低（坡面朝西）→ 光来自西北 → 向阳提亮（FR-1.2）。"""
        grid = _grid({(6, 10): 2})  # (5,10) 西邻 0、东邻 0？→ 单点：gx=(0-0)/2=0
        # 需要线坡：一排东高
        rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
        for x in range(6, 10):
            rows[10][x] = x - 5  # 1,2,3,4 递增东坡
        grid = ElevationGrid(rows)
        # tile (7,10)：gx=(3-1)/2=1（东更高）→ 坡面朝西 → 向阳
        assert tile_light_factor(grid, (7, 10)) > 1.0

    def test_east_facing_slope_in_shadow(self) -> None:
        """西高东低（坡面朝东）→ 背光压暗。"""
        rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
        for x in range(6, 10):
            rows[10][x] = 10 - x  # 4,3,2,1 递减西坡
        grid = ElevationGrid(rows)
        # tile (7,10)：gx=(1-3)/2=-1（西更高）→ 坡面朝东 → 背光
        assert tile_light_factor(grid, (7, 10)) < 1.0

    def test_contrast_meets_acceptance(self) -> None:
        """向阳/背阳亮度差 ≥ 10/255（FR-1.2 验收阈值换算：add 差 ≥5 每通道）。"""
        rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
        for x in range(6, 10):
            rows[10][x] = x - 5
        west_slope = ElevationGrid(rows)
        lit_add = tile_light_add(west_slope, (7, 10))
        rows2 = [[0] * MAP_TILES for _ in range(MAP_TILES)]
        for x in range(6, 10):
            rows2[10][x] = 10 - x
        east_slope = ElevationGrid(rows2)
        shadow_add = tile_light_add(east_slope, (7, 10))
        assert abs(lit_add - shadow_add) >= 5

    def test_constants_single_source(self) -> None:
        """常量单处定义钉（西北光 + 定标强度）。"""
        assert LIGHT_DIR == (-1.0, -1.0)
        assert LIGHT_STRENGTH_PER_LEVEL == 0.12

    def test_edge_tiles_no_crash(self) -> None:
        """地图角落/边缘：越界高程按 0 平面延伸，不抛异常。"""
        grid = _grid({(0, 0): 3, (39, 39): 3})
        for tile in [(0, 0), (39, 39), (0, 39), (39, 0)]:
            assert 0.0 < tile_light_factor(grid, tile) < 2.0
