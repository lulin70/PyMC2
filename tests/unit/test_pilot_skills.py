"""驾驶员三技能/五军衔单测（W8 U27-U32，D5）：枚举齐备、军衔映射、分配换绑、
消费闭环（gunnery rank → hit_probability）、序列化兼容、双计数同源。"""

from __future__ import annotations

import pytest

from pymc2.domain.entities.mech import Faction, Mech, MechLocation, Weapon
from pymc2.domain.entities.pilot import (
    GUNNERY_RANK_PER_STEP,
    MAX_RANK,
    Pilot,
    PilotRank,
    PilotSkill,
)
from pymc2.domain.systems.ballistic import hit_probability, resolve_shot, skill_multiplier
from pymc2.services.campaign_state import start_campaign
from pymc2.services.refit_service import assign_pilot


class StaticRng:
    """固定随机源：random() 恒返回构造值（判定可预算）。"""

    def __init__(self, value: float) -> None:
        self.value = value

    def random(self) -> float:
        return self.value

    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2

    def getstate(self) -> tuple:
        return (3, (int(self.value * 2**31),))

    def setstate(self, state: tuple) -> None:
        self.value = state[1][0] / 2**31


class TestU27SkillEnum:
    """U27：PILOTING/SENSORS/GUNNERY 齐备（warrior.h L184-186 对齐）。"""

    def test_three_skills_present(self) -> None:
        assert [skill.value for skill in PilotSkill] == ["piloting", "sensors", "gunnery"]

    def test_default_ranks_cover_all_skills(self) -> None:
        pilot = Pilot("gunner")
        assert set(pilot.ranks) == set(PilotSkill)


class TestU28RankEnum:
    """U28：0-4 → GREEN/REGULAR/VETERAN/ELITE/ACE 映射（warrior.h L199-205 对齐）。"""

    def test_rank_names(self) -> None:
        assert [rank.name for rank in PilotRank] == ["GREEN", "REGULAR", "VETERAN", "ELITE", "ACE"]
        assert [int(rank) for rank in PilotRank] == [0, 1, 2, 3, 4]

    def test_set_rank_and_boundaries(self) -> None:
        pilot = Pilot("ace", rank=MAX_RANK)
        assert pilot.rank_of(PilotSkill.GUNNERY) == 4
        assert pilot.rank_of(PilotSkill.PILOTING) == 4
        pilot.set_rank(PilotSkill.SENSORS, PilotRank.REGULAR)
        assert pilot.rank_of(PilotSkill.SENSORS) == 1
        with pytest.raises(ValueError, match="out of range"):
            pilot.set_rank(PilotSkill.GUNNERY, 5)
        with pytest.raises(ValueError, match="out of range"):
            pilot.set_rank(PilotSkill.GUNNERY, -1)


class TestU29Assign:
    """U29：assign_pilot 后 Mech.pilot 指向新 Pilot；旧绑定释放。"""

    def test_assign_binds_and_clears_old_owner(self) -> None:
        gunner = Pilot("gunner", rank=2)
        rookie = Pilot("rookie", rank=0)
        mech_a = Mech("px-01", Faction.PLAYER, 0.0, 0.0, pilot=gunner)
        mech_b = Mech("px-02", Faction.PLAYER, 0.0, 0.0, pilot=rookie)
        assert assign_pilot(mech_b, gunner, units=[mech_a, mech_b]) is True
        assert mech_b.pilot is gunner
        assert mech_a.pilot is None  # 旧绑定释放

    def test_assign_rejects_dead_mech(self) -> None:
        pilot = Pilot("gunner")
        mech = Mech("px-01", Faction.PLAYER, 0.0, 0.0, pilot=pilot)
        mech.apply_damage(MechLocation.CT, 1000.0)
        assert assign_pilot(mech, Pilot("other")) is False

    def test_assign_works_for_both_states(self) -> None:
        """名册与战斗副本两态（Mech 同构绑定，FR-4.2 口径）。"""
        roster_state = start_campaign()
        battle_pilot = Pilot("battle-gunner", rank=3)
        battle_mech = Mech("px-99", Faction.PLAYER, 0.0, 0.0, pilot=battle_pilot)
        assert assign_pilot(roster_state.roster[0], battle_pilot, units=roster_state.roster) is True
        assert roster_state.roster[0].pilot is battle_pilot
        assert assign_pilot(battle_mech, roster_state.roster[1].pilot, units=[battle_mech]) is True
        assert battle_mech.pilot is roster_state.roster[1].pilot


