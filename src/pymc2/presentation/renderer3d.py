"""真 3D 渲染器适配器（T4-1，设计 §4）：Renderer 同协议——main 组合根按
``projection="true3d"`` 分派，战斗逻辑层对渲染实现无感知。

- **3D 世界**：GLScene（地形/水面/机甲/粒子/billboard）+ Camera3D（MC2 Camera
  语义）+ CameraKeys（SHIFT+方向键旋转/俯仰、滚轮 ×5、右键拖拽——T3-4/T3-5 键位
  复刻直达玩家）；
- **2D 叠加**：HUD 底板/提示条/拖拽选框/选中环/文本提示逐帧合成 SRCALPHA 面
  → NDC HUD pass（upload_hud）——GL 窗口面不接纳 pygame blit，全部叠加走 GL
  纹理（逐帧上传 ~5MB/frame，v1 可承受；动态纹理更新优化留痕）；
- **交互逆变换**：screen_to_world = 相机射线 z 平面求交（两迭代贴地精化——
  高程 tile 命中近似；world_to_screen = Camera3D 投影（对齐 2D y 下向口径）；
- **机甲管线**：chassis stem（CHASSIS_SPRITE_NAMES 链）→ 静态网格（MadCat.ase）
  + walk 相位组（bake 层级骨架，T3-5 终审轮修复后真实迈步）；moving =
  move_target 非空 → 相位时钟驱动，静止 → 静态网格；
- **水面**：mission_terrain 水域 tile + fit [Water] 参数 + T4-5 三档 alpha
  渐变（alphaDepth 逐顶点——quad.cpp:2069-2105 直源）。

经典 Renderer（2.5D）零改动并存：无资产/GL 栈 → GLScene.create None →
本适配器回退清屏 + 程序化方块（可玩性保底，DOD：永不抛错）。
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, cast

import numpy as np
import pygame

from pymc2.domain.entities.mech import FALL_ROTATION_DEG, HIT_PULSE_S, MAP_SIZE_PX, MAP_TILES, TILE_SIZE_PX
from pymc2.domain.entities.unit import Unit
from pymc2.domain.terrain_rules import water_tiles_from_grid
from pymc2.infrastructure.mc2_assets import UNIT_SPRITE_NAMES
from pymc2.infrastructure.mission_pak import load_object_types
from pymc2.presentation.camera3d import Camera3D
from pymc2.presentation.camera_keys import CameraKeys
from pymc2.presentation.mech3d import WALK_PHASE_COUNT, MechMesh3D
from pymc2.presentation.scene3d import TERRAIN_TILE_PX, WU_TO_PX, GLScene, TerrainMesh, water_wave_z
from pymc2.presentation.tactical_hud import MINIMAP_SIZE_PX, bake_minimap, draw_minimap_overlay
from pymc2.services.sensor_service import detect

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from pymc2.domain.elevation import ElevationGrid
    from pymc2.infrastructure.mc2_assets import MC2AssetPack, TerrainAtlas
    from pymc2.infrastructure.mission_pak import MissionTerrain, WaterParams
    from pymc2.presentation.decor3d import DecorationBuild
    from pymc2.presentation.particles import FXDirector, ParticlePool
    from pymc2.services.battle_service import BattleService

# ---- 程序化回退纹理（无资产包：纯色地块，与经典回退方块同族配色）----
_FALLBACK_GRASS = (60, 140, 60)
_FALLBACK_ROAD = (120, 120, 120)
# HUD 叠加配色（uat_t34 同口径：底部面板 + 顶部提示条）
_HUD_BAR = (30, 32, 38, 230)
_HUD_TOP = (24, 26, 30, 200)
_HUD_BAR_H = 110
_HUD_TOP_H = 34
_WALK_PHASE_MS = 160.0  # walk 相位时长（mech3d.WalkPhaseClock fps 口径换算）
_HIT_PULSE_AMP = 6.0  # F-D 受击脉冲幅度（deg，方向性抖动近似）


def _gesture_pose(knock_p: float | None, pulse: float, hit_dir: str) -> tuple[float, float]:
    """波4 官方 gesture 姿态偏移（纯函数——3D 管线 gesture 接入，mech.h:97-122
    Hit/Fall/GetUp 方向语义直源）：

    - 击倒（knock_p 0..1）：翻滚 pitch ±FALL_ROTATION_DEG——A3 官方映射
      （ASE_FALL_SUFFIX_BY_DIR：front/left/right→FallForward 正角、back→
      FallBackward 负角）；
    - 受击脉冲（pulse > 0）：快起缓衰包络（单摆+回稳——官方 Hit 单次 jolt
      语义，替换 A3 正弦振荡）× 方向分派：front→后仰 recoil（pitch 负）、
      back→前倾（pitch 正）、left/right→侧倾（roll ∓，HitLeft/Right 语义）。

    返回 (pitch_deg, roll_deg)。"""
    pitch_deg = 0.0
    roll_deg = 0.0
    if knock_p is not None:
        pitch_deg += knock_p * FALL_ROTATION_DEG * (-1.0 if hit_dir == "back" else 1.0)
    if pulse > 0.0:
        t = 1.0 - min(pulse / HIT_PULSE_S, 1.0)  # elapsed 0→1
        envelope = min(t / 0.2, 1.0) * (1.0 - max((t - 0.2) / 0.8, 0.0))
        amp = _HIT_PULSE_AMP * envelope
        if hit_dir == "front":
            pitch_deg -= amp
        elif hit_dir == "back":
            pitch_deg += amp
        elif hit_dir == "left":
            roll_deg -= amp
        else:
            roll_deg += amp
    return pitch_deg, roll_deg


# R10-② 3D minimap 底图高程分档配色（官方 terrace 高程观感同族：低→高渐亮绿）。
_MINIMAP_ELEV_SHADES = ((74, 106, 60), (86, 122, 70), (100, 138, 82), (116, 154, 96))


def _bake_minimap_from_elevation(service: BattleService) -> pygame.Surface:
    """程序化高程底图 → bake_minimap（2D 地形面缺位——3D 网格无 2D 快照；逐 tile
    分档填色复用 water/forest 叠加链，输出与 2D TACMAP 同尺度同观感）。"""
    terrain = pygame.Surface((MAP_SIZE_PX, MAP_SIZE_PX))
    for tile_y in range(MAP_TILES):
        for tile_x in range(MAP_TILES):
            level = min(int(service.elevation.elevation_at((tile_x, tile_y))), 3)
            terrain.fill(
                _MINIMAP_ELEV_SHADES[level],
                pygame.Rect(tile_x * TILE_SIZE_PX, tile_y * TILE_SIZE_PX, TILE_SIZE_PX, TILE_SIZE_PX),
            )
    return bake_minimap(
        terrain,
        water_tiles=water_tiles_from_grid(service.elevation),
        forest_tiles=service.forest_tiles,
    )


@dataclass
class Renderer3D:
    """真 3D 渲染器（Renderer 同协议）：GL 世界 + NDC 2D 叠加合成。"""

    screen: pygame.Surface
    asset_pack: MC2AssetPack | None = None
    elevation: ElevationGrid | None = None
    projection: str = "true3d"
    mission_terrain: MissionTerrain | None = None
    water_params: WaterParams | None = None  # fit [Water]（None → mission 无水面）
    # pak 裁剪窗原点（MC2 tile (row, col)）：3D 网格切片对齐逻辑层 40×40 世界
    # （2D 纹理按逻辑 tile 索引全图数组同口径；不切则机甲/地形跨坐标系错位）。
    mission_crop: tuple[int, int] = (0, 0)
    mission_name: str = ""  # T5-11：任务名（colormap burnin 全图链 <mission>.burnin.jpg）

    size: tuple[int, int] = field(init=False)
    sensor_radius_tiles: int = 6  # 2.28 雷达三态（HUD 呈现口径；main 直赋）
    # R10-② 3D minimap 底图缓存（按 service 身份——读档换战局重建）。
    _minimap_base: pygame.Surface | None = field(default=None, init=False)
    _minimap_service_key: int | None = field(default=None, init=False)
    fall_enabled: bool = False  # 2.20 Fall 倒地（v1 存储即接口——domain falling 态接线留痕）
    terrain_atlas_active: bool = False  # T5-1c-2：per-quad 真链图集是否接管地形纹理
    _time_scale: float = 1.0  # T6-3 变速 HUD 显示（render 注入，非 init 字段）
    _render_alpha: float = 1.0  # W13 插值系数（run_frame_fixed 注入；1.0 = 恒等直通存量口径）

    def __post_init__(self) -> None:
        import pygame as _pygame

        self.size = self.screen.get_size()
        # R3 启动崩溃修复（exit 134 段崩溃留痕 2026-12-23）：主程序窗口是 2D 面
        # （菜单/HUD 全走 pygame blit——main.set_mode 无 OPENGL 标志），真实驱动
        # 上对非 GL 窗口 moderngl.create_context() 直接段崩溃（macOS 实证）。GL
        # 窗口直绘路径与 2D 菜单互斥（OPENGL 窗口不接纳 blit）→ 交互呈现统一走
        # standalone 离屏 FBO + 帧尾读回 blit（render 尾 _present；CI/e2e readback
        # 路径不变，read_pixels 恒可用）。
        self._gl = GLScene.create(self.size, surface=None)
        if self._gl is not None:
            # W12 后处理开关（env 缺省关——存量渲染逐字节恒等；PYMC2_POSTPROCESS=1
            # 开 bloom+Reinhard，PYMC2_MSAA=1 开 4x MSAA，软渲不支持自动回 0）。
            gl_post = os.environ.get("PYMC2_POSTPROCESS") == "1"
            gl_msaa = 4 if os.environ.get("PYMC2_MSAA") == "1" else 0
            self._gl.set_postprocess(gl_post, msaa_samples=gl_msaa)
        self._camera = Camera3D(self.size)
        self._keys = CameraKeys()
        self._walk_clock_ms = 0.0
        self._water_frame_clock_ms = 0.0
        self._mesh: TerrainMesh | None = None
        self._mesh_built = False
        self._decor_built = False  # T5-3 静态对象批（_ensure_decorations 惰性建一次）
        self._decor_build: DecorationBuild | None = None  # 窗内实例世界 px——e2e 对焦/断言消费
        self._destroyed_sig: frozenset[int] = frozenset()  # T5-10 摧毁签名（变化 → 装饰重建）
        self._fx: FXDirector | None = None
        self._forest_tiles: frozenset[tuple[int, int]] = frozenset()
        self._decorations: tuple = ()
        # bake 缓存：stem → (静态网格, walk 相位组 | None)；None = 资产缺失负缓存
        # bake 缓存：(id, kind) → (静态网格, walk 相位组 | None, 贴图)；None = 资产缺失负缓存
        self._mech_cache: dict[tuple[str, str | None], tuple[MechMesh3D, list[MechMesh3D] | None, object] | None] = {}
        # T5-1c-2 真链图集（_ensure_mesh 建档；_upload_terrain 消费）
        self._terrain_atlas: TerrainAtlas | None = None
        self._water_tiles: frozenset[tuple[int, int]] = (
            water_tiles_from_grid(self.mission_terrain.terrain) if self.mission_terrain is not None else frozenset()
        )
        if _pygame.get_init() and _pygame.display.get_surface() is not None:
            _pygame.font.init()

    # ---------------------------------------------------------------- 协议面

    def set_particle_layer(self, fx: FXDirector) -> None:
        """W7 粒子层注入（拖尾/烟雾/火焰——billboard 呈现）。"""
        self._fx = fx

    def set_forest_tiles(self, tiles: frozenset[tuple[int, int]]) -> None:
        """2.22 森林 tile 集注入（v1：3D 树 billboard 留痕未做——存储即接口）。"""
        self._forest_tiles = tiles

    def set_decorations(self, decorations: tuple) -> None:
        """Wave V1 环境点缀注入（v1 存储即接口——3D 树/石 billboard 后续波）。"""
        self._decorations = decorations

    def preload_mech_frames(self, kinds: Iterable[str]) -> None:
        """T-C2 战前预热：逐 chassis id bake 网格（缓存命中近零开销）。"""
        for kind in kinds:
            self._mech_meshes(str(kind))

    def advance_animation(self, dt_ms: float) -> None:
        """M1 渲染层唯一时钟：walk 相位 + 水面波动帧。"""
        self._walk_clock_ms += dt_ms
        self._water_frame_clock_ms += dt_ms

    def rebuild_terrain(self, elevation: ElevationGrid) -> None:
        """2.18 地形破坏回调：重烘焙网格（mission_terrain pak 网格优先不变）。"""
        self.elevation = elevation
        self._mesh_built = False
        self._decor_built = False  # 贴地 z 依赖 mesh——随地形重烘重建

    def handle_key(self, key: int, shift: bool, elapsed_ms: float = 16.7) -> bool:
        """T3-4/T3-5 相机键位（SHIFT+方向键旋转/俯仰、+/− zoom）→ True 消费。"""
        return self._keys.handle_key(self._camera, key, shift, elapsed_ms)

    def handle_camera_drag(self, mouse_dx: int, mouse_dy: int) -> bool:
        """T3-5 右键拖拽 rotate/tilt → True 消费。"""
        return self._keys.handle_camera_drag(self._camera, mouse_dx, mouse_dy)

    def handle_wheel(self, toward: bool, elapsed_ms: float = 16.7) -> None:
        """滚轮 zoomChoiceIn/Out（×5 档距）。"""
        if toward:
            self._keys.zoom_choice_in(self._camera, elapsed_ms)
        else:
            self._keys.zoom_choice_out(self._camera, elapsed_ms)

    def camera_view_state(self) -> tuple[float, float]:
        """当前视图状态 (altitude_px, pitch_deg)——CTRL+F2-F5 赋槽消费
        （missiongui.cpp:2371-2400 cameraAssign 语义：cameraZoom/cameraTilt =
        eye->cameraAltitude/getProjectionAngle）。"""
        return (self._camera.altitude, self._camera.pitch_deg)

    def apply_view_preset(self, view_num: int, saved: tuple[float, float]) -> None:
        """F2-F5 召回槽位（Camera::setCameraView 语义，camera_keys 直源）。"""
        self._keys.camera_view_preset(self._camera, view_num, saved)

    # ---------------------------------------------------------------- 逆变换

    def world_to_screen(self, x: float, y: float, cam_x: float, cam_y: float, z: float = 0.0) -> tuple[int, int]:
        """世界 → 屏幕（对齐 2D y 下向口径；选中环/血条投影消费）。"""
        self._camera.target = (cam_x + self.size[0] / 2.0, cam_y + self.size[1] / 2.0)
        self._sync_target_z()
        sx, sy = self._camera.world_to_screen((x, y, z))
        return (int(sx), int(sy))

    def screen_to_world(self, sx: float, sy: float, cam_x: float, cam_y: float) -> tuple[float, float]:
        """屏幕 → 世界：相机射线 z 平面求交（两迭代贴地精化——高程 tile 近似）。"""
        self._camera.target = (cam_x + self.size[0] / 2.0, cam_y + self.size[1] / 2.0)
        self._sync_target_z()
        wx, wy = self._ray_ground(sx, sy, 0.0)
        if self._mesh is not None:
            for _ in range(2):
                height = self._mesh.height_at(wx, wy)
                wx, wy = self._ray_ground(sx, sy, height)
        return (wx, wy)

    def _sync_target_z(self) -> None:
        """lookAt 焦点高 = 焦点地形面（T5-10：旧口径焦点恒 z=0——高程区地形面
        焦点上移、对象取景偏出画；焦点贴地面后屏中心 = 对焦世界位贴地点）。"""
        if self._mesh is not None:
            tx, ty = self._camera.target
            self._camera.target_z = float(self._mesh.height_at(tx, ty))

    def _ray_ground(self, sx: float, sy: float, ground_z: float) -> tuple[float, float]:
        """像素射线与 z=ground_z 平面求交（视图/投影逆矩阵数值口径）。"""
        width, height = self.size
        ndc_x = sx / width * 2.0 - 1.0
        ndc_y = 1.0 - sy / height * 2.0
        vp = (self._camera.proj_matrix() @ self._camera.view_matrix()).astype(np.float64)
        inv = np.linalg.inv(vp)
        near = inv @ np.array([ndc_x, ndc_y, -1.0, 1.0])
        far = inv @ np.array([ndc_x, ndc_y, 1.0, 1.0])
        near = near / near[3]
        far = far / far[3]
        direction = far[:3] - near[:3]
        if abs(direction[2]) < 1e-9:
            return (float(near[0]), float(near[1]))
        t = (ground_z - near[2]) / direction[2]
        return (float(near[0] + direction[0] * t), float(near[1] + direction[1] * t))

    # ---------------------------------------------------------------- bake

    def _mech_meshes(
        self, mech_id: str, *, kind: str | None = None
    ) -> tuple[MechMesh3D, list[MechMesh3D] | None, object] | None:
        """chassis id → (静态网格, walk 相位组 | None, 贴图)；负缓存防重复扫描。

        stem 链 = mc2_assets CHASSIS_SPRITE_NAMES 同源（px-01→madcat 等）；walk
        stem = 静态 stem + "walk"（bake 层级骨架——T3-5 终审轮修复口径）。
        T5-4：id 链全 miss 且 kind 提供 → UNIT_SPRITE_NAMES stem 回退（炮塔
        turret-N 通用编号 → mediumautocannonturret）；纹理 stem+"rgb" sprite
        miss → ASE BITMAP basename 回退（Storm/Turrets 官方 tga 直源）。"""
        cache_key = (mech_id, kind)
        cached = self._mech_cache.get(cache_key)
        if cached is not None or cache_key in self._mech_cache:
            return cached
        pack = self.asset_pack
        if pack is None:
            self._mech_cache[cache_key] = None
            return None
        stem = pack.mech_ase_stem(mech_id)
        if stem is None and kind is not None:
            fallback = UNIT_SPRITE_NAMES.get(kind)
            if fallback is not None and pack._find_ase(fallback) is not None:
                stem = fallback
        if stem is None:
            self._mech_cache[cache_key] = None
            return None
        static_path = pack._find_ase(stem)
        if static_path is None:
            self._mech_cache[cache_key] = None
            return None
        from pymc2.infrastructure.ase_parser import parse_ase

        static_mesh = MechMesh3D.from_nodes(parse_ase(static_path).nodes)
        walk_meshes: list[MechMesh3D] | None = None
        from pymc2.infrastructure.mesh_render import bake_walk_mesh_phases

        walk_path = pack._find_ase(stem + "walk")
        if walk_path is not None:
            groups = bake_walk_mesh_phases(parse_ase(walk_path))
            if groups is not None:
                walk_meshes = [MechMesh3D.from_nodes(group) for group in groups]
        texture = pack._sprites.get(stem + "rgb")
        if texture is None:
            texture = pack._sprites.get(stem + "walkrgb")
        if texture is None:
            # T5-4：官方 ASE diffuse 位图回退（载具/炮塔无 RGB 卡——Storm.tga 等）
            from pymc2.presentation.decor3d import _texture_surface_for_ase

            texture = _texture_surface_for_ase(static_path, pack.root / "Data" / "TGL")
        entry = (static_mesh, walk_meshes, texture)
        self._mech_cache[cache_key] = entry
        return entry

    # ---------------------------------------------------------------- 渲染

    def render(
        self,
        service: BattleService,
        cam_x: float,
        cam_y: float,
        *,
        drag_rect: tuple[float, float, float, float] | None = None,
        auto_command: bool = False,
        show_hints: bool = True,
        mission_id: str | None = None,
        requisition_points: int | None = None,
        paused: bool = False,
        time_scale: float = 1.0,  # T6-3 变速（HUD 提示显示；默认 1.0 恒等）
        panel_tab: int = 0,  # H5 页签（3D HUD 无底栏面板——同协议接受忽略）
        render_alpha: float = 1.0,  # W13 插值系数（缺省 1.0 恒等——存量测试直调零扰动）
    ) -> None:
        """单帧渲染：3D 世界 → NDC HUD 叠加（窗口路径直绘 screen / CI 路径 FBO）。"""
        # 2D 相机口径映射：cam_x/cam_y = 视口左上角世界像素 → 3D target = 视口中心。
        self._camera.target = (cam_x + self.size[0] / 2.0, cam_y + self.size[1] / 2.0)
        self._time_scale = time_scale
        self._render_alpha = render_alpha
        self._ensure_mesh(service)
        self._sync_target_z()  # T5-10 焦点贴地形面（对焦高程区取景锚定）
        # T5-10 摧毁签名比对：对象摧毁集变化 → 装饰重建（_ensure_mesh 已建时早退
        # 不会重调 _ensure_decorations——此处显式重建；upload release+重建替换语义）。
        destroyed = frozenset(i for i, obj in service.objects.items() if obj.destroyed)
        if destroyed != self._destroyed_sig:
            self._destroyed_sig = destroyed
            if self._decor_built:
                self._decor_built = False
                self._ensure_decorations()
        gl = self._gl
        selected = set(service.selected_ids)
        if gl is not None and self._mesh is not None:
            self._apply_day_light(gl, service)  # W6：昼夜因数 → 光向/环境光帧级注入
            gl.render_frame()
            gl.render_shadow_map()  # A1：地形高度场 → 方向光深度图（主 pass 前置）
            gl.render_terrain(self._camera)
            self._render_water(gl)
            gl.render_decoration_shadows(self._camera)
            self._render_mech_shadows(gl, service)
            gl.render_decorations(self._camera)
            self._render_mechs(gl, service, selected)
            self._render_particles(gl)
            gl.render_post()  # W12 后处理链（A2 开关化——缺省关零操作）
        else:
            self._render_fallback(service)
        self._render_overlays(
            service, cam_x, cam_y, drag_rect, selected, show_hints, mission_id, requisition_points, paused
        )
        self._present()

    def _apply_day_light(self, gl: GLScene, service: BattleService) -> None:
        """W6 昼夜光照联动（恒等守卫——存量任务渲染逐字节一致）：
        - 环境光缩放 = (1 - 0.6×night) × (1 + 1.2×flash)：夜暗 60%（与 2D 天光联动
          同量级口径留痕——A5 夜 ambient 32/255≈0.13 相对昼 0.48）+ 闪电白升（H6
          lighteningLevel 0..255 直源刻度）；
        - 光向 z = sin(太阳仰角)（TERRAIN_LIGHT_DIR 标定 pitch=22.5 → z=0.3827 同
          公式；掠射下限 0.05 防全夜影子消失）；水平分量保持官方 yaw 标定。
        夜/闪/仰角演化全缺省时不注入（官方标定恒等）。"""
        systems = getattr(service, "systems", None)
        if systems is None:
            return
        night = float(getattr(systems, "night_factor", 0.0))
        flash = float(getattr(systems, "lightening_level", 0.0)) / 255.0
        pitch = float(getattr(systems, "light_pitch", 90.0))
        if night <= 0.0 and flash <= 0.0 and pitch == 90.0:
            return
        altitude = min(pitch, 180.0 - pitch)
        light_z = max(0.05, math.sin(math.radians(altitude)))
        gl.set_light_params((0.9601, -0.2798, light_z), (1.0 - 0.6 * night) * (1.0 + 1.2 * flash))

    def _present(self) -> None:
        """R3 帧尾呈现：standalone FBO → 2D 窗口 blit（交互模式唯一呈现路径——
        主程序窗口恒 2D 面；见 __post_init__ 启动崩溃修复留痕）。无显示面（纯
        离屏测试）零操作；gl 缺失（fallback 2D）零操作。"""
        if self._gl is None or not self._gl.standalone:
            return
        import pygame as _pygame

        if not (_pygame.get_init() and _pygame.display.get_surface() is not None):
            return
        data = self._gl.read_pixels(components=3)
        frame = _pygame.image.frombuffer(data, self._gl.size, "RGB")
        self.screen.blit(_pygame.transform.flip(frame, False, True), (0, 0))

    def _ensure_mesh(self, service: BattleService | None = None) -> None:
        """地形网格惰性构建（mission_terrain pak f32 网格优先，否则逻辑网格）。

        T5-1c-2：pak 网格路径先建真链图集（cement/overlay 键）→ overlay tile
        集平移进裁剪窗作 road 子集（alpha 叠加 pass；quad.cpp:275-291 直源）。"""
        if self._mesh_built:
            return
        atlas = None
        if self.asset_pack is not None and self.mission_terrain is not None:
            atlas = self.asset_pack.mission_terrain_atlas(self.mission_terrain)
        self._terrain_atlas = atlas
        if self.mission_terrain is not None:
            grid = self.mission_terrain.terrain
            crop_row, crop_col = self.mission_crop
            side = min(40, grid.tiles_per_side)  # 逻辑层 MAP_TILES 窗（40 tile = 41 顶点）
            rows_total = len(grid.tiles)
            cols_total = len(grid.tiles[0]) if rows_total else 0
            vertices = np.zeros((side + 1, side + 1), dtype=np.float32)
            for row in range(side + 1):
                for col in range(side + 1):
                    tr = min(crop_row + row, rows_total - 1)
                    tc = min(crop_col + col, cols_total - 1)
                    vertices[row, col] = grid.tiles[tr][tc].elevation
            # 水域/overlay tile 平移进裁剪窗坐标系（窗外丢弃——逻辑层不可达）。
            # mesh 子集约定 = (col, row)（_tile_mask/_water_mask 直源）。
            window_water = frozenset(
                (c - crop_col, r - crop_row)
                for r, c in self._water_tiles
                if 0 <= r - crop_row < side and 0 <= c - crop_col < side
            )
            window_overlay: frozenset[tuple[int, int]] = frozenset()
            if atlas is not None:
                window_overlay = (
                    frozenset(
                        (c - crop_col, r - crop_row)
                        for r, c in atlas.overlay_tiles
                        if 0 <= r - crop_row < side and 0 <= c - crop_col < side
                    )
                    - window_water
                )
            # T5-2 官方阴影 tile 集（quad 主顶点 shadow 旗标直源，(col,row) mesh 约定）
            window_shadow: frozenset[tuple[int, int]] = frozenset(
                (tc - crop_col, tr - crop_row)
                for tr in range(crop_row, min(crop_row + side, rows_total))
                for tc in range(crop_col, min(crop_col + side, cols_total))
                if grid.tiles[tr][tc].shadow
            )
            self._mesh = TerrainMesh.from_world_heights(
                vertices,
                road_tiles=window_overlay,
                water_tiles=window_water,
                base_covers_all=atlas is not None,
                shadow_tiles=window_shadow,
            )
        elif self.elevation is not None:
            self._mesh = TerrainMesh.from_elevation(self.elevation, water_tiles=self._water_tiles)
        elif service is not None and getattr(service, "elevation", None) is not None:
            # 常规战局兜底（无 pak / 无显式 elevation 注入）：逻辑高程网格直源。
            self._mesh = TerrainMesh.from_elevation(service.elevation, water_tiles=self._water_tiles)
        self._mesh_built = True
        self._upload_terrain()
        self._ensure_decorations()

    def _ensure_decorations(self) -> None:
        """静态对象批惰性构建（T5-3：pak 静态对象 → 官方 ASE + TGL 纹理合批）。

        依赖 mesh（height_at 贴地）+ asset pack（TGL/ object2.pak）；无 pak 或
        无 GL 降级跳过（装饰缺失可玩——机甲回退先例）。"""
        if self._decor_built:
            return
        self._decor_built = True
        pack = self.asset_pack
        mesh = self._mesh
        if pack is None or self.mission_terrain is None or mesh is None or self._gl is None:
            return
        from pymc2.presentation.decor3d import build_decoration_batches

        type_table = load_object_types(pack.root / "Data" / "Objects" / "object2.pak")
        side = min(40, self.mission_terrain.terrain.tiles_per_side)
        build = build_decoration_batches(
            pack.root,
            self.mission_terrain,
            type_table,
            self.mission_crop,
            side,
            mesh.height_at,
            destroyed_ids=self._destroyed_sig,  # T5-10 摧毁实例 → dmg mesh 分派
        )
        self._decor_build = build
        if build.batches:
            self._gl.upload_decorations(build.batches)
        if build.shadow_batches:
            self._gl.upload_shadows(build.shadow_batches)

    def _upload_terrain(self) -> None:
        """纹理 + 网格上传（mission_terrain 水域 + fit 参数 + T4-5 渐变）。

        T5-1c-2 真链：底 pass = biome 整图连续 UV（官方 terrainTextures2
        colormap 路线的现役近似）；overlay pass = cement/overlay txm 图集
        alpha 叠加（_ensure_mesh 已缓存 self._terrain_atlas）。"""
        gl = self._gl
        mesh = self._mesh
        if gl is None or mesh is None:
            return
        grass, road, water_frames, uv_per_tile, uv_origin = self._terrain_textures()
        plane = self._water_plane_z()
        depth_px = self._water_alpha_depth_px()
        levels = self._water_alpha_levels()
        atlas = self._terrain_atlas
        # T6-1 地形影采样分域：官方 pak 会话（burnin 已烘焙官方影）关采样——
        # 实时影叠加破坏 T5-11 官方观感（实测大面积过暗）；程序化地形开启。
        terrain_shadow = self.mission_terrain is None
        if atlas is not None and mesh.tile_count(road=True):
            self.terrain_atlas_active = True
            gl.upload_terrain(
                mesh,
                grass,
                road,
                water_surfaces=water_frames,
                water_plane_z=plane,
                water_alpha_depth_px=depth_px,
                water_alpha_levels=levels,
                grass_continuous=True,
                grass_uv_per_tile=uv_per_tile,
                grass_uv_origin=uv_origin,
                atlas_surface=atlas.surface,
                uv_rects=(None, self._atlas_uv_rects(atlas)),
                road_alpha=True,
                terrain_shadow_sampling=terrain_shadow,
            )
        else:
            gl.upload_terrain(
                mesh,
                grass,
                road,
                water_surfaces=water_frames,
                water_plane_z=plane,
                water_alpha_depth_px=depth_px,
                water_alpha_levels=levels,
                grass_continuous=True,
                grass_uv_per_tile=uv_per_tile,
                grass_uv_origin=uv_origin,
                terrain_shadow_sampling=terrain_shadow,
            )

    def _atlas_uv_rects(self, atlas: TerrainAtlas) -> np.ndarray:
        """mesh overlay tile 序（road=True 子集）→ per-tile 图集 UV 矩形。

        pak 顶点（crop 平移钳制同 _ensure_mesh）→ 四角 terrainType 打包
        typeInfo + v1 overlay → atlas.uv_by_key 直查（构建器保证全键命中）。"""
        assert self.mission_terrain is not None and self._mesh is not None
        grid = self.mission_terrain.terrain
        crop_row, crop_col = self.mission_crop
        rows_total, cols_total = len(grid.tiles), len(grid.tiles[0])
        rows, cols = np.nonzero(self._mesh._tile_mask(road=True))  # noqa: SLF001 — 同模块渲染层内聚
        rects = np.empty((len(rows), 4), dtype=np.float32)
        for index, (row, col) in enumerate(zip(rows.tolist(), cols.tolist(), strict=True)):
            tr = min(crop_row + row, rows_total - 1)
            tc = min(crop_col + col, cols_total - 1)
            br = min(crop_row + row + 1, rows_total - 1)
            bc = min(crop_col + col + 1, cols_total - 1)
            v1, v2 = grid.tiles[tr][tc], grid.tiles[tr][bc]
            v3, v4 = grid.tiles[br][bc], grid.tiles[br][tc]
            type_info = (
                (v1.terrain_type or 0)
                + ((v2.terrain_type or 0) << 8)
                + ((v3.terrain_type or 0) << 16)
                + ((v4.terrain_type or 0) << 24)
            )
            overlay = (v1.texture_id >> 16) & 0xFFFF if v1.texture_id is not None else 0xFFFF
            rects[index] = atlas.uv_by_key[(type_info, overlay)]
        return rects

    def _terrain_textures(self) -> tuple[object, object, tuple[object, ...], float, tuple[float, float]]:
        """地块纹理源（T5-11：mission burnin colormap 全图优先 → biome sheet 近似
        → 程序化纯色回退）+ base UV 步长/原点（burnin = 全图 1/tiles_per_side
        + crop 偏移；biome = 0.125 每 8 tile 重复）。"""
        pack = self.asset_pack
        burnin = pack.mission_burnin(self.mission_name) if pack is not None and self.mission_name else None
        if pack is None:
            return (
                self._solid_surface(_FALLBACK_GRASS),
                self._solid_surface(_FALLBACK_ROAD),
                (self._solid_surface((50, 90, 150)),) * 4,
                0.125,
                (0.0, 0.0),
            )
        sheet = pack.biome_sheet("grass")
        # T5-1b：草地 = biome sheet 整图（1024px 连续源）+ 整图连续 UV——每 tile
        # 平铺单裁块的网格拼缝消除（原版大区块连续纹理观感；真链 txm 资产到位后切换）。
        # T5-11：burnin 全图（官方 colormap 真源，含烧入影/光照）→ 全图 UV 口径
        # （每 tile 1/tiles_per_side + crop 偏移原点）；无 burnin → biome sheet 近似。
        if burnin is not None and self.mission_terrain is not None:
            tiles_full = self.mission_terrain.terrain.tiles_per_side
            crop_row, crop_col = self.mission_crop
            return (
                burnin,
                pack._ground_tiles.get("cement_1") or self._solid_surface(_FALLBACK_ROAD),
                tuple(pack.ground_pool("water")[:4]) or (self._solid_surface((50, 90, 150)),) * 4,
                1.0 / float(tiles_full),
                (crop_col / float(tiles_full), crop_row / float(tiles_full)),
            )
        grass = sheet if sheet is not None else self._solid_surface(_FALLBACK_GRASS)
        road = pack._ground_tiles.get("cement_1") or self._solid_surface(_FALLBACK_ROAD)
        water = tuple(pack.ground_pool("water")[:4])
        if not water:
            water = (self._solid_surface((50, 90, 150)),) * 4
        return grass, road, water, 0.125, (0.0, 0.0)

    @staticmethod
    def _solid_surface(color: tuple[int, int, int]) -> pygame.Surface:
        surface = pygame.Surface((TERRAIN_TILE_PX, TERRAIN_TILE_PX))
        surface.fill(color)
        return surface

    def _water_plane_z(self) -> float:
        """水面平面高（px）：fit elevation_wu ×WU_TO_PX（T5-9 考证留痕）。

        quad.cpp:459/2073 官方判据 elevation 与 waterElevation **同域直比**——
        mesh.heights = 顶点高 wu ×WU_TO_PX（from_world_heights 同式），水面平面
        同域换算（m04 实测自洽：plane 12.5px / 岸滩 12.8px / 深水 −37.5px，
        三档渐变带 elev 35..50 缓坡域完整分布）。
        无 fit → 水域 tile 最高角 + 2px（近似水面略高于水床——留痕口径）。"""
        params = self.water_params
        if params is not None:
            return params.elevation_wu * WU_TO_PX
        if self._mesh is not None and self._water_tiles:
            rows = [r for r, _c in self._water_tiles]
            cols = [c for _r, c in self._water_tiles]
            top = float(
                max(
                    self._mesh.heights[r, c]
                    for r, c in zip(rows, cols, strict=True)
                    if 0 <= r < self._mesh.heights.shape[0] - 1 and 0 <= c < self._mesh.heights.shape[1] - 1
                )
            )
            return top + 2.0
        return 0.0

    def _water_alpha_depth_px(self) -> float:
        """岸线 alpha 渐变深度（px）：fit alphaDepth 与 elevation 同域（quad.cpp:2073
        直接相减）→ ×WU_TO_PX 同 heights 口径（m04 alphaDepth=15 wu = 3.75px
        渐变深度——缓坡岸滩三档完整分布；T5-9 考证确认原换算，packed dword
        alpha 直读爆炸才是无渐变根因）。"""
        params = self.water_params
        return params.alpha_depth_wu * WU_TO_PX if params is not None else 0.0

    def _water_alpha_levels(self) -> tuple[float, float, float]:
        """三档 alpha → 0..1（T5-9：alpha_*_u8 已在 load_mission_water 归一化——
        旧直读 packed dword /255 爆炸值 clamp 全 1.0 = 岸线无渐变根因之一）。"""
        params = self.water_params
        if params is None:
            return (63.0 / 255.0, 175.0 / 255.0, 1.0)
        return (params.alpha_shallow_u8 / 255.0, params.alpha_middle_u8 / 255.0, params.alpha_deep_u8 / 255.0)

    def _render_water(self, gl: GLScene) -> None:
        """水面 pass（无水域 tile 零操作——_water batch None）。"""
        if gl._water is None or self._mesh is None:
            return
        params = self.water_params
        freq = params.frequency if params is not None else 4.0
        amp = params.amplitude_wu if params is not None else 10.0
        plane = self._water_plane_z()
        plane_z, wave = water_wave_z(
            elevation_wu=plane * 4.0,  # px → wu（water_wave_z 内部 ×0.25 还原）
            frequency=freq,
            amplitude_wu=amp,
            elapsed_s=self._water_frame_clock_ms / 1000.0,
        )
        frame = int(self._water_frame_clock_ms / _WALK_PHASE_MS)
        gl.render_water(self._camera, plane_z=plane_z, wave_z=wave, frame=frame)

    def _unit_render_pos(self, service: BattleService, unit: Unit) -> tuple[float, float]:
        """W13 插值渲染位：lerp(prev, cur, alpha)——固定步长模拟 + 高刷新率渲染
        解耦的平滑呈现（快照缺省/alpha>=1 恒等直通存量口径）。"""
        alpha = self._render_alpha
        prev = service.prev_mech_positions.get(unit.id)
        if prev is None or alpha >= 1.0:
            return (unit.x, unit.y)
        px, py = prev
        return (px + (unit.x - px) * alpha, py + (unit.y - py) * alpha)

    def _render_mechs(self, gl: GLScene, service: BattleService, selected: set[str]) -> None:
        """机甲直绘：moving → walk 相位组，静止 → 静态网格（T4-4 两态）。

        T5-4：载具/炮塔同管线（unit kind → UNIT_SPRITE_NAMES stem 回退链——
        炮塔 unit id 是通用编号 turret-N，外观 stem 全靠 kind 分派）。"""
        for unit in sorted(service.mechs.values(), key=lambda m: m.y):
            kind = type(unit).__name__.lower()
            entry = self._mech_meshes(unit.id, kind=kind)
            if entry is None:
                continue
            static_mesh, walk_meshes, texture = entry
            if texture is None:
                continue
            moving = getattr(unit, "move_target", None) is not None
            knock_p = getattr(unit, "knockdown_progress", None)  # F-D 击倒进度（float | None）
            knocked = isinstance(knock_p, float)
            pulse = getattr(unit, "hit_pulse_s", 0.0)  # F-D 受击方向脉冲
            hit_dir = str(getattr(unit, "hit_dir", "back"))
            pitch_deg, roll_deg = _gesture_pose(knock_p if knocked else None, pulse if pulse > 0.0 else 0.0, hit_dir)
            if knocked:
                mesh = static_mesh  # 倒地期不走 walk 相位（冻结语义渲染侧收口）
            elif moving and walk_meshes:
                phase = int(self._walk_clock_ms / _WALK_PHASE_MS) % WALK_PHASE_COUNT
                mesh = walk_meshes[phase]
            else:
                mesh = static_mesh
            gl.upload_mech(mesh, texture)
            rx, ry = self._unit_render_pos(service, unit)  # W13 插值位（贴地高度同步插值口径）
            z = 0.5
            if self._mesh is not None:
                z = self._mesh.height_at(rx, ry) + 0.5
            heading_deg = int(getattr(unit, "heading", 0)) * (360.0 / 16.0)
            gl.render_mech(self._camera, (rx, ry), heading_deg=heading_deg, z=z, pitch_deg=pitch_deg, roll_deg=roll_deg)

    def _render_mech_shadows(self, gl: GLScene, service: BattleService) -> None:
        """机甲物影逐帧批（T5-7：官方 mechShape->RenderShadows——mech3d.cpp:2848
        自身网格 Blinn 投射同物影链；网格选取/朝向与 _render_mechs 全同口径）。"""
        if self._mesh is None:
            return
        from pymc2.presentation.decor3d import _merge_shadow_instances
        from pymc2.presentation.scene3d import TERRAIN_LIGHT_DIR

        batches = []
        for unit in sorted(service.mechs.values(), key=lambda m: m.y):
            kind = type(unit).__name__.lower()
            entry = self._mech_meshes(unit.id, kind=kind)
            if entry is None:
                continue
            static_mesh, walk_meshes, texture = entry
            if texture is None:
                continue
            moving = getattr(unit, "move_target", None) is not None
            if moving and walk_meshes:
                phase = int(self._walk_clock_ms / _WALK_PHASE_MS) % WALK_PHASE_COUNT
                mesh = walk_meshes[phase]
            else:
                mesh = static_mesh
            heading_deg = int(getattr(unit, "heading", 0)) * (360.0 / 16.0)
            rx, ry = self._unit_render_pos(service, unit)  # W13 插值位（影子随本体平滑）
            batches.append(
                _merge_shadow_instances(
                    mesh,
                    cast("pygame.Surface", texture),  # _mech_meshes 第三元 object 注记（实为 Surface）
                    [(rx, ry, heading_deg)],
                    self._mesh.height_at,
                    TERRAIN_LIGHT_DIR,
                    height_many=self._mesh.height_at_many,
                )
            )
        gl.render_mech_shadows(self._camera, tuple(batches))

    def _render_particles(self, gl: GLScene) -> None:
        """粒子 → billboard（贴地 +6px 抬升；fade_marker 贴地 +2）。"""
        fx = self._fx
        if fx is None:
            return
        pool: ParticlePool | None = getattr(fx, "pool", None)
        if pool is None:
            return
        from pymc2.presentation.particles import PARTICLE_COLORS

        if self._mesh is None:
            return
        for index in range(pool.count):
            color = PARTICLE_COLORS.get(pool.kind[index])
            if color is None:
                continue
            x, y = pool.x[index], pool.y[index]
            lift = 2.0 if pool.kind[index] == "fade_marker" else 6.0
            z = self._mesh.height_at(x, y) + lift
            fade = max(0.2, pool.life[index] / max(pool.max_life[index], 1e-6))
            rgb = tuple(channel / 255.0 for channel in color)
            billboard = (rgb[0], rgb[1], rgb[2], fade)
            gl.render_billboard(self._camera, (x, y, z), size_px=max(pool.size[index], 3.0), color=billboard)

    def _render_fallback(self, service: BattleService) -> None:
        """GL 不可用回退：程序化方块（可玩性保底——永不抛错口径）。"""
        self.screen.fill((16, 25, 14))
        scale = self.size[0] / 1280.0
        for unit in service.mechs.values():
            x = int(unit.x * scale)
            y = int(unit.y * scale)
            color = (60, 200, 90) if unit.faction.value == 0 else (200, 60, 60)
            pygame.draw.rect(self.screen, color, (x - 12, y - 12, 24, 24))

    def _render_overlays(
        self,
        service: BattleService,
        cam_x: float,
        cam_y: float,
        drag_rect: tuple[float, float, float, float] | None,
        selected: set[str],
        show_hints: bool,
        mission_id: str | None,
        requisition_points: int | None,
        paused: bool,
    ) -> None:
        """2D 叠加合成（HUD 底板/选中环/拖框/提示）→ NDC pass（GL 纹理上传）。"""
        if self._gl is None:
            return
        overlay = pygame.Surface(self.size, pygame.SRCALPHA)
        overlay.fill((0, 0, 0, 0))
        pygame.draw.rect(overlay, _HUD_BAR, pygame.Rect(0, self.size[1] - _HUD_BAR_H, self.size[0], _HUD_BAR_H))
        pygame.draw.rect(overlay, _HUD_TOP, pygame.Rect(0, 0, self.size[0], _HUD_TOP_H))
        hint = f"[PyMC2 3D] {'PAUSED ' if paused else ''}{mission_id or ''} SEL:{len(selected)}"
        if self._time_scale != 1.0:  # T6-3：非原速显示倍速（变速观感提示）
            hint = f"{hint} {self._time_scale:g}x"
        self._draw_text(overlay, hint, (8, 8))
        if requisition_points is not None:
            from pymc2.services.campaign_state import C_BILLS

            self._draw_text(overlay, f"{C_BILLS}: {requisition_points}", (self.size[0] - 150, 8))
        if show_hints:
            # R4 Mac 人体工学文案：OPTION/右键拖拽旋转 + 触控板滚动缩放
            self._draw_text(
                overlay,
                "SHIFT+ARROWS rotate/tilt  SCROLL/+-- zoom  RIGHT/OPTION-DRAG rotate",
                (8, self.size[1] - _HUD_BAR_H + 8),
            )
        # 选中环：单位世界位投影 → 屏幕圆（z=地面高 +0.5）
        if self._mesh is not None:
            for unit in service.mechs.values():
                if unit.id not in selected:
                    continue
                sx, sy = self.world_to_screen(
                    unit.x, unit.y, cam_x, cam_y, z=self._mesh.height_at(unit.x, unit.y) + 0.5
                )
                pygame.draw.circle(overlay, (120, 220, 120, 255), (sx, sy), 26, 2)
        if drag_rect is not None:
            # R5 选择框修复：入参 = 世界坐标（main 传 drag_start/current）——
            # true3d 世界≠屏幕，须投影后按屏幕矩形绘制（顶视存量=恒等不受影响）；
            # 框选判定同步走屏幕空间（main._finish_selection_drag R5 留痕）。
            x0, y0, x1, y1 = drag_rect
            sx0, sy0 = self.world_to_screen(x0, y0, cam_x, cam_y)
            sx1, sy1 = self.world_to_screen(x1, y1, cam_x, cam_y)
            pygame.draw.rect(
                overlay,
                (120, 220, 120, 200),
                pygame.Rect(min(sx0, sx1), min(sy0, sy1), abs(sx1 - sx0), abs(sy1 - sy0)),
                2,
            )
        self._draw_minimap(service, cam_x, cam_y, overlay)
        self._gl.upload_hud(overlay)
        self._gl.render_hud()

    def _draw_minimap(self, service: BattleService, cam_x: float, cam_y: float, overlay: pygame.Surface) -> None:
        """R10-② 用户反馈「下方没有缩略图」：3D HUD 补战术 minimap（2D TACMAP 同链
        ——draw_minimap_overlay 复用：视野框/单位点/雷达三态/目标星标；底图程序化
        高程烘焙按 service 身份缓存）。位置 = HUD 条上方左下（2D 程序化布局同款）。"""
        if self._minimap_base is None or self._minimap_service_key != id(service):
            self._minimap_base = _bake_minimap_from_elevation(service)
            self._minimap_service_key = id(service)
        width, height = self.size
        corners = [
            self.screen_to_world(float(sx), float(sy), cam_x, cam_y)
            for sx, sy in ((0, 0), (width, 0), (width, height), (0, height))
        ]
        target = None
        for uid in service.selected_ids:
            mech = service.get(uid)
            if mech is not None and mech.attack_target_id is not None:
                candidate = service.get(mech.attack_target_id)
                if candidate is not None and candidate.alive:
                    target = candidate
                    break
        sensor_states = detect(service, self.sensor_radius_tiles) if self.sensor_radius_tiles is not None else None
        draw_minimap_overlay(
            overlay,
            origin=(8, height - 56 - MINIMAP_SIZE_PX),
            base=self._minimap_base,
            viewport_corners_world=corners,
            units=list(service.mechs.values()),
            target=target,
            sensor_states=sensor_states,
            sensor_radius_tiles=self.sensor_radius_tiles,
        )

    def draw_settlement_overlay(self, title: str, lines: Sequence[str]) -> None:
        """任务结算遮罩（Renderer.draw_settlement_overlay 同语义）：半透明黑底 +
        居中标题/摘要行 → HUD NDC pass（GL 窗口面不接纳 blit——T4-1 口径）。"""
        gl = self._gl
        if gl is None:
            # 程序化回退路径：直接画 screen（无 GL 上下文，pygame 常规面）。
            self.screen.fill((0, 0, 0))
            return
        overlay = pygame.Surface(self.size, pygame.SRCALPHA)
        overlay.fill((0, 0, 0, 180))
        self._draw_text(overlay, title, (self.size[0] // 2 - 60, self.size[1] // 2 - 40))
        for index, line in enumerate(lines):
            self._draw_text(overlay, line, (self.size[0] // 2 - 120, self.size[1] // 2 - 10 + index * 22))
        gl.upload_hud(overlay)
        gl.render_hud()

    @staticmethod
    def _draw_text(surface: pygame.Surface, text: str, pos: tuple[int, int]) -> None:
        """HUD 文本（pygame 内建字体——CI 无系统字体环境可用）。"""
        if not pygame.font.get_init():
            pygame.font.init()
        font = pygame.font.Font(None, 18)
        surface.blit(font.render(text, True, (200, 210, 190)), pos)

    def water_frame(self) -> int:
        """水面纹理帧索引（2D water_frame 同语义测试锚）。"""
        return int(self._water_frame_clock_ms / _WALK_PHASE_MS)

    def walk_phase(self) -> int:
        """walk 相位索引（WalkPhaseClock 换算；测试锚）。"""
        return int(self._walk_clock_ms / _WALK_PHASE_MS) % WALK_PHASE_COUNT
