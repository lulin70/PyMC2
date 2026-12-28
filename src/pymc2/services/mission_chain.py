"""任务链（M5）：三个敌方编制/初始位置递进的关卡定义与开局/结算编排。

MC2 参照：campaign 层 mission 列表。每关复用 create_m4_battle 模式做编制变体：
- 名册（roster）即己方编制：开局对每台名册机甲做快照复制参战（战斗副本与名册
  对象隔离，结算时由 carryover 回写）；pilot rank 与部位装甲状态由此天然携带。
- 胜利判定：敌方全灭（含增援）；失败判定：己方全灭。
- 结算：胜利发任务奖励 + salvage；失败仅 salvage，任务指针不推进（重试当前关）。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from pymc2.domain.entities.mech import TILE_SIZE_PX, Faction, Mech, Weapon
from pymc2.domain.entities.pilot import Pilot
from pymc2.domain.entities.vehicle import Vehicle
from pymc2.infrastructure.campaign_fit import CampaignDef, GroupDef, advance_after_complete, available_missions
from pymc2.infrastructure.mission_fit import MissionPart, cluster_enemy_waves
from pymc2.infrastructure.official_units import OfficialUnitProfile, load_official_unit_profile
from pymc2.services.battle_service import BattleService, ShotRng
from pymc2.services.campaign_state import CampaignState, mech_from_dict, mech_to_dict
from pymc2.services.loot_service import collect_loot
from pymc2.services.refit_service import RefitService
from pymc2.services.salvage_service import SalvageService

ENEMY_WEAPON_DAMAGE = 15  # 与 create_m4_battle 敌方武器口径一致

PLAYER_SPAWN_ROW_TILE_Y = 10
PLAYER_SPAWN_BASE_TILE_X = 6
PLAYER_SPAWN_STEP_TILE_X = 2


@dataclass(frozen=True)
class EnemyUnitSpec:
    """敌方编制单元：出生 tile + 武器参数（复用 create_m4_battle 机甲模板）。

    is_vehicle（波5）：官方 ObjectProfile pv* 前缀 → Vehicle 入场（整体 HP/
    无热量——载具缺省 autocannon 直射炮口径）。"""

    unit_id: str
    tile: tuple[int, int]
    hull: int = 100
    weapon_damage: int = ENEMY_WEAPON_DAMAGE
    weapon_range_px: float = 360.0
    weapon_cooldown_s: float = 2.5
    pilot_name: str | None = None
    is_vehicle: bool = False
    squad: int = 0  # R13-A 官方世界坐标聚类波次号（0=未编组——单机独立激活）
    weapon_name: str | None = None  # R13-B 官方直源武器名（None = 缺省 mlaser 口径）


@dataclass(frozen=True)
class MissionDef:
    """单关定义：标题 / RP 奖励 / 敌方编制（位置与数量逐关递进）。"""

    mission_id: str
    title: str
    rp_reward: int
    enemies: tuple[EnemyUnitSpec, ...]


MISSION_CHAIN: tuple[MissionDef, ...] = (
    MissionDef(
        mission_id="m1_river_crossing",
        title="渡河突破口",
        rp_reward=25,
        enemies=(EnemyUnitSpec("ex-01", (18, 10)),),
    ),
    MissionDef(
        mission_id="m2_ridge_ambush",
        title="山脊伏击",
        rp_reward=30,
        enemies=(
            EnemyUnitSpec("ex-01", (20, 10)),
            EnemyUnitSpec("ex-02", (22, 13)),
        ),
    ),
    MissionDef(
        mission_id="m3_final_assault",
        title="决战高墙",
        rp_reward=40,
        enemies=(
            EnemyUnitSpec("ex-01", (24, 10)),
            EnemyUnitSpec("ex-02", (26, 8)),
            EnemyUnitSpec("ex-03", (26, 12), pilot_name="enemy-veteran"),
        ),
    ),
)


@dataclass
class MissionResult:
    """单关结算结果：胜负 / RP 构成（奖励+salvage）/ 损失与幸存名册 / 本次战利品。

    loot 为结算入口集中收集的战利品名序列（D7：salvage+reward+loot 单一入账入口；
    未注入 rng 的调用恒空表——存量调用零改动）。
    """

    mission_id: str
    victory: bool
    rp_reward: int
    rp_salvage: int
    lost_unit_ids: list[str]
    survivor_ids: list[str]
    loot: list[str] = field(default_factory=list)


def _tile_center(tile_x: int, tile_y: int) -> tuple[float, float]:
    return (tile_x * TILE_SIZE_PX + TILE_SIZE_PX / 2, tile_y * TILE_SIZE_PX + TILE_SIZE_PX / 2)


class MissionChain:
    """任务链编排：开局按名册布置己方 + 按关卡定义布置敌方；结算推进任务指针。

    B2 双口径：``tree is None`` → demo 单指针（MISSION_CHAIN 逐字节不变）；
    官方战役树在场 → 组/任务指针驱动（CampaignState.group_index/completed_
    missions + mission_index=组内下标）。树模式战斗内容为程序化解释——
    MISSION_CHAIN 三档编制按战役全局平坦序循环（官方任务 .fit 战斗内容回放
    超出 B2 范围，留痕）；任务元数据（FileName/显示名）直源战役树。
    """

    def __init__(
        self,
        missions: tuple[MissionDef, ...] = MISSION_CHAIN,
        tree: CampaignDef | None = None,
        titles: Mapping[str, str] | None = None,
        assets: object | None = None,
    ) -> None:
        self.missions = missions
        self.tree = tree
        self.titles = dict(titles or {})
        self._assets = assets  # 波5：官方任务 .fit 直读（缺省 None → 程序化编制回退）
        self._salvage = SalvageService()
        self._refit = RefitService()

    # ------------------------------------------------------------------ 任务指针

    def has_next(self, state: CampaignState) -> bool:
        """还有未完成的任务：树模式 = 组指针未越界；demo = mission_index 未越界。"""
        if self.tree is not None:
            return state.group_index < len(self.tree.groups)
        return state.mission_index < len(self.missions)

    def available(self, state: CampaignState) -> tuple[tuple[int, MissionDef], ...]:
        """树模式当前组可选任务（组内下标 + 程序化 MissionDef）；demo 返回空表。"""
        if self.tree is None or state.group_index >= len(self.tree.groups):
            return ()
        group = self.tree.groups[state.group_index]
        return tuple(
            (index, self._tree_mission_def(state, group, index))
            for index, _fit_mission in available_missions(group, state.completed_missions)
        )

    def current_def(self, state: CampaignState) -> MissionDef:
        """当前任务定义；越界显式报错（战役已完成）。"""
        if not self.has_next(state):
            raise IndexError(f"campaign {state.campaign_id!r} complete: no mission at index {state.mission_index}")
        if self.tree is not None:
            group = self.tree.groups[state.group_index]
            index = min(max(state.mission_index, 0), len(group.missions) - 1)
            return self._tree_mission_def(state, group, index)
        return self.missions[state.mission_index]

    def _tree_mission_def(self, state: CampaignState, group: GroupDef, index: int) -> MissionDef:
        """树任务 → MissionDef：元数据直源战役树 + 内容官方任务 .fit 直读
        （波5：[Part N] TeamID=1 敌方编制/位置/损伤——mission_fit.py 归一化
        tile 域；缺件/缺段 → 程序化 MISSION_CHAIN 三档回退——B2 口径逐字节）。"""
        fit_mission = group.missions[index]
        assert self.tree is not None  # 调用方树模式守卫（current_def/available 已保证）
        official_enemies = self._official_enemies(fit_mission.file_name)
        if official_enemies is not None:
            flat = sum(len(g.missions) for g in self.tree.groups[: state.group_index]) + index
            base = self.missions[flat % len(self.missions)]
            return MissionDef(
                mission_id=fit_mission.file_name,
                title=self.titles.get(fit_mission.file_name, fit_mission.file_name),
                rp_reward=base.rp_reward,  # 经济换算挂起留痕（官方 ResourcePoints 22000 尺度 vs 消费端 40 尺度差 500×）
                enemies=official_enemies,
            )
        flat = sum(len(g.missions) for g in self.tree.groups[: state.group_index]) + index
        base = self.missions[flat % len(self.missions)]
        return MissionDef(
            mission_id=fit_mission.file_name,
            title=self.titles.get(fit_mission.file_name, fit_mission.file_name),
            rp_reward=base.rp_reward,
            enemies=base.enemies,
        )

    def _official_enemies(self, mission_name: str) -> tuple[EnemyUnitSpec, ...] | None:
        """官方任务敌方编制 → EnemyUnitSpec 元组：CSVFile=官方机甲/载具名（unit_id
        官方名显形——HUD/百科直读）、Damage 比例 → hull 扣减、ObjectProfile pv* →
        Vehicle；R13-B 型号数值直源（官方 Objects 档案 + compbas——hull/武器逐型号
        换算，缺档案回退缺省口径留痕）；R13-A 分波 = 官方世界坐标聚类波次号
        （官方 abl patrol 区域触发语义近似——SquadNum 每台唯一无分组信息）。无资产/
        缺件/敌方空 → None 回退。"""
        if self._assets is None:
            return None
        fit = self._assets.mission_fit(mission_name)  # type: ignore[attr-defined]
        if fit is None or not getattr(fit, "enemies", None):
            return None
        profiles = self._official_unit_profiles(fit.enemies)  # type: ignore[union-attr]
        waves = cluster_enemy_waves(fit.enemies)  # type: ignore[arg-type]
        specs: list[EnemyUnitSpec] = []
        for i, (part, wave) in enumerate(zip(fit.enemies, waves, strict=False), 1):  # type: ignore[union-attr]
            profile = profiles.get(part.csv_name.lower())
            weapon = profile.primary_weapon if profile is not None else None
            if profile is not None and weapon is not None:
                base_hull = profile.hull
                weapon_name: str | None = weapon.name
                weapon_damage = weapon.damage
                weapon_range = weapon.range_px
                weapon_cooldown = weapon.cooldown_s
            else:  # 官方档案缺件 → 缺省口径（hull 100 / mlaser——R12 前口径留痕）
                base_hull = 100
                weapon_name = None
                weapon_damage = ENEMY_WEAPON_DAMAGE
                weapon_range = 360.0
                weapon_cooldown = 2.5
            hull = max(1, round(base_hull * (1.0 - part.damage)))
            specs.append(
                EnemyUnitSpec(
                    unit_id=f"{part.csv_name.lower()}-{i:02d}",
                    tile=part.tile,
                    hull=hull,
                    is_vehicle=part.is_vehicle,
                    squad=wave,
                    weapon_name=weapon_name,
                    weapon_damage=weapon_damage,
                    weapon_range_px=weapon_range,
                    weapon_cooldown_s=weapon_cooldown,
                )
            )
        return tuple(specs)

    def _official_unit_profiles(self, enemies: tuple[MissionPart, ...]) -> dict[str, OfficialUnitProfile | None]:
        """敌方型号 → OfficialUnitProfile（官方 Objects 档案直源；资产缺失 → 空表回退）。"""
        root = getattr(self._assets, "root", None)  # type: ignore[attr-defined]
        if root is None:
            return {}
        objects_dir = Path(root) / "Data" / "Objects"
        if not objects_dir.is_dir():
            return {}
        profiles: dict[str, OfficialUnitProfile | None] = {}
        for part in enemies:
            name = part.csv_name.lower()
            if name and name not in profiles:
                profiles[name] = load_official_unit_profile(part.csv_name, objects_dir)
        return profiles

    # ------------------------------------------------------------------ 开局

    def start_mission(self, state: CampaignState, *, rng: ShotRng | None = None) -> BattleService:
        """构建当前任务战局：名册快照复制参战（状态携带）+ 关卡敌方编制。"""
        mission = self.current_def(state)
        service = BattleService(rng=rng)
        for slot, roster_mech in enumerate(state.roster):
            combat_mech = mech_from_dict(mech_to_dict(roster_mech))
            combat_mech.x, combat_mech.y = _tile_center(
                PLAYER_SPAWN_BASE_TILE_X + slot * PLAYER_SPAWN_STEP_TILE_X, PLAYER_SPAWN_ROW_TILE_Y
            )
            service.add_mech(combat_mech)
        for spec in mission.enemies:
            x, y = _tile_center(*spec.tile)
            weapon = Weapon(
                spec.weapon_name or "mlaser",
                spec.weapon_damage,
                spec.weapon_range_px,
                spec.weapon_cooldown_s,
            )
            if spec.is_vehicle:
                # 波5：官方 pv* 载具入场（整体 HP/无热量——R13-B 武器直源挂载）
                service.add_mech(Vehicle(spec.unit_id, Faction.ENEMY, x, y, hp=spec.hull, weapon=weapon))
            else:
                service.add_mech(
                    Mech(
                        spec.unit_id,
                        Faction.ENEMY,
                        x,
                        y,
                        hull=spec.hull,
                        weapon=weapon,
                        pilot=Pilot(spec.pilot_name) if spec.pilot_name is not None else None,
                    )
                )
        return service

    # ------------------------------------------------------------------ 胜负判定

    @staticmethod
    def is_victory(battle: BattleService) -> bool:
        """敌全灭（至少曾有敌机甲，且当前无存活敌机甲）。"""
        enemies = [m for m in battle.mechs.values() if m.faction is Faction.ENEMY]
        return bool(enemies) and not any(m.alive for m in enemies)

    @staticmethod
    def is_defeat(battle: BattleService) -> bool:
        """己方全灭（至少曾有己方机甲，且当前无存活己方机甲）。"""
        allies = [m for m in battle.mechs.values() if m.faction is Faction.PLAYER]
        return bool(allies) and not any(m.alive for m in allies)

    # ------------------------------------------------------------------ 结算

    def complete_mission(
        self,
        state: CampaignState,
        battle: BattleService,
        *,
        rng: ShotRng | None = None,
        salvage_selected: set[str] | None = None,
    ) -> MissionResult:
        """结算当前任务：salvage 入账 + 幸存者携带回写；胜利再发奖励并推进指针。

        rng 提供时集中收集战利品入库存（D7 结算入账单一入口：salvage+reward+loot
        不再散在视图/测试层；注入 rng 沿 LootService 强制注入口径）。缺省 None 不收
        （result.loot 恒空表）——存量调用零改动。
        B3 回收选择权透传：salvage_selected 非 None → 仅收勾选单位（None=全部，
        存量/demo 口径不变）。"""
        mission = self.current_def(state)
        victory = self.is_victory(battle)
        rp_salvage = self._salvage.collect(state, battle, salvage_selected)
        lost = [m.id for m in battle.mechs.values() if m.faction is Faction.PLAYER and not m.alive]
        survivors = self._refit.carryover_survivors(state, battle)
        looted = collect_loot(state, battle, rng) if rng is not None else []
        rp_reward = mission.rp_reward if victory else 0
        if victory:
            state.requisition_points += rp_reward
            if self.tree is None:
                state.mission_index += 1
            else:
                # B2 官方进组规则（setMissionComplete 直源）：完成集合入账 +
                # advance 裁决（进组/解锁 Hidden/续关），指针按裁决落位。
                if mission.mission_id not in state.completed_missions:
                    state.completed_missions.append(mission.mission_id)
                verdict = advance_after_complete(self.tree, state.group_index, state.completed_missions)
                state.group_index = verdict.group_index
                state.mission_index = verdict.mission_index
            # B5 战后驾驶员池补充（官方 newPilotsAvailable 语义——程序化呼号轮转）
            self._refit.replenish_pilots(state, 1)
        return MissionResult(
            mission_id=mission.mission_id,
            victory=victory,
            rp_reward=rp_reward,
            rp_salvage=rp_salvage,
            lost_unit_ids=lost,
            survivor_ids=survivors,
            loot=looted,
        )
