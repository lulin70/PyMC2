"""W9 AnimationClock 单测（W9_TEST_PLAN §2.1：U1-U6，6 例）。

设计（docs/W9_DESIGN_20261204.md §1 M1）：渲染层唯一全局时钟三原语
frame_loop/lerp/alpha_fade，dt 确定性注入（不依赖真实墙钟）。
"""

from __future__ import annotations

from pymc2.presentation.anim_clock import AnimationClock


class TestFrameLoop:
    def test_u1_frame_loop_wrap_and_dt_injection(self) -> None:
        """U1：4 帧 250ms 间隔推进，dt 确定性注入；回卷正确（2.12 水域 DOD）。"""
        clock = AnimationClock()
        assert clock.frame_loop(4, 250) == 0  # 未推进恒第 0 帧
        clock.advance(250.0)
        assert clock.frame_loop(4, 250) == 1
        clock.advance(250.0)
        assert clock.frame_loop(4, 250) == 2
        clock.advance(250.0)
        assert clock.frame_loop(4, 250) == 3
        clock.advance(250.0)  # 1000ms = 整周期 → 回卷第 0 帧
        assert clock.frame_loop(4, 250) == 0
        # dt 注入确定性：分段推进与一次推进同相位（大 dt 不丢周期）
        split = AnimationClock()
        for _ in range(4):
            split.advance(62.5)
        whole = AnimationClock()
        whole.advance(250.0)
        assert split.frame_loop(4, 250) == whole.frame_loop(4, 250)


class TestLerp:
    def test_u2_lerp_200ms_linear_converges(self) -> None:
        """U2：0→80 线性插值；到值收敛不超调（2.17 热量条 DOD）。"""
        clock = AnimationClock()
        clock.advance(100.0)
        assert clock.lerp("heat", 80.0, 200) == 40.0  # 半程恰为一半（线性）
        clock.advance(100.0)
        assert clock.lerp("heat", 80.0, 200) == 80.0  # 200ms 走完
        clock.advance(100.0)
        assert clock.lerp("heat", 80.0, 200) == 80.0  # 收敛不超调
        # target 回落：以当前显示值重新起步线性下降
        clock.advance(100.0)
        assert clock.lerp("heat", 0.0, 200) == 40.0  # 80→0 半程
        clock.advance(100.0)
        assert clock.lerp("heat", 0.0, 200) == 0.0


class TestAlphaFade:
    def test_u3_alpha_fade_200ms_linear_then_removed(self) -> None:
        """U3：255→0 线性；0 后 fade_expired（2.13 DOD 200ms 淡出）。"""
        clock = AnimationClock()
        assert clock.alpha_fade("marker", 200) == 255  # 首帧全亮
        clock.advance(100.0)
        assert clock.alpha_fade("marker", 200) == 128  # 半程 ≈128（线性）
        assert not clock.fade_expired("marker")
        clock.advance(100.0)
        assert clock.alpha_fade("marker", 200) == 0  # 200ms 归零
        assert clock.fade_expired("marker")  # 消费方据此移除


class TestConcurrency:
    def test_u4_concurrent_animations_independent(self) -> None:
        """U4：同帧多动画（frame_loop/lerp/双 lerp key）互不干扰。"""
        clock = AnimationClock()
        clock.advance(100.0)
        frame = clock.frame_loop(4, 250)
        first = clock.lerp("a", 80.0, 200)
        second = clock.lerp("b", 40.0, 100)
        alpha = clock.alpha_fade("m", 200)
        assert frame == 0 and first == 40.0 and second == 40.0 and alpha == 128
        clock.advance(100.0)
        # 各自按自身时长/相位继续，互不串扰
        assert clock.lerp("a", 80.0, 200) == 80.0
        assert clock.lerp("b", 40.0, 100) == 40.0
        assert clock.alpha_fade("m", 200) == 0


class TestEdgeCases:
    def test_u5_zero_dt_identity(self) -> None:
        """U5：dt=0 恒等——无推进无异常。"""
        clock = AnimationClock()
        clock.advance(0.0)
        assert clock.frame_loop(4, 250) == 0
        assert clock.elapsed_ms == 0.0
        assert clock.lerp("heat", 80.0, 200) == 0.0  # 首见起点 0，dt=0 不动
        assert clock.alpha_fade("m", 200) == 255  # 首帧全亮
        clock.advance(0.0)
        assert clock.lerp("heat", 80.0, 200) == 0.0
        assert clock.alpha_fade("m", 200) == 255
        assert not clock.fade_expired("m")

    def test_u6_large_dt_clamped_no_phase_loss(self) -> None:
        """U6：大 dt 钳制——单帧多步推进不跳帧丢失（相位正确 + 收敛不越界）。"""
        clock = AnimationClock()
        clock.advance(1000.0)  # 4 个 250ms 周期 → 相位回 0（周期数不丢）
        assert clock.frame_loop(4, 250) == 0
        clock.advance(260.0)  # 1260ms → 第 5 周期第 10ms → 帧 1（相位连续）
        assert clock.frame_loop(4, 250) == 1
        # lerp 大 dt 单帧直达终值（钳制收敛，不超调）
        lerp_clock = AnimationClock()
        lerp_clock.advance(5000.0)
        assert lerp_clock.lerp("heat", 80.0, 200) == 80.0
        # alpha_fade 大 dt 单帧归零并过期
        fade_clock = AnimationClock()
        fade_clock.advance(5000.0)
        assert fade_clock.alpha_fade("m", 200) == 0
        assert fade_clock.fade_expired("m")
