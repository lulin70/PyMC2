"""W12 后处理链钉测（A2 开关化——缺省关存量逐字节恒等）。

链路（scene3d._PostChain）：scene FBO → 亮部提取（luma≥0.7）→ 双向 9-tap
高斯模糊（半分辨率 ping-pong）→ Reinhard 合成（c/(1+c)）→ out_fbo。
MSAA：scene FBO samples=4（软渲/驱动不支持 → 自动回 0 留痕）。

CI standalone 软渲（llvmpipe/OSMesa）真链探针——真 Program/VAO/FBO 渲染
（深度 shader 先例同口径）；关闭态 readback 恒等（像素钉沿用）。"""

from __future__ import annotations

import numpy as np
import pygame
import pytest

from pymc2.presentation.scene3d import GLScene


@pytest.fixture(scope="module")
def gl() -> GLScene:
    """standalone 软渲上下文（GLScene.create dummy 回退——CI 软渲真链）。"""
    pygame.init()
    pygame.display.set_mode((320, 240))
    scene = GLScene.create((320, 240), surface=None)
    if scene is None:
        pytest.skip("standalone GL 上下文不可用")
    assert scene is not None
    yield scene
    pygame.quit()


def _flat_scene_fbo(scene: GLScene, color: tuple[float, float, float]) -> None:
    """scene _fbo 填纯色（post 链输入探针——绕过主 pass 直接写附件）。"""
    import numpy as np

    data = np.full((scene.size[1], scene.size[0], 4), 255, dtype=np.uint8)
    data[:, :, 0] = int(color[0] * 255)
    data[:, :, 1] = int(color[1] * 255)
    data[:, :, 2] = int(color[2] * 255)
    scene._fbo.color_attachments[0].write(data.tobytes())  # noqa: SLF001


class TestPostprocessDisabled:
    """缺省关：恒等守卫（存量渲染逐字节一致——波红线）。"""

    def test_default_state(self, gl: GLScene) -> None:
        assert gl.postprocess_enabled is False
        assert gl._post is None  # noqa: SLF001
        assert gl.msaa_samples == 0

    def test_render_post_noop_when_disabled(self, gl: GLScene) -> None:
        gl.render_post()  # 关态调用不炸不建链
        assert gl._post is None  # noqa: SLF001

    def test_readback_fbo_identity(self, gl: GLScene) -> None:
        # 关态 read_pixels 读 scene _fbo（T3-1 起像素钉口径不变）
        _flat_scene_fbo(gl, (0.5, 0.25, 0.1))
        data = np.frombuffer(gl.read_pixels(components=3), dtype=np.uint8).reshape(gl.size[1], gl.size[0], 3)
        assert abs(int(data[120, 160, 0]) - 128) <= 2  # 直读 scene（无 tone 变换）


class TestPostprocessEnabled:
    """开启态：链建档 + Reinhard 变换像素级直证。"""

    def test_enable_builds_chain(self, gl: GLScene) -> None:
        gl.set_postprocess(True)
        assert gl.postprocess_enabled is True
        assert gl._post is not None  # noqa: SLF001
        assert gl._post.bloom_a.size == (160, 120)  # noqa: SLF001 半分辨率
        gl.set_postprocess(False)
        assert gl._post is None and gl.postprocess_enabled is False  # noqa: SLF001

    def test_reinhard_transforms_pixels(self, gl: GLScene) -> None:
        # 高亮纯色输入 → Reinhard c/(1+c)：0.9 → 0.4737（255 域 ≈121，对照直读 230）
        gl.set_postprocess(True)
        _flat_scene_fbo(gl, (0.9, 0.9, 0.9))
        gl.render_post()
        data = np.frombuffer(gl.read_pixels(components=3), dtype=np.uint8).reshape(gl.size[1], gl.size[0], 3)
        expected = round(0.9 / 1.9 * 255)  # 121
        assert abs(int(data[160, 10, 0]) - expected) <= 3  # 中心域（bloom 采样近邻影响边缘）
        gl.set_postprocess(False)
        _flat_scene_fbo(gl, (0.9, 0.9, 0.9))
        data_off = np.frombuffer(gl.read_pixels(components=3), dtype=np.uint8).reshape(gl.size[1], gl.size[0], 3)
        assert abs(int(data_off[160, 10, 0]) - 230) <= 2  # 关态直读 0.9×255

    def test_disable_releases_chain(self, gl: GLScene) -> None:
        gl.set_postprocess(True)
        gl.set_postprocess(False)
        assert gl._post is None  # noqa: SLF001
        gl.render_post()  # 释放后调用零操作不炸

    def test_toggle_rebuilds(self, gl: GLScene) -> None:
        # 开→关→开：链重建可用（resize 释放后同款路径）
        gl.set_postprocess(True)
        first = gl._post  # noqa: SLF001
        gl.set_postprocess(False)
        gl.set_postprocess(True)
        assert gl._post is not None and gl._post is not first  # noqa: SLF001
        gl.set_postprocess(False)


class TestMsaa:
    """MSAA：scene FBO samples 重建（软渲不支持 → 0 留痕容错）。"""

    def test_msaa_samples_or_fallback(self, gl: GLScene) -> None:
        gl.set_postprocess(False, msaa_samples=4)
        if gl.msaa_samples == 4:
            assert gl._fbo.samples == 4  # noqa: SLF001
        else:
            assert gl.msaa_samples == 0  # 软渲不支持 → 容错留痕（功能零损失）
        assert gl._fbo.size == gl.size  # noqa: SLF001

    def test_msaa_zero_identity(self, gl: GLScene) -> None:
        gl.set_postprocess(False, msaa_samples=0)
        assert gl.msaa_samples == 0

    def test_resize_keeps_samples(self, gl: GLScene) -> None:
        gl.set_postprocess(False, msaa_samples=4)
        samples = gl.msaa_samples
        gl.resize((160, 120))
        assert gl.size == (160, 120)
        assert gl.msaa_samples == samples  # resize 保留档位
        gl.resize((320, 240))
        gl.set_postprocess(False, msaa_samples=0)
