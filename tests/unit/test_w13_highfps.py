"""W13 高帧率 B2 钉测（docs/DEFECT_REMEDIATION_PLAN_20261222.md 波 P2-W13）：

- 固定逻辑步长 accumulator（run_frame_fixed）：模拟只吃 1/60 固定步长序列
  （确定性——真实时钟抖动不入模拟），渲染帧解耦 + 插值系数；
- 存量 run_frame(game, dt) 直调语义零扰动（测试/回放确定性输入域恒等）；
- _sim_step 守卫（paused/部署期/非战斗屏零推进）与部署倒计时真实域推进；
- 插值链：battle_service.prev_mech_positions 快照 + renderer3d
  _unit_render_pos lerp（alpha>=1/快照缺省直通存量口径）；
- 主循环源码 pin（run_frame_fixed 三处消费 + --fps 缺省 0）。
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.presentation.renderer3d import Renderer3D


@pytest.fixture()
def game() -> main_module.Game:
    """最小战局（create_game 缺省注入——无资产回退路径可玩）。"""
    pygame.init()
    screen = pygame.display.set_mode((320, 240))
    return main_module.create_game(screen)


def _tick_spy(game: main_module.Game) -> list[float]:
    """service.tick 调用记录器（返回捕获列表——子步数/步长断言消费）。"""
    calls: list[float] = []
    service = game.service
    original_tick = service.tick

    def spy(dt: float) -> None:
        calls.append(dt)
        original_tick(dt)

    service.tick = spy  # type: ignore[method-assign]
    return calls


class TestRunFrameLegacy:
    """存量 run_frame 直调语义恒等（测试/回放确定性输入域红线）。"""

    def test_single_tick_per_call(self, game: main_module.Game) -> None:
        """run_frame(game, 1/60) 一次调用 = service.tick 恰一次（步长原样透传）。"""
        calls = _tick_spy(game)
        main_module.run_frame(game, 1.0 / 60.0)
        assert calls == [pytest.approx(1.0 / 60.0)]

    def test_large_dt_passes_through_untouched(self, game: main_module.Game) -> None:
        """直调路径不切片：dt=0.05 一次调用 tick 一次（0.05 原样——存量帧预算口径）。"""
        calls = _tick_spy(game)
        main_module.run_frame(game, 0.05)
        assert calls == [pytest.approx(0.05)]

    def test_render_alpha_untouched(self, game: main_module.Game) -> None:
        """直调路径不写 render_alpha（恒 1.0 缺省——插值直通存量口径）。"""
        game.render_alpha = 0.42  # 预置非常值——run_frame 不碰
        main_module.run_frame(game, 1.0 / 60.0)
        assert game.render_alpha == 0.42


class TestRunFrameFixed:
    """accumulator 固定步长子步：确定性核心。"""

    def test_one_step_per_exact_frame(self, game: main_module.Game) -> None:
        """elapsed=1/60 → 恰 1 子步（步长恒 SIMULATION_DT_S）。"""
        calls = _tick_spy(game)
        main_module.run_frame_fixed(game, main_module.SIMULATION_DT_S)
        assert len(calls) == 1
        assert calls[0] == pytest.approx(main_module.SIMULATION_DT_S)

    def test_large_elapsed_slices(self, game: main_module.Game) -> None:
        """elapsed=1/30 → 2 子步（1/60 × 2——位移线性守恒、事件序确定性）。"""
        calls = _tick_spy(game)
        main_module.run_frame_fixed(game, 1.0 / 30.0)
        assert len(calls) == 2
        assert calls == [pytest.approx(main_module.SIMULATION_DT_S)] * 2

    def test_high_freq_frame_defers_step(self, game: main_module.Game) -> None:
        """120Hz 帧（8.33ms < 16.67ms）→ 零子步 + 残量留存（下帧补齐）。"""
        calls = _tick_spy(game)
        main_module.run_frame_fixed(game, 0.008)
        assert calls == []
        assert game.tick_accum == pytest.approx(0.008)
        assert 0.0 < game.render_alpha < 1.0  # 插值呈现（模拟未推进）

    def test_residual_accumulates_to_step(self, game: main_module.Game) -> None:
        """高频帧残量连续累积：3×8.33ms 帧 → 第 2 帧 1 子步（0.024 > 1/60）。"""
        calls = _tick_spy(game)
        main_module.run_frame_fixed(game, 0.008)
        main_module.run_frame_fixed(game, 0.008)
        main_module.run_frame_fixed(game, 0.008)
        assert len(calls) == 1  # 0.024s → 恰 1 子步
        assert game.tick_accum < main_module.SIMULATION_DT_S

    def test_spiral_clamp(self, game: main_module.Game) -> None:
        """elapsed=0.5s → 钳 MAX_SIM_STEPS_PER_FRAME 子步 + 残量清零（不积压）。"""
        calls = _tick_spy(game)
        main_module.run_frame_fixed(game, 0.5)
        assert len(calls) == main_module.MAX_SIM_STEPS_PER_FRAME
        assert game.tick_accum == 0.0


class TestSimStepGuards:
    """_sim_step 守卫（原 run_frame 分支语义同源）。"""

    def test_paused_no_tick(self, game: main_module.Game) -> None:
        """暂停期零推进（2.16 战局冻结——事件路由照常域外）。"""
        game.paused = True
        calls = _tick_spy(game)
        main_module._sim_step(game, main_module.SIMULATION_DT_S)
        assert calls == []

    def test_nonbattle_screen_no_tick(self, game: main_module.Game) -> None:
        """lab/简报等屏态零推进（战斗推进挂起）。"""
        game.screen_state = "briefing"
        calls = _tick_spy(game)
        main_module._sim_step(game, main_module.SIMULATION_DT_S)
        assert calls == []

    def test_deploy_freeze_counts_down_realtime(self, game: main_module.Game) -> None:
        """部署期：tick 冻结 + 倒计时真实域递减（R10-④ 摆位窗口）。"""
        game.deploy_timer_s = 0.5
        calls = _tick_spy(game)
        main_module._sim_step(game, main_module.SIMULATION_DT_S)
        assert calls == []
        assert game.deploy_timer_s == pytest.approx(0.5 - main_module.SIMULATION_DT_S)

    def test_deploy_zero_opens_battle_same_step(self, game: main_module.Game) -> None:
        """倒计时归零 → 开战当子步落穿继续模拟（原 run_frame 分支直源语义）。"""
        game.deploy_timer_s = 0.001
        calls = _tick_spy(game)
        main_module._sim_step(game, main_module.SIMULATION_DT_S)
        assert game.deploy_timer_s is None
        assert len(calls) == 1  # 开战帧即模拟


class TestInterpolation:
    """插值链：快照 + lerp（固定步长模拟 + 高刷渲染解耦的平滑呈现）。"""

    def test_prev_positions_snapshot(self, game: main_module.Game) -> None:
        """tick 首行快照：prev = 上子步位置（渲染 lerp 消费）。"""
        unit = next(iter(game.service.mechs.values()))
        unit.x, unit.y = 100.0, 200.0
        game.service.prev_mech_positions = {}
        game.service.tick(0.0)  # 快照（dt=0 位移零——prev == cur）
        assert game.service.prev_mech_positions[unit.id] == (pytest.approx(100.0), pytest.approx(200.0))

    def test_lerp_midpoint(self, game: main_module.Game) -> None:
        """alpha=0.5 → prev/cur 中点（模拟推进 + 快照差值）。"""
        unit = next(iter(game.service.mechs.values()))
        renderer = Renderer3D(pygame.display.get_surface())
        renderer._render_alpha = 0.5
        game.service.prev_mech_positions = {unit.id: (0.0, 0.0)}
        unit.x, unit.y = 10.0, 20.0
        assert renderer._unit_render_pos(game.service, unit) == (pytest.approx(5.0), pytest.approx(10.0))

    def test_alpha_one_passes_through(self, game: main_module.Game) -> None:
        """alpha>=1 直通 cur（存量缺省口径——插值零扰动）。"""
        unit = next(iter(game.service.mechs.values()))
        renderer = Renderer3D(pygame.display.get_surface())
        renderer._render_alpha = 1.0
        game.service.prev_mech_positions = {unit.id: (0.0, 0.0)}
        unit.x, unit.y = 10.0, 20.0
        assert renderer._unit_render_pos(game.service, unit) == (10.0, 20.0)

    def test_missing_prev_passes_through(self, game: main_module.Game) -> None:
        """快照缺（新入场单位）→ 直通 cur（KeyError 防线）。"""
        unit = next(iter(game.service.mechs.values()))
        renderer = Renderer3D(pygame.display.get_surface())
        renderer._render_alpha = 0.5
        game.service.prev_mech_positions = {}
        assert renderer._unit_render_pos(game.service, unit) == (unit.x, unit.y)

    def test_fixed_step_motion_matches_legacy_sum(self, game: main_module.Game) -> None:
        """确定性锚：run_frame_fixed 两子步位移 == run_frame(dt=1/30) 单步位移
        （线性运动模型 v×dt 守恒——固定步长切片不改模拟结果总量）。"""
        origins = {}
        for unit in game.service.mechs.values():
            unit.move_target = (unit.x + 50.0, unit.y)  # 全员右移指令
            origins[unit.id] = (unit.x, unit.y)
        main_module.run_frame_fixed(game, 1.0 / 30.0)  # 2×1/60 子步
        fixed_disp = {uid: ((u.x - origins[uid][0]), (u.y - origins[uid][1])) for uid, u in game.service.mechs.items()}
        for unit in game.service.mechs.values():  # 复位重放（同 dt 直调单步）
            unit.x, unit.y = origins[unit.id]
            unit.move_target = (unit.x + 50.0, unit.y)
        main_module.run_frame(game, 1.0 / 30.0)
        for uid, unit in game.service.mechs.items():
            assert unit.x - origins[uid][0] == pytest.approx(fixed_disp[uid][0], abs=0.5)
            assert unit.y - origins[uid][1] == pytest.approx(fixed_disp[uid][1], abs=0.5)


class TestSourcePins:
    """源码 pin：主循环三处 run_frame_fixed 消费 + --fps 参数。"""

    def test_main_loop_consumes_run_frame_fixed(self) -> None:
        source = Path(inspect.getsourcefile(main_module) or "").read_text(encoding="utf-8")
        assert source.count("run_frame_fixed(game, elapsed)") == 3  # pak/editor-map/战役链
        assert source.count("clock.tick(args.fps)") == 3
        assert "dt = min(clock.tick(60)" not in source  # 旧锁帧调用退役

    def test_fps_default_unlocked(self) -> None:
        """--fps 缺省 0（解锁——高刷屏满速；模拟固定步长不受影响）。"""
        source = Path(inspect.getsourcefile(main_module) or "").read_text(encoding="utf-8")
        assert 'default=0,\n        metavar="N"' in source

    def test_legacy_loop_semantics_in_main_menu_untouched(self) -> None:
        """菜单/结算/编辑器循环保持 clock.tick(60)（省电——非战斗域不解锁）。"""
        source = Path(inspect.getsourcefile(main_module) or "").read_text(encoding="utf-8")
        assert source.count("clock.tick(60)") >= 8  # 存量非战斗循环原样
