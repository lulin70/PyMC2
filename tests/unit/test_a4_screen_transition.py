"""A4 屏切换过渡动画单测（缺口弥补总方案 A4 波）。

官方口径：aanim.cpp:68-139 init（帧数/Time/Pos/Color/Scale 键序）+ :189-260
getXDelta/getYDelta（区间线性插值 + ref(0,0) 相对位移 + 末帧保持）+
mainmenu.cpp:162-176/254/479-481（begin/按钮按下/endAnim.isDone 切屏时序）+
:744-785（黑罩 interpolateColor 0x00→0x7f→0x00）。"""

from __future__ import annotations

import pytest

from pymc2.infrastructure.mc2_assets import (
    AnimClip,
    AnimKeyframe,
    MC2AssetPack,
    default_pack_root,
    parse_anim_section,
    parse_fit_sections,
)
from pymc2.presentation.screen_transition import ScreenSwitch, ScreenTransition

_REAL_ROOT = default_pack_root()

_IN_ANIM_FIT = """
[InAnim]  // for use when Main Menu button is pressed

l AnimationTimeStamps = 6
f Time0 = 0.0
l Pos0X = 0
l Pos0Y = -550
f Time1 = 0.3
l Pos1X = 0
l Pos1Y = 0
f Time2 = 0.36
l Pos2X = 0
l Pos2Y = -75
f Time3 = 0.46
l Pos3X = 0
l Pos3Y = 0
f Time4 = 0.56
l Pos4X = 0
l Pos4Y = -25
f Time5 = 0.66
l Pos5X = 0
l Pos5Y = 0

[OutAnim]  // for use when any main menu button is pressed

l AnimationTimeStamps = 2
f Time0 = 0.0
l Pos0X = 0
l Pos0Y = 0
f Time1 = 0.3
l Pos1X = 0
l Pos1Y = -550
"""


class TestAnimParsing:
    def test_parse_fit_sections_float_keys(self) -> None:
        """f 前缀键 → float（A4 扩展：Time 时间戳；l/st 既有行为不变）。"""
        sections = parse_fit_sections(_IN_ANIM_FIT)
        assert set(sections) == {"InAnim", "OutAnim"}
        assert sections["InAnim"]["AnimationTimeStamps"] == 6
        assert sections["InAnim"]["Time1"] == 0.3  # float
        assert sections["InAnim"]["Pos0Y"] == -550  # int

    def test_parse_anim_clip_keyframes(self) -> None:
        """段 → AnimClip：帧数/端点/缺省键（Color 0xffffffff/scale 1.0 直源）。"""
        clip = parse_anim_section(parse_fit_sections(_IN_ANIM_FIT)["InAnim"])
        assert clip is not None
        assert len(clip.keyframes) == 6
        assert clip.keyframes[0] == AnimKeyframe(time=0.0, pos_x=0, pos_y=-550)
        assert clip.duration == pytest.approx(0.66)
        out = parse_anim_section(parse_fit_sections(_IN_ANIM_FIT)["OutAnim"])
        assert out is not None and out.duration == pytest.approx(0.3)

    def test_parse_anim_rejects_empty(self) -> None:
        """零/缺帧数段 → None（解析失败回退口径）。"""
        assert parse_anim_section({}) is None
        assert parse_anim_section({"AnimationTimeStamps": 0}) is None

    def test_sample_linear_interp_and_hold(self) -> None:
        """sample：区间线性插值 + 末帧保持（aanim.cpp:210-220 直源）。"""
        clip = AnimClip(
            keyframes=(
                AnimKeyframe(time=0.0, pos_x=0, pos_y=-100),
                AnimKeyframe(time=1.0, pos_x=0, pos_y=100),
            )
        )
        assert clip.sample(0.0) == (0.0, -100.0)
        assert clip.sample(0.5) == (0.0, 0.0)  # 中点线性
        assert clip.sample(2.0) == (0.0, 100.0)  # 末帧保持
        assert clip.sample(-1.0) == (0.0, -100.0)  # 越界钳制


