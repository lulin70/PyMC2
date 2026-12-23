"""W3 斜投影 main 接线单测：CLI 参数 / create_game 注入 / 拾取委托 / 相机钳制。

设计（docs/W3_DESIGN_20261128.md §5）：top 缺省且钳制恒等存量；isometric 分支仅
拾取入口与相机 y 上界两处。
"""

from __future__ import annotations

import pygame
import pytest

from pymc2.domain.elevation import ElevationGrid
from pymc2.domain.entities.mech import MAP_SIZE_PX, MAP_TILES, TILE_SIZE_PX, Faction, Mech
from pymc2.main import _world_pos, create_game, parse_args, update_camera
from pymc2.services.battle_service import BattleService

SCREEN_SIZE = (1280, 720)


def _grid(elev: dict[tuple[int, int], int]) -> ElevationGrid:
    rows = [[0] * MAP_TILES for _ in range(MAP_TILES)]
    for (x, y), value in elev.items():
        rows[y][x] = value
    return ElevationGrid(rows)


def _mech_at(tile: tuple[int, int], mech_id: str = "px-01") -> Mech:
    return Mech(
        mech_id,
        Faction.PLAYER,
        tile[0] * TILE_SIZE_PX + TILE_SIZE_PX / 2,
        tile[1] * TILE_SIZE_PX + TILE_SIZE_PX / 2,
    )


@pytest.fixture()
def screen() -> pygame.Surface:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


def _game(screen: pygame.Surface, projection: str, elevation: ElevationGrid | None = None):
    service = BattleService(elevation=elevation) if elevation is not None else BattleService()
    mech = _mech_at((10, 10))
    service.add_mech(mech)
    service.selected_ids = [mech.id]
    return create_game(screen, service=service, projection=projection)


class TestCli:
    def test_default_true3d(self) -> None:
        """缺省 projection="true3d"（R3：MC2 官方战斗即真 3D Direct3D 管线——
        MCLib/mech3d.cpp 实证；用户实机反馈「顶部视角不是 MC2 后方俯视」回归钉）。
        top/isometric 保留为显式选项。"""
        assert parse_args([]).projection == "true3d"

    def test_top_flag_still_available(self) -> None:
        """--projection top 显式可选（存量逐字节口径保留）。"""
        assert parse_args(["--projection", "top"]).projection == "top"

    def test_isometric_flag(self) -> None:
        """--projection isometric 生效。"""
        assert parse_args(["--projection", "isometric"]).projection == "isometric"

    def test_create_game_injects_renderer(self, screen: pygame.Surface) -> None:
        """create_game projection 透传 Renderer（e2e 注入路径）。"""
        game = _game(screen, "isometric")
        assert game.renderer.is_isometric
        game_top = _game(screen, "top")
        assert not game_top.renderer.is_isometric


class TestWorldPos:
    def test_top_identity(self, screen: pygame.Surface) -> None:
        """top 拾取恒等存量公式（screen + camera）。"""
        game = _game(screen, "top")
        game.camera.x, game.camera.y = 100.0, 50.0
        assert _world_pos(game, (33, 77)) == (133.0, 127.0)

    def test_iso_two_pass(self, screen: pygame.Surface) -> None:
        """isometric 拾取经 Renderer 两段式（与 renderer.screen_to_world 输出一致）。"""
        game = _game(screen, "isometric")
        game.camera.x, game.camera.y = 100.0, 50.0
        assert _world_pos(game, (33, 77)) == game.renderer.screen_to_world(33, 77, 100.0, 50.0)


class TestTrue3dCameraCenteringR3:
    def test_true3d_camera_centers_player_lance(self, screen: pygame.Surface) -> None:
        """R3 回归钉：true3d 开局相机对准玩家编队质心（MC2 任务开始镜头落在
        机降点）。top/isometric 保持 (0,0) 存量口径不动。"""
        service = BattleService()
        a = _mech_at((10, 10), "px-01")
        b = _mech_at((12, 10), "px-02")
        service.add_mech(a)
        service.add_mech(b)
        service.add_mech(Mech("ex-01", Faction.ENEMY, 592.0, 336.0))
        game = create_game(screen, service=service, projection="true3d")
        assert game.camera.x == (a.x + b.x) / 2 - SCREEN_SIZE[0] / 2
        assert game.camera.y == a.y - SCREEN_SIZE[1] / 2

    def test_top_camera_keeps_origin(self, screen: pygame.Surface) -> None:
        """top 开局相机仍 (0,0)（存量渲染逐字节回归红线）。"""
        service = BattleService()
        service.add_mech(_mech_at((10, 10), "px-01"))
        game = create_game(screen, service=service, projection="top")
        assert (game.camera.x, game.camera.y) == (0.0, 0.0)


class TestCameraClamp:
    def test_top_clamp_unchanged(self, screen: pygame.Surface) -> None:
        """top 相机钳制与存量公式逐值相等（FR-4.2 组成部分）。"""
        game = _game(screen, "top")
        update_camera(game)
        mech = game.service.selected
        assert mech is not None
        assert game.camera.x == max(0.0, min(mech.x - SCREEN_SIZE[0] / 2, MAP_SIZE_PX - SCREEN_SIZE[0]))
        assert game.camera.y == max(0.0, min(mech.y - SCREEN_SIZE[1] / 2, MAP_SIZE_PX - SCREEN_SIZE[1]))

    def test_iso_clamp_uses_terrain_screen_height(self, screen: pygame.Surface) -> None:
        """isometric 相机 y 上界 = terrain_screen_height − 屏高。

        W5R 功能演进留痕：行带透视不再整面压缩，iso 钳制跨度 = 底图全跨度
        （与 top 同式；原「缩放跨度严格小于 top」断言随整面 smoothscale 移除一并
        退役——W5R_TEST_PLAN §6 语义修订）。"""
        hills = _grid({(5, 5): 2})
        game = _game(screen, "isometric", hills)
        update_camera(game)
        max_y = game.renderer.terrain_screen_height() - SCREEN_SIZE[1]
        assert game.camera.y <= max(0.0, max_y)
        # W5R：iso 跨度 = 底图全跨度（含 terrace 预留），与 top 同式
        assert game.renderer.terrain_screen_height() == (
            game.renderer._terrain.get_height() + game.renderer._terrain_y_offset
        )
