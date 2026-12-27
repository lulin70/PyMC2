"""W8 ABL/驾驶员面板 e2e（W8_TEST_PLAN §4：E1-E5，真实用户路径模拟）。

dummy 驱动真实战局（无头）：R 键面板/拖拽换绑出击/命中率采样/mc2_01 重写脚本
战局链/错误注入+快存快读（E1-E5）。输入经 pygame.event.post 与 pygame.mouse
走真实链路（run_frame 读真实鼠标位；W7 D-5 教训：初始 set_pos 回屏中防边缘带
推镜头）；截图存 docs/assets/uat_w8/。窗口 1280×720（D6 面板布局设计口径）。
mc2_01 事件序断言源 = assets_scripts/mc2_01.py 对照表（derive_schedule，FR-3.2
每事件 ≤1 tick）。E3 命中率阈值 S5 定案：方向正确 + 差 ≥5 个百分点（留痕 §8）。
"""

from __future__ import annotations

import random
import time
from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.assets_scripts.mc2_01 import (
    EAST_PLACEMENTS,
    MC2_01_SOURCE,
    PLAYER_PLACEMENTS,
    _tile_center_px,
    build_chain_context,
    derive_schedule,
)
from pymc2.domain.entities.mech import Faction, Mech, MechLocation, Weapon
from pymc2.domain.entities.pilot import Pilot, PilotRank, PilotSkill
from pymc2.domain.scripting.abl import (
    AblInterpreter,
    AblSyntaxError,
    attach_script_engine,
    create_default_host,
    load_abl_script,
)
from pymc2.domain.scripting.objective import Objective, ObjectiveSet, ObjectiveStatus, ObjectiveType
from pymc2.presentation.pilot_panel import _card_rect, _slot_rect
from pymc2.services.battle_service import BattleService, create_m2_battle
from pymc2.services.campaign_state import start_campaign
from pymc2.services.mission_chain import MissionChain
from pymc2.services.refit_service import assign_pilot
from pymc2.services.save_service import SaveService

SCREEN_SIZE = (1280, 720)
SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "docs" / "assets" / "uat_w8"
FRAME_DT = 1 / 60
SCREEN_CENTER = (SCREEN_SIZE[0] // 2, SCREEN_SIZE[1] // 2)

# mc2_01 链驱动帧（对照表输入）：驱动事件帧末改位 → 下一 tick 判定生效（+1 口径，
# integration I3 同源）。增援计时器 1+150=151 到期、objectcreate 152、到达 201。
MC2_ENTER_TICK = 40
MC2_CLEAR_TICK = 45
MC2_ARRIVE_TICK = 200

# E3 采样口径（FR-4.3）：双组各 60 次 ≥50；差阈值 0.05（S5 定案，测试计划 §8 留痕）
E3_SHOTS_PER_GROUP = 60
E3_MIN_RATE_DIFF = 0.05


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


def center_mouse() -> None:
    """dummy 真实鼠标位置回屏中（(0,0) 落边缘带会推镜头，W7 D-5 教训）。"""
    pygame.mouse.set_pos(SCREEN_CENTER)


def post_key(key: int) -> None:
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key))


def post_mouse_down(pos: tuple[int, int]) -> None:
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=1))


def post_mouse_motion(pos: tuple[int, int]) -> None:
    pygame.event.post(pygame.event.Event(pygame.MOUSEMOTION, pos=pos))


def post_mouse_up(pos: tuple[int, int]) -> None:
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=pos, button=1))


def assert_schedule(seen: dict[str, int], schedule: dict[str, tuple[int, str]], *, tolerance: int = 1) -> None:
    """事件序对照表断言（FR-3.2：事件集相等 + 每事件误差 ≤1 tick）。"""
    assert set(seen) == set(schedule), f"event set mismatch: {sorted(seen)} vs {sorted(schedule)}"
    for event, (expected, basis) in schedule.items():
        assert abs(seen[event] - expected) <= tolerance, f"{event}: derived={expected} actual={seen[event]} ({basis})"


