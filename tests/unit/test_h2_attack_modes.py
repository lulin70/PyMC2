"""H2 攻击模式键组单测（docs/H_UI_INTERACTION_PLAN_20261218.md §2 H2）。

原版 commands 表直源断言（missiongui.cpp:198-221）+ ALT 重排路由 + 射程层校验 +
部位瞄准（fire_at aim_location 覆盖随机判定 + TacticalOrder 序列化同构）。"""

from __future__ import annotations

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.domain.entities.mech_chassis import MechLocation
from pymc2.domain.orders.tactical_order import OrderOrigin, OrderType, TacticalOrder
from pymc2.presentation.keyboard_ref import KEYBOARD_REF_LINES
from pymc2.services.battle_service import BattleService


class StaticRng:
    """固定随机源：value=0 恒命中（kill 链路确定性）。"""

    def __init__(self, value: float) -> None:
        self.value = value

    def random(self) -> float:
        return self.value

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2


def _keydown(key: int, mod: int = 0) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod)


def _service() -> tuple[BattleService, Mech]:
    service = BattleService(rng=StaticRng(0.0))
    shooter = Mech("a", Faction.PLAYER, 100.0, 100.0, weapon=Weapon("gauss", 200, 500.0, 0.1))
    service.add_mech(shooter)
    service.add_mech(Mech("b", Faction.ENEMY, 300.0, 100.0, weapon=Weapon("ml", 5, 400.0, 9.9)))
    return service, shooter


class TestFireAtAimLocation:
    def test_aim_overrides_random_location(self) -> None:
        service, _shooter = _service()
        assert service.fire_at("a", "b", aim_location=MechLocation.HEAD) is True
        assert service.projectiles
        assert all(p.location is MechLocation.HEAD for p in service.projectiles)  # 部位锁定覆盖随机

    def test_default_path_location_unchanged(self) -> None:
        service, _shooter = _service()
        assert service.fire_at("a", "b") is True
        assert service.projectiles  # 缺省无 aim：随机判定路径照常（存量行为）


class TestModeDistance:
    def test_range_factors(self) -> None:
        ok = main_module._mode_distance_ok
        assert ok("short", 160.0, 480.0) is True  # ≤ 1/3
        assert ok("short", 170.0, 480.0) is False  # > 1/3 拒绝
        assert ok("medium", 320.0, 480.0) is True  # ≤ 2/3
        assert ok("medium", 330.0, 480.0) is False
        assert ok("long", 480.0, 480.0) is True  # 全射程
        assert ok("long", 490.0, 480.0) is False  # 超射程仍拒绝

    def test_default_and_energy_skip_distance(self) -> None:
        ok = main_module._mode_distance_ok
        assert ok("default", 9_999.0, 100.0) is True  # default/energy 不校验距离
        assert ok("energy", 9_999.0, 100.0) is True


class TestKeyTablesDirectSource:
    def test_attack_mode_keys_alt_remap(self) -> None:
        assert {  # 原版 S/M/L/A/D 语义（missiongui.cpp:198-202）
            pygame.K_s: "short",
            pygame.K_m: "medium",
            pygame.K_l: "long",
            pygame.K_a: "energy",
            pygame.K_d: "default",
        } == main_module.ATTACK_MODE_KEYS
        assert main_module.AIM_MODE_KEYS == {  # 原版小键盘 2/5/8 = 腿/臂/头（missiongui.cpp:219-221）
            pygame.K_2: MechLocation.LL,
            pygame.K_5: MechLocation.RA,
            pygame.K_8: MechLocation.HEAD,
        }
        assert pygame.K_u == main_module.AIRSTRIKE_KEY  # 原版小键盘 * 空袭（missiongui.cpp:268）

    def test_keyboard_ref_lines_updated(self) -> None:
        joined = " ".join(key for key, _action in KEYBOARD_REF_LINES)
        assert "ALT+S/M/L/A/D" in joined and "ALT+U" in joined  # 帮助浮层同步（非孤儿展示）


class TestAltRouting:
    @pytest.fixture()
    def game(self) -> main_module.Game:
        pygame.init()
        built = main_module.create_game(pygame.display.set_mode((1280, 720)), projection="top")
        return built

    def test_alt_attack_mode_toggle_and_mutex(self, game: main_module.Game) -> None:
        alt = pygame.KMOD_ALT
        main_module.handle_event(game, _keydown(pygame.K_s, alt))
        assert game.attack_mode == "short"
        main_module.handle_event(game, _keydown(pygame.K_s, alt))
        assert game.attack_mode is None  # 再按同键取消
        main_module.handle_event(game, _keydown(pygame.K_s, alt))
        main_module.handle_event(game, _keydown(pygame.K_a, alt))
        assert game.attack_mode == "energy"  # 互斥切档（原版 mState 单一激活）
        main_module.handle_event(game, _keydown(pygame.K_ESCAPE))
        assert game.attack_mode is None  # ESC 清模式

    def test_alt_aim_and_airstrike(self, game: main_module.Game) -> None:
        alt = pygame.KMOD_ALT
        main_module.handle_event(game, _keydown(pygame.K_8, alt))
        assert game.aim_mode is MechLocation.HEAD
        main_module.handle_event(game, _keydown(pygame.K_u, alt))
        assert game.airstrike_mode is True and game.aim_mode is None  # 空袭清瞄准（互斥）
        main_module.handle_event(game, _keydown(pygame.K_ESCAPE))
        assert game.airstrike_mode is False

    def test_right_click_airstrike_dispatches_strike(self, game: main_module.Game) -> None:
        alt = pygame.KMOD_ALT
        main_module.handle_event(game, _keydown(pygame.K_u, alt))
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(400, 336), button=3))
        main_module.handle_event(game, pygame.event.Event(pygame.MOUSEBUTTONUP, pos=(400, 336), button=3))
        # R4：右键指令 UP 派发（真实点击 DOWN+UP 语义）
        assert game.airstrike_mode is False  # 一次消费
        assert len(game.service.systems.strikes) == 1  # G1 炮击系统直引（非孤儿接线）
        assert game.service.systems.strikes[0].target == (400.0, 336.0)


class TestAimOrderRoundtrip:
    def test_tactical_order_aim_serialization(self) -> None:
        order = TacticalOrder(
            order_type=OrderType.ATTACK_OBJECT,
            unit_ids=("a",),
            origin=OrderOrigin.PLAYER,
            target_tile=None,
            target_unit_id="b",
            aim_location=MechLocation.RA,
        )
        restored = TacticalOrder.from_dict(order.to_dict())
        assert restored == order  # aim_location 随指令序列化（回放/存档同构）
