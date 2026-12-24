"""波R8 输入打磨钉测（用户实测反馈：多选移动/再点崩溃考证）。

R8-1 已证缺陷：true3d 点击视野越图边 → 世界坐标越界 → 玩家移动目标走出地图
（机甲走出边界永不返回——stress 复现 targets 负坐标实证）→ _issue_context_order
目标 tile 钳制地图内。
考证留痕（未修，观察项）：①「只有一机移动」候选根因 = 点击落点 32px 内残骸
→ RECOVER 单位指令劫持（仅首选中单位动）/ 2 单位 < 散开下限同点堆叠被让路
协商阻塞 / 过热停机拒绝移动（官方语义）；②「再点击崩溃」无头全链 12 轮战斗
连点不复现异常——旧实例日志 exit 0 战败终局（名册全灭窗口关闭）高度吻合。"""

from __future__ import annotations

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import MAP_TILES, TILE_SIZE_PX
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.renderer3d import Renderer3D

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)


@pytest.fixture()
def game_true3d() -> main_module.Game:
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    built = main_module.create_game(screen, projection="true3d")
    main_module.run_frame(built, 1 / 60)
    return built


def _click(game: main_module.Game, pos: tuple[int, int]) -> None:
    main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=1))
    main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONUP, pos=pos, button=1))


class TestMoveTargetMapClamp:
    """R8-1：越图边点击 → 目标钳制地图内（机甲不再走出边界）。"""

    def test_far_edge_click_clamped(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        renderer = game.renderer
        assert isinstance(renderer, Renderer3D)
        game.service.selected_ids = ["px-01"]
        # 东南远角外 2 tile 的屏幕点（视野越图边）
        far = ((MAP_TILES + 2) * TILE_SIZE_PX, (MAP_TILES + 2) * TILE_SIZE_PX)
        sx, sy = renderer.world_to_screen(*far, game.camera.x, game.camera.y)
        _click(game, (sx, sy))
        target = game.service.mechs["px-01"].move_target
        assert target is not None
        assert 0 <= target[0] < MAP_TILES * TILE_SIZE_PX
        assert 0 <= target[1] < MAP_TILES * TILE_SIZE_PX

    def test_negative_click_clamped(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        renderer = game.renderer
        assert isinstance(renderer, Renderer3D)
        game.service.selected_ids = ["px-01"]
        far = (-3 * TILE_SIZE_PX, -3 * TILE_SIZE_PX)
        sx, sy = renderer.world_to_screen(*far, game.camera.x, game.camera.y)
        _click(game, (sx, sy))
        target = game.service.mechs["px-01"].move_target
        assert target is not None
        assert target[0] >= 0 and target[1] >= 0
