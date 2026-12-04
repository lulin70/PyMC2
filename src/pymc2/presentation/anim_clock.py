"""AnimationClock（W9 M1 时间驱动动画组）：渲染层唯一全局时钟的三原语。

设计（docs/W9_DESIGN_20261204.md §1 M1）：main.run_frame 每帧把 dt 注入本时钟
（W7 模式延续），全部渲染侧时间动画共用同一时间源；单测确定性注入 dt（不依赖
真实墙钟）。三原语（契约表 §3）：

- ``frame_loop(frames, interval_ms)``：帧序号循环（纯函数，elapsed 相位对 frames
  取模）——2.12 水域 4 帧 250ms、2.17 shutdown 闪烁 2 帧 250ms；
- ``lerp(key, target, duration_ms)``：值线性趋近（key 状态化）——2.17 热量条
  200ms 平滑；
- ``alpha_fade(key, duration_ms)`` / ``fade_expired(key)``：255→0 线性淡出与
  过期查询（通用原语；粒子层 fade_marker 的等价淡出走粒子池寿命衰减）。

dt 语义：``advance(dt_ms)`` 记录本帧步长（负值钳 0）；lerp/alpha_fade 每次调用
消费当前帧步长推进自身状态（每帧每 key 调用一次）。大 dt 单帧多步不丢相位：
frame_loop 走模运算、lerp/fade 走钳制收敛（U6 口径——单帧大步直接收敛到终值，
不越过、不丢周期）。

签名说明（设计 §6 留痕）：设计稿草签为 lerp(current, target, ms) / alpha_fade(ms)；
线性「到值收敛」需记忆起点，纯无状态式只能得到指数趋近——故实现取 key 状态化
签名（lerp(key, target, duration_ms) / alpha_fade(key, duration_ms)），原语名与
三原语数量不变。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class _LerpState:
    """单 key 插值状态：起点/目标/当前显示值/已推进时长。"""

    start: float
    target: float
    value: float
    elapsed_ms: float = 0.0


@dataclass
class _FadeState:
    """单 key 淡出状态：时长与已推进时长（alpha = 255 × (1 − elapsed/duration)）。"""

    duration_ms: int
    elapsed_ms: float = 0.0


class AnimationClock:
    """渲染层时间动画时钟：dt 确定性注入 + 帧/插值/淡出三原语（M1）。

    lerp 首见 key 从 0.0 起步（热量条从空槽填充的语义）、alpha_fade 从 255 起步；
    状态按 key 存放，调用方用有限集合的 key（如按 unit id）避免无界增长。
    """

    def __init__(self) -> None:
        self._elapsed_ms = 0.0
        self._frame_dt_ms = 0.0
        self._lerps: dict[str, _LerpState] = {}
        self._fades: dict[str, _FadeState] = {}

    @property
    def elapsed_ms(self) -> float:
        """累计时间（毫秒；advance 累加，测试观察用）。"""
        return self._elapsed_ms

    def advance(self, dt_ms: float) -> None:
        """帧推进单点（dt 确定性注入）：累计相位 + 记录本帧步长；负值钳 0。"""
        dt = max(0.0, float(dt_ms))
        self._elapsed_ms += dt
        self._frame_dt_ms = dt

    def frame_loop(self, frames: int, interval_ms: int) -> int:
        """帧序号循环（纯函数）：(elapsed // interval) % frames。

        frames/interval 非法（≤0）恒 0；大 dt 一步跨多帧相位仍正确（模运算，
        U6 不跳帧丢失口径）。
        """
        if frames <= 0 or interval_ms <= 0:
            return 0
        return int(self._elapsed_ms // interval_ms) % frames

    def lerp(self, key: str, target: float, duration_ms: int) -> float:
        """值向 target 线性趋近（key 状态化）：每调用推进本帧份额
        （elapsed/duration 线性插值），到值收敛不超调。

        首见 key 从 0.0 起步；target 变更 → 以当前显示值重新起步重计时；
        duration_ms ≤ 0 → 直接取 target（非法时长视为瞬变）。
        """
        state = self._lerps.get(key)
        if state is None:
            state = _LerpState(start=0.0, target=target, value=0.0)
            self._lerps[key] = state
        elif state.target != target:
            state = _LerpState(start=state.value, target=target, value=state.value)
            self._lerps[key] = state
        if duration_ms <= 0:
            state.value = target
            return state.value
        state.elapsed_ms += self._frame_dt_ms
        progress = min(1.0, state.elapsed_ms / duration_ms)
        state.value = state.start + (target - state.start) * progress
        return state.value

    def alpha_fade(self, key: str, duration_ms: int) -> int:
        """255→0 线性淡出（key 状态化）：alpha = 255 × (1 − elapsed/duration)。

        首见 key 以该 duration 注册并从 0 计时（当帧 alpha=255）；此后 duration_ms
        仅作注册更新（同一 key 每帧用同一时长）；duration_ms ≤ 0 → 恒 255
        （非法时长视为不淡出）。
        """
        state = self._fades.get(key)
        if state is None:
            state = _FadeState(duration_ms=max(0, duration_ms))
            self._fades[key] = state
        elif duration_ms > 0:
            state.duration_ms = duration_ms
        if state.duration_ms <= 0:
            return 255
        state.elapsed_ms += self._frame_dt_ms
        progress = min(1.0, state.elapsed_ms / state.duration_ms)
        alpha = round(255.0 * (1.0 - progress))
        return max(0, min(255, alpha))

    def fade_expired(self, key: str) -> bool:
        """淡出是否已到 0（消费方据此移除实体；未注册/非法时长 → False）。"""
        state = self._fades.get(key)
        return state is not None and state.duration_ms > 0 and state.elapsed_ms >= state.duration_ms
