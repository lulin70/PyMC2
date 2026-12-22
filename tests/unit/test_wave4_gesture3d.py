"""波4 3D 管线 gesture 接入单测：_gesture_pose 方向化姿态（官方 mech.h:97-122
Hit/Fall 方向语义 + A3 ASE_FALL_SUFFIX_BY_DIR 映射直源）+ _mech_model_matrix
roll_deg 侧倾轴（HitLeft/HitRight 语义）。"""

from __future__ import annotations

import pytest

from pymc2.domain.entities.mech import FALL_ROTATION_DEG, HIT_PULSE_S
from pymc2.presentation.renderer3d import _HIT_PULSE_AMP, _gesture_pose
from pymc2.presentation.scene3d import _mech_model_matrix


class TestGesturePose:
    """_gesture_pose：击倒方向化 + 受击包络方向分派。"""

    def test_knockdown_direction(self) -> None:
        """击倒方向：front/left/right→FallForward 正角、back→FallBackward 负角
        （A3 ASE_FALL_SUFFIX_BY_DIR 官方映射直源）。"""
        assert _gesture_pose(0.5, 0.0, "front") == (0.5 * FALL_ROTATION_DEG, 0.0)
        assert _gesture_pose(0.5, 0.0, "left")[0] == 0.5 * FALL_ROTATION_DEG
        assert _gesture_pose(0.5, 0.0, "back") == (-0.5 * FALL_ROTATION_DEG, 0.0)

    def test_hit_pulse_direction(self) -> None:
        """受击方向分派：front→pitch 负（后仰 recoil）、back→pitch 正（前倾）、
        left→roll 负、right→roll 正（HitLeft/Right 官方语义）。"""
        pulse = 0.8 * HIT_PULSE_S  # t=0.2 → 包络峰值 1.0
        amp = _HIT_PULSE_AMP
        assert _gesture_pose(None, pulse, "front") == (pytest.approx(-amp), pytest.approx(0.0))
        assert _gesture_pose(None, pulse, "back") == (pytest.approx(amp), pytest.approx(0.0))
        assert _gesture_pose(None, pulse, "left") == (pytest.approx(0.0), pytest.approx(-amp))
        assert _gesture_pose(None, pulse, "right") == (pytest.approx(0.0), pytest.approx(amp))

    def test_hit_envelope_attack_decay(self) -> None:
        """包络形态：快起（t=0 → 0 幅）缓衰（t=1 → 0 幅），峰值在 t=0.2。"""
        peak_pulse = 0.8 * HIT_PULSE_S
        peak = _gesture_pose(None, peak_pulse, "right")
        assert abs(peak[1]) == pytest.approx(_HIT_PULSE_AMP)  # 峰值 = 全幅
        start = _gesture_pose(None, HIT_PULSE_S, "right")  # t=0
        assert start == (0.0, 0.0)
        end = _gesture_pose(None, 0.01, "right")  # t≈1
        assert abs(end[1]) < _HIT_PULSE_AMP * 0.1  # 衰减近零

    def test_idle_and_combined(self) -> None:
        """静止 → 零姿态；击倒期脉冲叠加（mech.py:369 击倒期照常衰减语义）。"""
        assert _gesture_pose(None, 0.0, "front") == (0.0, 0.0)
        knock_pitch, knock_roll = _gesture_pose(1.0, 0.8 * HIT_PULSE_S, "front")
        assert knock_pitch == pytest.approx(FALL_ROTATION_DEG - _HIT_PULSE_AMP)  # 击倒 + 受击叠加
        assert knock_roll == pytest.approx(0.0)


class TestMechModelMatrixRoll:
    """_mech_model_matrix roll_deg：局部 Y 轴侧倾（HitLeft/Right 姿态轴）。"""

    def test_roll_identity_and_zero(self) -> None:
        base = _mech_model_matrix((0.0, 0.0), 0.0)
        assert (_mech_model_matrix((0.0, 0.0), 0.0, roll_deg=0.0) == base).all()

    def test_roll_90_maps_x_to_z(self) -> None:
        """roll 90°：局部 X 轴 → 世界 −Z 轴（侧倾翻滚语义——rotY 符号约定）。"""
        matrix = _mech_model_matrix((0.0, 0.0), 0.0, roll_deg=90.0)
        point = (1.0, 0.0, 0.0, 1.0)
        out = matrix @ point
        assert out[2] == -1.0  # X → −Z（侧倾 90°）
        assert abs(out[0]) < 1e-6

    def test_pitch_unchanged(self) -> None:
        """pitch 语义不变（波4 只增 roll 轴——击倒/受击 pitch 路径回归）。"""
        pitch_only = _mech_model_matrix((0.0, 0.0), 0.0, pitch_deg=90.0)
        assert pitch_only[2, 1] == 1.0  # Y → Z（前倾 90°——既有语义钉死）
