"""G1 任务内容系统单测（docs/G123_MISSION_SYSTEMS_PLAN_20261217.md §2 G1）。

官方语义对照：weather.cpp 二态 / gate.cpp OpenRadius 状态机 / artlry.cpp 弹幕时序 /
布雷场单雷单发 / radio.cpp messageInfo 频道映射。含脚本动作四件（trigger.py 白名单
——非孤儿契约：动作 → 状态 → tick 编排全程断言）与 BattleService 接线（炮击致死
Fall + deathscream、触雷、重创报告、门阻挡校正）。"""

from __future__ import annotations

import math

import pytest

from pymc2.domain.entities.mech import Faction, Mech
from pymc2.domain.mission_systems import (
    ARTILLERY_SHELL_DAMAGE,
    CRIPPLED_HULL_RATIO,
    GATE_OPEN_RADIUS_PX,
    MINE_DAMAGE,
    RADIO_EVENTS,
    WEATHER_MODES,
    ArtilleryStrike,
    Gate,
    MissionSystems,
    pilot_number,
)
from pymc2.domain.scripting.mission_script import ScriptContext
from pymc2.domain.scripting.trigger import TriggerAction, apply_action
from pymc2.services.battle_service import BattleService


def _mech(unit_id: str = "px-01", x: float = 336.0, y: float = 336.0) -> Mech:
    return Mech(unit_id, Faction.PLAYER, x, y)


def _service(*mechs: Mech) -> BattleService:
    service = BattleService()
    for mech in mechs:
        service.add_mech(mech)
    return service


class TestPilotNumber:
    """radio.cpp per-warrior 频道映射：确定性 + 1-14 界内。"""

    def test_deterministic_and_bounded(self) -> None:
        for unit_id in ("px-01", "ex-01", "a", "zz-99"):
            n = pilot_number(unit_id)
            assert n == pilot_number(unit_id)  # 确定性
            assert 1 <= n <= 14

    def test_covers_low_channel(self) -> None:
        assert pilot_number("a") == sum(ord(c) for c in "a") % 14 + 1


class TestWeather:
    def test_modes_and_set(self) -> None:
        assert WEATHER_MODES == ("clear", "rain", "storm", "snow")  # A5 扩雪（weather.cpp 档位 + 程序化近似）
        systems = MissionSystems()
        assert systems.weather == "clear"
        systems.set_weather("rain")
        assert systems.weather == "rain"
        systems.set_weather("clear")
        assert systems.weather == "clear"

    def test_unknown_mode_raises(self) -> None:
        with pytest.raises(ValueError, match="unknown weather mode"):
            MissionSystems().set_weather("fog")  # snow 已入档（A5）——fog 仍未知


class TestGate:
    """gate.cpp 状态机：阵营判定 + OpenRadius 接近开启 + 离开闭合。"""

    def test_open_on_approach_and_close_on_leave(self) -> None:
        gate = Gate("g1", tiles=frozenset({(10, 10)}))
        center = (10 * 32 + 16, 10 * 32 + 16)
        assert gate.opened is False
        assert gate.update([(center[0], center[1], "player")]) is True  # 开启（变化）
        assert gate.opened is True
        assert gate.update([(center[0], center[1], "player")]) is False  # 保持（无变化）
        assert gate.update([(center[0] + 500.0, center[1], "player")]) is True  # 离开 → 闭合
        assert gate.opened is False

    def test_open_radius_boundary(self) -> None:
        gate = Gate("g1", tiles=frozenset({(0, 0)}), open_radius_px=50.0)  # tile 中心 (16,16)
        assert gate.update([(16.0 + 50.0, 16.0, "player")]) is True  # 半径边界内开启
        gate.opened = False
        assert gate.update([(16.0 + 51.0, 16.0, "player")]) is False

    def test_faction_filter(self) -> None:
        gate = Gate("g1", tiles=frozenset({(5, 5)}), faction="enemy")
        near = (5 * 32 + 16, 5 * 32 + 16)
        assert gate.update([(near[0], near[1], "player")]) is False  # 敌方门：玩家不触发
        assert gate.update([(near[0], near[1], "enemy")]) is True

    def test_blocked_tiles_reflects_closed_only(self) -> None:
        systems = MissionSystems()
        closed = Gate("g1", tiles=frozenset({(2, 2), (3, 2)}))
        opened = Gate("g2", tiles=frozenset({(8, 8)}))
        opened.opened = True
        systems.spawn_gate(closed)
        systems.spawn_gate(opened)
        assert systems.blocked_tiles() == frozenset({(2, 2), (3, 2)})


