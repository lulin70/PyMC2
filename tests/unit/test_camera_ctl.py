"""W7 镜头自由控制单测（W7_TEST_PLAN §2.1：U1-U8，8+1 例）。

设计（docs/W7_DESIGN_20261203.md D1/D2/D4）：纯逻辑相机——输入显式传参（鼠标
位置/事件/dt），不读全局；硬跟随移除（U1）、边缘四向+斜角（U2/U3）、中键拖拽
（U4）、滚轮三档/到档停（U5/U6）、钳制双投影口径（U7）、top 滚轮 no-op（U8）。
640×480 窗口取滚动余量（1280px 地图 → max_x=640/max_y=800，平坦 iso）。
"""

from __future__ import annotations

from collections.abc import Iterator

import pygame
import pytest

import pymc2.main as main_module
from pymc2.presentation.camera_ctl import ZOOM_ALTITUDES_PX
from pymc2.presentation.projection import ALTITUDE_SCREEN_PX
from pymc2.services.battle_service import create_m2_battle

SCREEN_SIZE = (640, 480)


@pytest.fixture()
def game() -> Iterator[main_module.Game]:
    """dummy 驱动真实战局（640×480 取滚动余量；缺省 isometric）。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    yield main_module.create_game(screen, service=create_m2_battle(), projection="isometric")
    pygame.quit()


def _middle_down(pos: tuple[int, int]) -> pygame.event.Event:
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=2, pos=pos)


def _middle_up(pos: tuple[int, int]) -> pygame.event.Event:
    return pygame.event.Event(pygame.MOUSEBUTTONUP, button=2, pos=pos)


def _wheel(button: int) -> pygame.event.Event:
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=button, pos=(320, 240))


def _place(game: main_module.Game, x: float, y: float) -> None:
    game.camera.x, game.camera.y = x, y


class TestCameraController:
    def test_u1_no_input_camera_still(self, game: main_module.Game) -> None:
        """U1：无输入不动——存在选中机甲也不动（硬跟随移除，FR-1.1）。"""
        game.service.selected_ids = ["px-01"]
        _place(game, 320.0, 400.0)
        main_module.update_camera(game, 0.5, (320, 240))  # 屏幕中心 + 大 dt
        assert (game.camera.x, game.camera.y) == (320.0, 400.0)

    def test_u2_edge_scroll_four_directions(self, game: main_module.Game) -> None:
        """U2：鼠标推四边缘 → 增量方向正确、速率 = 600px/s×dt（FR-1.2）。"""
        for mouse, expect in (
            ((2, 240), (-60.0, 0.0)),
            ((638, 240), (60.0, 0.0)),
            ((320, 2), (0.0, -60.0)),
            ((320, 478), (0.0, 60.0)),
        ):
            _place(game, 320.0, 400.0)
            main_module.update_camera(game, 0.1, mouse)
            assert (game.camera.x, game.camera.y) == (320.0 + expect[0], 400.0 + expect[1]), mouse

    def test_u3_edge_scroll_corner_diagonal(self, game: main_module.Game) -> None:
        """U3：角落带 → dx/dy 同时非零（斜角合成，FR-1.2）。"""
        _place(game, 320.0, 400.0)
        main_module.update_camera(game, 0.1, (2, 2))
        assert game.camera.x == 320.0 - 60.0
        assert game.camera.y == 400.0 - 60.0

    def test_u4_middle_drag_pan(self, game: main_module.Game) -> None:
        """U4：中键拖拽 → cam 位移 = −Δmouse；UP 后停（FR-1.3/D4）。"""
        _place(game, 300.0, 260.0)
        game.camera_ctl.handle_event(game, _middle_down((300, 300)))
        main_module.update_camera(game, 0.0, (350, 320))  # MOTION 以显式 mouse_pos 模拟
        assert (game.camera.x, game.camera.y) == (250.0, 240.0)
        game.camera_ctl.handle_event(game, _middle_up((350, 320)))
        main_module.update_camera(game, 0.0, (400, 400))
        assert (game.camera.x, game.camera.y) == (250.0, 240.0)

    def test_u5_wheel_three_steps(self, game: main_module.Game) -> None:
        """U5：button 4/5 → zoom_index ∈ {0,1,2}；renderer.altitude ∈ {140,300,351.8}。"""
        assert game.camera.zoom_index == 2  # 缺省 = 存量现档（351.8px）
        game.camera_ctl.handle_event(game, _wheel(4))
        assert game.camera.zoom_index == 1
        assert game.renderer.altitude == ZOOM_ALTITUDES_PX[1] == 300.0
        game.camera_ctl.handle_event(game, _wheel(4))
        assert game.camera.zoom_index == 0
        assert game.renderer.altitude == ZOOM_ALTITUDES_PX[0] == 140.0
        game.camera_ctl.handle_event(game, _wheel(5))
        assert game.camera.zoom_index == 1 and game.renderer.altitude == 300.0

    def test_u6_wheel_stops_at_end(self, game: main_module.Game) -> None:
        """U6：ZoomIn 档再滚上 → index/alt 不变（到档停，FR-1.4）。"""
        game.camera_ctl.handle_event(game, _wheel(4))
        game.camera_ctl.handle_event(game, _wheel(4))
        assert game.camera.zoom_index == 0 and game.renderer.altitude == 140.0
        game.camera_ctl.handle_event(game, _wheel(4))
        assert game.camera.zoom_index == 0 and game.renderer.altitude == 140.0

    def test_u7_clamp_iso(self, game: main_module.Game) -> None:
        """U7（isometric）：越界推拉 → 贴 [0, 地形跨度−屏高] 边界（FR-1.6）。"""
        _place(game, 10_000.0, 10_000.0)
        main_module.update_camera(game, 0.1, (320, 240))
        assert game.camera.x == 640.0  # 1280 − 640
        assert game.camera.y == 800.0  # 1280 − 480（平坦 iso 地形跨度）
        _place(game, -50.0, -50.0)
        main_module.update_camera(game, 0.1, (320, 240))
        assert (game.camera.x, game.camera.y) == (0.0, 0.0)

    def test_u7_clamp_top(self) -> None:
        """U7（top）：钳制口径 = 地图跨度（与存量公式逐值等价，FR-1.6）。"""
        pygame.init()
        try:
            screen = pygame.display.set_mode(SCREEN_SIZE)
            game = main_module.create_game(screen, service=create_m2_battle(), projection="top")
            _place(game, 10_000.0, 10_000.0)
            main_module.update_camera(game, 0.1, (320, 240))
            assert (game.camera.x, game.camera.y) == (640.0, 800.0)
        finally:
            pygame.quit()

    def test_u8_top_wheel_noop(self) -> None:
        """U8：top 模式滚轮 → alt/档位/渲染参数不变（FR-4.1 回归钉）。"""
        pygame.init()
        try:
            screen = pygame.display.set_mode(SCREEN_SIZE)
            game = main_module.create_game(screen, service=create_m2_battle(), projection="top")
            game.camera_ctl.handle_event(game, _wheel(4))
            game.camera_ctl.handle_event(game, _wheel(5))
            assert game.camera.zoom_index == 2
            assert game.renderer.altitude == ALTITUDE_SCREEN_PX
        finally:
            pygame.quit()