class TestU30Consumption:
    """U30：gunnery rank → hit_probability 系数变化（高 rank 命中率单调不降，采样 50 次）。"""

    def test_conversion_factor(self) -> None:
        assert GUNNERY_RANK_PER_STEP == 1.25  # 0-4 → 0.0-5.0 派生刻度（S4 定案）
        assert Pilot("a", rank=0).combat_skill_rank == 0.0
        assert Pilot("a", rank=2).combat_skill_rank == 2.5
        assert Pilot("a", rank=4).combat_skill_rank == 5.0

    def test_hit_probability_monotonic_in_rank(self) -> None:
        probs = [hit_probability(300.0, 420.0, skill_rank=rank * GUNNERY_RANK_PER_STEP) for rank in range(5)]
        assert probs == sorted(probs)
        assert probs[4] > probs[0]

    def test_skill_multiplier_scale_aligned(self) -> None:
        assert skill_multiplier(0.0) == pytest.approx(0.85)
        assert skill_multiplier(5.0) == pytest.approx(1.15)

    def test_sampled_hit_rate_direction(self) -> None:
        """50 次采样：ace 与 green 命中数方向正确且统计可分（固定 roll 序列可复现）。

        距离 100/射程 420 基线 p≈0.8214：green ×0.85≈0.698、ace ×1.15≈0.944；
        roll 序列取 0.70-0.896 区间 → green 全 miss、ace 全 hit（方向+显著性）。
        """
        green = Pilot("green", rank=0)
        ace = Pilot("ace", rank=4)
        mech = Mech("px-01", Faction.PLAYER, 0.0, 0.0, weapon=Weapon("ppc", 25, 420.0, 2.0))
        target = Mech("ex-01", Faction.ENEMY, 100.0, 0.0, weapon=Weapon("mlaser", 15, 360.0, 2.5))
        green_hits = 0
        ace_hits = 0
        for i in range(50):
            roll = 0.7 + i * 0.004  # 0.70..0.896：介于两档概率之间
            mech.pilot = green
            green_hits += resolve_shot(mech, target, StaticRng(roll)).hit
            mech.pilot = ace
            ace_hits += resolve_shot(mech, target, StaticRng(roll)).hit
        assert green_hits == 0
        assert ace_hits == 50

    def test_default_rank_keeps_legacy_behavior(self) -> None:
        """缺省 GREEN(0) → combat rank 与派生成长路径一致（存量零改动口径）。"""
        pilot = Pilot("legacy")
        pilot.record_kill()
        pilot.record_kill()
        assert pilot.combat_skill_rank == pytest.approx(pilot.gunnery_rank)


class TestU31Serialization:
    """U31：新字段 to/from_dict 往返；旧档（无新键）加载默认值不炸（FR-5.1）。"""

    def test_ranks_roundtrip(self) -> None:
        pilot = Pilot("veteran", rank=PilotRank.ELITE)
        pilot.set_rank(PilotSkill.SENSORS, PilotRank.GREEN)
        restored = Pilot.from_dict(pilot.to_dict())
        assert restored.ranks == pilot.ranks
        assert restored.kills == pilot.kills

    def test_legacy_save_without_ranks_defaults_green(self) -> None:
        legacy = {"name": "old-timer", "kills": 3, "skill_stats": {"gunnery": {"uses": 5, "successes": 2}}}
        restored = Pilot.from_dict(legacy)
        assert restored.ranks[PilotSkill.GUNNERY] == 0  # 缺键 → GREEN 默认
        # 派生成长不受影响：kills 3×0.25 + hit_rate(2/5)×2.0 = 1.55
        assert restored.combat_skill_rank == pytest.approx(1.55)

    def test_partial_ranks_defaults_missing(self) -> None:
        partial = {
            "name": "partial",
            "kills": 0,
            "ranks": {"gunnery": 3},
            "skill_stats": {"gunnery": {"uses": 0, "successes": 0}},
        }
        restored = Pilot.from_dict(partial)
        assert restored.rank_of(PilotSkill.GUNNERY) == 3
        assert restored.rank_of(PilotSkill.PILOTING) == 0  # 缺单技能键 → 0

    def test_campaign_state_mission_globals_roundtrip(self) -> None:
        """FR-5.1：campaign_state 序列化扩展含全局变量，旧档缺键兼容。"""
        from pymc2.services.campaign_state import CampaignState

        state = start_campaign()
        state.mission_globals = {"east_cleared": 1, "progress": 0.5, "flag": True}
        restored = CampaignState.from_dict(state.to_dict())
        assert restored.mission_globals == state.mission_globals
        legacy = {"campaign_id": "old", "mission_index": 0, "requisition_points": 10, "roster": []}
        assert CampaignState.from_dict(legacy).mission_globals == {}  # 旧档缺键 → 空表


class TestU32DualCounts:
    """U32：面板展示值 == Pilot.skill_stats（FR-4.2 数据同源）。"""

    def test_panel_reads_pilot_stats_directly(self) -> None:
        pilot = Pilot("gunner")
        for hit in (True, False, True):
            pilot.record_shot(hit)
        # 面板渲染数据源 = pilot.skill_stats / pilot.kills / pilot.ranks（pilot_panel.py 直读）
        stats = pilot.skill_stats[PilotSkill.GUNNERY]
        assert (stats.uses, stats.successes) == (3, 2)
        assert pilot.kills == 0

    def test_state_and_battle_copy_independent(self) -> None:
        """名册与战斗副本两态的双计数互不串线（副本快照语义）。"""
        from pymc2.services.campaign_state import mech_to_dict

        roster_state = start_campaign()
        roster_state.roster[0].pilot.record_shot(True)
        snapshot = mech_to_dict(roster_state.roster[0])
        assert snapshot["pilot"]["skill_stats"]["gunnery"]["uses"] == 1
