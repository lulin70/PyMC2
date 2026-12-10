"""T3-4 相机键位单测（docs/TRUE3D_DESIGN_20261209.md §5/T3-4）：MC2 键位语义复刻钉。

源码对照：missiongui.cpp:228-239 commands 表 + missionscrn.fit [CameraData] +
Camera.cpp move*/ZoomIn/scaleFactor（逐项行号见 camera_keys.py 模块头）。"""

from __future__ import annotations

import math

import pygame

from pymc2.presentation.camera3d import ALTITUDE_MINIMUM, Camera3D
from pymc2.presentation.camera_keys import (
    ROTATION_DEG_PER_SEC,
    CameraKeys,
)


class TestCameraKeys:
    """键位语义钉（frame_factor 校准 16.7ms → 0.00111——camera_keys 模块头留痕）。"""

    def _camera(self) -> Camera3D:
        camera = Camera3D((1280, 960))
        camera.target = (640.0, 640.0)
        return camera

    def test_scroll_arrow_key_pans_target(self) -> None:
        """方向键（无 SHIFT）→ 相机 target 平移（scrollUp 语义）；yaw 0 → 北向平移。"""
        keys = CameraKeys()
        camera = self._camera()
        consumed = keys.handle_key(camera, pygame.K_UP, shift=False, elapsed_ms=16.7)
        assert consumed is True
        factor = camera.scale_factor()
        expected = 1250.0 / factor * (16.7 / 15000.0)
        assert math.isclose(camera.target[1], 640.0 - expected, rel_tol=1e-3)
        assert math.isclose(camera.target[0], 640.0, rel_tol=1e-6)  # 纯纵向

    def test_scroll_yaw_rotated_direction(self) -> None:
        """scroll 方向随 yaw 旋转（Camera.cpp:2814 OppRotate(0,−1,0) 直源）。"""
        keys = CameraKeys()
        camera = self._camera()
        camera.yaw_deg = 90.0  # 面东
        keys.handle_key(camera, pygame.K_UP, shift=False, elapsed_ms=16.7)
        dx, dy = camera.target[0] - 640.0, camera.target[1] - 640.0
        assert dx < -1.0 and abs(dy) < 0.5  # yaw 90 → 屏幕上方向 = 世界 −x（东→屏上翻转）

    def test_rotate_accumulates_to_step(self) -> None:
        """SHIFT+← 累进旋转（realRotation += degPerSecRot×frameFactor；达 11.25° 步进
        + 清零——missiongui.cpp:2579-2601 同式）。"""
        keys = CameraKeys()
        camera = self._camera()
        per_frame = ROTATION_DEG_PER_SEC * (16.7 / 15000.0)  # ≈6.68°/帧
        keys.handle_key(camera, pygame.K_LEFT, shift=True, elapsed_ms=16.7)
        assert camera.yaw_deg == 0.0  # 首帧 acc 6.68 < 11.25 → 未步进
        assert math.isclose(keys.real_rotation, per_frame, rel_tol=1e-3)
        keys.handle_key(camera, pygame.K_LEFT, shift=True, elapsed_ms=16.7)
        assert math.isclose(camera.yaw_deg, 11.25)  # 第二帧 acc 13.36 ≥ 11.25 → 步进
        assert keys.real_rotation == 0.0  # 清零（源码 realRotation = 0 语义）

    def test_tilt_up_key_pitch_increases(self) -> None:
        """SHIFT+↑ → pitch 增加（GUI tiltUp 名反转 → eye->tiltDown 实证——
        missiongui.cpp:2603-2608）。"""
        keys = CameraKeys()
        camera = self._camera()
        before = camera.pitch_deg
        consumed = keys.handle_key(camera, pygame.K_UP, shift=True, elapsed_ms=16.7)
        assert consumed is True
        assert camera.pitch_deg > before  # 俯视增强（反向语义钉）

    def test_tilt_down_key_pitch_decreases(self) -> None:
        """SHIFT+↓ → pitch 减（eye->tiltUp 反向语义，missiongui.cpp:2610-2617）。"""
        keys = CameraKeys()
        camera = self._camera()
        camera.pitch_deg = 45.0
        keys.handle_key(camera, pygame.K_DOWN, shift=True, elapsed_ms=16.7)
        assert camera.pitch_deg < 45.0

    def test_zoom_keys_linear_altitude(self) -> None:
        """+/− 键 → altitude 线性步进（ZoomIn/Out zoomInc×frameFactor×scaleFactor，
        missiongui.cpp:2554-2565）。"""
        keys = CameraKeys()
        camera = self._camera()
        before = camera.altitude
        expected = 10.0 * (16.7 / 15000.0) * camera.scale_factor() * 375.0
        keys.zoom_in(camera, elapsed_ms=16.7)
        assert math.isclose(camera.altitude, before - expected, rel_tol=1e-3)
        keys.zoom_out(camera, elapsed_ms=16.7)
        assert math.isclose(camera.altitude, before, rel_tol=1e-3)

    def test_zoom_in_clamped_at_minimum(self) -> None:
        """zoom 钳 AltitudeMinimum（Camera.cpp:2466-2467；拉到底不再降）。"""
        keys = CameraKeys()
        camera = self._camera()
        camera.altitude = ALTITUDE_MINIMUM + 1.0
        for _ in range(10):
            keys.zoom_in(camera, elapsed_ms=16.7)
        assert camera.altitude == ALTITUDE_MINIMUM

    def test_scale_factor_source_formula(self) -> None:
        """scaleFactor = 1 − (alt−Min)/testMax（Camera.cpp:2447 同式数值钉）。"""
        camera = self._camera()
        angle_percent = (30.0 - 10.0) / (88.0 - 10.0)
        test_max = 375.0 + (400.0 - 375.0) * angle_percent
        assert math.isclose(camera.scale_factor(), 1.0 - (300.0 - 140.0) / test_max, rel_tol=1e-6)

    def test_unbound_key_not_consumed(self) -> None:
        """非相机键不消费（返回 False → 调用方走 2D 移动语义，恒等回归）。"""
        keys = CameraKeys()
        camera = self._camera()
        assert keys.handle_key(camera, pygame.K_w, shift=False) is False
        assert keys.handle_key(camera, pygame.K_UP, shift=False, elapsed_ms=16.7) is True
        assert keys.handle_key(camera, pygame.K_q, shift=True) is False

    def test_move_left_perspective_branch_direction(self) -> None:
        """moveLeft 透视分支 direction=(1,0)（Camera.cpp:2753 与正交分支相反实证）。"""
        camera = self._camera()
        camera.yaw_deg = 0.0
        camera.move_left(10.0)
        assert math.isclose(camera.target[0] - 640.0, 10.0, rel_tol=1e-6)  # +x（东）