def test_e1_roster_panel_cards_and_dual_counts(screen: pygame.Surface) -> None:
    """E1：R 键开面板 → 三技能×五档卡片在屏 + 双计数与 Pilot.skill_stats 同源。"""
    game = main_module.create_game(screen, service=create_m2_battle(rng=random.Random(3)))
    game.campaign = start_campaign("uat-w8-e1")
    pilot = game.campaign.roster[0].pilot
    assert pilot is not None
    pilot.set_rank(PilotSkill.GUNNERY, int(PilotRank.ELITE))
    center_mouse()
    main_module.run_frame(game, FRAME_DT)

    # 真实用户路径：R 键开面板（battle → roster）
    post_key(pygame.K_r)
    main_module.run_frame(game, FRAME_DT)
    assert game.screen_state == "roster"
    state = game.pilot_panel
    assert state is not None

    # 三技能×五档卡片在屏：驾驶员卡片 + 机甲槽位矩形全部落屏内；rank 全部在 0-4 五档内
    screen_rect = pygame.Rect(0, 0, *SCREEN_SIZE)
    pilots = state.pilots()
    assert len(pilots) == len(game.campaign.roster) == 3  # R12-A 官方起始名册 3 台
    for index in range(len(pilots)):
        assert screen_rect.contains(_card_rect(index)), index
    for index in range(len(state.units)):
        assert screen_rect.contains(_slot_rect(index)), index
    for card in pilots:
        for skill in PilotSkill:
            assert PilotRank.GREEN <= card.rank_of(skill) <= PilotRank.ACE
    # 数据同源（身份级）：面板卡片流直读 Pilot 对象本体，无副本计数
    assert pilots[0] is game.campaign.roster[0].pilot

    # 双计数同源（渲染级）：源 Pilot.skill_stats 变化 → 重绘画面随动（SHOTS/HITS 行）
    save_screenshot(game.screen, "e1_pilot_panel.png")
    stats = pilot.skill_stats[PilotSkill.GUNNERY]
    assert (stats.uses, stats.successes) == (0, 0)
    before = pygame.image.tobytes(screen, "RGB")
    pilot.record_shot(True)
    main_module.run_frame(game, FRAME_DT)
    assert pygame.image.tobytes(screen, "RGB") != before
    live = state.pilots()[0].skill_stats[PilotSkill.GUNNERY]
    assert (live.uses, live.successes) == (1, 1)
    save_screenshot(game.screen, "e1_pilot_panel_live_counts.png")


def test_e2_drag_rebind_then_sortie(screen: pygame.Surface) -> None:
    """E2：面板内拖拽分配高 rank 驾驶员 → 关面板出击 → 参战副本 == 分配结果。"""
    game = main_module.create_game(screen, service=create_m2_battle(rng=random.Random(4)))
    campaign = start_campaign("uat-w8-e2")
    ace = campaign.roster[0].pilot
    rookie = campaign.roster[1].pilot
    assert ace is not None and rookie is not None
    ace.set_rank(PilotSkill.GUNNERY, int(PilotRank.ACE))
    game.campaign = campaign
    center_mouse()
    main_module.run_frame(game, FRAME_DT)

    # 面板键位零冲突：R 不与战斗键位表（WASD/方向键/F/Q/L/O/I/M）重叠（FR-4.4）
    battle_keys = set(main_module.MOVE_KEY_DIRECTIONS) | {
        pygame.K_l,
        main_module.SAVE_KEY,
        main_module.LOAD_KEY,
        main_module.FIRE_MODE_KEY,
        main_module.AUTO_COMMAND_KEY,
        pygame.K_m,
    }
    assert main_module.ROSTER_KEY not in battle_keys

    # 真实用户路径：R 开面板 → 鼠标事件流拖拽 0 号卡（ACE）放到 1 号槽（交换语义）
    post_key(pygame.K_r)
    main_module.run_frame(game, FRAME_DT)
    assert game.screen_state == "roster" and game.pilot_panel is not None
    post_mouse_down(_card_rect(0).center)
    main_module.run_frame(game, FRAME_DT)
    assert game.pilot_panel.phase == "dragging"
    post_mouse_motion(_slot_rect(1).center)
    main_module.run_frame(game, FRAME_DT)
    post_mouse_up(_slot_rect(1).center)
    main_module.run_frame(game, FRAME_DT)
    assert campaign.roster[1].pilot is ace  # 换绑生效（经服务层 assign_pilot）
    assert campaign.roster[0].pilot is rookie  # 被换者回原槽（交换）
    save_screenshot(game.screen, "e2_assigned.png")

    # 关面板出击：名册快照参战 → 参战副本 pilot == 分配结果（rank/姓名随快照携带）
    post_key(pygame.K_r)
    main_module.run_frame(game, FRAME_DT)
    assert game.screen_state == "battle"
    battle = MissionChain().start_mission(campaign)
    sortie = {m.id: m.pilot for m in battle.mechs.values() if m.faction is Faction.PLAYER}
    assert sortie["px-02"] is not None and sortie["px-01"] is not None
    assert sortie["px-02"].name == ace.name
    assert sortie["px-02"].rank_of(PilotSkill.GUNNERY) == int(PilotRank.ACE)
    assert sortie["px-01"].name == rookie.name


