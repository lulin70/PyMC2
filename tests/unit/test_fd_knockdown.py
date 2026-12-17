"""F-D 击倒/起身 + 受击脉冲单测（docs/DEBT_REMEDIATION_PLAN_20261217.md §2 F-D）。

同构近似口径（模块头留痕）：官方 knockdown = 重击翻倒 → Getup 起身（gesture
轨迹解析留后续）；本复刻 = 状态机时序（falling→down→rising→none）+ 渲染层
model matrix 翻滚。击毁 Fall（2.20）语义不变。"""

from __future__ import annotations

from pymc2.domain.entities.mech import (
    HIT_PULSE_S,
    KNOCKDOWN_DAMAGE_THRESHOLD,
    KNOCKDOWN_DOWN_S,
    KNOCKDOWN_FALL_S,
    KNOCKDOWN_RISE_S,
    Faction,
    Mech,
    Weapon,
)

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


class TestHitPulseAndKnockdown:
    def test_light_hit_pulse_only(self) -> None:
        mech = _mech()
        mech.register_hit((mech.x, mech.y + 64), 10.0)  # 低于阈值
        assert mech.hit_pulse_s == HIT_PULSE_S
        assert mech.knock_state == "none" and mech.knockdown_progress is None

    def test_heavy_hit_knockdown_full_cycle(self) -> None:
        mech = _mech()
        mech.register_hit((mech.x, mech.y + 64), KNOCKDOWN_DAMAGE_THRESHOLD + 1)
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
        mech.register_hit((mech.x, mech.y + 64), KNOCKDOWN_DAMAGE_THRESHOLD + 1)
        mech.tick(0.4)  # 击倒期内推进 → 位置冻结
        assert (mech.x, mech.y) == origin

    def test_pulse_decays(self) -> None:
        mech = _mech()
        mech.register_hit((mech.x, mech.y + 64), 10.0)
        mech.tick(HIT_PULSE_S)
        assert mech.hit_pulse_s == 0.0

    def test_jump_airborne_no_knockdown(self) -> None:
        mech = _mech()
        mech.begin_jump(mech.x + 96.0, mech.y)
        mech.register_hit((mech.x, mech.y + 64), KNOCKDOWN_DAMAGE_THRESHOLD + 1)
        assert mech.knock_state == "none"  # 滞空期不击倒
        assert mech.hit_pulse_s == HIT_PULSE_S

    def test_destroyed_no_knockdown(self) -> None:
        from pymc2.domain.entities.mech_chassis import MechLocation

        mech = _mech()
        mech.apply_damage(MechLocation.CT, 9999.0)  # CT 击穿 → alive False
        assert not mech.alive
        mech.register_hit((mech.x, mech.y + 64), KNOCKDOWN_DAMAGE_THRESHOLD + 1)
        assert mech.knock_state == "none"  # 击毁走 Fall（battle 层 begin_fall）

    def test_reknock_during_knockdown_ignored(self) -> None:
        mech = _mech()
        mech.register_hit((mech.x, mech.y + 64), KNOCKDOWN_DAMAGE_THRESHOLD + 1)
        mech.tick(0.2)
        mech.register_hit((mech.x, mech.y + 64), KNOCKDOWN_DAMAGE_THRESHOLD + 1)
        assert mech.knock_state == "falling"  # 已在击倒 → 不重置时序
