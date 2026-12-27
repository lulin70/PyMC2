"""Mech 实体：最小战术单元（M1 移动/开火 + M3 底盘/热量）。

坐标约定：
- position 为世界像素坐标（浮点），地图 40x40 tile、每 tile 32px。
- tile 由像素坐标换算得出，不单独存储。

M3 起机甲由 MechChassis 承载八部位装甲/内部结构：
- hull 为派生视图（底盘装甲+结构总余量，四舍五入到 6 位小数消浮点尾差），
  字段语义不变（聚合血量），保持 M1/M2 测试兼容。
- alive 由摧毁规则派生：CT/HEAD 摧毁 → 机甲全毁。
- 热量经 HeatSystem 累积/散热（开火产热、阈值精度惩罚与强制关机）。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from pymc2.domain.entities.mech_chassis import MechChassis, MechLocation
from pymc2.domain.entities.pilot import Pilot
from pymc2.domain.systems.heat import HeatSystem

TILE_SIZE_PX = 32
MAP_TILES = 40
MAP_SIZE_PX = MAP_TILES * TILE_SIZE_PX
# R10-③ 官方速度直源（用户反馈「速度偏快」）：单位表 MaxRunSpeed=23 m/s（mech_talon
# /bushwacker/madcat.csv 同值）× MC2 tile=10m → 跑速 73.6 px/s；走/跑 = 2/3 比 →
# 走 49 px/s × RUN_SPEED_FACTOR 1.5 ≈ 73.5。旧 96 px/s（30 m/s）超官方全部机甲上限。
MOVE_SPEED_PX_S = 49.0

# W9 2.21 朝向桶数（0=北/−y 顺时针每 22.5°；与 infrastructure/mesh_render.HEADING_STEPS
# 同口径——16 桶朝向 ↔ 16 张预渲染帧，跨层引用经测试锁定而非 import）。
HEADING_STEPS = 16


def heading_bucket(dx: float, dy: float) -> int:
    """世界位移向量 → 朝向桶（0=北/−y 顺时针 22.5°/步；零向量恒 0）。

    deg = degrees(atan2(dx, −dy))（北 0、东 90）；floor((deg+11.25)/22.5) 归 16 桶。"""
    if dx == 0.0 and dy == 0.0:
        return 0
    deg = math.degrees(math.atan2(dx, -dy))
    return int(math.floor((deg + 11.25) / 22.5)) % HEADING_STEPS


class Faction(Enum):
    """阵营：玩家 / 敌方。"""

    PLAYER = "player"
    ENEMY = "enemy"


class FireMode(Enum):
    """火力姿态（MC2 fire mode 简化版）：FREE 自由开火 / HOLD 保持火力。"""

    FREE = "free"
    HOLD = "hold"


class JumpPhase(Enum):
    """跳跃三态（2.29 JumpJet，MC2 原版按钮 ID=4 语义）：起跳 → 滞空 → 落地。

    NONE = 未在跳跃（缺省，存量路径零消费零改动）。"""

    NONE = "none"
    TAKEOFF = "takeoff"
    AIRBORNE = "airborne"
    LANDING = "landing"


# 2.29 JumpJet 参数（W9_DESIGN §1 M3）：位移 ≤4 tile；冷却 5s（S4 可调）；
# 起跳/落地相位各 0.05s（60fps 下 3 帧 ≥2 帧程序化动画口径）。
JUMP_MAX_TILES = 4.0
JUMP_COOLDOWN_S = 5.0
JUMP_TAKEOFF_S = 0.05
JUMP_LANDING_S = 0.05
JUMP_SPEED_TILES_S = 8.0  # 滞空水平速度（tile/s）：4 tile 满跳滞空 0.5s
JUMP_ARC_PX = 48.0  # 抛物线视觉高度峰值（渲染层叠加偏移消费）

# 2.20 Fall 倒地动画（W9_DESIGN §1 M5）：击毁 → 倒地 ≥1s（机体旋转 90° + 高度沉降，
# 渲染层消费；结束后切现有残骸+火焰链路——链路零改动）。实体只记状态机时序，
# 旋转/沉降的视觉合成在 renderer（mesh_render 帧与精灵两路径各自实现）。
FALL_DURATION_S = 1.0
FALL_ROTATION_DEG = 90.0
FALL_SINK_PX = 12.0

# F-D 击倒/起身（docs/DEBT_REMEDIATION_PLAN_20261217.md §2 F-D）+ W5 官方掷骰直源
# （mech.cpp:3482/3531 roll>=skill 失败 → mech.cpp:4820-4830 fall；mover.cpp:347
# hitLevel {10,20} 分级）：单发 HEAVY（≥20）→ battle 层掷骰（概率制，替代旧 25 必倒）；
# MODERATE（≥10）才播受击踉跄姿态（mech.cpp:7519 hit gesture 分级）。击毁 Fall
# （2.20）语义不变——击倒仅作用于存活机体；跳跃滞空期不击倒（官方 MOVETYPE_AIR 同口径）。
# piloting skill 官方百分刻度（roll 0-99）：fit 实证普通=50/精英=100（Warriors/*.fit
# Piloting）、SkillMin=30（gamesys.fit:778）；五档映射 30/50/70/85/100——中间档为
# SkillMin-SkillMax 域内插值留痕（官方仅两锚点）。
HIT_LEVEL_MODERATE = 10.0  # mover.cpp:348 weak hit is damage of <10
HIT_LEVEL_HEAVY = 20.0  # mover.cpp:349 moderate hit is damage <20, else heavy
PILOTING_SKILL_BY_RANK = (30.0, 50.0, 70.0, 85.0, 100.0)  # PilotRank 0-4 → 官方百分刻度
DEFAULT_PILOTING_SKILL = 50.0  # 官方 fit 普通驾驶员实证值（无 pilot 缺省档）
KNOCKDOWN_FALL_S = 0.5  # 翻倒段时长
KNOCKDOWN_DOWN_S = 1.0  # 倒地停留段
KNOCKDOWN_RISE_S = 0.5  # 起身段（Getup 窗口）
HIT_PULSE_S = 0.3  # 受击脉冲时长（方向性抖动反馈）


class WeaponType(Enum):
    """武器三分类（P2，MC2 武器体系简化）：弹速/伤害剖面差异见 ballistic 模块常量表。

    BALLISTIC 直射快弹（部位权重判定）；ENERGY 恒 CT 直击（无视部位加成）；
    MISSILE 三发小伤齐射 + 末端加速。缺省 BALLISTIC = 存量武器语义不变。
    """

    BALLISTIC = "ballistic"
    ENERGY = "energy"
    MISSILE = "missile"


@dataclass
class Weapon:
    """直射武器：伤害固定，命中判定在 ballistic 系统完成。

    mounted_location 为挂载部位（躯干/手臂）：部位摧毁则该武器失效。
    heat_per_shot 为每次开火产热（M3 热量系统）。
    wtype 为武器三分类（P2）：缺省 BALLISTIC 保持存量语义。
    """

    name: str
    damage: int
    range_px: float
    cooldown_s: float
    cd_remaining: float = 0.0
    mounted_location: MechLocation = MechLocation.CT
    heat_per_shot: float = 5.0
    wtype: WeaponType = WeaponType.BALLISTIC

    def tick(self, dt: float) -> None:
        """推进冷却计时，不低于 0。"""
        if self.cd_remaining > 0.0:
            self.cd_remaining = max(0.0, self.cd_remaining - dt)

    @property
    def ready(self) -> bool:
        """冷却结束、可以开火。"""
        return self.cd_remaining <= 0.0


class Mech:
    """单台机甲：位置（像素 + tile）、底盘（部位装甲/结构/武器槽）、热量与指令。"""

    def __init__(
        self,
        mech_id: str,
        faction: Faction,
        x: float,
        y: float,
        *,
        hull: int = 100,
        weapon: Weapon | None = None,
        chassis: MechChassis | None = None,
        pilot: Pilot | None = None,
    ) -> None:
        self.id = mech_id
        self.faction = faction
        self.x = x
        self.y = y
        self.weapon = weapon if weapon is not None else Weapon("standard", 10, 400.0, 2.0)
        # 未注入底盘时按 hull 总余量缩放中型模板构建（M1/M2 兼容口径）。
        self.chassis = chassis if chassis is not None else MechChassis.from_total(hull)
        self.chassis.mount_weapon(self.weapon)
        self.max_hull = int(round(self.chassis.total_integrity))
        self.heat = HeatSystem()
        # 驾驶员可选（缺省无驾驶员 → 弹道技能系数中性 1.0，M1/M2 兼容）。
        self.pilot = pilot
        self.move_target: tuple[float, float] | None = None
        self.fire_mode = FireMode.FREE
        self.guarding = False
        self.attack_target_id: str | None = None
        # P4 朝向桶（0=北顺时针 22.5°/步）：移动方向/攻击目标方向决定，渲染层据此选帧。
        self.heading: int = 0
        # 2.20 Fall 倒地动画状态机（击毁置位，tick 推进 ≥FALL_DURATION_S 后收口；
        # 未击毁恒 False——存量路径零消费零改动。不入存档：读档即残骸终态）。
        self.falling: bool = False
        self.fall_elapsed_s: float = 0.0
        # F-D 击倒/起身状态机 + 受击脉冲（同构近似留痕——模块头常量区）。
        self.knock_state: str = "none"  # "none" | "falling" | "down" | "rising"
        self.knock_elapsed_s: float = 0.0
        self.hit_pulse_s: float = 0.0
        self.hit_dir: str = "back"  # "front"|"back"|"left"|"right"（弹道来向四象限）
        # H3 战术指令状态（tacordr.h TACTICAL_ORDER_POWERUP/DOWN/EJECT 语义直源；
        # 不入存档——读档即恢复行动态，留痕）。
        self.powered_down: bool = False  # 停机：移动/跳跃/开火全拒（shutdown 同款拒绝链）
        self.ejected: bool = False  # 弹射：驾驶员离机（击杀扫描免 deathscream；机体残骸）
        self.withdrawing: bool = False  # 撤离中：移向最近地图边缘（抵达离场）
        # 2.29 JumpJet 状态机（elapsed 驱动；NONE 时全部字段零消费，存量路径零改动）。
        self.jump_phase = JumpPhase.NONE
        self.jump_height_px = 0.0
        self.jump_cd_remaining = 0.0
        self._jump_start: tuple[float, float] = (0.0, 0.0)
        self._jump_target: tuple[float, float] = (0.0, 0.0)
        self._jump_elapsed = 0.0
        self._jump_total_s = 0.0
        self._jump_airborne_start_s = 0.0
        self._jump_airborne_end_s = 0.0

    @property
    def position(self) -> tuple[float, float]:
        """世界像素坐标。"""
        return (self.x, self.y)

    @property
    def tile(self) -> tuple[int, int]:
        """所在 tile 坐标（由像素换算）。"""
        return (int(self.x) // TILE_SIZE_PX, int(self.y) // TILE_SIZE_PX)

    @property
    def hull(self) -> float:
        """派生视图：底盘装甲+内部结构总余量（原聚合血量字段，语义不变）。"""
        return round(self.chassis.total_integrity, 6)

    @property
    def hull_ratio(self) -> float:
        """剩余装甲比例 0.0-1.0。"""
        return self.hull / self.max_hull

    @property
    def alive(self) -> bool:
        """摧毁规则派生：CT/HEAD 完好即存活（任一摧毁 → 机甲全毁）。"""
        return not (self.chassis.is_destroyed(MechLocation.CT) or self.chassis.is_destroyed(MechLocation.HEAD))

    @property
    def weapon_operational(self) -> bool:
        """武器可用：挂载部位未摧毁（LA/RA 摧毁 → 该臂武器失效）。"""
        return not self.chassis.is_destroyed(self.weapon.mounted_location)

    @property
    def weapons(self) -> tuple[Weapon, ...]:
        """全部挂载武器（chassis.slots 展平，W2 装配编辑器 §5.1）。

        单武器存量路径语义不变：slots 仅一槽时恒等于 (weapon,)。
        """
        return tuple(w for slot in self.chassis.slots.values() for w in slot)

    def is_location_destroyed(self, location: MechLocation) -> bool:
        """部位摧毁判定（Unit 协议：battle_service 多武器选择器使用）。"""
        return self.chassis.is_destroyed(location)

    # ------------------------------------------------------------------ Unit 协议增量（P2，纯加法）

    @property
    def mobility_penalty(self) -> float:
        """机动惩罚（Unit 协议）：LL/RL/侧躯损毁折算，委托底盘。"""
        return self.chassis.mobility_penalty

    @property
    def move_speed_px_s(self) -> float:
        """基础移速（Unit 协议）：机甲恒为模块常量（预测数学读协议字段，数值不变）。"""
        return MOVE_SPEED_PX_S

    @property
    def mobile(self) -> bool:
        """机甲可移动（Unit 协议）：move_mech 门槛恒放行（存量语义不变）。"""
        return True

    @property
    def sprite_kind(self) -> str:
        """精灵分派键（Unit 协议）：机甲沿用 id → CHASSIS_SPRITE_NAMES 存量链。"""
        return self.id

    def move_to(self, x: float, y: float) -> None:
        """下达移动指令（下个 tick 起以固定速度直线移动）。"""
        self.move_target = (x, y)

    @property
    def jump_ready(self) -> bool:
        """可起跳：不在跳跃中且冷却结束（存活/关机/移动互斥校验在 battle 层）。"""
        return self.jump_phase is JumpPhase.NONE and self.jump_cd_remaining <= 0.0

    @property
    def jump_start_tile(self) -> tuple[int, int]:
        """起跳 tile（T-B D6 滞空占用语义：battle 层占位快照整段保留起跳格）。"""
        return (int(self._jump_start[0]) // TILE_SIZE_PX, int(self._jump_start[1]) // TILE_SIZE_PX)

    @property
    def jump_target_tile(self) -> tuple[int, int]:
        """落点 tile（T-B D6：滞空期整段保留，落地结算校验同源坐标）。"""
        return (int(self._jump_target[0]) // TILE_SIZE_PX, int(self._jump_target[1]) // TILE_SIZE_PX)

    def begin_fall(self) -> None:
        """2.20 击毁倒地：destroy 咽喉单点调用（battle 层），启动 Fall 状态机。

        重复调用无害（elapsed 归零重放——同帧多发齐射去重口径与 crater 一致）。"""
        self.falling = True
        self.fall_elapsed_s = 0.0

    @property
    def fall_progress(self) -> float | None:
        """Fall 动画进度 0.0-1.0（渲染层消费）；未在倒地返回 None（存量路径零改动）。"""
        if not self.falling:
            return None
        return min(1.0, self.fall_elapsed_s / FALL_DURATION_S)

    def register_hit(self, hit_from: tuple[float, float], damage: float) -> None:
        """F-D 受击反馈：弹道来向四象限（官方 hitfront/back/left/right gesture 语义）
        + 脉冲计时（W5 分级直源 mech.cpp:7519——MODERATE（≥10）才播踉跄姿态，
        weak 击中仅掉血）。击倒不在此触发——battle 层官方掷骰后调 begin_knockdown
        （mech.cpp:3531 roll>=skill 失败 → fall）。击毁 Fall 不变。"""
        east = hit_from[0] - self.x
        north = -(hit_from[1] - self.y)  # 屏幕坐标 y 下向 → 北分量取负
        bearing = math.degrees(math.atan2(east, north))  # 0=北、90=东（heading 同系）
        rel = (bearing - self.heading * (360.0 / 16.0)) % 360.0
        if rel <= 45.0 or rel >= 315.0:
            self.hit_dir = "front"
        elif 135.0 <= rel <= 225.0:
            self.hit_dir = "back"
        elif rel < 135.0:
            self.hit_dir = "right"
        else:
            self.hit_dir = "left"
        if damage >= HIT_LEVEL_MODERATE:
            self.hit_pulse_s = HIT_PULSE_S

    def begin_knockdown(self) -> None:
        """W5 官方掷骰击倒入口（battle 层 roll≥skill 失败后调用——mech.cpp:4820-4830
        fall 直源）：存活且空闲（非击倒/跳跃期）→ 翻倒状态机启动。击毁走 Fall 不变。"""
        if (
            not self.alive
            or self.falling
            or self.knock_state != "none"
            or self.jump_phase is not JumpPhase.NONE
        ):
            return
        self.knock_state = "falling"
        self.knock_elapsed_s = 0.0

    @property
    def knockdown_progress(self) -> float | None:
        """F-D 击倒渲染进度：falling→0..1 翻倒、down→1.0、rising→1..0 起身；
        未击倒 None（渲染层零扰动口径同 fall_progress）。"""
        if self.knock_state == "none":
            return None
        if self.knock_state == "falling":
            return min(1.0, self.knock_elapsed_s / KNOCKDOWN_FALL_S)
        if self.knock_state == "down":
            return 1.0
        return max(0.0, 1.0 - self.knock_elapsed_s / KNOCKDOWN_RISE_S)

    @property
    def getup_active(self) -> bool:
        """F-D Getup 起身段标记（渲染层起身姿态语义）。"""
        return self.knock_state == "rising"

    def begin_jump(self, x: float, y: float) -> None:
        """起跳（battle 层落点校验通过后调用）：写入冷却，按距离定滞空时长。

        三态窗口：TAKEOFF（JUMP_TAKEOFF_S）→ AIRBORNE（距离/滞空速度）→ LANDING
        （JUMP_LANDING_S）；朝向即跳跃方向。"""
        self.jump_phase = JumpPhase.TAKEOFF
        self._jump_start = (self.x, self.y)
        self._jump_target = (x, y)
        self.heading = heading_bucket(x - self.x, y - self.y)
        airborne_s = math.hypot(x - self.x, y - self.y) / (JUMP_SPEED_TILES_S * TILE_SIZE_PX)
        self._jump_elapsed = 0.0
        self._jump_airborne_start_s = JUMP_TAKEOFF_S
        self._jump_airborne_end_s = JUMP_TAKEOFF_S + airborne_s
        self._jump_total_s = self._jump_airborne_end_s + JUMP_LANDING_S
        self.jump_height_px = 0.0
        self.jump_cd_remaining = JUMP_COOLDOWN_S

    def tick(self, dt: float, *, move_speed_scale: float = 1.0) -> None:
        """推进一帧：武器冷却 + 热量散热 + 跳跃推进或朝目标点移动；阵亡后静止。

        move_speed_scale 为移动步长加成（P1-A 上坡耗时，战斗层按高程差计算传入；
        默认 1.0，实体自身无高程依赖，存量调用语义不变）。
        2.29：跳跃期推进抛物线（不叠加常规移动——互斥语义）。
        2.20：倒地期只推进 Fall 时序（位置/朝向/冷却全冻结，≥1s 后收口）。
        """
        if not self.alive:
            if self.falling:
                self.fall_elapsed_s = min(FALL_DURATION_S, self.fall_elapsed_s + dt)
                if self.fall_elapsed_s >= FALL_DURATION_S:
                    self.falling = False  # 倒地收口 → 渲染层切残骸（链路零改动）
            return
        self.weapon.tick(dt)
        self.heat.tick_cooling(dt)
        if self.hit_pulse_s > 0.0:  # F-D：受击脉冲衰减（击倒期也照常衰减）
            self.hit_pulse_s = max(0.0, self.hit_pulse_s - dt)
        if self.knock_state != "none":
            # F-D：击倒/起身期冻结移动/开火（2.20 倒地 Fall 冻结同款），只推进时序。
            self.knock_elapsed_s += dt
            if self.knock_state == "falling" and self.knock_elapsed_s >= KNOCKDOWN_FALL_S:
                self.knock_state = "down"
                self.knock_elapsed_s = 0.0
            elif self.knock_state == "down" and self.knock_elapsed_s >= KNOCKDOWN_DOWN_S:
                self.knock_state = "rising"
                self.knock_elapsed_s = 0.0
            elif self.knock_state == "rising" and self.knock_elapsed_s >= KNOCKDOWN_RISE_S:
                self.knock_state = "none"  # Getup 收口 → 恢复行动
                self.knock_elapsed_s = 0.0
            return
        if self.jump_cd_remaining > 0.0:
            self.jump_cd_remaining = max(0.0, self.jump_cd_remaining - dt)
        if self.jump_phase is not JumpPhase.NONE:
            self._advance_jump(dt)
            return
        target = self.move_target
        if target is not None:
            self._advance_move(dt, target, move_speed_scale)

    def _advance_jump(self, dt: float) -> None:
        """跳跃一帧：elapsed 驱动三态推进（起/落各 JUMP_TAKEOFF/LANDING_S ≥2 帧
        @60fps），滞空段线性插值位移，高度全程 sin(π·t/T) 抛物线（两端落地归零）。"""
        self._jump_elapsed = min(self._jump_total_s, self._jump_elapsed + dt)
        elapsed = self._jump_elapsed
        if elapsed < self._jump_airborne_start_s:
            self.jump_phase = JumpPhase.TAKEOFF
        elif elapsed < self._jump_airborne_end_s:
            self.jump_phase = JumpPhase.AIRBORNE
        else:
            self.jump_phase = JumpPhase.LANDING
        if self.jump_phase is JumpPhase.AIRBORNE:
            span = self._jump_airborne_end_s - self._jump_airborne_start_s
            progress = (elapsed - self._jump_airborne_start_s) / span if span > 0 else 1.0
            start_x, start_y = self._jump_start
            target_x, target_y = self._jump_target
            self.x = start_x + (target_x - start_x) * progress
            self.y = start_y + (target_y - start_y) * progress
        self.jump_height_px = JUMP_ARC_PX * math.sin(math.pi * min(1.0, elapsed / self._jump_total_s))
        if elapsed >= self._jump_total_s:
            # 落地收口：吸附落点（防浮点尾差），三态归 NONE，高度归零。
            self.x, self.y = self._jump_target
            self.jump_phase = JumpPhase.NONE
            self.jump_height_px = 0.0

    def _advance_move(self, dt: float, target: tuple[float, float], speed_scale: float = 1.0) -> None:
        tx, ty = target
        dx = tx - self.x
        dy = ty - self.y
        dist = math.hypot(dx, dy)
        self.heading = heading_bucket(dx, dy)  # P4：移动方向决定朝向（含到达吸附帧）
        step = MOVE_SPEED_PX_S * (1.0 - self.chassis.mobility_penalty) * speed_scale * dt
        if dist <= step:
            self.x, self.y = tx, ty
            self.move_target = None
            return
        self.x += dx / dist * step
        self.y += dy / dist * step

    def take_damage(self, amount: float) -> bool:
        """遗留聚合伤害：等比摊到全机装甲/结构，总余量精确扣减。

        兼容口径：扣减量 = min(amount, 总余量)；仅当总余量归零时致死
        （部位级结算走 apply_damage，勿混用两套记账）。
        """
        total = self.chassis.total_integrity
        if total <= 0.0 or amount <= 0:
            return not self.alive
        self.chassis.scale_integrity(max(0.0, (total - amount) / total))
        return not self.alive

    def apply_damage(self, location: MechLocation, amount: float) -> bool:
        """部位伤害：弹着部位先扣装甲再透结构，溢出沿传导链下移；返回是否致死。"""
        self.chassis.apply_damage(location, amount)
        return not self.alive
