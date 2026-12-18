"""H3 战术指令集扩全单测（docs/H_UI_INTERACTION_PLAN_20261218.md §2 H3）。

tacordr.h TACTICAL_ORDER_* 枚举直源断言 + 服务层五指令（POWER_DOWN/POWER_UP/
EJECT/WITHDRAW/CAPTURE）+ 传感器脉冲 + dispatcher 路由 + 游戏键位路由
（PageUp/Down/End/SHIFT+SPACE/CTRL+SHIFT+W/ALT+K）。"""

from __future__ import annotations

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import Faction, Mech
from pymc2.domain.entities.mech_chassis import MechLocation
from pymc2.domain.orders.tactical_order import OrderOrigin, OrderType, TacticalOrder
from pymc2.presentation.keyboard_ref import KEYBOARD_REF_LINES
from pymc2.services.battle_service import BattleObject, BattleService
from pymc2.services.order_dispatcher import OrderDispatcher


def _keydown(key: int, mod: int = 0) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod)


def _service() -> tuple[BattleService, Mech]:
    service = BattleService()
    mech = Mech("a", Faction.PLAYER, 100.0, 100.0)
    service.add_mech(mech)
    return service, mech


def _hook_events(service: BattleService) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    service.combat_hook = lambda kind, payload: events.append((kind, payload))
    return events


class TestPoweredDown:
    def test_power_down_rejects_move_fire_jump(self) -> None:
        service, mech = _service()
        service.add_mech(Mech("b", Faction.ENEMY, 300.0, 100.0))
        assert service.set_powered("a", False) is True
        assert mech.powered_down is True
        assert mech.move_target is None  # 停机清移动目标
        assert service.move_mech("a", 200.0, 100.0) is False  # 移动拒绝
        assert service.fire_at("a", "b") is False  # 开火拒绝（无弹丸）
        assert service.projectiles == []
        assert service.jump_mech("a", 164.0, 100.0) is False  # 跳跃拒绝（冷却不写）
        assert mech.jump_phase.name == "NONE"

    def test_power_up_restores(self) -> None:
        service, _mech = _service()
        service.set_powered("a", False)
        assert service.set_powered("a", True) is True
        assert service.mechs["a"].powered_down is False
        assert service.move_mech("a", 200.0, 100.0) is True  # 启机恢复行动

    def test_set_powered_unknown_or_dead(self) -> None:
        service, mech = _service()
        assert service.set_powered("zz", False) is False
        mech.apply_damage(MechLocation.CT, mech.chassis.total_integrity)
        assert service.set_powered("a", False) is False  # 已毁不受理


class TestEject:
    def test_eject_destroys_mech_without_deathscream(self) -> None:
        service, mech = _service()
        events = _hook_events(service)
        assert service.eject_mech("a") is True
        assert mech.ejected is True
        assert mech.alive is False  # CT 全毁 → 残骸链路
        service.tick(0.1)
        assert mech.falling is True  # 2.20 Fall 倒地（同官方 eject 后机体残骸）
        screams = [e for k, e in events if k == "radio" and e["event"] == "deathscream"]
        assert screams == [], "弹射驾驶员存活——免 deathscream"

    def test_normal_kill_still_screams(self) -> None:
        service, _mech = _service()
        victim = Mech("b", Faction.ENEMY, 500.0, 100.0)
        service.add_mech(victim)
        events = _hook_events(service)
        victim.apply_damage(MechLocation.CT, victim.chassis.total_integrity)
        service.tick(0.1)
        assert any(e["event"] == "deathscream" and e["unit_id"] == "b" for k, e in events if k == "radio")


