"""W8 集成测试（W8_TEST_PLAN §3：I1-I10）。

双引擎互斥（I1）、Trigger 路径零改动抽查（I2）、mc2_01/tut_01 事件链对照表
（I3/I4，FR-3.2 ≤1 tick）、静默战局解释器增量 ≤1ms（I5，D8）、40 单位+ABL+FX
P95 ≤33ms（I6）、R 键面板开关（I7）、拖拽换绑集成（I8）、无鼠标降级（I9）、
存档回归（I10，FR-5.1）。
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
from pymc2.assets_scripts.tut_01 import (
    PLAYER_PLACEMENTS as TUT_PLACEMENTS,
)
from pymc2.assets_scripts.tut_01 import (
    TUT_01_SOURCE,
)
from pymc2.assets_scripts.tut_01 import (
    _tile_center_px as tut_tile_center_px,
)
from pymc2.assets_scripts.tut_01 import (
    build_chain_context as tut_build_chain_context,
)
from pymc2.assets_scripts.tut_01 import (
    derive_schedule as tut_derive_schedule,
)
from pymc2.domain.entities.mech import Faction, Mech, MechLocation, Weapon
from pymc2.domain.entities.pilot import PilotRank, PilotSkill
from pymc2.domain.save_game import restore_battle
from pymc2.domain.scripting.abl import AblInterpreter, attach_script_engine, create_default_host, load_abl_script
from pymc2.domain.scripting.mission_script import MissionScript, ScriptContext, ScriptEngine
from pymc2.domain.scripting.objective import Objective, ObjectiveSet, ObjectiveType
from pymc2.domain.scripting.trigger import Trigger, TriggerAction, TriggerCondition
from pymc2.presentation.pilot_panel import _card_rect, _slot_rect
from pymc2.services.battle_service import BattleService
from pymc2.services.campaign_state import CampaignState, start_campaign
from pymc2.services.refit_service import assign_pilot
from pymc2.services.save_service import SaveService

SCREEN_SIZE = (1280, 720)
MC2_ENTER_TICK = 40  # 玩家入东簇警戒区驱动帧
MC2_CLEAR_TICK = 45  # 东簇全灭驱动帧
MC2_ARRIVE_TICK = 200  # 增援入会合区驱动帧
TUT_ARRIVE_TICK = 92  # 全员入集结区驱动帧（简报到期后第一帧）


@pytest.fixture()
def screen() -> Iterator[pygame.Surface]:
    pygame.init()
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


# ------------------------------------------------------------------ 链战局构建


def _mc2_objectives() -> ObjectiveSet:
    return ObjectiveSet(
        objectives=[
            Objective(id="obj-1", type=ObjectiveType.PRIMARY, description="clear east"),
            Objective(id="obj-2", type=ObjectiveType.PRIMARY, description="reinf arrive"),
        ]
    )


def _tut_objectives() -> ObjectiveSet:
    return ObjectiveSet(
        objectives=[
            Objective(id="obj-1", type=ObjectiveType.PRIMARY, description="brief"),
            Objective(id="obj-2", type=ObjectiveType.PRIMARY, description="staging"),
            Objective(id="obj-3", type=ObjectiveType.SECONDARY, description="keep hull"),
        ]
    )


def build_mc2_chain_battle() -> tuple[BattleService, AblInterpreter]:
    """mc2_01 链战局：fit 布置单位 + 重写脚本 + 缺省宿主（增援 pending，I3/I5/I6 共用）。"""
    battle = BattleService(rng=random.Random(11))
    probe = Mech("probe", Faction.PLAYER, 0.0, 0.0)
    for placement in (*PLAYER_PLACEMENTS, *EAST_PLACEMENTS):
        battle.add_mech(
            Mech(placement.unit_id, placement.faction, *_tile_center_px(placement.tile), weapon=probe.weapon)
        )
    context = build_chain_context(_mc2_objectives())
    interpreter = AblInterpreter(load_abl_script(MC2_01_SOURCE), create_default_host(context), context=context)
    attach_script_engine(battle, interpreter.tick)
    return battle, interpreter


def _first_occurrence_ticks(interpreter: AblInterpreter, battle: BattleService, total: int) -> dict[str, int]:
    """逐 tick 推进战局，记录事件首次发生帧（FR-3.2 对照表断言输入）。"""
    seen: dict[str, int] = {}
    for _ in range(total):
        interpreter.tick(battle)
        for event in interpreter.events:
            seen.setdefault(event, interpreter.tick_count)
    return seen


def _assert_schedule(seen: dict[str, int], schedule: dict[str, tuple[int, str]], *, tolerance: int = 1) -> None:
    assert set(seen) == set(schedule), f"event set mismatch: {sorted(seen)} vs {sorted(schedule)}"
    for event, (expected, basis) in schedule.items():
        actual = seen.get(event)
        assert actual is not None, f"missing event {event!r}"
        assert abs(actual - expected) <= tolerance, f"{event}: derived={expected} actual={actual} ({basis})"


def _drive_mc2_chain(
    battle: BattleService, interpreter: AblInterpreter, *, enter_tick: int, clear_tick: int, arrive_tick: int
) -> dict[str, int]:
    """mc2_01 链驱动：玩家入场 → 灭东簇 → 撤出 → 等增援 → 增援入会合区。"""
    seen: dict[str, int] = {}
    lance = battle.mechs["lance-01"]
    home = _tile_center_px((18, 6))
    east = _tile_center_px((21, 38))
    se = _tile_center_px((24, 37))
    for tick in range(1, arrive_tick + 2):
        if tick == enter_tick:
            lance.x, lance.y = east
        if tick == clear_tick:
            for placement in EAST_PLACEMENTS:
                battle.mechs[placement.unit_id].apply_damage(MechLocation.CT, 1000.0)
        if tick == clear_tick + 1:
            lance.x, lance.y = home  # 撤出警戒区（计时器路径确定性）
        if tick == arrive_tick:
            reinf = interpreter.context.pending_units["reinf-01"]
            reinf.x, reinf.y = se
        interpreter.tick(battle)
        for event in interpreter.events:
            seen.setdefault(event, interpreter.tick_count)
    return seen


class TestEngineMutex:
    def test_i1_dual_engine_mutual_exclusion(self) -> None:
        """I1：Trigger 战局挂 ScriptEngine；ABL 战局挂解释器；同一 battle 不得双挂。"""
        trigger_battle = BattleService()
        engine = ScriptEngine(_single_trigger_script(), ScriptContext(battle=trigger_battle))
        trigger_hook = engine.tick
        engine.attach(trigger_battle)
        assert trigger_battle.tick_hook == trigger_hook  # Trigger DSL 已挂（bound method 等价判定）
        interpreter = build_mc2_chain_battle()[1]
        with pytest.raises(RuntimeError, match="mutually exclusive"):
            attach_script_engine(trigger_battle, interpreter.tick)  # 同战局双挂显式报错

        abl_battle, abl_interpreter = build_mc2_chain_battle()  # 构建时已挂解释器
        assert abl_battle.tick_hook == abl_interpreter.tick
        with pytest.raises(RuntimeError, match="mutually exclusive"):
            ScriptEngine(_single_trigger_script(), ScriptContext(battle=abl_battle)).attach(abl_battle)

    def test_i2_trigger_path_unchanged(self) -> None:
        """I2：存量 Trigger 战局 tick 输出与 W7 基线一致（objective/增援两例抽查）。"""
        battle = BattleService()
        context = ScriptContext(battle=battle)
        engine = ScriptEngine(_single_trigger_script(), context)
        engine.attach(battle)
        for _ in range(11):
            battle.tick(1 / 60)
        assert engine.fire_count("objective-tick") == 1  # once 语义保持
        assert context.spawned_unit_ids == ["reinf-trigger"]  # 增援动作保持
        assert engine.tick_count == 11


def _single_trigger_script() -> MissionScript:
    """I1/I2 抽查脚本：RP 奖励触发（once）+ 增援触发（W7 基线同款语义）。"""
    return MissionScript(
        script_id="i1-probe",
        triggers=(
            Trigger(
                trigger_id="objective-tick",
                condition=TriggerCondition(kind="tick_reached", params={"tick": 10}),
                actions=(TriggerAction(kind="grant_rp", params={"amount": 5}),),
                once=True,
            ),
            Trigger(
                trigger_id="reinforce-tick",
                condition=TriggerCondition(kind="tick_reached", params={"tick": 5}),
                actions=(
                    TriggerAction(
                        kind="spawn_reinforcement",
                        params={"faction": "enemy", "mechs": [{"id": "reinf-trigger", "tile": (20, 10)}]},
                    ),
                ),
                once=True,
            ),
        ),
    )


class TestEventChain:
    def test_i3_mc2_01_event_chain(self) -> None:
        """I3：重写脚本推进 → 事件 tick 序 == 对照表推导序（≤1 tick/事件，FR-3.2）；增援按序出现。"""
        battle, interpreter = build_mc2_chain_battle()
        seen = _drive_mc2_chain(
            battle, interpreter, enter_tick=MC2_ENTER_TICK, clear_tick=MC2_CLEAR_TICK, arrive_tick=MC2_ARRIVE_TICK
        )
        # 驱动事件在驱动帧 +1 生效（帧末改位，下一帧判定）——对照表按实际生效帧推导
        schedule = derive_schedule(
            enter_tick=MC2_ENTER_TICK + 1, clear_tick=MC2_CLEAR_TICK + 1, arrive_tick=MC2_ARRIVE_TICK + 1
        )
        _assert_schedule(seen, schedule)
        assert "reinf-01" in battle.mechs and "reinf-02" in battle.mechs  # 增援按脚本时机出现
        assert interpreter.globals["east_cleared"] == 1

    def test_i4_tut_01_event_chain(self) -> None:
        """I4：第二样本事件链同 I3 口径（switch/case + getarmorpts 结构差异路径）。"""
        battle = BattleService(rng=random.Random(12))
        for placement in TUT_PLACEMENTS:
            battle.add_mech(Mech(placement.unit_id, placement.faction, *tut_tile_center_px(placement.tile)))
        objectives = _tut_objectives()
        context = tut_build_chain_context(objectives)
        interpreter = AblInterpreter(load_abl_script(TUT_01_SOURCE), create_default_host(context), context=context)
        attach_script_engine(battle, interpreter.tick)

        seen = _first_occurrence_ticks(interpreter, battle, TUT_ARRIVE_TICK - 1)
        for unit in battle.mechs.values():  # 全员推进至集结区（驱动事件）
            unit.x, unit.y = 464.0, 752.0
        for _ in range(5):
            interpreter.tick(battle)
            for event in interpreter.events:
                seen.setdefault(event, interpreter.tick_count)
        schedule = tut_derive_schedule(arrive_tick=TUT_ARRIVE_TICK)
        _assert_schedule(seen, schedule)
        assert objectives.objectives[0].status.value == "completed"
        assert objectives.objectives[1].status.value == "completed"


class TestPerformance:
    def test_i5_interpreter_increment_under_1ms(self) -> None:
        """I5：静默战局解释器增量 ≤1ms（D8）。"""
        battle, interpreter = build_mc2_chain_battle()
        for _ in range(10):
            battle.tick(1 / 60)  # 预热
        samples = []
        for _ in range(200):
            start = time.perf_counter()
            interpreter.tick(battle)
            samples.append((time.perf_counter() - start) * 1000.0)
        samples.sort()
        p95 = samples[int(0.95 * len(samples))]
        assert p95 <= 1.0, f"interpreter P95={p95:.3f}ms"

    def test_i6_40_units_abl_fx_p95_under_33ms(self, screen: pygame.Surface) -> None:
        """I6：40 单位 + ABL + FX 满载 P95 ≤33ms（FR-5.2）。"""
        from pymc2.presentation.particles import PARTICLE_LIMIT

        service = BattleService(rng=random.Random(7))
        for index in range(20):
            service.add_mech(
                Mech(
                    f"pp-{index:02d}",
                    Faction.PLAYER,
                    150.0 + (index % 5) * 24.0,
                    120.0 + (index // 5) * 96.0,
                    hull=120,
                    weapon=Weapon("gun", 4, 600.0, 0.12),
                )
            )
            service.add_mech(
                Mech(
                    f"ee-{index:02d}",
                    Faction.ENEMY,
                    550.0 + (index % 5) * 24.0,
                    120.0 + (index // 5) * 96.0,
                    hull=120,
                    weapon=Weapon("gun", 4, 600.0, 0.12),
                )
            )
        game = main_module.create_game(screen, service=service, projection="isometric")
        _, interpreter = build_mc2_chain_battle()
        attach_script_engine(game.service, interpreter.tick)
        pool = game.fx.pool
        samples: list[float] = []
        for round_index in range(80):
            if round_index % 10 == 0:  # FX 持续满载
                for i in range(PARTICLE_LIMIT):
                    pool.spawn("explosion", 200.0 + (i % 40) * 22.0, 100.0 + (i // 40) * 40.0, 12.0, 8.0, 9.9, 5.0)
            start = time.perf_counter()
            main_module.run_frame(game, 1 / 60)
            if round_index >= 10:  # 前 10 帧预热不入样
                samples.append((time.perf_counter() - start) * 1000.0)
        samples.sort()
        p95 = samples[int(0.95 * len(samples))]
        assert p95 <= 33.0, f"P95={p95:.2f}ms"


class TestPilotPanelIntegration:
    def _game_with_campaign(self, screen: pygame.Surface) -> main_module.Game:
        game = main_module.create_game(screen, service=BattleService(rng=random.Random(3)))
        game.campaign = start_campaign()
        return game

    def _key(self, key: int) -> pygame.event.Event:
        return pygame.event.Event(pygame.KEYDOWN, key=key)

    def test_i7_roster_mode_enter_exit(self, screen: pygame.Surface) -> None:
        """I7：roster 模式进/出：战斗输入挂起、战局状态不变（对齐 mech_lab 语义）。"""
        game = self._game_with_campaign(screen)
        battle = game.service
        alive_before = {uid: (u.x, u.y, u.alive) for uid, u in battle.mechs.items()}
        main_module.handle_event(game, self._key(pygame.K_r))
        assert game.screen_state == "roster"
        assert game.pilot_panel is not None
        # roster 激活期间：战斗输入被拦截（方向键/L/O 等不落战斗路径）
        main_module.handle_event(game, self._key(pygame.K_d))
        main_module.handle_event(game, self._key(pygame.K_l))
        assert game.screen_state == "roster"
        # run_frame 挂起战斗推进（战局状态不变）
        frames_before = game.frames
        main_module.run_frame(game, 1 / 60)
        # A4 统一帧收尾：面板分支也呈现一帧（frames+1），但战斗未推进（alive 钉）。
        assert game.frames == frames_before + 1
        alive_after = {uid: (u.x, u.y, u.alive) for uid, u in battle.mechs.items()}
        assert alive_after == alive_before
        # R 退出 → 战斗推进恢复
        main_module.handle_event(game, self._key(pygame.K_r))
        assert game.screen_state == "battle"
        main_module.run_frame(game, 1 / 60)
        assert game.frames == frames_before + 2

    def test_i8_drag_rebind_applies(self, screen: pygame.Surface) -> None:
        """I8：事件流拖拽 → assign_pilot 生效 → 名册 pilot 变化（交换语义）。"""
        game = self._game_with_campaign(screen)
        main_module.handle_event(game, self._key(pygame.K_r))
        assert game.screen_state == "roster" and game.pilot_panel is not None
        roster = game.campaign.roster
        pilot_a = roster[0].pilot
        old_b = roster[1].pilot
        assert pilot_a is not None and old_b is not None
        card0 = _card_rect(0)
        slot1 = _slot_rect(1)
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=card0.center))
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEMOTION, pos=slot1.center))
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=slot1.center))
        assert roster[1].pilot is pilot_a  # 换绑生效
        assert roster[0].pilot is old_b  # 被换者回原槽（交换）

    def test_i8b_keyboard_fallback_and_draw(self, screen: pygame.Surface) -> None:
        """键盘降级路径（D6）+ 面板三态绘制冒烟（idle/dragging/错误行）。"""
        from pymc2.presentation.pilot_panel import draw_pilot_panel

        game = self._game_with_campaign(screen)
        main_module.handle_event(game, self._key(pygame.K_r))
        state = game.pilot_panel
        assert state is not None
        roster = game.campaign.roster
        pilot_a = roster[0].pilot
        assert pilot_a is not None
        # 键盘降级：Enter 抓起 → → 移光标 → Enter 放下（交换）
        main_module.handle_pilot_event(state, self._key(pygame.K_RETURN))
        assert state.phase == "dragging" and state.drag_source is roster[0]
        main_module.handle_pilot_event(state, self._key(pygame.K_RIGHT))
        main_module.handle_pilot_event(state, self._key(pygame.K_RETURN))
        assert roster[1].pilot is pilot_a
        assert roster[0].pilot is not None  # 被换者回原槽
        # Esc 取消抓起
        main_module.handle_pilot_event(state, self._key(pygame.K_RETURN))
        assert state.phase == "dragging"
        main_module.handle_pilot_event(state, self._key(pygame.K_ESCAPE))
        assert state.phase == "idle"
        # 绘制三态不抛错（程序化绘制冒烟）
        draw_pilot_panel(screen, state)
        state.show_error("assign failed: px-01")
        main_module.handle_pilot_event(state, self._key(pygame.K_RETURN))
        draw_pilot_panel(screen, state)
        assert state.phase == "dragging"

    def test_i9_headless_assign_pilot_direct(self) -> None:
        """I9：headless 直调 assign_pilot 全路径（FR-4.5，名册/战斗副本两态）。"""
        campaign = start_campaign()
        roster = campaign.roster
        pilot_a = roster[0].pilot
        assert pilot_a is not None
        # 战斗副本态换绑（mission_chain 快照参战 → 独立 Pilot 对象，独立于名册）
        battle = _mission_chain().start_mission(campaign)
        player_mechs = [m for m in battle.mechs.values() if m.faction is Faction.PLAYER]
        assert len(player_mechs) == 3  # R12-A 官方起始名册 3 台
        target, other = player_mechs[0], player_mechs[1]
        assert target.pilot is not None and other.pilot is not None  # 快照携带驾驶员（roster 快照语义）
        other_pilot = other.pilot
        assert assign_pilot(target, other_pilot, units=list(battle.mechs.values())) is True
        assert target.pilot is other_pilot
        assert other.pilot is None  # 旧绑定释放
        # 名册态换绑（旧绑定释放）；两态独立：战斗副本换绑不影响名册绑定
        assert assign_pilot(roster[1], pilot_a, units=roster) is True
        assert roster[1].pilot is pilot_a
        assert roster[0].pilot is None


def _mission_chain():
    from pymc2.services.mission_chain import MissionChain

    return MissionChain()


class TestSaveRegression:
    def test_i10_quick_save_restores_globals_ranks_assignment(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """I10：快存快读后全局变量/rank/分配恢复；W4 链零破坏（FR-5.1）。"""
        pygame.init()
        try:
            small = pygame.display.set_mode((640, 480))
            from pymc2.services.battle_service import create_m2_battle

            game = main_module.create_game(small, service=create_m2_battle(rng=random.Random(5)))
            campaign = start_campaign()
            campaign.mission_globals = {"east_cleared": 1, "progress": 0.5}
            game.campaign = campaign
            roster = campaign.roster
            roster[0].pilot.set_rank(PilotSkill.GUNNERY, int(PilotRank.ELITE))  # type: ignore[union-attr]
            roster[0].pilot.record_shot(True)  # type: ignore[union-attr]
            roster[1].pilot.set_rank(PilotSkill.GUNNERY, int(PilotRank.GREEN))  # type: ignore[union-attr]
            monkeypatch.setattr(main_module, "_SAVE_SERVICE", SaveService(root=tmp_path))
            main_module._quicksave(game)

            loaded = SaveService(root=tmp_path).load()
            restored = CampaignState.from_dict(loaded.campaign)
            # 全局变量恢复
            assert restored.mission_globals == {"east_cleared": 1, "progress": 0.5}
            # rank/双计数恢复
            restored_pilot = restored.roster[0].pilot
            assert restored_pilot is not None
            assert restored_pilot.rank_of(PilotSkill.GUNNERY) == int(PilotRank.ELITE)
            assert restored_pilot.skill_stats[PilotSkill.GUNNERY].uses == 1
            assert restored.roster[1].pilot is not None
            assert restored.roster[1].pilot.rank_of(PilotSkill.GUNNERY) == 0
            # ABL 解释器绑定 mission_globals → 读档后同 dict 恢复脚本全局
            context = build_chain_context(_mc2_objectives())
            interpreter = AblInterpreter(
                load_abl_script(MC2_01_SOURCE), create_default_host(context), globals=restored.mission_globals
            )
            assert interpreter.globals["east_cleared"] == 1
            # W4 链零破坏：战局重建路径可用
            battle = restore_battle(loaded, game.service._rng)
            assert "px-01" in battle.mechs
        finally:
            pygame.quit()
