"""W7 镜头自由控制（FR-1 / 2.24）：边缘滚动 + 中键拖拽 + 滚轮三档缩放。

MC2 原版无 follow-mech（勘漏表 §2.24 实证）：相机仅在输入时变化，选中/移动指令
不再拉动镜头（main.update_camera 硬跟随于本波移除，D1）。本模块为纯逻辑控制器：
输入显式传参（鼠标位置 / 事件 / 帧 dt），不读全局——可单测（U1-U8）。

- 边缘滚动（FR-1.2）：鼠标进入窗口边缘 8px 带 → 600px/s 平移，含斜角合成，离开即停；
- 中键拖拽（FR-1.3 / D4）：MOUSEBUTTONDOWN button==2 记锚点，update 按当前鼠标位移
  反向平移，UP 结束——与左键框选（button 1）/右键指令（button 3）零冲突；
- 滚轮缩放（FR-1.4 / D2）：button 4=ZoomIn 方向、button 5=ZoomOut 方向逐档切换，
  三档 = 560/1200/1407wu ÷4（1px=4wu）→ 140/300/351.8px；到档停；top 模式 no-op
  （FR-4.1 回归钉）；
- 钳制（FR-1.6）：沿用 main 现口径——top=地图跨度；isometric 纵向 =
  terrain_screen_height − 屏高（W3 口径延续）。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame

from pymc2.domain.entities.mech import MAP_SIZE_PX
from pymc2.presentation.projection import (
    ALTITUDE_DEFAULT_PX,
    ALTITUDE_SCREEN_PX,
    ALTITUDE_ZOOMIN_PX,
)
from pymc2.presentation.renderer import Renderer  # noqa: TC001 - isinstance 运行时窄化（T4-1 联合类型）
from pymc2.presentation.renderer3d import Renderer3D  # noqa: TC001 - isinstance 运行时窄化（T4-1）

if TYPE_CHECKING:
    from pymc2.main import Game

EDGE_BAND_PX = 8  # 边缘滚动带宽度（FR-1.2 ≥8px，S2 定案）
EDGE_SCROLL_SPEED_PX_S = 600.0  # 边缘滚动速率（D4 定案）
# 滚轮三档（D2）：index 0=ZoomIn（560wu）→ 1=ZoomNormal（1200wu）→ 2=ZoomOut
# （1407wu，官方截图对照档 = 存量现档，故 Camera.zoom_index 缺省 2 兼容现状）。
ZOOM_ALTITUDES_PX: tuple[float, float, float] = (ALTITUDE_ZOOMIN_PX, ALTITUDE_DEFAULT_PX, ALTITUDE_SCREEN_PX)

MOUSE_WHEEL_UP = 4  # pygame 滚轮上 = ZoomIn 方向
MOUSE_WHEEL_DOWN = 5  # pygame 滚轮下 = ZoomOut 方向
MOUSE_MIDDLE = 2  # 中键 = 拖拽平移


class CameraController:
    """自由相机控制器（D1 纯逻辑）：滚轮/中键事件驱动 + 每帧边缘滚动推进。"""

    def __init__(self) -> None:
        self.dragging = False  # 中键拖拽进行中
        self.drag_pos: tuple[float, float] | None = None  # 拖拽锚点（屏幕坐标，逐帧更新）

    def handle_event(self, game: Game, event: pygame.event.Event) -> None:
        """滚轮三档缩放（isometric 专属，top no-op）+ 中键拖拽锚点记录（D4 契约）。"""
        if event.type == pygame.MOUSEBUTTONDOWN:
            if event.button == MOUSE_WHEEL_UP:
                self._zoom(game, -1)
            elif event.button == MOUSE_WHEEL_DOWN:
                self._zoom(game, +1)
            elif event.button == MOUSE_MIDDLE:
                self.dragging = True
                self.drag_pos = (float(event.pos[0]), float(event.pos[1]))
        elif event.type == pygame.MOUSEBUTTONUP and event.button == MOUSE_MIDDLE:
            self.dragging = False
            self.drag_pos = None

    def update(self, game: Game, mouse_pos: tuple[int, int], dt: float) -> None:
        """每帧推进（D1 契约）：边缘滚动（含斜角）+ 中键拖拽平移 → 钳制收口。"""
        width, height = game.screen.get_size()
        mouse_x, mouse_y = mouse_pos
        dx = dy = 0.0
        if mouse_x < EDGE_BAND_PX:
            dx -= EDGE_SCROLL_SPEED_PX_S * dt
        elif mouse_x >= width - EDGE_BAND_PX:
            dx += EDGE_SCROLL_SPEED_PX_S * dt
        if mouse_y < EDGE_BAND_PX:
            dy -= EDGE_SCROLL_SPEED_PX_S * dt
        elif mouse_y >= height - EDGE_BAND_PX:
            dy += EDGE_SCROLL_SPEED_PX_S * dt
        if self.dragging and self.drag_pos is not None:
            dx -= mouse_pos[0] - self.drag_pos[0]  # 反向平移：镜头跟手反向（D4）
            dy -= mouse_pos[1] - self.drag_pos[1]
            self.drag_pos = (float(mouse_pos[0]), float(mouse_pos[1]))
        game.camera.x += dx
        game.camera.y += dy
        clamp_camera(game)

    def zoom_wheel(self, game: Game, direction: int) -> None:
        """R4 Mac 人体工学：触控板双指滚动 = 三档缩放（macOS 不合成 button 4/5
        ——pygame-ce 只发 MOUSEWHEEL；direction +1 = ZoomIn 方向 = event.y>0；
        top 模式经 _zoom 整路 no-op 存量口径不变）。"""
        self._zoom(game, -direction)

    def _zoom(self, game: Game, step: int) -> None:
        """逐档缩放：滚轮上=ZoomIn 方向（index−1）；越档 no-op（到档停，FR-1.4）；
        top 模式整路 no-op（FR-4.1 回归钉，D2）。alt 变化经 renderer.set_altitude
        触发条带缓存失效重烘焙（D3）。true3d（Renderer3D）滚轮在 handle_event
        已消费并 return，本路不达——isinstance 窄化保 mypy/运行时双正确。"""
        renderer = game.renderer
        if not isinstance(renderer, Renderer) or not renderer.is_isometric:
            return
        index = game.camera.zoom_index + step
        if not 0 <= index < len(ZOOM_ALTITUDES_PX):
            return
        game.camera.zoom_index = index
        renderer.set_altitude(ZOOM_ALTITUDES_PX[index])


def clamp_camera(game: Game) -> None:
    """相机钳制（FR-1.6，沿用 main 存量口径逐值等价）：

    top = 地图跨度；isometric 纵向 = terrain_screen_height − 屏高（W3 口径）；
    true3d = 钳视口中心（target = cam + 屏半宽）在逻辑窗内（3D 视场 ≪ 2D 视口
    ——透视窄视场，MC2 默认 zoom 观感同源；cam 左上语义可为负）。
    """
    renderer = game.renderer
    if isinstance(renderer, Renderer3D):
        half_w = game.screen.get_width() / 2.0
        half_h = game.screen.get_height() / 2.0
        game.camera.x = max(-half_w, min(game.camera.x, MAP_SIZE_PX - half_w))
        game.camera.y = max(-half_h, min(game.camera.y, MAP_SIZE_PX - half_h))
        return
    max_x = max(0.0, MAP_SIZE_PX - game.screen.get_width())
    if isinstance(renderer, Renderer) and renderer.is_isometric:
        max_y = max(0.0, renderer.terrain_screen_height() - game.screen.get_height())
    else:
        max_y = max(0.0, MAP_SIZE_PX - game.screen.get_height())
    game.camera.x = max(0.0, min(game.camera.x, max_x))
    game.camera.y = max(0.0, min(game.camera.y, max_y))
