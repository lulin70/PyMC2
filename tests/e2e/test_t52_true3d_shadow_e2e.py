"""T5-2 真 3D 官方阴影 E2E（docs/TRUE3D_DESIGN_20261209.md §8/T5-2）：

mc2_m05 pak shadow 字节链全链（PostcompVertex.shadow@30 → mesh shadow_tiles →
shader lambert 钳制 0.2，quad.cpp:788-792 直源）→ A/B 亮度对照（阴影 on <
off）+ 截图人工终审（m05 = 阴影最密任务，4297 阴影顶点实测）。
无真实资产或 GL 栈环境 skipif（CI 跳过；本地全量取证）。"""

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
from pymc2.presentation.scene3d import TERRAIN_TILE_PX, GLScene
from pymc2.services.mission_pak_builder import build_battle_from_mission_pak

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t52"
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
    """mc2_m05 pak 战局（阴影最密：4297 阴影顶点实测）→ true3d 组合根全链。"""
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
    assert r._mesh is not None and r._mesh.shadow_tiles, "m05 裁剪窗无阴影 tile（数据链断裂）"
    # 对焦阴影簇
    cols = [c for c, _row in r._mesh.shadow_tiles]
    rows = [row for _c, row in r._mesh.shadow_tiles]
    game.camera.x = sum(cols) / len(cols) * TERRAIN_TILE_PX - game.screen.get_width() / 2
    game.camera.y = sum(rows) / len(rows) * TERRAIN_TILE_PX - game.screen.get_height() / 2
    return game


def _brightness(renderer: Renderer3D) -> float:
    """整帧渲染 → 全帧 RGB 均值（阴影亮度对照口径；HUD 面板两态等量稀释）。"""
    main_module.run_frame(renderer._game_ref, 1 / 60) if hasattr(renderer, "_game_ref") else None
    data = renderer._gl.read_pixels(components=3)  # type: ignore[union-attr]
    image = pygame.image.frombuffer(data, renderer._gl.size, "RGB")
    return float(pygame.surfarray.array3d(image).mean())


def save_screenshot(surface: pygame.Surface, name: str) -> Path:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SCREENSHOT_DIR / name
    pygame.image.save(surface, str(path))
    assert path.stat().st_size > 0
    return path


class TestTrue3dShadowChain:
    """T5-2 DOD：shadow 字节链生效（A/B 亮度）+ 全管线不炸 + 截图产物。"""

    def test_shadow_darkens_terrain_ab(self, m05_game: main_module.Game) -> None:
        """阴影 on < off（A/B 重传 VAO 同几何对照；官方钳制 0.2 → 亮度比 <1）。"""
        game = m05_game
        r = game.renderer
        assert isinstance(r, Renderer3D)

        def render_mean() -> float:
            main_module.run_frame(game, 1 / 60)
            img = pygame.transform.flip(
                pygame.image.frombuffer(r._gl.read_pixels(components=3), r._gl.size, "RGB"), False, True
            )
            return float(pygame.surfarray.array3d(img).mean())

        for _ in range(2):
            main_module.run_frame(game, 1 / 60)
        on = render_mean()
        # A/B：清空阴影 → 仅重传 VAO（mesh 几何/纹理不变，唯一差异 = in_shadow）
        r._mesh.shadow_tiles = frozenset()
        r._upload_terrain()
        off = render_mean()
        assert on < off, f"阴影未生效（on={on:.1f} >= off={off:.1f}）"
        # 恢复官方数据态并截图（人工终审产物）
        r._ensure_mesh()
        main_module.run_frame(game, 1 / 60)
        img = pygame.transform.flip(
            pygame.image.frombuffer(r._gl.read_pixels(components=3), r._gl.size, "RGB"), False, True
        )
        assert save_screenshot(img, "t52_true3d_shadow.png").exists()

    def test_shadow_tiles_from_pak_data(self, m05_game: main_module.Game) -> None:
        """阴影 tile 集直源 pak（m05 全图 510 阴影 tile，裁剪窗子集非空）。"""
        mission = load_mission_pak(_REAL_ROOT / "Data" / "Missions" / "mc2_m05.pak")  # type: ignore[attr-defined]
        total = sum(1 for row_tiles in mission.terrain.tiles for tile in row_tiles if tile.shadow)
        assert total >= 400, f"m05 阴影 tile 全图 {total}（官方 4297 顶点 → 主顶点 tile 数应 ≥400）"
