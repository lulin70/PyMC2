"""T4-1/T4-5 单测（docs/TRUE3D_DESIGN_20261209.md §5/T4-1、T4-5）：

- true3d 分派（create_game projection="true3d" → Renderer3D，Renderer 同协议）；
- 交互逆变换往返（world_to_screen / screen_to_world）；
- 键位路由（SHIFT+方向键消费、滚轮 zoomChoice）；
- bake 候选链（mech_ase_stem：无 ASE 资产 → None 负缓存）；
- 水面三档 alpha（TerrainMesh.water_alphas——quad.cpp:2069-2105 直源数值钉）；
- fit [Water] 四键读取（load_mission_water——Terrain.cpp:1343-1365 直源）。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pygame
import pytest

from pymc2.domain.elevation import MutableElevationGrid
from pymc2.infrastructure.mc2_assets import MC2AssetPack
from pymc2.infrastructure.mission_pak import WaterParams, load_mission_water
from pymc2.main import create_game
from pymc2.presentation.camera_keys import CameraKeys
from pymc2.presentation.renderer import Renderer
from pymc2.presentation.renderer3d import Renderer3D
from pymc2.presentation.scene3d import TerrainMesh
from pymc2.services.battle_service import create_m2_battle


@pytest.fixture()
def gl_screen() -> object:
    """dummy 视频驱动的 800×600 面（GLScene.create standalone 回退承载渲染）。"""
    pygame.init()
    return pygame.display.set_mode((800, 600))


class TestTrue3dDispatch:
    """create_game projection 分派：true3d → Renderer3D、默认 → Renderer（存量恒等）。"""

    def test_true3d_creates_renderer3d(self, gl_screen: object) -> None:
        game = create_game(gl_screen, service=create_m2_battle(), projection="true3d")  # type: ignore[arg-type]
        assert isinstance(game.renderer, Renderer3D)

    def test_default_creates_classic_renderer(self, gl_screen: object) -> None:
        game = create_game(gl_screen, service=create_m2_battle())  # type: ignore[arg-type]
        assert isinstance(game.renderer, Renderer)


class TestInverseTransform:
    """交互逆变换：世界↔屏幕往返（点击拾取正确性锚）。"""

    def test_world_screen_roundtrip(self, gl_screen: object) -> None:
        renderer = Renderer3D(gl_screen)  # type: ignore[arg-type]
        wx, wy = 300.0, 400.0
        sx, sy = renderer.world_to_screen(wx, wy, 100.0, 100.0)
        rx, ry = renderer.screen_to_world(float(sx), float(sy), 100.0, 100.0)
        assert rx == pytest.approx(wx, abs=2.0)
        assert ry == pytest.approx(wy, abs=2.0)

    def test_screen_center_maps_near_target(self, gl_screen: object) -> None:
        """屏幕中心射线 ≈ 相机 target（视口中心口径：cam + size/2——2D 相机映射）。"""
        renderer = Renderer3D(gl_screen)  # type: ignore[arg-type]
        wx, wy = renderer.screen_to_world(400.0, 300.0, 0.0, 0.0)
        assert wx == pytest.approx(400.0, abs=32.0)
        assert wy == pytest.approx(300.0, abs=32.0)


class TestKeyRouting:
    """T4-1 键位路由：SHIFT+方向键/加减号消费（True）、无 SHIFT 方向键不消费（2D 语义）。"""

    def _renderer(self, gl_screen: object) -> Renderer3D:
        return Renderer3D(gl_screen)  # type: ignore[arg-type]

    def test_shift_arrow_consumed(self, gl_screen: object) -> None:
        renderer = self._renderer(gl_screen)
        assert renderer.handle_key(pygame.K_RIGHT, shift=True) is True

    def test_arrow_without_shift_routes_to_2d_formation(self, gl_screen: object) -> None:
        """无 SHIFT 方向键不经 3D 相机（main gate 先消费）→ 2D 队形移动生效。"""
        game = create_game(gl_screen, service=create_m2_battle(), projection="true3d")  # type: ignore[arg-type]
        from pymc2.main import handle_event

        game.service.selected_ids = {"px-01"}
        camera_before = game.renderer._camera.position
        handle_event(game, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT, mod=0))
        assert game.renderer._camera.position == camera_before  # 3D 相机未动
        moved = any(unit.move_target is not None for unit in game.service.mechs.values())
        assert moved  # 2D 队形移动已下发

    def test_zoom_keys_consumed_without_shift(self, gl_screen: object) -> None:
        renderer = self._renderer(gl_screen)
        assert renderer.handle_key(pygame.K_EQUALS, shift=False) is True

    def test_wheel_zoom_in_changes_altitude(self, gl_screen: object) -> None:
        keys = CameraKeys()
        camera = self._renderer(gl_screen)._camera
        before = camera.altitude
        keys.zoom_choice_in(camera, elapsed_ms=16.7)
        assert camera.altitude < before


class TestDayLight:
    """W6 昼夜光照联动（_apply_day_light——恒等守卫 + 夜暗/闪电白升派生）。"""

    class _RecordingGL:
        def __init__(self) -> None:
            self.calls: list[tuple[tuple[float, float, float], float]] = []

        def set_light_params(self, light_dir: tuple[float, float, float], ambient_scale: float) -> None:
            self.calls.append((light_dir, ambient_scale))

    def test_identity_guard_default(self, gl_screen: object) -> None:
        renderer = Renderer3D(gl_screen)  # type: ignore[arg-type]
        gl = self._RecordingGL()
        renderer._apply_day_light(gl, create_m2_battle())  # 缺省 systems：90°/夜 0/闪 0
        assert gl.calls == []  # 恒等守卫——官方标定不注入

    def test_night_dims_ambient_and_light_z(self, gl_screen: object) -> None:
        import math as _math

        renderer = Renderer3D(gl_screen)  # type: ignore[arg-type]
        gl = self._RecordingGL()
        service = create_m2_battle()
        service.systems.set_light_pitch(5.0)  # 全夜（<10°）
        renderer._apply_day_light(gl, service)
        ((light_dir, ambient),) = gl.calls
        assert ambient == pytest.approx(0.4)  # 1 - 0.6×1.0 夜暗 60%
        assert light_dir[2] == pytest.approx(_math.sin(_math.radians(5.0)))  # z=仰角正弦

    def test_flash_brightens_ambient(self, gl_screen: object) -> None:

        renderer = Renderer3D(gl_screen)  # type: ignore[arg-type]
        gl = self._RecordingGL()
        service = create_m2_battle()
        service.systems.weather = "storm"
        service.systems.lightening_level = 255.0  # 闪白满档
        renderer._apply_day_light(gl, service)
        ((_light_dir, ambient),) = gl.calls
        assert ambient == pytest.approx(2.2)  # (1-0)×(1+1.2) 白升


class TestAdvanceAnimation:
    """advance_animation 双时钟推进：walk 相位 + 水面帧（测试锚同 2D AnimationClock）。"""

    def test_walk_phase_advances(self, gl_screen: object) -> None:
        renderer = Renderer3D(gl_screen)  # type: ignore[arg-type]
        phase0 = renderer.walk_phase()
        renderer.advance_animation(170.0)
        assert renderer.walk_phase() != phase0

    def test_water_frame_advances(self, gl_screen: object) -> None:
        renderer = Renderer3D(gl_screen)  # type: ignore[arg-type]
        frame0 = renderer.water_frame()
        renderer.advance_animation(170.0)
        assert renderer.water_frame() == frame0 + 1


class TestMechAseStem:
    """bake 候选链：无 ASE 资产 → None（renderer3d 负缓存口径）。"""

    def test_no_ase_assets_returns_none(self, tmp_path: Path) -> None:
        pack = MC2AssetPack(tmp_path, sprites={})
        assert pack.mech_ase_stem("madcat") is None

    def test_empty_kind_returns_none(self, tmp_path: Path) -> None:
        pack = MC2AssetPack(tmp_path, sprites={})
        assert pack.mech_ase_stem("   ") is None


class TestWaterAlphas:
    """T4-5 水面三档 alpha（quad.cpp:2069-2105 直源数值钉）。

    tile 顶点角高程 vs 静态水面 plane：≥ plane−depth → edge（0x3f），
    ≤ plane−3×depth → deep（0xff，后执行覆盖），余 middle（0xaf）；
    alphaDepth≤0 → 全 1.0（Terrain.cpp 缺省口径退化）。
    """

    def _mesh_with_water(self) -> TerrainMesh:
        heights = np.full((4, 4), 8.0, dtype=np.float32)
        heights[1, 1] = 5.0  # 水域 tile：四角 {5, 8, 8, 8}（plane=10, depth=2 → edge=8）
        return TerrainMesh(heights, None, 3, water_tiles=frozenset({(1, 1)}))

    def test_depth_zero_degrades_to_ones(self) -> None:
        mesh = self._mesh_with_water()
        alphas = mesh.water_alphas(plane_z=10.0, alpha_depth_px=0.0)
        assert np.allclose(alphas, np.ones_like(alphas))

    def test_three_levels_pinned(self) -> None:
        mesh = self._mesh_with_water()
        alphas = mesh.water_alphas(
            plane_z=10.0,
            alpha_depth_px=2.0,
            a_edge=63.0 / 255.0,
            a_mid=175.0 / 255.0,
            a_deep=1.0,
        )
        assert alphas.shape == (4,)  # 1 水域 tile × 4 顶点
        edge = 63.0 / 255.0
        # 顶点角序 [(r,c), (r,c+1), (r+1,c), (r+1,c+1)]：(1,1)=5 → middle 域
        assert alphas[0] == pytest.approx(175.0 / 255.0)
        for value in alphas[1:]:
            assert value == pytest.approx(edge)  # 高 8 ≥ edge → shallow 透

    def test_deep_override_after_edge(self) -> None:
        """重叠域深覆盖浅（源码执行顺序：deep 后写）。"""
        heights = np.zeros((3, 3), dtype=np.float32)
        mesh = TerrainMesh(heights, None, 2, water_tiles=frozenset({(0, 0)}))
        alphas = mesh.water_alphas(plane_z=3.0, alpha_depth_px=1.0)
        # 全零角高 0 ≤ plane−3×depth=0 → deep=1.0
        assert np.allclose(alphas, np.ones_like(alphas))


class TestLoadMissionWater:
    """fit [Water] 四键 + alpha 三色键读取（Terrain.cpp:1343-1365 + mc2_m04 直源）。"""

    def test_explicit_keys(self, tmp_path: Path) -> None:
        fit = tmp_path / "m.fit"
        fit.write_text(
            "[Water]\n"
            "f elevation = 32.0\n"
            "f frequency = 6.0\n"
            "f ampliture = 12.0\n"
            "f AlphaDepth = 15.0\n"
            "f AlphaShallow = 48.0\n"
            "f AlphaMiddle = 160.0\n"
            "f AlphaDeep = 255.0\n",
            encoding="utf-8",
        )
        water = load_mission_water(fit)
        assert water.elevation_wu == pytest.approx(32.0)
        assert water.frequency == pytest.approx(6.0)
        assert water.amplitude_wu == pytest.approx(12.0)
        assert water.alpha_depth_wu == pytest.approx(15.0)
        assert water.alpha_shallow_u8 == 48
        assert water.alpha_middle_u8 == 160
        assert water.alpha_deep_u8 == 255

    def test_packed_dword_alpha_normalized(self, tmp_path: Path) -> None:
        """T5-9 packed dword → u8 归一化（WaterDlg.cpp:71 >>24 直源 + mc2_m04.fit 真值）。"""
        fit = tmp_path / "m.fit"
        fit.write_text(
            "[Water]\n"
            "ul AlphaShallow = 2097152000\n"  # 0x7D000000 → 0x7D
            "ul AlphaMiddle = -939524096\n"  # 0xC8000000（有符号显示）→ 0xC8
            "ul AlphaDeep = -16777216\n",  # 0xFF000000 → 0xFF
            encoding="utf-8",
        )
        water = load_mission_water(fit)
        assert (water.alpha_shallow_u8, water.alpha_middle_u8, water.alpha_deep_u8) == (125, 200, 255)

    def test_missing_block_uses_terrain_cpp_defaults(self, tmp_path: Path) -> None:
        """缺 [Water] → Terrain.cpp:107-115 静态缺省（0x3f/0xaf/0xff、depth=0）。"""
        fit = tmp_path / "m.fit"
        fit.write_text("[MissionSettings]\nl EndMission = 1\n", encoding="utf-8")
        water = load_mission_water(fit)
        assert water.elevation_wu == 0.0
        assert water.alpha_depth_wu == 0.0
        assert water.alpha_shallow_u8 == 63
        assert water.alpha_middle_u8 == 175
        assert water.alpha_deep_u8 == 255


class TestWaterPlaneCalibration:
    """T5-9 水面平面/渐变深度同域换算钉（quad.cpp:459/2073 elevation 域直比）。

    heights = 顶点高 wu ×WU_TO_PX（from_world_heights 同式 0.25）——水面平面与
    alphaDepth 同域换算；m04 fit 真值归一化后 levels 全落 0..1（packed 直读爆炸
    = 差异 5 无渐变根因，回归钉）。"""

    def test_plane_uses_wu_to_px(self, gl_screen: object) -> None:
        renderer = Renderer3D(gl_screen)  # type: ignore[arg-type]
        renderer.water_params = WaterParams(elevation_wu=50.0, alpha_depth_wu=15.0)
        assert renderer._water_plane_z() == pytest.approx(50.0 * 0.25)

    def test_alpha_depth_uses_wu_to_px(self, gl_screen: object) -> None:
        renderer = Renderer3D(gl_screen)  # type: ignore[arg-type]
        renderer.water_params = WaterParams(elevation_wu=50.0, alpha_depth_wu=15.0)
        assert renderer._water_alpha_depth_px() == pytest.approx(15.0 * 0.25)

    def test_alpha_levels_normalized_range(self, gl_screen: object) -> None:
        """m04 fit 真值归一化后 levels 全落 0..1（旧 packed 直读爆炸回归钉）。"""
        renderer = Renderer3D(gl_screen)  # type: ignore[arg-type]
        renderer.water_params = WaterParams(
            elevation_wu=50.0, alpha_shallow_u8=125, alpha_middle_u8=200, alpha_deep_u8=255
        )
        edge, mid, deep = renderer._water_alpha_levels()
        assert edge == pytest.approx(125.0 / 255.0)
        assert mid == pytest.approx(200.0 / 255.0)
        assert deep == pytest.approx(1.0)


class TestRebuildTerrain:
    """2.18 地形破坏回调：rebuild_terrain 置脏（下一帧重烘焙）。"""

    def test_rebuild_marks_dirty(self, gl_screen: object) -> None:
        renderer = Renderer3D(gl_screen)  # type: ignore[arg-type]
        renderer.rebuild_terrain(MutableElevationGrid())
        assert renderer._mesh_built is False
