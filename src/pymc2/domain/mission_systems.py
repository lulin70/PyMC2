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

WEATHER_MODES: tuple[str, ...] = (
    "clear",
    "rain",
    "storm",
    "snow",
)  # A5 扩雪（官方 weather.cpp 无雪系统——程序化近似留痕）

# A5 天气演化常量（weather.h:20-35 官方数值直源）。
RAIN_UPDATE_S = 30.0  # BASE_RAIN_UPDATE_TIME：雨量趋势掷骰周期
RAIN_LIGHT_RATE = 0.01  # BASE_RAIN_LIGHT_RATE：rainLightLevel 每秒逼近 rainLevel 速率
RAIN_LEVEL_MAX = 4.0  # rainLevel 上限钳制（weather.cpp:242-243）
# A5 档位 → 雨量起点（weather.h:62-67 档位注记：≥2.0 Raining Hard/≥3.0 Storm；
# snow 程序化近似取 2.0 弱暗档）。
WEATHER_START_LEVEL: dict[str, float] = {"clear": 0.0, "rain": 2.5, "storm": 3.5, "snow": 2.0}

# A5 昼夜天光常量（camera.cpp:78-79 官方宏直源 + :283-289 夜色缺省）。
NIGHT_START_PITCH = 25.0  # 太阳仰角 > 25° 全昼（nightFactor 0）
NIGHT_LIGHT_PITCH = 10.0  # 仰角 < 10° 全夜（nightFactor 1）
SUNSET_START_ANGLE = 35.0  # 日落红晕起始角（camera.cpp:1210 fSunSetStartAngle 直源）
NIGHT_AMBIENT_RGB = (32, 32, 32)  # camera.cpp:283-285 夜 ambient 缺省
SUNSET_LIGHT_RGB = (205, 84, 31)  # camera.cpp:279-281 日落色缺省

# H6 闪电链常量（weather.cpp 同构近似直源：官方 BASE_* 数值定义不在资产内——
# check 间隔取官方 lighteningCheck 缺省 1.0；level 区间 64+RandomNumber(192) 直源；
# falloff/闪概率 MVP 取值留痕）。
LIGHTENING_CHECK_S = 1.0
LIGHTENING_FLASH_CHANCE = 0.5  # MVP 常量退役（A5 官方式 BASE_LIGHTENING_CHANCE×rainLevel）——保留兼容旧测试引用
BASE_LIGHTENING_CHANCE = 0.03  # weather.h:31 官方直源（闪概率 = 0.03 × rainLevel，:285）
LIGHTENING_LEVEL_MIN = 64.0  # weather.cpp:291 lighteningLevel = 64.0 + RandomNumber(192)
LIGHTENING_LEVEL_SPAN = 192.0

# W6 昼夜循环时钟（同构近似留痕：官方 day2NightTransitionTime 概念实证
# gamecam.cpp:566 注释 + updateDaylight 调用点 :402——演化参数不公开）。太阳弧
# 公式 pitch(t) = 90·(1+cos(2πt/T))/2：t=0 正午全昼（90）、t=T/2 午夜全夜（0）、
# 平滑无尖点；night/sunset 因数复用既有 camera.cpp 公式（A5 直源）。缺省关
# （None=静态 pitch——存量任务输出零改动）。
DAY_CYCLE_DEFAULT_PERIOD_S = 600.0  # 缺省昼夜周期（10 分钟任务 = 一整天弧）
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


