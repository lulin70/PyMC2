"""T-C5 官方音效单测（MC2_ASSET_COLLECTION_PLAN §3 T-C5）：sfx_index + 官方优先/
合成回退 + 事件路由。真实资产环境 skipif（CI 跳过；本地全量取证）；事件路由用
fake sink（U18 同口径，与混音解耦）。"""

from __future__ import annotations

import pygame
import pytest

from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.audio import SFX_EVENT_FILES, SFX_KINDS, AudioBus

_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(
    _REAL_ROOT is None or not (_REAL_ROOT / "Data" / "Sound").is_dir(),
    reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）",
)


class _FakeSound:
    """fake mixer.Sound：记录 play 调用次数（U18 fake sink 口径）。"""

    def __init__(self) -> None:
        self.calls = 0

    def play(self) -> None:
        self.calls += 1


def _fake_bus(sounds: dict[str, _FakeSound]) -> AudioBus:
    """fake sink 总线（跳过真实 mixer；事件路由断言与混音解耦，D7）。"""
    bus = AudioBus()
    bus._checked = True
    bus.enabled = True
    bus._sounds = sounds
    return bus


class TestSfxIndex:
    """pack.sfx_index：Data/Sound 根层 wav 索引（大小写归一 + 子目录排除）。"""

    def test_index_real_asset(self) -> None:
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        index = pack.sfx_index()
        assert len(index) >= 400  # 根层 424 wav（Music/Pilots 不入池）
        assert "sfx_ppc_fire_combo" in index  # 大小写混排 → 小写键
        assert "sfx_ping3" in index  # .WAV 大写后缀收录
        assert all(path.suffix.lower() == ".wav" for path in index.values())
        assert pack.sfx_index() is index  # lazy 缓存恒等

    def test_mapping_files_all_exist(self) -> None:
        """映射表 ↔ 资产一致性钉：_SFX_EVENT_FILES 全部 stem 在索引内（防漂移）。"""
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        index = pack.sfx_index()
        missing = {stem for stem in SFX_EVENT_FILES.values() if stem not in index}
        assert not missing, f"映射表引用缺失官方文件: {missing}"


class TestOfficialFirst:
    """官方 wav 优先加载 + 合成回退恒等（DOD）。"""

    def test_bus_loads_official_sounds(self) -> None:
        """真实 mixer（SDL dummy 可就绪）：官方 key 全部装载 + 合成四类保持。"""
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        bus = AudioBus()
        bus.set_asset_pack(pack)
        bus.on_event("fire", {"weapon_name": "ppc"})  # 惰性就绪（dummy 音频静默）
        assert bus.enabled is True
        for key in SFX_EVENT_FILES:
            assert key in bus._sounds, f"官方音效未装载: {key}"
            assert isinstance(bus._sounds[key], pygame.mixer.Sound)
        for kind in SFX_KINDS:
            assert kind in bus._sounds  # 合成回退链恒等保持
        bus.on_event("fire", {"weapon_name": "unknown-gun"})  # 未知武器 → 合成回退不炸
        bus.on_event("impact", {"will_hit": False})
        bus.on_event("destroy", {})

    def test_bus_without_pack_pure_synth(self) -> None:
        """无 pack：合成四类 + A5 雷声池就位、官方 key 零装载（恒等口径）。"""
        bus = AudioBus()
        bus.on_event("fire", {})
        assert bus._pack is None
        assert set(bus._sounds) == {*SFX_KINDS, "thunder", "thunder1", "thunder2", "thunder3", "thunder4"}


class TestEventRouting:
    """事件路由（fake sink）：官方 key 优先、缺失回退 D7 恒等链。"""

    def test_fire_routes_by_weapon_name(self) -> None:
        sounds = {key: _FakeSound() for key in ("fire", "explosion", "hit", "ui", "fire:ppc", "fire:mlaser")}
        bus = _fake_bus(sounds)
        bus.on_event("fire", {"weapon_name": "ppc"})
        assert sounds["fire:ppc"].calls == 1 and sounds["fire"].calls == 0
        bus.on_event("fire", {"weapon_name": "mlaser"})
        assert sounds["fire:mlaser"].calls == 1 and sounds["fire"].calls == 0
        bus.on_event("fire", {"weapon_name": "unknown-gun"})  # 未列武器 → 合成回退
        assert sounds["fire"].calls == 1
        bus.on_event("fire", {"attacker_id": "px-01"})  # 无武器名（U18 同构载荷）→ 回退
        assert sounds["fire"].calls == 2

    def test_impact_destroy_routes_official_keys(self) -> None:
        keys = ("fire", "explosion", "hit", "ui", "impact_hit", "impact_miss", "destroy")
        sounds = {key: _FakeSound() for key in keys}
        bus = _fake_bus(sounds)
        bus.on_event("impact", {"will_hit": True})
        assert sounds["impact_hit"].calls == 1 and sounds["explosion"].calls == 0
        bus.on_event("impact", {"will_hit": False})
        assert sounds["impact_miss"].calls == 1 and sounds["hit"].calls == 0
        bus.on_event("destroy", {})
        assert sounds["destroy"].calls == 1 and sounds["explosion"].calls == 0
        # 官方 key 缺失（文件缺失/未装载）→ 回退合成（D7 恒等）
        bus2 = _fake_bus({key: _FakeSound() for key in SFX_KINDS})
        bus2.on_event("impact", {"will_hit": True})
        bus2.on_event("impact", {"will_hit": False})
        bus2.on_event("destroy", {})
        assert bus2._sounds["explosion"].calls == 2  # hit + destroy 回退
        assert bus2._sounds["hit"].calls == 1  # miss 回退

    def test_mixer_failure_with_pack_degrades_silently(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """mixer 失败 + pack 注入：同样静默降级（enabled=False，不炸）。"""
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        monkeypatch.setattr(pygame.mixer, "get_init", lambda: None)

        def _boom(*args: object, **kwargs: object) -> None:
            raise pygame.error("no audio device")

        monkeypatch.setattr(pygame.mixer, "init", _boom)
        bus = AudioBus()
        bus.set_asset_pack(pack)
        bus.on_event("fire", {"weapon_name": "ppc"})
        assert bus.enabled is False
        bus.play_event("fire:ppc", "fire")  # 降级后直连静默
