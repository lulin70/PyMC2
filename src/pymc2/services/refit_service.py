"""任务间整备（M5）：repair（RP→装甲修复）/ hire（RP→新机甲）/ carryover（状态携带）。

MC2 参照：logistics 层整备厂。规则口径：
- repair：修复到出厂满值，花费 = 缺口完好度 × 0.5 RP/点（向上取整）；RP 不足则
  拒绝（不做部分修复）。修复目标按 MechChassis.from_total(max_hull) 标准模板重铺
  （名册机甲均由该模板构造，出厂分配精确还原；异构底盘会被重排到模板口径）。
- hire：固定价购入新机甲（hull 100 中型底盘 + rookie 驾驶员），id 沿 px-NN 递增。
- carryover：战斗副本的存活者状态序列化回写名册（rank/装甲携带），阵亡者移除。
- 库存消费（T-A D7）：install_item 加装库存装备（同件扣一件、缺件拒绝）/
  remove_item 卸下装备回库存——单向数据流（LootService→inventory 写入、本服务消费）。
"""

from __future__ import annotations

import math
from collections.abc import Iterable

from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.domain.entities.mech_chassis import BodyPart, MechChassis
from pymc2.domain.entities.pilot import Pilot
from pymc2.services.battle_service import BattleService
from pymc2.services.campaign_state import (
    PLAYER_AC10,
    PLAYER_LLASER,
    PLAYER_MLASER,
    PLAYER_PPC,
    CampaignState,
    mech_from_dict,
    mech_to_dict,
)

REPAIR_RP_PER_INTEGRITY_POINT = 0.5
HIRE_COST_RP = 40
HIRE_HULL = 100
ROSTER_UNIT_PREFIX = "px-"

# B5 驾驶员池：官方 LogisticsData 语义（PR_MSG_ADD/REMOVE 指派/撤编免费 +
# 战后 newPilotsAvailable 补充——PilotReadyScreen.cpp:22-24/:546-551/:285 直源）。
# 程序化呼号/军衔表（官方 MCL_PR_{Name}.tga 头像按名直读留后续波）。
PILOT_POOL_CALLSIGNS: tuple[str, ...] = ("Havoc", "Falcon", "Vulture", "Zeus", "Rook", "Tusk", "Drake", "Lynx")
PILOT_POOL_MAX_RANK = 2  # 池补充军衔上限（rookie/veteran 档——官方新兵口径）

# 库存物品 → 武器规格目录（D7）：物品名 = 掉落武器名（loot_service 口径）；
# 已知名对齐 campaign_state 起始口径，未知名回退 Mech 缺省 standard 同参。
_INVENTORY_WEAPON_SPECS: dict[str, tuple[int, float, float]] = {
    PLAYER_PPC[0]: (PLAYER_PPC[1], PLAYER_PPC[2], PLAYER_PPC[3]),
    PLAYER_MLASER[0]: (PLAYER_MLASER[1], PLAYER_MLASER[2], PLAYER_MLASER[3]),
    PLAYER_LLASER[0]: (PLAYER_LLASER[1], PLAYER_LLASER[2], PLAYER_LLASER[3]),
    PLAYER_AC10[0]: (PLAYER_AC10[1], PLAYER_AC10[2], PLAYER_AC10[3]),
}
_FALLBACK_WEAPON_SPEC = (10, 400.0, 2.0)


def _weapon_spec_for_item(item_id: str) -> tuple[int, float, float]:
    """库存物品名 → 武器规格（damage/range/cooldown）；目录未知名回退缺省规格。"""
    return _INVENTORY_WEAPON_SPECS.get(item_id, _FALLBACK_WEAPON_SPEC)


