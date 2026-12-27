"""W7 程序化音频（FR-3 / 2.26）→ T-C5 官方音效优先：四类合成回退 + AudioBus。

资产对策（计划 §4.5 / §2.3）：官方音效不可入库 → 全程序化合成（array 模块生成
16bit PCM，缺省 22050Hz 单声道；不依赖 numpy/pygame.sndarray，零音频资产入库）。
T-C5（2026-12-08 用户裁定纳入）：``Data/Sound`` 根层 1770 wav 收割就位 → 事件
映射官方 wav 优先（pack 注入 + ``sfx_index``），文件缺失/损坏/未知武器 → 合成
回退（D7 恒等链）；映射表见 ``_SFX_EVENT_FILES``（文档留痕，对齐 W7 触发点）。

- ``synthesize_sfx(kind)``：fire=噪声爆破+低频冲击、explosion=指数衰减噪声、
  hit=金属质感方波短音、ui=短双音——四类统一时长（U17 长度一致口径）；
- ``AudioBus``：惰性 try-init（首次 on_event 触发）——SDL dummy / 无音频设备 /
  初始化失败 → ``enabled=False``，``play()``/``on_event()`` 静默 no-op（FR-3.3
  headless 必通，测试可注入 fake sink）；``muted`` 开关 + ``toggle_mute()``
  （FR-3.4，M 键，HUD 提示见 renderer._HINT_TEXT）；官方/合成 Sound 统一
  ``Sound.play()`` 单次线性播放（无通道管理——并发口径与 W7 一致）；
- 事件映射（D7/U18 合成回退链）：fire→fire；impact 命中→explosion、偏离→hit；
  destroy→explosion。官方层：fire 按武器名（payload ``weapon_name``）选 wav、
  impact 按 ``will_hit`` 选命中/偏离 wav、destroy 固定击毁 wav。"""

from __future__ import annotations

import array
import math
import random
from typing import TYPE_CHECKING

import pygame

if TYPE_CHECKING:
    from pathlib import Path

    from pymc2.infrastructure.mc2_assets import MC2AssetPack

SFX_SAMPLE_RATE = 22050  # 合成基准采样率（D7 定案）
SFX_DURATION_S = 0.4  # 四类统一时长（U17 长度一致断言口径）
SFX_KINDS: tuple[str, ...] = ("fire", "explosion", "hit", "ui")
_SFX_SEED = 20261203  # 确定性噪声源（同 kind 同波形，测试可复现）
# 事件 → 音效映射（D7）：命中/击毁=爆炸，偏离=尘土闷响（官方缺失回退链，恒等）。
_EVENT_FALLBACK_HIT = "explosion"
_EVENT_FALLBACK_MISS = "hit"
_EVENT_FALLBACK_DESTROY = "explosion"
# T-C5 官方音效映射表（Data/Sound 根层 wav stem 小写键；实测文件名为准）：
# - fire 按武器名（payload weapon_name；游戏内口径 ppc/mlaser/standard/autocannon）；
# - impact 按 will_hit 分流命中/偏离（偏离官方无专属 dirt 音——sfx_explo_britedebris2
#   脆性碎屑语义最近，留痕）；
# - destroy 固定 sfx_mech_explodes2（机甲击毁；HeloExplode 为载具语义）。
# 未列武器/文件缺失 → 合成回退（上链），未知 key 不播不炸。
_SFX_EVENT_FILES: dict[str, str] = {
    "fire:ppc": "sfx_ppc_fire_combo",
    "fire:mlaser": "sfx_lazer_fire(rate)",
    "fire:autocannon": "sfx_ac5_fire",
    "fire:standard": "sfx_mgun_fire",  # ac2 无 fire 变体（实测）——轻机炮语义最近
    "impact_hit": "sfx_ac2_mechhit",
    "impact_miss": "sfx_explo_britedebris2",
    "destroy": "sfx_mech_explodes2",
}
SFX_EVENT_FILES = _SFX_EVENT_FILES  # 公开契约别名（映射表文档留痕，测试消费）


