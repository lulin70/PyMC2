"""波R4 Mac 人体工学相机操作回归钉测（用户实机反馈：Mac 无右键——触控板操作
须符合人体工学）。

旅程钉：①OPTION+左键拖拽 = 相机旋转（Mac Option 单指拖）；②右键拖拽 = 旋转
（接 T3-5 起从未接线的 handle_camera_drag——缺陷修复留痕）；③右键未拖 = 上下文
指令（拖拽/点击阈值分派——missiongui cameraClicked 同构）；④触控板双指滚动
（MOUSEWHEEL——macOS 不合成 button 4/5）= true3d 相机档距 / top·iso 三档缩放。"""

from __future__ import annotations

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
        built.service.selected_ids = ["px-01"]
        return built
    finally:
        pass


def _down(game: main_module.Game, pos: tuple[int, int], button: int, mod: int = 0) -> None:
    main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=button, mod=mod))


def _motion(game: main_module.Game, pos: tuple[int, int], buttons: tuple[int, ...] = (0, 0, 0)) -> None:
    main_module.handle_event(game, pygame.event.Event(pygame.MOUSEMOTION, pos=pos, buttons=buttons))


def _up(game: main_module.Game, pos: tuple[int, int], button: int) -> None:
    main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONUP, pos=pos, button=button))


def _wheel(game: main_module.Game, y: int) -> None:
    main_module.handle_event(game, pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=y))


class TestOptionDragRotate:
    """OPTION+左键拖拽 = 相机旋转（Mac 触控板友好主手势；UP 不派框选）。"""

    def test_option_drag_changes_yaw(self, game_true3d: main_module.Game) -> None:
        yaw0 = game_true3d.renderer._camera.yaw_deg  # type: ignore[union-attr]
        _down(game_true3d, (640, 360), 1, mod=pygame.KMOD_ALT)
        _motion(game_true3d, (740, 360))
        _motion(game_true3d, (820, 360))
        _up(game_true3d, (820, 360), 1)
        assert game_true3d.renderer._camera.yaw_deg != yaw0  # type: ignore[union-attr]

    def test_option_up_skips_selection(self, game_true3d: main_module.Game) -> None:
        _down(game_true3d, (640, 360), 1, mod=pygame.KMOD_ALT)
        _up(game_true3d, (700, 400), 1)
        assert game_true3d.drag_start is None  # 框选零扰动
        assert game_true3d.camera_drag_mode is None

    def test_plain_left_drag_still_selects(self, game_true3d: main_module.Game) -> None:
        """无 OPTION 左键拖拽 = 存量框选（回归红线）。"""
        _down(game_true3d, (100, 100), 1)
        _motion(game_true3d, (300, 300))
        assert game_true3d.drag_start is not None
        _up(game_true3d, (300, 300), 1)


class TestRightDragRotate:
    """右键拖拽 = 相机旋转（handle_camera_drag 接线修复）；未拖 = 上下文指令。"""

    def test_right_drag_changes_yaw(self, game_true3d: main_module.Game) -> None:
        yaw0 = game_true3d.renderer._camera.yaw_deg  # type: ignore[union-attr]
        _down(game_true3d, (640, 360), 3)
        _motion(game_true3d, (720, 360), buttons=(0, 0, 1))
        _up(game_true3d, (720, 360), 3)
        assert game_true3d.renderer._camera.yaw_deg != yaw0  # type: ignore[union-attr]

    def test_right_click_without_drag_dispatches_order(self, game_true3d: main_module.Game) -> None:
        yaw0 = game_true3d.renderer._camera.yaw_deg  # type: ignore[union-attr]
        orders0 = len(game_true3d.dispatcher.order_log)
        _down(game_true3d, (400, 336), 3)
        _up(game_true3d, (400, 336), 3)
        assert len(game_true3d.dispatcher.order_log) > orders0  # 指令派发
        assert game_true3d.renderer._camera.yaw_deg == yaw0  # type: ignore[union-attr]
        assert game_true3d.right_down_pos is None  # 状态收口

    def test_right_drag_threshold_suppresses_order(self, game_true3d: main_module.Game) -> None:
        """拖拽路径不派指令（阈值 4px——双指点按抖动零扰动口径）。"""
        orders0 = len(game_true3d.dispatcher.order_log)
        _down(game_true3d, (640, 360), 3)
        _motion(game_true3d, (660, 360), buttons=(0, 0, 1))
        _up(game_true3d, (660, 360), 3)
        assert len(game_true3d.dispatcher.order_log) == orders0


class TestTrackpadWheelZoom:
    """MOUSEWHEEL = 缩放（macOS 触控板双指滚动——button 4/5 不合成缺陷修复）。"""

    def test_true3d_wheel_zooms(self, game_true3d: main_module.Game) -> None:
        alt0 = game_true3d.renderer._camera.altitude  # type: ignore[union-attr]
        _wheel(game_true3d, -1)  # 下拉 = 拉远
        alt_out = game_true3d.renderer._camera.altitude  # type: ignore[union-attr]
        assert alt_out > alt0
        _wheel(game_true3d, 1)  # 上推 = 拉近（方向单调断言——zoom 量纲随
        # scaleFactor 非对称往返，missiongui ZoomIn/Out 源码同式留痕）
        assert game_true3d.renderer._camera.altitude < alt_out  # type: ignore[union-attr]

    def test_isometric_wheel_three_step(self) -> None:
        pygame.init()
        try:
            screen = pygame.display.set_mode(SCREEN_SIZE)
            game = main_module.create_game(screen, projection="isometric")
            assert game.camera.zoom_index == 2
            _wheel(game, 1)
            assert game.camera.zoom_index == 1  # ZoomIn 一档
            _wheel(game, 1)
            _wheel(game, 1)
            assert game.camera.zoom_index == 0  # 到档停
            _wheel(game, 1)
            assert game.camera.zoom_index == 0  # 越档 no-op
            _wheel(game, -1)
            assert game.camera.zoom_index == 1
        finally:
            pygame.quit()

    def test_top_wheel_noop(self) -> None:
        pygame.init()
        try:
            screen = pygame.display.set_mode(SCREEN_SIZE)
            game = main_module.create_game(screen, projection="top")
            _wheel(game, 1)
            _wheel(game, -1)
            assert game.camera.zoom_index == 2  # FR-4.1 回归钉不变
        finally:
            pygame.quit()
