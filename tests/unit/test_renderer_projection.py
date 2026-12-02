"""W5R 透视投影 Renderer 接入单测：双模式分支 / 行带地形 / 高程偏移 / 行搜索逆变换。

演进（docs/W5R_DESIGN_20261201.md）：W3 仿射版几何断言随 M2 用户否决一并退役，
语义按功能演进修订（W5R_TEST_PLAN §6）。top 恒等存量不回归。
"""

from __future__ import annotations

import math

import pygame
import pytest

from pymc2.domain.elevation import ElevationGrid
from pymc2.domain.entities.mech import MAP_SIZE_PX, MAP_TILES, TILE_SIZE_PX
from pymc2.presentation.projection import ELEV_K, scale_at
from pymc2.presentation.renderer import ELEVATION_STEP_PX, Renderer

SCREEN_SIZE = (1280, 720)


def _grid(elev: dict[tuple[int, int], int]) -> ElevationGrid:
    rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
    for (x, y), value in elev.items():
        rows[y][x] = value
    return ElevationGrid(rows)


@pytest.fixture()
def screen() -> pygame.Surface:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


class TestTopIdentity:
    def test_world_to_screen_top_matches_legacy(self, screen: pygame.Surface) -> None:
        """top 模式 world_to_screen 逐点等于存量公式（FR-4.1 回归钉）。"""
        renderer = Renderer(screen)
        assert not renderer.is_isometric
        for x, y in [(0.0, 0.0), (100.0, 200.0), (640.5, 33.25)]:
            assert renderer.world_to_screen(x, y, 10.0, 20.0) == (
                int(x - 10.0),
                int(y - 20.0),
            )

    def test_screen_to_world_top_matches_legacy(self, screen: pygame.Surface) -> None:
        """top 模式 screen_to_world 恒等存量 _world_pos 公式（screen + camera）。"""
        renderer = Renderer(screen)
        assert renderer.screen_to_world(100, 200, 10.0, 20.0) == (110.0, 220.0)

    def test_terrain_top_untouched(self, screen: pygame.Surface) -> None:
        """top 模式地形表面尺寸/偏移与存量一致（MAP_SIZE_PX 方形，flat 偏移 0）。"""
        renderer = Renderer(screen)
        assert renderer._terrain.get_size() == (MAP_SIZE_PX, MAP_SIZE_PX)
        assert renderer._terrain_y_offset == 0
        assert renderer.terrain_screen_height() == MAP_SIZE_PX


class TestIsoTerrain:
    def test_terrain_base_untouched(self, screen: pygame.Surface) -> None:
        """W5R：isometric 不再整面缩放——底图原尺寸驻留，行带缩放移至渲染帧。"""
        renderer = Renderer(screen, projection="isometric")
        assert renderer.is_isometric
        assert renderer._terrain.get_size() == (MAP_SIZE_PX, MAP_SIZE_PX)
        assert renderer._terrain_y_offset == 0  # flat 无 terrace 预留

    def test_terrain_hills_offset_untouched(self, screen: pygame.Surface) -> None:
        """丘陵 terrace 版面偏移 = top 同值（缩放移至行带渲染，烘焙不改）。"""
        hills = _grid({(5, 5): 2})
        top = Renderer(screen, elevation=hills)
        iso = Renderer(screen, elevation=hills, projection="isometric")
        assert top._terrain_y_offset > 0
        assert iso._terrain_y_offset == top._terrain_y_offset

    def test_row_strip_depth_monotonic(self, screen: pygame.Surface) -> None:
        """可视子带宽度南 > 北（FR-1.2 近大远小程序证明，渲染帧行为）。

        M2 四轮：cam(0,0) 锚点 = 窗口中心世界点 (640,360)，南缘子带 scale 5+、
        北缘 2.9（原版 FOV 40° 收敛），断言两可视子带宽度差 > 40%。
        M2 五轮：行带改 16px 子带（键位随子带，缓存内最北/最南键取样）。"""
        renderer = Renderer(screen, elevation=_grid({(5, 5): 2}), projection="isometric")
        renderer._draw_terrain_iso(0.0, 0.0)
        keys = sorted(renderer._strip_cache)
        north = renderer._strip_cache[keys[0]]
        south = renderer._strip_cache[keys[-1]]
        assert south.get_width() > north.get_width() * 1.4


