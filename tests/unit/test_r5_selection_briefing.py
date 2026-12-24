"""波R5 选择框修复+简报防误触回归钉测（用户实机反馈三连）。

① true3d 选择框三层错位修复：拖框绘制（世界→屏幕投影）、框选判定（屏幕空间
「所见即所选」MC2 语义）、点击阈值（屏幕 px——世界拖距随缩放失真）；
② 简报防误触：打开首 24 帧确认零消费（载入屏任意键跳过连按误触直接开战）。"""

from __future__ import annotations

from types import SimpleNamespace

import pygame
import pytest

import pymc2.main as main_module
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.renderer3d import Renderer3D

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)


@pytest.fixture()
def game_true3d() -> main_module.Game:
    pygame.init()
    try:
        screen = pygame.display.set_mode(SCREEN_SIZE)
        built = main_module.create_game(screen, projection="true3d")
        assert isinstance(built.renderer, Renderer3D)
        main_module.run_frame(built, 1 / 60)  # 首帧渲染（相机对准编队）
        return built
    finally:
        pass


def _down(game: main_module.Game, pos: tuple[int, int], button: int = 1) -> None:
    main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=button))


def _motion(game: main_module.Game, pos: tuple[int, int]) -> None:
    main_module.handle_event(game, pygame.event.Event(pygame.MOUSEMOTION, pos=pos))


def _up(game: main_module.Game, pos: tuple[int, int], button: int = 1) -> None:
    main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONUP, pos=pos, button=button))


class TestTrue3dScreenSpaceSelection:
    """true3d 框选 = 屏幕空间所见即所选（R5 三层修复）。"""

    def test_box_select_covers_screen_projections(self, game_true3d: main_module.Game) -> None:
        """框住两台玩家机甲的屏幕投影 → 双选（旧世界 AABB 在旋转相机下会漏选）。"""
        renderer = game_true3d.renderer
        assert isinstance(renderer, Renderer3D)
        u1 = game_true3d.service.mechs["px-01"]
        u2 = game_true3d.service.mechs["px-02"]
        sx1, sy1 = renderer.world_to_screen(u1.x, u1.y, game_true3d.camera.x, game_true3d.camera.y)
        sx2, sy2 = renderer.world_to_screen(u2.x, u2.y, game_true3d.camera.x, game_true3d.camera.y)
        x0, y0 = min(sx1, sx2) - 20, min(sy1, sy2) - 20
        x1, y1 = max(sx1, sx2) + 20, max(sy1, sy2) + 20
        _down(game_true3d, (x0, y0))
        _motion(game_true3d, (x1, y1))
        _up(game_true3d, (x1, y1))
        assert game_true3d.service.selected_ids == ["px-01", "px-02"]

    def test_screen_threshold_small_drag_click_selects_single(self, game_true3d: main_module.Game) -> None:
        """屏幕 3px 拖距 = 单击单选（世界拖距阈值在远焦下会误判为框选）。"""
        renderer = game_true3d.renderer
        assert isinstance(renderer, Renderer3D)
        u1 = game_true3d.service.mechs["px-01"]
        sx, sy = renderer.world_to_screen(u1.x, u1.y, game_true3d.camera.x, game_true3d.camera.y)
        _down(game_true3d, (sx, sy))
        _motion(game_true3d, (sx + 3, sy))
        _up(game_true3d, (sx + 3, sy))
        assert game_true3d.service.selected_ids == ["px-01"]

    def test_drag_rect_projection_draw_smoke(self, game_true3d: main_module.Game) -> None:
        """拖框世界坐标 → 投影绘制 smoke（修复前把世界坐标当屏幕像素错位）。"""
        renderer = game_true3d.renderer
        assert isinstance(renderer, Renderer3D)
        renderer.render(
            game_true3d.service,
            game_true3d.camera.x,
            game_true3d.camera.y,
            drag_rect=(0.0, 0.0, 400.0, 400.0),
        )


class TestLeftClickGroundMove:
    """R6 Mac 单指全流程：选中时左键点地面 = 移动指令（_handle_right_click 同路由）。"""

    def test_selected_click_ground_issues_move(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        renderer = game.renderer
        assert isinstance(renderer, Renderer3D)
        game.service.selected_ids = ["px-01"]
        u2 = game.service.mechs["px-02"]
        # 点「既无单位也无对象」的地面：px-02 西侧 3 tile（选中外空地）
        target_world = (u2.x - 96.0, u2.y)
        sx, sy = renderer.world_to_screen(*target_world, game.camera.x, game.camera.y)
        _down(game, (sx, sy))
        _up(game, (sx, sy))
        assert game.service.mechs["px-01"].move_target == target_world

    def test_click_own_unit_selects_not_moves(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        renderer = game.renderer
        assert isinstance(renderer, Renderer3D)
        game.service.selected_ids = ["px-01"]
        u2 = game.service.mechs["px-02"]
        sx, sy = renderer.world_to_screen(u2.x, u2.y, game.camera.x, game.camera.y)
        _down(game, (sx, sy))
        _up(game, (sx, sy))
        assert game.service.selected_ids == ["px-02"]  # 单选替换
        assert game.service.mechs["px-01"].move_target is None  # 零指令

    def test_no_selection_click_ground_deselect_noop(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        renderer = game.renderer
        assert isinstance(renderer, Renderer3D)
        u1 = game.service.mechs["px-01"]
        game.service.selected_ids = []
        target_world = (u1.x + 128.0, u1.y)
        sx, sy = renderer.world_to_screen(*target_world, game.camera.x, game.camera.y)
        _down(game, (sx, sy))
        _up(game, (sx, sy))
        assert game.service.selected_ids == []  # 无选中 = 存量 select_at 空点口径
        assert game.dispatcher.order_log == [] or all(o.origin.value != "player" for o in game.dispatcher.order_log)

    def test_attack_mode_left_click_confirms(self, game_true3d: main_module.Game) -> None:
        """空袭/攻击模式下左键 = 模式确认（与右键执行同语义）。"""
        game = game_true3d
        renderer = game.renderer
        assert isinstance(renderer, Renderer3D)
        game.service.selected_ids = ["px-01"]
        enemy = next(m for m in game.service.mechs.values() if m.faction.value == "enemy")
        game.airstrike_mode = True
        sx, sy = renderer.world_to_screen(enemy.x, enemy.y, game.camera.x, game.camera.y)
        _down(game, (sx, sy))
        _up(game, (sx, sy))
        assert game.airstrike_mode is False  # 一次消费
        assert len(game.service.systems.strikes) == 1


class TestBriefingMisconfirmGuard:
    """简报防误触：首 24 帧确认零消费（R5）。"""

    def test_confirm_ignored_in_first_frames(self, game_true3d: main_module.Game) -> None:
        game = game_true3d
        mission = SimpleNamespace(mission_id="m1", title="测试任务")
        main_module._open_briefing(game, mission, None, None)
        assert game.screen_state == "briefing"
        main_module.handle_event(game, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
        assert game.screen_state == "briefing"  # 首 24 帧零消费
        for _ in range(30):
            main_module.run_frame(game, 1 / 60)
        main_module.handle_event(game, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))
        assert game.screen_state == "battle"  # 冷却后确认生效
