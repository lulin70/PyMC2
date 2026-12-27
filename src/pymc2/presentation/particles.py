"""W7 特效系统（FR-2 / 2.25）：预分配粒子池 + 四发射器，全程序化零资产。

结构（D6）：``ParticlePool`` 定容池（上限 512，平行数组式记录，满员丢弃新粒，
swap-remove 均摊 O(1)）+ ``FXDirector`` 四发射器——
- 拖尾：每个飞行弹丸每帧 1 粒（起点 = 弹丸当前位置，0.2s 渐隐）；
- 爆炸：impact 事件 24 粒径向迸发（重力下坠 0.6s 消散）；miss 仅 8 粒尘土；
- 烟雾：hull_ratio ≤ 0.5 存活机甲每 0.15s 一粒上飘灰烟（渲染侧自持，零事件）；
- 火焰：destroy 事件位置持续 2s 橙红火焰粒。

消费路径（契约表）：combat_hook 直连 ``on_event(kind, payload)``；每帧
``update(service, dt)`` 推进 + 自持发射；``draw(renderer)`` 在渲染尾段绘制——
世界→屏幕经 renderer.world_to_screen，尺寸按 scale_at 深度缩放对齐精灵口径，
绘制走预合成小 surface blit（D4 风险对策：40 单位交战帧预算 ≤33ms）。
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable
from typing import TYPE_CHECKING

import pygame

if TYPE_CHECKING:
    from pymc2.infrastructure.mc2_fx import FxLibrary, FxSpec
    from pymc2.presentation.renderer import Renderer
    from pymc2.services.battle_service import BattleService

PARTICLE_LIMIT = 512  # 池上限（D6 定量；满员丢弃新粒不抛异常）
TRAIL_LIFE_S = 0.2  # 拖尾粒寿命（FR-2.1 短寿命渐隐）
EXPLOSION_LIFE_S = 0.6  # 爆炸粒寿命（≥10 帧消散 @60fps）
EXPLOSION_COUNT = 24  # 命中爆炸粒数（FR-2.2 数量可调）
MISS_DUST_COUNT = 8  # 未命中尘土粒数（D6）
FADE_MARKER_LIFE_S = 0.2  # 2.13 弹着标记淡出时长（DOD alpha 255→0 / 200ms）
FADE_MARKER_SIZE_PX = 10.0  # 2.13 弹着标记直径（贴地圆形，大于尘土粒）
SMOKE_HULL_RATIO = 0.5  # 受击冒烟阈值（FR-2.3，与 MECH_DAMAGED_HULL_RATIO 同口径）
SMOKE_INTERVAL_S = 0.15  # 烟雾粒发射间隔（D6）
SMOKE_LIFE_S = 1.1  # 烟雾粒寿命（上飘渐散）
FIRE_LIFETIME_S = 2.0  # destroy 后残骸火焰持续时长（FR-2.3）
FIRE_INTERVAL_S = 0.05  # 火焰粒发射间隔
GRAVITY_PX_S2 = 260.0  # 爆炸粒下坠加速度（FR-2.2 重力可调）

# V4 mc2.fx 直源消费（考证：Data/Objects/Effects.csv weaponfx.cpp + mc2.fx 子特效实测）：
# 官方 hit 名映射（Effects.csv 首列 weaponId 分族——ENERGY=激光/PPC、BALLISTIC=AC/Gauss、
# MISSILE=SRM/LRM/Swarm）；miss 落点统一 Ground_Hit_Small。
HIT_EFFECT_BY_WTYPE: dict[str, str] = {
    "ENERGY": "Generic_Hit",
    "BALLISTIC": "AC_10_Hit",
    "MISSILE": "Swarm_LRM_Hit",
}
MISS_EFFECT_NAME = "Ground_Hit_Small"
# 直源参数标定：官方世界单位 → px。Sparks speed=150 × 0.6 = 90 px/s ≈ 现状爆炸初速
# （互证口径）；计数/寿命设上限防 512 池挤兑（Generic_Hit 子特效合计 max=87）。
FX_SPEED_SCALE_PX = 0.6
FX_SPEED_CAP_PX = 260.0
FX_BURST_COUNT_CAP = 48
FX_LIFE_CAP_S = 1.5
# A1 贴图粒子标定：Card halfHeight（官方单位）× 0.6 → 粒子直径 px（V4 同系数互证）；
# 缺 card 字段缺省 16px；钳 4-40 防异常 spec。
FX_SIZE_SCALE_PX = 0.6
FX_SIZE_DEFAULT_PX = 16.0
FX_SIZE_MIN_PX = 4.0
FX_SIZE_MAX_PX = 40.0
# W3 官方拖尾直源（mc2.fx 实证：ENERGY→PPC_Trail(Core/FX_PPC)、BALLISTIC→
# AC_10_Trail(core/FX00)、MISSILE→LRM_Trail(Flame/Smoke)——Tube/CardCloud 类
# 弹道拖尾子特效，替代程序化分色粒；贴图 + 尺寸/寿命子特效直源）。
TRAIL_EFFECT_BY_WTYPE: dict[str, str] = {
    "ENERGY": "PPC_Trail",
    "BALLISTIC": "AC_10_Trail",
    "MISSILE": "LRM_Trail",
}
FX_TRAIL_LIFE_CAP_S = 0.5  # 拖尾粒寿命上限（官方 Tube pLifeSpan 钳）
# A2 弹道飞行体拖尾/枪口焰分色（Effects.csv trail/flare 列语义——官方 RGB 在
# bolt .obj 内未解析，程序化色系口径留痕；wtype 值 → 颜色）。
TRAIL_COLOR_BY_WTYPE: dict[str, tuple[int, int, int]] = {
    "ENERGY": (90, 220, 255),  # 激光束青（与 renderer beam 同族）
    "BALLISTIC": (255, 210, 90),  # 炮弹黄（存量 trail 黄同族）
    "MISSILE": (200, 160, 120),  # 导弹灰橙烟
}
MUZZLE_FLARE_COUNT = 5  # fire 事件枪口焰粒数（Muzzle Flash Flare 程序化近似）
MUZZLE_FLARE_LIFE_S = 0.18
MUZZLE_FLARE_SPEED_PX_S = 55.0
MUZZLE_FLARE_SIZE_PX = 4.0

# 粒子种类基色（程序化合成，无资产）；fade 以透明度衰减近似 alpha 渐隐。
PARTICLE_COLORS: dict[str, tuple[int, int, int]] = {
    "trail": (255, 230, 120),  # 弹道拖尾（与存量弹丸黄同族）
    "explosion": (255, 150, 60),  # 命中爆炸橙
    "dust": (150, 135, 110),  # 未命中尘土
    "smoke": (105, 105, 105),  # 受创灰烟
    "fire": (255, 120, 40),  # 残骸火焰橙红
    "fade_marker": (96, 56, 34),  # 2.13 弹着焦痕（W9 D3：暗橙棕贴地实心圆）
}
# W9 D3 贴地分层：fade_marker 画在单位层之下（地面印记），其余粒子在单位层之上
# （烟/火/尘土遮单位合理）——draw_ground 与 draw 双通道共用同一渲染循环。
GROUND_PARTICLE_KINDS = frozenset({"fade_marker"})
_ALPHA_STEPS = 8  # 透明度量化档（预合成 surface 缓存键，防逐帧分配）
_SIZE_QUANT = 2  # 尺寸量化 px（同上）
_FX_ALPHA_ADDITIVE = 1  # MLRState AlphaMode.OneOneMode 直源值（MLRState.hpp:117）


class ParticlePool:
    """定容粒子池（D6 预分配平行数组）：spawn 满员返回 False，寿命 ≤0 swap-remove。"""

    def __init__(self, limit: int = PARTICLE_LIMIT) -> None:
        self.limit = limit
        self.count = 0
        self.kind: list[str] = [""] * limit
        self.x = [0.0] * limit
        self.y = [0.0] * limit
        self.vx = [0.0] * limit
        self.vy = [0.0] * limit
        self.life = [0.0] * limit
        self.max_life = [0.0] * limit
        self.size = [0.0] * limit
        # V4 直源颜色通道：None = 回退 PARTICLE_COLORS[kind]（存量路径零差异）。
        self.color: list[tuple[int, int, int] | None] = [None] * limit
        # A1 贴图通道：纹理名（mc2.fx 基类 MLRState 直源）——None = 程序化圆点。
        self.tex: list[str | None] = [None] * limit
        # A1 加色混合通道（MLRState AlphaMode=OneOne 直源）：True = BLEND_RGB_ADD blit。
        self.additive: list[bool] = [False] * limit

    def spawn(
        self,
        kind: str,
        x: float,
        y: float,
        vx: float,
        vy: float,
        life: float,
        size: float,
        color: tuple[int, int, int] | None = None,
        tex: str | None = None,
        additive: bool = False,
    ) -> bool:
        """入池一粒（满员丢弃返回 False，不抛异常——U12 口径）。"""
        if self.count >= self.limit:
            return False
        index = self.count
        self.count += 1
        self.kind[index] = kind
        self.x[index] = x
        self.y[index] = y
        self.vx[index] = vx
        self.vy[index] = vy
        self.life[index] = life
        self.max_life[index] = life
        self.size[index] = size
        self.color[index] = color
        self.tex[index] = tex
        self.additive[index] = additive
        return True

    def update(self, dt: float) -> None:
        """推进全部粒子：寿命递减（≤0 移除）、速度积分；爆炸粒受重力下坠（FR-2.2）。"""
        index = 0
        while index < self.count:
            self.life[index] -= dt
            if self.life[index] <= 0.0:
                self._swap_remove(index)
                continue
            if self.kind[index] == "explosion":
                self.vy[index] += GRAVITY_PX_S2 * dt
            self.x[index] += self.vx[index] * dt
            self.y[index] += self.vy[index] * dt
            index += 1

    def clear(self) -> None:
        """清空池（档位切换/测试复位用，容量不变）。"""
        self.count = 0

    def count_kind(self, kind: str) -> int:
        """按种类计数（测试断言辅助，U14 口径）。"""
        return sum(1 for index in range(self.count) if self.kind[index] == kind)

    def _swap_remove(self, index: int) -> None:
        """O(1) 移除：尾粒换入被移除槽位（无序语义，渲染顺序不敏感）。"""
        last = self.count - 1
        if index != last:
            self.kind[index] = self.kind[last]
            self.x[index] = self.x[last]
            self.y[index] = self.y[last]
            self.vx[index] = self.vx[last]
            self.vy[index] = self.vy[last]
            self.life[index] = self.life[last]
            self.max_life[index] = self.max_life[last]
            self.size[index] = self.size[last]
            self.color[index] = self.color[last]
            self.tex[index] = self.tex[last]
            self.additive[index] = self.additive[last]
        self.count = last


def _uv_rect(child: object) -> tuple[float, float, float, float] | None:
    """W3 UV 子窗口合法性（Card.cpp:388-416 直源）：uv_size ∈ (0,1] 且窗口完整
    落在 0-1 纹理域 → 返回 (u, v, u2, v2)；Tube 沿程滚动语义（uv_size>1 或越界，
    实证 PPC Core offset (0,1)/Rings size (2,1)）不适用静态窗口 → None（整幅）。"""
    offset = getattr(child, "uv_offset", None)
    size = getattr(child, "uv_size", None)
    if offset is None or size is None:
        return None
    u, v = offset
    su, sv = size
    if not (0.0 < su <= 1.0 and 0.0 < sv <= 1.0):
        return None
    if u < 0.0 or v < 0.0 or u + su > 1.0 or v + sv > 1.0:
        return None
    return (u, v, u + su, v + sv)


class FXDirector:
    """特效导演（D6）：combat_hook 事件消费 + 渲染侧自持发射器（烟雾/火焰/拖尾）。"""

    def __init__(self, seed: int = 20261203) -> None:
        self.pool = ParticlePool()
        self._rng = random.Random(seed)  # 确定性散布（同战局同表现，测试可复现）
        self._smoke_timers: dict[str, float] = {}  # unit_id → 距上次冒烟累计
        self._fires: list[list[float]] = []  # 火焰源 [x, y, 剩余时长]
        self._surface_cache: dict[tuple[str, int, int], tuple[pygame.Surface, int]] = {}
        self._fx_library: FxLibrary | None = None  # V4 直源库（None=程序化回退）
        self._texture_source: Callable[[str], pygame.Surface | None] | None = None  # A1 纹理查表
        # W3 UV 窗口注册表：tex 名 → (u, v, u2, v2)（Card.cpp:388-416 直源，
        # _burst_params 挑选带 UV 的 lead 时登记；_particle 渲染取子窗口帧）。
        self._tex_uv: dict[str, tuple[float, float, float, float]] = {}
        # W3 官方拖尾参数 memo：wtype → _trail_params 结果（None = 程序化回退）。
        self._trail_cache: dict[str, tuple[str, float, float, bool] | None] = {}
        # W4 Effects.csv 武器→fx 名映射（键=武器名小写，值=(trail,flare,hit,miss)）。
        self._weapon_effects: dict[str, tuple[str | None, str | None, str | None, str | None]] | None = None

    def set_fx_library(
        self,
        library: FxLibrary | None,
        texture_source: Callable[[str], pygame.Surface | None] | None = None,
    ) -> None:
        """V4：注入 mc2.fx 直源库；A1：纹理查表回调（名→Surface，pack._sprites.get）。
        None 库/无回调 → 程序化特效不变。"""
        self._fx_library = library
        self._texture_source = texture_source

    def set_weapon_effects(
        self, effects: dict[str, tuple[str | None, str | None, str | None, str | None]] | None
    ) -> None:
        """W4：Effects.csv 武器→fx 名映射注入（mc2_assets.weapon_fx_effects 直读）。
        None = 未注入（wtype 级 TRAIL/HIT 映射回退口径不变）。"""
        self._weapon_effects = effects

    def _effect_name_for(self, weapon_name: str, kind: str, fallback: str) -> str:
        """W4：武器级特效名（kind ∈ trail/flare/hit/miss——Effects.csv 列序直读）。
        映射未注入/武器缺行/该列为 NONE → fallback（wtype 级映射）。"""
        if self._weapon_effects and weapon_name:
            entry = self._weapon_effects.get(weapon_name)
            if entry is not None:
                name = entry[("trail", "flare", "hit", "miss").index(kind)]
                if name:
                    return name
        return fallback

    def on_event(self, kind: str, payload: dict) -> None:
        """combat_hook 直连入口（契约表）：impact/destroy 发射；fire 由拖尾发射器自持。

        miss 路径（2.13）：8 粒尘土迸发 + 1 枚贴地圆形弹着标记（fade_marker，
        零速度静止 → 与上飘尘土并存不互相覆盖；池寿命衰减给出 255→0 线性淡出，
        200ms 后移除——与 AnimationClock.alpha_fade 同式语义）。
        V4 直源：库在场时命中按 wtype → 官方 hit 特效名（Effects.csv 直源）取
        子特效聚合参数（计数/寿命/初速/颜色）；miss 走 Ground_Hit_Small（计数
        钳 MISS_DUST_COUNT 防池挤兑）；无库/名字缺失/无粒子子特效 → 现状程序化。"""
        if kind == "impact":
            x = float(payload["impact_x"])
            y = float(payload["impact_y"])
            weapon_name = str(payload.get("weapon", "") or "").lower()
            if payload.get("will_hit"):
                # wtype 归一化大写（battle_service 载荷用 enum .value 小写——
                # V4 隐性缺陷修复：此前真实对局查表落空走程序化回退）
                wtype = str(payload.get("wtype", "")).upper()
                hit_name = self._effect_name_for(weapon_name, "hit", HIT_EFFECT_BY_WTYPE.get(wtype, ""))
                burst = self._burst_params(hit_name)
                if burst is not None:
                    count, life, speed, color, tex, size, additive = burst
                    self._spawn_burst(
                        x, y, count, "explosion", life, speed, size=size, color=color, tex=tex, additive=additive
                    )
                else:
                    self._spawn_burst(x, y, EXPLOSION_COUNT, "explosion", EXPLOSION_LIFE_S, 90.0, size=5.0)
            else:
                burst = self._burst_params(self._effect_name_for(weapon_name, "miss", MISS_EFFECT_NAME))
                if burst is not None:
                    count, life, speed, color, tex, size, additive = burst
                    self._spawn_burst(
                        x,
                        y,
                        min(count, MISS_DUST_COUNT),
                        "dust",
                        life,
                        speed,
                        size=size,
                        color=color,
                        tex=tex,
                        additive=additive,
                    )
                else:
                    self._spawn_burst(x, y, MISS_DUST_COUNT, "dust", EXPLOSION_LIFE_S * 0.5, 40.0, size=3.0)
                self.pool.spawn("fade_marker", x, y, 0.0, 0.0, FADE_MARKER_LIFE_S, FADE_MARKER_SIZE_PX)
        elif kind == "destroy":
            x = float(payload.get("x", 0.0))
            y = float(payload.get("y", 0.0))
            self._fires.append([x, y, FIRE_LIFETIME_S])
        elif kind == "fire":
            # A2 枪口焰（Muzzle Flash Flare 程序化近似）：炮口位（朝目标前移
            # 16px——battle_service hardpoint 口径）小爆发，按弹种分色。
            x = float(payload.get("muzzle_x", payload.get("x", 0.0)))
            y = float(payload.get("muzzle_y", payload.get("y", 0.0)))
            color = TRAIL_COLOR_BY_WTYPE.get(str(payload.get("wtype", "")).upper())
            if color is not None:
                self._spawn_burst(
                    x,
                    y,
                    MUZZLE_FLARE_COUNT,
                    "explosion",
                    MUZZLE_FLARE_LIFE_S,
                    MUZZLE_FLARE_SPEED_PX_S,
                    size=MUZZLE_FLARE_SIZE_PX,
                    color=color,
                )

    def update(self, service: BattleService, dt: float) -> None:
        """帧推进（契约表）：拖尾/烟雾/火焰自持发射 + 池推进（FR-3.2 同帧语义）。
        A2：拖尾按弹种分色（TRAIL_COLOR_BY_WTYPE——Effects.csv trail 列语义）。"""
        for projectile in service.projectiles:  # 拖尾：弹丸当前位置每帧 1 粒（D6）
            # W3 官方拖尾直源：库在场 → 武器级（W4 Effects.csv）→ wtype 级 Trail 贴图粒；
            # 无库/名缺 → 程序化分色。贴图粒 spawn 在弹丸后方（半径+4px——官方拖尾
            # 本就拖在弹后；避免覆盖 _draw_projectile 弹体官方色像素，wave3 颜色 e2e 钉测口径）。
            attacker = service.get(projectile.attacker_id) if callable(getattr(service, "get", None)) else None
            weapon_name = str(getattr(getattr(attacker, "weapon", None), "name", "") or "").lower()
            trail = self._trail_params(
                self._effect_name_for(weapon_name, "trail", TRAIL_EFFECT_BY_WTYPE.get(projectile.wtype.name, ""))
            )
            if trail is not None:
                trail_tex, trail_life, trail_size, trail_additive = trail
                dx = projectile.impact_x - projectile.x
                dy = projectile.impact_y - projectile.y
                dist = math.hypot(dx, dy) or 1.0
                offset = trail_size / 2.0 + 4.0
                self.pool.spawn(
                    "trail",
                    projectile.x - dx / dist * offset,
                    projectile.y - dy / dist * offset,
                    0.0,
                    0.0,
                    trail_life,
                    trail_size,
                    None,
                    trail_tex,
                    trail_additive,
                )
            else:
                self.pool.spawn(
                    "trail",
                    projectile.x,
                    projectile.y,
                    0.0,
                    0.0,
                    TRAIL_LIFE_S,
                    2.0,
                    color=TRAIL_COLOR_BY_WTYPE.get(projectile.wtype.name),  # enum .name = 大写键
                )
        for unit in service.mechs.values():  # 烟雾：hull_ratio ≤ 阈值存活机甲上飘灰烟
            if not unit.alive or unit.hull_ratio > SMOKE_HULL_RATIO:
                continue
            timer = self._smoke_timers.get(unit.id, 0.0) + dt
            if timer >= SMOKE_INTERVAL_S:
                timer -= SMOKE_INTERVAL_S
                self.pool.spawn(
                    "smoke",
                    unit.x + self._rng.uniform(-4.0, 4.0),
                    unit.y + self._rng.uniform(-4.0, 0.0),
                    self._rng.uniform(-6.0, 6.0),
                    self._rng.uniform(-34.0, -22.0),  # 上飘
                    SMOKE_LIFE_S,
                    4.0,
                )
            self._smoke_timers[unit.id] = timer
        for fire in self._fires:  # 火焰：destroy 位置持续 FIRE_LIFETIME_S
            fire[2] -= dt
            self.pool.spawn(
                "fire",
                fire[0] + self._rng.uniform(-5.0, 5.0),
                fire[1] + self._rng.uniform(-3.0, 3.0),
                self._rng.uniform(-8.0, 8.0),
                self._rng.uniform(-46.0, -26.0),  # 火舌向上
                self._rng.uniform(0.25, 0.45),
                3.5,
            )
        self._fires = [fire for fire in self._fires if fire[2] > 0.0]
        self.pool.update(dt)

    def _spec(self, name: str) -> FxSpec | None:
        """W4：特效名 → FxSpec（先精确后大小写不敏感——Effects.csv 名与 mc2.fx
        spec 名大小写不一致实证：csv 'gauss_trail' vs fx 'Gauss_trail'）。"""
        if self._fx_library is None or not name:
            return None
        spec = self._fx_library.get(name)
        if spec is not None:
            return spec
        lowered = name.lower()
        for key, candidate in self._fx_library.by_name.items():
            if key.lower() == lowered:
                return candidate
        return None

    def _burst_params(
        self, name: str
    ) -> tuple[int, float, float, tuple[int, int, int] | None, str | None, float, bool] | None:
        """V4/A1 直源迸发参数（官方复合 Effect → 一级粒子子特效聚合）：

        - count = 子特效 maxParticleCount 合计（FX_BURST_COUNT_CAP 钳）；
        - life = 子特效 lifeSpan 最大值（FX_LIFE_CAP_S 钳）；
        - speed = 初速最高子特效（主视觉）speed_mean × FX_SPEED_SCALE_PX
          （FX_SPEED_CAP_PX 钳）；
        - color = 同子特效 RGBA 前 3 通道 ×255（贴图粒子 None——贴图自带色）；
        - tex = 主视觉子特效 texture_name（基类 MLRState 直源——A1）；贴图路径
          下 lead 优先取带纹理子特效（实证：AC_10_Hit 初速最高子特效是
          Shards 无纹理 rgba 黑，主视觉是 Fireball/Sparks 贴图卡）；
        - size = 2 × card_height_mean × p_scale_mean × FX_SIZE_SCALE_PX（官方
          渲染口径：CardCloud.cpp:565-596 四角 = scale × halfX/halfY → 全高
          2×halfHeight；SpinningCloud.cpp:578 scale = pScale → 全高 2×halfHeight
          ×pScale；0.6 与 V4 speed 同源标定。缺任一 → FX_SIZE_DEFAULT_PX；
          钳 FX_SIZE_MIN/MAX 口径）；
        - additive = lead alpha_mode == OneOne（MLRState AlphaMode 直源：
          火系 FX01/FX02 加色、烟尘 FX00 标准 alpha——实证 Fireball=1/Smoke=4）。
        无库/名字缺失/无粒子子特效/初速 0 → None（回退程序化）。"""
        spec = self._spec(name)
        library = self._fx_library
        if spec is None or library is None:
            return None
        children = [child for child in library.children(spec) if child.max_particle_count > 0]
        if not children:
            return None
        lead = max(children, key=lambda child: child.speed_mean)
        if lead.speed_mean <= 0.0:
            return None
        count = min(FX_BURST_COUNT_CAP, sum(child.max_particle_count for child in children))
        life = min(FX_LIFE_CAP_S, max(child.life_span for child in children))
        speed = min(FX_SPEED_CAP_PX, lead.speed_mean * FX_SPEED_SCALE_PX)
        additive = False
        tex = None  # 色通道回退路径不透传纹理名（贴图路径独占）
        if self._texture_source is not None:
            textured = [child for child in children if child.texture_name is not None]
            if textured:
                lead = max(textured, key=lambda child: child.speed_mean)
                color = None  # 贴图自带色（rgba 通道不叠加）
                tex = lead.texture_name
                additive = lead.alpha_mode == _FX_ALPHA_ADDITIVE
                if lead.card_height_mean and lead.p_scale_mean:
                    size = 2.0 * lead.card_height_mean * lead.p_scale_mean * FX_SIZE_SCALE_PX
                else:
                    size = FX_SIZE_DEFAULT_PX
                # W3 UV 窗口登记（_uv_rect 合法性口径——Tube 滚动语义整幅渲染）。
                rect = _uv_rect(lead)
                if tex is not None and rect is not None:
                    self._tex_uv[tex] = rect
            else:
                r, g, b = (int(round(channel * 255)) for channel in lead.color_rgba[:3])
                color = (r, g, b)
                size = 5.0
            size = max(FX_SIZE_MIN_PX, min(FX_SIZE_MAX_PX, size))
        else:
            r, g, b = (int(round(channel * 255)) for channel in lead.color_rgba[:3])
            color = (r, g, b)
            size = 5.0
        return count, life, speed, color, tex, size, additive

    def _trail_params(self, effect_name: str) -> tuple[str, float, float, bool] | None:
        """W3/W4 官方拖尾参数：Trail 复合特效名（W4 武器级 Effects.csv 名或 wtype
        级映射名）→ 首个带纹理一级子特效 → (tex, life, size, additive)；无库/名
        缺失/无纹理子特效 → None。

        - life = 子特效 pLifeSpan 直源（Tube ring_life_mean，缺省 TRAIL_LIFE_S），
          FX_TRAIL_LIFE_CAP_S 钳；
        - size = 2 × p_scale_mean × FX_SIZE_SCALE_PX（A1 尺寸公式同形态），
          FX_SIZE_MIN/MAX 钳；
        - additive 按 MLRState AlphaMode 直源；UV 窗口登记复用 _burst_params 口径
          （uv_size ∈ (0,1] 合法子窗口）。memo 按特效名缓存（帧热路径）。"""
        if effect_name in self._trail_cache:
            return self._trail_cache[effect_name]
        result = self._trail_params_uncached(effect_name)
        self._trail_cache[effect_name] = result
        return result

    def _trail_params_uncached(self, effect_name: str) -> tuple[str, float, float, bool] | None:
        spec = self._spec(effect_name)
        library = self._fx_library
        if spec is None or library is None:
            return None
        textured = [child for child in library.children(spec) if child.texture_name]
        if not textured:
            return None
        # W3 选窗口径：首个 UV 窗口合法的带纹理子特效（实证 PPC→Head FX02、
        # AC→lozenge FX03、LRM→LRM_Flare FX02）；全不合法 → 首个整幅（Tube 芯）。
        child = next((candidate for candidate in textured if _uv_rect(candidate) is not None), textured[0])
        life = min(FX_TRAIL_LIFE_CAP_S, child.ring_life_mean if child.ring_life_mean else TRAIL_LIFE_S)
        size = 2.0 * child.p_scale_mean * FX_SIZE_SCALE_PX if child.p_scale_mean else FX_SIZE_DEFAULT_PX
        size = max(FX_SIZE_MIN_PX, min(FX_SIZE_MAX_PX, size))
        rect = _uv_rect(child)
        tex_name = child.texture_name
        if rect is not None and tex_name is not None:
            self._tex_uv[tex_name] = rect
        if tex_name is None:
            return None
        return tex_name, life, size, child.alpha_mode == _FX_ALPHA_ADDITIVE

    def _spawn_burst(
        self,
        x: float,
        y: float,
        count: int,
        kind: str,
        life: float,
        speed: float,
        *,
        size: float,
        color: tuple[int, int, int] | None = None,
        tex: str | None = None,
        additive: bool = False,
    ) -> None:
        """径向迸发（爆炸/尘土共用）：均匀角向 + 随机速率（FR-2.2 可调参）。
        V4：color 直源透传池通道；A1：tex 官方贴图名 + additive 混合模式透传
        （None tex=程序化圆点）。"""
        for _ in range(count):
            angle = self._rng.uniform(0.0, math.tau)
            velocity = speed * self._rng.uniform(0.35, 1.0)
            self.pool.spawn(
                kind,
                x,
                y,
                math.cos(angle) * velocity,
                math.sin(angle) * velocity,
                life * self._rng.uniform(0.7, 1.0),
                size,
                color,
                tex,
                additive,
            )

    def draw_ground(self, renderer: Renderer) -> None:
        """贴地粒子绘制（W9 D3）：fade_marker 画在单位层之下（地面印记，不遮
        单位/名牌）。渲染时序：renderer 在单位之前调用本通道；空池零 blit——
        默认注入下渲染输出与基线逐字节一致（D6/D8 回归钉前提）。"""
        self._draw_kinds(renderer, GROUND_PARTICLE_KINDS)

    def draw(self, renderer: Renderer) -> None:
        """渲染尾段绘制（契约表）：世界→屏幕经 renderer.world_to_screen，尺寸按
        深度缩放；预合成小 surface blit（D4 帧预算对策）。空池零 blit——
        默认注入下渲染输出与基线逐字节一致（D6/D8 回归钉前提）。
        W9 D3：贴地 kind（GROUND_PARTICLE_KINDS）不在本通道（draw_ground 消费）。
        热路径（512 粒满载）局部变量提空 + top 投影内联变换（FR-4.3）。"""
        self._draw_kinds(renderer, None)

    def _draw_kinds(self, renderer: Renderer, only_kinds: frozenset[str] | None) -> None:
        """粒子绘制循环（draw/draw_ground 共用）：only_kinds=None = 全部 kind；
        给定集合 = 只画该集合（None 集合语义不可用——None 表示无过滤）。"""
        pool = self.pool
        count = pool.count
        if count == 0:
            return
        cam_x, cam_y = renderer.last_cam
        kinds, xs, ys = pool.kind, pool.x, pool.y
        lifes, max_lifes, sizes = pool.life, pool.max_life, pool.size
        colors, texs = pool.color, pool.tex
        additives = pool.additive
        blit = renderer.screen.blit
        surface_cache = self._surface_cache
        skip_ground = only_kinds is None  # 空气通道跳过贴地 kind（draw_ground 消费）
        if renderer.is_isometric:
            world_to_screen = renderer.world_to_screen
            elev_offset = renderer._elev_offset
            tile_of_px = renderer._tile_of_px
            depth_scale = renderer._unit_depth_scale
            for index in range(count):
                kind = kinds[index]
                if kind in GROUND_PARTICLE_KINDS and skip_ground:
                    continue
                if only_kinds is not None and kind not in only_kinds:
                    continue
                x = xs[index]
                y = ys[index]
                sx, sy = world_to_screen(x, y, cam_x, cam_y)
                sy -= elev_offset(tile_of_px(x, y), y, cam_y)  # 随 tile 高程上移
                fade = lifes[index] / max_lifes[index] if max_lifes[index] > 0.0 else 0.0
                surface, half = self._particle(
                    (
                        kind,
                        sizes[index] * depth_scale(y, cam_y),
                        fade,
                        colors[index],
                        texs[index],
                        additives[index],
                    ),
                    surface_cache,
                )
                blit(
                    surface,
                    (sx - half, sy - half),
                    special_flags=pygame.BLEND_RGB_ADD if additives[index] else 0,
                )
        else:  # top：恒等变换 + depth=1（_unit_depth_scale 语义内联，免逐粒方法调用）
            flat = renderer._render_flat
            elev_offset = renderer._elev_offset
            tile_of_px = renderer._tile_of_px
            for index in range(count):
                kind = kinds[index]
                if kind in GROUND_PARTICLE_KINDS and skip_ground:
                    continue
                if only_kinds is not None and kind not in only_kinds:
                    continue
                x = xs[index]
                y = ys[index]
                sx = int(x - cam_x)
                sy = int(y - cam_y)
                if not flat:
                    sy -= elev_offset(tile_of_px(x, y), y, cam_y)
                fade = lifes[index] / max_lifes[index] if max_lifes[index] > 0.0 else 0.0
                surface, half = self._particle(
                    (kind, sizes[index], fade, colors[index], texs[index], additives[index]), surface_cache
                )
                blit(
                    surface,
                    (sx - half, sy - half),
                    special_flags=pygame.BLEND_RGB_ADD if additives[index] else 0,
                )

    def _particle(
        self,
        key: tuple[str, float, float, tuple[int, int, int] | None, str | None, bool],
        surface_cache: dict[tuple[str, int, int], tuple[pygame.Surface, int]],
    ) -> tuple[pygame.Surface, int]:
        """预合成粒子 surface（缓存键 = 种类 + 尺寸量化 + 透明度量化档 + 颜色/贴图档）：
        首见烘焙、复用 blit——512 粒满载时零逐帧 surface 分配（D4 对策）。
        V4：color 非 None 覆盖 PARTICLE_COLORS[kind]。A1：tex 非 None → 官方贴图
        缩放烘焙（texture_source 查表；查不到 → 程序化圆点回退）；additive=True
        → 加色烘焙（RGB×fade 预乘，blit 端 BLEND_RGB_ADD——官方 OneOneMode 语义，
        set_alpha 无效故按 fade 预乘 RGB）。"""
        kind, size, fade, color, tex, additive = key
        size_q = max(1, round(size / _SIZE_QUANT) * _SIZE_QUANT)
        alpha_q = max(1, min(_ALPHA_STEPS, round(fade * _ALPHA_STEPS)))
        if tex is not None:
            # W3：UV 窗口档并入键（每 tex 至多登记一窗——_burst_params 单 lead 口径）
            tag = f"tex{'add' if additive else ''}#{tex}"
            if tex in self._tex_uv:
                tag += "@uv"
            cache_key = (tag, size_q, alpha_q)
        elif color is not None:
            cache_key = (f"{kind}#{color}", size_q, alpha_q)
        else:
            cache_key = (kind, size_q, alpha_q)
        entry = surface_cache.get(cache_key)
        if entry is None:
            radius = max(1, size_q // 2)
            source = self._texture_source(tex) if tex is not None and self._texture_source is not None else None
            if source is not None:
                # W3 UV 子窗口（Card.cpp:388-416 直源）：登记表命中 → 取 UV 矩形
                # subsurface（粒子四角 uv 窗口的 pygame 等价实现）；未登记 → 整幅。
                uv_rect = self._tex_uv.get(tex) if tex is not None else None
                if uv_rect is not None:
                    u, v, u2, v2 = uv_rect
                    width, height = source.get_size()
                    px = max(1, round((u2 - u) * width))
                    py = max(1, round((v2 - v) * height))
                    source = source.subsurface((round(u * width), round(v * height), px, py))
                surface = pygame.transform.smoothscale(source, (radius * 2 + 1, radius * 2 + 1))
                if additive:
                    # smoothscale 已返回新 surface（不别名 pack 资产）；OneOneMode
                    # 加色 blit 忽略 alpha → 按 fade 预乘 RGB 实现淡出。
                    shade = round(255 * alpha_q / _ALPHA_STEPS)
                    surface.fill((shade, shade, shade), special_flags=pygame.BLEND_RGB_MULT)
                else:
                    surface.set_alpha(round(255 * alpha_q / _ALPHA_STEPS))
            else:
                rgb = color if color is not None else PARTICLE_COLORS[kind]
                surface = pygame.Surface((radius * 2 + 1, radius * 2 + 1), pygame.SRCALPHA)
                pygame.draw.circle(surface, (*rgb, 255), (radius, radius), radius)
                surface.set_alpha(round(255 * alpha_q / _ALPHA_STEPS))
            entry = (surface, radius)  # 宽 = 2r+1 → blit (sx−r, sy−r) 即中心对齐
            surface_cache[cache_key] = entry
        return entry
