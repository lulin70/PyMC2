"""真 3D 相机键位（T3-4，docs/TRUE3D_DESIGN_20261209.md §5/T3-4）——MC2 键位语义复刻。

源码对照（Code/missiongui.cpp:197-307 commands 表 + Data/Art/missionscrn.fit
[CameraData] 逐行实证，2026-12-10）：

- 方向键（无修饰，``KEY_* | 0x100``）→ scrollUp/Down/Left/Right → eye->moveUp/...
  （missiongui.cpp:2525-2553；scrollFactor = scrollInc / scaleFactor × frameFactor）；
- SHIFT+←/→（``KEY_LEFT | SHIFT | 0x100``）→ rotateLeft/Right：realRotation 累进
  degPerSecRot×frameFactor，达 rotationInc（11.25° = 360/32，MC2 相机 32 桶）
  步进 eye->rotateLeft(rotationInc)（missiongui.cpp:2579-2601）；
- SHIFT+↑/↓ → GUI tiltUp()/tiltDown()——**源码名字反转**：tiltUp() 调
  ``eye->tiltDown(scrollFactor × frameFactor × 30)``（missiongui.cpp:2603-2616，
  按"抬视点"键实际俯视增强）；T3-1 review 留痕口径的输入集成在本模块对齐；
- +/=/-/_（KEY_ADD/KEY_EQUALS/KEY_MINUS/KEY_SUBTRACT）→ zoomIn/zoomOut：
  eye->ZoomIn(zoomInc × frameFactor × scaleFactor)（missiongui.cpp:2554-2565，
  ZoomIn: alt -= amount×1500wu，Camera.cpp:2464）；
- 滚轮 zoomChoiceIn/Out（×5）与右键拖拽 rotate/tilt（rotationInc×0.1×|delta|）
  首版不做（键盘口径先行，T3-5 视情况补）。

**量纲校准留痕**：源码 frameLength 传秒（0.0167s/帧 @60fps）而 BaseFrameLength=15.0
（missionscrn.fit:14）——frameFactor = frameLength_s/15 ≈ 0.0011 才能给出原版合理
速率（旋转 ~6.7°/帧、scroll ~2.3px/帧、zoom ~150px/s 满量程 ~2s）；frameLength 传
ms（factor≈1.1）则 scroll 一步 2313px/帧（3.6 屏）——非原版观感。故本模块
frame_factor = elapsed_ms / 15000（等效 elapsed_s / 15.0）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pygame

from pymc2.presentation.camera3d import WU_TO_PX, Camera3D

# ---- missionscrn.fit [CameraData] 直源（Data/Art/missionscrn.fit:3-14）----
ROTATION_DEG_PER_SEC = 6000.0  # f RotationDegPerSec（realRotation 累进速率，:4）
ROTATION_INCREMENT_DEG = 11.25  # f RotationIncrement（360/32 = MC2 相机 32 桶，:5）
ZOOM_INCREMENT = 10.0  # f ZoomIncrement（:6）
SCROLL_INCREMENT_WU = 5000.0  # f ScrollIncrement（:8）
BASE_FRAME_LENGTH_S = 15.0  # f BaseFrameLength（:14；frameLength 秒 / 15 校准——见模块头）
FRAME_FACTOR_DENOMINATOR_MS = BASE_FRAME_LENGTH_S * 1000.0  # 15000ms
# tilt 步幅系数（missiongui.cpp:2607/2614 硬编码 30.0f 直源）
TILT_RATE = 30.0

_SCROLL_STEP_PX = SCROLL_INCREMENT_WU * WU_TO_PX

# 方向键/SHIFT 组 → 源码动作语义（missiongui.cpp:228-239 commands 表直源）
_SCROLL_KEYS = {
    pygame.K_UP: "up",  # KEY_UP|0x100 → scrollUp
    pygame.K_DOWN: "down",  # KEY_DOWN|0x100 → scrollDown
    pygame.K_LEFT: "left",  # KEY_LEFT|0x100 → scrollLeft
    pygame.K_RIGHT: "right",  # KEY_RIGHT|0x100 → scrollRight
}
_ZOOM_IN_KEYS = frozenset({pygame.K_KP_PLUS, pygame.K_EQUALS})  # KEY_ADD/KEY_EQUALS
_ZOOM_OUT_KEYS = frozenset({pygame.K_KP_MINUS, pygame.K_MINUS})  # KEY_SUBTRACT/KEY_MINUS


@dataclass
class CameraKeys:
    """MC2 相机键位处理器（纯逻辑：事件传参、无全局读取——camera_ctl.py 先例）。

    realRotation 累进器为源码语义（missiongui.cpp:2582-2587）：按住键每帧累加
    degPerSecRot×frameFactor，累计达 rotationInc 才步进一次 rotationInc 角度。"""

    real_rotation: float = field(default=0.0)

    def _frame_factor(self, elapsed_ms: float) -> float:
        """frameLength / baseFrameLength（校准口径：elapsed_ms/15000——模块头留痕）。"""
        if elapsed_ms <= 0.0:
            return 1.0 / FRAME_FACTOR_DENOMINATOR_MS
        return elapsed_ms / FRAME_FACTOR_DENOMINATOR_MS

    def _scroll_factor(self, camera: Camera3D, frame_factor: float) -> float:
        """scrollInc / scaleFactor × frameFactor（missiongui.cpp:2528 同式；px 换算）。"""
        return _SCROLL_STEP_PX / camera.scale_factor() * frame_factor

    def handle_key(self, camera: Camera3D, key: int, shift: bool, elapsed_ms: float = 16.7) -> bool:
        """键位 → 相机动作（pygame 常量直源映射）。返回 True = 本键被相机消费
        （调用方据此跳过 2D 移动语义）。"""
        frame_factor = self._frame_factor(elapsed_ms)
        direction = _SCROLL_KEYS.get(key)
        if direction is not None and not shift:
            if direction == "up":
                camera.move_up(self._scroll_factor(camera, frame_factor))
            elif direction == "down":
                camera.move_down(self._scroll_factor(camera, frame_factor))
            elif direction == "left":
                camera.move_left(self._scroll_factor(camera, frame_factor))
            else:
                camera.move_right(self._scroll_factor(camera, frame_factor))
            return True
        if shift and key in (pygame.K_LEFT, pygame.K_RIGHT):  # :236-237 rotateLeft/Right
            self._rotate(camera, 1.0 if key == pygame.K_LEFT else -1.0, frame_factor)
            return True
        if shift and key in (pygame.K_UP, pygame.K_DOWN):  # :238-239 tiltUp/tiltDown（反转）
            scroll = self._scroll_factor(camera, frame_factor)
            camera.tilt(scroll * TILT_RATE if key == pygame.K_UP else -scroll * TILT_RATE)
            return True
        if not shift and key in _ZOOM_IN_KEYS:  # :234-235/304 zoomIn
            self.zoom_in(camera, elapsed_ms)
            return True
        if not shift and key in _ZOOM_OUT_KEYS:  # :232-233 zoomOut
            self.zoom_out(camera, elapsed_ms)
            return True
        return False

    def _rotate(self, camera: Camera3D, direction: float, frame_factor: float) -> None:
        """旋转累进（missiongui.cpp:2579-2601 同式）：realRotation ±= degPerSecRot×
        frameFactor，达 rotationInc 步进 rotationInc 并清零累进器。"""
        self.real_rotation += direction * ROTATION_DEG_PER_SEC * frame_factor
        if abs(self.real_rotation) >= ROTATION_INCREMENT_DEG:
            camera.rotate(direction * ROTATION_INCREMENT_DEG)
            self.real_rotation = 0.0

    def zoom_in(self, camera: Camera3D, elapsed_ms: float = 16.7) -> None:
        """zoomIn（missiongui.cpp:2560-2564）：eye->ZoomIn(zoomInc×frameFactor×scaleFactor)。"""
        camera.zoom_in(ZOOM_INCREMENT * self._frame_factor(elapsed_ms) * camera.scale_factor())

    def zoom_out(self, camera: Camera3D, elapsed_ms: float = 16.7) -> None:
        """zoomOut（missiongui.cpp:2554-2558）：eye->ZoomOut(zoomInc×frameFactor×scaleFactor)。"""
        camera.zoom_out(ZOOM_INCREMENT * self._frame_factor(elapsed_ms) * camera.scale_factor())
