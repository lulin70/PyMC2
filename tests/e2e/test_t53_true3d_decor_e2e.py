"""T5-3/T5-3b 真 3D 场景对象 E2E（docs/TRUE3D_DESIGN_20261209.md §8）：

mc2_m04 pak 静态对象链全链（packet 1 ObjPlacement → object2.pak 类型表 →
Data/TGL ASE mesh → TGL/128 diffuse 纹理 → per 纹理合批 → alpha test 直绘）
→ 树（T5-3）+ 建筑（T5-3b 多材质/旋转）批构建断言 + 城镇对焦截图人工终审
（m04 = 城镇任务：裁剪窗 (13,24) 69 建筑 + 树实测）。无真实资产或 GL 栈
环境 skipif（CI 跳过；本地取证）。"""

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
def m04_game(screen: pygame.Surface) -> main_module.Game:
    """mc2_m04 pak 战局（城镇：窗 (13,24) 69 建筑 + 树实测）→ true3d 组合根全链。"""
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
    assert r._decor_build is not None and r._decor_build.batches, "m04 对象批未构建（静态对象链断裂）"
    return game


class TestTrue3dDecorChain:
    """T5-3/T5-3b DOD：树+建筑批全链生效（构建计数 + GL 上传）+ 截图产物。"""

    def test_decor_batches_uploaded(self, m04_game: main_module.Game) -> None:
        """对象批构建 + GL 上传（m04 实测 391 实例 / 27 类型 / 27 批）。"""
        game = m04_game
        r: Renderer3D = game.renderer
        assert isinstance(r, Renderer3D)
        build = r._decor_build
        assert build is not None
        assert build.instance_count == 391
        assert build.type_count == 27
        assert len(build.batches) == 27
        assert len(r._gl._decor_batches) == 27  # type: ignore[union-attr]  # GL 侧全量上传

    def test_decor_screenshot(self, m04_game: main_module.Game) -> None:
        """对焦最大建筑批质心 → uat_t53 截图（人工终审 = 城镇建筑群 + 森林贴地）。"""
        game = m04_game
        r: Renderer3D = game.renderer
        assert isinstance(r, Renderer3D)
        build = r._decor_build
        assert build is not None
        building_batches = [b for b in build.batches if b.object_class == 1]
        assert building_batches, "m04 裁剪窗无建筑批（T5-3b 链断裂）"
        # 对焦建筑群中位数位（城镇中心——多建筑同框）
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
        path = SCREENSHOT_DIR / "t53b_true3d_buildings.png"
        pygame.image.save(img, str(path))
        assert path.stat().st_size > 0
