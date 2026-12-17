"""F-C BGM + Betty 语音测试（docs/DEBT_REMEDIATION_PLAN_20261217.md §2 F-C）。

AudioBus 双通道（BGM loops=-1 循环 / Betty 单发）+ prefs 双音量（官方
MusicVolume/BettyVolume 键名）。wav 用 wave 模块现写（官方资产零入库——测试
只造临时样本）。"""

from __future__ import annotations

import json
import math
import struct
import wave
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from pymc2.infrastructure.prefs import (
    DEFAULT_BETTY_VOLUME,
    DEFAULT_MUSIC_VOLUME,
    load_camera_views,
    load_volumes,
    save_camera_views,
    save_volumes,
)
from pymc2.presentation.audio import VOICE_EVENT_FILES, AudioBus

if TYPE_CHECKING:
    pass


def _write_wav(path: Path, seconds: float = 0.05, rate: int = 22050) -> None:
    """现写一个最小合法 wav（16bit 单声道正弦——官方资产零入库红线）。"""
    frames = b"".join(
        struct.pack("<h", int(12000 * math.sin(math.tau * 440.0 * i / rate))) for i in range(int(rate * seconds))
    )
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(frames)


class _FakePack:
    """duck-type 资产包：sfx_index/voice_index 指向临时 wav（AudioBus 只消费这两个入口）。"""

    def __init__(self, root: Path) -> None:
        self._sfx = {p.stem.lower(): p for p in root.glob("*.wav")}
        betty = root / "Betty"
        self._voice = {p.stem.lower(): p for p in betty.glob("*.wav")} if betty.is_dir() else {}

    def sfx_index(self) -> dict[str, Path]:
        return self._sfx

    def voice_index(self) -> dict[str, Path]:
        return self._voice


class TestVolumePrefs:
    def test_roundtrip(self, tmp_path: Path) -> None:
        path = tmp_path / "prefs.json"
        save_volumes(0.5, 0.6, path)
        assert load_volumes(path) == (0.5, 0.6)

    def test_missing_file_defaults(self, tmp_path: Path) -> None:
        assert load_volumes(tmp_path / "absent.json") == (DEFAULT_MUSIC_VOLUME, DEFAULT_BETTY_VOLUME)

    def test_coexists_with_view_keys(self, tmp_path: Path) -> None:
        path = tmp_path / "prefs.json"
        save_volumes(0.3, 0.4, path)
        save_camera_views([(280.0, 40.0)] * 4, path)  # 读改写不覆盖音量键
        assert load_volumes(path) == (0.3, 0.4)
        assert load_camera_views(path)[0] == (280.0, 40.0)

    def test_corrupt_defaults(self, tmp_path: Path) -> None:
        path = tmp_path / "prefs.json"
        path.write_text("{{bad", encoding="utf-8")
        assert load_volumes(path) == (DEFAULT_MUSIC_VOLUME, DEFAULT_BETTY_VOLUME)
        assert path.read_text(encoding="utf-8") == "{{bad"  # 读失败不写盘


class TestAudioBusBgmVoice:
    @pytest.fixture()
    def pack_root(self, tmp_path: Path) -> Path:
        _write_wav(tmp_path / "mc2_01.wav")
        _write_wav(tmp_path / "sfx_ppc_fire_combo.wav")
        betty = tmp_path / "Betty"
        betty.mkdir()
        _write_wav(betty / "cmp_mis_obj.wav")
        _write_wav(betty / "cmp_res_win.wav")
        return tmp_path

    @pytest.fixture()
    def bus(self, pack_root: Path) -> AudioBus:
        bus = AudioBus()
        bus.set_asset_pack(_FakePack(pack_root))  # type: ignore[arg-type]
        return bus

    def test_voice_mapping_official_stems(self) -> None:
        # 官方 Betty stem 直源（cmp_mis_obj/cmp_res_win/cmp_res_lose/cmp_log_deploy/cmp_log_newstuff）
        assert VOICE_EVENT_FILES["victory"] == "cmp_res_win"
        assert VOICE_EVENT_FILES["defeat"] == "cmp_res_lose"
        assert VOICE_EVENT_FILES["mission_start"] == "cmp_mis_obj"

    def test_start_bgm_plays_and_stops(self, bus: AudioBus) -> None:
        bus.start_bgm("mc2_01")
        assert bus._bgm is not None and bus._bgm_stem == "mc2_01"  # noqa: SLF001
        bus.stop_bgm()
        assert bus._bgm is None and bus._bgm_stem is None  # noqa: SLF001

    def test_start_bgm_missing_track_silent(self, bus: AudioBus) -> None:
        bus.start_bgm("mc2_99")  # 官方无此曲 → 宁缺勿错静音
        assert bus._bgm is None  # noqa: SLF001

    def test_start_bgm_same_stem_no_restart(self, bus: AudioBus) -> None:
        bus.start_bgm("mc2_01")
        sound = bus._bgm  # noqa: SLF001
        bus.start_bgm("mc2_01")
        assert bus._bgm is sound  # noqa: SLF001 同曲不重播

    def test_mute_stops_bgm(self, bus: AudioBus) -> None:
        bus.start_bgm("mc2_01")
        assert bus.toggle_mute() is True
        assert bus._bgm is None  # noqa: SLF001 静音即停循环音

    def test_set_volumes_clamps(self, bus: AudioBus) -> None:
        bus.set_volumes(2.0, -1.0)
        assert bus.music_volume == 1.0 and bus.betty_volume == 0.0

    def test_voice_and_sfx_loaded(self, bus: AudioBus) -> None:
        bus._ensure_ready()  # noqa: SLF001
        if not bus.enabled:  # dummy 驱动 mixer 不可用 → 全部静默（跳过断言不假绿）
            pytest.skip("mixer unavailable")
        assert "victory" in bus._voices  # noqa: SLF001
        assert bus._sounds["fire:ppc"] is not None  # noqa: SLF001

    def test_payload_written_by_volume_save_readable(self, tmp_path: Path) -> None:
        path = tmp_path / "prefs.json"
        save_volumes(0.5, 0.5, path)
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["MusicVolume"] == 0.5 and payload["BettyVolume"] == 0.5
