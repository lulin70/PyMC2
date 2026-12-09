"""真 3D 场景渲染骨架（T3 波，docs/TRUE3D_DESIGN_20261209.md §4/T3-0）。

moderngl 场景层 + pygame-ce 窗口/输入/音频保留（设计 §3 技术选型）；经典 2.5D
renderer.py 零改动并存（回归锚定）。本模块 T3-0 仅交付上下文获取与清屏管线：

- ``GLScene.create``：pygame OPENGL 窗口上下文优先（真实视频驱动），失败回退
  standalone（CI llvmpipe/EGL 软渲染），全败 → None（优雅降级，AudioBus 先例）；
- 渲染主循环消费：``render_frame``（清屏 + 后续阶段挂载地形/机甲/效果管线）。

OpenGL 4.1 上限（macOS/Metal 转译）：仅用 4.1 内 API（设计 §7 风险对策）。
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import moderngl as _moderngl
    import pygame

CLEAR_COLOR = (0.16, 0.25, 0.14, 1.0)  # 清屏底色（草绿基调，T3-1 地形接管前占位）


def _video_driver() -> str:
    """当前 SDL 视频驱动名（dummy = 无显示面环境，GL 窗口上下文不可用）。"""
    return os.environ.get("SDL_VIDEODRIVER", "")


class GLScene:
    """moderngl 上下文持有者：T3-0 骨架（清屏 + 尺寸管理），后续阶段挂载管线。"""

    def __init__(self, ctx: _moderngl.Context, size: tuple[int, int], *, standalone: bool) -> None:
        self.ctx = ctx  # moderngl.Context（运行时局部导入；mypy 走 TYPE_CHECKING 类型）
        self.size = size
        self.standalone = standalone
        ctx.viewport = (0, 0, size[0], size[1])
        # standalone（CI/无头）无 screen 默认帧缓冲 → 离屏 FBO 承载渲染与 readback；
        # 真实窗口路径直绘 screen（moderngl 5.13 无 Framebuffer.blit——API 实测留痕）。
        self._fbo = ctx.simple_framebuffer(size, components=4)

    @classmethod
    def create(cls, size: tuple[int, int], *, surface: pygame.Surface | None = None) -> GLScene | None:
        """上下文获取：真实驱动 → pygame OPENGL 窗口上下文；dummy/失败 → standalone
        回退（CI 软渲染）；全败 → None（调用方回退经典 2.5D 渲染器，恒等）。"""
        import moderngl

        ctx: _moderngl.Context | None = None
        standalone = False
        if surface is not None and _video_driver() != "dummy":
            try:
                ctx = moderngl.create_context()  # 当前 SDL 窗口已带 OPENGL flag
            except Exception:  # noqa: BLE001 - 驱动/驱动栈缺失降级 standalone
                ctx = None
        if ctx is None:
            # CI/无头：软渲染 backend 链——无参默认（glx/CGL）→ EGL(mesa headless) →
            # OSMesa（纯软渲）；全败 → None（调用方回退经典 2.5D 渲染器，恒等）。
            # glcontext 实测：backend 需 str 名（无 "default"，None 也不容忍）→ 无参
            # create_standalone_context() 与具名 backend 分两条调用路径。
            try:
                ctx = moderngl.create_standalone_context()
                standalone = True
            except Exception:  # noqa: BLE001 - 默认 backend 不可用，继续具名链
                ctx = None
            for backend in ("egl", "osmesa"):
                if ctx is not None:
                    break
                try:
                    # moderngl stub 把 **extra 全标注为 dict（怪癖）；文档口径 backend=str
                    ctx = moderngl.create_context(standalone=True, backend=backend)  # type: ignore[arg-type]
                    standalone = True
                except Exception:  # noqa: BLE001 - 该 backend 不可用，尝试下一个
                    ctx = None
            if ctx is None:
                return None
        return cls(ctx, size, standalone=standalone)

    def render_frame(self) -> None:
        """T3-0 清屏帧（T3-1 起挂载相机/地形管线；耗时钉 <16ms/帧 @60fps 预算）。

        standalone（CI/无头）渲染入离屏 FBO（readback 同源）；真实窗口路径直绘
        screen（moderngl 5.13 无 Framebuffer.blit，实测留痕）。"""
        target = self._fbo if self.standalone else self.ctx.screen
        target.use()
        self.ctx.clear(*CLEAR_COLOR)

    def read_pixels(self, components: int = 3) -> bytes:
        """离屏 FBO readback（断言/截图消费；standalone 路径，T3-1 起像素钉沿用）。"""
        return self._fbo.read(components=components)

    def resize(self, size: tuple[int, int]) -> None:
        self.size = size
        self.ctx.viewport = (0, 0, size[0], size[1])
        self._fbo.release()
        self._fbo = self.ctx.simple_framebuffer(size, components=4)