def test_e3_gunnery_hit_rate_sampling(screen: pygame.Surface) -> None:
    """E3：高 rank vs rank0 各 60 次开火（固定 seed）——命中率差方向正确且 ≥5pp（FR-4.3）。

    采样走真实消费链：service.fire_at → resolve_shot → hit_probability ×
    combat_skill_rank（ACE 换算 5.0 → 系数 1.15；GREEN rank0 派生 0 → 0.85）。
    热量每发清零（restore 公开 API）防精度惩罚/关机污染采样。"""
    service = BattleService(rng=random.Random(2026))
    weapon = Weapon("ppc", 25, 420.0, 2.0)
    attacker_hi = Mech("px-hi", Faction.PLAYER, 208.0, 336.0, weapon=weapon)
    attacker_lo = Mech("px-lo", Faction.PLAYER, 208.0, 464.0, weapon=Weapon("ppc", 25, 420.0, 2.0))
    pilot_hi = Pilot("veteran-ace")
    pilot_hi.set_rank(PilotSkill.GUNNERY, int(PilotRank.ACE))
    attacker_hi.pilot = pilot_hi
    attacker_lo.pilot = Pilot("green-recruit")  # 缺省 rank 0（GREEN）
    target_hi = Mech("ex-hi", Faction.ENEMY, 308.0, 336.0, hull=10000, weapon=Weapon("mlaser", 15, 360.0, 2.5))
    target_lo = Mech("ex-lo", Faction.ENEMY, 308.0, 464.0, hull=10000, weapon=Weapon("mlaser", 15, 360.0, 2.5))
    for mech in (attacker_hi, attacker_lo, target_hi, target_lo):
        service.add_mech(mech)
    game = main_module.create_game(screen, service=service)  # top 投影：采样单位全域在镜（iso 视界仅 x≈504-674）
    service.dispatcher = None  # 采样隔离：停自动交战（开火次数全归脚本直采）
    center_mouse()
    main_module.run_frame(game, FRAME_DT)
    save_screenshot(game.screen, "e3_sampling.png")

    for _ in range(E3_SHOTS_PER_GROUP):
        for attacker, target in ((attacker_hi, target_hi), (attacker_lo, target_lo)):
            attacker.weapon.cd_remaining = 0.0
            attacker.heat.restore(0.0, 0.0)
            assert service.fire_at(attacker.id, target.id) is True
    hi_stats = pilot_hi.skill_stats[PilotSkill.GUNNERY]
    lo_stats = attacker_lo.pilot.skill_stats[PilotSkill.GUNNERY]  # type: ignore[union-attr]
    assert hi_stats.uses == E3_SHOTS_PER_GROUP and lo_stats.uses == E3_SHOTS_PER_GROUP
    hi_rate = pilot_hi.gunnery_hit_rate
    lo_rate = attacker_lo.pilot.gunnery_hit_rate  # type: ignore[union-attr]
    print(
        f"\n[hit-rate] ACE(rank4) {hi_stats.successes}/{E3_SHOTS_PER_GROUP} = {hi_rate:.3f} | "
        f"GREEN(rank0) {lo_stats.successes}/{E3_SHOTS_PER_GROUP} = {lo_rate:.3f} | diff = {hi_rate - lo_rate:+.3f}"
    )
    assert hi_rate > lo_rate, "方向错误：高 rank 命中率未高于 rank0（FR-4.3）"
    assert hi_rate - lo_rate >= E3_MIN_RATE_DIFF, f"差 {hi_rate - lo_rate:.3f} < {E3_MIN_RATE_DIFF}（不显著）"