class TestWithdraw:
    def test_withdraw_moves_to_edge_and_leaves(self) -> None:
        service, mech = _service()
        assert service.withdraw_mech("a") is True
        assert mech.withdrawing is True
        assert mech.move_target is not None
        assert mech.move_target[0] < mech.x  # tile (3,3) → 西边缘（最近边 tie-break）
        for _ in range(600):  # 96px/s × 1.5s 余量足够走完 ~85px
            service.tick(0.1)
            if "a" not in service.mechs:
                break
        assert "a" not in service.mechs, "抵达边缘未离场"
        assert service.withdrawn_units["a"] is mech  # 数据保留不结算
        assert service.get("a") is None

    def test_withdraw_unknown_or_immobile_rejected(self) -> None:
        service, mech = _service()
        assert service.withdraw_mech("zz") is False
        mech.apply_damage(MechLocation.CT, mech.chassis.total_integrity)
        assert service.withdraw_mech("a") is False


class TestCapture:
    def test_capture_dwell_sets_captured_and_event(self) -> None:
        service, _mech = _service()
        obj = BattleObject(index=7, x=164.0, y=100.0, captureable=True)
        service.add_object(obj)
        events = _hook_events(service)
        assert service.capture_object("a", (5, 3)) is True  # 对象 tile
        for _ in range(200):  # 64px ≈ 0.7s + 驻留判定
            service.tick(0.1)
            if obj.captured:
                break
        assert obj.captured is True
        assert any(k == "object_captured" for k, _e in events)
        events.clear()
        service.tick(0.1)
        assert not any(k == "object_captured" for k, _e in events), "占领事件重复派发"

    def test_capture_rejects_non_captureable_or_missing(self) -> None:
        service, _mech = _service()
        service.add_object(BattleObject(index=1, x=164.0, y=100.0))  # 缺省不可占领
        assert service.capture_object("a", (5, 3)) is False
        assert service.capture_object("a", (9, 9)) is False  # 该 tile 无可占领对象


class TestSensorStrike:
    def test_pulse_ticks_and_expires(self) -> None:
        service, _mech = _service()
        service.sensor_strike((300.0, 300.0))
        strike = service.sensor_strikes[0]
        assert strike.radius_px == 300.0 and strike.remaining_s == pytest.approx(8.0)
        service.tick(1.0)
        assert strike.remaining_s == pytest.approx(7.0)
        for _ in range(100):  # 8s 计时耗尽出列
            service.tick(0.1)
        assert service.sensor_strikes == []


class TestOrderTypesDirectSource:
    def test_order_type_enum_values(self) -> None:
        # tacordr.h TACTICAL_ORDER_* 直源（H3 扩全段）
        assert OrderType.CAPTURE.value == "capture"
        assert OrderType.WITHDRAW.value == "withdraw"
        assert OrderType.EJECT.value == "eject"
        assert OrderType.POWER_DOWN.value == "power_down"
        assert OrderType.POWER_UP.value == "power_up"

    def test_h3_key_constants(self) -> None:
        assert main_module.POWER_DOWN_KEY == pygame.K_PAGEDOWN  # 原版 KEY_NEXT
        assert main_module.POWER_UP_KEY == pygame.K_PAGEUP  # 原版 KEY_PRIOR
        assert main_module.EJECT_KEY == pygame.K_END  # 原版 KEY_END
        assert main_module.RUN_KEY == pygame.K_SPACE  # 原版 KEY_SPACE（SHIFT 重排）
        assert main_module.RUN_SPEED_FACTOR == 1.5
        assert pygame.K_k == main_module.SENSOR_STRIKE_KEY  # 原版小键盘 ÷ 重排

    def test_keyboard_ref_lines_updated(self) -> None:
        joined = " ".join(key for key, _action in KEYBOARD_REF_LINES)
        assert "SHIFT+SPACE" in joined
        assert "PageUp / PageDown" in joined
        assert "End" in joined
        assert "ALT+K" in joined
        assert "CTRL+SHIFT+W" in joined


