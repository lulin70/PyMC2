"""W9 Phase 4 阶段级切片（计划 §3：战役链三连任务 + 经济闭环跑通，手工链口径）。

.arm 官方资产缺失 → mission_chain 现有功能手工链（W9 §5 P4 口径，留痕即可）：
三任务串行（简报→确认→交战→结算→战损/战利品/库存携带）+ 经济闭环（loot 入库 →
refit 修理/装备 → C-Bills 三处一致）+ 全流程快存快读。输入经 pygame.event.post
走真实链路（W7/W8 切片同款）；RNG 全注入（StaticRng 交战 / _FixedRng 掉落，
零全局 random）。截图 6 张 docs/assets/uat_w9/phase4_*.png（make_panel_pack
面板模式 = 真实会话 UI）；phase4_5 isometric（投影全覆盖教训），其余 top。
C-Bills 断言读 HUD 实绘文本：面板槽位/结算遮罩/简报账本三处按生产绘制式逐字节
重建比对（2.32 单点映射；私有色值照抄生产字面量，集成 I4 先例）。

战术构型（timeline 按 480px/s 弹速 + 61.25px/s 道路步速推演（R10-③ 49×1.25），
确定性）：
- m1：双方出生位互在射程（px-01 384≤420 / px-02 320≤380 / 敌 320≤360）→ 首轮
  齐射定胜负；敌弹先落（px-02 -15）→ 己方两弹连摧 CT（敌 hull 0.8s 归零），
  敌第二发永不离膛。
- m2：px-02 西撤出射界（mover 不硬阻 mover，穿越语义）+ HOLD；px-01 东进
  (11,10)：敌入射界一发（px-01 -15），己方两发灭 ex-01（先于敌第二发离膛）；
  (11,10) 距 ex-02 384px ∈ [360,420] 安全射界（己方够得着、敌方够不着）→
  再两发灭 ex-02，全程敌仅 ex-01 一发命中。
- m3：(12,10)/(14,10) 均在 [360,420] 环带且敌 360 射界外（400/405 > 360）→
  六发零受击清场。
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable, Iterator
from pathlib import Path

import pygame
import pytest
from test_v3_ui_panel_slice import make_panel_pack

import pymc2.main as main_module
from pymc2.domain.entities.mech import Faction, FireMode
from pymc2.domain.entities.pilot import PilotSkill
from pymc2.domain.terrain_rules import default_road_tiles
from pymc2.presentation.fonts import load_ui_font
from pymc2.presentation.renderer import (
    _WRECK_COLOR,
    WINDOW_HEIGHT_PX,
    WINDOW_WIDTH_PX,
    currency_slot_text,
)
from pymc2.services.campaign_state import C_BILLS, STARTING_REQUISITION_POINTS, CampaignState, start_campaign
from pymc2.services.loot_service import LOOT_DROP_CHANCE
from pymc2.services.mission_chain import MissionChain
from pymc2.services.refit_service import RefitService
from pymc2.services.salvage_service import SalvageService
from pymc2.services.save_service import SaveService

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_w9"
FRAME_DT = 1 / 60
SCREEN_CENTER = (WINDOW_WIDTH_PX // 2, WINDOW_HEIGHT_PX // 2)

# 生产私有色值/布局（照抄字面量；集成 I4 与 W9 批切片先例：私有常量不 import）。
_BRIEFING_BG = (16, 20, 26)
_BRIEFING_BORDER = (110, 118, 128)
_BRIEFING_TEXT = (225, 228, 232)
_BRIEFING_LEDGER_MIDTOP = (640, 120)  # briefing._PANEL_RECT.centerx / y+40
_LABEL_COLOR = (230, 230, 230)  # renderer 面板槽位/结算行文字色
_SETTLEMENT_TITLE_COLOR = (255, 210, 90)
_SETTLEMENT_VEIL = (0, 0, 0, 180)
_LAB_PANEL_COLOR = (40, 44, 52)  # mech_lab._PANEL
_LAB_PROBE = (290, 480)  # 武器库面板内无文字区（LIBRARY_RECT (10,10,300,500)）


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
    """dummy 真实鼠标位回屏中（(0,0) 落边缘带会推镜头，W7 D-5 教训）。"""
    pygame.mouse.set_pos(SCREEN_CENTER)


def _post_key(key: int, mod: int = 0) -> None:
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod))


def _click(game: main_module.Game, x: int, y: int, button: int) -> None:
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(x, y), button=button))
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=(x, y), button=button))
    main_module.run_frame(game, FRAME_DT)


def _right_click(game: main_module.Game, x: int, y: int) -> None:
    _click(game, x, y, 3)


def run_until(
    game: main_module.Game,
    predicate: Callable[[], bool],
    *,
    max_frames: int = 900,
) -> bool:
    """逐帧推进直至谓词满足（超帧返回 False——断言交由调用方表述）。"""
    for _ in range(max_frames):
        main_module.run_frame(game, FRAME_DT)
        if predicate():
            return True
    return predicate()


class StaticRng(random.Random):
    """恒命中随机源（W6 切片同款 + W8 _MissRng 先例）：random() 恒 0.0、uniform 恒
    中点，交战确定；继承 random.Random——getstate/setstate 天然可用（快存快读）。"""

    def random(self) -> float:
        return 0.0

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


class _FixedRng:
    """固定值随机源：random() 恒 value（战利品采样确定性注入）。"""

    def __init__(self, value: float) -> None:
        self.value = value

    def random(self) -> float:
        return self.value

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


# ------------------------------------------------------------------ C-Bills 实绘文本断言


def _assert_panel_cbills(screen: pygame.Surface, game: main_module.Game, amount: int) -> None:
    """面板 RP 槽位读实绘文本：无槽位基准帧 + 生产式文字重绘 → 槽位区逐字节比对
    （2.32 单点映射；区域读取一律走整屏 copy——display subsurface get_at 读数失真）。"""
    layout = game.renderer._layout  # noqa: SLF001 - 测试观察组合根装配结果
    font = game.renderer._font  # noqa: SLF001 - 与 _draw_panel 同字体对象
    assert layout is not None and font is not None
    offset_x, offset_y = game.renderer._panel_offset  # noqa: SLF001
    base_x, base_y = layout.rp_text_pos
    text = font.render(currency_slot_text(amount), True, _LABEL_COLOR)
    rect = pygame.Rect(offset_x + base_x, offset_y + base_y, *text.get_size())
    game.renderer.render(
        game.service,
        game.camera.x,
        game.camera.y,
        mission_id=game.mission_id,
        requisition_points=None,
    )
    baseline = screen.copy()
    game.renderer.render(
        game.service,
        game.camera.x,
        game.camera.y,
        mission_id=game.mission_id,
        requisition_points=amount,
    )
    expected = baseline.subsurface(rect).copy()
    expected.blit(text, (0, 0))
    actual = screen.copy().subsurface(rect)
    assert pygame.image.tobytes(expected, "RGB") == pygame.image.tobytes(actual, "RGB")


def _assert_briefing_ledger(screen: pygame.Surface, amount: int) -> None:
    """简报账本行读实绘文本：深底重绘 + 同源字体渲染 → 槽位区逐字节比对（整屏 copy 读）。"""
    font, _ = load_ui_font(18)  # briefing._ensure_font 同源（presentation.fonts 单点）
    assert font is not None
    surf = font.render(f"{C_BILLS}: {amount}", True, _BRIEFING_TEXT)
    rect = surf.get_rect(midtop=_BRIEFING_LEDGER_MIDTOP)
    expected = pygame.Surface(rect.size)
    expected.fill(_BRIEFING_BG)
    expected.blit(surf, (0, 0))
    actual = screen.copy().subsurface(rect)
    assert pygame.image.tobytes(expected, "RGB") == pygame.image.tobytes(actual, "RGB")


def _assert_settlement_overlay_bytes(
    screen: pygame.Surface, game: main_module.Game, pre: pygame.Surface, title: str, lines: tuple[str, ...]
) -> None:
    """结算遮罩读实绘文本：战场帧 + 生产式遮罩/标题/摘要行重建 → 全屏逐字节比对。"""
    expected = pre.copy()
    veil = pygame.Surface(expected.get_size(), pygame.SRCALPHA)
    veil.fill(_SETTLEMENT_VEIL)
    expected.blit(veil, (0, 0))
    font = game.renderer._font  # noqa: SLF001 - 与 draw_settlement_overlay 同字体对象
    assert font is not None
    width, height = expected.get_size()
    title_surf = font.render(title, True, _SETTLEMENT_TITLE_COLOR)
    expected.blit(title_surf, title_surf.get_rect(midtop=(width // 2, height // 3)))
    y = height // 3 + title_surf.get_height() + 12
    for line in lines:
        line_surf = font.render(line, True, _LABEL_COLOR)
        expected.blit(line_surf, line_surf.get_rect(midtop=(width // 2, y)))
        y += line_surf.get_height() + 6
    assert pygame.image.tobytes(expected, "RGB") == pygame.image.tobytes(screen, "RGB")


def _assert_wreck_pixel(screen: pygame.Surface, game: main_module.Game, x: float, y: float) -> None:
    """残骸像素目检：投影位 world_to_screen 推导（勿硬编码），角区采样命中残骸色。"""
    px, py = game.renderer.world_to_screen(x, y, game.camera.x, game.camera.y)
    samples = [screen.get_at((px + dx, py + dy))[:3] for dx in range(-72, 73, 8) for dy in range(-56, 57, 8)]
    assert _WRECK_COLOR in samples


# ------------------------------------------------------------------ Phase 4 全流程


def test_phase4_chain_economy_loop(screen: pygame.Surface, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """战役链三连（m1→m2→m3）+ 经济闭环（loot→refit 修理/装备→C-Bills 三处一致）
    + 全流程快存快读。逐任务：开局简报 → 确认 → 交战 → 结算 → 状态携带。"""
    pack = make_panel_pack(tmp_path)  # 单测内复用同一 pack（make_panel_pack 非幂等）
    state = start_campaign("phase4")
    chain = MissionChain()
    refit = RefitService()
    assert chain.current_def(state).mission_id == "m1_river_crossing"
    assert state.requisition_points == STARTING_REQUISITION_POINTS

    # ---------------- m1：简报（三区块 + C-Bills）→ 首轮齐射 → 结算 → 战利品入库
    battle1 = chain.start_mission(state, rng=StaticRng())
    battle1.road_tiles = default_road_tiles()  # 2.23 组合根口径
    game1 = main_module.create_game(
        screen,
        service=battle1,
        asset_pack=pack,
        mission_id="m1_river_crossing",
        requisition_points=state.requisition_points,
    )
    game1.campaign = state
    game1.renderer.fall_enabled = True  # 2.20 注入式激活（组合根先例）
    _center_mouse()
    px01 = battle1.get("px-01")
    px02 = battle1.get("px-02")
    px03 = battle1.get("px-03")
    assert px01 is not None and px02 is not None and px03 is not None
    for mech in (px01, px02, px03):
        mech.fire_mode = FireMode.HOLD  # 简报前静默（先渲染一帧战局作简报底图，不开火）
    main_module.run_frame(game1, FRAME_DT)  # 简报底图（E4-4 先例：先渲染战局再开简报）
    main_module._open_briefing(game1, chain.current_def(state), None, state.requisition_points)
    assert game1.screen_state == "briefing"
    main_module.run_frame(game1, FRAME_DT)
    assert game1.briefing is not None
    assert game1.briefing.enemy_lines == ("ex-01  HULL 100%",)
    assert game1.briefing.objective_lines == ("ELIMINATE ALL ENEMY FORCES",)  # 无 ObjectiveSet 回退口径
    assert game1.briefing.c_bills == state.requisition_points
    assert screen.get_at((640, 320))[:3] == _BRIEFING_BG
    assert screen.get_at((268, 140))[:3] == _BRIEFING_BORDER  # 缩略区块边框
    _assert_briefing_ledger(screen, state.requisition_points)  # 简报 C-Bills 实绘文本
    save_screenshot(game1.screen, "phase4_1_briefing.png")
    for _ in range(30):  # R5 防误触冷却（24 帧）——真实用户确认前停顿同口径
        main_module.run_frame(game1, FRAME_DT)
    _post_key(pygame.K_SPACE)  # 确认进战斗（briefing 路由先于暂停，互斥零串扰）
    main_module.run_frame(game1, FRAME_DT)
    assert game1.screen_state == "battle" and game1.paused is False
    for mech in (px01, px02, px03):
        mech.fire_mode = FireMode.FREE  # 解除静默：出生位互在射程 → 首轮齐射
    main_module.run_frame(game1, FRAME_DT)
    _assert_panel_cbills(screen, game1, state.requisition_points)  # 面板槽位 C-Bills 实绘文本

    # 交战：出生位互在射程 → 首轮齐射（三弹连摧 CT；敌弹先落 px-03——距敌最近）
    assert run_until(game1, lambda: bool(battle1.projectiles))
    assert run_until(game1, lambda: not battle1.projectiles)
    ex01 = battle1.get("ex-01")
    assert ex01 is not None and ex01.alive is False  # 敌全毁（hull 归零）
    px01 = battle1.get("px-01")
    px02 = battle1.get("px-02")
    px03 = battle1.get("px-03")
    assert px01 is not None and px01.alive and px01.hull_ratio == pytest.approx(1.0)
    assert px02 is not None and px02.alive and px02.hull_ratio == pytest.approx(1.0)
    assert px03 is not None and px03.alive and px03.hull_ratio == pytest.approx(0.85)  # 敌唯一命中（三名册最近位）
    px01_stats = px01.pilot.skill_stats[PilotSkill.GUNNERY]
    px02_stats = px02.pilot.skill_stats[PilotSkill.GUNNERY]
    px03_stats = px03.pilot.skill_stats[PilotSkill.GUNNERY]
    assert (px01_stats.uses, px01_stats.successes) == (1, 1)  # StaticRng 恒命中
    assert (px02_stats.uses, px02_stats.successes) == (1, 1)
    assert (px03_stats.uses, px03_stats.successes) == (1, 1)

    # 结算：指针推进 + salvage 入账 + 战损/幸存者携带 + 战利品（D7 结算单一入口，
    # rng 注入；complete_mission 组合根路径）
    result1 = chain.complete_mission(state, battle1, rng=_FixedRng(0.1))
    salvage1 = sum(
        SalvageService.salvage_value(unit)
        for unit in battle1.mechs.values()
        if unit.faction is Faction.ENEMY and not unit.alive
    )
    assert result1.victory is True and result1.mission_id == "m1_river_crossing"
    assert result1.rp_reward == 25 and result1.rp_salvage == salvage1
    assert state.requisition_points == STARTING_REQUISITION_POINTS + result1.rp_reward + result1.rp_salvage
    assert state.mission_index == 1 and chain.has_next(state)
    assert result1.survivor_ids == ["px-01", "px-02", "px-03"] and result1.lost_unit_ids == []
    assert state.roster[2].id == "px-03" and state.roster[2].hull_ratio == pytest.approx(0.85)  # 战损入册携带

    # 经济闭环·战利品：结算入口集中收集 → inventory（序列化往返）
    assert LOOT_DROP_CHANCE == 0.3
    assert result1.loot == ["mlaser"] and state.inventory == ["mlaser"]  # 0.1 < 30% 掉落；底盘单武器池
    carried = CampaignState.from_dict(state.to_dict())
    assert carried.inventory == ["mlaser"] and carried.mission_index == 1  # 序列化往返

    # 结算面板（真实 run_frame 战场帧 + 生产 overlay；C-Bills 行逐字节重建比对）
    game1.requisition_points = state.requisition_points
    main_module.run_frame(game1, FRAME_DT)
    pre1 = screen.copy()
    title1, lines1 = main_module._settlement_overlay(state, result1)
    assert any(
        f"{C_BILLS} +{result1.rp_reward} reward +{result1.rp_salvage} salvage = {state.requisition_points}" in line
        for line in lines1
    )
    game1.renderer.draw_settlement_overlay(title1, lines1)
    _assert_settlement_overlay_bytes(screen, game1, pre1, title1, lines1)
    save_screenshot(game1.screen, "phase4_2_settlement.png")

    # 经济闭环·修理：修复度恢复 + C-Bills 消费（账本算术）——修理对象 px-03（m1 战损位）
    repair_cost = refit.repair_cost(state.roster[2])
    rp_before = state.requisition_points
    assert repair_cost > 0 and refit.repair(state, "px-03") is True
    assert state.roster[2].hull_ratio == pytest.approx(1.0)
    assert state.requisition_points == rp_before - repair_cost

    # 整备屏（L 键真实路径：mech_lab 全屏分派，战局状态不变）
    _post_key(pygame.K_l)
    main_module.run_frame(game1, FRAME_DT)
    assert game1.screen_state == "mech_lab"
    assert screen.get_at(_LAB_PROBE)[:3] == _LAB_PANEL_COLOR  # 武器库面板在位
    save_screenshot(game1.screen, "phase4_3_refit_lab.png")
    _post_key(pygame.K_l)
    main_module.run_frame(game1, FRAME_DT)
    assert game1.screen_state == "battle"

    # ---------------- m2（isometric）：简报 → 推进/换损 → 结算 → 装备/库存
    battle2 = chain.start_mission(state, rng=StaticRng())
    battle2.road_tiles = default_road_tiles()
    game2 = main_module.create_game(
        screen,
        service=battle2,
        asset_pack=pack,
        mission_id="m2_ridge_ambush",
        requisition_points=state.requisition_points,
        projection="isometric",
    )
    game2.campaign = state
    game2.renderer.fall_enabled = True
    _center_mouse()
    px01 = battle2.get("px-01")
    px02 = battle2.get("px-02")
    px03 = battle2.get("px-03")
    assert px01 is not None and px02 is not None and px03 is not None
    assert px01.hull_ratio == pytest.approx(1.0) and px02.hull_ratio == pytest.approx(1.0)  # 未损开局
    assert px03.hull_ratio == pytest.approx(1.0)  # m1 战损修理后开局
    assert px01.pilot.skill_stats[PilotSkill.GUNNERY].uses == 1  # m1 交战记录跨任务携带
    px02.fire_mode = FireMode.HOLD  # 简报静默（px-02 ppc 420 出生位 384px 在射程内会开火）
    px03.fire_mode = FireMode.HOLD  # px-03 ac10 320px 同理静默
    main_module.run_frame(game2, FRAME_DT)  # 简报底图（iso 战局一帧；全员静默零开火）
    main_module._open_briefing(game2, chain.current_def(state), None, state.requisition_points)
    main_module.run_frame(game2, FRAME_DT)
    assert game2.briefing is not None and game2.briefing.c_bills == state.requisition_points
    _assert_briefing_ledger(screen, state.requisition_points)  # 账本携带（含修理消费后余量）
    save_screenshot(game2.screen, "phase4_4_m2_briefing.png")
    for _ in range(30):  # R5 防误触冷却（24 帧）
        main_module.run_frame(game2, FRAME_DT)
    _post_key(pygame.K_SPACE)
    main_module.run_frame(game2, FRAME_DT)
    assert game2.screen_state == "battle"
    px01.fire_mode = FireMode.FREE
    px02.fire_mode = FireMode.FREE
    px03.fire_mode = FireMode.FREE

    # 推进指令（iso 出生位画外 → 生产 MOVE_TO_POINT 指令路径；W9 E2/E3 直构先例）：
    # R12-A 编排换位——px-01（llaser 420 出生位 448px 超射程）西撤出敌射界；
    # px-02（ppc 420 同旧 px-01 口径）东进 (11,10) 接管推进位；px-03 原地火力自由
    # （ac10 400 覆盖 320px）——距敌最近，承接「敌唯一命中」。
    withdraw = main_module.TacticalOrder(
        order_type=main_module.OrderType.MOVE_TO_POINT,
        unit_ids=("px-01",),
        origin=main_module.OrderOrigin.PLAYER,
        target_tile=(2, 10),
        target_unit_id=None,
    )
    assert game2.dispatcher.dispatch(withdraw, battle2) is True
    advance = main_module.TacticalOrder(
        order_type=main_module.OrderType.MOVE_TO_POINT,
        unit_ids=("px-02",),
        origin=main_module.OrderOrigin.PLAYER,
        target_tile=(11, 10),
        target_unit_id=None,
    )
    assert game2.dispatcher.dispatch(advance, battle2) is True
    assert run_until(game2, lambda: (u := battle2.get("ex-01")) is not None and not u.alive)
    assert px03.hull_ratio == pytest.approx(0.85)  # 敌唯一命中（px-03 最近位承接）
    assert px01.hull_ratio == pytest.approx(1.0)  # 西撤出射界：零受击零开火
    assert px02.hull_ratio == pytest.approx(1.0)  # 东进推进行列：击杀先于敌第二冷却

    def _kill_window() -> bool:
        """捕获窗：ex-01 已毁、ex-02 尚存、弹丸在途（volley 飞行段）。"""
        dead = battle2.get("ex-01")
        alive = battle2.get("ex-02")
        fired = bool(battle2.projectiles)
        return fired and dead is not None and not dead.alive and alive is not None and alive.alive

    assert run_until(game2, _kill_window)
    wreck = battle2.get("ex-01")
    assert wreck is not None
    _assert_wreck_pixel(screen, game2, wreck.x, wreck.y)  # 战利品掉落源残骸（destroy 爆炸标记后终态）
    save_screenshot(game2.screen, "phase4_5_combat_iso.png")
    assert run_until(game2, lambda: (u := battle2.get("ex-02")) is not None and not u.alive)
    assert px03.hull_ratio == pytest.approx(0.85)  # ex-02 396px 出敌射界：受击止于一次
    assert px01.hull_ratio == pytest.approx(1.0) and px02.hull_ratio == pytest.approx(1.0)

    result2 = chain.complete_mission(state, battle2, rng=_FixedRng(0.2))  # D7 结算单一入口
    salvage2 = sum(
        SalvageService.salvage_value(unit)
        for unit in battle2.mechs.values()
        if unit.faction is Faction.ENEMY and not unit.alive
    )
    assert result2.victory is True and result2.mission_id == "m2_ridge_ambush"
    assert result2.rp_salvage == salvage2 and result2.survivor_ids == ["px-01", "px-02", "px-03"]
    assert state.mission_index == 2 and chain.has_next(state)
    assert state.roster[2].hull_ratio == pytest.approx(0.85)  # m2 战损入册携带
    assert result2.loot == ["mlaser", "mlaser"] and state.inventory == ["mlaser"] * 3  # 双敌均掉落

    # 经济闭环·装备替换/库存扣减（D7 库存消费服务生产路径）：战利品加装名册机甲——
    # 同件存在则扣、不存在拒绝（测试侧账本模拟退役）；加装对象 px-01（m2/m3 零击发位，
    # 副武器跨任务延续的 D8 断言载体）。
    repair_cost2 = refit.repair_cost(state.roster[2])
    rp_before = state.requisition_points
    assert refit.repair(state, "px-03") is True and state.roster[2].hull_ratio == pytest.approx(1.0)
    assert state.requisition_points == rp_before - repair_cost2
    item = state.inventory[0]
    assert item == "mlaser"
    assert refit.install_item(state, "px-01", item) is True  # 库存消费：扣一件 + 挂载副武器
    roster01 = state.roster[0]
    assert len(roster01.weapons) == 2 and roster01.weapon.name == "llaser"  # 主武器不变，加装战利品
    assert state.inventory == ["mlaser", "mlaser"]
    assert refit.install_item(state, "px-01", "gauss") is False  # 库存缺件 → 拒绝（账本零副作用）
    assert state.inventory == ["mlaser", "mlaser"]

    # ---------------- m3（top，真实点击路径）：清场 → 终局 + 快存快读回归
    battle3 = chain.start_mission(state, rng=StaticRng())
    battle3.road_tiles = default_road_tiles()
    game3 = main_module.create_game(
        screen,
        service=battle3,
        asset_pack=pack,
        mission_id="m3_final_assault",
        requisition_points=state.requisition_points,
    )
    game3.campaign = state
    game3.renderer.fall_enabled = True
    _center_mouse()
    assert battle3.get("px-01").hull_ratio == pytest.approx(1.0)
    assert len(battle3.get("px-01").weapons) == 2  # D8：m2 加装副武器跨任务延续（名册快照 slots 参战）
    assert len(battle3.get("px-02").weapons) == 1  # px-02 无加装 → 单武器
    assert state.inventory == ["mlaser", "mlaser"]  # 库存跨任务携带
    main_module._open_briefing(game3, chain.current_def(state), None, state.requisition_points)
    for _ in range(30):  # R5 防误触冷却（24 帧）
        main_module.run_frame(game3, FRAME_DT)
    _post_key(pygame.K_SPACE)
    main_module.run_frame(game3, FRAME_DT)
    assert game3.screen_state == "battle"

    # 真实用户点击路径（top 全图在镜）：R12-A 编排换位——px-01 西撤；px-02（ppc 同旧
    # px-01 口径）接管推进清场；px-03 原地（448px 超双方射程，全程被动）。
    _click(game3, 208, 336, 1)  # 单选 px-01
    assert game3.service.selected_ids == ["px-01"]
    _right_click(game3, 80, 336)  # tile (2,10) 西撤
    _click(game3, 272, 336, 1)  # 单选 px-02
    assert game3.service.selected_ids == ["px-02"]
    _right_click(game3, 400, 336)  # tile (12,10)：ex-01 384px ∈ (360,420] 安全射界
    assert run_until(game3, lambda: (u := battle3.get("ex-01")) is not None and not u.alive)
    assert battle3.get("px-02").hull_ratio == pytest.approx(1.0)  # 敌 360 射界外：零受击
    _right_click(game3, 464, 336)  # tile (14,10)：ex-02/ex-03 390px 同环带

    def _m3_clear() -> bool:
        """ex-02 与 ex-03 双双全毁。"""
        left = battle3.get("ex-02")
        right = battle3.get("ex-03")
        return left is not None and not left.alive and right is not None and not right.alive

    assert run_until(game3, _m3_clear)
    assert battle3.get("px-02").hull_ratio == pytest.approx(1.0)
    # 击发记账（确定性重推演）：m1 1 + m2 2 + m3 6 = 9 发全命中（px-02 推进位累计；
    # llaser/acf 编队分工——px-01 m1 1 发后西撤，px-03 m1/m2 各 1/2 发原地火力自由）。
    px01_stats = battle3.get("px-01").pilot.skill_stats[PilotSkill.GUNNERY]
    assert (px01_stats.uses, px01_stats.successes) == (1, 1)  # m1 齐射后西撤：零追加击发
    px02_stats = battle3.get("px-02").pilot.skill_stats[PilotSkill.GUNNERY]
    assert (px02_stats.uses, px02_stats.successes) == (9, 9)  # 推进位全量击杀
    px03_stats = battle3.get("px-03").pilot.skill_stats[PilotSkill.GUNNERY]
    assert (px03_stats.uses, px03_stats.successes) == (3, 3)  # 原地火力自由（448px 超射程后静默）

    result3 = chain.complete_mission(state, battle3, rng=_FixedRng(0.5))  # D7 结算单一入口
    assert result3.victory is True and result3.mission_id == "m3_final_assault"
    assert state.mission_index == 3 and not chain.has_next(state)  # 三任务指针推进收口
    assert result3.survivor_ids == ["px-01", "px-02", "px-03"]
    assert (
        state.roster[0].hull_ratio == pytest.approx(1.0)
        and state.roster[1].hull_ratio == pytest.approx(1.0)
        and state.roster[2].hull_ratio == pytest.approx(1.0)
    )
    assert result3.loot == [] and state.inventory == ["mlaser", "mlaser"]  # 0.5 ≥ 30%：不掉落路径

    # 终局战役图（三任务进度 + 终局账本，结算遮罩重建比对）
    game3.requisition_points = state.requisition_points
    main_module.run_frame(game3, FRAME_DT)
    pre3 = screen.copy()
    title3 = "CAMPAIGN COMPLETE"
    lines3 = (
        f"ALL {len(chain.missions)} MISSIONS SETTLED",
        f"{C_BILLS}: {state.requisition_points}",
        "PRESS ENTER / SPACE / CLICK TO EXIT",
    )
    game3.renderer.draw_settlement_overlay(title3, lines3)
    _assert_settlement_overlay_bytes(screen, game3, pre3, title3, lines3)
    save_screenshot(game3.screen, "phase4_6_campaign_end.png")

    # 编队（会话级字段）→ 快存 → 快读（全流程存档回归：inventory/编队/crater/road_tiles 全字段）
    _post_key(pygame.K_1, mod=pygame.KMOD_CTRL)
    main_module.run_frame(game3, FRAME_DT)
    assert game3.formations[1] == ["px-02"]  # R12-A 编排：推进位 px-02 为末次选中集
    monkeypatch.setattr(main_module, "_SAVE_SERVICE", SaveService(root=tmp_path))
    _post_key(main_module.SAVE_KEY)
    main_module.run_frame(game3, FRAME_DT)
    assert (tmp_path / "quicksave.json").exists()
    save_data = json.loads((tmp_path / "quicksave.json").read_text(encoding="utf-8"))
    assert "inventory" in save_data["campaign"] and save_data["campaign"]["inventory"] == ["mlaser", "mlaser"]
    assert "crater_tiles" in save_data["battle"] and "crater_centers" in save_data["battle"]  # 全字段留痕
    assert save_data["campaign"]["mission_index"] == 3
    _post_key(main_module.LOAD_KEY)
    main_module.run_frame(game3, FRAME_DT)
    restored = game3.service
    assert restored is not battle3  # 战局重建
    assert restored.combat_hook is not None and restored.terrain_changed_hook is not None  # W7 D5 读档重挂
    assert restored.road_tiles == default_road_tiles()  # 2.23 注入式集合读档重注（S5 勘漏修复口径）
    grid = restored.elevation
    assert isinstance(grid, main_module.MutableElevationGrid)
    assert not grid.crater_tiles and not grid.crater_centers  # 任务链只读网格：留痕空表随档往返
    assert [list(row) for row in grid.rows] == [list(row) for row in battle3.elevation.rows]  # 高程随档
    assert game3.campaign is not None
    assert game3.campaign.inventory == ["mlaser", "mlaser"] and game3.campaign.mission_index == 3  # 库存/指针随档
    assert game3.campaign.requisition_points == state.requisition_points  # C-Bills 随档
    assert game3.formations[1] == ["px-02"]  # 会话级编队跨读档保留
    restored_px01 = restored.get("px-01")
    assert restored_px01 is not None and restored_px01.hull_ratio == pytest.approx(1.0)
    for _ in range(10):
        main_module.run_frame(game3, FRAME_DT)  # 读档后战局继续零崩溃
    assert restored.get("px-01") is not None
