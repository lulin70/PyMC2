"""W7 程序化音频（FR-3 / 2.26）：math 波形合成四类 SFX + AudioBus 惰性 mixer。

资产对策（计划 §4.5 / §2.3）：官方音效不可入库 → 全程序化合成（array 模块生成
16bit PCM，缺省 22050Hz 单声道；不依赖 numpy/pygame.sndarray，零音频资产入库）。

- ``synthesize_sfx(kind)``：fire=噪声爆破+低频冲击、explosion=指数衰减噪声、
  hit=金属质感方波短音、ui=短双音——四类统一时长（U17 长度一致口径）；
- ``AudioBus``：惰性 try-init（首次 on_event 触发）——SDL dummy / 无音频设备 /
  初始化失败 → ``enabled=False``，``play()``/``on_event()`` 静默 no-op（FR-3.3
  headless 必通，测试可注入 fake sink）；``muted`` 开关 + ``toggle_mute()``
  （FR-3.4，M 键，HUD 提示见 renderer._HINT_TEXT）；
- 事件映射（D7/U18）：fire→fire；impact 命中→explosion、偏离→hit；destroy→explosion。
"""

from __future__ import annotations

import array
import math
import random

import pygame

SFX_SAMPLE_RATE = 22050  # 合成基准采样率（D7 定案）
SFX_DURATION_S = 0.4  # 四类统一时长（U17 长度一致断言口径）
SFX_KINDS: tuple[str, ...] = ("fire", "explosion", "hit", "ui")
_SFX_SEED = 20261203  # 确定性噪声源（同 kind 同波形，测试可复现）
# 事件 → 音效映射（D7）：命中/击毁=爆炸，偏离=尘土闷响。
_EVENT_SFX_HIT = "explosion"
_EVENT_SFX_MISS = "hit"
_EVENT_SFX_DESTROY = "explosion"


def synthesize_sfx(kind: str, sample_rate: int = SFX_SAMPLE_RATE) -> array.array[int]:
    """合成一类音效：16bit 有符号单声道采样序列（长度 = 时长×采样率，四类一致）。

    未知 kind → ValueError（显式失败优于静默偏航）。"""
    if kind not in SFX_KINDS:
        raise ValueError(f"unknown sfx kind: {kind}")
    total = int(sample_rate * SFX_DURATION_S)
    rng = random.Random(_SFX_SEED)
    samples = array.array("h")
    for index in range(total):
        t = index / sample_rate
        samples.append(_to_pcm16(_waveform(kind, t, rng.random())))
    return samples


def _waveform(kind: str, t: float, noise: float) -> float:
    """归一化波形（-1..1）：kind → 包络×载波（math 波形，D7 四类口径）。"""
    if kind == "fire":
        body = 0.55 * (noise * 2.0 - 1.0) * math.exp(-t * 45.0)  # 噪声爆破
        thump = 0.8 * math.sin(math.tau * 70.0 * t) * math.exp(-t * 18.0)  # 低频冲击
        return 0.85 * (body + thump)
    if kind == "explosion":
        rumble = 0.5 * math.sin(math.tau * 50.0 * t) * math.exp(-t * 9.0)
        return 0.9 * ((noise * 2.0 - 1.0) * math.exp(-t * 7.0) + rumble)
    if kind == "hit":
        square = 1.0 if math.sin(math.tau * 880.0 * t) >= 0.0 else -1.0  # 金属方波
        return 0.45 * square * math.exp(-t * 40.0)
    # ui：短双音（660Hz → 880Hz 两段短纯音）。
    if t < 0.08:
        return 0.5 * math.sin(math.tau * 660.0 * t)
    if 0.12 <= t < 0.2:
        return 0.5 * math.sin(math.tau * 880.0 * t)
    return 0.0


def _to_pcm16(value: float) -> int:
    """归一化采样 → int16（钳幅防溢出，U17 值域合法口径）。"""
    return max(-32768, min(32767, round(value * 32767.0)))


class AudioBus:
    """事件→音效总线（契约表）：惰性 mixer 初始化，失败静默降级 + 静音开关。"""

    def __init__(self) -> None:
        self.enabled = False  # mixer 就绪标志（惰性首次 on_event 时尝试）
        self.muted = False  # FR-3.4 静音开关（M 键切换）
        self._checked = False  # 惰性初始化仅尝试一次（失败不再反复打扰音频设备）
        self._sounds: dict[str, pygame.mixer.Sound] = {}

    def on_event(self, kind: str, payload: dict) -> None:
        """combat_hook 直连入口：kind ∈ {fire, impact, destroy} → 播放映射音效。

        未启用/静音 → no-op；同帧多事件线性播放不阻塞逻辑（FR-3.2）。"""
        self._ensure_ready()
        if not self.enabled or self.muted:
            return
        if kind == "fire":
            self.play("fire")
        elif kind == "impact":
            self.play(_EVENT_SFX_HIT if payload.get("will_hit") else _EVENT_SFX_MISS)
        elif kind == "destroy":
            self.play(_EVENT_SFX_DESTROY)

    def play(self, kind: str) -> None:
        """播放一类音效（未启用/静音/未就绪 → 静默 no-op，FR-3.3）。"""
        if not self.enabled or self.muted:
            return
        sound = self._sounds.get(kind)
        if sound is not None:
            sound.play()

    def toggle_mute(self) -> bool:
        """静音切换（FR-3.4）：返回切换后的 muted 状态；未初始化也可安全调用。"""
        self.muted = not self.muted
        return self.muted

    def _ensure_ready(self) -> None:
        """惰性初始化（首次触发，仅一次）：mixer 可用 → 按当前混音格式预合成全部音效。

        已初始化则不重 init（pygame.init 已开混音时自适应其格式）；采样位深非
        16bit 等不支持格式 → 显式失败路径并入降级（enabled=False）。"""
        if self._checked:
            return
        self._checked = True
        try:
            init = pygame.mixer.get_init()
            if init is None:
                pygame.mixer.init(frequency=SFX_SAMPLE_RATE, size=-16, channels=1, buffer=512)
                init = pygame.mixer.get_init()
            if init is None:
                raise pygame.error("pygame.mixer unavailable")
            frequency, size, channels = init
            if size != -16 or channels not in (1, 2):
                raise pygame.error(f"unsupported mixer format: {init}")
            self._sounds = {kind: self._build_sound(synthesize_sfx(kind, frequency), channels) for kind in SFX_KINDS}
            self.enabled = True
        except Exception:  # noqa: BLE001 - dummy 驱动/无音频设备降级静默 no-op（FR-3.3）
            self.enabled = False

    @staticmethod
    def _build_sound(samples: array.array[int], channels: int) -> pygame.mixer.Sound:
        """采样序列 → Sound：buffer 按当前混音格式对齐（立体声逐样本复制）。"""
        if channels == 2:
            stereo: array.array[int] = array.array("h")
            for value in samples:
                stereo.append(value)
                stereo.append(value)
            return pygame.mixer.Sound(buffer=stereo.tobytes())
        return pygame.mixer.Sound(buffer=samples.tobytes())
