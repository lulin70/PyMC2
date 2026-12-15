"""T5-8 真 3D 官方色调标定 E2E（docs/TRUE3D_DESIGN_20261209.md §8）：

Data/Cameras/Cameras.fit 直源（Light 0xff / Ambient 0x1f / LightDirPitch=22.5
LightDirYaw=-61.25——Camera.cpp:266-268 方向公式 + :2965-2977 getLightRed 亮度
公式）→ TERRAIN_* 三常量替换 → 全 pass（地形/水/装饰/机甲/影子）统一官方
观感。差异清单第 4 项（色调）收敛证据：m04 城镇全景截图人工终审（官方暖褐
muted 色调 + 低角度长影子同框）。无真实资产或 GL 栈环境 skipif。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pygame
import pytest

import pymc2.main as main_module
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.infrastructure.mission_pak import load_mission_pak, load_mission_water
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.renderer3d import Renderer3D
from pymc2.presentation.scene3d import TERRAIN_AMBIENT, TERRAIN_DIFFUSE, TERRAIN_LIGHT_DIR, GLScene
from pymc2.services.mission_pak_builder import build_battle_from_mission_pak

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t58"
_REAL_ROOT = default_pack_root()

pytestmark = [
    pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）"),
    pytest.mark.skipif(GLScene.create(SCREEN_SIZE) is None, reason="无 GL 栈（dummy 驱动 + 无 EGL/OSMesa）"),
]

# Cameras.fit 直源真值（测试自证标定来源——常量漂移即失败）
_OFFICIAL_LIGHT = (0.9601, -0.2798, 0.3827)  # cos(-16.25°), sin(-16.25°), sin(22.5°)


@pytest.fixture()
def screen() -> Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


@pytest.fixture()
def m04_game(screen: pygame.Surface) -> main_module.Game:
    """mc2_m04 pak 战局（城镇：窗 (13,24)）→ true3d 组合根全链。"""
    assert _REAL_ROOT is not None
    missions_dir = _REAL_ROOT / "Data" / "Missions"
    built = build_battle_from_mission_pak(
        missions_dir / "mc2_m04.pak",
        missions_dir / "mc2_m04.fit",
        _REAL_ROOT / "Data" / "Objects" / "object2.pak",
    )
    assert built.crop_origin == (13, 24), f"m04 裁剪窗漂移：{built.crop_origin}（静态对象钉基准失配）"
    pack = MC2AssetPack.load(_REAL_ROOT)
    assert pack is not None
    game = main_module.create_game(
        screen,
        service=built.service,
        asset_pack=pack,
        projection="true3d",
        mission_terrain=load_mission_pak(missions_dir / "mc2_m04.pak"),
        water_params=load_mission_water(missions_dir / "mc2_m04.fit"),
        mission_crop=built.crop_origin,
    )
    r = game.renderer
    r._ensure_mesh()
    assert r._decor_build is not None and r._decor_build.batches, "m04 对象批未构建"
    return game


class TestOfficialCalibration:
    """T5-8 DOD：三常量 = Cameras.fit 真值 + 全链生效截图产物。"""

    def test_constants_match_cameras_fit(self) -> None:
        """常量真值钉：light=1.0 / ambient=31/255 / 方向=官方公式值。"""
        assert pytest.approx(1.0) == TERRAIN_DIFFUSE
        assert pytest.approx(31.0 / 255.0) == TERRAIN_AMBIENT
        for got, want in zip(TERRAIN_LIGHT_DIR, _OFFICIAL_LIGHT, strict=True):
            assert got == pytest.approx(want, abs=1e-3)
        # 平地亮度（官方公式）= 0.122 + 0.357 ≈ 0.48（muted 观感根因钉）
        norm = np.sqrt(sum(c * c for c in TERRAIN_LIGHT_DIR))
        flat = TERRAIN_AMBIENT + TERRAIN_DIFFUSE * (TERRAIN_LIGHT_DIR[2] / norm)
        assert flat == pytest.approx(0.4789, abs=1e-3)

    def test_calibrated_town_screenshot(self, m04_game: main_module.Game) -> None:
        """对焦城镇建筑群 → uat_t58 截图（人工终审 = muted 色调 + 低角度长影子）。"""
        game = m04_game
        r: Renderer3D = game.renderer
        assert isinstance(r, Renderer3D)
        build = r._decor_build
        assert build is not None
        building_batches = [b for b in build.batches if b.object_class == 1]
        assert building_batches, "m04 裁剪窗无建筑批"
        xs = np.concatenate([b.positions[:, 0] for b in building_batches])
        ys = np.concatenate([b.positions[:, 1] for b in building_batches])
        cx, cy = float(np.median(xs)), float(np.median(ys))
        game.camera.x = cx - game.screen.get_width() / 2
        game.camera.y = cy - game.screen.get_height() / 2
        for _ in range(2):
            main_module.run_frame(game, 1 / 60)
        img = pygame.transform.flip(
            pygame.image.frombuffer(r._gl.read_pixels(components=3), r._gl.size, "RGB"), False, True
        )
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        path = SCREENSHOT_DIR / "t58_calibrated_town.png"
        pygame.image.save(img, str(path))
        assert path.stat().st_size > 0
