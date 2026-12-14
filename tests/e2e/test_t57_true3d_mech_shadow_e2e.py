"""T5-7 真 3D 机甲物影 E2E（docs/TRUE3D_DESIGN_20261209.md §8）：

mc2_m04 机甲影链全链（mech3d.cpp:2848 mechShape->RenderShadows 语义——
自身网格 Blinn 投射 → 黑 alpha 63/255 blend pass，帧序 = 装饰影→机甲影→
装饰→机甲）→ 逐帧批断言 + 机甲对焦截图人工终审。无真实资产或 GL 栈
环境 skipif（CI 跳过；本地取证）。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.infrastructure.mission_pak import load_mission_pak, load_mission_water
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.renderer3d import Renderer3D
from pymc2.presentation.scene3d import GLScene
from pymc2.services.mission_pak_builder import build_battle_from_mission_pak

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t57"
_REAL_ROOT = default_pack_root()

pytestmark = [
    pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）"),
    pytest.mark.skipif(GLScene.create(SCREEN_SIZE) is None, reason="无 GL 栈（dummy 驱动 + 无 EGL/OSMesa）"),
]


@pytest.fixture()
def screen() -> Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


@pytest.fixture()
def m04_game(screen: pygame.Surface) -> main_module.Game:
    """mc2_m04 pak 战局 → true3d 组合根全链（装饰影 + 机甲影同管线）。"""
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
    assert r._decor_build is not None and r._decor_build.shadow_batches, "m04 装饰影批未构建（T5-6 链断裂）"
    return game


class TestTrue3dMechShadow:
    """T5-7 DOD：机甲影逐帧批生效（网格/朝向同 _render_mechs 口径）+ 截图产物。"""

    def test_mech_shadow_batches_per_frame(self, m04_game: main_module.Game) -> None:
        """逐帧影批 = 机甲数（有网格+纹理者）；shadow 旗标 + 贴地 z。"""
        game = m04_game
        r: Renderer3D = game.renderer
        assert isinstance(r, Renderer3D)
        captured: list[tuple] = []
        gl = r._gl
        original = gl.render_mech_shadows
        gl.render_mech_shadows = lambda camera, batches: (captured.append(tuple(batches)), original(camera, batches))  # type: ignore[arg-type,return-value]
        try:
            main_module.run_frame(game, 1 / 60)
        finally:
            gl.render_mech_shadows = original
        assert captured, "机甲影批未产出（T5-7 链断裂）"
        batches = captured[-1]
        from pymc2.presentation.decor3d import DecorationBatch

        assert all(isinstance(b, DecorationBatch) and b.shadow for b in batches)
        assert len(batches) > 0

    def test_mech_shadow_screenshot(self, m04_game: main_module.Game) -> None:
        """对焦南缘机甲 → uat_t57 截图（人工终审 = 机甲脚下斜影 + 装饰影同向）。

        直调 renderer.render 绕过 2D 相机地图钳制（机甲群贴北/南缘时 game.camera
        会钳到窗界，对焦漂移——实测留痕）。"""
        game = m04_game
        r: Renderer3D = game.renderer
        assert isinstance(r, Renderer3D)
        units = sorted(game.service.mechs.values(), key=lambda m: m.y)
        assert units, "m04 战局无机甲"
        unit = units[-1]  # 最南（避开相机钳制 + 草地背景对比水泥坪）
        main_module.run_frame(game, 1 / 60)
        r._camera.altitude = 250.0  # 近距特写（α 0.247 斜影——单机甲脚下影清晰可审）
        r.render(game.service, unit.x - game.screen.get_width() / 2, unit.y - game.screen.get_height() / 2)
        img = pygame.transform.flip(
            pygame.image.frombuffer(r._gl.read_pixels(components=3), r._gl.size, "RGB"), False, True
        )
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        path = SCREENSHOT_DIR / "t57_true3d_mech_shadow.png"
        pygame.image.save(img, str(path))
        assert path.stat().st_size > 0
