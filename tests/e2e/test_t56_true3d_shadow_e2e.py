"""T5-6 真 3D 物影 E2E（docs/TRUE3D_DESIGN_20261209.md §8）：

mc2_m04 pak 物影链全链（ini [TGLData] ShadowName → X.ase 影子网格 → Blinn
贴地投射 → 黑 alpha 63/255 blend pass）→ 影批构建/GL 上传断言 + 森林对焦
截图人工终审（官方 renderShadows 同帧序：地形→水→影→对象→机甲）。无真实
资产或 GL 栈环境 skipif（CI 跳过；本地取证）。"""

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
from pymc2.presentation.scene3d import GLScene
from pymc2.services.mission_pak_builder import build_battle_from_mission_pak

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t56"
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
    """mc2_m04 pak 战局（城镇：窗 (13,24)）→ true3d 组合根全链（含物影批）。"""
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
    build = r._decor_build
    assert build is not None and build.batches, "m04 对象批未构建（静态对象链断裂）"
    assert build.shadow_batches, "m04 物影批未构建（T5-6 链断裂）"
    return game


class TestTrue3dShadowChain:
    """T5-6 DOD：物影批全链生效（构建 + GL 上传）+ 森林对焦截图产物。"""

    def test_shadow_batches_uploaded(self, m04_game: main_module.Game) -> None:
        """影批构建 + GL 上传（m04 实测 26 影批 = 27 装饰类型 − 无影 CornerPipe）。"""
        game = m04_game
        r: Renderer3D = game.renderer
        assert isinstance(r, Renderer3D)
        build = r._decor_build
        assert build is not None
        assert len(build.shadow_batches) == 26
        assert all(b.shadow for b in build.shadow_batches)
        assert len(r._gl._shadow_batches) == 26  # type: ignore[union-attr]  # GL 侧全量上传

    def test_shadow_screenshot(self, m04_game: main_module.Game) -> None:
        """对焦树群质心 → uat_t56 截图（人工终审 = 树影贴地 + 光向一致偏移）。"""
        game = m04_game
        r: Renderer3D = game.renderer
        assert isinstance(r, Renderer3D)
        build = r._decor_build
        assert build is not None
        tree_shadows = [b for b in build.shadow_batches if b.object_class == 0]
        assert tree_shadows, "m04 窗内无树影批（T5-6 链断裂）"
        xs = np.concatenate([b.positions[:, 0] for b in tree_shadows])
        ys = np.concatenate([b.positions[:, 1] for b in tree_shadows])
        cx, cy = float(np.median(xs)), float(np.median(ys))
        game.camera.x = cx - game.screen.get_width() / 2
        game.camera.y = cy - game.screen.get_height() / 2
        r._camera.altitude = 400.0  # 拉近（影子细斜条 α0.247——缺省远距过微弱难人工终审）
        for _ in range(2):
            main_module.run_frame(game, 1 / 60)
        img = pygame.transform.flip(
            pygame.image.frombuffer(r._gl.read_pixels(components=3), r._gl.size, "RGB"), False, True
        )
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        path = SCREENSHOT_DIR / "t56_true3d_shadows.png"
        pygame.image.save(img, str(path))
        assert path.stat().st_size > 0