class RefitService:
    """整备服务：repair / hire / carryover_survivors（无状态方法集合）。"""

    @staticmethod
    def repair_cost(mech: Mech) -> int:
        """修复到满所需 RP（缺口完好度 × 单价，向上取整；满血为 0）。"""
        missing = mech.max_hull - mech.hull
        if missing <= 0:
            return 0
        return math.ceil(missing * REPAIR_RP_PER_INTEGRITY_POINT)

    def repair(self, state: CampaignState, mech_id: str) -> bool:
        """修复名册机甲到出厂满值；RP 不足 / 已满血 / 未知 id 时拒绝并返回 False。"""
        mech = next((m for m in state.roster if m.id == mech_id), None)
        if mech is None:
            return False
        cost = self.repair_cost(mech)
        if cost <= 0 or state.requisition_points < cost:
            return False
        state.requisition_points -= cost
        restored = MechChassis.from_total(mech.max_hull)
        for location, part in restored.parts.items():
            mech.chassis.parts[location] = BodyPart(part.armor, part.structure)
        return True

    def hire(self, state: CampaignState) -> Mech | None:
        """购入新机甲（+ rookie 驾驶员）进名册尾部；RP 不足返回 None 不扣款。"""
        if state.requisition_points < HIRE_COST_RP:
            return None
        state.requisition_points -= HIRE_COST_RP
        mech_id = f"{ROSTER_UNIT_PREFIX}{self._next_roster_number(state):02d}"
        mech = Mech(
            mech_id,
            Faction.PLAYER,
            0.0,
            0.0,
            hull=HIRE_HULL,
            pilot=Pilot(f"recruit-{mech_id}"),
        )
        state.roster.append(mech)
        return mech

    # ------------------------------------------------------------------ B5 驾驶员池

    def replenish_pilots(self, state: CampaignState, count: int = 1) -> list[dict]:
        """战后驾驶员池补充（官方 newPilotsAvailable 直源语义）：程序化呼号
        循环 + 军衔循环（rookie/veteran 档），返回本次补充条目。"""
        replenished: list[dict] = []
        for _ in range(count):
            name = PILOT_POOL_CALLSIGNS[self._pool_turn(state) % len(PILOT_POOL_CALLSIGNS)]
            entry = {"name": name, "rank": (len(state.pilot_pool) + len(replenished)) % (PILOT_POOL_MAX_RANK + 1)}
            state.pilot_pool.append(entry)
            replenished.append(entry)
        return replenished

    @staticmethod
    def _pool_turn(state: CampaignState) -> int:
        """呼号轮转游标：池历史长度 + 名册占用同名数（保证同名不重复在册）。"""
        used = sum(1 for mech in state.roster if mech.pilot is not None and mech.pilot.name in PILOT_POOL_CALLSIGNS)
        return len(state.pilot_pool) + used

    def assign_pilot_from_pool(self, state: CampaignState, pool_index: int, mech_id: str) -> bool:
        """池 → 名册指派（官方 PR_MSG_ADD 直源语义）：弹池条目构造 Pilot 绑定
        名册机甲；被替换驾驶员回池（REMOVE 对偶语义保人员不丢失）。

        池越界 / 机甲未知 / 阵亡目标 → False 零副作用。"""
        if not 0 <= pool_index < len(state.pilot_pool):
            return False
        mech = next((m for m in state.roster if m.id == mech_id), None)
        if mech is None or not mech.alive:
            return False
        entry = state.pilot_pool.pop(pool_index)
        pilot = Pilot(str(entry["name"]), rank=int(entry.get("rank", 0)))
        if mech.pilot is not None:
            state.pilot_pool.append({"name": mech.pilot.name, "rank": max(iter(mech.pilot.ranks.values()), default=0)})
        mech.pilot = pilot
        return True

    def unassign_pilot(self, state: CampaignState, mech_id: str) -> bool:
        """名册 → 池撤编（官方 PR_MSG_REMOVE 直源语义）：驾驶员回池、机甲空驾。
        机甲未知 / 无驾驶员 → False 零副作用。"""
        mech = next((m for m in state.roster if m.id == mech_id), None)
        if mech is None or mech.pilot is None:
            return False
        state.pilot_pool.append({"name": mech.pilot.name, "rank": max(iter(mech.pilot.ranks.values()), default=0)})
        mech.pilot = None
        return True

    def install_item(self, state: CampaignState, mech_id: str, item_id: str) -> bool:
        """库存消费（D7）：名册机甲加装库存装备——同件存在则扣一件并挂载，不存在拒绝。

        挂载 = chassis.mount_weapon（部位槽位口径，主武器 mech.weapon 不变——加装为
        副武器）；物品名 → 武器规格查目录（未知名回退缺省规格）。未知机甲 / 库存缺件
        → False（账本零副作用）。inventory 写入方仍为 LootService（单向数据流）。
        """
        mech = next((m for m in state.roster if m.id == mech_id), None)
        if mech is None:
            return False
        if item_id not in state.inventory:
            return False
        damage, range_px, cooldown_s = _weapon_spec_for_item(item_id)
        state.inventory.remove(item_id)  # 同件扣一件（首匹配）
        mech.chassis.mount_weapon(Weapon(item_id, damage, range_px, cooldown_s))
        return True

    def remove_item(self, state: CampaignState, mech_id: str, item_id: str) -> bool:
        """卸下装备回库存（D7）：按名移除首个非主武器挂载件并入库存；未挂载拒绝。

        主武器（mech.weapon 实例）不参与卸下——出生配置口径；同件多挂时只卸一把。
        未知机甲 / 未挂载 → False（账本零副作用）。
        """
        mech = next((m for m in state.roster if m.id == mech_id), None)
        if mech is None:
            return False
        for slot in mech.chassis.slots.values():
            for weapon in slot:
                if weapon.name == item_id and weapon is not mech.weapon:
                    slot.remove(weapon)
                    state.inventory.append(item_id)
                    return True
        return False

    @staticmethod
    def carryover_survivors(state: CampaignState, battle: BattleService) -> list[str]:
        """结算携带：存活参战机甲状态回写名册（阵亡移除）；返回幸存 id（参战序）。

        P2：isinstance 门槛——名册/整备闭环保持 Mech-only（载具/炮塔为战局内资产，
        序列化与 repair 均按底盘模板，不跨关携带；存量战局全 mech，恒 True 零改动）。
        """
        survivors: list[str] = []
        carried: list[Mech] = []
        for mech in battle.mechs.values():
            if mech.faction is not Faction.PLAYER:
                continue
            if isinstance(mech, Mech) and mech.alive:
                carried.append(mech_from_dict(mech_to_dict(mech)))
                survivors.append(mech.id)
        state.roster = carried
        return survivors

    @staticmethod
    def _next_roster_number(state: CampaignState) -> int:
        """名册编号递增：解析既有 px-NN 的最大编号 +1，无解析项时按数量兜底。"""
        highest = 0
        for mech in state.roster:
            if mech.id.startswith(ROSTER_UNIT_PREFIX):
                suffix = mech.id[len(ROSTER_UNIT_PREFIX) :]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        return max(highest, len(state.roster)) + 1


def assign_pilot(mech: Mech, pilot: Pilot, units: Iterable[Mech] | None = None) -> bool:
    """服务层驾驶员换绑（W8 FR-4.2/4.5，设计 §3 契约）：pilot 绑到 mech。

    名册与战斗副本两态通用（ roster Mech / battle Mech 同构绑定）；units 提供时
    先解除该 pilot 在其他单位上的旧绑定（避免同驾双机）。阵亡目标拒绝（False）。
    面板拖拽换绑的交换编排在 presentation 层（先取被换者再两次本调用）。
    """
    if not mech.alive:
        return False
    if units is not None:
        for unit in units:
            if unit is not mech and unit.pilot is pilot:
                unit.pilot = None
    mech.pilot = pilot
    return True
