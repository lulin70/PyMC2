"""T6-1 实时动态影 E2E（A1 shadow map 全链）：mc2_m04 战局 → create_game
true3d → 深度 pass 接入渲染序列 → 截图目检 + 结构钉。

像素级验证在 tests/unit/test_t61_true3d_shadow_map.py（确定性高台构局）；
本测试验证真链集成（pak 网格 + burnin + 深度 pass 同帧）与人工终审产物。
无真实资产或 GL 栈环境 skipif（CI 跳过；本地全量取证）。"""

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
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_t61"
FRAME_DT = 1 / 60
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


def save_screenshot(surface: pygame.Surface, name: str) -> Path:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SCREENSHOT_DIR / name
    pygame.image.save(surface, str(path))
    assert path.stat().st_size > 0
    return path


def _readback(renderer: Renderer3D) -> pygame.Surface:
    data = renderer._gl.read_pixels(components=3)  # type: ignore[union-attr]
    image = pygame.image.frombuffer(data, renderer._gl.size, "RGB")  # type: ignore[union-attr]
    return pygame.transform.flip(image, False, True)


@pytest.fixture()
def m04_game(screen: pygame.Surface) -> main_module.Game:
    """mc2_m04 战局（丘陵取景）→ create_game(projection="true3d") 全链。"""
    assert _REAL_ROOT is not None
    missions_dir = _REAL_ROOT / "Data" / "missions"
    mission = load_mission_pak(missions_dir / "mc2_m04.pak")
    water = load_mission_water(missions_dir / "mc2_m04.fit")
    built = build_battle_from_mission_pak(
        missions_dir / "mc2_m04.pak",
        missions_dir / "mc2_m04.fit",
        _REAL_ROOT / "Data" / "Objects" / "object2.pak",
    )
    pack = MC2AssetPack.load(_REAL_ROOT)
    assert pack is not None
    game = main_module.create_game(
        screen,
        service=built.service,
        asset_pack=pack,
        projection="true3d",
        mission_terrain=mission,
        water_params=water,
        mission_crop=built.crop_origin,
        mission_name="mc2_m04",
    )
    # 取景窗中央丘陵带（高程区——影子落点可见）
    game.camera.x = 20 * 32 - game.screen.get_width() / 2
    game.camera.y = 20 * 32 - game.screen.get_height() / 2
    return game


class TestT61ShadowMapE2E:
    """T6-1 DOD：真链深度 pass 生效 + 截图目检（人工终审产物）。"""

    def test_shadow_pass_active_full_chain(self, m04_game: main_module.Game) -> None:
        """结构钉：深度 pass 资源就绪 + light_vp 随 pak 网格计算 + 帧内已绘制
        + 分域采样（pak 会话地形关——burnin 官方影权威；机甲开——受影语义）。"""
        game = m04_game
        for _ in range(3):
            main_module.run_frame(game, FRAME_DT)
        renderer = game.renderer
        assert isinstance(renderer, Renderer3D)
        gl = renderer._gl
        assert gl is not None
        assert gl._shadow is not None, "深度 pass 未构建（GLScene._shadow None）"
        assert gl._shadow.light_vp is not None, "light_vp 未随 pak 网格计算"
        assert gl._shadow_drawn, "渲染序列未接入深度 pass（render_shadow_map 未调用）"
        assert gl._terrain_shadow_sampling is False, "pak 会话地形应关实时影采样（burnin 官方影权威）"

    def test_terrain_luma_variance_screenshot(self, m04_game: main_module.Game) -> None:
        """丘陵取景截图（影子明暗人工目检产物）+ 亮度方差结构钉（有明暗起伏）。"""
        game = m04_game
        for _ in range(3):
            main_module.run_frame(game, FRAME_DT)
        frame = _readback(game.renderer)
        assert save_screenshot(frame, "t61_shadow_hills.png").exists()
        raw = pygame.image.tobytes(frame, "RGB")
        arr = np.frombuffer(raw, dtype=np.uint8).reshape(frame.get_height(), frame.get_width(), 3)
        luma = arr.mean(axis=2)
        # 丘陵+官方烘焙字节+实时影叠加 → 明暗方差存在（全平亮度 = 链路失效信号）
        assert float(luma.std()) > 5.0, f"画面亮度无起伏（std={luma.std():.2f}——影子链路失效？）"

    def test_far_zoom_screenshot(self, m04_game: main_module.Game) -> None:
        """拉远截图（全域影子分布人工目检产物）。"""
        game = m04_game
        for _ in range(3):
            main_module.run_frame(game, FRAME_DT)
        for _ in range(60):
            main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(400, 300), button=5))
        main_module.run_frame(game, FRAME_DT)
        far_frame = _readback(game.renderer)
        assert save_screenshot(far_frame, "t61_shadow_far.png").exists()