class TestScreenTransition:
    def test_out_then_switch_then_in_timing(self) -> None:
        """状态机时序：out 收口才交付切屏（mainmenu.cpp:479-481 直源），in 后 idle。"""
        in_clip = AnimClip(keyframes=(AnimKeyframe(0.0, 0, -550), AnimKeyframe(0.66, 0, 0)))
        out_clip = AnimClip(keyframes=(AnimKeyframe(0.0, 0, 0), AnimKeyframe(0.3, 0, -550)))
        tr = ScreenTransition(in_clip, out_clip)
        assert tr.has_clips
        tr.request(ScreenSwitch(state="mech_lab"))
        assert tr.active and tr.phase == "out"
        assert tr.take_switch() is None  # out 未收口不交付
        tr.update(0.15)
        assert tr.take_switch() is None  # 仍 out
        tr.update(0.2)  # 累计 0.35 ≥ 0.3 → 收口切 in
        assert tr.phase == "in"
        switch = tr.take_switch()
        assert switch is not None and switch.state == "mech_lab"
        assert tr.take_switch() is None  # 单次交付
        tr.update(0.7)  # ≥ 0.66 → idle
        assert tr.phase == "idle" and not tr.active

    def test_dim_alpha_official_range(self) -> None:
        """黑罩 alpha：out 段 127→0 渐隐、in 段 0→127 渐显、idle 0（0x7f 端点直源）。"""
        clip = AnimClip(keyframes=(AnimKeyframe(0.0, 0, 0), AnimKeyframe(1.0, 0, -100)))
        tr = ScreenTransition(clip, clip)
        tr.request(ScreenSwitch(state="battle"))
        assert tr.dim_alpha() == 127  # out 起始（0x7f）
        tr.update(0.5)
        assert tr.dim_alpha() == 64  # out 中点渐隐（63.5 取整）
        tr.update(0.5)
        assert tr.dim_alpha() == 0  # out 收口 → in 起始
        tr.update(0.5)
        assert tr.dim_alpha() == 64  # in 中点渐显
        tr.update(1.0)
        assert tr.dim_alpha() == 0  # idle 无罩

    def test_offset_follows_clip_phase(self) -> None:
        """offset：out 取出屏剪辑、in 取入屏剪辑（aanimobject.cpp:69-72 直源）。"""
        in_clip = AnimClip(keyframes=(AnimKeyframe(0.0, 0, -550), AnimKeyframe(1.0, 0, 0)))
        out_clip = AnimClip(keyframes=(AnimKeyframe(0.0, 0, 0), AnimKeyframe(1.0, 0, 550)))
        tr = ScreenTransition(in_clip, out_clip)
        tr.request(ScreenSwitch(state="roster"))
        assert tr.offset() == (0.0, 0.0)  # out 起始
        tr.update(0.5)
        assert tr.offset() == (0.0, 275.0)  # out 中点
        tr.update(0.5)
        assert tr.offset() == (0.0, -550.0)  # in 起始（新屏滑入自 -550）
        tr.update(1.0)
        assert tr.offset() == (0.0, 0.0)  # idle

    def test_no_clip_fallback_direct_switch(self) -> None:
        """无剪辑回退：request 即交付（下帧 take_switch 直切——无资产逐字节回退）。"""
        tr = ScreenTransition(None, None)
        assert not tr.has_clips and not tr.active
        tr.request(ScreenSwitch(state="mech_lab"))
        assert tr.take_switch() is not None
        tr.update(0.016)
        assert tr.phase == "idle"

    def test_request_override_pending(self) -> None:
        """out 期间再切 → 载荷覆盖（官方 promptToQuit 连按语义近似）。"""
        out_clip = AnimClip(keyframes=(AnimKeyframe(0.0, 0, 0), AnimKeyframe(1.0, 0, -100)))
        tr = ScreenTransition(None, out_clip)
        tr.request(ScreenSwitch(state="roster"))
        tr.request(ScreenSwitch(state="mech_lab"))
        tr.update(1.0)
        switch = tr.take_switch()
        assert switch is not None and switch.state == "mech_lab"


@pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")
class TestRealTransitionClips:
    """真资产 mcl_mm.fit [InAnim]/[OutAnim] 剪辑链（官方块直读）。"""

    def test_mcl_mm_clips_official_shape(self) -> None:
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        clips = pack.screen_transition_clips
        assert clips is not None
        in_anim, out_anim = clips
        assert in_anim is not None and out_anim is not None
        assert len(in_anim.keyframes) == 6  # 官方 6 帧衰减回弹滑入
        assert len(out_anim.keyframes) == 2  # 官方 2 帧上滑出
        assert in_anim.duration == pytest.approx(0.66)
        assert out_anim.duration == pytest.approx(0.3)
        assert in_anim.sample(0.0) == (0.0, -550.0)  # 官方 Pos0Y=-550
        assert in_anim.sample(0.66) == (0.0, 0.0)  # 收口归位
        assert out_anim.sample(0.3) == (0.0, -550.0)  # 上滑出场
