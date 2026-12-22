"""B5 驾驶员雇佣市场（池指派）单元测试。

官方直源对齐：PilotReadyScreen.cpp:22-24（PR_MSG_ADD=62/REMOVE=63）+
:546-551（addSelectedPilot/removeSelectedPilot）+ LogisticsData.cpp:285
newPilotsAvailable 战后补充；池指派免费（无雇佣扣费——购买才扣 C-Bills）；
旧档 pilot_pool 缺键零迁移。
"""

from __future__ import annotations

import pygame
from tests.unit.test_b2_operation_select import _battle, _group, _mission, _tree

from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.domain.entities.pilot import Pilot
from pymc2.services.campaign_state import CampaignState
from pymc2.services.mission_chain import MissionChain
from pymc2.services.refit_service import RefitService
from pymc2.services.salvage_service import SalvageService


def _state_with_roster() -> CampaignState:
    state = CampaignState(campaign_id="c")
    state.roster.append(Mech("px-01", Faction.PLAYER, 0.0, 0.0, hull=100, weapon=Weapon("mlaser", 10, 300.0, 2.0)))
    return state


class TestPilotPool:
    def test_replenish_pool_appends_entries(self) -> None:
        """战后补充：程序化呼号 + 军衔循环（官方 newPilotsAvailable 语义）。"""
        state = CampaignState(campaign_id="c")
        refit = RefitService()
        entries = refit.replenish_pilots(state, 2)
        assert len(state.pilot_pool) == 2
        assert entries[0]["name"] in {"Havoc", "Falcon", "Vulture", "Zeus", "Rook", "Tusk", "Drake", "Lynx"}
        assert 0 <= entries[0]["rank"] <= 2

    def test_assign_from_pool_replaces_and_returns_pilot(self) -> None:
        """PR_MSG_ADD：池→机甲指派（弹池 + 构造 Pilot）；被替换驾驶员回池。"""
        state = _state_with_roster()
        state.roster[0].pilot = Pilot("old-hand")  # 在册驾驶员（将被替换回池）
        refit = RefitService()
        refit.replenish_pilots(state, 1)
        assert refit.assign_pilot_from_pool(state, 0, "px-01") is True
        assert state.pilot_pool[0]["name"] == "old-hand"  # 被替换者回池（REMOVE 对偶）
        assert state.roster[0].pilot is not None
        assert state.roster[0].pilot.name != "old-hand"

    def test_unassign_returns_to_pool(self) -> None:
        """PR_MSG_REMOVE：名册 → 池撤编（机甲空驾 + 人员入池）。"""
        state = _state_with_roster()
        state.roster[0].pilot = Pilot("old-hand")
        refit = RefitService()
        assert refit.unassign_pilot(state, "px-01") is True
        assert state.roster[0].pilot is None
        assert len(state.pilot_pool) == 1
        assert refit.unassign_pilot(state, "px-01") is False  # 无驾驶员拒绝

    def test_pool_bounds_and_unknown_mech(self) -> None:
        state = CampaignState(campaign_id="c")
        refit = RefitService()
        assert refit.assign_pilot_from_pool(state, 0, "px-01") is False  # 池空越界
        refit.replenish_pilots(state, 1)
        assert refit.assign_pilot_from_pool(state, 5, "px-99") is False  # 机甲未知

    def test_pool_serialization_roundtrip_and_old_save(self) -> None:
        state = CampaignState(campaign_id="c", pilot_pool=[{"name": "Havoc", "rank": 1}])
        restored = CampaignState.from_dict(state.to_dict())
        assert restored.pilot_pool == [{"name": "Havoc", "rank": 1}]
        old = CampaignState.from_dict({"campaign_id": "c", "mission_index": 0, "requisition_points": 0, "roster": []})
        assert old.pilot_pool == []  # 旧档缺键零迁移

    def test_victory_replenishes_pool(self) -> None:
        """胜利结算战后补池 +1（官方 newPilotsAvailable 直源语义）。"""
        tree = _tree(_group(_mission("m1")))
        chain = MissionChain(tree=tree)
        state = CampaignState(campaign_id="c")
        chain.complete_mission(state, _battle(victory=True))
        assert len(state.pilot_pool) == 1


class TestPilotStageInteraction:
    def setup_method(self) -> None:
        pygame.init()
        pygame.display.set_mode((100, 100))

    def _rows(self, state: CampaignState) -> tuple[list[str], list[tuple[str, int | str]]]:
        from pymc2.presentation.logistics_shell import _pilot_stage_rows

        return _pilot_stage_rows(state)

    def test_rows_pool_first_roster_after(self) -> None:
        state = _state_with_roster()
        RefitService().replenish_pilots(state, 2)
        rows, actions = self._rows(state)
        assert len(rows) == 3 and len(actions) == 3
        assert actions[0] == ("assign", 0) and actions[1] == ("assign", 1)
        assert actions[2] == ("unassign", "px-01")

    def test_keyboard_assign_flow(self) -> None:
        """ENTER 池行 → 指派到首台存活名册机甲（官方 ADD 直源语义）。"""
        state = _state_with_roster()
        RefitService().replenish_pilots(state, 1)
        shell_refit = RefitService()
        from pymc2.presentation.logistics_shell import RefitShellState

        shell = RefitShellState()
        shell.stage = 2
        event = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)
        assert shell._handle_pilot_stage(state, shell_refit, event) == "assign"
        assert state.roster[0].pilot is not None
        assert len(state.pilot_pool) == 0  # 弹池指派（原机甲无驾驶员——无回池条目）

    def test_click_roster_row_unassigns(self) -> None:
        """点击在册行 → 撤编回池（官方 REMOVE 直源语义；SHELL_OFFSET 几何）。"""
        from pymc2.presentation.logistics_shell import PILOT_ROW_ORIGIN, PILOT_ROW_STEP, SHELL_OFFSET, RefitShellState

        state = _state_with_roster()
        state.roster[0].pilot = Pilot("old-hand")
        refit = RefitService()
        shell = RefitShellState()
        shell.stage = 2
        rows, actions = self._rows(state)
        roster_row = next(i for i, (kind, _t) in enumerate(actions) if kind == "unassign")
        ox, oy = SHELL_OFFSET
        click = pygame.event.Event(
            pygame.MOUSEBUTTONDOWN,
            pos=(ox + PILOT_ROW_ORIGIN[0] + 10, oy + PILOT_ROW_ORIGIN[1] + roster_row * PILOT_ROW_STEP + 5),
            button=1,
        )
        assert shell._handle_pilot_stage(state, refit, click) == "unassign"
        assert state.roster[0].pilot is None

    def test_empty_stage_advances_via_generic_path(self) -> None:
        """池空且名册空 → _handle_pilot_stage 返回 None（通用 ENTER 推进原语义）。"""
        state = CampaignState(campaign_id="c")
        from pymc2.presentation.logistics_shell import RefitShellState

        shell = RefitShellState()
        shell.stage = 2
        event = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)
        assert shell._handle_pilot_stage(state, RefitService(), event) is None


# 防未用导入告警（SalvageService 供语义对照——官方指派免费/购买才扣费）。
_ = SalvageService
