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

from pymc2.infrastructure.mission_pak import scenario_tune_from_fit
from pymc2.infrastructure.prefs import (
    DEFAULT_BETTY_VOLUME,
    DEFAULT_MUSIC_VOLUME,
    load_camera_views,
    load_volumes,
    save_camera_views,
    save_volumes,
)
from pymc2.presentation.audio import BETTY_SAMPLES, DIGITAL_MUSIC, VOICE_EVENT_FILES, AudioBus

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
        _write_wav(tmp_path / "sfx_ppc_fire_combo.wav")
        for stem in ("music00", "music08", "music09", "music27"):  # W9 DMS 锚点曲（任务/胜/负/主菜单）
            _write_wav(tmp_path / f"{stem}.wav")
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

    def test_start_mission_tune_plays_and_stops(self, bus: AudioBus) -> None:
        # W9：任务曲官方直源（scenarioTuneNum=0 → DMS0=music00 单发——mc2_01.fit:1620 实证）
        bus.start_mission_tune(0)
        assert bus._bgm is not None and bus._bgm_stem == "music00"  # noqa: SLF001
        bus.stop_bgm()
        assert bus._bgm is None and bus._bgm_stem is None  # noqa: SLF001

    def test_start_mission_tune_missing_track_silent(self, bus: AudioBus) -> None:
        bus.start_mission_tune(33)  # 官方无 music33 件（本包） → 宁缺勿错静音
        assert bus._bgm is None  # noqa: SLF001

    def test_start_mission_tune_clamps_negative(self, bus: AudioBus) -> None:
        bus.start_mission_tune(-3)  # 官方 uc 无符号语义 → 钳 0
        assert bus._bgm_stem == "music00"  # noqa: SLF001

    def test_start_menu_music_loops(self, bus: AudioBus) -> None:
        # W9：主菜单曲（mcl_mm.fit:26 TuneId=27 → DMS27 loop）
        bus.start_menu_music()
        assert bus._bgm_stem == "music27"  # noqa: SLF001
        bus.stop_bgm()

    def test_play_result_tune_win_lose(self, bus: AudioBus) -> None:
        # W9：结算曲官方直源（mission.cpp:684-688 WIN/LOSE_TUNE_0 = DMS8/9 单发）
        bus.play_result_tune(True)
        assert bus._bgm_stem == "music08"  # noqa: SLF001
        bus.play_result_tune(False)  # 换曲先停旧曲（官方 STREAM1 单流）
        assert bus._bgm_stem == "music09"  # noqa: SLF001
        bus.stop_bgm()

    def test_mute_stops_bgm(self, bus: AudioBus) -> None:
        bus.start_mission_tune(0)
        assert bus.toggle_mute() is True
        assert bus._bgm is None  # noqa: SLF001 静音即停循环音

    def test_set_volumes_clamps(self, bus: AudioBus) -> None:
        bus.set_volumes(2.0, -1.0)
        assert bus.music_volume == 1.0 and bus.betty_volume == 0.0

    def test_voice_and_sfx_loaded(self, bus: AudioBus) -> None:
        bus._ensure_ready()  # noqa: SLF001
        if not bus.enabled:  # dummy 驱动 mixer 不可用 → 全部静默（跳过断言不假绿）
            pytest.skip("mixer unavailable")
        assert "cmp_res_win" in bus._voices  # noqa: SLF001  W9 语音池 key=stem（betty.rsp 直序）
        assert bus._sounds["fire:ppc"] is not None  # noqa: SLF001

    def test_play_betty_out_of_range_silent(self, bus: AudioBus) -> None:
        # 官方 playBettySample 越界 return -1 同口径：静默不炸
        bus.play_betty(-1)
        bus.play_betty(54)
        assert bus._betty_channel is None or not bus._betty_channel.get_busy()  # noqa: SLF001

    def test_payload_written_by_volume_save_readable(self, tmp_path: Path) -> None:
        path = tmp_path / "prefs.json"
        save_volumes(0.5, 0.5, path)
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["MusicVolume"] == 0.5 and payload["BettyVolume"] == 0.5


class TestBettyDirectSource:
    """W9 Betty 全量直源钉测（sounds.h:170-226 × betty.rsp 直序——防手滑改动）。"""

    def test_betty_samples_count_and_order_anchors(self) -> None:
        # MAX_BETTY_SAMPLES=54 官方直源（sounds.h:226）；首尾 + 关键锚点直序
        assert len(BETTY_SAMPLES) == 54
        assert BETTY_SAMPLES[0] == "cmp_log_weight"  # 0 DROP_WEIGHT_EXCEEDED
        assert BETTY_SAMPLES[4] == "cmp_mis_obj"  # 4 OBJECTIVE_COMPLETE（objective.cpp:1932）
        assert BETTY_SAMPLES[18] == "cmp_res_win"  # 18 MISSION_WON（mechcmd2.cpp:2164）
        assert BETTY_SAMPLES[19] == "cmp_log_deploy"  # 19 DEPLOY_MSG
        assert BETTY_SAMPLES[28] == "cmp_log_newstuff"  # 28 NEW_EQUIPMENT（战利品）
        assert BETTY_SAMPLES[53] == "cmp_sensor_cap"  # 53 SENSOR_CAPTURED

    def test_voice_event_files_align_with_samples(self) -> None:
        # 老 F-C key 全部落入官方枚举序（同 stem 双入口一致性）
        for stem in VOICE_EVENT_FILES.values():
            assert stem in BETTY_SAMPLES

    def test_digital_music_anchors(self) -> None:
        # SOUND.SND [DigitalMusic] NumDMS=34 直源锚点（loop/音量官方值）
        assert len(DIGITAL_MUSIC) == 34
        assert DIGITAL_MUSIC[0] == ("music00", False, 0.8)  # Mission Start（mc2_01.fit:1620）
        assert DIGITAL_MUSIC[8] == ("music08", False, 0.8)  # WIN_TUNE_0（mission.cpp:684）
        assert DIGITAL_MUSIC[20] == ("music20", True, 0.8)  # Logistics（campaign.fit:134）
        assert DIGITAL_MUSIC[21][2] == 0.7  # Ambient 官方 0.7 音量档
        assert DIGITAL_MUSIC[27] == ("music27", True, 0.8)  # 主菜单（mcl_mm.fit:26 TuneId=27）
        assert DIGITAL_MUSIC[28] == ("music28", True, 0.8)  # Results（missionresults.cpp:192）
        assert DIGITAL_MUSIC[33] == ("music33", False, 1.0)  # EndCredits 官方 1.0 档


class TestScenarioTuneFit:
    """W9 任务曲 fit 读取钉测（mission fit `uc scenarioTuneNum` 全局变量直源）。"""

    def test_parse_and_missing(self, tmp_path: Path) -> None:
        fit = tmp_path / "mc2_01.fit"
        fit.write_text("...\nuc scenarioTuneNum = 0\n...\n", encoding="utf-8")
        assert scenario_tune_from_fit(fit) == 0
        fit.write_text("uc scenarioTuneNum = 5\n", encoding="utf-8")
        assert scenario_tune_from_fit(fit) == 5
        empty = tmp_path / "mc2_02.fit"
        empty.write_text("[Part1]\n", encoding="utf-8")
        assert scenario_tune_from_fit(empty) is None  # 无字段 → None（调用方缺省 0）
        assert scenario_tune_from_fit(tmp_path / "absent.fit") is None  # 文件缺失 → None