class TestArtilleryStrike:
    """artlry.cpp 时序：delay 延时 + interval 逐发 + 弹数收口 + 确定性散布。"""

    def test_delay_then_interval_pacing(self) -> None:
        # dt 取 0.25/0.5（二进制精确）——interval 边界不受浮点累计误差干扰
        strike = ArtilleryStrike(target=(100.0, 100.0), shells=3, delay_s=1.0, interval_s=0.5, seed=1)
        assert strike.tick(0.5) is None  # 延时未到
        assert strike.tick(0.5) is not None  # 1.0s 首发落弹
        assert strike.tick(0.25) is None  # interval 未到
        assert strike.tick(0.25) is not None  # 1.5s 第二发
        assert strike.tick(0.5) is not None  # 2.0s 第三发
        assert strike.tick(0.5) is None  # done 幂等
        assert strike.done is True

    def test_scatter_within_radius(self) -> None:
        radius = 96.0
        strike = ArtilleryStrike(
            target=(500.0, 500.0), shells=12, delay_s=0.0, interval_s=0.0, radius_px=radius, seed=7
        )
        for _ in range(12):
            point = strike.tick(0.016)
            assert point is not None
            assert math.hypot(point[0] - 500.0, point[1] - 500.0) <= radius

    def test_seed_determinism(self) -> None:
        points_a = [
            ArtilleryStrike(target=(0.0, 0.0), shells=4, delay_s=0.0, interval_s=0.0, seed=3).tick(1.0)
            for _ in range(4)
        ]
        points_b = [
            ArtilleryStrike(target=(0.0, 0.0), shells=4, delay_s=0.0, interval_s=0.0, seed=3).tick(1.0)
            for _ in range(4)
        ]
        assert points_a == points_b

    def test_default_damage_constant(self) -> None:
        assert ARTILLERY_SHELL_DAMAGE == 15.0


class TestMinefield:
    """布雷场：武装去重 + 单雷单发耗损。"""

    def test_add_returns_new_count_and_ignores_duplicate(self) -> None:
        systems = MissionSystems()
        assert systems.add_minefield(frozenset({(1, 1), (2, 1)})) == 2
        assert systems.add_minefield(frozenset({(2, 1), (3, 1)})) == 1  # (2,1) 已武装不重置

    def test_consume_single_shot(self) -> None:
        systems = MissionSystems()
        systems.add_minefield(frozenset({(4, 4)}))
        assert systems.consume_mine((4, 4)) is True  # 触发
        assert systems.consume_mine((4, 4)) is False  # 单雷单发
        assert systems.consume_mine((9, 9)) is False  # 未布雷

    def test_mine_damage_constant(self) -> None:
        assert MINE_DAMAGE == 20.0


class TestRadio:
    """radio.cpp messageInfo 白名单 + drain 单发消费。"""

    def test_whitelist_and_payload(self) -> None:
        assert RADIO_EVENTS == ("acknowledge", "deathscream", "mechcrippled", "hittingmines")
        systems = MissionSystems()
        systems.call_radio("acknowledge", "px-01")
        events = systems.drain_radio()
        assert len(events) == 1
        assert events[0]["event"] == "acknowledge"
        assert events[0]["unit_id"] == "px-01"
        assert events[0]["pilot"] == pilot_number("px-01")
        assert systems.drain_radio() == []  # drain 后清空

    def test_unknown_event_raises(self) -> None:
        with pytest.raises(ValueError, match="unknown radio event"):
            MissionSystems().call_radio("taunt", "px-01")


# ------------------------------------------------------------------ 脚本动作（非孤儿：动作 → 状态）


class TestTriggerG1Actions:
    def test_set_weather_action(self) -> None:
        battle = _service()
        apply_action(TriggerAction("set_weather", {"mode": "rain"}), ScriptContext(battle=battle))
        assert battle.systems.weather == "rain"

    def test_set_day_cycle_action(self) -> None:
        """W6：昼夜循环动作（缺省 start_pitch 90 正午；可覆盖）。"""
        battle = _service()
        apply_action(TriggerAction("set_day_cycle", {"period_s": 300}), ScriptContext(battle=battle))
        assert battle.systems.day_cycle_period_s == 300.0
        assert battle.systems.light_pitch == 90.0
        apply_action(
            TriggerAction("set_day_cycle", {"period_s": 600, "start_pitch": 45}),
            ScriptContext(battle=battle),
        )
        assert battle.systems.day_cycle_period_s == 600.0
        assert battle.systems.light_pitch == 45.0

    def test_add_minefield_rect_closed_interval(self) -> None:
        battle = _service()
        apply_action(TriggerAction("add_minefield", {"rect": [2, 3, 4, 4]}), ScriptContext(battle=battle))
        assert battle.systems.mine_tiles == {(x, y): True for x in (2, 3, 4) for y in (3, 4)}  # 闭区间 3×2

    def test_artillery_strike_action_defaults_and_overrides(self) -> None:
        battle = _service()
        apply_action(TriggerAction("artillery_strike", {"x": 500, "y": 300}), ScriptContext(battle=battle))
        strike = battle.systems.strikes[0]
        assert (strike.target) == (500.0, 300.0) and strike.shells == 6  # 官方缺省弹数
        apply_action(
            TriggerAction(
                "artillery_strike", {"x": 100, "y": 100, "shells": 2, "delay": 0.0, "interval": 0.1, "seed": 5}
            ),
            ScriptContext(battle=battle),
        )
        second = battle.systems.strikes[1]
        assert (second.shells, second.delay_s, second.interval_s, second.seed) == (2, 0.0, 0.1, 5)

    def test_spawn_gate_action(self) -> None:
        battle = _service()
        apply_action(
            TriggerAction("spawn_gate", {"tiles": [[12, 10], [12, 11]], "faction": "enemy"}),
            ScriptContext(battle=battle),
        )
        gate = battle.systems.gates[0]
        assert gate.tiles == frozenset({(12, 10), (12, 11)})
        assert gate.faction == "enemy"
        assert gate.open_radius_px == GATE_OPEN_RADIUS_PX  # OpenRadius 直源缺省
        assert gate.gate_id == "gate-1"  # id 自增（第二座门 gate-2）