def synthesize_thunder(tier: int, sample_rate: int = SFX_SAMPLE_RATE) -> array.array[int]:
    """A5 雷声四档合成（weather.cpp:294-309 THUNDER1-4 分级语义，程序化近似留痕）：
    tier1 最近最烈（衰减最慢）→ tier4 远雷（衰减最快）；低频轰鸣 + 噪声颗粒，
    1.2s 时长。tier 越界钳 1-4。"""
    tier = max(1, min(4, tier))
    total = int(sample_rate * 1.2)
    rng = random.Random(_SFX_SEED + tier)
    samples: array.array[int] = array.array("h")
    for index in range(total):
        t = index / sample_rate
        body = (rng.random() * 2.0 - 1.0) * 0.35 * math.exp(-t * (2.0 + tier))
        rumble = 0.6 * math.sin(math.tau * (36.0 + 8.0 * tier) * t) * math.exp(-t * (2.5 + tier))
        samples.append(_to_pcm16(body + rumble))
    return samples


# F-C Betty 语音映射（docs/DEBT_REMEDIATION_PLAN_20261217.md §2 F-C）——
# 官方 Betty 目录 cmp_* 语义实测直源：任务目标简报/胜/负/部署/战利品入账。
# 未列 key/文件缺失 → 静默（语音是增强层，无合成回退语义）。
_VOICE_EVENT_FILES: dict[str, str] = {
    "mission_start": "cmp_mis_obj",
    "victory": "cmp_res_win",
    "defeat": "cmp_res_lose",
    "deploy": "cmp_log_deploy",
    "loot": "cmp_log_newstuff",
}
VOICE_EVENT_FILES = _VOICE_EVENT_FILES  # 公开契约别名（测试消费）

