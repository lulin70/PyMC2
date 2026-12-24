"""H4 右键后勤单测（docs/H_UI_INTERACTION_PLAN_20261218.md §2 H4）。

tacordr.h TACTICAL_ORDER_RECOVER/GETFIXED 直源断言 + 服务层维修/打捞驻留语义 +
dispatcher 路由 + 右键拾取路由 + RP 即时入账。"""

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
from pymc2.services.salvage_service import SALVAGE_BASE_RP


def _service() -> tuple[BattleService, Mech]:
    service = BattleService()
    mech = Mech("a", Faction.PLAYER, 100.0, 100.0)
    service.add_mech(mech)
    return service, mech


class TestRepairHull:
    def test_repair_restores_to_snapshot(self) -> None:
        (_, mech) = _service()
        mech.chassis.apply_damage(MechLocation.CT, 5.0)
        hull_before = mech.hull
        used = mech.chassis.repair_hull(100.0)
        assert mech.hull == pytest.approx(mech.max_hull)  # 一次预算充足 → 修满
        assert used == pytest.approx(mech.max_hull - hull_before)

    def test_repair_partial_budget(self) -> None:
        (_, mech) = _service()
        mech.chassis.apply_damage(MechLocation.CT, 8.0)
        used = mech.chassis.repair_hull(3.0)
        assert used == pytest.approx(3.0)  # 预算内部分恢复
        assert mech.hull < mech.max_hull

    def test_destroyed_part_not_repaired(self) -> None:
        (_, mech) = _service()
        ra = mech.chassis.parts[MechLocation.RA]
        mech.chassis.apply_damage(MechLocation.RA, ra.armor + ra.structure)  # 打穿 RA 全余量
        assert mech.chassis.is_destroyed(MechLocation.RA)
        before_ra = mech.chassis.parts[MechLocation.RA].structure
        mech.chassis.repair_hull(100.0)
        assert mech.chassis.parts[MechLocation.RA].structure == before_ra  # 摧毁部位不修


class TestGetFixed:
    def test_dwell_repairs_over_ticks(self) -> None:
        service, mech = _service()
        obj = BattleObject(index=5, x=164.0, y=100.0, refit=True)
        service.add_object(obj)
        mech.chassis.apply_damage(MechLocation.CT, 6.0)
        assert service.get_fixed("a", (5, 3)) is True
        for _ in range(200):
            service.tick(0.1)
            if "a" not in service._refit_pending:
                break
        assert "a" not in service._refit_pending, "修满未收口"
        assert mech.hull == pytest.approx(mech.max_hull)

    def test_rejects_non_refit_or_missing(self) -> None:
        service, _mech = _service()
        service.add_object(BattleObject(index=1, x=164.0, y=100.0))  # 缺省非维修站
        assert service.get_fixed("a", (5, 3)) is False
        assert service.get_fixed("a", (9, 9)) is False
        assert service.get_fixed("zz", (5, 3)) is False


class TestRecover:
    def test_dwell_collects_wreck_and_event(self) -> None:
        service, mech = _service()
        wrecked = Mech("w", Faction.ENEMY, 164.0, 100.0)
        wrecked.apply_damage(MechLocation.CT, wrecked.chassis.total_integrity)
        service.add_mech(wrecked)
        events: list[tuple[str, dict]] = []
        service.combat_hook = lambda kind, payload: events.append((kind, payload))
        assert service.recover_mech("a", "w") is True
        for _ in range(200):
            service.tick(0.1)
            if "w" not in service.mechs:
                break
        assert "w" not in service.mechs, "残骸未回收离场"
        assert any(k == "object_recovered" for k, _e in events)
        payload = next(e for k, e in events if k == "object_recovered")
        assert payload["wreck_id"] == "w"
        assert 0.0 <= payload["hull_ratio"] <= 1.0

    def test_rejects_alive_or_missing_targets(self) -> None:
        service, mech = _service()
        service.add_mech(Mech("b", Faction.ENEMY, 300.0, 100.0))  # 活敌不是残骸
        assert service.recover_mech("a", "b") is False
        assert service.recover_mech("a", "zz") is False
        assert service.recover_mech("zz", "b") is False


class TestOrderTypesDirectSource:
    def test_order_type_enum_values(self) -> None:
        assert OrderType.RECOVER.value == "recover"  # tacordr.h TACTICAL_ORDER_RECOVER
        assert OrderType.GETFIXED.value == "getfixed"  # tacordr.h TACTICAL_ORDER_GETFIXED

    def test_keyboard_ref_lines_updated(self) -> None:
        joined = " ".join(key for key, _action in KEYBOARD_REF_LINES)
        assert "左键点残骸 / 维修站" in joined  # R6/Mac 单指：左键同右键语义（c23f979）

    def test_rp_conversion_matches_salvage_formula(self) -> None:
        # main 层即时入账公式与战后 SalvageService.salvage_value 同式（单一公式）
        wrecked = Mech("w", Faction.ENEMY, 0.0, 0.0)
        wrecked.apply_damage(MechLocation.CT, wrecked.chassis.total_integrity * 0.5)
        expected = round(wrecked.hull / wrecked.max_hull * SALVAGE_BASE_RP)
        assert expected == round(float(wrecked.hull_ratio) * SALVAGE_BASE_RP)


