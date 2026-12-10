"""T3-5 相机键位补全单测（docs/TRUE3D_DESIGN_20261209.md §5/T3-5）：滚轮/拖拽/预设钉。

源码对照：missiongui.cpp:3412-3419 zoomChoiceIn/Out（×5 档距）、3373-3403 右键
拖拽 rotate/tilt（rotationInc×0.1×|delta|）、Camera.cpp:2419-2426 setCameraView
+ MechCmd2.cpp:1359-1389 View*Zoom/Tilt 缺省 1200wu/35°。"""

from __future__ import annotations

import math

from pymc2.presentation.camera3d import ALTITUDE_MINIMUM, Camera3D
from pymc2.presentation.camera_keys import ROTATION_INCREMENT_DEG, CameraKeys


class TestZoomChoice:
    """滚轮 zoomChoiceIn/Out（missiongui.cpp:3412-3419：ZoomIn ×5 档距直源）。"""

    def _camera(self) -> Camera3D:
        camera = Camera3D((1280, 960))
        camera.target = (640.0, 640.0)
        return camera

    def test_zoom_choice_in_five_times_step(self) -> None:
        """滚轮拉近 = 基础 zoomIn ×5 步长（ZOOM_INC×ff×5×scaleFactor×ZOOM_RATE）。"""
        keys = CameraKeys()
        camera = self._camera()
        before = camera.altitude
        base_step = 10.0 * (16.7 / 15000.0) * camera.scale_factor() * 375.0
        keys.zoom_choice_in(camera, elapsed_ms=16.7)
        assert math.isclose(camera.altitude, before - base_step * 5.0, rel_tol=1e-3)

    def test_zoom_choice_out_five_times_step(self) -> None:
        """滚轮拉远 = 基础 zoomOut ×5 步长（方向相反、量一致）。"""
        keys = CameraKeys()
        camera = self._camera()
        camera.altitude = 200.0
        base_step = 10.0 * (16.7 / 15000.0) * camera.scale_factor() * 375.0
        keys.zoom_choice_out(camera, elapsed_ms=16.7)
        assert math.isclose(camera.altitude, 200.0 + base_step * 5.0, rel_tol=1e-3)

    def test_zoom_choice_in_clamped(self) -> None:
        """滚轮拉近到底钳 AltitudeMinimum（zoomValue clamp 同口径）。"""
        keys = CameraKeys()
        camera = self._camera()
        camera.altitude = ALTITUDE_MINIMUM + 1.0
        for _ in range(5):
            keys.zoom_choice_in(camera, elapsed_ms=16.7)
        assert camera.altitude == ALTITUDE_MINIMUM


class TestCameraDrag:
    """右键拖拽 rotate/tilt（missiongui.cpp:3373-3403 cameraClicked 分支直源）。"""

    def _camera(self) -> Camera3D:
        camera = Camera3D((1280, 960))
        camera.target = (640.0, 640.0)
        return camera

    def test_drag_right_rotates_right(self) -> None:
        """dx>0 → rotateRight（yaw −）；量 = rotationInc×0.1×|dx|。"""
        keys = CameraKeys()
        camera = self._camera()
        consumed = keys.handle_camera_drag(camera, mouse_dx=40, mouse_dy=0)
        assert consumed is True
        expected = ROTATION_INCREMENT_DEG * 0.1 * 40.0  # 45°
        assert math.isclose(camera.yaw_deg, -expected, rel_tol=1e-6)

    def test_drag_left_rotates_left(self) -> None:
        """dx<0 → rotateLeft（yaw +，同量）。"""
        keys = CameraKeys()
        camera = self._camera()
        keys.handle_camera_drag(camera, mouse_dx=-20, mouse_dy=0)
        assert math.isclose(camera.yaw_deg, ROTATION_INCREMENT_DEG * 0.1 * 20.0, rel_tol=1e-6)

    def test_drag_down_tilts_down(self) -> None:
        """dy>0（鼠标下拉）→ tiltDown 俯视增强（pitch +）。"""
        keys = CameraKeys()
        camera = self._camera()
        camera.pitch_deg = 30.0
        keys.handle_camera_drag(camera, mouse_dx=0, mouse_dy=10)
        assert math.isclose(camera.pitch_deg, 30.0 + ROTATION_INCREMENT_DEG * 0.1 * 10.0, rel_tol=1e-6)

    def test_drag_up_tilts_up(self) -> None:
        """dy<0（鼠标上拉）→ tiltUp 抬视点（pitch −）。"""
        keys = CameraKeys()
        camera = self._camera()
        camera.pitch_deg = 30.0
        keys.handle_camera_drag(camera, mouse_dx=0, mouse_dy=-8)
        assert math.isclose(camera.pitch_deg, 30.0 - ROTATION_INCREMENT_DEG * 0.1 * 8.0, rel_tol=1e-6)

    def test_drag_zero_displacement_not_consumed(self) -> None:
        """零位移不消费（返回 False，姿态零变化——调用方跳过重绘语义）。"""
        keys = CameraKeys()
        camera = self._camera()
        assert keys.handle_camera_drag(camera, mouse_dx=0, mouse_dy=0) is False
        assert camera.yaw_deg == 0.0 and camera.pitch_deg == 30.0

    def test_drag_combined_dx_dy(self) -> None:
        """dx/dy 同帧合并（源码 actualRot/actualTilt 独立累加，互不干扰）。"""
        keys = CameraKeys()
        camera = self._camera()
        keys.handle_camera_drag(camera, mouse_dx=10, mouse_dy=-5)
        assert math.isclose(camera.yaw_deg, -ROTATION_INCREMENT_DEG * 0.1 * 10.0, rel_tol=1e-6)
        assert math.isclose(camera.pitch_deg, 30.0 - ROTATION_INCREMENT_DEG * 0.1 * 5.0, rel_tol=1e-6)


class TestCameraViewPreset:
    """视图预设 F2-F5（Camera::setCameraView = zoomValue+tiltValue 直设；缺省槽
    1200wu→300px / 35°，MechCmd2.cpp:1359-1389）。"""

    def _camera(self) -> Camera3D:
        return Camera3D((1280, 960))

    def test_preset_default_slot(self) -> None:
        """缺省槽位 (300px, 35°) 直设（alt/pitch 语义等价 zoomValue/tiltValue）。"""
        keys = CameraKeys()
        camera = self._camera()
        camera.altitude = 200.0
        camera.pitch_deg = 45.0
        keys.camera_view_preset(camera, 0)
        assert math.isclose(camera.altitude, 300.0, rel_tol=1e-6)
        assert math.isclose(camera.pitch_deg, 35.0, rel_tol=1e-6)

    def test_preset_pitch_clamped(self) -> None:
        """pitch 钳 MIN..MAX_PERSPECTIVE（tiltValue clamp 同口径）。"""
        keys = CameraKeys()
        camera = self._camera()
        keys.camera_view_preset(camera, 2, saved=(280.0, 95.0))
        assert math.isclose(camera.pitch_deg, 88.0, rel_tol=1e-6)
        keys.camera_view_preset(camera, 3, saved=(280.0, 5.0))
        assert math.isclose(camera.pitch_deg, 10.0, rel_tol=1e-6)

    def test_preset_altitude_clamped(self) -> None:
        """alt 钳 [AltitudeMinimum, testMax]（zoomValue clamp 同口径）。"""
        keys = CameraKeys()
        camera = self._camera()
        keys.camera_view_preset(camera, 1, saved=(50.0, 35.0))
        assert camera.altitude == ALTITUDE_MINIMUM