# W9 Betty 全量 54 条（官方双直源）：mclib/sounds.h:170-226 BETTY_0..53 枚举
# × betty.rsp 行序（soundsys.cpp:847 playBettySample → seekPacket(id) packet
# 序 = rsp 直序）——索引 i → rsp 第 i 行 stem。老 key（VOICE_EVENT_FILES）
# 经官方枚举核对：mission_start=cmp_mis_obj(4 OBJECTIVE_COMPLETE)、
# victory=cmp_res_win(18 MISSION_WON)、defeat=cmp_res_lose(11 MISSION_LOST)、
# deploy=cmp_log_deploy(19 DEPLOY_MSG)、loot=cmp_log_newstuff(28 NEW_EQUIPMENT)。
_BETTY_SAMPLES: tuple[str, ...] = (
    "cmp_log_weight",  # 0 DROP_WEIGHT_EXCEEDED
    "cmp_mis_air",  # 1 AIR_SUPERIORITY
    "cmp_mis_compon",  # 2 COMPONENTS_CAPTURED
    "cmp_mis_nogo",  # 3 CANNOT_COMP_OBJ（objective.cpp:1919）
    "cmp_mis_obj",  # 4 OBJECTIVE_COMPLETE（objective.cpp:1932）
    "cmp_mis_point",  # 5 NEW_LEADER
    "cmp_mis_rp",  # 6 RESOURCE_CAPTURED
    "cmp_mis_thirty",  # 7 THIRTY_LEFT（controlgui.cpp:386 部署倒计时 30s）
    "cmp_mis_two",  # 8 TWO_MIN_LEFT（controlgui.cpp:381 部署倒计时 2min）
    "cmp_mlt",  # 9 PERIMETER_BREACH
    "cmp_res_bonus",  # 10 LOW_DROP_WEIGHT
    "cmp_res_lose",  # 11 MISSION_LOST（mechcmd2.cpp:2162）
    "cmp_res_obj_1",  # 12 PRI_OBJ_1_WON
    "cmp_res_obj_2",  # 13 PRI_OBJ_2_WON
    "cmp_res_obj_3",  # 14 PRI_OBJ_3_WON
    "cmp_res_sec_obj_1",  # 15 SEC_OBJ_1_WON
    "cmp_res_sec_obj_2",  # 16 SEC_OBJ_2_WON
    "cmp_res_sec_obj_3",  # 17 SEC_OBJ_3_WON
    "cmp_res_win",  # 18 MISSION_WON（mechcmd2.cpp:2164）
    "cmp_log_deploy",  # 19 DEPLOY_MSG（mpparameterscreen.cpp:794）
    "cmp_mis_repair",  # 20 REPAIR_COMPLETE
    "cmp_mis_norepair",  # 21 REPAIR_INCOMPLETE
    "cmp_mis_arty",  # 22 ARTILLERY_AVAILABLE
    "cmp_mis_sensor",  # 23 SENSOR_PROBE_AVAIL
    "cmp_mis_camera",  # 24 CAMERA_DRONE_AVAIL
    "cmp_log_greet",  # 25 NEW_CAMPAIGN（logistics.cpp:841）
    "cmp_log_vid",  # 26 OP_VIDEO
    "cmp_log_param",  # 27 BAD_FORCE_SELECTION
    "cmp_log_newstuff",  # 28 NEW_EQUIPMENT（战利品入账）
    "cmp_log_newstuff_spec_comp",  # 29 NEW_COMPONENT
    "cmp_log_newstuff_spec_mech",  # 30 NEW_MECH
    "cmp_log_newstuff_spec_pilot",  # 31 NEW_PILOT
    "cmp_log_newstuff_spec_mw",  # 32 NEW_MECHWARRIOR
    "cmp_log_newstuff_spec_veh",  # 33 NEW_VEHICLE
    "cmp_mlt_sensor",  # 34 SENS_TWR_CONTACT（bldng.cpp:952）
    "cmp_mlt_sensor_dest",  # 35 SENS_TWR_DESTROYED
    "cmp_mlt_perimeter_dest",  # 36 PERIMETER_ALARM_DEST
    "cmp_mis_2nogo",  # 37 SECOND_OBJ_NO_COMP
    "cmp_powerup",  # 38 POWERUP（mech.cpp:4833）
    "cmp_resources",  # 39 RESOURCES（bldng.cpp:966-970）
    "cmp_guardtowerattack",  # 40 GUARDATTACK
    "cmp_guardtowerdestroyed",  # 41 GUARDDESSTROYED
    "cmp_promo_reg",  # 42 PROMOREG（pilotreviewarea.cpp:1520）
    "cmp_promo_vet",  # 43 PROMOVET（:1515）
    "cmp_promo_eli",  # 44 PROMOELI（:1510）
    "cmp_promo_ace",  # 45 PROMOACE（:1504）
    "cmp_new_mech",  # 46 NEW_MECHS（mechpurchasescreen.cpp:225）
    "cmp_new_pilot",  # 47 NEW_PILOTS（pilotreadyscreen.cpp:288）
    "cmp_new_weapon",  # 48 NEW_WEAPONS（mechlabscreen.cpp:757）
    "cmp_recap_build",  # 49 BUILDING_RECAPTURED（bldng.cpp:898）
    "cmp_turrets_off",  # 50 GENERATOR_DESTROYED（turret.cpp:633）
    "cmp_repair_deplete",  # 51 REPAIR_GONE（mover.cpp:6760）
    "cmp_minelayer_deplete",  # 52 MINES_GONE（gvehicl.cpp:4452）
    "cmp_sensor_cap",  # 53 SENSOR_CAPTURED（bldng.cpp:952 语义近邻）
)
BETTY_SAMPLES = _BETTY_SAMPLES  # 公开契约别名（测试消费）
MAX_BETTY_SAMPLES = len(_BETTY_SAMPLES)  # sounds.h:226 直源同数（54 实证）

