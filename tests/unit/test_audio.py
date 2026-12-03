"""W7 程序化音频单测（W7_TEST_PLAN §2.4：U17-U20，4 例）。

设计（docs/W7_DESIGN_20261203.md D7）：合成与 mixer 解耦——事件映射/静音用 fake
sink（替换 play 记录调用序列），真实 mixer 仅测 try-init 失败静默降级（headless）。
"""

from __future__ import annotations

import pygame
import pytest

from pymc2.presentation.audio import SFX_DURATION_S, SFX_KINDS, SFX_SAMPLE_RATE, AudioBus, synthesize_sfx


class TestSynthesize:
    def test_u17_four_waveforms(self) -> None:
        """U17：四类波形非空、长度一致（统一时长）、16bit 值域合法。"""
        waveforms = {kind: synthesize_sfx(kind) for kind in SFX_KINDS}
        expected_len = int(SFX_SAMPLE_RATE * SFX_DURATION_S)
        for samples in waveforms.values():
            assert len(samples) == expected_len
            assert all(-32768 <= value <= 32767 for value in samples)
            assert any(value != 0 for value in samples)  # 非全零（有声段）
        with pytest.raises(ValueError):
            synthesize_sfx("unknown")


class _FakeSound:
    """fake mixer.Sound：记录 play 调用次数（事件对齐/静音冻结断言口径）。"""

    def __init__(self) -> None:
        self.calls = 0

    def play(self) -> None:
        self.calls += 1


class TestEventMapping:
    def test_u18_event_to_sfx_mapping(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """U18：fake sink——fire→fire、impact 命中→explosion / 偏离→hit、
        destroy→explosion 计数对齐（E4 事件对齐口径）。"""
        bus = AudioBus()
        bus._checked = True  # 跳过真实 mixer（事件映射与混音解耦，D7）
        bus.enabled = True
        sounds = {kind: _FakeSound() for kind in SFX_KINDS}
        bus._sounds = sounds
        bus.on_event("fire", {"attacker_id": "px-01"})
        bus.on_event("impact", {"will_hit": True, "damage": 25})
        bus.on_event("impact", {"will_hit": False, "damage": 0})
        bus.on_event("destroy", {"target_id": "ex-01"})
        assert sounds["fire"].calls == 1
        assert sounds["explosion"].calls == 2  # 命中 impact + destroy
        assert sounds["hit"].calls == 1  # 偏离 impact
        assert sounds["ui"].calls == 0

    def test_u19_mute_toggle(self) -> None:
        """U19：toggle_mute 后 play 不发声（fake 调用数冻结）；再切恢复。"""
        bus = AudioBus()
        bus._checked = True
        bus.enabled = True
        sound = _FakeSound()
        bus._sounds = {kind: sound for kind in SFX_KINDS}
        assert bus.toggle_mute() is True
        bus.on_event("fire", {})
        bus.play("explosion")  # 直连 play 同样被静音拦截
        assert sound.calls == 0
        assert bus.toggle_mute() is False
        bus.on_event("fire", {})
        bus.play("explosion")
        assert sound.calls == 2


class TestHeadless:
    def test_u20_mixer_failure_degrades_silently(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """U20：mixer init 失败路径 → enabled=False，play/toggle 静默无异常（FR-3.3）。"""
        monkeypatch.setattr(pygame.mixer, "get_init", lambda: None)

        def _boom(*args: object, **kwargs: object) -> None:
            raise pygame.error("no audio device")

        monkeypatch.setattr(pygame.mixer, "init", _boom)
        bus = AudioBus()
        bus.on_event("fire", {})  # 惰性 init 失败 → 静默
        assert bus.enabled is False
        bus.play("fire")
        bus.on_event("impact", {"will_hit": True})
        assert bus.toggle_mute() is True  # 静音开关不受降级影响
        assert bus.muted is True
