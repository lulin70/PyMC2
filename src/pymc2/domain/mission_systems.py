"""G1 任务内容系统（docs/G123_MISSION_SYSTEMS_PLAN_20261217.md §2 G1）——官方语义复刻。

源码对照（2026-12-17 实证）：

- weather.cpp：MaxRainDrops/StartingRainLevel/ChanceOfRain 任务参数——本复刻为
  脚本动作驱动的天气二态（clear/rain），渲染层消费（雨幕 overlay）；
- gate.cpp：OpenRadius 接近开启（阵营判定）+ 离开自动闭合——Gate 状态机 +
  关闭门 tile 移动阻挡（battle 层 tick 末位校正回退，不动 Mech 内核）；
- artlry.cpp：任务事件召唤弹幕——ArtilleryStrike（delay/弹数/间隔/半径散布，
  落弹半径伤害 + impact 钩复用）；
- 布雷场（artlry/comndr 引用 + Betty cmp_minelayer_deplete + 语音 plt1_hittingmines）：
  雷场 tile 武装/触发耗损/伤害 + 无线电；
- radio.cpp（messageInfo 表驱动 per-warrior 语音）：无线电事件映射
  （Data/Sound/Pilots 620 wav 实测：plt{N}_{event} 命名）。

纯域逻辑（无 pygame/无全局）——BattleService.tick 编排（本波接线），脚本动作
（trigger.py 白名单扩展）与战斗事件为主驱动路径（非孤儿契约：触发即调用）。"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from pymc2.domain.entities.mech_chassis import MechLocation

if TYPE_CHECKING:
    from pymc2.domain.entities.unit import Unit

WEATHER_MODES: tuple[str, ...] = ("clear", "rain", "storm")  # H6 雷暴（weather.cpp rainLevel≥2.0 档直源）

# H6 闪电链常量（weather.cpp 同构近似直源：官方 BASE_* 数值定义不在资产内——
# check 间隔取官方 lighteningCheck 缺省 1.0；level 区间 64+RandomNumber(192) 直源；
# falloff/闪概率 MVP 取值留痕）。
LIGHTENING_CHECK_S = 1.0
LIGHTENING_FLASH_CHANCE = 0.5
LIGHTENING_LEVEL_MIN = 64.0  # weather.cpp:291 lighteningLevel = 64.0 + RandomNumber(192)
LIGHTENING_LEVEL_SPAN = 192.0
# 电平硬上限 255：官方 RandomNumber(192) 是整数 0..191（64+191=255）——Python
# uniform/浮点递增路径一律钳到 255（CI Python 3.12 浮点顺序曾让 flicker 升至 255.32）。
LIGHTENING_LEVEL_MAX = LIGHTENING_LEVEL_MIN + LIGHTENING_LEVEL_SPAN - 1.0
LIGHTENING_FALLOFF_PER_S = 60.0  # flicker 衰减（weather.cpp:323-336 同构）
MINE_DAMAGE = 20.0  # 触雷伤害（同构近似：官方 mine 伤害随 objtype，未逆明留痕）
ARTILLERY_SHELL_DAMAGE = 15.0  # 单发炮击伤害（同构近似留痕）
ARTILLERY_RADIUS_PX = 96.0  # 落弹伤害半径（3 tile）
GATE_OPEN_RADIUS_PX = 96.0  # 接近开启半径（gate.cpp OpenRadius 语义，同构近似 3 tile）
TILE_SIZE = 32  # mech.MAP tile 像素宽（此处局部常量避免反向依赖实体模块）

# 无线电事件白名单（Data/Sound/Pilots/plt{N}_{stem} 实测直源）。
RADIO_EVENTS: tuple[str, ...] = ("acknowledge", "deathscream", "mechcrippled", "hittingmines")
CRIPPLED_HULL_RATIO = 0.3  # 重创阈值（官方阈值未逆明——同构近似留痕）


def pilot_number(unit_id: str) -> int:
    """单位 → 无线电频道号 1-14（id 确定性散列——官方 per-warrior radio 槽位近似）。"""
    return sum(ord(c) for c in unit_id) % 14 + 1


@dataclass
class Gate:
    """建筑门（gate.cpp 语义复刻）：接近开启、离开闭合、关闭期 tile 阻挡移动。

    tiles = 门占 tile 集（关闭期阻挡）；faction: "player"/"enemy"/None = 允许
    开启的阵营（None = 双方）；open_radius_px 邻近判定半径（OpenRadius 直源键）。"""

    gate_id: str
    tiles: frozenset[tuple[int, int]]
    open_radius_px: float = GATE_OPEN_RADIUS_PX
    faction: str | None = None
    opened: bool = False

    def update(self, units: list[tuple[float, float, str]]) -> bool:
        """邻近判定一帧：阵营匹配单位进入半径 → 开；全部离开 → 闭。

        units = [(x, y, faction_str)]；返回状态是否变化（渲染/音效可消费）。"""
        near = False
        for x, y, f in units:
            if self.faction is not None and f != self.faction:
                continue
            for tx, ty in self.tiles:
                if math.hypot(x - (tx * TILE_SIZE + 16.0), y - (ty * TILE_SIZE + 16.0)) <= self.open_radius_px:
                    near = True
                    break
            if near:
                break
        changed = near != self.opened
        self.opened = near
        return changed


@dataclass
class ArtilleryStrike:
    """炮击支援（artlry.cpp 语义复刻）：延时后按 interval 逐发落弹（目标 tile
    半径内确定性散布），每发对半径内存活单位 CT 直伤（区域伤害无弹着部位语义，
    同构近似留痕）。"""

    target: tuple[float, float]
    shells: int = 6
    delay_s: float = 1.0
    interval_s: float = 0.4
    radius_px: float = ARTILLERY_RADIUS_PX
    damage: float = ARTILLERY_SHELL_DAMAGE
    seed: int = 0
    elapsed_s: float = 0.0
    fired: int = 0
    rng: random.Random = field(init=False)

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)

    @property
    def done(self) -> bool:
        return self.fired >= self.shells

    def tick(self, dt: float) -> tuple[float, float] | None:
        """推进一帧：延时 + 逐发落弹；返回本帧落弹点（无落弹 None）。"""
        if self.done:
            return None
        self.elapsed_s += dt
        if self.elapsed_s < self.delay_s or (self.elapsed_s - self.delay_s) < self.fired * self.interval_s:
            return None
        self.fired += 1
        angle = self.rng.uniform(0.0, math.tau)
        dist = self.rng.uniform(0.0, self.radius_px * 0.75)
        return (self.target[0] + math.cos(angle) * dist, self.target[1] + math.sin(angle) * dist)


@dataclass
class MissionSystems:
    """G1 五系统容器（BattleService 挂单实例）：天气 / 雷场 / 炮击 / 门 / 无线电。

    tick_systems 由 BattleService.tick 尾编排（接线点）；脚本动作（trigger.py）
    与战斗事件（击毁/重创/触雷）为主驱动路径（非孤儿契约：触发即调用）。
    H6 天气光：storm 态推进 lightening 判定链（weather.cpp:280-336 直源）——
    lighteningLevel 64..255 影响环境光（渲染层闪帧消费）。"""

    weather: str = "clear"  # "clear" | "rain" | "storm"（weather.cpp rainLevel 档位 MVP 直源）
    # H6 闪电状态（weather.h:69-73 字段直源）：level 0..255（64+RandomNumber(192)），
    # check 间隔 BASE_LIGHTENING_FLASH_CHECK 官方缺省 1.0s。
    lightening_level: float = 0.0
    lightening_check_s: float = LIGHTENING_CHECK_S
    mine_tiles: dict[tuple[int, int], bool] = field(default_factory=dict)  # tile → 武装态
    strikes: list[ArtilleryStrike] = field(default_factory=list)
    gates: list[Gate] = field(default_factory=list)
    radio_events: list[dict] = field(default_factory=list)  # 本帧无线电事件（hook 消费）

    def set_weather(self, mode: str) -> None:
        """天气切换。未知模式显式报错（loader 已校验——双保险）。"""
        if mode not in WEATHER_MODES:
            raise ValueError(f"unknown weather mode: {mode!r}")
        self.weather = mode

    def add_minefield(self, tiles: frozenset[tuple[int, int]]) -> int:
        """布置雷场（tile 武装）；返回新增 tile 数（已武装 tile 不重置）。"""
        added = 0
        for tile in tiles:
            if tile not in self.mine_tiles:
                added += 1
            self.mine_tiles[tile] = True
        return added

    def consume_mine(self, tile: tuple[int, int]) -> bool:
        """触发雷 tile：武装 → 耗损（官方单雷单发语义）；返回是否触发。"""
        if self.mine_tiles.get(tile, False):
            self.mine_tiles[tile] = False
            return True
        return False

    def spawn_gate(self, gate: Gate) -> Gate:
        self.gates.append(gate)
        return gate

    def blocked_tiles(self) -> frozenset[tuple[int, int]]:
        """关闭门占 tile（移动阻挡集——battle 层 tick 末位校正消费）。"""
        return frozenset(tile for gate in self.gates if not gate.opened for tile in gate.tiles)

    def call_radio(self, event: str, unit_id: str) -> None:
        """无线电事件入队（combat_hook("radio") 同帧双分发消费——fire/impact 先例）。"""
        if event not in RADIO_EVENTS:
            raise ValueError(f"unknown radio event: {event!r}")
        self.radio_events.append({"event": event, "pilot": pilot_number(unit_id), "unit_id": unit_id})

    def drain_radio(self) -> list[dict]:
        events, self.radio_events = self.radio_events, []
        return events

    def tick_systems(self, dt: float, units: list[Unit], impact_hook) -> None:
        """一帧编排（BattleService.tick 尾调用）：炮击落弹 + 触雷判定 + 门邻近。

        units = service.mechs.values()；impact_hook(kind, payload) = combat_hook
        引用（FX/音频同帧双分发——fire/impact/destroy 先例）。击杀判定由
        BattleService 层扫描（Fall/deathscream 收口）。"""
        for strike in self.strikes:
            while True:
                point = strike.tick(dt)
                if point is None:
                    break
                self._area_damage(units, point, strike.radius_px, strike.damage)
                impact_hook(
                    "impact",
                    {
                        "will_hit": True,
                        "impact_x": point[0],
                        "impact_y": point[1],
                        "damage": strike.damage,
                        "location": None,
                    },
                )
        self.strikes = [s for s in self.strikes if not s.done]
        self._tick_lightening(dt)
        for gate in self.gates:
            gate.update([(u.x, u.y, u.faction.value) for u in units if u.alive])
        for unit in units:
            if not unit.alive:
                continue
            if self.consume_mine(unit.tile):
                unit.apply_damage(MechLocation.CT, MINE_DAMAGE)
                impact_hook(
                    "impact",
                    {
                        "will_hit": True,
                        "impact_x": unit.x,
                        "impact_y": unit.y,
                        "damage": MINE_DAMAGE,
                        "location": MechLocation.CT.value,
                    },
                )
                self.call_radio("hittingmines", unit.id)

    def _tick_lightening(self, dt: float) -> None:
        """H6 闪电判定链（weather.cpp:280-336 直源同构）：storm 态每 check 间隔
        掷闪（命中 → level 64..255），level>192 flicker 随机升/降否则只降；非
        storm 态 level 归零（天气切换即停闪——rainLightLevel 缓降 MVP 简化）。"""
        if self.weather != "storm":
            self.lightening_level = 0.0
            return
        self.lightening_check_s -= dt
        if self.lightening_check_s <= 0.0:
            if random.random() < LIGHTENING_FLASH_CHANCE:
                self.lightening_level = min(
                    LIGHTENING_LEVEL_MAX,
                    LIGHTENING_LEVEL_MIN + random.uniform(0.0, LIGHTENING_LEVEL_SPAN),
                )
            self.lightening_check_s = LIGHTENING_CHECK_S
        if self.lightening_level > 0.0:
            if self.lightening_level > 192.0 and random.random() < 0.5:  # 官方 flicker 升/降骰
                self.lightening_level = min(
                    LIGHTENING_LEVEL_MAX,
                    self.lightening_level + LIGHTENING_FALLOFF_PER_S * 0.33 * dt,
                )
            else:
                self.lightening_level = max(0.0, self.lightening_level - LIGHTENING_FALLOFF_PER_S * dt)

    def _area_damage(self, units: list[Unit], point: tuple[float, float], radius_px: float, damage: float) -> None:
        """半径内 CT 直伤（区域伤害无弹着部位语义——同构近似留痕）。"""
        for unit in units:
            if unit.alive and math.hypot(unit.x - point[0], unit.y - point[1]) <= radius_px:
                unit.apply_damage(MechLocation.CT, damage)
