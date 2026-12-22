"""B3 打捞屏（回收选择权）单元测试。

官方直源对齐：SalvageMechArea.cpp:129-207（SalvageArea 前缀族/Rect3 列表区/
CBills 读数差额）+ :217-235（按钮 101 DONE）+ salvage_service 勾选过滤；
无资产回退（collect None=全收逐字节）与旧调用零破坏。
"""

from __future__ import annotations

import pygame
import pytest
from tests.unit.test_b2_operation_select import _battle, _group, _mission, _tree

from pymc2.domain.entities.mech import Faction, Mech, MechLocation, Weapon
from pymc2.presentation.salvage_screen import SALVAGE_CONFIRM, SalvageItem, SalvageMechState
from pymc2.services.battle_service import BattleService
from pymc2.services.campaign_state import CampaignState
from pymc2.services.mission_chain import MissionChain
from pymc2.services.salvage_service import SalvageService


def _battle_two_wrecks() -> BattleService:
    battle = BattleService()
    battle.add_mech(Mech("p1", Faction.PLAYER, 100.0, 100.0, weapon=Weapon("mlaser", 10, 300.0, 2.0)))
    for name, x in (("ex-01", 300.0), ("ex-02", 360.0)):
        enemy = Mech(name, Faction.ENEMY, x, 100.0, weapon=Weapon("mlaser", 10, 300.0, 2.0))
        enemy.chassis.apply_damage(MechLocation.CT, 36.0)  # CT 击毁（残骸完好度 >0——可折算）
        battle.add_mech(enemy)
    return battle


class TestSalvageSelection:
    def test_selected_none_collects_all(self) -> None:
        """selected=None → 全部摧毁敌方入账（存量口径逐字节不变）。"""
        state = CampaignState(campaign_id="c")
        battle = _battle_two_wrecks()
        earned = SalvageService().collect(state, battle)
        assert earned > 0
        assert state.requisition_points == earned

    def test_selected_subset_only_checked(self) -> None:
        """勾选过滤：仅勾选单位折算入账（回收选择权直源语义）。"""
        state = CampaignState(campaign_id="c")
        battle = _battle_two_wrecks()
        service = SalvageService()
        full = service.salvage_value(battle.mechs["ex-01"]) + service.salvage_value(battle.mechs["ex-02"])
        earned = service.collect(state, battle, selected={"ex-01"})
        assert earned == service.salvage_value(battle.mechs["ex-01"])
        assert earned < full
        assert state.requisition_points == earned

    def test_selected_empty_abandons_all(self) -> None:
        """空勾选集 → 全部遗弃（0 入账——选择权真实语义）。"""
        state = CampaignState(campaign_id="c")
        earned = SalvageService().collect(state, _battle_two_wrecks(), selected=set())
        assert earned == 0
        assert state.requisition_points == 0

    def test_defeat_path_keeps_auto_collect(self) -> None:
        """战败路径（selection=None）自动全收——既有语义不变。"""
        chain = MissionChain()
        state = CampaignState(campaign_id="demo")
        result = chain.complete_mission(state, _battle(victory=False), salvage_selected=None)
        assert result.victory is False
        assert result.rp_salvage == 0  # 无已摧毁敌方 → 0（自动收集口径不变）

    def test_victory_passes_selection_through(self) -> None:
        """胜利 + 勾选透传：仅勾选残骸入账（结算单一入口口径保持）。"""
        tree = _tree(_group(_mission("m1")))
        chain = MissionChain(tree=tree)
        state = CampaignState(campaign_id="official")
        battle = _battle_two_wrecks()
        result = chain.complete_mission(state, battle, salvage_selected={"ex-02"})
        assert result.victory is True
        assert result.rp_salvage == SalvageService().salvage_value(battle.mechs["ex-02"])
        assert state.requisition_points == result.rp_salvage + result.rp_reward  # 打捞 + 奖励单点入账


class TestSalvageMechState:
    def setup_method(self) -> None:
        pygame.init()
        pygame.display.set_mode((100, 100))

    def _state(self) -> SalvageMechState:
        return SalvageMechState(
            items=[SalvageItem("ex-01", "残骸甲", 30), SalvageItem("ex-02", "残骸乙", 12)],
            cbills=100,
        )

    def test_default_unchecked_and_readout(self) -> None:
        """缺省全不勾（官方勾选框语义）+ 读数差额实时。"""
        state = self._state()
        assert state.checked == set()
        assert state.checked_value == 0
        state.toggle(0)
        assert state.checked == {"ex-01"}
        assert state.checked_value == 30
        assert state.cbills + state.checked_value == 130

    def test_keyboard_toggle_and_confirm(self) -> None:
        state = self._state()
        state.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN), (0, 0), 36)
        outcome = state.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE), (0, 0), 36)
        assert outcome == ("toggle", 1)
        assert state.checked == {"ex-02"}
        assert state.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN), (0, 0), 36) == SALVAGE_CONFIRM

    def test_row_click_toggles(self) -> None:
        state = self._state()
        outcome = state.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(10, 40), button=1), (0, 0), 36, 480)
        assert outcome == ("toggle", 1)

    def test_official_row_rect_priority(self) -> None:
        """官方列表行登记区命中优先（Rect3 行勾选直源）。"""
        state = self._state()
        state._row_rects = [pygame.Rect(200, 200, 300, 30)]
        outcome = state.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(210, 210), button=1), (0, 0), 36, 480)
        assert outcome == ("toggle", 0)
        assert state.checked == {"ex-01"}


_real_pack: object | None = None


def _load_real_pack() -> object | None:
    global _real_pack
    if _real_pack is None:
        from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root

        root = default_pack_root()
        _real_pack = MC2AssetPack.load(root) if root is not None else None
    return _real_pack


@pytest.mark.skipif(_load_real_pack() is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")
class TestRealAssetSalvage:
    def test_salvage_layout_and_list_rect(self) -> None:
        """MCUI_MR_Layout 直读：SalvageArea 前缀族 + Rect3 官方数值
        （left 29 / top 95 / right 361 / bottom 490）。"""
        pack = _load_real_pack()
        layout = pack.salvage_layout  # type: ignore[attr-defined]
        assert layout is not None
        rect = pack.salvage_list_rect  # type: ignore[attr-defined]
        assert rect is not None
        assert (rect.x, rect.y, rect.w, rect.h) == (29, 95, 332, 395)
