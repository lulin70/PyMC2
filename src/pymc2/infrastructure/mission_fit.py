"""官方任务 .fit 解析（波5）：Data/Missions/mc2_XX.fit 直读敌方编制与任务元数据。

官方布局实证（mc2_01.fit）：
- [MissionSettings]：MissionName / ResourcePoints / DropWeightLimit / IsSinglePlayer
  （LogisticsData 任务经济同源——B4 单账本口径）；
- [Part N]（N=1..M）：ul ObjectNumber / c TeamID（0=玩家 PlayerPart=TRUE、
  1=敌方——mc2_01 实证 3 玩家 + 26 敌方）/ st CSVFile（机甲/载具名）/
  st ObjectProfile（pv*=载具、PM*=机甲 外观族）/ f PositionX,Y（官方世界
  坐标）/ f Rotation / f Damage（0..1 比例）；
- [Warrior N]：st Profile（驾驶员档案）+ st Brain（AI 档）——与 Part 无强关联
  序（官方按索引对齐留痕，本波不消费）；
- [Cameras]：Day/Sunset/Night 光照 RGB + LightDirPitch/Yaw + DayToNightTime
  （A5 天气光照管线同语义——任务级光照直源）。

坐标归一化：官方世界坐标跨度远超 PyMC2 战场网格——全体 Part bbox 线性映射到
战场 tile 域（保持相对布局；比例缩放留痕为解释口径）。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from pymc2.infrastructure.mc2_assets import FitValue, parse_fit_sections

TILE_DOMAIN = (6, 30)  # 归一化 tile 域（战场网格安全区——出生带 10 行避开）


@dataclass(frozen=True)
class MissionPart:
    """官方任务单位（[Part N] 直源）。kind 判定：ObjectProfile 前缀 pv→载具。"""

    csv_name: str
    object_profile: str
    tile: tuple[int, int]
    rotation: float
    damage: float
    team_id: int
    squad: int = 0  # R12-B `ul SquadNum` 直源（mc2_01.fit:116=2 等）——ABL 分波组号
    world_pos: tuple[float, float] = (0.0, 0.0)  # R13-A 官方世界坐标（分波聚类源——tile 已归一化不可逆）

    @property
    def is_vehicle(self) -> bool:
        return self.object_profile.lower().startswith("pv")


@dataclass(frozen=True)
class MissionLighting:
    """官方任务光照（[Cameras] 直源——A5 set_light 同语义）。"""

    light_pitch: float
    light_yaw: float
    day_rgb: tuple[int, int, int]
    day_ambient: tuple[int, int, int]
    sunset_rgb: tuple[int, int, int]
    night_rgb: tuple[int, int, int]
    night_ambient: tuple[int, int, int]
    day_to_night_time: float


@dataclass(frozen=True)
class MissionFitDef:
    """官方任务解析结果（波5：敌方编制/元数据/光照直读）。"""

    name: str
    resource_points: int
    drop_weight_limit: float
    allies: tuple[MissionPart, ...]
    enemies: tuple[MissionPart, ...]
    lighting: MissionLighting | None


def _int(value: FitValue | None, default: int) -> int:
    return value if isinstance(value, int) else default


def _float(value: FitValue | None, default: float) -> float:
    return value if isinstance(value, (int, float)) else default


def parse_mission_fit(path: Path, *, tile_domain: tuple[int, int] = TILE_DOMAIN) -> MissionFitDef | None:
    """官方任务 .fit → MissionFitDef（段缺失容错 → None 回退程序化编制）。"""
    try:
        sections = parse_fit_sections(path.read_bytes().decode(errors="replace"))
    except OSError:
        return None
    settings = sections.get("MissionSettings")
    if settings is None:
        return None
    parts: list[tuple[dict[str, FitValue], int]] = []
    index = 1
    while f"Part{index}" in sections:
        part = sections[f"Part{index}"]
        if _int(part.get("Exists"), 1) == 1 and "PositionX" in part:
            parts.append((part, index))
        index += 1
    if not parts:
        return None
    # bbox 线性归一化（保持相对布局——官方世界坐标 → 战场 tile 域）
    xs = [float(p["PositionX"]) for p, _ in parts]  # type: ignore[arg-type]
    ys = [float(p["PositionY"]) for p, _ in parts]  # type: ignore[arg-type]
    lo_x, hi_x = min(xs), max(xs)
    lo_y, hi_y = min(ys), max(ys)
    span_x = (hi_x - lo_x) or 1.0
    span_y = (hi_y - lo_y) or 1.0
    lo_t, hi_t = tile_domain

    def to_tile(part: dict[str, FitValue]) -> tuple[int, int]:
        tx = lo_t + round((float(part["PositionX"]) - lo_x) / span_x * (hi_t - lo_t))  # type: ignore[arg-type]
        ty = lo_t + round((float(part["PositionY"]) - lo_y) / span_y * (hi_t - lo_t))  # type: ignore[arg-type]
        return (min(max(tx, lo_t), hi_t), min(max(ty, lo_t), hi_t))

    allies: list[MissionPart] = []
    enemies: list[MissionPart] = []
    for part, order in parts:
        team = _int(part.get("TeamID"), 0)
        entry = MissionPart(
            csv_name=str(part.get("CSVFile", f"unit-{order}")),
            object_profile=str(part.get("ObjectProfile", "")),
            tile=to_tile(part),
            rotation=_float(part.get("Rotation"), 0.0),
            damage=min(max(_float(part.get("Damage"), 0.0), 0.0), 1.0),
            team_id=team,
            squad=_int(part.get("SquadNum"), 0),
            world_pos=(float(part["PositionX"]), float(part["PositionY"])),  # type: ignore[arg-type]
        )
        if team == 0:
            allies.append(entry)
        else:
            enemies.append(entry)
    cameras = sections.get("Cameras")
    lighting: MissionLighting | None = None
    if cameras is not None and "LightDirPitch" in cameras:
        lighting = MissionLighting(
            light_pitch=_float(cameras.get("LightDirPitch"), 50.0),
            light_yaw=_float(cameras.get("LightDirYaw"), 0.0),
            day_rgb=(
                _int(cameras.get("DayLightRed"), 255),
                _int(cameras.get("DayLightGreen"), 255),
                _int(cameras.get("DayLightBlue"), 225),
            ),
            day_ambient=(
                _int(cameras.get("DayAmbientRed"), 71),
                _int(cameras.get("DayAmbientGreen"), 71),
                _int(cameras.get("DayAmbientBlue"), 78),
            ),
            sunset_rgb=(
                _int(cameras.get("SunsetLightRed"), 205),
                _int(cameras.get("SunsetLightGreen"), 84),
                _int(cameras.get("SunsetLightBlue"), 31),
            ),
            night_rgb=(
                _int(cameras.get("NightLightRed"), 64),
                _int(cameras.get("NightLightGreen"), 64),
                _int(cameras.get("NightLightBlue"), 64),
            ),
            night_ambient=(
                _int(cameras.get("NightAmbientRed"), 32),
                _int(cameras.get("NightAmbientGreen"), 32),
                _int(cameras.get("NightAmbientBlue"), 32),
            ),
            day_to_night_time=_float(cameras.get("DayToNightTime"), -1.0),
        )
    return MissionFitDef(
        name=str(settings.get("MissionName", path.stem)),
        resource_points=_int(settings.get("ResourcePoints"), 0),
        drop_weight_limit=_float(settings.get("DropWeightLimit"), 300.0),
        allies=tuple(allies),
        enemies=tuple(enemies),
        lighting=lighting,
    )


# R13-A 分波聚类半径（官方世界单位）：官方 mc2_01.abl patrol1/2/3 由区域事件一次性
# 同时激活（:237-241 patrols_Area_Trigger——玩家进目标区域 → 三组全醒），官方数据无
# 逐组区域边界直源。忠实近似 = 官方世界坐标单链聚类：近邻（< 半径）归同簇，簇内任一
# 接触 → 全簇激活（AiCommander 组键）。半径 1024 units = 8 MC2 tile（128 units/tile）
# ≈ PyMC2 256px——与 CONTACT_RADIUS_PX 300px 同量级（锚定官方接触区间尺度）。
WAVE_CLUSTER_RADIUS_UNITS = 1024.0


def cluster_enemy_waves(parts: tuple[MissionPart, ...]) -> tuple[int, ...]:
    """敌方官方世界坐标单链聚类 → 波次号元组（与 parts 同序；1 起编——0 = 未编组）。

    近邻距离 < WAVE_CLUSTER_RADIUS_UNITS 归同簇（并查集单链传递——官方 patrol 簇
    连片分布语义）；簇号按首遇序稳定编号。``ul SquadNum`` 每台唯一（mc2_01 实测
    26 台 26 个组号，无分组信息），故分波语义由位置聚类近似——留痕 R12-B 失效根因。
    """
    count = len(parts)
    parent = list(range(count))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for first in range(count):
        for second in range(first + 1, count):
            fx, fy = parts[first].world_pos
            sx, sy = parts[second].world_pos
            if ((sx - fx) ** 2 + (sy - fy) ** 2) ** 0.5 < WAVE_CLUSTER_RADIUS_UNITS:
                parent[find(second)] = find(first)
    wave_by_root: dict[int, int] = {}
    waves: list[int] = []
    for index in range(count):
        root = find(index)
        if root not in wave_by_root:
            wave_by_root[root] = len(wave_by_root) + 1
        waves.append(wave_by_root[root])
    return tuple(waves)
