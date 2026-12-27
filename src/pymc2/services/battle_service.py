"""战斗编排服务：移动/开火/停止/火力姿态指令与逐帧推进（M1+M2）。

M7 自动交战（用户反馈：开火自动化）：注入 dispatcher 后，tick 内对每个存活、
FireMode.FREE 的机甲自动锁定射程内最近敌机甲，构造 TacticalOrder（origin=SELF）
经 OrderDispatcher 下发，与玩家/指挥官指令同源同路径；显式指定目标（attack_target_id
仍有效）优先，HOLD 火力纪律不自动锁定。未注入 dispatcher 时行为与存量完全一致。

让路协商（MC2-05 直线插值版，修复敌我机甲重叠穿人）：每帧构建占位快照（静态占位
tile + 移动机甲运动快照），移动机甲在本帧将进入新 tile 且该 tile 被静态存活机甲
占据、或与另一移动机甲互换对冲时，本帧停走（yield，武器/散热照常推进）。
连续让路超过 YIELD_TIMEOUT_TICKS 强制通行（防死锁逃生阀）；两个移动机甲非互换
不互阻（穿越语义，与 PyCC2 MC2-05 一致）。yield 状态存 service 内部 dict
（按 mech.id 的连续被阻帧数），实体零新字段。

P1-A 高程：service 恒持有 ElevationGrid（缺省全零平面，flat 快路径移动数学与存量
一致）——上坡步进耗时按每 +1 级 ×CLIMB_COST_PER_LEVEL 复利加成（下坡 ×1.0），
爬升限制目标 tile 高于当前 >CLIMB_MAX_DELTA 的 MOVE_TO 直接拒绝（回执沿用现有
dispatcher 失败惯例：指令入 order_log、dispatch 返回 False）；高程不参与让路
占位/互换判定（语义不变）。见 docs/P1A_DESIGN_20261121.md §2。

P1-B 视线遮挡：fire_at（全路径击发咽喉）/ _nearest_enemy_in_range（锁定候选）/
_auto_engage 下发条件三处联动 has_line_of_sight——视线被挡不击发、不作为新锁定
候选、不下发自动交战指令；已锁定目标被挡不清锁（锁定有效性仍按存活+射程口径），
仅抑制击发，冷却照常走（被挡 tick 未击发不写 cd_remaining，计时照常推进）；
显式 ATTACK_OBJECT 被挡按指令失败惯例（入 order_log、dispatch False、锁不落）。
flat 快路径恒通 → 存量零语义改动。见 docs/P1B_DESIGN_20261121.md §2。

P2 单位谱系：字段名 mechs 的 dict 泛化为 dict[str, Unit]（Unit 协议鸭子类型，
docs/P2_DESIGN_20261121.md §4）——Vehicle（整体 HP/无热量/可移动）与 Turret
（整体 HP/不可移动）与 Mech 同池；move_mech 增 mobile 门槛（炮塔移动指令拒绝，
机甲恒 True 零差异）；fire_at 弹丸构造按武器三分类（build_projectiles，BALLISTIC
缺省路径逐字节一致）；_predicted_move_pos 改读协议 move_speed_px_s/mobility_penalty
（Mech 数值恒等，预测数学与实体推进同式不漂移）。_auto_engage/LOS/让路/salvage
逻辑零改动（协议成员已覆盖）。
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

from pymc2.domain.elevation import (
    CLIMB_COST_PER_LEVEL,
    CLIMB_MAX_DELTA,
    ElevationGrid,
    MutableElevationGrid,
)
from pymc2.domain.entities.mech import (
    DEFAULT_PILOTING_SKILL,
    FALL_DURATION_S,
    HEADING_STEPS,
    HIT_LEVEL_HEAVY,
    JUMP_MAX_TILES,
    MAP_TILES,
    PILOTING_SKILL_BY_RANK,
    TILE_SIZE_PX,
    Faction,
    FireMode,
    JumpPhase,
    Mech,
    Weapon,
    WeaponType,
    heading_bucket,
)
from pymc2.domain.entities.mech_chassis import MechLocation, make_medium_chassis
from pymc2.domain.entities.pilot import Pilot, PilotSkill
from pymc2.domain.entities.turret import Turret
from pymc2.domain.entities.unit import Unit
from pymc2.domain.entities.vehicle import VEHICLE_HEADING_STEPS, Vehicle
from pymc2.domain.mission_systems import CRIPPLED_HULL_RATIO, MissionSystems
from pymc2.domain.orders.tactical_order import OrderOrigin, OrderType, TacticalOrder
from pymc2.domain.systems.ballistic import (
    DEFAULT_PROJECTILE_SPEED_PX_S,
    Projectile,
    ShotRng,
    build_projectiles,
    resolve_shot,
)
from pymc2.domain.terrain_rules import FOREST_COVER_MULTIPLIER, ROAD_SPEED_MULTIPLIER

if TYPE_CHECKING:
    from pymc2.services.order_dispatcher import OrderDispatcher

SELECT_HALF_PX = 16.0
# T5-10 静态对象摧毁：官方数据无对象 HP/命中域统一字段（bldng damage 由武器
# 结算、[Bounds] per-类型 ini ±20wu）——观感裁决：hp=10（弹 damage 5-15 →
# 1-2 发摧毁）、命中半径 8px（[Bounds] 5px 过小于弹散布，判定域宽容差留痕）。
OBJECT_DEFAULT_HP = 10.0
OBJECT_HIT_RADIUS_PX = 8.0

# 让路超时逃生阀：连续让路帧数超过该值强制通行（PyCC2 MC2-05 同款 90 帧，防死锁）。
YIELD_TIMEOUT_TICKS = 90


def _tile_of(x: float, y: float) -> tuple[int, int]:
    """像素坐标 → tile 坐标（与 Mech.tile 同口径）。"""
    return (int(x) // TILE_SIZE_PX, int(y) // TILE_SIZE_PX)


@dataclass
class BattleObject:
    """静态场景对象实体（T5-10 摧毁态——官方 Building::setDamage 语义直源）。

    bldng.cpp:1144-1153：damage ≥ damageLevel → setStatus(OBJECT_STATUS_DESTROYED)
    + appearance->setObjStatus(DESTROYED) → genactor 换 genDmgShape。PyMC2 最小
    闭环：弹丸落点命中（official [Bounds] ±20wu=5px 过小于弹散布半径——观感裁决
    radius_px=8 ≈ ±32wu 家族缺省）→ hp 递减 → destroyed（渲染层分派 dmg mesh）。
    index = pak ObjPlacement 枚举序（decor3d 分派键同源——placement 无 id 字段）。"""

    index: int
    x: float
    y: float
    hp: float = OBJECT_DEFAULT_HP
    destroyed: bool = False
    appearance: str = ""
    object_class: int = -1
    radius_px: float = OBJECT_HIT_RADIUS_PX
    # H3 占领（TACTICAL_ORDER_CAPTURE 直源）：captureable 建筑可被玩家单位驻留占领。
    captureable: bool = False
    captured: bool = False
    # H4 维修站（TACTICAL_ORDER_GETFIXED 直源 warrior.cpp:6644 mechBay 语义同构）：
    # refit 建筑可承接友军单位驻留维修。
    refit: bool = False


@dataclass
class SensorStrike:
    """H3 传感器打击脉冲（missiongui.cpp:269 sendSensorStrike 同构近似）：区域
    侦测 8s——期间渲染层对区域内敌方单位画 blip 显形。"""

    x: float
    y: float
    radius_px: float = 300.0
    remaining_s: float = 8.0


# H4 维修速率（TACTICAL_ORDER_GETFIXED 同构近似：官方 mechBay 驻留全修——本复刻
# 按 hull 派生口径恒速恢复，摧毁部位不修，MVP 留痕）。
REPAIR_HULL_PER_S = 6.0


def _predicted_move_pos(unit: Unit, target: tuple[float, float], speed_scale: float, dt: float) -> tuple[float, float]:
    """本帧推进后的预测位置（不落位）：与 Mech._advance_move / Vehicle.tick 同式
    （unit.move_speed_px_s × 机动惩罚 × 高程加成 × dt，dist ≤ step 吸附目标）——
    改动移动物理必须同步实体推进，否则让路判定相位漂移。"""
    tx, ty = target
    dx = tx - unit.x
    dy = ty - unit.y
    dist = math.hypot(dx, dy)
    step = unit.move_speed_px_s * (1.0 - unit.mobility_penalty) * speed_scale * dt
    if dist <= step:
        return (tx, ty)
    return (unit.x + dx / dist * step, unit.y + dy / dist * step)


class _MoverFrame(NamedTuple):
    """单个移动机甲的本帧运动快照（tile 坐标）。"""

    current_tile: tuple[int, int]
    next_tile: tuple[int, int]  # 本帧推进后将进入的 tile
    target_tile: tuple[int, int]  # 移动目标像素点所在 tile


class _OccupancySnapshot(NamedTuple):
    """每帧占位快照：静态占位 tile 与移动机甲运动快照（让路协商输入）。"""

    static_tiles: dict[tuple[int, int], str]
    movers: dict[str, _MoverFrame]


# M1 初始战局：双机甲沿道路（tile row 10）对峙，间距 384px，双方武器均可及。
PLAYER_SPAWN_TILE = (6, 10)
ENEMY_SPAWN_TILE = (18, 10)
PLAYER_WEAPON_DAMAGE = 25
ENEMY_WEAPON_DAMAGE = 15


def _tile_center(tile_x: int, tile_y: int) -> tuple[float, float]:
    return (tile_x * TILE_SIZE_PX + TILE_SIZE_PX / 2, tile_y * TILE_SIZE_PX + TILE_SIZE_PX / 2)


class BattleService:
    """战术层编排：持有单位与投射物，提供指令接口与 tick。"""

    def __init__(
        self,
        *,
        rng: ShotRng | None = None,
        projectile_speed_px_s: float = DEFAULT_PROJECTILE_SPEED_PX_S,
        elevation: ElevationGrid | None = None,
        road_tiles: frozenset[tuple[int, int]] | None = None,
        forest_tiles: frozenset[tuple[int, int]] | None = None,
    ) -> None:
        self.mechs: dict[str, Unit] = {}  # P2 泛化：字段名保留（存量调用零改动），值为任意 Unit
        self.projectiles: list[Projectile] = []
        # W13 插值快照：tick 首行记录上子步单位位（渲染层 lerp(prev, cur, alpha)
        # 消费——固定步长模拟 + 高刷新率渲染解耦；缺省空 = alpha 恒等直通）。
        self.prev_mech_positions: dict[str, tuple[float, float]] = {}
        # T5-10 静态对象实体表（index = pak ObjPlacement 枚举序；空 = 无对象战局，
        # 存量 create_m*_battle 零影响）。
        self.objects: dict[int, BattleObject] = {}
        self.selected_ids: list[str] = []
        self._rng: ShotRng = rng if rng is not None else random.Random()
        self.projectile_speed_px_s = projectile_speed_px_s
        # P1-A 高程：缺省全零平面（flat 快路径，移动/渲染与存量零差异）。
        self.elevation: ElevationGrid = elevation if elevation is not None else ElevationGrid.flat()
        # 2.23 道路加速：道路 tile 集合注入（None = 无道路加成，存量移动数学逐字节
        # 不变——回归钉前提）。判定规则统一走 terrain_rules.is_road_tile（pak
        # terrain_type 优先 / 十字回退），组合根按地图布局注入集合。
        self.road_tiles: frozenset[tuple[int, int]] | None = road_tiles
        # 2.22 森林遮挡（批 A terrain_rules 注入式先例沿用）：森林 tile 集合注入
        # （None/空集 = 命中率零改动——无 pak 回退明示为空集）。
        self.forest_tiles: frozenset[tuple[int, int]] | None = forest_tiles
        # M6 任务脚本钩子：每帧 tick 末尾回调（None = 不启用，M1-M5 存量零影响）。
        # 返回值声明为 object 以兼容带返回值的回调（如 ScriptEngine.tick 返回触发 id 列表）。
        self.tick_hook: Callable[[BattleService], object] | None = None
        # W7 战斗表现钩子（D5，沿用 tick_hook 先例）：fire/impact/destroy 三事件在
        # 既有咽喉单点发出（None = 不启用，存量行为/测试零扰动；hook 异常不吞）。
        self.combat_hook: Callable[[str, dict], None] | None = None
        # 2.18 地形破坏：crater 后的地形重算回调（None = 不启用；tick 尾统一 flush
        # ——重算在 tick 尾，crater 数据即改（occupancy/LOS 同帧一致））。
        self.terrain_changed_hook: Callable[[ElevationGrid], None] | None = None
        self._terrain_dirty = False
        self._cratered_tiles_this_tick: set[tuple[int, int]] = set()  # 同 tile 齐射去重
        # M7 自动交战：注入 dispatcher 后 FREE 机甲自动锁定射程内最近敌机甲
        # （None = 关闭，存量测试/直构战局零影响）。
        self.dispatcher: OrderDispatcher | None = None
        # 让路协商（MC2-05）：mech.id → 连续被阻帧数；清零时机见 _advance_with_yield。
        self._yield_ticks: dict[str, int] = {}
        # G1 任务内容系统容器（docs/G123_MISSION_SYSTEMS_PLAN_20261217.md §2 G1）：
        # 天气/雷场/炮击/门/无线电——脚本动作与战斗事件驱动，tick 尾编排（非孤儿
        # 契约：触发即调用）。缺省空态 = 存量战局零影响。
        self.systems: MissionSystems = MissionSystems()
        # G1 重创/阵亡报告去重（每单位一次——deathscream 单发语义，防逐帧刷屏）
        self._crippled_reported: set[str] = set()
        self._death_reported: set[str] = set()
        # H3 指令状态：占领驻留待判 / 传感器脉冲 / 撤离离场单位（保留数据不结算）
        self._capture_pending: list[tuple[str, int]] = []
        self.sensor_strikes: list[SensorStrike] = []
        self.withdrawn_units: dict[str, Unit] = {}
        # H4 后勤驻留待判：维修（mech_id → refit 建筑 index）/ 打捞（mech_id → 残骸 id）
        self._refit_pending: dict[str, int] = {}
        self._recover_pending: dict[str, str] = {}

    def add_mech(self, mech: Unit) -> None:
        self.mechs[mech.id] = mech
        if not mech.alive:
            self._death_reported.add(mech.id)  # G1：入场即毁（读档残骸）不入击杀扫描

    def add_object(self, obj: BattleObject) -> None:
        self.objects[obj.index] = obj

    def get(self, mech_id: str) -> Unit | None:
        return self.mechs.get(mech_id)

    @property
    def selected_id(self) -> str | None:
        """主选中单位 id（多选时为首个）。"""
        return self.selected_ids[0] if self.selected_ids else None

    @property
    def selected(self) -> Unit | None:
        sid = self.selected_id
        if sid is None:
            return None
        return self.mechs.get(sid)

    def select_at(self, x: float, y: float) -> bool:
        """选中点击处的己方单位（敌方不可选，替换当前选择）。"""
        unit = self.unit_at(x, y, faction=Faction.PLAYER)
        if unit is None:
            return False
        self.selected_ids = [unit.id]
        return True

    def select_in_rect(self, x0: float, y0: float, x1: float, y1: float) -> int:
        """框选：替换当前选择为矩形内全部己方机甲；返回选中数量（0 表示清空）。"""
        left, right = min(x0, x1), max(x0, x1)
        top, bottom = min(y0, y1), max(y0, y1)
        picked: list[str] = []
        for mech in self.mechs.values():
            if mech.faction is not Faction.PLAYER:
                continue
            if left <= mech.x <= right and top <= mech.y <= bottom:
                picked.append(mech.id)
        self.selected_ids = picked
        return len(picked)

    def unit_at(self, x: float, y: float, *, faction: Faction | None = None) -> Unit | None:
        """返回命中点击处的单位（可按阵营过滤），无命中返回 None。"""
        for unit in self.mechs.values():
            if faction is not None and unit.faction is not faction:
                continue
            if abs(unit.x - x) <= SELECT_HALF_PX and abs(unit.y - y) <= SELECT_HALF_PX:
                return unit
        return None

    def move_mech(self, mech_id: str, x: float, y: float) -> bool:
        """下达移动指令（移动即解除警戒姿态；不可移动单位/强制关机/跳跃中/爬升超限被拒）。"""
        mech = self.mechs.get(mech_id)
        if mech is None or not mech.alive:
            return False
        if not mech.mobile:  # P2：炮塔等固定工事不可移动（指令入日志、dispatch False 失败惯例）
            return False
        if mech.heat.shutdown_active or mech.powered_down:
            return False
        if isinstance(mech, Mech) and mech.jump_phase is not JumpPhase.NONE:
            return False  # 2.29：跳跃中不可叠加移动指令（互斥路由）
        if not self._climb_permitted(mech, (x, y)):
            return False
        mech.guarding = False
        mech.move_to(x, y)
        return True

    def jump_mech(self, mech_id: str, x: float, y: float) -> bool:
        """2.29 跳跃指令：落点合法性校验后起跳；非法 → 拒绝且零副作用（不写冷却）。

        校验链：仅 Mech（载具/炮塔无跳跃）/存活/未关机/与移动指令互斥（move_target
        非空拒绝）/冷却就绪/位移 1..JUMP_MAX_TILES（≤4 tile，原地跳无意义）/落点
        高差（climb_allowed，与爬升限制同口径）/落点占用（其他存活单位所在 tile，
        含他机滞空保留格——起跳格与落点格整段保留，T-B D6 口径）。
        """
        mech = self.mechs.get(mech_id)
        if not isinstance(mech, Mech) or not mech.alive:
            return False
        if mech.heat.shutdown_active or mech.powered_down:
            return False
        if mech.move_target is not None:
            return False  # 与移动指令并存拒绝（先 STOP 或等走完）
        if not mech.jump_ready:
            return False
        dist_tiles = math.hypot(x - mech.x, y - mech.y) / TILE_SIZE_PX
        if not 1.0 <= dist_tiles <= JUMP_MAX_TILES:
            return False
        target_tile = _tile_of(x, y)
        if not self.elevation.climb_allowed(mech.tile, target_tile):
            return False
        for other in self.mechs.values():
            if other is mech or not other.alive:
                continue
            # T-B D6：他机滞空期起跳格/落点格整段保留 → 落点冲突拒绝（落地结算
            # 前置校验；保留格在 _occupancy_snapshot 同源标记，防穿越口径一致）。
            if (
                isinstance(other, Mech)
                and other.jump_phase is not JumpPhase.NONE
                and target_tile in (other.jump_start_tile, other.jump_target_tile)
            ):
                return False
            if other.tile == target_tile:
                return False  # 落点被其他存活单位占用
        mech.begin_jump(x, y)
        return True

    def jump_toward(self, mech_id: str, target_tile: tuple[int, int]) -> bool:
        """2.29 方向跳跃入口（J 键路由）：目标 tile 按方向钳制 ≤JUMP_MAX_TILES（超距
        自动截短），再走 jump_mech 全量校验（互斥/冷却/高差/占用）；钳制后原地 → 拒绝
        （零副作用）。"""
        mech = self.mechs.get(mech_id)
        if mech is None:
            return False
        tile_x, tile_y = mech.tile
        dx = float(target_tile[0] - tile_x)
        dy = float(target_tile[1] - tile_y)
        dist = math.hypot(dx, dy)
        if dist > JUMP_MAX_TILES:
            scale = JUMP_MAX_TILES / dist
            dx, dy = dx * scale, dy * scale
        jump_tile = (tile_x + int(round(dx)), tile_y + int(round(dy)))
        if jump_tile == mech.tile:
            return False  # 钳制后原地：无意义跳跃（jump_mech 同口径拒绝）
        jump_x = jump_tile[0] * TILE_SIZE_PX + TILE_SIZE_PX / 2
        jump_y = jump_tile[1] * TILE_SIZE_PX + TILE_SIZE_PX / 2
        return self.jump_mech(mech_id, jump_x, jump_y)

    def _climb_permitted(self, mech: Unit, target_px: tuple[float, float]) -> bool:
        """P1-A 爬升限制（无寻路简化）：目标 tile 高于当前 tile 超过 CLIMB_MAX_DELTA
        → 该段移动不可达，直接拒绝（回执沿用 dispatcher 失败惯例）。flat 恒放行。"""
        grid = self.elevation
        if grid.is_flat():
            return True
        delta = grid.elevation_at(_tile_of(*target_px)) - grid.elevation_at(mech.tile)
        return delta <= CLIMB_MAX_DELTA

    def _climb_multiplier(self, mech: Unit, target: tuple[float, float], dt: float) -> float:
        """本帧移动步长加成（2.23 同点接入道路系数 + P1-A 上坡耗时加成，乘法复合）。

        - 道路（2.23）：所在 tile ∈ road_tiles → ×ROAD_SPEED_MULTIPLIER（49 → 61.25
          px/s 基线，R10-③ 官方速度直源；按当前 tile 判定——道路全程提速，非仅进格
          帧；road_tiles=None 恒不生效，存量零改动）；
        - 高程（P1-A）：本帧将进入 tile 高于当前 tile 时耗时 ×CLIMB_COST_PER_LEVEL^Δ
          （即步长速度取倒数 1/1.5^Δ，上坡变慢；下坡/平地 ×1.0 不加速）。

        高程以基础速度预测进入 tile（_predicted_move_pos，与 Mech._advance_move
        同式），Δ≤0（平地/下坡）或仍在 tile 内 → ×1.0；flat 快路径跳过预测
        （道路系数照常——2.23 道路多在平地，让路预测同源同式不漂移）。
        """
        multiplier = 1.0
        if self.road_tiles and mech.tile in self.road_tiles:
            multiplier *= ROAD_SPEED_MULTIPLIER
        grid = self.elevation
        if grid.is_flat():
            return multiplier
        entered = _tile_of(*_predicted_move_pos(mech, target, 1.0, dt))
        if entered == mech.tile:
            return multiplier
        delta = grid.elevation_at(entered) - grid.elevation_at(mech.tile)
        if delta <= 0:
            return multiplier
        return multiplier / CLIMB_COST_PER_LEVEL**delta

    def set_fire_mode(self, mech_id: str, mode: FireMode) -> bool:
        """设置火力姿态（HOLD 后 fire_at 被拒绝直至恢复 FREE）。"""
        mech = self.mechs.get(mech_id)
        if mech is None or not mech.alive:
            return False
        mech.fire_mode = mode
        return True

    def stop_mech(self, mech_id: str) -> bool:
        """停止当前移动（警戒姿态不变）。"""
        mech = self.mechs.get(mech_id)
        if mech is None or not mech.alive:
            return False
        mech.move_target = None
        return True

    def set_guard(self, mech_id: str, *, guarding: bool = True) -> bool:
        """设置警戒姿态：原地不追击（警戒时清除移动目标）。"""
        mech = self.mechs.get(mech_id)
        if mech is None or not mech.alive:
            return False
        mech.guarding = guarding
        if guarding:
            mech.move_target = None
        return True

    def set_powered(self, mech_id: str, powered: bool) -> bool:
        """H3 停机/启机（missiongui.cpp KEY_PRIOR/NEXT powerUp/powerDown 直源）：
        停机 → 移动/跳跃/开火全拒（shutdown 同款拒绝链）+ 清移动目标；启机立即
        恢复（官方重启耗时留痕——MVP 无耗时）。"""
        mech = self.mechs.get(mech_id)
        if mech is None or not mech.alive:
            return False
        mech.powered_down = not powered
        if mech.powered_down:
            mech.move_target = None
        return True

    def eject_mech(self, mech_id: str) -> bool:
        """H3 弹射（missiongui.cpp KEY_END eject 直源）：驾驶员离机（ejected 标记
        ——击杀扫描免 deathscream），机体全毁走 Fall 残骸链路（同构近似：官方
        eject 后机体就地成残骸 + 驾驶员存活的战役层结算后续波）。"""
        mech = self.mechs.get(mech_id)
        if not isinstance(mech, Mech) or not mech.alive:
            return False
        mech.ejected = True
        mech.apply_damage(MechLocation.CT, mech.chassis.total_integrity)
        return True

    def withdraw_mech(self, mech_id: str) -> bool:
        """H3 撤离（tacordr.h TACTICAL_ORDER_WITHDRAW 直源）：单位移向最近地图
        边缘 tile，抵达即离场（转 withdrawn_units——不参与后续存活/结算判定；
        官方战役层撤离结算后续波留痕）。"""
        mech = self.mechs.get(mech_id)
        if mech is None or not mech.alive or not mech.mobile:
            return False
        tx, ty = mech.tile
        edge_x = 0 if tx <= MAP_TILES - 1 - tx else MAP_TILES - 1
        edge_y = 0 if ty <= MAP_TILES - 1 - ty else MAP_TILES - 1
        target = (edge_x, ty) if tx and MAP_TILES - 1 - tx else (tx, edge_y)
        if min(tx, MAP_TILES - 1 - tx) > min(ty, MAP_TILES - 1 - ty):
            target = (tx, edge_y)
        mech.withdrawing = True
        mech.guarding = False
        mech.move_to(target[0] * TILE_SIZE_PX + 16.0, target[1] * TILE_SIZE_PX + 16.0)
        return True

    def capture_object(self, mech_id: str, tile: tuple[int, int]) -> bool:
        """H3 占领（tacordr.h TACTICAL_ORDER_CAPTURE + missiongui.cpp:1803-1863
        可占领目标直源）：可占领建筑 → 单位移向目标 tile，驻留即占领（tick 尾
        判定 → captured 置位 + object_captured 事件）。"""
        mech = self.mechs.get(mech_id)
        if mech is None or not mech.alive:
            return False
        obj = next(
            (o for o in self.objects.values() if o.captureable and not o.destroyed and _tile_of(o.x, o.y) == tile),
            None,
        )
        if obj is None:
            return False
        if not self.move_mech(mech_id, obj.x, obj.y):
            return False
        self._capture_pending.append((mech_id, obj.index))
        return True

    def sensor_strike(self, world: tuple[float, float]) -> None:
        """H3 传感器打击（missiongui.cpp:269 sendSensorStrike 同构近似）：区域
        侦测脉冲 8s——期间区域内敌方单位在渲染层显形（blip）。"""
        self.sensor_strikes.append(SensorStrike(x=world[0], y=world[1]))
        return None

    def get_fixed(self, mech_id: str, tile: tuple[int, int]) -> bool:
        """H4 维修（tacordr.h TACTICAL_ORDER_GETFIXED + warrior.cpp orderGetFixed
        直源：目标 = 维修建筑；机甲需 mechBay——载具维修 bay 挪后续波留痕）：
        单位移向 refit 建筑，驻留即逐 tick 恢复 hull。"""
        mech = self.mechs.get(mech_id)
        if not isinstance(mech, Mech) or not mech.alive:
            return False
        obj = next(
            (o for o in self.objects.values() if o.refit and not o.destroyed and _tile_of(o.x, o.y) == tile),
            None,
        )
        if obj is None:
            return False
        if not self.move_mech(mech_id, obj.x, obj.y):
            return False
        self._refit_pending[mech_id] = obj.index
        return True

    def recover_mech(self, mech_id: str, wreck_id: str) -> bool:
        """H4 打捞（tacordr.h TACTICAL_ORDER_RECOVER + warrior.cpp orderRecover
        直源：目标 = 击毁机甲残骸）：单位移向残骸，驻留即回收——残骸离场 +
        object_recovered 事件（rp 折算由主层按完好度入账）。"""
        mech = self.mechs.get(mech_id)
        wreck = self.mechs.get(wreck_id)
        if mech is None or wreck is None or not mech.alive or wreck.alive:
            return False
        if not self.move_mech(mech_id, wreck.x, wreck.y):
            return False
        self._recover_pending[mech_id] = wreck_id
        return True

    def fire_at(self, attacker_id: str, target_id: str, aim_location: MechLocation | None = None) -> bool:
        """直射开火：校验存活/火力姿态/强制关机/武器可用/冷却/射程/视线后判定命中。

        P1-B 视线复验（全路径击发咽喉）：视线被挡 → 不发射（无弹丸/无产热/不记技能/
        不写冷却——弹未出膛不消耗冷却，计时照常走）。命中部位在开火瞬间按权重随机
        判定并随弹丸携带；开火成功即产热。P2：弹丸构造按武器三分类（build_projectiles
        —— BALLISTIC 缺省路径输出与存量逐字节一致）。
        T-B D6 跳跃互斥：起跳/滞空/落地三态期拒绝开火（指令路由互斥——零弹丸/零产热/
        零冷却写入，拒绝惯例与 move_mech 跳跃期一致）。
        H2 部位瞄准（missiongui.cpp aimLeg/aimArm/aimHead 语义直源）：aim_location
        给定 → 命中部位在开火瞬间锁定为瞄准部位（覆盖随机判定——原版部位随弹丸携带
        同构；legs=双腿组取单侧 LL、arms=双臂组取单侧 RA，单弹丸部位近似留痕）。
        """
        attacker = self.mechs.get(attacker_id)
        target = self.mechs.get(target_id)
        if attacker is None or target is None:
            return False
        if not attacker.alive or not target.alive:
            return False
        if attacker.fire_mode is FireMode.HOLD:
            return False
        if attacker.heat.shutdown_active or attacker.powered_down:
            return False
        if isinstance(attacker, Mech) and attacker.jump_phase is not JumpPhase.NONE:
            return False  # T-B D6：跳跃三态期禁开火（零副作用）
        if not attacker.weapon_operational:
            return False
        distance = math.hypot(target.x - attacker.x, target.y - attacker.y)
        # W2 装配编辑器多武器化（设计 §5.2）：首个 ready 且射程覆盖且挂载部位存活的武器。
        # 单武器存量恒等退化：weapons == (weapon,) → 选择器恒返回同一实例，行为逐字节一致。
        weapon = next(
            (
                w
                for w in attacker.weapons
                if w.ready and w.range_px >= distance and not attacker.is_location_destroyed(w.mounted_location)
            ),
            None,
        )
        if weapon is None:
            return False
        if not self._has_line_of_sight(attacker, target):
            return False
        # 2.22 森林遮挡：target 所在 tile 在森林集 → 命中率 ×0.8（LOS/移动不变）；
        # forest_tiles 空/None → 恒 1.0（×1.0 浮点恒等，存量路径逐字节不变）。
        cover = FOREST_COVER_MULTIPLIER if (self.forest_tiles and target.tile in self.forest_tiles) else 1.0
        result = resolve_shot(attacker, target, self._rng, cover_multiplier=cover)
        # M4 技能成长：开火即记账（uses 必增，命中加记 successes）。
        if attacker.pilot is not None:
            attacker.pilot.record_shot(result.hit)
        # W2：主武器指针切换——resolve_shot/build_projectiles/CD/热量均读 attacker.weapon，
        # 切换后多武器各实例独立 CD（FR-5.3 / 2.1 残留核销）。
        attacker.weapon = weapon
        # P2 武器三分类：BALLISTIC/ENERGY 单发，MISSILE 三发齐射（service 不感知剖面）。
        # H2 部位瞄准：aim_location 给定 → 全部弹丸部位锁定为瞄准部位（覆盖随机判定）。
        aimed = build_projectiles(attacker, target, result, self._rng, self.projectile_speed_px_s)
        if aim_location is not None:
            for projectile in aimed:
                projectile.location = aim_location
        self.projectiles.extend(aimed)
        attacker.weapon.cd_remaining = attacker.weapon.cooldown_s
        attacker.heat.add_heat(attacker.weapon.heat_per_shot)
        # W7 D5：fire 事件（弹丸入列后单点发出，起点/武器随载荷）。
        # A2：载荷加 wtype（FXDirector 枪口焰/拖尾分色消费——Effects.csv 列语义）；
        # 枪口位 = 机体中心沿射击方向前移 16px（官方 weapon hardpoint 语义，
        # 避免枪口焰遮蔽本机像素）。
        if self.combat_hook is not None:
            dx = target.x - attacker.x
            dy = target.y - attacker.y
            dist = math.hypot(dx, dy) or 1.0
            self.combat_hook(
                "fire",
                {
                    "attacker_id": attacker.id,
                    "weapon_name": weapon.name,
                    "wtype": weapon.wtype.value,
                    "x": attacker.x,
                    "y": attacker.y,
                    "muzzle_x": attacker.x + dx / dist * 16.0,
                    "muzzle_y": attacker.y + dy / dist * 16.0,
                    "target_id": target.id,
                },
            )
        return True

    def nearest_enemy(self, mech: Unit) -> Unit | None:
        """返回最近的存活敌方单位（不限射程，射程校验在 fire_at 内）。"""
        best: Unit | None = None
        best_dist = float("inf")
        for other in self.mechs.values():
            if other.faction is mech.faction or not other.alive:
                continue
            dist = math.hypot(other.x - mech.x, other.y - mech.y)
            if dist < best_dist:
                best, best_dist = other, dist
        return best

    def tick(self, dt: float) -> None:
        """推进一帧：单位移动（含让路协商）、自动交战锁定、弹道飞行、到达结算伤害、脚本触发器评估。

        2.18：本帧弹坑去重集先清零；破坏重算回调在弹道结算后（tick 尾）统一 flush
        ——crater 数据即改（occupancy/LOS 实时一致），渲染重烘焙每帧至多一次。
        """
        self._cratered_tiles_this_tick.clear()
        self.prev_mech_positions = {uid: (unit.x, unit.y) for uid, unit in self.mechs.items()}  # W13 插值快照
        snapshot = self._occupancy_snapshot(dt)
        pre_tiles = {uid: unit.tile for uid, unit in self.mechs.items()}
        for mech in self.mechs.values():
            self._advance_with_yield(mech, dt, snapshot)
        self._gate_block_correction(pre_tiles)  # G1：关闭门 tile 阻挡（末位校正回退）
        self._auto_engage()
        self._update_attack_headings()  # P4：锁定目标后朝向目标（移动方向优先，见下）
        still_flying: list[Projectile] = []
        for projectile in self.projectiles:
            if projectile.advance(dt):
                self._resolve_impact(projectile)
            else:
                still_flying.append(projectile)
        self.projectiles = still_flying
        self._tick_mission_systems(dt)  # G1：炮击落弹/触雷/门/无线电
        self._tick_withdraw_capture(dt)  # H3：撤离抵达离场 + 占领驻留判定 + 脉冲计时
        self._tick_logistics(dt)  # H4：维修驻留恢复 + 打捞驻留入账
        if self._terrain_dirty:
            self._terrain_dirty = False
            if self.terrain_changed_hook is not None:
                self.terrain_changed_hook(self.elevation)
        if self.tick_hook is not None:
            self.tick_hook(self)

    def _gate_block_correction(self, pre_tiles: dict[str, tuple[int, int]]) -> None:
        """G1 门阻挡（gate.cpp 语义）：进入关闭门占 tile → 回退本帧前位置。

        末位校正口径（不动 Mech._advance_move 内核——tester S2 条件项）：自然
        让路/弹坑逻辑不受影响；开启门 tile = 可通行（OpenRadius 接近即开）。"""
        blocked = self.systems.blocked_tiles()
        if not blocked:
            return
        for unit in self.mechs.values():
            if not unit.alive or unit.tile not in blocked:
                continue
            pre = pre_tiles.get(unit.id)
            if pre is None or pre in blocked:
                continue  # 出生即门内（脚本布点）不校正
            unit.x = pre[0] * 32.0 + 16.0
            unit.y = pre[1] * 32.0 + 16.0

    def _tick_withdraw_capture(self, dt: float) -> None:
        """H3 tick 尾扫描：撤离抵达离场 + 占领驻留判定（captured 置位 + 事件）+
        传感器脉冲计时。"""
        for strike in self.sensor_strikes:
            strike.remaining_s = max(0.0, strike.remaining_s - dt)
        self.sensor_strikes = [s for s in self.sensor_strikes if s.remaining_s > 0.0]
        remaining: list[tuple[str, int]] = []
        for mech_id, obj_index in self._capture_pending:
            mech = self.mechs.get(mech_id)
            obj = self.objects.get(obj_index)
            if mech is None or obj is None or not mech.alive:
                continue
            if _tile_of(mech.x, mech.y) == _tile_of(obj.x, obj.y):
                obj.captured = True
                self._combat_event(
                    "object_captured",
                    {"object_index": obj_index, "unit_id": mech_id, "x": obj.x, "y": obj.y},
                )
            else:
                remaining.append((mech_id, obj_index))
        self._capture_pending = remaining
        for uid in [uid for uid, m in self.mechs.items() if getattr(m, "withdrawing", False)]:
            mech = self.mechs[uid]
            tx, ty = mech.tile
            if (tx in (0, MAP_TILES - 1) or ty in (0, MAP_TILES - 1)) and mech.move_target is None:
                self.withdrawn_units[uid] = self.mechs.pop(uid)  # 离场（数据保留不结算）

    def _tick_logistics(self, dt: float) -> None:
        """H4 tick 尾编排：维修驻留逐 tick 恢复（修满收口）+ 打捞驻留回收
        （残骸离场 + object_recovered 事件——rp 折算主层消费）。"""
        for mech_id, obj_index in list(self._refit_pending.items()):
            mech = self.mechs.get(mech_id)
            obj = self.objects.get(obj_index)
            if not isinstance(mech, Mech) or obj is None or not mech.alive or obj.destroyed:
                self._refit_pending.pop(mech_id, None)
                continue
            if _tile_of(mech.x, mech.y) != _tile_of(obj.x, obj.y):
                continue  # 在途（抵达后开始恢复）
            if mech.hull >= mech.max_hull - 1e-6:
                self._refit_pending.pop(mech_id, None)  # 修满收口
                continue
            mech.chassis.repair_hull(REPAIR_HULL_PER_S * dt)
        for mech_id, wreck_id in list(self._recover_pending.items()):
            mech = self.mechs.get(mech_id)
            wreck = self.mechs.get(wreck_id)
            if mech is None or wreck is None or not mech.alive:
                self._recover_pending.pop(mech_id, None)
                continue
            if _tile_of(mech.x, mech.y) != _tile_of(wreck.x, wreck.y):
                continue  # 在途（抵达后回收）
            self.mechs.pop(wreck_id)  # 残骸离场（回收拿走）
            self._recover_pending.pop(mech_id)
            self._combat_event(
                "object_recovered",
                {
                    "unit_id": mech_id,
                    "wreck_id": wreck_id,
                    "hull_ratio": wreck.hull_ratio,
                    "x": wreck.x,
                    "y": wreck.y,
                },
            )

    def _tick_mission_systems(self, dt: float) -> None:
        """G1 编排（tick 尾）：systems.tick_systems（炮击/触雷/门）→ 击杀扫描
        （Fall + deathscream）→ 重创报告 → 无线电事件经 combat_hook 分发。"""
        systems = self.systems
        systems.tick_systems(dt, list(self.mechs.values()), self._combat_event)
        # 击杀扫描（任何来源致死——弹道/炮击/触雷同口径；_death_reported 去重
        # 单发；Fall 已武装/已收口不重播）。destroy 仍由弹道结算单点发出。
        for uid, unit in self.mechs.items():
            if unit.alive or uid in self._death_reported:
                continue
            self._death_reported.add(uid)
            if isinstance(unit, Mech) and not unit.falling and unit.fall_elapsed_s < FALL_DURATION_S:
                unit.begin_fall()
            if not getattr(unit, "ejected", False):  # H3：弹射驾驶员存活——免 deathscream
                systems.call_radio("deathscream", uid)
        # 重创报告（一次每单位——同构近似阈值 CRIPPLED_HULL_RATIO）
        for uid, unit in self.mechs.items():
            if unit.alive and uid not in self._crippled_reported and unit.hull_ratio < CRIPPLED_HULL_RATIO:
                self._crippled_reported.add(uid)
                systems.call_radio("mechcrippled", uid)
        for event in systems.drain_radio():
            self._combat_event("radio", event)
        for tier in systems.drain_thunder():  # A5：雷声分级（weather.cpp:294-309 四档直源）
            self._combat_event("thunder", {"tier": tier})

    def _combat_event(self, kind: str, payload: dict) -> None:
        """combat_hook 咽喉（G1 新增 kind：radio；既有 fire/impact/destroy 直通）。"""
        if self.combat_hook is not None:
            self.combat_hook(kind, payload)

    def _update_attack_headings(self) -> None:
        """P4 攻击朝向 + 2.30 载具/炮塔朝向：锁定目标且无移动意图的存活单位转向目标
        （MC2 原版转向开火）。

        优先级：移动方向 > 攻击目标（移动朝向已由实体 tick 本帧更新，此处仅补静止
        待击状态）；让路冻结帧 move_target 在推进后已还原 → 本方法跳过，朝向保持
        最后移动方向。桶数口径：机甲 16 桶（HEADING_STEPS）；载具车体 8 桶
        （VEHICLE_HEADING_STEPS，heading_bucket//2 折算）+ 炮塔条 16 桶独立字段；
        炮塔车体固定（heading 不消费）。"""
        for unit in self.mechs.values():
            if not unit.alive or unit.move_target is not None or unit.attack_target_id is None:
                continue
            target = self.mechs.get(unit.attack_target_id)
            if target is None or not target.alive:
                continue
            bucket = heading_bucket(target.x - unit.x, target.y - unit.y)
            if isinstance(unit, Mech):
                unit.heading = bucket
            elif isinstance(unit, Turret):
                unit.turret_heading = bucket  # 炮塔条独立于固定车体（2.30）
            elif isinstance(unit, Vehicle):
                unit.heading = bucket // (HEADING_STEPS // VEHICLE_HEADING_STEPS)
                unit.turret_heading = bucket

    def _advance_with_yield(self, mech: Unit, dt: float, snapshot: _OccupancySnapshot) -> None:
        """单机推进（含让路）：被阻挡时本帧冻结移动（位置与目标保持，武器/散热照常）。

        让路计数（连续被阻帧数）生命周期：被阻 +1；进入新 tile / 到达目标 /
        停止指令或无移动意图 / 阵亡 → 清零（超时阀强制通行期间不清，直至进入新 tile）。
        """
        if not mech.alive or mech.move_target is None:
            self._yield_ticks.pop(mech.id, None)
            mech.tick(dt)
            return
        if self._movement_blocked(mech, snapshot):
            self._yield_ticks[mech.id] = self._yield_ticks.get(mech.id, 0) + 1
            target = mech.move_target
            mech.move_target = None  # 本帧仅推进武器冷却/散热，移动冻结（朝向语义：位置与目标均不变）
            mech.tick(dt)
            mech.move_target = target
            return
        pre_tile = mech.tile
        # P1-A：上坡帧步长按高程差加成（flat 恒 1.0，与 Mech.tick 默认语义一致）。
        mech.tick(dt, move_speed_scale=self._climb_multiplier(mech, mech.move_target, dt))
        # 成功推进：进入新 tile 或到达目标 → 连续让路计数清零（tile 内移动保持计数，
        # 与 PyCC2「插值帧不触碰 yield_ticks」一致，保证超时阀跨 tile 边界仍生效）。
        if mech.move_target is None or mech.tile != pre_tile:
            self._yield_ticks.pop(mech.id, None)

    def _occupancy_snapshot(self, dt: float) -> _OccupancySnapshot:
        """每帧占位快照（O(n) 重建，无全局占位表）。

        - static_tiles：无移动意图的存活机甲所在 tile（硬阻挡源，阵亡不入表）；
          跳跃中机甲（T-B D6）：滞空期起跳格与落点格整段保留占用（防穿越）——
          快照每帧重建即 crater 同帧一致口径：起跳帧两格即刻占用，落地收口帧
          翻转为仅落点格（跳跃机甲回归 static 常规路径）；空中间 tile 不占
          （空中走廊不阻地面通行）。jump_mech 落点校验与此同源（落地结算校验）。
        - movers：有移动意图机甲的当前 tile / 本帧将进入 tile / 目标 tile（互换对冲判定用）。
        快照先于本帧任何移动构建（同 PyCC2）：同帧后行机甲以前行机甲的帧前位置判定。
        """
        static_tiles: dict[tuple[int, int], str] = {}
        movers: dict[str, _MoverFrame] = {}
        for mech in self.mechs.values():
            if not mech.alive:
                continue
            if isinstance(mech, Mech) and mech.jump_phase is not JumpPhase.NONE:
                static_tiles[mech.jump_start_tile] = mech.id
                static_tiles[mech.jump_target_tile] = mech.id
                continue
            target = mech.move_target
            if target is None:
                static_tiles[mech.tile] = mech.id
                continue
            movers[mech.id] = _MoverFrame(
                current_tile=mech.tile,
                next_tile=self._frame_next_tile(mech, target, dt),
                target_tile=_tile_of(*target),
            )
        return _OccupancySnapshot(static_tiles=static_tiles, movers=movers)

    def _frame_next_tile(self, mech: Unit, target: tuple[float, float], dt: float) -> tuple[int, int]:
        """预测本帧推进后所在 tile（不落位）：与实体推进同式并含 P1-A 高程
        加成（改动移动物理必须同步此处，否则让路判定相位漂移）。"""
        return _tile_of(*_predicted_move_pos(mech, target, self._climb_multiplier(mech, target, dt), dt))

    def _movement_blocked(self, mech: Unit, snapshot: _OccupancySnapshot) -> bool:
        """让路判定（直线插值版）：仅在本帧将进入新 tile 的瞬间产生硬阻挡。

        - 超时逃生阀：连续让路 > YIELD_TIMEOUT_TICKS → 强制通行（防死锁，对应 MC2
          "yielded for a while"）；
        - 本帧将进入的 tile 被静态存活机甲占据 → yield；
        - 互换对冲：互以对方当前 tile 为目标 tile → 双方 yield；
        - 两个移动机甲非互换 → 不互阻（穿越语义，与 PyCC2 MC2-05 一致）。
        """
        if self._yield_ticks.get(mech.id, 0) > YIELD_TIMEOUT_TICKS:
            return False
        frame = snapshot.movers[mech.id]
        if frame.next_tile != frame.current_tile:
            occupant = snapshot.static_tiles.get(frame.next_tile)
            if occupant is not None and occupant != mech.id:
                return True
        for other_id, other in snapshot.movers.items():
            if other_id == mech.id:
                continue
            if frame.target_tile == other.current_tile and other.target_tile == frame.current_tile:
                return True
        return False

    def _auto_engage(self) -> None:
        """自动交战（M7）：FREE 机甲对射程内且视线通视的最近敌机甲自动锁定并开火。

        - 显式目标（attack_target_id 仍有效）优先：SELF 只在无有效目标时接管，
          不覆盖玩家/指挥官已指定的目标；
        - 目标死亡/出射程 → 清除锁定，随后 tick 自动重锁（P1-B：锁定候选按 LOS
          过滤——视线被挡的敌机甲不锁定；已锁定目标被挡不清锁，仅暂停击发）；
        - HOLD（火力纪律语义）不自动锁定；
        - 仅在武器就绪/可用且非强制关机且视线通视时下发 SELF 源 ATTACK_OBJECT
          （经 dispatcher 与玩家/指挥官同路径），冷却/关机/被挡期间不下发以免
          指令日志刷屏。
        """
        if self.dispatcher is None:
            return
        for mech in self.mechs.values():
            if not mech.alive or mech.fire_mode is not FireMode.FREE:
                continue
            target = self._engagement_target(mech)
            if target is None:
                continue
            if (
                any(w.ready and not mech.is_location_destroyed(w.mounted_location) for w in mech.weapons)
                and not mech.heat.shutdown_active
                and self._has_line_of_sight(mech, target)
            ):
                self.dispatcher.dispatch(
                    TacticalOrder(
                        order_type=OrderType.ATTACK_OBJECT,
                        unit_ids=(mech.id,),
                        origin=OrderOrigin.SELF,
                        target_tile=None,
                        target_unit_id=target.id,
                    ),
                    self,
                )

    def _engagement_target(self, mech: Unit) -> Unit | None:
        """当前交战目标：锁定仍有效则保持；失效（死亡/出射程/不存在）则清锁并重锁最近射程内敌。"""
        locked = self.mechs.get(mech.attack_target_id) if mech.attack_target_id is not None else None
        if locked is not None and locked.alive and self._in_weapon_range(mech, locked):
            return locked
        mech.attack_target_id = None  # 目标失效 → 清除锁定（下个评估周期自动重锁）
        return self._nearest_enemy_in_range(mech)

    def _nearest_enemy_in_range(self, mech: Unit) -> Unit | None:
        """射程内且视线通视的最近存活敌方单位（无则 None）；与 nearest_enemy 的区别
        在于按武器射程 + P1-B 视线过滤（被挡敌不作锁定候选；nearest_enemy 供
        AI 接近语义使用，不过滤 LOS）。"""
        best: Unit | None = None
        best_dist = float("inf")
        for other in self.mechs.values():
            if other.faction is mech.faction or not other.alive:
                continue
            dist = math.hypot(other.x - mech.x, other.y - mech.y)
            if dist <= mech.weapon.range_px and dist < best_dist and self._has_line_of_sight(mech, other):
                best, best_dist = other, dist
        return best

    @staticmethod
    def _in_weapon_range(attacker: Unit, target: Unit) -> bool:
        """射程判定复用 fire_at 同款口径（欧氏距离 ≤ 武器射程）。"""
        return math.hypot(target.x - attacker.x, target.y - attacker.y) <= attacker.weapon.range_px

    def _has_line_of_sight(self, attacker: Unit, target: Unit) -> bool:
        """P1-B 视线判定（fire_at/锁定候选/自动交战下发共用口径）：两端 tile 经
        ElevationGrid.has_line_of_sight 判挡，flat 快路径恒通（存量零改动）。"""
        return self.elevation.has_line_of_sight(attacker.tile, target.tile)

    def _resolve_impact(self, projectile: Projectile) -> None:
        target = self.mechs.get(projectile.target_id)
        will_hit = target is not None and target.alive and projectile.will_hit
        killed = False
        if target is not None and will_hit:
            killed = target.apply_damage(projectile.location, projectile.damage)
            if isinstance(target, Mech):
                # F-D：受击四象限反馈（W5 分级：MODERATE 才播踉跄姿态）；击倒改官方
                # 掷骰直源（mech.cpp:3531 roll>=skill 失败 → 4820 fall）：battle 层用
                # ShotRng 确定性掷骰（RandomNumber(100) 同刻度 0-99）。触发主干 =
                # 单发 HEAVY（mover.cpp:349 ≥20）；官方组件受击修正表（gyro/腿/髋
                # +30/+100/+10，mech.cpp:3488-3512）依赖组件毁坏态——PyMC2 无组件
                # inventory，简化留痕（无修正项）。
                origin_attacker = self.mechs.get(projectile.attacker_id)
                origin = (
                    (origin_attacker.x, origin_attacker.y)
                    if origin_attacker is not None
                    else (projectile.impact_x, projectile.impact_y)
                )
                target.register_hit(origin, projectile.damage)
                if target.alive and projectile.damage >= HIT_LEVEL_HEAVY and self._piloting_check(target):
                    target.begin_knockdown()
            # M4 技能成长：击杀归属开火方驾驶员（kills 只增不减）。
            if killed:
                attacker = self.mechs.get(projectile.attacker_id)
                if attacker is not None and attacker.pilot is not None:
                    attacker.pilot.record_kill()
                if isinstance(target, Mech):
                    target.begin_fall()  # 2.20：击毁 → Fall 倒地状态机（渲染层开关消费）
        self._crater_on_impact(projectile)  # 2.18：爆炸伤害落点触发弹坑（MISSILE 基准）
        self._resolve_object_impact(projectile)  # T5-10：落点波及静态对象（摧毁态触发）
        # W7 D5：impact 事件命中与否均发（表现层爆炸/尘土分流）；击毁追加 destroy。
        if self.combat_hook is not None:
            self.combat_hook(
                "impact",
                {
                    "will_hit": will_hit,
                    "impact_x": projectile.impact_x,
                    "impact_y": projectile.impact_y,
                    "damage": projectile.damage,
                    "location": projectile.location,
                    "wtype": projectile.wtype.value,  # V4：FXDirector 直源 hit 特效名映射
                    "weapon": str(getattr(getattr(self.get(projectile.attacker_id), "weapon", None), "name", "") or ""),
                },
            )
            if killed and target is not None:
                self.combat_hook("destroy", {"target_id": target.id, "x": target.x, "y": target.y})

    def _piloting_check(self, mech: Mech) -> bool:
        """W5 官方驾驶检定直源（mech.cpp:3482/3531）：roll(0-99) >= piloting skill
        → 失败（True = 检定失败应击倒）。skill = pilot rank 五档官方百分刻度映射
        （fit 实证 50/100 锚点 + gamesys.fit SkillMin=30），无 pilot → 普通档 50。
        官方修正表（gyro/腿/髋 +30/+100/+10）依赖组件毁坏态，PyMC2 无组件
        inventory 不实现（W5 波记录留痕）。随机走 ShotRng（存档快照连续口径）。"""
        if mech.pilot is not None:
            skill = PILOTING_SKILL_BY_RANK[mech.pilot.rank_of(PilotSkill.PILOTING)]
        else:
            skill = DEFAULT_PILOTING_SKILL
        roll = min(99, int(self._rng.random() * 100.0))
        return roll >= skill

    def _resolve_object_impact(self, projectile: Projectile) -> None:
        """T5-10 弹丸落点波及静态对象（官方 Building::setDamage 语义直源）。

        will_hit 与否均结算（散布落点炸树/建筑 = MC2 炮火波及观感）；域内对象
        hp 递减，≤0 → destroyed（渲染层 destroyed 签名重建分派 dmg mesh）+
        combat_hook("object_destroyed")。单弹丸单对象（枚举序首个命中域内者）。"""
        if not self.objects:
            return
        for obj in self.objects.values():
            if obj.destroyed:
                continue
            if abs(projectile.impact_x - obj.x) > obj.radius_px or abs(projectile.impact_y - obj.y) > obj.radius_px:
                continue
            obj.hp -= projectile.damage
            if obj.hp <= 0:
                obj.destroyed = True
                if self.combat_hook is not None:
                    self.combat_hook(
                        "object_destroyed",
                        {"index": obj.index, "x": obj.x, "y": obj.y, "appearance": obj.appearance},
                    )
            break

    def _crater_on_impact(self, projectile: Projectile) -> None:
        """2.18 爆炸弹坑（LRM/爆炸伤害落点基准 = MISSILE 弹种）：落点 tile 每帧至多
        -1 级（齐射多发同 tile 去重）；仅可变高程网格（MutableElevationGrid）生效，
        缺省只读网格零改动。crater 数据即改，重算回调在 tick 尾统一 flush。"""
        if projectile.wtype is not WeaponType.MISSILE:
            return
        grid = self.elevation
        if not isinstance(grid, MutableElevationGrid):
            return
        tile = _tile_of(projectile.impact_x, projectile.impact_y)
        if tile in self._cratered_tiles_this_tick:
            return
        self._cratered_tiles_this_tick.add(tile)
        if grid.crater(tile) > 0:
            self._terrain_dirty = True


def create_m1_battle(*, rng: ShotRng | None = None) -> BattleService:
    """构建 M1 垂直切片初始战局：己方 px-01 与敌方 ex-01 沿道路对峙。"""
    service = BattleService(rng=rng)
    px, py = _tile_center(*PLAYER_SPAWN_TILE)
    ex, ey = _tile_center(*ENEMY_SPAWN_TILE)
    service.add_mech(Mech("px-01", Faction.PLAYER, px, py, weapon=Weapon("ppc", PLAYER_WEAPON_DAMAGE, 420.0, 2.0)))
    service.add_mech(Mech("ex-01", Faction.ENEMY, ex, ey, weapon=Weapon("mlaser", ENEMY_WEAPON_DAMAGE, 360.0, 2.5)))
    return service


def create_m2_battle(*, rng: ShotRng | None = None) -> BattleService:
    """构建 M2 指令层初始战局：双己方机甲（框选/多单位指令验收）+ 敌方机甲。"""
    service = BattleService(rng=rng)
    px1, py1 = _tile_center(*PLAYER_SPAWN_TILE)
    px2, py2 = _tile_center(8, 10)
    ex, ey = _tile_center(*ENEMY_SPAWN_TILE)
    service.add_mech(Mech("px-01", Faction.PLAYER, px1, py1, weapon=Weapon("ppc", PLAYER_WEAPON_DAMAGE, 420.0, 2.0)))
    service.add_mech(Mech("px-02", Faction.PLAYER, px2, py2, weapon=Weapon("mlaser", 15, 380.0, 1.5)))
    service.add_mech(Mech("ex-01", Faction.ENEMY, ex, ey, weapon=Weapon("mlaser", ENEMY_WEAPON_DAMAGE, 360.0, 2.5)))
    return service


def create_m3_battle(*, rng: ShotRng | None = None) -> BattleService:
    """构建 M3 机甲实体战局：中型底盘（部位装甲/结构），武器挂载手臂。"""
    service = BattleService(rng=rng)
    px, py = _tile_center(*PLAYER_SPAWN_TILE)
    ex, ey = _tile_center(*ENEMY_SPAWN_TILE)
    service.add_mech(
        Mech(
            "px-01",
            Faction.PLAYER,
            px,
            py,
            chassis=make_medium_chassis(),
            weapon=Weapon("ppc", PLAYER_WEAPON_DAMAGE, 420.0, 2.0, mounted_location=MechLocation.RA),
        )
    )
    service.add_mech(
        Mech(
            "ex-01",
            Faction.ENEMY,
            ex,
            ey,
            chassis=make_medium_chassis(),
            weapon=Weapon("mlaser", ENEMY_WEAPON_DAMAGE, 360.0, 2.5, mounted_location=MechLocation.RA),
        )
    )
    return service


def create_m4_battle(*, rng: ShotRng | None = None) -> BattleService:
    """构建 M4 AI 战局：玩家单机（固定靶位）+ 敌方双机甲（AI 指挥官部下），全员驾驶员。"""
    service = BattleService(rng=rng)
    px, py = _tile_center(*PLAYER_SPAWN_TILE)
    e1x, e1y = _tile_center(*ENEMY_SPAWN_TILE)
    e2x, e2y = _tile_center(20, 13)
    service.add_mech(
        Mech(
            "px-01",
            Faction.PLAYER,
            px,
            py,
            weapon=Weapon("ppc", PLAYER_WEAPON_DAMAGE, 420.0, 2.0),
            pilot=Pilot("player-gunner"),
        )
    )
    service.add_mech(
        Mech(
            "ex-01",
            Faction.ENEMY,
            e1x,
            e1y,
            weapon=Weapon("mlaser", ENEMY_WEAPON_DAMAGE, 360.0, 2.5),
            pilot=Pilot("enemy-veteran"),
        )
    )
    service.add_mech(
        Mech(
            "ex-02",
            Faction.ENEMY,
            e2x,
            e2y,
            weapon=Weapon("mlaser", ENEMY_WEAPON_DAMAGE, 360.0, 2.5),
            pilot=Pilot("enemy-rookie"),
        )
    )
    return service