def test_e4_mc2_01_chain_reinforcement_timing(screen: pygame.Surface) -> None:
    """E4：mc2_01 重写脚本战局经 run_frame 真实推进——事件序 == 对照表（≤1 tick），
    增援时机 ≤1 tick；连拍增援到达前/后（FR-3.2）。"""
    battle = BattleService(rng=random.Random(11))
    for placement in (*PLAYER_PLACEMENTS, *EAST_PLACEMENTS):
        weapon = (
            Weapon("mlaser", 15, 380.0, 1.5)
            if placement.faction is Faction.PLAYER
            else Weapon("mlaser", 15, 360.0, 2.5)
        )
        battle.add_mech(Mech(placement.unit_id, placement.faction, *_tile_center_px(placement.tile), weapon=weapon))
    objectives = ObjectiveSet(
        objectives=[
            Objective(id="obj-1", type=ObjectiveType.PRIMARY, description="clear east"),
            Objective(id="obj-2", type=ObjectiveType.PRIMARY, description="reinf arrive"),
        ]
    )
    context = build_chain_context(objectives)
    interpreter = AblInterpreter(load_abl_script(MC2_01_SOURCE), create_default_host(context), context=context)
    attach_script_engine(battle, interpreter.tick)
    game = main_module.create_game(screen, service=battle)
    center_mouse()  # 先回屏中再起帧（首帧即 tick 1：patrol_setup → trans:patrol_watch@1 入流）
    game.camera.y = 560.0  # 相机推到南缘（top 钳制上限）：东簇/会合点入镜

    seen: dict[str, int] = {}
    frame_ms_samples: list[float] = []
    lance = battle.mechs["lance-01"]
    home = _tile_center_px((18, 6))
    east = _tile_center_px((21, 38))
    se = _tile_center_px((24, 37))
    for frame in range(1, MC2_ARRIVE_TICK + 2):
        start = time.perf_counter()
        main_module.run_frame(game, FRAME_DT)
        if 2 <= frame <= MC2_ENTER_TICK - 1:  # 静默巡逻段帧预算留痕（计划 §5）
            frame_ms_samples.append((time.perf_counter() - start) * 1000.0)
        for event in interpreter.events:  # tick_hook 经 battle.tick 每帧恰一评估
            seen.setdefault(event, interpreter.tick_count)
        if frame == MC2_CLEAR_TICK - 2:  # 增援到达前：东簇交战中
            save_screenshot(game.screen, "e4_before_reinf.png")
        # 驱动事件帧末改位 → 下一 tick 判定（+1 生效口径，对照表同源）
        if frame == MC2_ENTER_TICK:
            lance.x, lance.y = east
        if frame == MC2_CLEAR_TICK:
            for placement in EAST_PLACEMENTS:
                battle.mechs[placement.unit_id].apply_damage(MechLocation.CT, 1000.0)
        if frame == MC2_CLEAR_TICK + 1:
            lance.x, lance.y = home  # 撤出警戒区（计时器路径确定性）
        if frame == MC2_ARRIVE_TICK:
            battle.mechs["reinf-01"].x, battle.mechs["reinf-01"].y = se
        if frame == MC2_ARRIVE_TICK + 1:  # 增援到达后：会合点目标完成
            save_screenshot(game.screen, "e4_after_reinf.png")

    schedule = derive_schedule(
        enter_tick=MC2_ENTER_TICK + 1, clear_tick=MC2_CLEAR_TICK + 1, arrive_tick=MC2_ARRIVE_TICK + 1
    )
    print(
        "\n[event-chain] " + " ".join(f"{event}@{tick}" for event, tick in sorted(seen.items(), key=lambda kv: kv[1]))
    )
    assert_schedule(seen, schedule)
    assert "reinf-01" in battle.mechs and "reinf-02" in battle.mechs  # 增援按脚本时机入局
    assert interpreter.globals["east_cleared"] == 1  # 脚本全局存活（跨态跨帧）
    assert objectives.objectives[0].status is ObjectiveStatus.COMPLETED
    assert objectives.objectives[1].status is ObjectiveStatus.COMPLETED
    frame_ms_samples.sort()
    p95_ms = frame_ms_samples[int(0.95 * len(frame_ms_samples))]
    print(f"[frame-budget] mc2_01 silent patrol frames: P95={p95_ms:.3f}ms (budget 33ms)")
    assert p95_ms <= 33.0, f"P95={p95_ms:.2f}ms > 33ms"


