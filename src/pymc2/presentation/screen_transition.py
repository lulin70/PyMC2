"""屏切换过渡动画（A4）：InAnim/OutAnim 状态机 + 官方黑罩插值。

官方直源（mainmenu.cpp / aanimobject.cpp / aanim.cpp）：
- mainmenu.cpp:162-176 begin()：入屏 ``beginAnim.begin()`` + 出屏 ``endAnim.end()``；
- mainmenu.cpp:254-376 任一按钮按下 → ``endAnim.begin()``，``endAnim.isDone()``
  才切屏（:479-481 status = endResult——切屏延迟到 out-anim 收口）；
- mainmenu.cpp:744-785 渲染：in-anim 期整屏黑罩 ``interpolateColor(0x00000000,
  0x7f000000, t/T)``（alpha 0→127 渐显），out-anim 期 0x7f→0x00 渐隐；
- aanimobject.cpp:62-109 render：菜单本体随 XDelta/YDelta 瞬态平移（渲染后还原）。

PyMC2 落地口径：剪辑来自 mcl_mm.fit [InAnim]/[OutAnim]（mc2_assets 解析，
官方仅主菜单定义——缺口弥补总方案 A4 验收口径为"菜单进出淡入淡出"，全屏通用
复用同块）；无资产 → 过渡禁用（切屏直接赋值，输出逐字节不变——零资产红线）。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pymc2.infrastructure.mc2_assets import AnimClip

if TYPE_CHECKING:
    from pymc2.main import Game

# mainmenu.cpp:762/776 黑罩端点（0x00000000 → 0x7f000000，alpha 0→127）。
_DIM_ALPHA_MAX = 0x7F


@dataclass(frozen=True)
class ScreenSwitch:
    """待切屏载荷：目标 screen_state + 旧屏清理/新屏准备回调（toggle 语义保持）。"""

    state: str
    apply: Callable[[Game], None] | None = None


class ScreenTransition:
    """屏切换过渡状态机：idle → out（旧屏滑出+渐暗）→ 切屏 → in（新屏滑入+渐亮）。

    时序对齐 mainmenu.cpp：切屏请求先播 out-anim，收口后应用目标屏并播 in-anim
    （take_switch 单次交付切屏载荷）。剪辑缺失（None）→ 该段跳过（无资产回退直切）。"""

    def __init__(self, in_clip: AnimClip | None, out_clip: AnimClip | None) -> None:
        self._in_clip = in_clip
        self._out_clip = out_clip
        self._phase = "idle"  # "idle" | "out" | "in"
        self._t = 0.0
        self._pending: ScreenSwitch | None = None
        self._apply_ready = False

    @property
    def active(self) -> bool:
        """过渡进行中（渲染层据此挂黑罩/平移——idle 态输出逐字节不变）。"""
        return self._phase != "idle"

    @property
    def phase(self) -> str:
        return self._phase

    @property
    def has_clips(self) -> bool:
        """任一段剪辑在场（main._request_screen 据此选直切/过渡路径）。"""
        return self._in_clip is not None or self._out_clip is not None

    def request(self, switch: ScreenSwitch) -> None:
        """发起切屏（mainmenu.cpp:254 endAnim.begin() 直源）：旧屏出屏段起播。

        无 out 剪辑 → 直接进入入屏段并置交付旗标（无资产回退直切）。"""
        self._pending = switch
        self._apply_ready = False
        if self._out_clip is not None:
            self._phase = "out"
        else:
            self._phase = "in" if self._in_clip is not None else "idle"
            self._t = 0.0
            self._apply_ready = True

    def update(self, dt: float) -> None:
        """推进状态机（主循环每帧调用；dt=帧时长秒）。"""
        if self._phase == "out":
            self._t += dt
            if self._out_clip is None or self._t >= self._out_clip.duration:
                self._phase = "in" if self._in_clip is not None else "idle"
                self._t = 0.0
                self._apply_ready = True  # out 收口 → 切屏（mainmenu.cpp:479-481 直源时序）
        elif self._phase == "in":
            self._t += dt
            if self._in_clip is None or self._t >= self._in_clip.duration:
                self._phase = "idle"
                self._t = 0.0

    def take_switch(self) -> ScreenSwitch | None:
        """单次交付切屏载荷（仅在 out 收口/无资产直切帧返回一次，其余帧 None）。"""
        if not self._apply_ready:
            return None
        self._apply_ready = False
        switch = self._pending
        self._pending = None
        return switch

    def offset(self) -> tuple[float, float]:
        """当前帧屏内容平移（aanimobject.cpp:69-72 XDelta/YDelta 直源）。

        out 段取 out 剪辑采样、in 段取 in 剪辑采样；idle → (0, 0)。"""
        clip = self._out_clip if self._phase == "out" else self._in_clip if self._phase == "in" else None
        if clip is None:
            return (0.0, 0.0)
        return clip.sample(self._t)

    def dim_alpha(self) -> int:
        """当前帧黑罩 alpha（mainmenu.cpp:762/776 interpolateColor 直源）。

        in 段 0→127 线性渐显；out 段 127→0 线性渐隐；idle → 0（无罩）。"""
        if self._phase == "out":
            clip = self._out_clip
        elif self._phase == "in":
            clip = self._in_clip
        else:
            return 0
        if clip is None or clip.duration <= 0.0:
            return 0
        ratio = min(max(self._t / clip.duration, 0.0), 1.0)
        if self._phase == "out":
            ratio = 1.0 - ratio
        return round(_DIM_ALPHA_MAX * ratio)
