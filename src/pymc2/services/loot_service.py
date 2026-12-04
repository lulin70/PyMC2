"""战利品掉落服务（W9 2.19，M4 随机与经济组）：击毁敌方机甲概率掉落装备。

MC2 参照：战后 salvage/loot——击毁机甲留下可回收装备，入战役库存。
口径（W9_DESIGN §1 M4 / 需求 FR-B2）：
- 掉落概率 30%（LOOT_DROP_CHANCE）；物品 = 被击毁机甲底盘可配武器表（挂载武器）
  随机一项；无挂载武器 → 恒不掉落；
- RNG 注入强制（security 评审条件，W4 ShotRng 先例）：本模块零 random 导入；
  LootService 构造缺 rng 报错——随机序列可注入、可复现；
- 掉落入 CampaignState.inventory: list[str]（序列化缺键默认空表，W8 先例）。
"""

from __future__ import annotations

from typing import NamedTuple

from pymc2.domain.entities.mech import Faction
from pymc2.domain.entities.unit import Unit
from pymc2.domain.systems.ballistic import ShotRng
from pymc2.services.battle_service import BattleService
from pymc2.services.campaign_state import CampaignState

# 2.19 DOD：击毁敌机甲 30% 概率掉落装备（20 次击毁采样掉落 6±2）。
LOOT_DROP_CHANCE = 0.3


class Loot(NamedTuple):
    """单次掉落结果：物品名（武器名）+ 来源单位 id（战报/断言用）。"""

    item_id: str
    source_unit_id: str


def roll_drop(rng: ShotRng, mech: Unit, *, drop_chance: float = LOOT_DROP_CHANCE) -> Loot | None:
    """单台击毁掉落判定（契约签名 roll_drop(rng, mech)）：drop_chance 概率掉落该机甲
    底盘挂载武器表随机一项；无挂载武器或未命中概率 → None。随机只走注入 rng。"""
    pool = mech.weapons
    if not pool:
        return None
    if rng.random() >= drop_chance:
        return None
    weapon = pool[int(rng.random() * len(pool))]
    return Loot(weapon.name, mech.id)


class LootService:
    """战利品服务：构造强制注入 rng（缺参 TypeError / 显式 None ValueError）。

    roll_drop 为契约 API（rng 显式传入，可复现）；collect 在结算期对全部已摧毁
    敌方单位逐台判定并写入战役库存（用构造注入的 rng）。
    """

    def __init__(self, rng: ShotRng, *, drop_chance: float = LOOT_DROP_CHANCE) -> None:
        if rng is None:
            raise ValueError("LootService requires an injected rng (global random is banned)")
        self._rng = rng
        self.drop_chance = drop_chance

    def roll_drop(self, rng: ShotRng, mech: Unit) -> Loot | None:
        """契约 API（W9_DESIGN §3）：单台击毁掉落判定。"""
        return roll_drop(rng, mech, drop_chance=self.drop_chance)

    def collect(self, state: CampaignState, battle: BattleService) -> list[str]:
        """结算期收集：全部已摧毁敌方单位逐台判定掉落，入战役库存；返回本次收集的
        物品名序列（战报用，保参战字典序）。"""
        collected: list[str] = []
        for mech in battle.mechs.values():
            if mech.faction is not Faction.ENEMY or mech.alive:
                continue
            loot = roll_drop(self._rng, mech, drop_chance=self.drop_chance)
            if loot is None:
                continue
            state.inventory.append(loot.item_id)
            collected.append(loot.item_id)
        return collected


def collect_loot(state: CampaignState, battle: BattleService, rng: ShotRng) -> list[str]:
    """结算期战利品收集（组合根入口）：以注入 rng 逐台判定已摧毁敌方单位并入库存。"""
    return LootService(rng).collect(state, battle)
