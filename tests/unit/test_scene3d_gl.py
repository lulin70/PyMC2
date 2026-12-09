"""T3-0 GL 骨架单测（docs/TRUE3D_DESIGN_20261209.md §5/T3-0）：上下文获取/清屏/
readback/帧预算。GL 栈不可用环境 skipif（设计 §7：CI mesa 软渲染或本地取证）。"""

from __future__ import annotations

import time

import moderngl
import pytest

from pymc2.presentation.scene3d import CLEAR_COLOR, GLScene

_SIZE = (640, 480)
_HAS_GL = GLScene.create(_SIZE) is not None

pytestmark = pytest.mark.skipif(not _HAS_GL, reason="无 GL 栈（dummy 驱动 + 无 EGL/OSMesa；CI 软渲染或本地取证）")


def _scene() -> GLScene:
    scene = GLScene.create(_SIZE)
    assert scene is not None
    return scene


class TestGLSceneSkeleton:
    """T3-0 DOD：上下文创建/清屏 60fps 预算/readback。"""

    def test_context_created_and_cleared(self) -> None:
        scene = _scene()
        assert isinstance(scene.ctx, moderngl.Context)
        assert scene.ctx.viewport == (0, 0, *_SIZE)
        scene.render_frame()
        # readback：清屏色命中（framebuffer 像素钉，T3-1 起沿用此断言风格）
        data = scene.read_pixels()
        assert len(data) == _SIZE[0] * _SIZE[1] * 3
        assert data[0:3] == bytes(int(round(c * 255)) for c in CLEAR_COLOR[:3])

    def test_frame_budget_60fps(self) -> None:
        """100 帧清屏 ≤ 2.0s（20ms/帧预算内——60fps 16ms + 余量；软渲染 CI 口径）。"""
        scene = _scene()
        start = time.perf_counter()
        for _ in range(100):
            scene.render_frame()
        elapsed = time.perf_counter() - start
        assert elapsed <= 2.0

    def test_resize_updates_viewport(self) -> None:
        scene = _scene()
        scene.resize((320, 240))
        assert scene.ctx.viewport == (0, 0, 320, 240)
        assert scene.size == (320, 240)