class TestElevOffset:
    def test_elev_offset_dual_mode(self, screen: pygame.Surface) -> None:
        """高程偏移：top = re×STEP（存量恒等）；iso = ×scale×cos(pitch)
        （M2 四轮原版语义：竖直上移按俯角收缩；M2 五轮 re=平滑高程）。"""
        tile = (5, 5)
        y = tile[1] * TILE_SIZE_PX + TILE_SIZE_PX / 2
        cam_y = 0.0
        top = Renderer(screen, elevation=_grid({tile: 2}))
        iso = Renderer(screen, elevation=_grid({tile: 2}), projection="isometric")
        re = top._render_elevation(tile)  # 孤丘 2 级 → 1.0
        assert top._elev_offset(tile, y, cam_y) == round(re * ELEVATION_STEP_PX)
        expected = int(re * ELEVATION_STEP_PX * scale_at(y, cam_y + 360.0) * ELEV_K)
        assert iso._elev_offset(tile, y, cam_y) == expected


class TestInverseRowSearch:
    def test_flat_iso_inverse_accurate(self, screen: pygame.Surface) -> None:
        """平坦地形 isometric 逆变换：地图内屏点 roundtrip ≤半 tile（FR-3.1）。

        采样避开地图以北的天空区（该区无对应地面行，逆变换走近似回退）。"""
        renderer = Renderer(screen, projection="isometric")
        cam_x, cam_y = 100.0, 50.0
        for sx, sy in [(640, 360), (300, 260), (900, 500), (640, 300)]:
            wx, wy = renderer.screen_to_world(sx, sy, cam_x, cam_y)
            # 正向回投：世界点投影后应回到点击附近（≤半 tile）
            px, py = renderer.world_to_screen(wx, wy, cam_x, cam_y)
            assert math.hypot(px - sx, py - sy) <= TILE_SIZE_PX / 2, (
                f"({sx},{sy}) -> ({wx:.0f},{wy:.0f}) -> ({px},{py})"
            )

    def test_two_pass_inverse_hill_within_one_tile(self, screen: pygame.Surface) -> None:
        """2 级高差 tile：正向（投影+高程）→ 逆变换 roundtrip ≤1 tile（FR-3.1）。"""
        hill = (8, 6)
        renderer = Renderer(screen, elevation=_grid({hill: 2}), projection="isometric")
        cam_x, cam_y = 100.0, 50.0
        wx = hill[0] * TILE_SIZE_PX + TILE_SIZE_PX / 2
        wy = hill[1] * TILE_SIZE_PX + TILE_SIZE_PX / 2
        sx, sy = renderer.world_to_screen(wx, wy, cam_x, cam_y)
        sy -= renderer._elev_offset(hill, wy, cam_y)
        rx, ry = renderer.screen_to_world(sx, sy, cam_x, cam_y)
        assert math.hypot(rx - wx, ry - wy) <= TILE_SIZE_PX

    def test_no_correction_would_drift(self, screen: pygame.Surface) -> None:
        """无高程项的正变换（z=0）与带高程屏点差 > 半 tile（回补必要性量化）。"""
        hill = (8, 6)
        renderer = Renderer(screen, elevation=_grid({hill: 3}), projection="isometric")
        cam_x, cam_y = 100.0, 50.0
        wx = hill[0] * TILE_SIZE_PX + TILE_SIZE_PX / 2
        wy = hill[1] * TILE_SIZE_PX + TILE_SIZE_PX / 2
        sx, sy = renderer.world_to_screen(wx, wy, cam_x, cam_y)
        sy_with = sy - renderer._elev_offset(hill, wy, cam_y)
        _, sy_without = renderer.world_to_screen(wx, wy, cam_x, cam_y)
        assert abs(sy_with - sy_without) > TILE_SIZE_PX / 2  # 3 级 × 16px × scale > 半 tile
