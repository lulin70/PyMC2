"""P3 内容驱动 e2e：合成 .pak 构建真实战局（内容驱动战局切片，docs/P3_DESIGN_20261121.md §4）。

fixture .pak（60 顶点图 + 西北角丘陵 + .fit 布置玩家双机甲/敌方载具 + pak 静态炮塔）：
terrace 高程渲染生效 → 敌方指挥官令载具推进 → 玩家推进进炮塔射程守卫开火 → 全歼
victory 结算。SequenceRng（交替 0.0/0.5）：开火恒命中、部位恒非 CT（部位随机不影响
载具/炮塔整体 HP 口径）。截图存 docs/assets/uat_p3/。真实官方 .pak 观感由用户真机
确认（--mission-pak 缓存路径）。

tile 约定：本文件 tile 元组 = (col, row)（与 tile_world(col, row) 同序）。
"""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from helpers.pak_fixture import (
    make_mission_fit_text,
    make_object_types_pak,
    make_objects_blob,
    make_pak,
    make_terrain_blob,
    tile_world,
)
from pymc2.domain.entities.mech import Faction
from pymc2.domain.entities.turret import Turret
from pymc2.domain.entities.vehicle import Vehicle
from pymc2.domain.orders.tactical_order import OrderOrigin, OrderType, TacticalOrder
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.ai_commander import AiCommander
from pymc2.services.mission_pak_builder import build_battle_from_mission_pak

SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_p3"
SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)

PLAYER_COLOR = (70, 130, 230)
ENEMY_COLOR = (210, 70, 60)

Z = 4  # PacketStorageType.ZLIB int 值
MECH, VEHICLE, TURRET_CLASS = 2, 3, 21

# 战场布置（MC2 tile (col, row)，60 顶点图 → 59 tile；单位质心窗 origin (0, 7)）：
# 丘陵在 tile rows/cols 2..10（战区外 ≥10 tile），战区全平 → LOS 通、terrace 渲染生效。
# 载具初始在双方武器射程外（512px > 400）：AI 指挥官按 DESTROY_OBJECT 先接近再打。
PLAYER_TILES = ((20, 20), (22, 20))  # (col, row)
ENEMY_VEHICLE_TILE = (36, 20)
ENEMY_TURRET_TILE = (30, 21)
HILL_RANGE = range(2, 11)  # 丘陵 tile 区（rows/cols 2..10，窗口内、战区外）


def _hilly_elevations(side: int = 60) -> list[list[float]]:
    """基底 100m + 西北角圆丘（tile 2..10 渐升至 400m）：非平地形但战区高差为 0。"""
    rows = [[100.0 for _ in range(side)] for _ in range(side)]
    for r in HILL_RANGE:
        for c in HILL_RANGE:
            rows[r][c] = 100.0 + 300.0 * (1.0 - (max(r - 2, c - 2) / 8.0))
    return rows


class SequenceRng:
    """交替随机源：开火判定 0.0（恒命中）、部位判定 0.5（恒非 CT）。"""

    def __init__(self) -> None:
        self._values = (0.0, 0.5)
        self._index = 0

    def random(self) -> float:
        value = self._values[self._index % len(self._values)]
        self._index += 1
        return value

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


def _build_fixture_battle(tmp_path: Path):
    """合成任务目录（Missions/tut03.pak+.fit + Objects/object2.pak）→ pak 战局。"""
    missions = tmp_path / "Data" / "Missions"
    objects_dir = tmp_path / "Data" / "Objects"
    missions.mkdir(parents=True)
    objects_dir.mkdir(parents=True)
    (objects_dir / "object2.pak").write_bytes(
        make_object_types_pak([(10, (MECH, "Thor")), (11, (VEHICLE, "Centipede")), (12, (TURRET_CLASS, "SRMTurret"))])
    )
    parts = [
        (1, 10, *tile_world(*PLAYER_TILES[0]), 180.0, 0, True, True),  # 玩家机甲 1
        (2, 10, *tile_world(*PLAYER_TILES[1]), 180.0, 0, True, True),  # 玩家机甲 2
        (3, 11, *tile_world(*ENEMY_VEHICLE_TILE), 0.0, 1, False, True),  # 敌方载具
    ]
    pak_objects = [(12, *tile_world(*ENEMY_TURRET_TILE), 100.0, 90.0, 0, -1, -1)]  # 中立炮塔 → ENEMY 守卫
    (missions / "tut03.pak").write_bytes(
        make_pak([(Z, make_terrain_blob(_hilly_elevations())), (Z, make_objects_blob(pak_objects))])
    )
    (missions / "tut03.fit").write_text(make_mission_fit_text(parts), encoding="utf-8")
    return build_battle_from_mission_pak(
        missions / "tut03.pak", missions / "tut03.fit", objects_dir / "object2.pak", rng=SequenceRng()
    )