def _thunder_tier(lightening_level: float) -> int:
    """闪电电平 → 雷声档 1-4（weather.cpp:294-309 直源：>210 THUNDER1、>176
    THUNDER3、>128 THUNDER2、否则 THUNDER4——官方档号非单调，直源保序）。"""
    if lightening_level > 210.0:
        return 1
    if lightening_level > 176.0:
        return 3
    if lightening_level > 128.0:
        return 2
    return 4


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

    weather: str = "clear"  # "clear" | "rain" | "storm" | "snow"（weather.cpp rainLevel 档位 MVP 直源）
    # A5 雨量动态（weather.h:58-83 字段直源）：rain_level 0..4 档位、rain_light_level
    # 缓动逼近（BASE_RAIN_LIGHT_RATE 0.01/s——渲染层暗化/夜因数消费）。
    rain_level: float = 0.0
    rain_light_level: float = 0.0
    rain_update_s: float = RAIN_UPDATE_S
    rain_factor: float = 0.05
    rain_trend: float = 1.0
    base_rain_chance: int = 100  # 档位保持掷骰（storm=100 恒 storm——e2e 确定性口径）
    # A5 昼夜天光（camera.cpp:1177-1197 直源）：太阳仰角（90=正午全昼；缺省白昼恒定
    # ——存量输出零改动）。
    light_pitch: float = 90.0
    # W6 昼夜循环时钟：None = 静态仰角（存量零改动）；周期 S 内太阳弧演化。
    day_cycle_period_s: float | None = None
    day_cycle_elapsed_s: float = 0.0
    # H6 闪电状态（weather.h:69-73 字段直源）：level 0..255（64+RandomNumber(192)），
    # check 间隔 BASE_LIGHTENING_FLASH_CHECK 官方缺省 1.0s。
    lightening_level: float = 0.0
    lightening_check_s: float = LIGHTENING_CHECK_S
    thunder_events: list[int] = field(default_factory=list)  # A5 雷声分级队列（tick 后 drain）
    mine_tiles: dict[tuple[int, int], bool] = field(default_factory=dict)  # tile → 武装态
    strikes: list[ArtilleryStrike] = field(default_factory=list)
    gates: list[Gate] = field(default_factory=list)
    radio_events: list[dict] = field(default_factory=list)  # 本帧无线电事件（hook 消费）

    def set_weather(self, mode: str) -> None:
        """天气切换（A5：档位 → 雨量起点直源映射——weather.cpp:173 init 直源
        rainLightLevel = startingRain，无渐入）。未知模式显式报错（loader 已校验）。"""
        if mode not in WEATHER_MODES:
            raise ValueError(f"unknown weather mode: {mode!r}")
        self.weather = mode
        self.rain_level = WEATHER_START_LEVEL[mode]
        self.rain_light_level = self.rain_level

    def set_light_pitch(self, pitch: float) -> None:
        """A5 昼夜太阳仰角（camera.cpp DayLightPitch 键语义）：0-180 度，90=正午。"""
        self.light_pitch = min(max(pitch, 0.0), 180.0)

    def set_day_cycle(self, period_s: float, *, start_pitch: float = 90.0) -> None:
        """W6 开启昼夜循环（同构近似——官方演化参数不公开，gamecam.cpp:566 概念留痕）：
        period_s = 全弧周期（正午→午夜→正午）；start_pitch = 起始仰角（弧相位对齐
        t=0 正午缺省）。周期 ≤0 显式报错（不静默吞）。"""
        if period_s <= 0.0:
            raise ValueError(f"day cycle period must be positive: {period_s}")
        self.day_cycle_period_s = period_s
        self.day_cycle_elapsed_s = 0.0
        self.light_pitch = min(max(start_pitch, 0.0), 180.0)

    @property
    def night_factor(self) -> float:
        """昼夜因数（camera.cpp:1188-1197 直源）：仰角 >25° 全昼 0、<10° 全夜 1、
        中间线性；仰角 = min(pitch, 180-pitch)（camera.cpp:1180-1182 折算直源）。"""
        altitude = min(self.light_pitch, 180.0 - self.light_pitch)
        if altitude > NIGHT_START_PITCH:
            return 0.0
        factor = (NIGHT_START_PITCH - altitude) / (NIGHT_START_PITCH - NIGHT_LIGHT_PITCH)
        return min(max(factor, 0.0), 1.0)

    @property
    def sunset_factor(self) -> float:
        """日落红晕因数（camera.cpp:1209-1211 直源）：太阳近地平线 <35° 渐显。"""
        altitude = min(self.light_pitch, 180.0 - self.light_pitch)
        angle_from_horizon = 90.0 - abs(90.0 - altitude)
        if angle_from_horizon >= SUNSET_START_ANGLE or altitude <= 0.0:
            return 0.0
        return min((SUNSET_START_ANGLE - angle_from_horizon) / SUNSET_START_ANGLE, 1.0)

    def drain_thunder(self) -> list[int]:
        """雷声分级队列单次取空（A5：flash 命中帧入队，combat hook 消费）。"""
        events = self.thunder_events
        self.thunder_events = []
        return events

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
        self._tick_weather(dt)
        self._tick_day_cycle(dt)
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
        """H6/A5 闪电判定链（weather.cpp:280-336 直源同构）：storm 态每 check 间隔
        掷闪——闪概率官方式 BASE_LIGHTENING_CHANCE × rainLevel（:285 直源，MVP 固定
        概率退役）；命中 → level 64..255 + 雷声分级入队（:294-309 四档直源）；
        level>192 flicker 随机升/降否则只降；非 storm 态 level 归零。"""
        if self.weather != "storm":
            self.lightening_level = 0.0
            return
        self.lightening_check_s -= dt
        if self.lightening_check_s <= 0.0:
            flash_chance = min(1.0, BASE_LIGHTENING_CHANCE * self.rain_level)
            if random.random() < flash_chance:
                self.lightening_level = min(
                    LIGHTENING_LEVEL_MAX,
                    LIGHTENING_LEVEL_MIN + random.uniform(0.0, LIGHTENING_LEVEL_SPAN),
                )
                self.thunder_events.append(_thunder_tier(self.lightening_level))  # :294-309 四档
            self.lightening_check_s = LIGHTENING_CHECK_S
        if self.lightening_level > 0.0:
            if self.lightening_level > 192.0 and random.random() < 0.5:  # 官方 flicker 升/降骰
                self.lightening_level = min(
                    LIGHTENING_LEVEL_MAX,
                    self.lightening_level + LIGHTENING_FALLOFF_PER_S * 0.33 * dt,
                )
            else:
                self.lightening_level = max(0.0, self.lightening_level - LIGHTENING_FALLOFF_PER_S * dt)

    def _tick_day_cycle(self, dt: float) -> None:
        """W6 昼夜循环时钟（同构近似——官方 day2NightTransitionTime 概念实证
        gamecam.cpp:566，演化参数不公开）：周期 S 内太阳弧 pitch(t) =
        90·(1+cos(2πt/T))/2（t=0 正午 90 → T/2 午夜 0 → 平滑无尖点）。
        None = 静态仰角（存量任务零改动）。"""
        if self.day_cycle_period_s is None:
            return
        self.day_cycle_elapsed_s += dt
        phase = 2.0 * math.pi * (self.day_cycle_elapsed_s % self.day_cycle_period_s) / self.day_cycle_period_s
        self.light_pitch = 90.0 * (1.0 + math.cos(phase)) / 2.0

    def _tick_weather(self, dt: float) -> None:
        """A5 雨量光动态（weather.cpp:257-272 直源）：rain_light_level 以官方速率
        逼近 rain_level（渐入渐出暗化）；雨量趋势演化链留痕（BASE_RAIN_UPDATE_TIME
        30s 掷骰——base_rain_chance 档位保持口径，clear 恒 0 零开销）。"""
        if self.rain_light_level < self.rain_level:
            self.rain_light_level = min(self.rain_level, self.rain_light_level + RAIN_LIGHT_RATE * dt)
        elif self.rain_light_level > self.rain_level:
            self.rain_light_level = max(self.rain_level, self.rain_light_level - RAIN_LIGHT_RATE * dt)
        if self.rain_level <= 0.0:
            return
        self.rain_update_s -= dt
        if self.rain_update_s > 0.0:
            return
        self.rain_update_s = RAIN_UPDATE_S
        # weather.cpp:218-245 趋势掷骰直源同构：低于 1.5 掷 ChanceOfRain 反转回升、
        # 高于 3.0 掷 (100-chance)% 反转回落、上限 4.0 钳制。
        roll = random.random() * 100.0
        if self.rain_level <= 1.5 and self.rain_trend < 0.0:
            if roll < self.base_rain_chance:
                self.rain_trend = 1.0
            else:
                self.rain_level = 0.0
        elif self.rain_level > 3.0 and roll < (100.0 - self.base_rain_chance):
            self.rain_trend = -1.0
        if self.rain_level > RAIN_LEVEL_MAX:
            self.rain_level = RAIN_LEVEL_MAX
        if self.rain_level <= 0.0:
            self.rain_level = 0.0
            self.rain_trend = 1.0

    def _area_damage(self, units: list[Unit], point: tuple[float, float], radius_px: float, damage: float) -> None:
        """半径内 CT 直伤（区域伤害无弹着部位语义——同构近似留痕）。"""
        for unit in units:
            if unit.alive and math.hypot(unit.x - point[0], unit.y - point[1]) <= radius_px:
                unit.apply_damage(MechLocation.CT, damage)
