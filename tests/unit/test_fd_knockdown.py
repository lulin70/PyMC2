"""F-D 击倒/起身 + 受击脉冲单测（docs/DEBT_REMEDIATION_PLAN_20261217.md §2 F-D）。

W5 官方掷骰直源后口径：register_hit 只做四象限 + MODERATE（≥10）分级脉冲
（mech.cpp:7519 hit gesture 分级）；击倒由 battle 层掷骰（roll>=skill 失败，
mech.cpp:3531/4820）后调 begin_knockdown()——实体无随机（确定性口径）。
击毁 Fall（2.20）语义不变。"""

from __future__ import annotations

from pymc2.domain.entities.mech import (
    DEFAULT_PILOTING_SKILL,
    HIT_LEVEL_HEAVY,
    HIT_LEVEL_MODERATE,
    HIT_PULSE_S,
    KNOCKDOWN_DOWN_S,
    KNOCKDOWN_FALL_S,
    KNOCKDOWN_RISE_S,
    PILOTING_SKILL_BY_RANK,
    Faction,
    Mech,
    Weapon,
)
from pymc2.domain.entities.pilot import Pilot, PilotSkill

TILE = 32


def _mech(x: float = 100.0, y: float = 100.0) -> Mech:
    return Mech("px-01", Faction.PLAYER, x, y, weapon=Weapon("ppc", 25, 420.0, 2.0))


class TestHitDirection:
    def test_attacker_north_is_front(self) -> None:
        mech = _mech()  # heading 0 = 面北
        mech.register_hit((mech.x, mech.y - 64), 10.0)
        assert mech.hit_dir == "front"

    def test_attacker_south_is_back(self) -> None:
        mech = _mech()
        mech.register_hit((mech.x, mech.y + 64), 10.0)
        assert mech.hit_dir == "back"

    def test_attacker_east_is_right(self) -> None:
        mech = _mech()
        mech.register_hit((mech.x + 64, mech.y), 10.0)
        assert mech.hit_dir == "right"

    def test_attacker_west_is_left(self) -> None:
        mech = _mech()
        mech.register_hit((mech.x - 64, mech.y), 10.0)
        assert mech.hit_dir == "left"


class TestHitPulseGrade:
    def test_weak_hit_no_pulse(self) -> None:
        mech = _mech()
        mech.register_hit((mech.x, mech.y + 64), HIT_LEVEL_MODERATE - 1.0)  # weak <10
        assert mech.hit_pulse_s == 0.0  # 官方 weak 不播踉跄（mech.cpp:7519 分级）

    def test_moderate_hit_pulse(self) -> None:
        mech = _mech()
        mech.register_hit((mech.x, mech.y + 64), HIT_LEVEL_MODERATE)
        assert mech.hit_pulse_s == HIT_PULSE_S

    def test_pulse_decays(self) -> None:
        mech = _mech()
        mech.register_hit((mech.x, mech.y + 64), 10.0)
        mech.tick(HIT_PULSE_S)
        assert mech.hit_pulse_s == 0.0


class TestKnockdownStateMachine:
    def test_register_hit_never_knocks(self) -> None:
        mech = _mech()
        mech.register_hit((mech.x, mech.y + 64), 999.0)  # 任意重击不在 register_hit 触发
        assert mech.knock_state == "none"  # 击倒 = battle 层掷骰后 begin_knockdown

    def test_begin_knockdown_full_cycle(self) -> None:
        mech = _mech()
        mech.register_hit((mech.x, mech.y + 64), HIT_LEVEL_HEAVY)
        mech.begin_knockdown()
        assert mech.knock_state == "falling"
        assert 0.0 <= mech.knockdown_progress <= 1.0  # 起始帧 progress=0（下一 tick 起增长）
        mech.tick(KNOCKDOWN_FALL_S + 0.01)
        assert mech.knock_state == "down" and mech.knockdown_progress == 1.0
        mech.tick(KNOCKDOWN_DOWN_S + 0.01)
        assert mech.knock_state == "rising" and mech.getup_active  # Getup 段
        assert 0.0 <= mech.knockdown_progress <= 1.0
        mech.tick(KNOCKDOWN_RISE_S + 0.01)
        assert mech.knock_state == "none" and mech.knockdown_progress is None

    def test_knockdown_freezes_movement(self) -> None:
        mech = _mech()
        origin = (mech.x, mech.y)
        mech.move_to(mech.x + 200.0, mech.y)
        mech.begin_knockdown()
        mech.tick(0.4)  # 击倒期内推进 → 位置冻结
        assert (mech.x, mech.y) == origin

    def test_jump_airborne_no_knockdown(self) -> None:
        mech = _mech()
        mech.begin_jump(mech.x + 96.0, mech.y)
        mech.begin_knockdown()
        assert mech.knock_state == "none"  # 滞空期不击倒（官方 MOVETYPE_AIR 同口径）

    def test_destroyed_no_knockdown(self) -> None:
        from pymc2.domain.entities.mech_chassis import MechLocation

        mech = _mech()
        mech.apply_damage(MechLocation.CT, 9999.0)  # CT 击穿 → alive False
        assert not mech.alive
        mech.begin_knockdown()
        assert mech.knock_state == "none"  # 击毁走 Fall（battle 层 begin_fall）

    def test_reknock_during_knockdown_ignored(self) -> None:
        mech = _mech()
        mech.begin_knockdown()
        mech.tick(0.2)
        mech.begin_knockdown()
        assert mech.knock_state == "falling"  # 已在击倒 → 不重置时序


class TestPilotingSkillMapping:
    """W5 官方百分刻度映射钉测（fit 实证 50/100 + SkillMin=30 锚点）。"""

    def test_rank_table_anchors(self) -> None:
        assert PILOTING_SKILL_BY_RANK[1] == 50.0  # 官方 fit 普通驾驶员实证
        assert PILOTING_SKILL_BY_RANK[4] == 100.0  # 官方 fit 精英实证
        assert PILOTING_SKILL_BY_RANK[0] == 30.0  # gamesys.fit:778 SkillMin
        ranks = PILOTING_SKILL_BY_RANK
        assert ranks[4] > ranks[3] > ranks[2] > ranks[1]  # 单调高档高技能

    def test_default_skill_is_regular(self) -> None:
        assert DEFAULT_PILOTING_SKILL == 50.0

    def test_pilot_rank_consumed(self) -> None:
        mech = _mech()
        mech.pilot = Pilot("test", rank=4)  # ACE → 永不失败（roll max 99 < 100）
        assert mech.pilot.rank_of(PilotSkill.PILOTING) == 4