def save_screenshot(screen: pygame.Surface, name: str) -> Path:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SCREENSHOT_DIR / name
    pygame.image.save(screen, str(path))
    assert path.stat().st_size > 0
    return path


def _tile_px(tile: tuple[int, int], crop_origin: tuple[int, int] = (0, 0)) -> tuple[float, float]:
    """MC2 tile (col, row) → PyMC2 像素坐标（裁剪窗 origin 平移后取 tile 中心）。"""
    return ((tile[0] - crop_origin[1]) * 32 + 16.0, (tile[1] - crop_origin[0]) * 32 + 16.0)


@pytest.fixture()
def pak_game(tmp_path: Path) -> Iterator[tuple[main_module.Game, object]]:
    """合成 .pak 战局 + 敌方指挥官（dispatcher 由 create_game 接线）。"""
    pygame.init()
    try:
        screen = pygame.display.set_mode(SCREEN_SIZE)
        result = _build_fixture_battle(tmp_path)
        assert result.units_placed == 4  # 2 机甲 + 1 载具 + 1 炮塔
        assert result.skipped_units == ()
        assert not result.service.elevation.is_flat()  # 丘陵量化生效（terrace 渲染前提）
        assert result.crop_origin == (0, 0)  # 四台候选全在 tile 20..36×20..21（跨度 < 40）→ 首窗 (0,0)
        game = main_module.create_game(screen, service=result.service, commander=AiCommander(Faction.ENEMY))
        yield game, result
    finally:
        pygame.quit()


def test_p3_mission_pak_slice(pak_game: tuple[main_module.Game, object]) -> None:
    """切片：内容驱动战局 → terrace 渲染 → 载具推进 → 炮塔守卫开火 → 全歼 victory。"""
    game, result = pak_game
    service = game.service
    origin = result.crop_origin
    saved: list[Path] = []
    units = service.mechs
    player1 = units["thor-01"]
    player2 = units["thor-02"]
    vehicle = units["centipede-03"]
    turret = units["turret-00"]
    assert isinstance(vehicle, Vehicle) and vehicle.mobile
    assert isinstance(turret, Turret) and not turret.mobile
    assert player1.faction is Faction.PLAYER
    assert vehicle.faction is Faction.ENEMY and turret.faction is Faction.ENEMY  # 中立炮塔按 ENEMY 守卫

    # --- 步骤 1：内容驱动布置 + terrace 渲染（高程非平、阵营色实体像素断言）---
    main_module.run_frame(game, 1 / 60)
    assert service.elevation.elevation_at(player1.tile) == 0  # 战区全平（LOS/爬升不受扰）
    expected_px = _tile_px(PLAYER_TILES[0], origin)
    assert (int(player1.x), int(player1.y)) == (int(expected_px[0]), int(expected_px[1]))
    assert game.screen.get_at((int(player1.x), int(player1.y)))[:3] == PLAYER_COLOR
    assert game.screen.get_at((int(turret.x), int(turret.y)))[:3] == ENEMY_COLOR
    saved.append(save_screenshot(game.screen, "01_pak_battle_terrain.png"))

    # --- 步骤 2：敌方指挥官令载具推进接敌（x 递减；炮塔固守原地）---
    spawn_x = vehicle.x
    advanced = False
    for _ in range(120):
        main_module.run_frame(game, 0.05)
        if vehicle.x < spawn_x:
            advanced = True
            break
    assert advanced, "敌方指挥官应下令载具接近（载具可移动语义）"
    assert turret.x == _tile_px(ENEMY_TURRET_TILE, origin)[0]  # 炮塔固守
    main_module.run_frame(game, 1 / 60)
    saved.append(save_screenshot(game.screen, "02_enemy_vehicle_advance.png"))

    # --- 步骤 3：玩家推进进炮塔射程——守卫开火（自动交战泛化路径）---
    move_order = TacticalOrder(
        order_type=OrderType.MOVE_TO_POINT,
        unit_ids=("thor-02",),
        origin=OrderOrigin.PLAYER,
        target_tile=(26, 21),  # tile (col=26, row=21)：进炮塔射程（132px < 400）
        target_unit_id=None,
    )
    assert game.dispatcher.dispatch(move_order, service)
    turret_fired = False
    for _ in range(400):
        main_module.run_frame(game, 0.05)
        if any(p.attacker_id == "turret-00" for p in service.projectiles):
            turret_fired = True  # 进入炮塔射程瞬间守卫开火
            break
        if player2.move_target is None:
            break
    assert turret_fired, "玩家进入炮塔射程后应自动开火（守卫语义，内容驱动战局同 P2）"
    main_module.run_frame(game, 1 / 60)
    saved.append(save_screenshot(game.screen, "03_turret_guard_fire.png"))

    # --- 步骤 4：全歼敌方 → victory（无脚本：MissionChain 谓词直判）---
    for _ in range(2400):
        main_module.run_frame(game, 0.05)
        if main_module.MissionChain.is_victory(service):
            break
    assert main_module.MissionChain.is_victory(service)
    assert not vehicle.alive and not turret.alive
    assert player1.alive and player2.alive  # 双玩家机甲幸存（战力优势 + 恒命中随机源）
    main_module.run_frame(game, 1 / 60)
    game.renderer.draw_settlement_overlay("MISSION ACCOMPLISHED", ("TUT03 PAK BATTLE", "PRESS ENTER TO CONTINUE"))
    saved.append(save_screenshot(game.screen, "04_pak_victory_settlement.png"))

    # --- 验收留痕：4 张截图全部落盘 ---
    assert len(saved) == 4
    assert all(p.exists() and p.stat().st_size > 0 for p in saved)


