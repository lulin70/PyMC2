"""T-C 波资产级全面验收 E2E（MC2_ASSET_COLLECTION_PLAN §3 排序收官项）：真实包全
特性同框战局——官方地形纹理/terrace 高程/水域动画/道路/森林装饰/机甲精灵/walk 相位/
官方 Fall 倒地/官方烧灼/官方光标/官方面板 HUD/官方音效装载——top/iso 双投影截图
（docs/assets/uat_accept/）为人工对照终审底图。无真实资产环境 skipif。

对照清单（docs 留痕，终审逐项核对）：
- 地形：官方草地纹理连续铺贴 + 道路 overlay 十字 + 水域 4 帧动画 + terrace 崖壁；
- 单位：官方静态帧 16 朝向 + walk 相位 + Fall 官方帧（倒地中）+ 击毁残骸；
- 标记：官方 Cursor0 光标（移动目的地）+ 官方 Scorch（3×3 留痕带）；
- UI：buttonlayout1280 官方面板 + 槽位 HUD；
- 音频：SFX_EVENT_FILES 全 key 官方 wav 装载（dummy 静默）。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import (
    Faction,
    FireMode,
    Mech,
    Weapon,
)
from pymc2.domain.terrain_rules import default_road_tiles
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.infrastructure.mission_pak import MissionTerrain, TerrainGrid, TerrainTile
from pymc2.presentation.audio import SFX_EVENT_FILES
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.battle_service import BattleService

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_accept"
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


class StaticRng:
    """恒命中随机源（T-C1 E2E 同款）：开火/击毁确定性。"""

    def random(self) -> float:
        return 0.0

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


def _water_terrain() -> MissionTerrain:
    """水域带注入（W9 E2 同构）：行 5-7 water=True（iso cam(0,0) 视带上带）。"""
    rows = [
        tuple(TerrainTile(elevation=0.0, texture_id=None, terrain_type=None, water=5 <= row < 8) for _ in range(40))
        for row in range(40)
    ]
    return MissionTerrain(terrain=TerrainGrid(vertices_per_side=41, tiles=rows), objects=())


def _acceptance_battle(rng: object) -> tuple[BattleService, Mech]:
    """全特性同框战局（东半带布局，iso cam(0,0) 入镜）：

    - 玩家 3 机（px-01/02/03）+ 敌 2 机（ex-01/02），静态帧/walk 相位可见；
    - ex-02 单发歼灭靶（200 伤）→ Fall 官方倒地 + 残骸；
    - 水域行 5-7 / 道路十字 / 森林簇 / 弹坑 (24,12) 3×3 烧灼 / 丘陵 x27-29 terrace；
    - px-01 移动目标 (19,12) → 官方 Cursor0 光标。"""
    grid_rows = [[(3 if 27 <= col <= 29 and 8 <= row <= 14 else 2) for col in range(40)] for row in range(40)]
    battle = BattleService(elevation=main_module.MutableElevationGrid(grid_rows), rng=rng)  # type: ignore[arg-type]
    battle.road_tiles = default_road_tiles()
    battle.forest_tiles = frozenset({(17, 13), (18, 13), (19, 14), (18, 14)})
    for tile, uid, faction in (
        ((16, 9), "px-01", Faction.PLAYER),
        ((17, 10), "px-02", Faction.PLAYER),
        ((16, 11), "px-03", Faction.PLAYER),
        ((20, 9), "ex-01", Faction.ENEMY),
        ((21, 10), "ex-02", Faction.ENEMY),
    ):
        mech = Mech(
            uid,
            faction,
            tile[0] * 32 + 16.0,
            tile[1] * 32 + 16.0,
            weapon=Weapon("ppc" if faction is Faction.PLAYER else "mlaser", 200 if uid == "px-01" else 25, 420.0, 2.0),
        )
        mech.fire_mode = FireMode.HOLD
        battle.add_mech(mech)
    assert battle.elevation.crater((24, 12)) == 9  # 3×3 留痕 → 官方 Scorch overlay
    px01 = battle.get("px-01")
    assert px01 is not None
    px01.fire_mode = FireMode.FREE
    px01.move_to(19 * 32 + 16.0, 12 * 32 + 16.0)  # 移动目的地 → 官方光标帧
    battle.selected_ids = ["px-01", "px-02", "px-03"]
    return battle, px01


def _advance_mid_fall(game: main_module.Game) -> None:
    """推进至 Fall 中段（0.45s ≈ 27 帧）：官方倒地帧显著、残骸未落定。"""
    for _ in range(27):
        main_module.run_frame(game, FRAME_DT)


class TestAcceptanceFullFeature:
    """全特性同框验收（top/iso 双投影；人工对照终审底图）。"""

    def test_e1_top_full_feature_frame(self, screen: pygame.Surface) -> None:
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        rng = StaticRng()
        battle, px01 = _acceptance_battle(rng)
        game = main_module.create_game(
            screen, service=battle, asset_pack=pack, projection="top", mission_terrain=_water_terrain()
        )
        pygame.mouse.set_pos(SCREEN_CENTER)
        game.renderer.fall_enabled = True  # 2.20 组合根先例（W9 e4_2）
        # 官方面板 HUD（真实 buttonlayout1280）
        assert game.renderer._panel is not None  # noqa: SLF001 - 组合根装配观察
        # 单发歼灭 ex-02 → Fall 官方倒地（fire 事件官方音效路由；惰性就绪首触发于此）
        assert battle.fire_at("px-01", "ex-02") is True
        _advance_mid_fall(game)
        ex02 = battle.get("ex-02")
        assert ex02 is not None and not ex02.alive
        # 官方音效装载断言（惰性 _ensure_ready 已由 fire 事件触发）
        assert game.audio.enabled is True
        for key in SFX_EVENT_FILES:
            assert key in game.audio._sounds, f"官方音效未装载: {key}"
        assert px01.move_target == (19 * 32 + 16.0, 12 * 32 + 16.0)
        assert len(battle.elevation.crater_tiles) == 9  # 烧灼留痕（无 MISSILE 弹坑扰动）
        assert save_screenshot(game.screen, "accept_top_full.png").exists()

    def test_e2_iso_full_feature_frame(self, screen: pygame.Surface) -> None:
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        battle, px01 = _acceptance_battle(StaticRng())
        game = main_module.create_game(
            screen, service=battle, asset_pack=pack, projection="isometric", mission_terrain=_water_terrain()
        )
        pygame.mouse.set_pos(SCREEN_CENTER)
        game.renderer.fall_enabled = True
        assert battle.fire_at("px-01", "ex-02") is True
        _advance_mid_fall(game)
        assert game.audio.enabled is True
        assert save_screenshot(game.screen, "accept_iso_full.png").exists()
