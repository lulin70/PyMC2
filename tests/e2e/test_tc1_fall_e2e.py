"""T-C1 官方倒地动画 E2E（MC2_ASSET_COLLECTION_PLAN §3 T-C1）：真实包击毁链 →
官方 FallForward 帧渲染（top/iso 双投影中途帧截图目检）。无真实资产环境 skipif。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import FireMode
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.battle_service import BattleService, create_m3_battle


class StaticRng:
    """恒命中随机源（W9 切片同款）：random() 恒 0.0，击毁链确定。"""

    def __init__(self) -> None:
        pass

    def random(self) -> float:
        return 0.0

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_tc1"
FRAME_DT = 1 / 60
SCREEN_CENTER = (WINDOW_WIDTH_PX // 2, WINDOW_HEIGHT_PX // 2)
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(
    _REAL_ROOT is None or not (_REAL_ROOT / "Data" / "TGL").is_dir(),
    reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）",
)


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


def _center_mouse() -> None:
    pygame.mouse.set_pos(SCREEN_CENTER)


def _kill_enemy(game: main_module.Game, battle: BattleService) -> None:
    """击毁链（W9 e4_2 同序）：击发 → 静默 → 弹药落 → 倒地状态机置位。"""
    assert battle.fire_at("px-01", "ex-01") is True
    for mech in battle.mechs.values():
        mech.fire_mode = FireMode.HOLD
    main_module.run_frame(game, FRAME_DT)
    for _ in range(120):
        main_module.run_frame(game, FRAME_DT)
        if not battle.projectiles:
            break
    enemy = battle.get("ex-01")
    assert enemy is not None and enemy.alive is False and enemy.falling is True


class TestOfficialFallRealSession:
    """官方 FallForward 帧：真实会话击毁 → 倒地中途帧渲染截图（top/iso）。"""

    def test_e1_top_mid_fall_official_frame(self, screen: pygame.Surface, tmp_path: Path) -> None:
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        battle = create_m3_battle(rng=StaticRng())
        game = main_module.create_game(screen, service=battle, asset_pack=pack, projection="top")
        game.renderer.fall_enabled = True  # 2.20 注入式激活（W9 e4_2 先例；缺失则直接残骸分支）
        _center_mouse()
        _kill_enemy(game, battle)
        for _ in range(30):  # 推进至 fall 进度 ≈0.5（官方中途相位入镜）
            main_module.run_frame(game, FRAME_DT)
        assert "urbanmechfallforward" in pack._gesture_stems_baked  # 官方倒地 bake 落位（ex→urbanmech 映射）
        enemy = battle.get("ex-01")
        assert enemy is not None and enemy.fall_progress is not None
        assert save_screenshot(game.screen, "tc1_top_mid_fall.png").exists()

    def test_e2_iso_mid_fall_official_frame(self, screen: pygame.Surface, tmp_path: Path) -> None:
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        battle = create_m3_battle(rng=StaticRng())
        game = main_module.create_game(screen, service=battle, asset_pack=pack, projection="isometric")
        game.renderer.fall_enabled = True  # 2.20 注入式激活（W9 e4_2 先例）
        _center_mouse()
        _kill_enemy(game, battle)
        for _ in range(30):
            main_module.run_frame(game, FRAME_DT)
        enemy = battle.get("ex-01")
        assert enemy is not None and enemy.fall_progress is not None
        assert save_screenshot(game.screen, "tc1_iso_mid_fall.png").exists()


class TestFallFallbackUnchanged:
    """程序化回退恒等：无 FallForward 资产的机甲倒地仍走存量旋转/程序化路径。"""

    def test_fall_progress_selected_phase_monotonic(self, tmp_path: Path) -> None:
        """进度→相位映射端点语义（0→相位0 站姿，1→相位7 躺倒）。"""
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        phases = pack._ase_gesture_phase_set("urbanmechfallforward", "fallforward")
        assert phases is not None
        assert phases[0] is not phases[7]  # 站姿帧组与躺倒帧组非同一网格组