def test_pak_battle_movement_on_quantized_grid(pak_game: tuple[main_module.Game, object]) -> None:
    """内容驱动战局的移动链路：玩家机甲在量化高程网格上正常行进（爬升规则 + 让路无回归）。"""
    game, _result = pak_game
    service = game.service
    player1 = service.get("thor-01")
    assert player1 is not None
    assert service.elevation.elevation_at((16, 16)) == 0  # 目标 tile 在战区（高程 0，爬升合法）
    order = TacticalOrder(
        order_type=OrderType.MOVE_TO_POINT,
        unit_ids=("thor-01",),
        origin=OrderOrigin.PLAYER,
        target_tile=(16, 16),
        target_unit_id=None,
    )
    assert game.dispatcher.dispatch(order, service)
    for _ in range(400):
        main_module.run_frame(game, 0.05)
        if player1.move_target is None:
            break
    assert player1.move_target is None
    assert player1.tile == (16, 16)


# ------------------------------------------------------------------ T-B D5：pak 会话简报接线


_BRIEFING_BG = (16, 20, 26)  # briefing 区块配色（私有常量不 import——集成 I4 先例）
_BRIEFING_BORDER = (110, 118, 128)


class _FastClock:
    """零等待时钟（测试提速）：tick 恒返 16.67ms（不节流，dt 走 run_frame 上限）。"""

    def tick(self, _fps: int) -> float:
        return 16.67


def test_pak_session_briefing_confirm_into_battle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """T-B D5：mission-pak 会话开局简报（_run_mission_pak_session 生产入口端到端）——
    三区块呈现（e4_5 同款像素探针 + 数据断言）→ RETURN 确认进战斗 → 玩家推进进
    射程自动交战 → 全歼 victory 结算（R7 防御待机：敌方不再主动接敌）。
    SequenceRng 注入构建器（恒命中确定性战局，P3 切片同口径）。"""
    pygame.init()
    try:
        _run_pak_session_briefing(tmp_path, monkeypatch)
    finally:
        pygame.quit()


