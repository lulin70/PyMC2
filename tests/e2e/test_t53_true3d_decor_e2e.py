"""T5-3 真 3D 场景对象 E2E（docs/TRUE3D_DESIGN_20261209.md §8/T5-3）：

mc2_m05 pak 静态对象链全链（packet 1 ObjPlacement → object2.pak 类型表 →
Data/TGL ASE 交叉 quad mesh → A_TreeClump alpha 纹理 → per 纹理合批 →
alpha test 直绘）→ 批构建断言 + 截图人工终审（m05 = 4161 棵树实测，
裁剪窗 (0,0) 437 棵）。无真实资产或 GL 栈环境 skipif（CI 跳过；本地取证）。"""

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
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t53"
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
def m05_game(screen: pygame.Surface) -> main_module.Game:
    """mc2_m05 pak 战局 → true3d 组合根全链（对焦树簇：窗内树 tile 质心）。"""
    assert _REAL_ROOT is not None
    missions_dir = _REAL_ROOT / "Data" / "Missions"
    built = build_battle_from_mission_pak(
        missions_dir / "mc2_m05.pak",
        missions_dir / "mc2_m05.fit",
        _REAL_ROOT / "Data" / "Objects" / "object2.pak",
    )
    pack = MC2AssetPack.load(_REAL_ROOT)
    assert pack is not None
    game = main_module.create_game(
        screen,
        service=built.service,
        asset_pack=pack,
        projection="true3d",
        mission_terrain=load_mission_pak(missions_dir / "mc2_m05.pak"),
        water_params=load_mission_water(missions_dir / "mc2_m05.fit"),
        mission_crop=built.crop_origin,
    )
    r = game.renderer
    r._ensure_mesh()
    assert r._gl is not None and r._gl._decor_batches, "m05 树批未构建（静态对象链断裂）"
    return game


class TestTrue3dDecorChain:
    """T5-3 DOD：树批全链生效（构建计数 + GL 上传）+ 截图产物。"""

    def test_decor_batches_uploaded(self, m05_game: main_module.Game) -> None:
        """树批构建 + GL 上传（4 类型批——tc1_1..4 实测）。"""
        game = m05_game
        r: Renderer3D = game.renderer
        assert isinstance(r, Renderer3D)
        batches = r._gl._decor_batches  # type: ignore[union-attr]
        assert len(batches) == 4
        face_total = sum(batch.face_count for batch in batches)
        # 窗内 437 棵 × 15 面量级（TC1_* 每棵 15 面）
        assert face_total >= 437 * 10, f"树面数异常：{face_total}"

    def test_decor_screenshot(self, m05_game: main_module.Game) -> None:
        """对焦树簇渲染 → uat_t53 截图（人工终审 = 森林树冠/树干可见贴地）。"""
        game = m05_game
        r: Renderer3D = game.renderer
        assert isinstance(r, Renderer3D)
        # 对焦窗内树实例质心（decor3d 合批 positions 世界 px 直读）
        build = r._decor_build
        assert build is not None and build.instance_count > 0
        xs = np.concatenate([b.positions[:, 0] for b in build.batches])
        ys = np.concatenate([b.positions[:, 1] for b in build.batches])
        game.camera.x = float(xs.mean()) - game.screen.get_width() / 2
        game.camera.y = float(ys.mean()) - game.screen.get_height() / 2
        for _ in range(2):
            main_module.run_frame(game, 1 / 60)
        img = pygame.transform.flip(
            pygame.image.frombuffer(r._gl.read_pixels(components=3), r._gl.size, "RGB"), False, True
        )
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        path = SCREENSHOT_DIR / "t53_true3d_decor.png"
        pygame.image.save(img, str(path))
        assert path.stat().st_size > 0
