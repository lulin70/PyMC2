"""W5 行走动画 e2e：fixture 资产包（合成 TestMechWalk.ase）跑真实战局切片（E1-E3）。

端到端管线（真 MC2 资产零入库）：create_game 接线（R12-A 官方映射 werewolf → WerewolfWalk.ase 行走帧）
→ 移动中相位帧序列可辨（≥4 帧，dummy 无头下相位时钟以 monkeypatch 确定性驱动——
wall-clock 相位在无头快放下的时序不可断言，真实时间驱动语义由 FR-2.4 纯函数单测覆盖）
→ 到达后静止帧恒等（回归钉）→ top/isometric 双模式 → 40 单位同屏 30 FPS 基线。
截图存 docs/assets/uat_w5/。
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from helpers.ase_fixture import write_arrow_ase, write_arrow_texture, write_walk_ase
from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.infrastructure.mc2_assets import MC2AssetPack
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.battle_service import BattleService, create_m2_battle

SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_w5"
SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
# px-01 出生 tile (6,10) 中心 (208,336)（P4 切片同款坐标）。
PX01_CENTER = (208, 336)
# fixture 采样组：相位 [0,0,1,1,1,2,2,3] → 组代表相位 0/2/5/7 = 4 个可辨相位组。
DISTINCT_PHASES = (0, 2, 5, 7)


class SequenceRng:
    """交替随机源（P4 切片同款）：开火恒命中、部位恒非致死，隔离交战节奏干扰。"""

    def __init__(self) -> None:
        self._values = (0.0, 0.5)
        self._index = 0

    def _next(self) -> float:
        value = self._values[self._index % len(self._values)]
        self._index += 1
        return value

    def random(self) -> float:
        return self._next()

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


def make_walk_pack(tmp_path: Path) -> MC2AssetPack:
    """行走帧 fixture pack：WerewolfWalk.ase（动画）+ Werewolf.ase（静态帧）+ 紫纹理。"""
    root = tmp_path / "walk"
    write_walk_ase(root / "Data" / "TGL" / "WerewolfWalk.ase")
    write_arrow_ase(root / "Data" / "TGL" / "Werewolf.ase")
    write_arrow_texture(root / "Data" / "TGL" / "128" / "WerewolfRGB.tga")
    pack = MC2AssetPack.load(root)
    assert pack is not None
    return pack


@pytest.fixture()
def walk_game(tmp_path: Path) -> Iterator[main_module.Game]:
    """dummy 驱动战局 + 行走帧 fixture pack（isometric：M2 观感主模式）。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    service: BattleService = create_m2_battle(rng=SequenceRng())
    yield main_module.create_game(screen, service=service, asset_pack=make_walk_pack(tmp_path), projection="isometric")
    pygame.quit()


def save_screenshot(screen: pygame.Surface, name: str) -> Path:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SCREENSHOT_DIR / name
    pygame.image.save(screen, str(path))
    assert path.stat().st_size > 0
    return path


def snap(screen: pygame.Surface) -> bytes:
    return pygame.image.tobytes(screen, "RGB")


def test_e1_isometric_walk_frame_sequence(walk_game: main_module.Game, monkeypatch: pytest.MonkeyPatch) -> None:
    """E1：isometric 移动中 ≥4 可辨帧（FR-2.3）+ 行走帧渲染生效 + 截图。"""
    game = walk_game
    px = game.service.get("px-01")
    assert px is not None
    main_module.run_frame(game, 1 / 60)  # 开局自动交战（朝向/渲染链暖机）
    game.service.move_mech("px-01", float(PX01_CENTER[0] + 164), float(PX01_CENTER[1]))
    main_module.run_frame(game, 1 / 30)
    assert px.move_target is not None  # 移动中（164px @81.6px/s ≈ 2s 窗口）

    captures: list[bytes] = []
    # M2 四轮（原版 zoom 档）：iso 可视域 ≈8×10 tile——相机对准 px-01 世界位居中渲染。
    cam_x, cam_y = PX01_CENTER[0] - WINDOW_WIDTH_PX / 2, PX01_CENTER[1] - WINDOW_HEIGHT_PX / 2
    for phase in DISTINCT_PHASES:  # 确定性相位驱动（无头快放 wall-clock 不可断言）
        monkeypatch.setattr(game.renderer, "_walk_phase", lambda phase=phase: phase)
        game.renderer.render(game.service, cam_x, cam_y)
        captures.append(snap(game.screen))
    distinct = len(set(captures))
    assert distinct >= 4  # FR-2.3：cycle 内 ≥4 可辨帧
    assert px.heading == 4  # 东移 → 东桶（朝向帧选桶口径不变；16 桶口径）
    saved = save_screenshot(game.screen, "walk_iso_moving.png")
    assert saved.exists()