def _run_pak_session_briefing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """pak 会话简报端到端主体（display 生命周期包裹）。"""
    screen = pygame.display.set_mode(SCREEN_SIZE)
    _build_fixture_battle(tmp_path)  # 合成任务目录（会话内重新构建，本调用验证 fixture 自身）
    missions = tmp_path / "Data" / "Missions"
    real_build = main_module.build_battle_from_mission_pak
    monkeypatch.setattr(
        main_module,
        "build_battle_from_mission_pak",
        lambda *args, **kwargs: real_build(*args, **{**kwargs, "rng": SequenceRng()}),
    )
    args = argparse.Namespace(
        mission_pak=missions / "tut03.pak", mc2_assets=None, demo=False, projection="top", fps=0
    )  # W13 --fps 直构补缺省（0=解锁）
    briefing_captured: list[tuple[pygame.Surface, object]] = []
    captured_at = [0]
    settle_posted = [False]
    frame_count = [0]
    advanced = [False]
    session_game: list[main_module.Game] = []
    real_run_frame = main_module.run_frame_fixed

    def _spy_run_frame(game: main_module.Game, elapsed: float) -> None:
        real_run_frame(game, elapsed)  # W13 主循环入口（run_frame_fixed——spy 换锚）
        frame_count[0] += 1
        session_game.append(game)
        if frame_count[0] > 30000:  # 防呆：确定性战局异常不收敛 → QUIT 收口（断言失败留证）
            pygame.event.post(pygame.event.Event(pygame.QUIT))
            return
        if game.screen_state == "battle" and not advanced[0]:
            # R7 防御待机语义（官方触发器实证）：敌方不再主动接敌——玩家推进到
            # 「敌接触半径外、己方射程内」火力窗口：载具 autocannon 400px 接触
            # 半径 < thor-01 站位 416px < PPC 射程 420px（待机敌不还手，恒命中
            # 全歼）。thor-02 原地射程内打炮塔（无武器不还击）。
            advanced[0] = True
            game.dispatcher.dispatch(
                TacticalOrder(
                    order_type=OrderType.MOVE_TO_POINT,
                    unit_ids=("thor-01",),
                    origin=OrderOrigin.PLAYER,
                    target_tile=(23, 20),
                    target_unit_id=None,
                ),
                game.service,
            )
        if game.screen_state == "briefing" and not briefing_captured:
            briefing_captured.append((game.screen.copy(), game.briefing))
            captured_at[0] = frame_count[0]
        if game.screen_state == "briefing" and briefing_captured and frame_count[0] - captured_at[0] >= 30:
            # R5 防误触冷却（24 帧）后确认——真实用户停顿同口径
            pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))  # 确认进战斗
            return
        enemies = [u for u in game.service.mechs.values() if u.faction is Faction.ENEMY]
        if enemies and not any(u.alive for u in enemies) and not settle_posted[0]:
            settle_posted[0] = True
            pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))  # 结算继续

    monkeypatch.setattr(main_module, "run_frame_fixed", _spy_run_frame)
    exit_code = main_module._run_mission_pak_session(args, screen, None, _FastClock())
    assert exit_code == 0
    assert settle_posted[0], "战局未收敛（玩家推进后 SequenceRng 恒命中应全歼待机敌）"

    # --- 简报态：三区块呈现（e4_5 同款像素探针）+ 三区块数据断言 ---
    assert briefing_captured, "pak 会话开局应先入简报态（T-B D5 接线）"
    screen_shot, briefing = briefing_captured[0]
    assert screen_shot.get_at((640, 320))[:3] == _BRIEFING_BG
    assert screen_shot.get_at((268, 140))[:3] == _BRIEFING_BORDER  # 缩略区块边框
    assert briefing is not None
    assert briefing.mission_id == "TUT03"  # pak 会话 mission_id = pak 文件名（大写）
    assert briefing.enemy_lines == ("centipede-03  HULL 100%", "turret-00  HULL 100%")  # pak 布置敌情
    assert briefing.objective_lines == ("ELIMINATE ALL ENEMY FORCES",)  # pak 无 ABL 目标 → 回退口径
    assert briefing.c_bills == 0  # pak 沙盒无战役账本
    assert briefing.minimap is not None  # pak 地形烘焙缩略入图（非空区块）
    # --- 确认进战斗：战局推进至终局（敌方载具/炮塔全毁，玩家幸存——P3 切片同口径）---
    service = session_game[0].service
    assert not service.get("centipede-03").alive  # type: ignore[union-attr]
    assert not service.get("turret-00").alive  # type: ignore[union-attr]
    assert service.get("thor-01").alive and service.get("thor-02").alive  # type: ignore[union-attr]