# W9 数字音乐 34 曲（官方 SOUND.SND [DigitalMusic] 直源——soundsys.cpp:169-213
# seekBlock("DigitalMusic") 读 st DMS{i}/b DMSLoop{i}/f DMSVolume{i}；sounds.h
# :132-167 消费枚举锚点：MISSION_START 0-4/CONTACT 5-7/WIN 8/LOSE 9/COMBAT
# 14-19/GAME_FINALE 20/BACKGROUND 21/LOGISTICS 22/CREDITS 23/RESULTS 28）：
# (stem, loop, volume) 三元组。
_DIGITAL_MUSIC: tuple[tuple[str, bool, float], ...] = (
    ("music00", False, 0.8),  # 0 Mission Start（mc2_01.fit:1620 scenarioTuneNum=0 实证）
    ("music01", False, 0.8),  # 1 Mission Start
    ("music02", False, 0.8),  # 2 Mission Start
    ("music03", False, 0.8),  # 3 Mission Start
    ("music04", False, 0.8),  # 4 Mission Start
    ("music05", False, 0.8),  # 5 Contact/Start
    ("music06", False, 0.8),  # 6 Contact/Start
    ("music07", False, 0.8),  # 7 Contact/Start
    ("music08", False, 0.8),  # 8 Win Tune（mission.cpp:684 WIN_TUNE_0）
    ("music09", False, 0.8),  # 9 Lose Tune（mission.cpp:688 LOSE_TUNE_0）
    ("music10", False, 0.8),  # 10 Mission Start
    ("music11", False, 0.8),  # 11 Mission Start
    ("music12", False, 0.8),  # 12 Mission Start
    ("music13", False, 0.8),  # 13 Mission Start
    ("music14", True, 0.8),  # 14 Combat loop
    ("music15", True, 0.8),  # 15 Combat loop
    ("music16", True, 0.8),  # 16 Combat loop
    ("music17", True, 0.8),  # 17 Combat loop
    ("music18", True, 0.8),  # 18 Combat loop
    ("music19", True, 0.8),  # 19 Combat loop
    ("music20", True, 0.8),  # 20 Logistics（campaign.fit:134 Tune=20 直源）
    ("music21", True, 0.7),  # 21 Ambient loop
    ("music22", True, 0.8),  # 22 Logistics（campaign.fit:18 Tune=22 直源）
    ("music23", True, 0.8),  # 23 Logistics（campaign.fit:207 Tune=23 直源）
    ("music24", False, 0.8),  # 24 Sensor/LOS tune
    ("music25", True, 0.7),  # 25 Ambient loop
    ("music26", True, 0.7),  # 26 Ambient loop
    ("music27", True, 0.8),  # 27 Splash loop（mcl_mm.fit:26 主菜单 TuneId=27 直源）
    ("music28", True, 0.8),  # 28 Results loop（missionresults.cpp:192）
    ("music29", False, 0.8),  # 29 Mission Cue
    ("music30", False, 0.8),  # 30 Mission Cue
    ("music31", True, 0.7),  # 31 Ambient loop
    ("music32", False, 1.0),  # 32 Vista cue
    ("music33", False, 1.0),  # 33 EndCredits
)
DIGITAL_MUSIC = _DIGITAL_MUSIC  # 公开契约别名（测试消费）
MENU_MUSIC_ID = 27  # mcl_mm.fit [Tunes] TuneId=27（MainMenu::init mainmenu.cpp:102 直源）
WIN_TUNE_ID = 8  # sounds.h:144 WIN_TUNE_0（mission.cpp:684）
LOSE_TUNE_ID = 9  # sounds.h:145 LOSE_TUNE_0（mission.cpp:688）
BETTY_THIRTY_LEFT = 7  # sounds.h:177（controlgui.cpp:386）
BETTY_TWO_MIN_LEFT = 8  # sounds.h:178（controlgui.cpp:381）
BETTY_OBJECTIVE_COMPLETE = 4  # sounds.h:174（objective.cpp:1932）
BETTY_CANNOT_COMP_OBJ = 3  # sounds.h:173（objective.cpp:1919）
BETTY_SECOND_OBJ_NO_COMP = 37  # sounds.h:207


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
    """事件→音效总线（契约表）：惰性 mixer 初始化，失败静默降级 + 静音开关。

    T-C5：官方 wav 优先（``set_asset_pack`` 注入 → 首次就绪时按 ``_SFX_EVENT_FILES``
    从 ``pack.sfx_index()`` 构 ``pygame.mixer.Sound``），官方缺失回退合成（恒等）。"""

    def __init__(self) -> None:
        self.enabled = False  # mixer 就绪标志（惰性首次 on_event 时尝试）
        self.muted = False  # FR-3.4 静音开关（M 键切换）
        self._checked = False  # 惰性初始化仅尝试一次（失败不再反复打扰音频设备）
        self._sounds: dict[str, pygame.mixer.Sound] = {}
        self._pack: MC2AssetPack | None = None  # T-C5 官方音效源（None=全合成）
        # F-C：BGM 单声道通道（官方任务曲 mc2_XX，loops=-1 循环）+ Betty 语音池
        # + 双音量（prefs MusicVolume/BettyVolume 官方键语义，0-1 浮点）。
        self.music_volume = 0.8  # 缺省档（官方滑条语义留痕：prefs.cpp writeIdLong）
        self.betty_volume = 0.9
        self._voices: dict[str, pygame.mixer.Sound] = {}
        self._betty_channel: pygame.mixer.Channel | None = None  # W9 官方 Betty 单通道（soundsys.cpp:831 占先语义）
        self._bgm: pygame.mixer.Sound | None = None
        self._bgm_stem: str | None = None
        self._radio: dict[str, pygame.mixer.Sound] = {}  # G1：p{N}:{event} → 已加载语音
        self._radio_failed: set[str] = set()  # 缺档负缓存（每帧重复查找防抖）

    def set_asset_pack(self, pack: MC2AssetPack | None) -> None:
        """官方音效资产注入（create_game 组合根调用；就绪前注入即可生效）。"""
        self._pack = pack

    def on_event(self, kind: str, payload: dict) -> None:
        """combat_hook 直连入口：kind ∈ {fire, impact, destroy} → 官方 wav 优先播放。

        未启用/静音 → no-op；同帧多事件线性播放不阻塞逻辑（FR-3.2）；未列
        key（未知武器/官方缺失）→ 合成回退链（D7 恒等）。"""
        self._ensure_ready()
        if not self.enabled or self.muted:
            return
        if kind == "fire":
            self.play_event(f"fire:{payload.get('weapon_name', '')}", "fire")
        elif kind == "impact":
            if payload.get("will_hit"):
                self.play_event("impact_hit", _EVENT_FALLBACK_HIT)
            else:
                self.play_event("impact_miss", _EVENT_FALLBACK_MISS)
        elif kind == "destroy":
            self.play_event("destroy", _EVENT_FALLBACK_DESTROY)
        elif kind == "radio":  # G1：无线电语音（per-warrior，radio.cpp messageInfo 近似）
            self.play_radio(str(payload.get("event", "")), int(payload.get("pilot", 1)))
        elif kind == "thunder":  # A5：雷声分级（weather.cpp:294-309 THUNDER1-4 四档）
            tier = int(payload.get("tier", 4))
            self.play_event(f"thunder{tier}", "thunder")

    def play_event(self, key: str, fallback_kind: str) -> None:
        """官方 key 优先播放（缺失 → 合成回退 kind；均缺失静默）。"""
        if not self.enabled or self.muted:
            return
        sound = self._sounds.get(key)
        if sound is None:
            sound = self._sounds.get(fallback_kind)
        if sound is not None:
            sound.play()

    def play_cinematic(self, stem: str) -> None:
        """G2 过场音轨（Data/Sound 根层 Cinema*.wav 直源，stem lower）：单发播放。
        缺曲/未启用/静默 → no-op（宁缺勿错——不复用他音轨）。"""
        self._ensure_ready()
        if not self.enabled or self.muted or self._pack is None or not stem:
            return
        path = self._pack.sfx_index().get(stem.lower())
        if path is None:
            return
        try:
            sound = pygame.mixer.Sound(str(path))
        except pygame.error:
            return
        sound.set_volume(self.music_volume)
        sound.play()

    def play(self, kind: str) -> None:
        """播放一类音效（未启用/静音/未就绪 → 静默 no-op，FR-3.3）。"""
        if not self.enabled or self.muted:
            return
        sound = self._sounds.get(kind)
        if sound is not None:
            sound.play()

    def toggle_mute(self) -> bool:
        """静音切换（FR-3.4）：返回切换后的 muted 状态；未初始化也可安全调用。
        静音即停 BGM（循环音持续放会盖过静音语义；SFX 单发自然结束）。"""
        self.muted = not self.muted
        if self.muted:
            self.stop_bgm()
        return self.muted

    def set_volumes(self, music_volume: float, betty_volume: float) -> None:
        """F-C 双音量注入（prefs 官方键语义；钳 0-1）。已加载 BGM 即时生效
        （W9：保留 DMSVolume 官方乘积——music_volume × digitalMusicVolume）。"""
        self.music_volume = max(0.0, min(1.0, music_volume))
        self.betty_volume = max(0.0, min(1.0, betty_volume))
        if self._bgm is not None and self._bgm_stem is not None:
            dms_volume = next((v for stem, _loop, v in _DIGITAL_MUSIC if stem == self._bgm_stem), 1.0)
            self._bgm.set_volume(self.music_volume * dms_volume)

    def _play_dms(self, music_id: int, *, loops: int | None = None) -> None:
        """W9 数字音乐统一出口（soundsys.cpp:690 digitalStream.init 直源同构）：
        DMS{music_id} → (stem, loop, volume) → sfx_index 查件 → Sound。音量 =
        music_volume × DMSVolume（soundsys.cpp:529 digitalMasterVolume ×
        musicVolume × digitalMusicVolume[id] 直源乘积）；loops 缺省按 DMSLoop
        直源（t → -1 循环、f → 单发）。换曲先停旧曲（官方 STREAM1 单流语义）。
        缺曲/越界/未启用 → 静默（宁缺勿错）。"""
        self._ensure_ready()
        if not self.enabled or self.muted or self._pack is None:
            return
        if not 0 <= music_id < len(_DIGITAL_MUSIC):
            return
        stem, dms_loop, dms_volume = _DIGITAL_MUSIC[music_id]
        path = self._pack.sfx_index().get(stem)
        if path is None:
            return
        try:
            sound = pygame.mixer.Sound(file=str(path))
        except Exception:  # noqa: BLE001 - 损坏 wav 静默（增强层零阻塞）
            return
        self.stop_bgm()
        sound.set_volume(self.music_volume * dms_volume)
        sound.play(loops=-1 if loops is None and dms_loop else (loops if loops is not None else 0))
        self._bgm = sound
        self._bgm_stem = stem

    def start_menu_music(self) -> None:
        """W9 主菜单曲（mcl_mm.fit:26 [Tunes] TuneId=27 直源 → DMS27 "Bandits"
        splash loop——mainmenu.cpp:476 playDigitalMusic(tuneId) 同口径）。"""
        self._play_dms(MENU_MUSIC_ID)

    def start_mission_tune(self, tune_num: int) -> None:
        """W9 任务曲（官方 scenarioTuneNum → DigitalMusic id 直源：mc2_01.fit
        :1620 uc scenarioTuneNum=0 实证；abl playDigitalMusic(MissionStartTune)
        → DMS{tune_num} = music{NN}.wav）。负值钳 0（官方 uc 无符号语义）。"""
        self._play_dms(max(0, tune_num))

    def play_result_tune(self, victory: bool) -> None:
        """W9 结算曲（mission.cpp:684-688 直源）：胜 → DMS8（WIN_TUNE_0）、
        负 → DMS9（LOSE_TUNE_0），单发（DMSLoop=f 官方直源）。"""
        self._play_dms(WIN_TUNE_ID if victory else LOSE_TUNE_ID)

    def stop_bgm(self) -> None:
        """停止 BGM（任务结束/静音/换曲）。"""
        if self._bgm is not None:
            self._bgm.stop()
            self._bgm = None
            self._bgm_stem = None

    def play_voice(self, key: str) -> None:
        """F-C Betty 语音（官方 cmp_* 语义映射表）：未列/缺失/未启用 → 静默。

        W9 统一走 Betty 单通道占先门（soundsys.cpp:831 官方语义——播报中丢弃
        新请求）。"""
        self._ensure_ready()
        if not self.enabled or self.muted:
            return
        stem = _VOICE_EVENT_FILES.get(key)
        if stem is not None:
            self._play_betty_stem(stem)

    def play_betty(self, betty_id: int) -> None:
        """W9 官方 playBettySample 直源（soundsys.cpp:829-847）：枚举 id →
        betty.rsp 直序 stem。越界静默（官方 return -1 同口径）；占先门同上。"""
        self._ensure_ready()
        if not self.enabled or self.muted:
            return
        if 0 <= betty_id < MAX_BETTY_SAMPLES:
            self._play_betty_stem(_BETTY_SAMPLES[betty_id])

    def _play_betty_stem(self, stem: str) -> None:
        """Betty 单通道占先播报：通道忙 → 丢弃（官方 bettySoundBite != NULL
        门直源）；通道未预留 → 预留 0 号（set_reserved）。"""
        if self._betty_channel is None and pygame.mixer.get_init() is not None:
            pygame.mixer.set_reserved(1)  # 0 号通道独占（BETTY_CHANNEL 官方固定通道同构）
            self._betty_channel = pygame.mixer.Channel(0)
        channel = self._betty_channel
        if channel is None or channel.get_busy():
            return  # 官方占先语义：播报中丢弃新请求
        sound = self._voices.get(stem)
        if sound is None:
            return
        sound.set_volume(self.betty_volume)
        channel.play(sound)

    def play_radio(self, event: str, pilot: int) -> None:
        """G1 无线电语音（Pilots/plt{N}_{event} 真源）：频道优先指定 pilot，
        缺档逐频道回退（1-14 全缺静默——增强层零阻塞）。"""
        self._ensure_ready()
        if not self.enabled or self.muted or self._pack is None or not event:
            return
        key = f"p{pilot}:{event}"
        if key not in self._radio and key not in self._radio_failed:
            path = self._pack.pilots_index().get(key)
            if path is None:
                self._radio_failed.add(key)
            else:
                try:
                    self._radio[key] = pygame.mixer.Sound(file=str(path))
                except Exception:  # noqa: BLE001 - 损坏 wav 负缓存
                    self._radio_failed.add(key)
        sound = self._radio.get(key)
        if sound is None:
            # 指定频道缺档 → 逐频道回退（其他驾驶员代播——官方 radio 槽位近似）
            for num in range(1, 15):
                fallback_key = f"p{num}:{event}"
                if fallback_key in self._radio_failed:
                    continue
                if fallback_key not in self._radio:
                    path = self._pack.pilots_index().get(fallback_key)
                    if path is None:
                        self._radio_failed.add(fallback_key)
                        continue
                    try:
                        self._radio[fallback_key] = pygame.mixer.Sound(file=str(path))
                    except Exception:  # noqa: BLE001
                        self._radio_failed.add(fallback_key)
                        continue
                sound = self._radio[fallback_key]
                break
        if sound is not None:
            sound.play()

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
            # A5 雷声池：tier1-4 分档样本 + "thunder" 回退键（tier4 同源——合成链恒等口径）。
            for tier in range(1, 5):
                self._sounds[f"thunder{tier}"] = self._build_sound(synthesize_thunder(tier, frequency), channels)
            self._sounds["thunder"] = self._sounds["thunder4"]
            self._load_official_sounds()
            self._load_voices()
            self.enabled = True
        except Exception:  # noqa: BLE001 - dummy 驱动/无音频设备降级静默 no-op（FR-3.3）
            self.enabled = False

    def _load_official_sounds(self) -> None:
        """T-C5：官方 wav → Sound 追加进池（单文件损坏跳过，合成回退兜底）。

        官方 wav 采样率与 mixer 输出不一致时 pygame 自动重采样（``Sound(file=)``
        语义）；stem 小写键对齐官方大小写混排。"""
        if self._pack is None:
            return
        index = self._pack.sfx_index()
        for key, stem in _SFX_EVENT_FILES.items():
            path: Path | None = index.get(stem)
            if path is None:
                continue
            try:
                self._sounds[key] = pygame.mixer.Sound(file=str(path))
            except Exception:  # noqa: BLE001 - 单个损坏 wav 跳过，不阻断整池加载
                continue

    def _load_voices(self) -> None:
        """F-C → W9：官方 Betty wav → 语音池全量 54 条（voice_index；key=stem
        ——betty.rsp 直序；损坏单条跳过）。老 key 经 _VOICE_EVENT_FILES 映射
        消费同一池。"""
        if self._pack is None:
            return
        index = self._pack.voice_index()
        for stem in _BETTY_SAMPLES:
            if stem in self._voices:
                continue
            path = index.get(stem)
            if path is None:
                continue
            try:
                self._voices[stem] = pygame.mixer.Sound(file=str(path))
            except Exception:  # noqa: BLE001 - 单个损坏 wav 跳过
                continue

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