# ------------------------------------------------------------------ BattleService 接线（非孤儿：状态 → 行为）


class TestBattleMineWiring:
    def test_mine_triggers_damage_and_radio_once(self) -> None:
        mech = _mech()  # tile (10,10)
        service = _service(mech)
        service.systems.add_minefield(frozenset({mech.tile}))
        events: list[tuple[str, dict]] = []
        service.combat_hook = lambda kind, payload: events.append((kind, payload))
        hull_before = mech.hull
        service.tick(1 / 60)
        assert mech.hull == hull_before - MINE_DAMAGE  # CT 直伤
        assert service.systems.mine_tiles[mech.tile] is False  # 耗损
        assert any(k == "impact" for k, _ in events)
        radio = [p["event"] for k, p in events if k == "radio"]  # tick 尾经 combat_hook 分发
        assert radio == ["hittingmines"]
        # 第二 tick：单雷单发不再伤害、不再报告
        hull_after = mech.hull
        service.tick(1 / 60)
        assert mech.hull == hull_after
        assert [p["event"] for k, p in events if k == "radio"] == ["hittingmines"]


class TestBattleArtilleryWiring:
    def test_strike_kills_unit_with_fall_and_deathscream_once(self) -> None:
        target = _mech("px-01", 400.0, 336.0)
        service = _service(target)
        service.systems.strikes.append(
            ArtilleryStrike(target=(400.0, 336.0), shells=2, delay_s=0.0, interval_s=0.01, damage=9999.0, seed=0)
        )
        events: list[tuple[str, dict]] = []
        service.combat_hook = lambda kind, payload: events.append((kind, payload))
        service.tick(1 / 60)
        assert target.alive is False
        assert target.falling is True  # Fall 武装（炮击致死同口径）
        assert [p["event"] for k, p in events if k == "radio"] == ["deathscream"]  # tick 尾分发
        impacts = [p for k, p in events if k == "impact"]
        assert len(impacts) == 2  # 两发落弹均发 impact（FX/音频同帧分发）
        # 收口推进：Fall 不被扫描重播（elapsed 达 1.0 收口 → 残骸）
        for _ in range(70):
            service.tick(1 / 60)
        assert target.falling is False
        assert target.fall_progress is None
        assert [p["event"] for k, p in events if k == "radio"] == ["deathscream"]  # deathscream 单发


class TestBattleCrippledWiring:
    def test_mechcrippled_reported_once_below_threshold(self) -> None:
        mech = _mech()
        service = _service(mech)
        assert CRIPPLED_HULL_RATIO == 0.3
        mech.take_damage(mech.max_hull * 0.8)  # hull 20% < 30%
        events: list[tuple[str, dict]] = []
        service.combat_hook = lambda kind, payload: events.append((kind, payload))
        service.tick(1 / 60)
        assert [p["event"] for k, p in events if k == "radio"] == ["mechcrippled"]  # tick 尾分发
        service.tick(1 / 60)
        assert [p["event"] for k, p in events if k == "radio"] == ["mechcrippled"]  # 重创报告一次每单位


class TestBattleGateWiring:
    def test_gate_opens_on_approach_and_blocks_when_closed(self) -> None:
        # 门 tile (14,10) 阵营 enemy——玩家接近不开启 → 关闭期阻挡校正回退
        mech = _mech("px-01", 12 * 32 + 16.0, 10 * 32 + 16.0)
        service = _service(mech)
        service.systems.spawn_gate(Gate("g1", tiles=frozenset({(14, 10)}), faction="enemy"))
        assert (14, 10) in service.systems.blocked_tiles()
        mech.move_to(16 * 32 + 16.0, 10 * 32 + 16.0)  # 穿门路径
        entered = False
        for _ in range(120):
            service.tick(1 / 60)
            entered = entered or mech.tile == (14, 10)
        assert entered is False  # 关闭门 tile 阻挡（从未进入）
        assert mech.x < 14 * 32  # 被回退在校正位（未穿门）
        # 门改双方阵营 → 玩家接近（≤96px）即开 → 通行
        service.systems.gates[0].faction = None
        for _ in range(120):
            service.tick(1 / 60)
            if mech.tile[0] >= 16:
                break
        assert mech.tile[0] >= 16  # 开启门 tile 可通行
        assert service.systems.gates[0].opened is True  # 接近开启（gate.cpp 语义）