def test_e2_top_mode_moving_vs_static(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """E2：top 模式移动帧差 >0、静止帧恒等（FR-2.1/4.1 回归钉）+ 截图。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    service: BattleService = create_m2_battle(rng=SequenceRng())
    game = main_module.create_game(screen, service=service, asset_pack=make_walk_pack(tmp_path))  # 缺省 top
    try:
        px = game.service.get("px-01")
        assert px is not None
        assert not game.renderer.is_isometric
        game.service.move_mech("px-01", float(PX01_CENTER[0]), 500.0)  # 正南
        main_module.run_frame(game, 1 / 30)
        assert px.move_target is not None
        frames: list[bytes] = []
        for phase in (0, 2):  # 组 0 vs 组 1（可辨帧对）
            monkeypatch.setattr(game.renderer, "_walk_phase", lambda phase=phase: phase)
            game.renderer.render(game.service, 0.0, 0.0)
            frames.append(snap(game.screen))
        assert frames[0] != frames[1]  # 移动帧差 >0
        assert save_screenshot(game.screen, "walk_top_moving.png").exists()

        for _ in range(120):  # 走完 164px（≤2s @1/30 步进）到到达吸附
            main_module.run_frame(game, 1 / 30)
            if px.move_target is None:
                break
        assert px.move_target is None
        monkeypatch.setattr(game.renderer, "_walk_phase", lambda: 0)
        # 静止后精灵级恒等：_unit_sprite 回落 heading 帧（全屏逐字节钉由集成 I2/I4 承担——
        # 真实战局全屏含弹丸/血条动态，不可作恒等断言面）
        sprite = game.renderer._unit_sprite(px)
        assert sprite is not None
        ref_root = tmp_path / "w5-ref"  # 参考包：同 fixture 静态帧（仅字节对照）
        write_arrow_ase(ref_root / "Data" / "TGL" / "Werewolf.ase")
        write_arrow_texture(ref_root / "Data" / "TGL" / "128" / "WerewolfRGB.tga")
        ref_pack = MC2AssetPack.load(ref_root)
        assert ref_pack is not None
        heading = ref_pack.scaled_mech_heading_sprite("px-01", px.heading, sprite.get_width())
        assert heading is not None
        assert pygame.image.tobytes(sprite, "RGBA") == pygame.image.tobytes(heading, "RGBA")
    finally:
        pygame.quit()


def test_e3_mass_moving_30fps_baseline(tmp_path: Path) -> None:
    """E3：40 单位同屏移动渲染 100 帧平均帧时 ≤33ms（FR-3.2 30 FPS 基线）+ 截图。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    service = BattleService()
    for index in range(40):
        faction = Faction.PLAYER if index % 2 == 0 else Faction.ENEMY
        x, y = 100.0 + (index % 10) * 100.0, 100.0 + (index // 10) * 120.0
        mech = Mech(f"px-{index:02d}", faction, x, y, weapon=Weapon("ppc", 25, 420.0, 2.0))
        service.add_mech(mech)
        mech.move_to(x + 60.0, y + 40.0)  # 全员移动中（walk 帧路径）
    game = main_module.create_game(screen, service=service, asset_pack=make_walk_pack(tmp_path))
    main_module.run_frame(game, 1 / 30)  # 暖机（首帧含 lazy bake）
    durations: list[float] = []
    for _ in range(100):
        start = time.perf_counter()
        game.renderer.render(game.service, 0.0, 0.0)
        durations.append(time.perf_counter() - start)
    average_ms = sum(durations) / len(durations) * 1000.0
    assert average_ms <= 33.0, f"avg frame {average_ms:.2f}ms > 33ms budget"
    assert save_screenshot(game.screen, "walk_mass_moving.png").exists()
