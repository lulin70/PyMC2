"""B4 货币口径单货币化审计测试。

官方直源对齐：LogisticsData.cpp 单账本 CBills（:1328 任务奖励 addCBills /
:457-462 purchaseMech 余额门槛 / :503 sellMech 入账 / NOT_ENOUGH_RESOURCE_POINTS
拒绝反馈）。PyMC2 口径：存储键 requisition_points 单账本（旧档零迁移）+ 展示层
C_BILLS 单点（2.32 先例）——打捞（B3）/奖励入账 → 修理/购买/雇佣三消费端口径统一。
"""

from __future__ import annotations

import pygame

from pymc2.domain.entities.mech import Faction, Mech, MechLocation, Weapon
from pymc2.presentation.logistics_shell import _roster_rows
from pymc2.services.battle_service import BattleService
from pymc2.services.campaign_state import C_BILLS, CampaignState
from pymc2.services.refit_service import HIRE_COST_RP, RefitService
from pymc2.services.salvage_service import SalvageService


class TestSingleLedgerFlow:
    def test_salvage_reward_repair_hire_single_ledger(self) -> None:
        """打捞+奖励入账 → 修理/购买消费——全链单账本（官方 CBills 语义）。"""
        state = CampaignState(campaign_id="c", requisition_points=0)
        battle = BattleService()
        p1 = Mech("p1", Faction.PLAYER, 100.0, 100.0, weapon=Weapon("mlaser", 10, 300.0, 2.0))
        battle.add_mech(p1)
        state.roster.append(p1)  # 名册直挂（整备层对象——结算携带口径）
        enemy = Mech("ex-01", Faction.ENEMY, 300.0, 100.0, weapon=Weapon("mlaser", 10, 300.0, 2.0))
        enemy.chassis.apply_damage(MechLocation.CT, 36.0)  # CT 击毁（残骸完好度 >0）
        battle.add_mech(enemy)
        refit = RefitService()

        salvage = SalvageService().collect(state, battle)  # 打捞入账
        state.requisition_points += 25  # 任务奖励（官方 addCBills(ResourcePoints) 口径）
        after_income = state.requisition_points
        assert after_income == salvage + 25

        p1 = next(m for m in state.roster if m.id == "p1")
        p1.chassis.apply_damage(MechLocation.CT, 5.0)
        repair_cost = refit.repair_cost(p1)
        assert refit.repair(state, "p1") is True  # 修理消费（同账本扣减）
        assert state.requisition_points == after_income - repair_cost

        assert refit.hire(state) is not None  # 购买消费（同账本扣减）
        assert state.requisition_points == after_income - repair_cost - HIRE_COST_RP

    def test_insufficient_balance_rejections(self) -> None:
        """官方 NOT_ENOUGH_RESOURCE_POINTS 语义：余额不足三消费端口径拒绝且零副作用。"""
        state = CampaignState(campaign_id="c", requisition_points=10)
        refit = RefitService()
        mech = Mech(
            "p1",
            Faction.PLAYER,
            0.0,
            0.0,
            hull=100,
            weapon=Weapon("mlaser", 10, 300.0, 2.0),
        )
        mech.chassis.apply_damage(MechLocation.CT, 50.0)  # 缺口 50 → 修理费 25 > 余额 10
        state.roster.append(mech)
        assert refit.repair(state, "p1") is False  # 修理拒绝
        assert refit.hire(state) is None  # 购买拒绝
        assert state.requisition_points == 10 and len(state.roster) == 1  # 账本/名册零副作用


class TestDisplayLabelSingleSource:
    def test_roster_rows_use_cbills_label(self) -> None:
        """机库修理行 = C_BILLS 单点（2.32 展示层口径扩展到整备壳）。"""
        pygame.init()
        pygame.display.set_mode((100, 100))
        state = CampaignState(campaign_id="c", requisition_points=100)
        mech = Mech("p1", Faction.PLAYER, 0.0, 0.0, hull=100, weapon=Weapon("mlaser", 10, 300.0, 2.0))
        mech.chassis.apply_damage(MechLocation.CT, 10.0)
        state.roster.append(mech)
        rows = _roster_rows(state, RefitService())
        assert any("修理 -" in row and C_BILLS in row for row in rows)
        assert all("RP" not in row for row in rows)  # 旧 RP 命名清零（展示层单点）