class TestDispatcherRouting:
    def test_power_down_and_up(self) -> None:
        service, mech = _service()
        dispatcher = OrderDispatcher()
        assert dispatcher.dispatch(TacticalOrder(OrderType.POWER_DOWN, ("a",), OrderOrigin.PLAYER, None, None), service)
        assert mech.powered_down is True
        assert dispatcher.dispatch(TacticalOrder(OrderType.POWER_UP, ("a",), OrderOrigin.PLAYER, None, None), service)
        assert mech.powered_down is False

    def test_eject_and_withdraw_actions(self) -> None:
        service, mech = _service()
        dispatcher = OrderDispatcher()
        assert dispatcher.dispatch(TacticalOrder(OrderType.EJECT, ("a",), OrderOrigin.PLAYER, None, None), service)
        assert mech.ejected is True and mech.alive is False
        assert (
            dispatcher.dispatch(TacticalOrder(OrderType.WITHDRAW, ("a",), OrderOrigin.PLAYER, None, None), service)
            is False
        )  # 已毁拒绝
        service2, mech2 = _service()
        assert dispatcher.dispatch(TacticalOrder(OrderType.WITHDRAW, ("a",), OrderOrigin.PLAYER, None, None), service2)
        assert mech2.withdrawing is True

    def test_capture_routes_to_service(self) -> None:
        service, _mech = _service()
        service.add_object(BattleObject(index=3, x=164.0, y=100.0, captureable=True))
        dispatcher = OrderDispatcher()
        assert dispatcher.dispatch(TacticalOrder(OrderType.CAPTURE, ("a",), OrderOrigin.PLAYER, (5, 3), None), service)
        assert len(service._capture_pending) == 1
        assert (
            dispatcher.dispatch(TacticalOrder(OrderType.CAPTURE, ("a",), OrderOrigin.PLAYER, (9, 9), None), service)
            is False
        )


class TestGameKeyRouting:
    @pytest.fixture()
    def game(self) -> main_module.Game:
        pygame.init()
        built = main_module.create_game(pygame.display.set_mode((1280, 720)), projection="top")
        return built

    def _select(self, game: main_module.Game) -> str:
        uid = next(iter(game.service.mechs))
        game.service.selected_ids = [uid]
        return uid

    def test_power_keys_issue_orders(self, game: main_module.Game) -> None:
        uid = self._select(game)
        main_module.handle_event(game, _keydown(pygame.K_PAGEDOWN))
        assert game.dispatcher.order_log[-1].order_type is OrderType.POWER_DOWN
        assert game.service.mechs[uid].powered_down is True
        main_module.handle_event(game, _keydown(pygame.K_PAGEUP))
        assert game.service.mechs[uid].powered_down is False

    def test_eject_key_issues_order(self, game: main_module.Game) -> None:
        uid = self._select(game)
        main_module.handle_event(game, _keydown(pygame.K_END))
        assert game.dispatcher.order_log[-1].order_type is OrderType.EJECT
        assert game.service.mechs[uid].ejected is True

    def test_withdraw_hotkey_issues_order(self, game: main_module.Game) -> None:
        uid = self._select(game)
        mod = pygame.KMOD_CTRL | pygame.KMOD_SHIFT
        main_module.handle_event(game, _keydown(pygame.K_w, mod))
        assert game.dispatcher.order_log[-1].order_type is OrderType.WITHDRAW
        assert game.service.mechs[uid].withdrawing is True

    def test_run_mode_toggle_and_speed(self, game: main_module.Game) -> None:
        unit = next(m for m in game.service.mechs.values() if m.faction.value == "player")

        def step() -> float:
            unit.x, unit.y = 500.0, 500.0
            unit.move_target = None
            unit.move_to(900.0, 500.0)
            x0 = unit.x
            main_module.run_frame(game, 1 / 60)
            return unit.x - x0

        walk = step()
        main_module.handle_event(game, _keydown(pygame.K_SPACE, pygame.KMOD_SHIFT))
        assert game.run_mode is True
        run = step()
        main_module.handle_event(game, _keydown(pygame.K_SPACE, pygame.KMOD_SHIFT))
        assert game.run_mode is False
        assert run == pytest.approx(walk * main_module.RUN_SPEED_FACTOR, rel=0.05)

    def test_alt_k_sensor_strike(self, game: main_module.Game) -> None:
        main_module.handle_event(game, _keydown(pygame.K_k, pygame.KMOD_ALT))
        assert len(game.service.sensor_strikes) == 1
