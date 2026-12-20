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
from typing import TYPE_CHECKING

import pygame

if TYPE_CHECKING:
    from pymc2.infrastructure.mc2_fx import FxLibrary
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
        self.count = last


class FXDirector:
    """特效导演（D6）：combat_hook 事件消费 + 渲染侧自持发射器（烟雾/火焰/拖尾）。"""

    def __init__(self, seed: int = 20261203) -> None:
        self.pool = ParticlePool()
        self._rng = random.Random(seed)  # 确定性散布（同战局同表现，测试可复现）
        self._smoke_timers: dict[str, float] = {}  # unit_id → 距上次冒烟累计
        self._fires: list[list[float]] = []  # 火焰源 [x, y, 剩余时长]
        self._surface_cache: dict[tuple[str, int, int], tuple[pygame.Surface, int]] = {}
        self._fx_library: FxLibrary | None = None  # V4 直源库（None=程序化回退）

    def set_fx_library(self, library: FxLibrary | None) -> None:
        """V4：注入 mc2.fx 直源库（MC2AssetPack.fx_library；None=程序化特效不变）。"""
        self._fx_library = library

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
            if payload.get("will_hit"):
                burst = self._burst_params(HIT_EFFECT_BY_WTYPE.get(str(payload.get("wtype", "")), ""))
                if burst is not None:
                    count, life, speed, rgb = burst
                    self._spawn_burst(x, y, count, "explosion", life, speed, size=5.0, color=rgb)
                else:
                    self._spawn_burst(x, y, EXPLOSION_COUNT, "explosion", EXPLOSION_LIFE_S, 90.0, size=5.0)
            else:
                burst = self._burst_params(MISS_EFFECT_NAME)
                if burst is not None:
                    count, life, speed, rgb = burst
                    self._spawn_burst(x, y, min(count, MISS_DUST_COUNT), "dust", life, speed, size=3.0, color=rgb)
                else:
                    self._spawn_burst(x, y, MISS_DUST_COUNT, "dust", EXPLOSION_LIFE_S * 0.5, 40.0, size=3.0)
                self.pool.spawn("fade_marker", x, y, 0.0, 0.0, FADE_MARKER_LIFE_S, FADE_MARKER_SIZE_PX)
        elif kind == "destroy":
            x = float(payload.get("x", 0.0))
            y = float(payload.get("y", 0.0))
            self._fires.append([x, y, FIRE_LIFETIME_S])

    def update(self, service: BattleService, dt: float) -> None:
        """帧推进（契约表）：拖尾/烟雾/火焰自持发射 + 池推进（FR-3.2 同帧语义）。"""
        for projectile in service.projectiles:  # 拖尾：弹丸当前位置每帧 1 粒（D6）
            self.pool.spawn("trail", projectile.x, projectile.y, 0.0, 0.0, TRAIL_LIFE_S, 2.0)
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

    def _burst_params(self, name: str) -> tuple[int, float, float, tuple[int, int, int]] | None:
        """V4 直源迸发参数（官方复合 Effect → 一级粒子子特效聚合）：

        - count = 子特效 maxParticleCount 合计（FX_BURST_COUNT_CAP 钳）；
        - life = 子特效 lifeSpan 最大值（FX_LIFE_CAP_S 钳）；
        - speed = 初速最高子特效（主视觉）speed_mean × FX_SPEED_SCALE_PX
          （FX_SPEED_CAP_PX 钳）；
        - color = 同子特效 RGBA 前 3 通道 ×255。
        无库/名字缺失/无粒子子特效/初速 0 → None（回退程序化）。"""
        if self._fx_library is None or not name:
            return None
        spec = self._fx_library.get(name)
        if spec is None:
            return None
        children = [child for child in self._fx_library.children(spec) if child.max_particle_count > 0]
        if not children:
            return None
        lead = max(children, key=lambda child: child.speed_mean)
        if lead.speed_mean <= 0.0:
            return None
        count = min(FX_BURST_COUNT_CAP, sum(child.max_particle_count for child in children))
        life = min(FX_LIFE_CAP_S, max(child.life_span for child in children))
        speed = min(FX_SPEED_CAP_PX, lead.speed_mean * FX_SPEED_SCALE_PX)
        r, g, b = (int(round(channel * 255)) for channel in lead.color_rgba[:3])
        return count, life, speed, (r, g, b)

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
    ) -> None:
        """径向迸发（爆炸/尘土共用）：均匀角向 + 随机速率（FR-2.2 可调参）。
        V4：color 直源透传池通道（None=回退 PARTICLE_COLORS[kind]）。"""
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
        lifes, max_lifes, sizes, colors = pool.life, pool.max_life, pool.size, pool.color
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
                    (kind, sizes[index] * depth_scale(y, cam_y), fade, colors[index]), surface_cache
                )
                blit(surface, (sx - half, sy - half))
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
                surface, half = self._particle((kind, sizes[index], fade, colors[index]), surface_cache)
                blit(surface, (sx - half, sy - half))

    def _particle(
        self,
        key: tuple[str, float, float, tuple[int, int, int] | None],
        surface_cache: dict[tuple[str, int, int], tuple[pygame.Surface, int]],
    ) -> tuple[pygame.Surface, int]:
        """预合成粒子 surface（缓存键 = 种类 + 尺寸量化 + 透明度量化档 + 颜色档）：
        首见烘焙、复用 blit——512 粒满载时零逐帧 surface 分配（D4 对策）。
        V4：color 非 None 覆盖 PARTICLE_COLORS[kind]（直源 RGBA 前 3 通道）。"""
        kind, size, fade, color = key
        size_q = max(1, round(size / _SIZE_QUANT) * _SIZE_QUANT)
        alpha_q = max(1, min(_ALPHA_STEPS, round(fade * _ALPHA_STEPS)))
        rgb = color if color is not None else PARTICLE_COLORS[kind]
        cache_key = (kind, size_q, alpha_q) if color is None else (f"{kind}#{rgb}", size_q, alpha_q)
        entry = surface_cache.get(cache_key)
        if entry is None:
            radius = max(1, size_q // 2)
            surface = pygame.Surface((radius * 2 + 1, radius * 2 + 1), pygame.SRCALPHA)
            pygame.draw.circle(surface, (*rgb, 255), (radius, radius), radius)
            surface.set_alpha(round(255 * alpha_q / _ALPHA_STEPS))
            entry = (surface, radius)  # 宽 = 2r+1 → blit (sx−r, sy−r) 即中心对齐
            surface_cache[cache_key] = entry
        return entry