def test_e5_invalid_script_and_save_load(
    screen: pygame.Surface, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """E5：非法 ABL 脚本 load 显式报错不崩 + 快存快读恢复 mission_globals/rank/分配（FR-5.1/5.3）。"""
    # 错误注入：语法错误 → AblSyntaxError 含行号（显式报错不静默）
    with pytest.raises(AblSyntaxError) as excinfo:
        load_abl_script("state broken;\n    x := ;\nend;\n")
    assert excinfo.value.line >= 1

    game = main_module.create_game(screen, service=create_m2_battle(rng=random.Random(5)))
    campaign = start_campaign("uat-w8-e5")
    campaign.mission_globals = {"east_cleared": 1}
    ace = campaign.roster[0].pilot
    assert ace is not None
    ace.set_rank(PilotSkill.GUNNERY, int(PilotRank.ELITE))
    ace.record_shot(True)
    assert assign_pilot(campaign.roster[1], ace, units=campaign.roster) is True  # 分配预置
    assert campaign.roster[0].pilot is None  # 旧槽释放
    game.campaign = campaign
    center_mouse()
    main_module.run_frame(game, FRAME_DT)
    monkeypatch.setattr(main_module, "_SAVE_SERVICE", SaveService(root=tmp_path))

    # 快存 → 快读：mission_globals/rank/分配恢复（W4 链零破坏）
    post_key(main_module.SAVE_KEY)
    main_module.run_frame(game, FRAME_DT)
    assert (tmp_path / "quicksave.json").exists()
    for _ in range(10):  # 报错不崩主循环：注入失败后战局继续推进零异常
        main_module.run_frame(game, FRAME_DT)
    post_key(main_module.LOAD_KEY)
    main_module.run_frame(game, FRAME_DT)
    restored = game.campaign
    assert restored is not None and restored is not campaign
    assert restored.mission_globals == {"east_cleared": 1}
    rebound = restored.roster[1].pilot
    assert rebound is not None
    assert rebound.name == ace.name  # 分配恢复（roster[1] 挂原 0 号驾驶员）
    assert rebound.rank_of(PilotSkill.GUNNERY) == int(PilotRank.ELITE)
    assert (rebound.skill_stats[PilotSkill.GUNNERY].uses, rebound.skill_stats[PilotSkill.GUNNERY].successes) == (1, 1)
    assert restored.roster[0].pilot is None  # 旧槽空位恢复
    # ABL 全局桥恢复：解释器 globals 绑定读档 mission_globals（FR-5.1 同 dict 桥）
    context = build_chain_context(
        ObjectiveSet(objectives=[Objective(id="obj-1", type=ObjectiveType.PRIMARY, description="probe")])
    )
    interpreter = AblInterpreter(
        load_abl_script(MC2_01_SOURCE), create_default_host(context), globals=restored.mission_globals
    )
    assert interpreter.globals["east_cleared"] == 1
    save_screenshot(game.screen, "e5_save_load.png")