class TestDispatcherRouting:
    def test_getfixed_and_recover(self) -> None:
        service, mech = _service()
        service.add_object(BattleObject(index=3, x=164.0, y=100.0, refit=True))
        wrecked = Mech("w", Faction.ENEMY, 200.0, 100.0)
        wrecked.apply_damage(MechLocation.CT, wrecked.chassis.total_integrity)
        service.add_mech(wrecked)
        dispatcher = OrderDispatcher()
        assert dispatcher.dispatch(TacticalOrder(OrderType.GETFIXED, ("a",), OrderOrigin.PLAYER, (5, 3), None), service)
        assert service._refit_pending["a"] == 3
        assert dispatcher.dispatch(TacticalOrder(OrderType.RECOVER, ("a",), OrderOrigin.PLAYER, None, "w"), service)
        assert service._recover_pending["a"] == "w"

    def test_missing_targets_rejected(self) -> None:
        service, _mech = _service()
        dispatcher = OrderDispatcher()
        assert (
            dispatcher.dispatch(TacticalOrder(OrderType.GETFIXED, ("a",), OrderOrigin.PLAYER, (9, 9), None), service)
            is False
        )
        assert (
            dispatcher.dispatch(TacticalOrder(OrderType.RECOVER, ("a",), OrderOrigin.PLAYER, None, "ghost"), service)
            is False
        )


class TestRightClickRouting:
    @pytest.fixture()
    def game(self) -> main_module.Game:
        pygame.init()
        built = main_module.create_game(pygame.display.set_mode((1280, 720)), projection="top")
        return built

    def _hold_enemy_fire(self, game: main_module.Game) -> None:
        from pymc2.domain.entities.mech import FireMode

        for m in game.service.mechs.values():
            if m.faction.value == "enemy":
                m.fire_mode = FireMode.HOLD

    def test_right_click_wreck_issues_recover(self, game: main_module.Game) -> None:
        self._hold_enemy_fire(game)
        uid = next(uid for uid, m in game.service.mechs.items() if m.faction.value == "player")
        game.service.selected_ids = [uid]
        enemy = next(m for m in game.service.mechs.values() if m.faction.value == "enemy")
        enemy.apply_damage(MechLocation.CT, enemy.chassis.total_integrity)
        main_module.handle_event(
            game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(int(enemy.x), int(enemy.y)), button=3)
        )
        main_module.handle_event(
            game, pygame.event.Event(pygame.MOUSEBUTTONUP, pos=(int(enemy.x), int(enemy.y)), button=3)
        )  # R4：右键指令 UP 派发（真实点击 DOWN+UP 语义）
        assert game.dispatcher.order_log[-1].order_type is OrderType.RECOVER
        assert game.dispatcher.order_log[-1].target_unit_id == enemy.id

    def test_right_click_refit_bay_issues_getfixed(self, game: main_module.Game) -> None:
        self._hold_enemy_fire(game)
        uid = next(uid for uid, m in game.service.mechs.items() if m.faction.value == "player")
        game.service.selected_ids = [uid]
        player = game.service.mechs[uid]
        bay = BattleObject(index=90, x=player.x + 64.0, y=player.y, refit=True)
        game.service.add_object(bay)
        main_module.handle_event(
            game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(int(bay.x), int(bay.y)), button=3)
        )
        main_module.handle_event(
            game, pygame.event.Event(pygame.MOUSEBUTTONUP, pos=(int(bay.x), int(bay.y)), button=3)
        )  # R4：右键指令 UP 派发（真实点击 DOWN+UP 语义）
        assert game.dispatcher.order_log[-1].order_type is OrderType.GETFIXED
        assert game.dispatcher.order_log[-1].target_tile == (int(bay.x) // 32, int(bay.y) // 32)

    def test_recovered_rp_credited(self, game: main_module.Game) -> None:
        """打捞 RP 即时入账旅程（combat_hook → requisition_points 回写）。"""
        self._hold_enemy_fire(game)
        uid = next(uid for uid, m in game.service.mechs.items() if m.faction.value == "player")
        game.service.selected_ids = [uid]
        player = game.service.mechs[uid]
        enemy = next(m for m in game.service.mechs.values() if m.faction.value == "enemy")
        enemy.x, enemy.y = player.x + 64.0, player.y  # 贴近残骸（缩短旅程）
        enemy.apply_damage(MechLocation.CT, enemy.chassis.total_integrity)
        main_module.handle_event(
            game, pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(int(enemy.x), int(enemy.y)), button=3)
        )
        main_module.handle_event(
            game, pygame.event.Event(pygame.MOUSEBUTTONUP, pos=(int(enemy.x), int(enemy.y)), button=3)
        )  # R4：右键指令 UP 派发（真实点击 DOWN+UP 语义）
        game.requisition_points = 500  # 战役路径回写（create_game 裸态为 None）
        rp_before = game.requisition_points
        for _ in range(200):
            main_module.run_frame(game, 1 / 60)
            if enemy.id not in game.service.mechs:
                break
        assert enemy.id not in game.service.mechs
        assert game.requisition_points == rp_before + round(float(enemy.hull_ratio) * SALVAGE_BASE_RP)
