"""本地 MechCommander 2 资产加载管线（可选注入，未加载时全程序化绘制）。

许可红线（微软 2006 Shared Source 许可，务必遵守）：
- MC2 原版资产**仅限用户本机加载**用于学习与开发验证；
- **不打包进 PyMC2 仓库、不再分发、不用于任何商业用途**；
- 仓库内只允许测试用自造 TGA fixture（PIL 现场生成），任何真实 MC2 资产零入库。

资产格式（已对照官方 Shared Source 勘明）：
- ``Data/TGL/256/*.tga`` / ``Data/TGL/128/*.tga``：对象精灵（约 2300 张，256 优先取高清版），
  含机甲精灵与 ``A_*`` 环境物件精灵（真 alpha 抠图）；
- ``Data/Art/MCL_MC_{MadCat,Thor,UrbanMech,Jaegermech}_{A,B}.tga``：机甲立绘；
- ``Data/Art/MCUI_*.tga``：UI 图集（Wave V3）——底部面板框架部件的 UV 取块源；
- ``Data/Art/buttonlayout1280.fit``：in-game UI 布局定义（FITini 文本，Wave V3）——
  ``[Statics]`` 部件定位（画布坐标 + 图集 UV 取块）与 ``[ResourcePoints]/[HelpText]``
  文本槽位；只解析面板渲染消费的段落，按钮/图标段落不解析（无点击交互语义）；
- ``Data/Textures/64/*.tga``：地面基础纹理（Wave V1）——**alpha 通道是高光/细节
  通道而非透明度**（Water_ocean 全 0、Detail 系列约 48，均非抠图），加载时强制
  置不透明，否则按 alpha 合成会近全黑；
- ``Data/Textures/Defaults/*.tga``：官方缺省水面族（V11 扫描扩展，同 64 的 opaque
  语义）——Water_{Ocean,Lake,Desert,Stormy} 入 water 族池；Mine/Wake/feet 等杂项
  不命中任何族仅入索引不进池；
- ``Data/Textures/Random_Maps/*.jpg``：随机地图生物群系整图（V11 地表观感主来源，
  1536² JPEG）——按固定 4×4 网格确定性派生 128px tile 帧进地表族池（草=Forest、
  泥=Desert、岩=Volcanic/Lunar/Tundra），不落盘派生产物；
- ``Data/Textures/64Overlays/*.tga``：道路/覆盖瓦片序列（Wave V1）——alpha 是
  形状蒙版（路体外 ≤140 软边、路体外 0），按原生 alpha 合成；
- ``Data/Objects/*.fit``：机甲/物体定义（FITini 文本，由 ``fit_parser`` 独立解析，
  本模块不自动扫描——项目机甲 id 体系与 .fit Name 不同名）。

匹配链：索引键为小写文件名 stem；resolve 按精确 stem → stem 包含关系
（"awesome" 命中 "awesome1"、"madcat" 命中 "mcl_mc_madcat_a"，大小写不敏感）→ None
（渲染层回退程序化色块）。root 不存在 / 无 Data 目录 / 扫描零命中 → ``load`` 返回 None，
调用方优雅降级，渲染输出与未加载状态完全一致。

Wave V1/V11 地形合成接口：
- ``ground_pool(terrain_kind)``：V11 起按族分类（grass/dirt/rock/water/cement，
  ``GROUND_FAMILY_KEYWORDS`` 命名规则驱动）——grass=Random_Maps Forest 派生帧、
  dirt=Desert 派生帧、rock=Volcanic/Lunar/Tundra 派生帧、water=Water 系列、
  road=64Overlays 的 2lanedirt 序列（按帧号排序）；缺族回退 detail 系列（旧缓存
  行为兼容），Cement 城镇地形不对外暴露；``resolve_ground(terrain_kind, seed)`` 按
  seed 取模选帧（同 seed 同结果，帧内确定性）；Water 仅留接口不接渲染；
- ``resolve_environment(kind)``：``A_*`` 物件精灵，kind 经别名表（tree/jungle_tree/
  greenhouse/mech_wreck 等）→ ``_x``/``_dam`` 后缀派生 Dam/X 摧毁变体 → 包含匹配；
- 机甲 ``resolve_mech_sprite`` 匹配链零改动；damaged=True 时派生 dam/x 变体 stem
  （Wave V2，未命中回退基名——官方真资产无机甲受损静态 TGA）。

默认根目录（用户反馈：去掉路径门槛）：``default_pack_root()`` 按
env ``PYMC2_MC2_ASSETS`` → ``~/.pymc2/mc2-assets`` 顺序探测候选（其余不做），
存在且 ``load`` 非 None 即用。缓存目录若为 git 仓库（含 .git）无碍——load 只扫
Data/TGL、Data/Art、Data/Textures 五个子目录，仓库根的 .git 等元数据不进入扫描。
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pygame
from PIL import Image

from pymc2.infrastructure.ase_parser import AseParseError, AseScene, parse_ase
from pymc2.infrastructure.mc2_fx import FxLibrary, FxParseError, parse_fx_library
from pymc2.infrastructure.mesh_render import (
    HEADING_STEPS,
    WALK_PHASE_COUNT,
    bake_walk_mesh_phases,
    nearest_heading_frame,
    render_heading_frames,
)

if TYPE_CHECKING:
    from pymc2.infrastructure.campaign_fit import CampaignDef
    from pymc2.infrastructure.mission_pak import MissionTerrain

# 扫描目录（相对 Data/）：256 精灵优先于 128（同 stem 保留先命中者），Art 立绘兜底；
# Textures/64 地面基础纹理 + Textures/Defaults 缺省水面族 + Textures/Random_Maps
# 生物群系整图（V11 地表族池）+ Textures/64Overlays 道路覆盖序列（Wave V1 地形合成）。
SPRITE_DIR_256 = Path("TGL/256")
SPRITE_DIR_128 = Path("TGL/128")
ART_DIR = Path("Art")
GROUND_DIR = Path("Textures/64")
DEFAULTS_DIR = Path("Textures/Defaults")
BIOME_DIR = Path("Textures/Random_Maps")
OVERLAY_DIR = Path("Textures/64Overlays")

# 默认资产根探测：环境变量优先，其次本机缓存目录（稀疏 checkout 由用户自行放置）。
ASSETS_ENV_VAR = "PYMC2_MC2_ASSETS"
CACHE_ASSETS_SUBPATH = Path(".pymc2") / "mc2-assets"

# 项目机甲模板 → MC2 精灵名（小写 stem，可调）：渲染层以 mech.id 作为 chassis_kind 查询。
# 未登记的 id 先剥尾部编号回退模板前缀（px-03 → px），仍无命中则按原样进匹配链。
CHASSIS_SPRITE_NAMES: dict[str, str] = {
    "px-01": "werewolf",  # R12-A 官方 mc2_01 玩家 lance（Werewolf.ase 在册）
    "px-02": "bushwacker",  # Bushwacker.ase 在册
    "px-03": "bushwacker",
    "px": "madcat",  # M5 hire 产出的 px-04+ 统一回退 MadCat
    "ex": "urbanmech",
}

_ID_SUFFIX_RE = re.compile(r"-?\d+$")

# V11 地表纹理族分类（关键词首命中归族，来源勘测见 docs/V11_GROUND_POOL_DESIGN_20261121.md
# §2/§4）：Random_Maps 生物群系整图 + Defaults 水面 + 64 的 Cement/Water 按官方命名族
# 写死；Cement 城镇地形族分类后仍不对外暴露（ground_pool 恒空池，V2+ 再接）。
GROUND_FAMILY_KEYWORDS: tuple[tuple[str, str], ...] = (
    # water 首位：Defaults/Water_Desert.tga（官方沙漠水面）不得被 dirt 的 desert 误收
    ("water", "water"),
    ("grass", "forest"),
    ("dirt", "desert"),
    ("rock", "volcanic"),
    ("rock", "lunar"),
    ("rock", "tundra"),
    ("cement", "cement"),
)
# 旧缓存回退族：Detail_10000~40000（官方 detail 噪声叠加层，V1 起 grass 池成员）。
# startswith 精确前缀，"default_detail" 等含 detail 子串的杂项不误入。
LEGACY_GROUND_PREFIX = "detail"
ROAD_SEQUENCE_PREFIX = "2lanedirt"
GROUND_TERRAIN_KINDS = ("grass", "dirt", "rock", "road", "water")

# 生物群系整图 → 地表 tile 帧派生参数（确定性，无随机数）：4×4 网格均匀取样，
# 帧边长 ≤128px（1536² 整图 → 16 帧 128px；小图按比例缩格）。
BIOME_FRAME_GRID = 4
BIOME_FRAME_MAX_PX = 128

# 道路覆盖序列 stem 解析：小写 stem = 前缀 + 帧号（如 2lanedirt0003）。
_OVERLAY_STEM_RE = re.compile(r"^(.+?)(\d+)$")

# 环境物件 kind → 精灵 stem 别名（小写）。A_GreenHouse 官方缺卡片，greenhouse 直指
# 受损变体 A_GreenHouseDam；X/Dam 摧毁变体本波只暴露接口不接渲染（V2 做）。
ENVIRONMENT_ALIASES: dict[str, str] = {
    "tree": "a_pine&palm",
    "jungle_tree": "a_jungletreea",
    "jungle_tree_b": "a_jungletreeb",
    "dead_tree": "a_deadtreesl1",
    "greenhouse": "a_greenhousedam",
    "mech_wreck": "a_mechdam",
}
# 摧毁/受损变体后缀：kind 以 _x/_dam 结尾时派生「基名+后缀」与「基名本身」两个候选
# （a_pine&palm + x → a_pine&palmx；a_greenhouse + dam → a_greenhousedam）。
ENVIRONMENT_VARIANT_SUFFIXES = ("_x", "_dam")

# Wave V2 机甲受损变体：damaged=True 时按候选名直拼变体词派生（madcat → madcatdam /
# madcatx，对齐 A_* 物件 X/Dam 命名约定）。远端官方资产无机甲受损静态 TGA（受损外观
# 走 .ase 动画，见 docs/V2_DESIGN_20261119.md §1.1），派生命中依赖 fixture/未来资产，
# 未命中回退基名候选链（渲染输出与现状一致）。
MECH_DAMAGED_VARIANT_WORDS = ("dam", "x")

# B6 购买屏机甲立绘（MechLabScreen.cpp:289-311 直源）：立绘键 = 变体 FileName
# stem → Data/Art/MCL_MC_{stem}_{pose}.tga（A=待机姿态 statics 50、B=第二姿态
# statics 51-53；CharLower 归一 → 索引小写 stem）。A 优先，B 兜底。
MECH_ARTWORK_POSES = ("a", "b")

# P2 单位谱系（docs/P2_DESIGN_20261121.md §5）：kind → MC2 精灵 stem（小写）。
# vehicle 实测命中 Data/TGL/128/Storm.tga（TankG.fit ObjectTypeNum=3、
# AppearanceName='storm'，受损变体 StormDam 同名派生）；turret 指向官方作战炮塔
# 外观名（仅 .ase 动画外观、无静态 TGA → 恒未命中 → 程序化回退，P4 .ase 接入后自然命中）。
UNIT_SPRITE_NAMES: dict[str, str] = {
    "vehicle": "storm",
    "turret": "mediumautocannonturret",
}

# P4 机甲 8 朝向帧：Data/TGL/<Stem>.ase（3DSMAX ASCII 场景，文件名与 AppearanceName/
# 精灵 stem 同名）经 mesh_render 预渲染 8 朝向（0=北顺时针 45°/步）。纹理取索引内
# ``stem+"rgb"`` 静态卡（如 MadcatRGB.tga）按面 UV 采样着色；帧原生画布 128px
# （对齐官方卡分辨率），渲染层按格子尺寸 smoothscale。
ASE_DIR = Path("TGL")
ASE_FRAME_CANVAS_PX = 128
MECH_ASE_TEXTURE_SUFFIX = "rgb"
# W5 行走动画：walk stem 命名 = 静态 stem + 后缀；烘焙 stem 上限（内存预算，D7）。
ASE_WALK_STEM_SUFFIX = "walk"
# A3 官方 gesture 轨迹后缀（mech.h:97-122 gesture 表 + 资产命名实证 Madcat* 系列）：
# 轻击四向（WALK_HIT_B/F 语义）、倒地双向、起身双向——统一走 gesture 烘焙管线
# （_ase_gesture_phase_set，fallforward 管线泛化同构）。
ASE_FALL_FORWARD_SUFFIX = "fallforward"  # T-C1：官方前向倒地 stem（Backward 随 A3 接通）
ASE_FALL_BACKWARD_SUFFIX = "fallbackward"  # 资产实证 MadcatFallBackward.ase
ASE_GETUP_FRONT_SUFFIX = "getupfront"  # mech.h:120 GETUP（从 FallForward 起身）
ASE_GETUP_BACK_SUFFIX = "getupback"
ASE_HIT_SUFFIX_BY_DIR = {  # register_hit hit_dir 四象限 → Hit 轨迹 stem 后缀
    "front": "hitfront",
    "back": "hitback",
    "left": "hitleft",
    "right": "hitright",
}
# W5 fall 方向官方直源（mech.cpp:4822-4825）：被背面打（hitFromBehind）→
# FALLEN_FORWARD（被推前倒）、被正面打 → FALLEN_BACKWARD；左右官方随机 50/50
# （RandomNumber(2) 缺省分支）→ fallforward 近似。GETUP 链随 fall 对齐
# （mech.h:120 GETUP = 从 FallForward 起身；FallBackward 走 getupback）。
ASE_FALL_SUFFIX_BY_DIR = {"front": "fallbackward", "left": "fallforward", "right": "fallforward", "back": "fallforward"}
ASE_GETUP_SUFFIX_BY_DIR = {"front": "getupback", "left": "getupfront", "right": "getupfront", "back": "getupfront"}
ASE_GESTURE_MAX_STEMS = 8  # A3 gesture 族独立 stem 预算（hit4+fall2+getup2 与 walk 预算隔离——D7）
ASE_WALK_MAX_STEMS = 8

# Wave V3 UI 面板：buttonlayout1280.fit（相对 Data/ 的布局定义路径）与解析参数。
# 官方布局设计画布 1024×768（[HiresOffsets] 在 1280 宽屏下 x+128 居中、底边锚定）。
BUTTON_LAYOUT_FIT_RELPATH = Path("Art/buttonlayout1280.fit")
# V5 装配 Lab 屏：mcl_mc.fit（MechLabScreen.cpp:109 直源——官方 800×600 机库准备屏，
# Static0..46 图集铺底 + Button0=cancel/Button1=accept + 26 Rects 槽位区）。
LAB_LAYOUT_FIT_RELPATH = Path("Art/mcl_mc.fit")
# V5b 主菜单/任务简报：mcl_mm.fit / mcl_mn.fit（MissionBegin.cpp:226/262 直源）。
MAIN_MENU_FIT_RELPATH = Path("Art/mcl_mm.fit")
BRIEFING_FIT_RELPATH = Path("Art/mcl_mn.fit")
# V5c 任务选择/机库/驾驶员/购买（MissionBegin.cpp:246/276/302/324 直源；前缀泛化消费）。
MISSION_SELECT_FIT_RELPATH = Path("Art/MCL_CM_Layout.fit")
MECH_BAY_FIT_RELPATH = Path("Art/MCL_MB_Layout.fit")
PILOT_READY_FIT_RELPATH = Path("Art/MCL_PR_Layout.fit")
PURCHASE_FIT_RELPATH = Path("Art/mcl_m$.fit")
SALVAGE_FIT_RELPATH = Path("Art/MCUI_MR_Layout.fit")  # B3：结算/打捞屏（MissionResults.cpp:53-66 直源）
LOADING_SCREEN_FIT_RELPATH = Path(
    "Art/mcl_loadingscreen.fit"
)  # C1：载入屏（LoadScreenWrapper::changeRes :116-123 直源）
OPTIONS_FIT_RELPATH = Path("Art/mcl_options.fit")  # C2：选项屏（OptionsScreenWrapper.cpp:36 直源）
MECHLOPEDIA_FIT_RELPATH = Path("Art/mcl_en.fit")  # C3：百科主屏（Mechlopedia.cpp:55 直源）
SPLASH_FIT_RELPATH = Path("Art/mcl_splashscreenintro.fit")  # C4：开场 splash（MainMenu.cpp:56 SplashIntro::init 直源）
_FIT_UNPARSED = object()  # fit 布局缓存哨兵（None=已解析但零结果）
# fit 键值统一类型（B1：b 布尔前缀入档——bool 运行时是 int 子类，值面兼容 l/f/st）。
FitValue = int | float | str
_BUTTON_SECTION_RE = re.compile(r"^\[(\w+)\]")
_BUTTON_ENTRY_RE = re.compile(
    r"^([a-z]{1,2})\s+(\w+)\s*=\s*(.*)$"
)  # 波3：扩 ul/uc（weaponbolt BoltProjectileData 官方字段）
_BUTTON_STATIC_PREFIX = "Static"
_BUTTON_PREFIX = "Button"  # H1 命令按钮段（官方 Button0..N——UNormal UV 正常态直绘）
# 波3：PyMC2 武器 id → 官方弹色件（Data/Objects [BoltProjectileData] RGB 真值件——
# ac5/ac10/ac20 同族取 ac10；RGB 全 0 件（LASER/mg 等）与激光系调色板索引件（ppc）
# 不映射——挂起留痕见 weapon_bolt_colors）。
_BOLT_FIT_BY_WEAPON: dict[str, str] = {
    "ac": "ac10",
    "autocannon": "ac10",
    "ac10": "ac10",  # R12-A：px-03 直接以 ac10 为武器 id（W4 几何链直通）
    "gauss": "gauss",
    "lrm": "lrm",
    "srm": "srm",
}
_TAB_RECT_PREFIX = "TabRect"  # H1 三页签高亮区（官方 TabRect0..2 直源——H5 页签消费）
_DROPTEAM_FIRST = "Static10"  # 首个 dropteam palette（选中机甲槽位锚点）
_DROPTEAM_SECOND = "Static11"  # 相邻槽位（推算 stride）

# T-C4 官方光标：cursors.fit（相对 Data/）目标点光标段 + 图集色键口径。
# 官方 12 个 Cursors1-6[a].tga 图集透明用洋红色键（RGB 255,0,255，alpha 通道全 0
# 无效），美术在 ``a`` 变体（Cursor0 格 base 版为空、a 版有美术——引擎优先 a 变体）。
CURSORS_FIT_RELPATH = Path("Art/cursors.fit")
MOVE_CURSOR_SECTION_KEY = "Cursor0"  # walk 目标点光标（fit 注释语义：// walk）
MOVE_CURSOR_CHROMA_KEY = (255, 0, 255)
MOVE_CURSOR_SHEET_ALPHA_SUFFIX = "a"


@dataclass(frozen=True)
class PanelPiece:
    """面板部件：画布坐标 dest（可负，xtra 补边越出基础画布）+ 图集 UV 裁切面。"""

    name: str
    dest: tuple[int, int]
    surface: pygame.Surface


@dataclass(frozen=True)
class ButtonLayout:
    """buttonlayout .fit 解析结果：面板部件集 + 文本槽位锚点（画布坐标）。

    pieces 空元组视为解析失败（渲染层回退现状 HUD）；canvas_origin/size 为部件
    bbox（预合成画布）；dropteam_origin 为首个 palette 槽位、stride 为相邻槽位
    x 间距（缺锚点时槽位为 None，渲染层逐槽跳过）。
    H1 扩展：button_helps 与 pieces 中 Button 段部件对齐（官方 HelpCaption/HelpDesc
    资源 id——H5 悬停说明消费）；tab_rects 为三页签高亮区（官方 TabRect0..2 直源）。
    """

    pieces: tuple[PanelPiece, ...]
    canvas_origin: tuple[int, int]
    canvas_size: tuple[int, int]
    rp_text_pos: tuple[int, int] | None
    help_text_pos: tuple[int, int] | None
    dropteam_origin: tuple[int, int] | None
    dropteam_stride: int
    compalette_top_pos: tuple[int, int] | None
    button_helps: tuple[tuple[int, int], ...] = ()
    tab_rects: tuple[tuple[int, int, int, int], ...] = ()


@dataclass(frozen=True)
class TerrainAtlas:
    """cement/overlay 真链图集（T5-1c-2）：64px txm 网格拼合 + 键→UV 半纹素内缩矩形。

    键 = (typeInfo, overlay)（官方 calcTransitions 直源）；uv 矩形 4 元组 =
    (u0, v0, u1, v1)；overlay_tiles = 入集 tile 坐标集（渲染层 alpha 叠加
    pass 子集，quad.cpp isCement/isAlpha 直源）。"""

    surface: pygame.Surface
    uv_by_key: dict[tuple[int, int], tuple[float, float, float, float]]
    overlay_tiles: frozenset[tuple[int, int]]


@dataclass(frozen=True)
class LoadingBarParts:
    """官方载入屏进度条双件（C1）：mcl_loadingscreen.fit [LoadingBar] 直源
    （LoadScreen.cpp:145-234 changeRes 读块）——底图（BarEmpty 空槽）+ 前景
    （Bar 满条）双 TGA @ dest，ProgressTimer :486-566 按 loadProgress% 横向
    裁切合成（底图全幅 + 前景左起 progress% 覆盖）。"""

    dest: tuple[int, int]
    size: tuple[int, int]
    fill: pygame.Surface
    back: pygame.Surface


@dataclass(frozen=True)
class SplashLogoParts:
    """开场 splash logo 件（C4）：mcl_splashscreenintro.fit [AnimObject1] 直源
    （MainMenu.cpp:56 SplashIntro::init；官方 fit 注释「// logo」）——
    mcl_splashscreenintro_1.tga @ (0,0) 256×256。rectfade/logofade0/rect2fade
    淡入淡出动画挂起留痕（静态初帧口径）。"""

    dest: tuple[int, int]
    size: tuple[int, int]
    logo: pygame.Surface


@dataclass(frozen=True)
class WeaponBoltColors:
    """官方武器弹道四段色（波3）：武器 .fit [BoltProjectileData] 直源
    （weaponbolt.h:53-56 frontRGB/backRGB/middleRGB/midEdgeRGB 字段 +
    :304-306 bgrTorgb——Editor 写 BGR，此处已转 RGB 元组）。front = 弹着端
    （前），back = 枪口端（后）。edge_alpha/bolt_alpha = uc 透明度（0-255）。"""

    front: tuple[int, int, int]
    mid_edge: tuple[int, int, int]
    middle: tuple[int, int, int]
    back: tuple[int, int, int]
    edge_alpha: int
    bolt_alpha: int


@dataclass(frozen=True)
class WeaponBoltParams:
    """W4 弹道飞行体几何参数（weaponbolt.h:58-60 官方字段直源）：武器 .fit
    [BoltProjectileData] f ProjectileLength/BulgeLength/BulgeWidth/Velocity
    （世界单位；beam 类无段——ppc.fit 实证 → None）。"""

    projectile_length: float
    bulge_length: float
    bulge_width: float
    velocity: float


@dataclass(frozen=True)
class AnimKeyframe:
    """aAnimation MoveInfo 直源（aanim.cpp:91-135）：单关键帧五元组。

    color 为 ARGB 长（缺省 0xffffffff）；scale 缺省 1.0（``Scale{i}`` 单键或
    ``ScaleX{i}``/``ScaleY{i}`` 双键两形态，aanim.cpp:112-133 解析序直源）。"""

    time: float
    pos_x: int
    pos_y: int
    color: int = 0xFFFFFFFF
    scale_x: float = 1.0
    scale_y: float = 1.0


@dataclass(frozen=True)
class AnimClip:
    """aAnimation 解析结果（aanim.cpp:68-139 init 直源）：关键帧序列 + 循环旗标。

    帧序按文件顺序收录（官方关键帧按 Time 递增排列）；空帧集视为解析失败。"""

    keyframes: tuple[AnimKeyframe, ...]
    loops: bool = False

    @property
    def duration(self) -> float:
        """动画总时长（末帧 Time；isDone 判定面——aanim.cpp:182 currentTime 越界）。"""
        return self.keyframes[-1].time if self.keyframes else 0.0

    def sample(self, t: float) -> tuple[float, float]:
        """时刻 t → (x, y) 位移（aanim.cpp:189-260 getXDelta/getYDelta 直源）。

        区间线性插值（``p0 + dT×(p1−p0)/(t1−t0)``），delta 相对 ref(0,0)——官方
        refX/refY 恒 0（begin/end 不改写）；末帧后保持末帧位置（t1==0 分支）。"""
        if not self.keyframes:
            return (0.0, 0.0)
        t = min(max(t, 0.0), self.duration)
        if t >= self.duration:
            last = self.keyframes[-1]
            return (float(last.pos_x), float(last.pos_y))
        for j in range(len(self.keyframes) - 1):
            k0, k1 = self.keyframes[j], self.keyframes[j + 1]
            if k0.time <= t < k1.time:
                span = k1.time - k0.time
                if span <= 0.0:
                    return (float(k1.pos_x), float(k1.pos_y))
                ratio = (t - k0.time) / span
                return (
                    k0.pos_x + (k1.pos_x - k0.pos_x) * ratio,
                    k0.pos_y + (k1.pos_y - k0.pos_y) * ratio,
                )
        first = self.keyframes[0]
        return (float(first.pos_x), float(first.pos_y))


def parse_anim_section(section: dict[str, FitValue]) -> AnimClip | None:
    """动画段（[InAnim]/[OutAnim] 等）→ AnimClip；零/负帧数 → None（aanim.cpp 直源）。

    帧数键 ``AnimationTimeStamps``（别名 ``NumTimeStamps``，aanim.cpp:71-78 两形态）；
    逐帧 ``Time{i}``（缺 0.0）/``Color{i}``（缺 0xffffffff）/``Pos{i}X``/``Pos{i}Y``
    （缺 0）/``Scale{i}``（缺 1.0，回退 ScaleX{i}/ScaleY{i} 双键形态）。
    ``AnimationLoops`` b 行被段解析器忽略——官方缺省 False 同值。"""
    count = section.get("AnimationTimeStamps", section.get("NumTimeStamps"))
    if not isinstance(count, int) or count <= 0:
        return None
    keyframes: list[AnimKeyframe] = []
    for i in range(count):
        time_value = section.get(f"Time{i}", 0.0)
        pos_x = section.get(f"Pos{i}X", 0)
        pos_y = section.get(f"Pos{i}Y", 0)
        color = section.get(f"Color{i}", 0xFFFFFFFF)
        scale = section.get(f"Scale{i}")
        if isinstance(scale, (int, float)):
            scale_x = scale_y = float(scale)
        else:
            scale_x = float(section.get(f"ScaleX{i}", 1.0))
            scale_y = float(section.get(f"ScaleY{i}", scale_x))
        keyframes.append(
            AnimKeyframe(
                time=float(time_value) if isinstance(time_value, (int, float)) else 0.0,
                pos_x=pos_x if isinstance(pos_x, int) else 0,
                pos_y=pos_y if isinstance(pos_y, int) else 0,
                color=color if isinstance(color, int) else 0xFFFFFFFF,
                scale_x=scale_x,
                scale_y=scale_y,
            )
        )
    return AnimClip(keyframes=tuple(keyframes))


def parse_fit_sections(text: str) -> dict[str, dict[str, FitValue]]:
    """FITini 文本 → 扁平段字典（段名 → 键值表）；取面板/动画/战役树消费的
    l/f/st/b 四类字段。

    ``//`` 注释剥离、空行跳过；值尽量转 int（含 0x 十六进制），再试 float（A4
    InAnim/OutAnim 的 ``f Time0 = 0.3`` 时间戳），失败保留去引号字符串；b 布尔
    前缀行转 bool（TRUE/FALSE/1/0——B1 campaign.fit 的 Mandatory/Play* 开关，
    LogisticsMissionInfo.cpp:220-250 直源）。任何输入都不抛错（坏行逐条跳过）。
    """
    sections: dict[str, dict[str, FitValue]] = {}
    current: dict[str, FitValue] | None = None
    for raw_line in text.splitlines():
        line = raw_line.split("//", 1)[0].strip()
        if not line:
            continue
        section_match = _BUTTON_SECTION_RE.match(line)
        if section_match is not None:
            current = {}
            sections[section_match.group(1)] = current
            continue
        if current is None:
            continue
        entry_match = _BUTTON_ENTRY_RE.match(line)
        if entry_match is None:
            continue
        kind, key, raw_value = entry_match.group(1), entry_match.group(2), entry_match.group(3).strip()
        if kind == "b":
            current[key] = raw_value.strip('"').upper() in ("TRUE", "1")
        else:
            try:
                current[key] = int(raw_value, 0)
            except ValueError:
                try:
                    current[key] = float(raw_value)
                except ValueError:
                    current[key] = raw_value.strip('"')
    return sections


def _static_sections(sections: dict[str, dict[str, FitValue]]) -> list[dict[str, FitValue]]:
    """按 Static0..N 连续编号收集静态部件段（官方布局编号无空洞，遇缺即止）。"""
    return _numbered_sections(sections, _BUTTON_STATIC_PREFIX)


def _numbered_sections(sections: dict[str, dict[str, FitValue]], prefix: str) -> list[dict[str, FitValue]]:
    """按 {prefix}0..N 连续编号收集段（官方布局编号无空洞，遇缺即止）。"""
    result: list[dict[str, FitValue]] = []
    index = 0
    while True:
        section = sections.get(f"{prefix}{index}")
        if section is None:
            return result
        result.append(section)
        index += 1


def _section_pos(section: dict[str, FitValue], x_key: str, y_key: str) -> tuple[int, int] | None:
    """段内两个坐标键 → 整数二元组；缺任一键返回 None。"""
    x_value, y_value = section.get(x_key), section.get(y_key)
    if isinstance(x_value, int) and isinstance(y_value, int):
        return (x_value, y_value)
    return None


def _piece_from_section(
    section: dict[str, FitValue],
    sheets: dict[str, pygame.Surface],
    name: str,
) -> PanelPiece | None:
    """段 → 面板部件（零部件级容错：零尺寸/缺 FileName/图集未命中/UV 越界跳过）。"""
    width, height = section.get("Width"), section.get("Height")
    file_name = section.get("FileName")
    dest = _section_pos(section, "XLocation", "YLocation")
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        return None
    if not isinstance(file_name, str) or dest is None:
        return None
    stem = file_name.lower().removesuffix(".tga")
    sheet = sheets.get(stem)
    if sheet is None:
        return None
    u, v = section.get("UNormal", 0), section.get("VNormal", 0)
    u_width = section.get("UWidth", width)
    v_height = section.get("VHeight", height)
    if not isinstance(u, int) or not isinstance(v, int):
        return None
    if not isinstance(u_width, int) or not isinstance(v_height, int):
        return None
    area = pygame.Rect(u, v, u_width, v_height).clip(pygame.Rect(0, 0, sheet.get_width(), sheet.get_height()))
    if area.width <= 0 or area.height <= 0:
        return None
    return PanelPiece(name=name, dest=dest, surface=sheet.subsurface(area))


def _build_button_layout(
    sections: dict[str, dict[str, FitValue]],
    sheets: dict[str, pygame.Surface],
    static_prefix: str = _BUTTON_STATIC_PREFIX,
    button_prefix: str | None = _BUTTON_PREFIX,
) -> ButtonLayout | None:
    """布局段字典 + 图集索引 → ButtonLayout；零部件不可解析 → None（渲染层回退）。

    H1：Static 段（托盘/面板）+ Button 段（命令按钮正常态）统一进 pieces；
    HelpCaption/HelpDesc 与 TabRect0..2 随段解析（H5 页签/悬停说明消费）。
    V5c：前缀泛化——CMStatic/MechBayStatic/PilotReadyStatic 等自定义前缀直通
    （MissionBegin.cpp 后勤壳各屏命名）；button_prefix=None = 无按钮屏（CM 地图）。"""
    pieces: list[PanelPiece] = []
    button_helps: list[tuple[int, int]] = []
    for index, section in enumerate(_numbered_sections(sections, static_prefix)):
        piece = _piece_from_section(section, sheets, f"{static_prefix}{index}")
        if piece is not None:
            pieces.append(piece)
    if button_prefix is not None:
        for index, section in enumerate(_numbered_sections(sections, button_prefix)):
            piece = _piece_from_section(section, sheets, f"{button_prefix}{index}")
            if piece is None:
                button_helps.append((-1, -1))  # 占位对齐 pieces（H5 按索引消费）
                continue
            pieces.append(piece)
            caption, desc = section.get("HelpCaption"), section.get("HelpDesc")
            button_helps.append((caption if isinstance(caption, int) else -1, desc if isinstance(desc, int) else -1))
    if not pieces:
        return None
    tab_rects: list[tuple[int, int, int, int]] = []
    for section in _numbered_sections(sections, _TAB_RECT_PREFIX):
        dest = _section_pos(section, "XLocation", "YLocation")
        width, height = section.get("Width"), section.get("Height")
        if dest is None or not isinstance(width, int) or not isinstance(height, int):
            continue
        tab_rects.append((dest[0], dest[1], width, height))
    xs = [piece.dest[0] for piece in pieces]
    ys = [piece.dest[1] for piece in pieces]
    min_x, min_y = min(xs), min(ys)
    canvas_size = (
        max(x + piece.surface.get_width() for x, piece in zip(xs, pieces, strict=True)) - min_x,
        max(y + piece.surface.get_height() for y, piece in zip(ys, pieces, strict=True)) - min_y,
    )
    dropteam_origin = _section_pos(sections.get(_DROPTEAM_FIRST, {}), "XLocation", "YLocation")
    stride = 160
    second = _section_pos(sections.get(_DROPTEAM_SECOND, {}), "XLocation", "YLocation")
    if dropteam_origin is not None and second is not None:
        stride = second[0] - dropteam_origin[0]
    return ButtonLayout(
        pieces=tuple(pieces),
        canvas_origin=(min_x, min_y),
        canvas_size=canvas_size,
        rp_text_pos=_section_pos(sections.get("ResourcePoints", {}), "RPTextLeft", "RPTextTop"),
        help_text_pos=_section_pos(sections.get("HelpText", {}), "HelpTextLeft", "HelpTextBottom"),
        dropteam_origin=dropteam_origin,
        dropteam_stride=stride,
        compalette_top_pos=_section_pos(sections.get("Static8", {}), "XLocation", "YLocation"),
        button_helps=tuple(button_helps),
        tab_rects=tuple(tab_rects),
    )


def default_pack_root() -> Path | None:
    """默认 MC2 资产根目录探测：env ``PYMC2_MC2_ASSETS`` → ``~/.pymc2/mc2-assets`` → None。

    仅做候选探测、不做加载：调用方以 ``MC2AssetPack.load`` 验证（None 即降级程序化绘制）。
    env 值为显式覆盖（即使目录尚不存在也原样返回，失败由 load 的降级提示呈现）；
    缓存目录须实际存在。
    """
    env_root = os.environ.get(ASSETS_ENV_VAR)
    if env_root:
        return Path(env_root)
    cache_root = Path.home() / CACHE_ASSETS_SUBPATH
    if cache_root.is_dir():
        return cache_root
    return None


def _sprite_name_candidates(chassis_kind: str) -> tuple[str, ...]:
    """chassis_kind → MC2 精灵名候选：映射表精确 → 剥 id 后缀回退 → 原样透传。"""
    kind = chassis_kind.strip().lower()
    name = CHASSIS_SPRITE_NAMES.get(kind)
    if name is not None:
        return (name,)
    stem = _ID_SUFFIX_RE.sub("", kind)
    name = CHASSIS_SPRITE_NAMES.get(stem)
    if name is not None:
        return (name,)
    return (kind,)  # 自造资产/扩展类型：按原样参与精确与包含匹配


def ground_family(stem: str) -> str | None:
    """小写 stem → 地表纹理族（V11）：关键词表首命中 → detail 旧缓存回退族 → None。

    None（undefined 品红占位、Mine/Wake/feet/default_detail 杂项）不入任何地表池。"""
    key = stem.strip().lower()
    for family, keyword in GROUND_FAMILY_KEYWORDS:
        if keyword in key:
            return family
    if key.startswith(LEGACY_GROUND_PREFIX):
        return LEGACY_GROUND_PREFIX
    return None


def _is_magenta_placeholder(surface: pygame.Surface) -> bool:
    """官方洋红色键占位检测（Shared Source undefined.tga 现状 = 全幅 255,0,255）。

    中心 2×2 取样（64px 基础纹理尺寸固定，取样点避开边缘噪声）。"""
    width, height = surface.get_size()
    cx, cy = width // 2, height // 2
    samples = [surface.get_at((cx + dx, cy + dy))[:3] for dx in (-1, 0) for dy in (-1, 0)]
    return all(r == 255 and g == 0 and b == 255 for r, g, b in samples)


def _derive_biome_frames(path: Path) -> tuple[pygame.Surface, ...]:
    """生物群系整图 → 固定网格 tile 帧（V11）：``BIOME_FRAME_GRID²`` 个均匀取样块，
    帧边长 = min(BIOME_FRAME_MAX_PX, w//grid, h//grid)（小图自动缩格），行主序排列；
    派生确定性（同图同帧序，无随机数），损坏/零尺寸文件返回空元组（不阻断加载）。"""
    try:
        with Image.open(path) as image:
            rgba = image.convert("RGBA")
    except Exception:  # noqa: BLE001 - 单张损坏 JPG 跳过，不阻断整包加载
        return ()
    width, height = rgba.size
    side = min(BIOME_FRAME_MAX_PX, width // BIOME_FRAME_GRID, height // BIOME_FRAME_GRID)
    if side <= 0:
        return ()
    xs = [(column * (width - side)) // (BIOME_FRAME_GRID - 1) for column in range(BIOME_FRAME_GRID)]
    ys = [(row * (height - side)) // (BIOME_FRAME_GRID - 1) for row in range(BIOME_FRAME_GRID)]
    frames: list[pygame.Surface] = []
    for y in ys:
        for x in xs:
            patch = rgba.crop((x, y, x + side, y + side))
            frames.append(pygame.image.frombuffer(patch.tobytes(), patch.size, "RGBA"))
    return tuple(frames)


def _is_chroma_magenta(r: int, g: int, b: int) -> bool:
    """洋红系判定（容差色键）：纯键色 + 抗锯齿混色边（白/黑/青美术 × 洋红底）。

    实测 Cursor0 格混色两类：亮边（183,90,225)/(192,79,229) 与暗边 (74,0,74)/
    (138,2,140)/(107,3,111)——r/b 双高且 g 显著压低即洋红轴。官方美术保持性取证：
    白 (228,228,228) g 比率不满足、黑 r 低、青 (149,232,255)/(106,167,249) g 高、
    暗蓝 (97,74,133) g=74>min*0.75=72.75 保持（边界 1px，断言钉住）。"""
    return r > 60 and b > 60 and g < min(r, b) * 0.75


def _chroma_keyed_surface(surface: pygame.Surface) -> pygame.Surface:
    """洋红色键提取：洋红系（含混色边）→ 全透明，其余像素 → 不透明（T-C4 官方光标
    图集）。Cursors1-6[a].tga 的 alpha 通道全 0 无效，透明语义由洋红底色承载；逐像素
    RGBA 重建（128×128 单次 lazy 加载，字节遍历毫秒级）。无显示面环境安全。"""
    raw = bytearray(pygame.image.tobytes(surface, "RGBA"))
    for index in range(0, len(raw), 4):
        if _is_chroma_magenta(raw[index], raw[index + 1], raw[index + 2]):
            raw[index + 3] = 0
        else:
            raw[index + 3] = 255
    keyed = pygame.image.frombytes(bytes(raw), surface.get_size(), "RGBA")
    if pygame.display.get_surface() is not None:
        keyed = keyed.convert_alpha()
    return keyed


def _load_surface(path: Path, *, opaque: bool = False) -> pygame.Surface | None:
    """PIL 读 TGA → pygame RGBA Surface（有显示面时 convert_alpha 提速）；损坏文件跳过。

    opaque=True（地面基础纹理）：alpha 通道在 MC2 管线中是高光/细节而非透明度，
    强制置 255，避免按 alpha 合成把纹理压近全黑。
    """
    try:
        with Image.open(path) as image:
            rgba = image.convert("RGBA")
            if opaque:
                rgba.putalpha(255)
    except Exception:  # noqa: BLE001 - 单张损坏 TGA 跳过，不阻断整包加载
        return None
    surface = pygame.image.frombuffer(rgba.tobytes(), rgba.size, "RGBA")
    if pygame.display.get_surface() is not None:
        surface = surface.convert_alpha()
    return surface


class MC2AssetPack:
    """本地 MC2 资产索引：小写文件名 stem → pygame.Surface（含解析/缩放缓存）。

    三类索引：``_sprites``（TGL/Art 对象精灵：机甲 + 环境）、``_ground_tiles``
    （Textures/64 地面基础纹理，强制不透明）、``_overlay_sequences``（64Overlays
    覆盖序列：前缀 → 按帧号排序的 Surface 元组，原生 alpha）。
    """

    def __init__(
        self,
        root: Path,
        sprites: dict[str, pygame.Surface],
        ground_tiles: dict[str, pygame.Surface] | None = None,
        overlay_sequences: dict[str, tuple[pygame.Surface, ...]] | None = None,
        ground_sequences: dict[str, tuple[pygame.Surface, ...]] | None = None,
    ) -> None:
        self.root = root
        self._sprites = sprites
        self._ground_tiles = ground_tiles if ground_tiles is not None else {}
        self._overlay_sequences = overlay_sequences if overlay_sequences is not None else {}
        # V11 生物群系整图派生帧索引：stem → 固定网格 tile 帧（Random_Maps JPG 派生）。
        self._ground_sequences = ground_sequences if ground_sequences is not None else {}
        # M2 四轮：Random_Maps JPG 整图连续源（load 后注入；渲染整幅连续铺贴用）。
        self._biome_sheets: dict[str, pygame.Surface] = {}
        self._burnin_cache: dict[str, pygame.Surface | None | bool] = {}  # T5-11（False=未查）
        self.tga_count = (
            len(sprites) + len(self._ground_tiles) + sum(len(frames) for frames in self._overlay_sequences.values())
        )  # pack 统计：成功索引的 TGA 数量
        self._resolve_cache: dict[tuple[str, bool], pygame.Surface | None] = {}
        self._scaled_cache: dict[tuple[str, bool, int], pygame.Surface | None] = {}
        # V5/V5b fit 布局共享缓存（relpath → ButtonLayout | None；_FIT_UNPARSED=未解析）。
        self._fit_layout_cache: dict[Path, ButtonLayout | None] = {}
        # V4 mc2.fx 特效库直源（lazy 解析缓存；缺失/损坏 → None 程序化回退）。
        self._fx_library: FxLibrary | None = None
        self._fx_library_loaded = False
        self._unit_resolve_cache: dict[tuple[str, bool], pygame.Surface | None] = {}
        self._unit_scaled_cache: dict[tuple[str, bool, int], pygame.Surface | None] = {}
        # P4 机甲朝向帧：stem → 16 帧原生 Surface（None=负缓存）/ (kind, heading, size) → 缩放帧。
        self._ase_frames: dict[str, tuple[pygame.Surface, ...] | None] = {}
        self._ase_scaled: dict[tuple[str, int, int], pygame.Surface | None] = {}
        # W5 行走动画：walk stem → 相位×16朝向帧（None=负缓存）/ (kind, heading, phase, size) → 缩放帧。
        self._ase_walk_phases: dict[str, tuple[tuple[pygame.Surface, ...], ...] | None] = {}
        self._ase_walk_scaled: dict[tuple[str, int, int, int], pygame.Surface | None] = {}
        self._walk_stems_baked: set[str] = set()  # 已烘焙 walk stem（上限计数，D7）
        # T-C1 官方倒地动画：缓存结构与 walk 同构（FallForward stem，8 相位=倒地进度步）。
        # A3 泛化为 gesture 管线（hit×4/fall×2/getup×2 共 stem 后缀族）——缓存键含后缀。
        self._ase_gesture_phases: dict[str, tuple[tuple[pygame.Surface, ...], ...] | None] = {}
        self._ase_gesture_scaled: dict[tuple[str, int, int, int, str], pygame.Surface | None] = {}
        self._gesture_stems_baked: set[str] = set()
        # T-C3 官方烧灼 overlay：Scorch0000-0002 RGBA 64×64 池（lazy 扫描）+ 尺寸缓存。
        self._crater_overlays: list[pygame.Surface] | None = None
        self._crater_overlay_scaled: dict[tuple[int, int], pygame.Surface] = {}
        # T-C4 官方光标：walk 目标点帧（cursors.fit Cursor0 UV 取块 + 洋红色键，lazy 单帧）
        # + 尺寸缩放缓存（None 占位 = 解析失败恒等回退）。
        self._move_cursor_base: pygame.Surface | None = None
        self._move_cursor_loaded = False
        self._move_cursor_scaled: dict[int, pygame.Surface | None] = {}
        # T-C5 官方音效：Data/Sound 根层 *.wav 索引（stem(lower) → Path，lazy 扫描；
        # Music/Pilots 子目录排除——音乐/语音不入战斗 SFX 池）。
        self._sfx_index: dict[str, Path] | None = None
        self._voice_index: dict[str, Path] | None = None
        self._pilots_index: dict[str, Path] | None = None
        self._ground_pools: dict[str, tuple[pygame.Surface, ...]] = {}
        self._ground_scaled_cache: dict[tuple[str, int, int], pygame.Surface | None] = {}
        self._env_resolve_cache: dict[str, pygame.Surface | None] = {}
        self._artwork_cache: dict[str, pygame.Surface | None] = {}  # B6 购买屏立绘缓存
        self._loading_bar: LoadingBarParts | None | object = _FIT_UNPARSED  # C1 进度条 lazy 缓存哨兵
        self._pedia_list_rect: pygame.Rect | None | object = _FIT_UNPARSED  # C3 百科列表区 lazy 缓存哨兵
        self._splash_logo: SplashLogoParts | None | object = _FIT_UNPARSED  # C4 splash logo lazy 缓存哨兵
        self._d3f_fonts: dict[int, object] = {}  # C5 官方 .d3f 字体缓存（size → D3FFont | None）
        self._bolt_colors: dict[str, WeaponBoltColors | None] = {}  # 波3 武器弹色缓存（weapon id → 解析结果）
        self._bolt_params: dict[str, WeaponBoltParams | None] = {}  # W4 弹体几何缓存（weapon id → 解析结果）
        # W4 Effects.csv 武器→fx 映射（None=未解析；值=(trail,flare,hit,miss)）
        self._weapon_fx: dict[str, tuple[str | None, str | None, str | None, str | None]] | None = None
        self._mission_fits: dict[str, object] = {}  # 波5 官方任务 .fit 缓存（mission name → MissionFitDef | None）
        self._env_scaled_cache: dict[tuple[str, int], pygame.Surface | None] = {}
        self._button_layout: ButtonLayout | None = None
        self._button_layout_loaded = False
        self._blip: pygame.Surface | None = None
        self._blip_loaded = False
        # A4 屏切换过渡：mcl_mm.fit [InAnim]/[OutAnim] 剪辑缓存（_FIT_UNPARSED 哨兵）。
        self._screen_transitions: tuple[AnimClip | None, AnimClip | None] | None | object = _FIT_UNPARSED
        # B1 官方战役树：Data/Campaign/campaign.fit 解析缓存（_FIT_UNPARSED 哨兵）。
        self._campaign_tree: CampaignDef | None | object = _FIT_UNPARSED
        # B2 Operation 布局：Data/Art/*.fit stem（lowered）→ 文件名索引 + 任务显示名缓存。
        self._art_fit_index: dict[str, str] | None = None
        self._mission_title_cache: dict[str, str] = {}
        # B3 打捞列表区缓存（_FIT_UNPARSED 哨兵区分「已解析为 None」与「未解析」）。
        self._salvage_list_rect: pygame.Rect | None | object = _FIT_UNPARSED
        # W17 PilotReview 屏解析缓存（同 fit 承载——MissionResults.cpp:71-91 双屏序）。
        self._pilot_review_layout: ButtonLayout | None | object = _FIT_UNPARSED
        self._pilot_review_list_rect: pygame.Rect | None | object = _FIT_UNPARSED
        self._pilot_review_kia_rect: pygame.Rect | None | object = _FIT_UNPARSED
        # W1 任务 1：pak texture_id → Textures/64/*.tga 路径索引（triple fallback）
        self._texture_index: dict[int, Path] = {}
        self._undefined_tga_path: Path | None = None  # undefined.tga fallback sprite

    @classmethod
    def load(cls, root: Path | str) -> MC2AssetPack | None:
        """扫描本地 MC2 checkout；root 无效 / 无 Data 目录 / 零命中 → None（优雅降级）。"""
        base = Path(root)
        data = base / "Data"
        if not data.is_dir():
            return None
        sprites: dict[str, pygame.Surface] = {}
        for rel_dir in (SPRITE_DIR_256, SPRITE_DIR_128, ART_DIR):
            directory = data / rel_dir
            if not directory.is_dir():
                continue
            for path in sorted(directory.iterdir()):
                if not path.is_file() or path.suffix.lower() != ".tga":
                    continue
                stem = path.stem.lower()
                if stem in sprites:
                    continue  # 256 优先：同 stem 高清版已收录
                surface = _load_surface(path)
                if surface is not None:
                    sprites[stem] = surface
        ground_tiles: dict[str, pygame.Surface] = {}
        overlay_frames: dict[str, list[tuple[int, pygame.Surface]]] = {}
        for rel_dir, opaque in ((GROUND_DIR, True), (DEFAULTS_DIR, True), (OVERLAY_DIR, False)):
            directory = data / rel_dir
            if not directory.is_dir():
                continue
            for path in sorted(directory.iterdir()):
                if not path.is_file() or path.suffix.lower() != ".tga":
                    continue
                surface = _load_surface(path, opaque=opaque)
                if surface is None:
                    continue
                stem = path.stem.lower()
                if opaque:
                    ground_tiles[stem] = surface
                    continue
                match = _OVERLAY_STEM_RE.match(stem)
                if match is not None:
                    overlay_frames.setdefault(match.group(1), []).append((int(match.group(2)), surface))
        overlay_sequences = {
            prefix: tuple(surface for _, surface in sorted(frames)) for prefix, frames in overlay_frames.items()
        }
        ground_sequences: dict[str, tuple[pygame.Surface, ...]] = {}
        biome_directory = data / BIOME_DIR
        biome_sheets: dict[str, pygame.Surface] = {}
        if biome_directory.is_dir():
            for path in sorted(biome_directory.iterdir()):
                if not path.is_file() or path.suffix.lower() != ".jpg":
                    continue
                frames = _derive_biome_frames(path)
                if frames:
                    ground_sequences[path.stem.lower()] = frames
                # M2 四轮（原版 terrainTextures2 连续 colormap 复现）：整图连续源
                # 与派生帧并存（sheet 供渲染整幅铺贴，frames 供逐 tile 回退链）。
                sheet = _load_surface(path, opaque=True)
                if sheet is not None:
                    biome_sheets[path.stem.lower()] = sheet
        # W1 任务 1：扫描 Textures/64/ 建立 texture_id → tga_path 索引
        texture_index: dict[int, Path] = {}
        undefined_tga_path: Path | None = None
        ground_dir_path = data / GROUND_DIR  # Textures/64
        if ground_dir_path.is_dir():
            for tga_path in sorted(ground_dir_path.iterdir()):
                if not tga_path.is_file() or tga_path.suffix.lower() != ".tga":
                    continue
                stem = tga_path.stem.lower()
                # undefined.tga 单独记录（官方 fallback sprite）
                if stem == "undefined":
                    undefined_tga_path = tga_path
                    continue
                # 文件名 → texture_id 映射（实测 mc2_01.pak 分布后确认规则）
                # 假设：{texture_id}.tga 或 {name}_{texture_id}.tga
                try:
                    texture_id = int(stem.split("_")[-1])
                    texture_index[texture_id] = tga_path
                except ValueError:
                    continue  # 非数字 stem 跳过（杂项文件，不入索引）

        if not sprites and not ground_tiles and not ground_sequences and not overlay_sequences:
            return None
        pack = cls(base, sprites, ground_tiles, overlay_sequences, ground_sequences)
        pack._biome_sheets = biome_sheets
        pack._texture_index = texture_index
        pack._undefined_tga_path = undefined_tga_path
        return pack

    def biome_sheet(self, terrain_kind: str) -> pygame.Surface | None:
        """生物群系整图连续源（M2 四轮：原版 terrainTextures2 连续 colormap 复现）。

        terrain_kind → GROUND_FAMILY_KEYWORDS 族关键词（grass→forest/dirt→desert）
        → Random_Maps JPG 整图 Surface；未命中 → None（渲染回退逐 tile 链）。"""
        keyword = dict(GROUND_FAMILY_KEYWORDS).get(terrain_kind)
        if keyword is None:
            return None
        for stem, sheet in self._biome_sheets.items():
            if keyword in stem:
                return sheet
        return None

    def mission_burnin(self, mission_name: str) -> pygame.Surface | None:
        """任务 colormap burnin 全图（T5-11：官方 TerrainColorMap::burnInShadows
        产物——terrtxm2.cpp:960 ``<mission>.burnin`` 缓存语义；零售 jpg 实证 =
        阴影/光照烧入的地形全图纹理，T5-5「简报图」判定勘误留痕）。

        ``Data/Textures/<mission>.burnin.jpg``；缺失/加载失败 → None（biome
        近似回退——无 burnin 资产任务兼容）。"""
        if not mission_name:
            return None
        cached = self._burnin_cache.get(mission_name, False)
        if cached is not False:
            return cached if isinstance(cached, pygame.Surface) else None
        path = self.root / "Data" / "Textures" / f"{mission_name}.burnin.jpg"
        surface: pygame.Surface | None = None
        if path.exists():
            try:
                surface = pygame.image.load(str(path)).convert()
            except pygame.error:
                surface = None
        self._burnin_cache[mission_name] = surface  # type: ignore[assignment]
        return surface

    def resolve_mech_sprite(self, chassis_kind: str, *, damaged: bool = False) -> pygame.Surface | None:
        """机甲模板/名 → 精灵：精确 stem → 包含匹配（大小写不敏感）→ None；结果缓存。

        damaged=True（Wave V2）：候选名先派生受损变体（基名直拼 dam/x 变体词）进同一
        匹配链，未命中回退基名候选（真资产无变体时输出与 damaged=False 一致）。
        """
        key = chassis_kind.strip().lower()
        if not key:
            return None  # 空 kind：包含匹配会退化（"" 命中一切），直接回退程序化
        cache_key = (key, damaged)
        if cache_key in self._resolve_cache:
            return self._resolve_cache[cache_key]
        candidates = _sprite_name_candidates(key)
        if damaged:
            variants = tuple(name + word for name in candidates for word in MECH_DAMAGED_VARIANT_WORDS)
            sprite = self._lookup(variants + candidates)
        else:
            sprite = self._lookup(candidates)
        self._resolve_cache[cache_key] = sprite
        return sprite

    def mech_artwork(self, chassis_kind: str) -> pygame.Surface | None:
        """机甲模板/名 → 购买屏立绘（B6）：候选名精确索引 ``mcl_mc_{stem}_{pose}``
        （A 优先 B 兜底——官方 MCL_MC_*_{A,B}.tga 命名，CharLower 归一小写）。
        未命中 → None（调用方回退现状逐字节不变）。仅精确匹配（立绘键语义明确，
        不走包含链防误命中 Selection/组件图）。"""
        key = chassis_kind.strip().lower()
        if not key:
            return None  # 空 kind：无立绘语义，直接回退
        cache_key = key
        if cache_key in self._artwork_cache:
            return self._artwork_cache[cache_key]
        artwork: pygame.Surface | None = None
        for name in _sprite_name_candidates(key):
            for pose in MECH_ARTWORK_POSES:
                surface = self._sprites.get(f"mcl_mc_{name}_{pose}")
                if surface is not None:
                    artwork = surface
                    break
            if artwork is not None:
                break
        self._artwork_cache[cache_key] = artwork
        return artwork

    def load_terrain_txm(self, lst_path: Path) -> dict[int, pygame.Surface]:
        """.lst 清单 → {索引: 64×64 Surface}（txm 缺失项跳过；T5-1 落地接口）。

        T5-1c-2 起官方链主消费方为 :meth:`mission_terrain_atlas`（per-quad 键直查
        txm 文件，lst 仅存档清单索引用途）。"""
        from pymc2.infrastructure.txm import TxmParseError, decode_tile, load_texture_list, pixels_to_surface

        tiles: dict[int, pygame.Surface] = {}
        for index in range(len(load_texture_list(lst_path))):
            try:
                tiles[index] = pixels_to_surface(decode_tile(lst_path, self.root / "Data" / "Textures", index))
            except (TxmParseError, FileNotFoundError, OSError):
                continue  # 缺失 txm 跳过（覆盖判定由调用方按 len(tiles)/len(lst) 做）
        return tiles

    def load_texture_types(self) -> dict[int, tuple[str, int]]:
        """textures.fit → {TerrainType 块索引: (TerrainName, TerrainPriority)}。

        setTexture/createTransition 以 types[角型字节] 查名与优先级（TerrTxm.cpp
        :1356-1226 直源）；textures.fit 缺失 → 空表（调用方回退）。"""
        fit_path = self.root / "Data" / "Textures" / "textures.fit"
        if not fit_path.is_file():
            return {}
        sections = parse_fit_sections(fit_path.read_text(errors="replace"))
        types: dict[int, tuple[str, int]] = {}
        for name, section in sections.items():
            match = re.fullmatch(r"TerrainType(\d+)", name)
            if match is None:
                continue
            block = int(match.group(1))
            terrain_name = section.get("TerrainName")
            priority = section.get("TerrainPriority")
            if isinstance(terrain_name, str):
                types[block] = (terrain_name, priority if isinstance(priority, int) else 0)
        return types

    def mission_terrain_atlas(self, terrain: MissionTerrain) -> TerrainAtlas | None:
        """pak 纹理链 → cement/overlay 真链图集（T5-1c-2；官方 quad.cpp:248+ 直源）。

        官方 terrainTextures2 渲染分三路（quad.cpp:257-301）：野外 quad = colormap
        大图单 pass（≈biome 连续 UV 路线，T5-1b 已复现）；纯 cement quad =
        ``<typeInfo>.00065535.txm`` 单 pass；cement+overlay quad = 底图 + txm
        alpha 叠加双 pass。txm = 官方预编译完整合成（createTransition：combineTxm
        地形混合 + combineOverlayTxm 道路图形，alpha0 = 野外区）。

        本图集只收 **cement/overlay 键**（quad.cpp isCement/isAlpha 路径）：
        键 = (typeInfo, overlay)，typeInfo = 四角 terrainType 打包 u32
        （mapdata.cpp:228-231）；quad 入集条件 = 四角含 cement 型（textures.fit
        TerrainName 前缀 cement）或 overlay != 0xFFFF（水域 tile 剔除——水面
        pass 已有独立渲染）。返回 overlay_tiles 供渲染层划分叠加 pass 子集。

        任一入选键 txm 缺失 → None（调用方整体回退 biome 路线，观感不劣化）。"""
        grid = terrain.terrain
        rows_total, cols_total = len(grid.tiles), len(grid.tiles[0]) if grid.tiles else 0
        if rows_total < 2 or cols_total < 2:
            return None
        types = self.load_texture_types()
        if not types:
            return None
        cement_types = {block for block, (name, _prio) in types.items() if name.lower().startswith("cement")}

        from pymc2.infrastructure.txm import TXM_TILE_PX, TxmParseError, pixels_to_surface_from_bytes, txm_filename

        tex_dir = self.root / "Data" / "Textures"
        keys: set[tuple[int, int]] = set()
        overlay_tiles: set[tuple[int, int]] = set()
        for row in range(rows_total - 1):
            line_a, line_b = grid.tiles[row], grid.tiles[row + 1]
            for col in range(cols_total - 1):
                v1, v2 = line_a[col], line_a[col + 1]
                v3, v4 = line_b[col + 1], line_b[col]
                corner_types = (v1.terrain_type or 0, v2.terrain_type or 0, v3.terrain_type or 0, v4.terrain_type or 0)
                type_info = corner_types[0] + (corner_types[1] << 8) + (corner_types[2] << 16) + (corner_types[3] << 24)
                overlay = (v1.texture_id >> 16) & 0xFFFF if v1.texture_id is not None else 0xFFFF
                if v1.water:
                    continue  # 水域 tile → 水面 pass（quad.cpp waterHandle 独立口径）
                if overlay == 0xFFFF and not cement_types.intersection(corner_types):
                    continue  # 纯野外 quad → base pass（biome 连续 UV，非本图集职责）
                keys.add((type_info, overlay))
                overlay_tiles.add((row, col))
        if not keys:
            return None
        surfaces: dict[tuple[int, int], pygame.Surface] = {}
        for key in sorted(keys):
            type_info, overlay = key
            corners = (type_info & 0xFF, (type_info >> 8) & 0xFF, (type_info >> 16) & 0xFF, (type_info >> 24) & 0xFF)
            if overlay == 0xFFFF and corners[0] == corners[1] == corners[2] == corners[3]:
                # 纯 cement 同型 quad（quad.cpp:293-300 SOLID 路径）：官方直接用
                # 64/<TerrainName>.tga 基础纹理（setTexture:1366-1384 baseTXMIndex 直源）。
                surface = self._ground_tiles.get(types[corners[0]][0].lower())
            else:
                try:
                    surface = pixels_to_surface_from_bytes((tex_dir / txm_filename(type_info, overlay)).read_bytes())
                except (TxmParseError, FileNotFoundError, OSError):
                    surface = None
            if surface is None:
                return None  # 任一入选键缺块 → 整体回退（半渲染比全程序化更差——实测留痕）
            surfaces[key] = surface

        columns = max(1, math.ceil(math.sqrt(len(keys))))
        grid_rows = math.ceil(len(keys) / columns)
        atlas = pygame.Surface((columns * TXM_TILE_PX, grid_rows * TXM_TILE_PX), pygame.SRCALPHA)
        uv_by_key: dict[tuple[int, int], tuple[float, float, float, float]] = {}
        for index, key in enumerate(sorted(keys)):
            gx, gy = (index % columns) * TXM_TILE_PX, (index // columns) * TXM_TILE_PX
            atlas.blit(surfaces[key], (gx, gy))
            # 半纹素内缩防图集渗色（NEAREST/线性滤波共用口径）
            width, height = atlas.get_size()
            uv_by_key[key] = (
                (gx + 0.5) / width,
                (gy + 0.5) / height,
                (gx + TXM_TILE_PX - 0.5) / width,
                (gy + TXM_TILE_PX - 0.5) / height,
            )
        return TerrainAtlas(surface=atlas, uv_by_key=uv_by_key, overlay_tiles=frozenset(overlay_tiles))

    def mech_ase_stem(self, chassis_kind: str) -> str | None:
        """chassis id → .ase stem（renderer3d bake 链消费）：候选链逐个查 ASE
        文件（TGL/ 目录）；id 带实例后缀（raven-01）→ 剥后缀裸 stem 回退
        （ASE 目录只有精确文件名）；全未命中 → None。"""
        key = chassis_kind.strip().lower()
        if not key:
            return None
        candidates = _sprite_name_candidates(key)
        stem = _ID_SUFFIX_RE.sub("", key)
        if stem and stem != key:
            candidates = candidates + (stem,)
        for name in candidates:
            if self._find_ase(name) is not None:
                return name
        return None

    def scaled_mech_sprite(self, chassis_kind: str, size_px: int, *, damaged: bool = False) -> pygame.Surface | None:
        """解析并缩放到目标尺寸（逐 (kind, damaged, size) 缓存，避免逐帧 smoothscale）。"""
        cache_key = (chassis_kind.strip().lower(), damaged, size_px)
        if cache_key in self._scaled_cache:
            return self._scaled_cache[cache_key]
        sprite = self.resolve_mech_sprite(chassis_kind, damaged=damaged)
        scaled: pygame.Surface | None = sprite
        if sprite is not None and sprite.get_size() != (size_px, size_px):
            scaled = pygame.transform.smoothscale(sprite, (size_px, size_px))
        self._scaled_cache[cache_key] = scaled
        return scaled

    def resolve_unit_sprite(self, kind: str, *, damaged: bool = False) -> pygame.Surface | None:
        """载具/炮塔 kind → 精灵（P2）：UNIT_SPRITE_NAMES 映射 stem；damaged=True 派生
        dam/x 变体（storm → stormdam 命中官方 StormDam.tga），未命中回退基名候选；
        未知 kind 原样进匹配链 → 全未命中返回 None（渲染层程序化回退）。结果缓存。"""
        key = kind.strip().lower()
        if not key:
            return None  # 空 kind：包含匹配会退化（"" 命中一切），直接回退程序化
        cache_key = (key, damaged)
        if cache_key in self._unit_resolve_cache:
            return self._unit_resolve_cache[cache_key]
        name = UNIT_SPRITE_NAMES.get(key, key)
        candidates = (name,)
        if damaged:
            variants = tuple(name + word for word in MECH_DAMAGED_VARIANT_WORDS)
            sprite = self._lookup(variants + candidates)
        else:
            sprite = self._lookup(candidates)
        self._unit_resolve_cache[cache_key] = sprite
        return sprite

    def scaled_unit_sprite(self, kind: str, size_px: int, *, damaged: bool = False) -> pygame.Surface | None:
        """解析并缩放到目标尺寸（逐 (kind, damaged, size) 缓存，避免逐帧 smoothscale）。"""
        cache_key = (kind.strip().lower(), damaged, size_px)
        if cache_key in self._unit_scaled_cache:
            return self._unit_scaled_cache[cache_key]
        sprite = self.resolve_unit_sprite(kind, damaged=damaged)
        scaled: pygame.Surface | None = sprite
        if sprite is not None and sprite.get_size() != (size_px, size_px):
            scaled = pygame.transform.smoothscale(sprite, (size_px, size_px))
        self._unit_scaled_cache[cache_key] = scaled
        return scaled

    def scaled_mech_heading_sprite(self, chassis_kind: str, heading: int, size_px: int) -> pygame.Surface | None:
        """机甲 kind + 朝向桶 → 预渲染朝向帧（P4）：候选 stem（同静态卡映射链）命中
        ``Data/TGL/<stem>.ase`` 时返回该朝向帧的缩放 Surface；未命中（无 .ase 文件 /
        解析失败 / 无网格）→ None（渲染层回退存量静态卡路径，输出不变）。

        缓存三级：``_ase_frames``（stem → 16 帧原生，None 负缓存防重复扫描）、
        ``_ase_scaled``（(kind, heading, size) → 帧结果）。lazy 构建（首次调用才扫
        Data/TGL），无资产环境恒 None。"""
        key = chassis_kind.strip().lower()
        if not key:
            return None
        cache_key = (key, heading, size_px)
        if cache_key in self._ase_scaled:
            return self._ase_scaled[cache_key]
        frame: pygame.Surface | None = None
        for name in _sprite_name_candidates(key):
            frames = self._ase_frame_set(name)
            if frames:
                # 2.21：16 桶选帧（全量帧集与取模等价；缺桶环形最近回退）。
                selected = nearest_heading_frame(frames, heading)
                if selected is None:  # frames 非空时不可达（空帧集防御）
                    continue
                frame = selected
                if frame.get_size() != (size_px, size_px):
                    frame = pygame.transform.smoothscale(frame, (size_px, size_px))
                break
        self._ase_scaled[cache_key] = frame
        return frame

    def scaled_mech_walk_sprite(
        self, chassis_kind: str, heading: int, phase: int, size_px: int
    ) -> pygame.Surface | None:
        """W5 行走动画：机甲 kind + 朝向桶 + 相位 → 预烘焙行走帧 Surface。

        命中链（同静态朝向帧候选名）：``Data/TGL/<stem>Walk.ase`` 含 CONTROL 轨迹时
        bake_walk_mesh_phases 产相位网格 → render_heading_frames 逐相位预渲染。
        未命中（无 Walk .ase / 静态场景 / 解析失败 / 超 stem 上限）→ None，渲染层
        回退存量朝向帧路径（FR-5）。缓存三级：``_ase_walk_phases``（stem → 相位×8
        朝向帧，None 负缓存）、``_ase_walk_scaled``（(kind, heading, phase, size)）、
        ``_walk_stems_baked``（烘焙上限计数）。lazy 构建，无资产环境恒 None。"""
        key = chassis_kind.strip().lower()
        if not key:
            return None
        phase %= WALK_PHASE_COUNT
        cache_key = (key, heading, phase, size_px)
        if cache_key in self._ase_walk_scaled:
            return self._ase_walk_scaled[cache_key]
        frame: pygame.Surface | None = None
        for name in _sprite_name_candidates(key):
            phases = self._ase_walk_phase_set(name + ASE_WALK_STEM_SUFFIX)
            if phases is not None:
                # 2.21：16 桶选帧（全量帧集与取模等价；缺桶环形最近回退）。
                native = nearest_heading_frame(phases[phase], heading)
                if native is None:  # 相位帧集非空时不可达（空帧集防御）
                    continue
                frame = (
                    pygame.transform.smoothscale(native, (size_px, size_px))
                    if native.get_size() != (size_px, size_px)
                    else native
                )
                break
        self._ase_walk_scaled[cache_key] = frame
        return frame

    def preload_mech_frames(self, kinds: Iterable[str], size_px: int) -> None:
        """T-C2：白名单机甲战前预热官方帧（lazy bake ~200ms/族 → 初始化一次性前置）。

        逐一触发静态朝向帧 + walk 相位帧 + FallForward 倒地帧 bake（首次调用即完成
        全量 16 桶 × 8 相位烘焙与预渲染，后续帧循环全走缓存）；无资产/解析失败路径
        恒 None——预热零副作用不抛错（D7 回退语义不变，资产缺失环境输出与未预热恒等）。"""
        for kind in kinds:
            self.scaled_mech_heading_sprite(kind, 0, size_px)
            self.scaled_mech_walk_sprite(kind, 0, 0, size_px)
            self.scaled_mech_fall_sprite(kind, 0, 0.0, size_px)

    def _ase_walk_phase_set(self, stem: str) -> tuple[tuple[pygame.Surface, ...], ...] | None:
        """walk stem → 相位 × 16 朝向原生帧（lazy 解析 + bake + 预渲染，负缓存驻留）。

        stem 上限（ASE_WALK_MAX_STEMS）：超限不再烘焙新 stem → None（回退静态帧）。"""
        cached = self._ase_walk_phases.get(stem)
        if cached is not None:
            return cached
        if stem in self._ase_walk_phases:
            return None  # 已负缓存（无文件 / 静态场景 / 解析失败 / 超限）
        if stem not in self._walk_stems_baked and len(self._walk_stems_baked) >= ASE_WALK_MAX_STEMS:
            self._ase_walk_phases[stem] = None  # 超限负缓存（D7 内存预算）
            return None
        phases: tuple[tuple[pygame.Surface, ...], ...] | None = None
        ase_path = self._find_ase(stem)
        if ase_path is not None:
            try:
                scene = parse_ase(ase_path)
                groups = bake_walk_mesh_phases(scene)
                if groups is not None:
                    texture = self._sprites.get(stem + MECH_ASE_TEXTURE_SUFFIX)
                    if texture is None and stem.endswith(ASE_WALK_STEM_SUFFIX):
                        # T-C2 目检缺陷修复（uat_tc2 移动灰色无细节块）：walk stem 无
                        # 专属贴图（madcatwalkrgb 不存在）→ 回退基础 stem 贴图
                        # （madcatrgb，与静态朝向帧同源）。
                        texture = self._sprites.get(stem[: -len(ASE_WALK_STEM_SUFFIX)] + MECH_ASE_TEXTURE_SUFFIX)
                    phases = tuple(
                        render_heading_frames(
                            AseScene(
                                nodes=group, material_diffuses=scene.material_diffuses, frame_count=scene.frame_count
                            ),
                            texture,
                            ASE_FRAME_CANVAS_PX,
                        )
                        for group in groups
                    )
            except (AseParseError, OSError, ValueError):  # 单文件损坏跳过 → 回退静态帧
                phases = None
            if phases is not None and (
                len(phases) != WALK_PHASE_COUNT or any(len(frames) != HEADING_STEPS for frames in phases)
            ):
                phases = None  # 相位/朝向不全按未命中处理（选帧需全量网格）
        if phases is not None:
            self._walk_stems_baked.add(stem)
        self._ase_walk_phases[stem] = phases
        return phases

    def scaled_mech_fall_sprite(
        self, chassis_kind: str, heading: int, progress: float, size_px: int
    ) -> pygame.Surface | None:
        """T-C1 官方倒地动画：机甲 kind + 朝向桶 + 倒地进度（0→1）→ 官方 FallForward 帧
        （A3 委托 gesture 泛化管线——行为恒等）。未命中 → None（渲染层回退程序化倾倒）。"""
        return self.scaled_mech_gesture_sprite(chassis_kind, heading, progress, size_px, suffix=ASE_FALL_FORWARD_SUFFIX)

    def scaled_mech_gesture_sprite(
        self, chassis_kind: str, heading: int, progress: float, size_px: int, *, suffix: str
    ) -> pygame.Surface | None:
        """A3 官方 gesture 轨迹通用帧（T-C1 fall 管线泛化同构）：

        机甲 kind + 朝向桶 + 轨迹进度（0→1）+ stem 后缀（fallforward/fallbackward/
        hitfront/hitback/hitleft/hitright/getupfront/getupback）→ 官方 8 相位帧。
        命中链同 walk：``Data/TGL/<stem><suffix>.ase`` CONTROL 轨迹 → bake 8 相位
        （相位 0=基准站姿 → 7=终态，进度端点精确映射 round(progress×7)）→
        render_heading_frames 预渲染 16 朝向。未命中（无文件/解析失败/超 stem 上限）
        → None，渲染层回退现状（逐字节回退口径）。缓存三级与 walk 同构（键含后缀）。"""
        key = chassis_kind.strip().lower()
        if not key or progress < 0.0 or progress > 1.0:
            return None
        phase = min(round(progress * (WALK_PHASE_COUNT - 1)), WALK_PHASE_COUNT - 1)
        cache_key = (key, heading, phase, size_px, suffix)
        if cache_key in self._ase_gesture_scaled:
            return self._ase_gesture_scaled[cache_key]
        frame: pygame.Surface | None = None
        for name in _sprite_name_candidates(key):
            phases = self._ase_gesture_phase_set(name + suffix, suffix)
            if phases is not None:
                native = nearest_heading_frame(phases[phase], heading)
                if native is None:  # 相位帧集非空时不可达（空帧集防御）
                    continue
                frame = (
                    pygame.transform.smoothscale(native, (size_px, size_px))
                    if native.get_size() != (size_px, size_px)
                    else native
                )
                break
        self._ase_gesture_scaled[cache_key] = frame
        return frame

    def _ase_gesture_phase_set(self, stem: str, base_suffix: str) -> tuple[tuple[pygame.Surface, ...], ...] | None:
        """gesture stem → 8 相位 × 16 朝向原生帧（lazy 解析 + bake + 预渲染）。

        bake_walk_mesh_phases 与 walk 共用（gesture 轨迹同为 CONTROL 轨道，PoC 实证
        MadcatFallForward/Backward/HitFront 均产出 8×20 网格组）；stem 上限
        ASE_GESTURE_MAX_STEMS（gesture 族独立预算），超限负缓存 → None（D7 内存
        预算，回退现状）。base_suffix 用于无专属贴图时回退基础 stem 贴图。"""
        cached = self._ase_gesture_phases.get(stem)
        if cached is not None:
            return cached
        if stem in self._ase_gesture_phases:
            return None  # 已负缓存（无文件 / 静态场景 / 解析失败 / 超限）
        if stem not in self._gesture_stems_baked and len(self._gesture_stems_baked) >= ASE_GESTURE_MAX_STEMS:
            self._ase_gesture_phases[stem] = None  # 超限负缓存（D7 内存预算）
            return None
        phases: tuple[tuple[pygame.Surface, ...], ...] | None = None
        ase_path = self._find_ase(stem)
        if ase_path is not None:
            try:
                scene = parse_ase(ase_path)
                groups = bake_walk_mesh_phases(scene)
                if groups is not None:
                    texture = self._sprites.get(stem + MECH_ASE_TEXTURE_SUFFIX)
                    if texture is None and stem.endswith(base_suffix):
                        # walk 先例（T-C2 目检缺陷）：gesture stem 无专属贴图 → 回退基础 stem 贴图。
                        texture = self._sprites.get(stem[: -len(base_suffix)] + MECH_ASE_TEXTURE_SUFFIX)
                    phases = tuple(
                        render_heading_frames(
                            AseScene(
                                nodes=group, material_diffuses=scene.material_diffuses, frame_count=scene.frame_count
                            ),
                            texture,
                            ASE_FRAME_CANVAS_PX,
                        )
                        for group in groups
                    )
            except (AseParseError, OSError, ValueError):  # 单文件损坏跳过 → 回退现状
                phases = None
            if phases is not None and (
                len(phases) != WALK_PHASE_COUNT or any(len(frames) != HEADING_STEPS for frames in phases)
            ):
                phases = None  # 相位/朝向不全按未命中处理（选帧需全量网格）
        if phases is not None:
            self._gesture_stems_baked.add(stem)
        self._ase_gesture_phases[stem] = phases
        return phases

    def crater_overlay(self, seed: int, size_px: int) -> pygame.Surface | None:
        """T-C3 官方烧灼 overlay：``Data/Textures/64Overlays/Scorch*.tga``（RGBA 64×64
        半透明烟熏，官方设计即 alpha 叠加口径）。seed 确定性池选（渲染端 tile 派生，
        禁随机源先例）+ smoothscale 到 tile 尺寸；无资产/解析失败 → None（渲染层
        回退存量渐变，输出恒等）。"""
        overlays = self._crater_overlays
        if overlays is None:
            directory = self.root / "Data" / "Textures" / "64Overlays"
            pooled: list[pygame.Surface] = []
            if directory.is_dir():
                for path in sorted(directory.glob("Scorch*.tga")):
                    surface = _load_surface(path, opaque=False)
                    if surface is not None:
                        pooled.append(surface)
            self._crater_overlays = overlays = pooled
        if not overlays:
            return None
        key = (seed % len(overlays), size_px)
        cached = self._crater_overlay_scaled.get(key)
        if cached is None:
            cached = pygame.transform.smoothscale(overlays[key[0]], (size_px, size_px))
            self._crater_overlay_scaled[key] = cached
        return cached

    def move_cursor_frame(self, size_px: int) -> pygame.Surface | None:
        """T-C4 官方目标点光标帧：``Data/Art/cursors.fit`` [Cursor0]（walk 语义）段
        UV 取块 → smoothscale → 洋红色键提取（键控在缩放后：图集透明像素 RGB 仍
        携带洋红，先缩放会把键色混入美术边缘——未预乘 alpha 经典镶边；后键控让
        混色边随键删除）。图集优先 ``<FileName>a`` 变体（美术实测所在），base 回退；
        fit 缺失/段缺失/图集零命中 → None（渲染层回退程序化角框，输出恒等）。"""
        if size_px <= 0:
            return None
        cached = self._move_cursor_scaled.get(size_px)
        if cached is not None or (size_px in self._move_cursor_scaled):
            return cached
        base = self._move_cursor_base
        if not self._move_cursor_loaded:
            self._move_cursor_base = base = self._load_move_cursor()
            self._move_cursor_loaded = True
        scaled: pygame.Surface | None = None
        if base is not None:
            scaled = _chroma_keyed_surface(pygame.transform.smoothscale(base, (size_px, size_px)))
        self._move_cursor_scaled[size_px] = scaled
        return scaled

    def _load_move_cursor(self) -> pygame.Surface | None:
        """cursors.fit [Cursor0] → 原始图集 UV 块（不透明、键前态）；任一环节缺失 → None。

        fit 解析复用 parse_fit_sections（``[Cursor\\d+]`` 段名兼容既有段正则）；
        l/st 键：FileName/UNormal/VNormal/UWidth/VHeight（HotSpot 为鼠标指针语义，
        目标点标记居中 blit 不消费）。图集 alpha 通道全 0 无效 → opaque 强制置 255
        （色键在缩放后由 _chroma_keyed_surface 承载透明语义）。"""
        fit_path = self.root / "Data" / CURSORS_FIT_RELPATH
        if not fit_path.is_file():
            return None
        section = parse_fit_sections(fit_path.read_text(encoding="utf-8", errors="replace")).get(
            MOVE_CURSOR_SECTION_KEY
        )
        if section is None:
            return None
        file_name = section.get("FileName")
        if not isinstance(file_name, str):
            return None
        stem = file_name.lower().removesuffix(".tga")
        atlas_dir = self.root / "Data" / ART_DIR
        sheet: pygame.Surface | None = None
        for candidate in (stem + MOVE_CURSOR_SHEET_ALPHA_SUFFIX, stem):
            path = atlas_dir / f"{candidate}.tga"
            if not path.is_file():
                continue
            sheet = _load_surface(path, opaque=True)
            if sheet is not None:
                break
        if sheet is None:
            return None
        u, v = section.get("UNormal", 0), section.get("VNormal", 0)
        width = section.get("UWidth", section.get("Width"))
        height = section.get("VHeight", section.get("Height"))
        if not isinstance(u, int) or not isinstance(v, int):
            return None
        if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
            return None
        area = pygame.Rect(u, v, width, height).clip(pygame.Rect(0, 0, sheet.get_width(), sheet.get_height()))
        if area.width <= 0 or area.height <= 0:
            return None
        return sheet.subsurface(area)

    def sfx_index(self) -> dict[str, Path]:
        """T-C5 官方音效索引：``Data/Sound`` 根层 ``*.wav``（stem 小写 → Path，lazy 扫描）。

        只索引根层（Music/Pilots 子目录为音乐/语音，不入战斗 SFX 池——留痕）；
        大小写混排官方名（``sfx_ac20_fire.wav``/``sfx_ping3.WAV``）统一小写键。
        返回内部字典引用（消费方只读）。"""
        if self._sfx_index is None:
            directory = self.root / "Data" / "Sound"
            index: dict[str, Path] = {}
            if directory.is_dir():
                for path in sorted(directory.iterdir()):
                    if path.is_file() and path.suffix.lower() == ".wav":
                        index[path.stem.lower()] = path
            self._sfx_index = index
        return self._sfx_index

    def voice_index(self) -> dict[str, Path]:
        """F-C Betty 语音索引：``Data/Sound/Betty`` 层 ``*.wav``（stem 小写 → Path）。

        官方 Betty = logistics/任务事件语音（cmp_* 命名，38 条实测）；与战斗
        SFX 池（sfx_index 根层）分池——音量独立（prefs BettyVolume 官方键语义）。
        返回内部字典引用（消费方只读）。"""
        if self._voice_index is None:
            directory = self.root / "Data" / "Sound" / "Betty"
            index: dict[str, Path] = {}
            if directory.is_dir():
                for path in sorted(directory.iterdir()):
                    if path.is_file() and path.suffix.lower() == ".wav":
                        index[path.stem.lower()] = path
            self._voice_index = index
        return self._voice_index

    def pilots_index(self) -> dict[str, Path]:
        """G1 无线电语音索引：``Data/Sound/Pilots/Pilot*/plt{N}_{event}*.wav``。

        键 = ``p{N}:{event}``（event = 去 plt{N}_ 前缀 + 尾变体字母，如
        plt1_acknowledgeA → p1:acknowledge；radio.cpp messageInfo 表语义近似）。
        返回内部字典引用（消费方只读）。"""
        if self._pilots_index is None:
            root = self.root / "Data" / "Sound" / "Pilots"
            index: dict[str, Path] = {}
            if root.is_dir():
                for path in sorted(root.glob("Pilot*/*.wav")) + sorted(root.glob("Pilot*/*.WAV")):
                    stem = path.stem.lower()
                    parts = stem.split("_", 1)
                    if len(parts) == 2 and parts[0].startswith("plt"):
                        pilot = parts[0].removeprefix("plt")
                        event = parts[1].rstrip("abc")  # 尾变体 A/B/C 收敛基事件
                        index[f"p{pilot}:{event}"] = path
            self._pilots_index = index
        return self._pilots_index

    def _ase_frame_set(self, stem: str) -> tuple[pygame.Surface, ...] | None:
        """stem → 16 朝向原生帧（lazy 解析 + 预渲染，结果/负缓存均驻留）。"""
        cached = self._ase_frames.get(stem)
        if cached is not None:
            return cached
        if stem in self._ase_frames:
            return None  # 已负缓存（无 .ase / 解析失败）
        frames: tuple[pygame.Surface, ...] | None = None
        ase_path = self._find_ase(stem)
        if ase_path is not None:
            try:
                scene = parse_ase(ase_path)
                frames = render_heading_frames(
                    scene, self._sprites.get(stem + MECH_ASE_TEXTURE_SUFFIX), ASE_FRAME_CANVAS_PX
                )
            except (AseParseError, OSError, ValueError):  # 单文件损坏跳过 → 回退静态卡
                frames = None
            if frames is not None and len(frames) != HEADING_STEPS:
                frames = None  # 帧数不足按未命中处理（朝向选帧需全量 16 帧）
        self._ase_frames[stem] = frames
        return frames

    def _find_ase(self, stem: str) -> Path | None:
        """Data/TGL 下按 stem 大小写不敏感精确匹配 ``<stem>.ase``（无则 None）。"""
        directory = self.root / "Data" / ASE_DIR
        if not directory.is_dir():
            return None
        for path in sorted(directory.iterdir()):
            if path.is_file() and path.suffix.lower() == ".ase" and path.stem.lower() == stem:
                return path
        return None

    def _lookup(self, names: tuple[str, ...]) -> pygame.Surface | None:
        """按候选名匹配索引：先精确，再包含（最短 stem 优先，结果确定）。"""
        for name in names:
            surface = self._sprites.get(name)
            if surface is not None:
                return surface
        for name in names:
            matches = [stem for stem in self._sprites if name in stem]
            if matches:
                return self._sprites[min(matches, key=lambda s: (len(s), s))]
        return None

    @property
    def has_ground_assets(self) -> bool:
        """是否收录地面/覆盖资产（渲染层据此切换纹理地形与程序化色块）。"""
        return bool(self._ground_tiles) or bool(self._overlay_sequences) or bool(self._ground_sequences)

    @property
    def button_layout(self) -> ButtonLayout | None:
        """buttonlayout1280.fit 解析结果（lazy 缓存）：布局缺失/零部件零解析 → None。

        图集查找走 _sprites 索引（Data/Art 扫描既有收录 MCUI_* 图集）；结果缓存
        （fit 文件与图集在 pack 生命周期内不变，重复访问零开销）。"""
        if self._button_layout_loaded:
            return self._button_layout
        self._button_layout_loaded = True
        fit_path = self.root / "Data" / BUTTON_LAYOUT_FIT_RELPATH
        if not fit_path.is_file():
            return None
        sections = parse_fit_sections(fit_path.read_text(encoding="utf-8", errors="replace"))
        self._button_layout = _build_button_layout(sections, self._sprites)
        return self._button_layout

    @property
    def blip_sprite(self) -> pygame.Surface | None:
        """官方传感器 blip 位图（Data/Art/blip.tga 直引，H1——H3 程序化黄点收口）。"""
        if not self._blip_loaded:
            self._blip_loaded = True
            path = self.root / "Data" / "Art" / "blip.tga"
            if path.is_file():
                self._blip = _load_surface(path)
        return self._blip

    @property
    def mech_lab_layout(self) -> ButtonLayout | None:
        """mcl_mc.fit 官方装配 Lab 屏解析（lazy 缓存，V5）：布局缺失/零部件零解析 → None。

        复用 _build_button_layout 通用管线（Static0..46 图集铺底 + Button0..4 正常态
        进 pieces——与 buttonlayout1280.fit 同构）。图集查找先走 _sprites 索引
        （Data/Art 扫描收录 mcl_mc_*），未收录的引用 stem 按 Data/Art 按需补载。"""
        return self._fit_button_layout(LAB_LAYOUT_FIT_RELPATH)

    @property
    def main_menu_layout(self) -> ButtonLayout | None:
        """mcl_mm.fit 官方主菜单解析（lazy 缓存，V5b）：MissionBegin.cpp:226 直源。

        Static0..13 图集铺底（mcl_mm_1/2/3/5/12.tga 800×549 画布）+ Button0..9
        空白按钮板（256×32，TextID 无字符串表 → 文案本地叠加）。缺失/零解析 → None。"""
        return self._fit_button_layout(MAIN_MENU_FIT_RELPATH)

    @property
    def screen_transition_clips(self) -> tuple[AnimClip | None, AnimClip | None] | None:
        """mcl_mm.fit [InAnim]/[OutAnim] 屏切换过渡剪辑（lazy 缓存，A4）。

        mainmenu.cpp:125-126 直源（beginAnim/endAnim 块引用）——(入屏, 出屏) 二元组；
        fit 缺失 / 两块全缺 → None（渲染层过渡禁用，切屏输出逐字节不变）。单块缺失
        以 None 占位（只播另一段）。"""
        if isinstance(self._screen_transitions, tuple):
            return self._screen_transitions
        self._screen_transitions = None
        fit_path = self.root / "Data" / MAIN_MENU_FIT_RELPATH
        if fit_path.is_file():
            sections = parse_fit_sections(fit_path.read_text(encoding="utf-8", errors="replace"))
            in_anim = parse_anim_section(sections.get("InAnim", {}))
            out_anim = parse_anim_section(sections.get("OutAnim", {}))
            if in_anim is not None or out_anim is not None:
                self._screen_transitions = (in_anim, out_anim)
        return self._screen_transitions

    @property
    def campaign_tree(self) -> CampaignDef | None:
        """Data/Campaign/campaign.fit 官方战役树解析（lazy 缓存，B1）。

        LogisticsMissionInfo.cpp:77-261 init 直源（缺省链与进组规则见
        campaign_fit 模块注）。缺失/解析失败 → None（战役回退 demo 单指针）。
        缓存哨兵 _FIT_UNPARSED 区分「已解析为 None」与「未解析」。"""
        if self._campaign_tree is _FIT_UNPARSED:
            from pymc2.infrastructure.campaign_fit import load_campaign_tree

            self._campaign_tree = load_campaign_tree(self)
        return self._campaign_tree  # type: ignore[return-value]

    def _art_fit_relpath(self, stem: str) -> Path | None:
        """Data/Art fit 文件大小写不敏感解析（campaign.fit 组 OperationFile 值与
        磁盘文件名大小写不一致——mac 宽容 / CI Linux 严格，索引化双端一致）。"""
        if self._art_fit_index is None:
            index: dict[str, str] = {}
            art_dir = self.root / "Data" / "Art"
            if art_dir.is_dir():
                for path in sorted(art_dir.iterdir()):
                    if path.is_file() and path.suffix.lower() == ".fit":
                        index.setdefault(path.stem.lower(), path.name)
            self._art_fit_index = index
        name = self._art_fit_index.get(stem.strip().lower().removesuffix(".fit"))
        return Path("Art") / name if name is not None else None

    def operation_layout(self, operation_file: str) -> ButtonLayout | None:
        """组 OperationFile → 官方作战线布局（lazy 缓存，B2）。

        MissionSelectionScreen.cpp:141-259 直源：组段 OperationFile.fit 初始化
        Static/Text/Rect/Button（按钮 = 组内任务，MSG_FIRST_MISSION+i）。缺失 →
        None（选择屏回退程序化列表）。"""
        relpath = self._art_fit_relpath(operation_file)
        if relpath is None:
            return None
        return self._fit_button_layout(relpath)

    def mission_display_name(self, file_name: str) -> str:
        """任务 fit [MissionSettings] MissionName → 显示名（lazy 缓存，B2）。

        readMissionInfo :263-340 直源语义：TextID 缺字符串表 → FileName 回退
        （B1 留痕）。文件缺失 → FileName 原值。"""
        cached = self._mission_title_cache.get(file_name)
        if cached is not None:
            return cached
        title = file_name
        fit_path = self.root / "Data" / "Missions" / f"{file_name}.fit"
        if fit_path.is_file():
            from pymc2.infrastructure.campaign_fit import read_mission_settings

            settings = read_mission_settings(fit_path.read_text(encoding="utf-8", errors="replace"), file_name)
            if settings is not None and settings.mission_name:
                title = settings.mission_name
        self._mission_title_cache[file_name] = title
        return title

    @property
    def briefing_layout(self) -> ButtonLayout | None:
        """mcl_mn.fit 官方任务简报解析（lazy 缓存，V5b）：MissionBegin.cpp:262 直源。

        Static0..35 图集铺底（800×600 画布）+ Button0..5（PLAY=Button5 @666,536——
        与 mcl_mc.accept 同几何）。缺失/零解析 → None。"""
        return self._fit_button_layout(BRIEFING_FIT_RELPATH)

    @property
    def mission_select_layout(self) -> ButtonLayout | None:
        """MCL_CM_Layout.fit 官方任务选择解析（lazy 缓存，V5c）：MissionBegin.cpp:246 直源。

        CMStatic0..36 战役地图铺底（800×600 画布，无按钮段——地图区 CMRect3
        (439,92) 255×255 供任务列表叠加）。缺失/零解析 → None。"""
        return self._fit_button_layout(MISSION_SELECT_FIT_RELPATH, static_prefix="CMStatic", button_prefix=None)

    @property
    def mech_bay_layout(self) -> ButtonLayout | None:
        """MCL_MB_Layout.fit 官方机库解析（lazy 缓存，V5c）：MissionBegin.cpp:276 直源。

        MechBayStatic0..68 铺底 + MechBayButton0..7（BACK/PLAY 标准角）。缺失/零解析 → None。"""
        return self._fit_button_layout(
            MECH_BAY_FIT_RELPATH, static_prefix="MechBayStatic", button_prefix="MechBayButton"
        )

    @property
    def pilot_ready_layout(self) -> ButtonLayout | None:
        """MCL_PR_Layout.fit 官方驾驶员屏解析（lazy 缓存，V5c）：MissionBegin.cpp:302 直源。

        PilotReadyStatic0..74 铺底 + PilotReadyButton0..4（BACK/PLAY 标准角）。缺失/零解析 → None。"""
        return self._fit_button_layout(
            PILOT_READY_FIT_RELPATH, static_prefix="PilotReadyStatic", button_prefix="PilotReadyButton"
        )

    @property
    def purchase_layout(self) -> ButtonLayout | None:
        """mcl_m$.fit 官方购买屏解析（lazy 缓存，V5c）：MissionBegin.cpp:324 直源。

        Static0..38 铺底 + Button0..4（BACK/PLAY 标准角）。缺失/零解析 → None。"""
        return self._fit_button_layout(PURCHASE_FIT_RELPATH)

    @property
    def salvage_layout(self) -> ButtonLayout | None:
        """MCUI_MR_Layout.fit 官方打捞屏解析（lazy 缓存，B3）：MissionResults.cpp
        :53-66 直源（SalvageMechScreen::init@SalvageMechArea.cpp:129 前缀族）。

        SalvageAreaStatic0..31 铺底 + SalvageAreaButton0（DONE=101 @626,519）+
        SalvageAreaCheckBoxButton（列表项勾选框）。缺失/零解析 → None。"""
        return self._fit_button_layout(
            SALVAGE_FIT_RELPATH, static_prefix="SalvageAreaStatic", button_prefix="SalvageAreaButton"
        )

    @property
    def salvage_list_rect(self) -> pygame.Rect | None:
        """SalvageAreaRect3 打捞列表区（lazy 缓存，B3）：SalvageMechArea.cpp:145-152
        salvageListBox.init 直源（left/right/top/bottom 小写键实证）。

        缺失/键不全 → None（回退程序化列表区）。"""
        if self._salvage_list_rect is _FIT_UNPARSED:
            rect: pygame.Rect | None = None
            fit_path = self.root / "Data" / SALVAGE_FIT_RELPATH
            if fit_path.is_file():
                sections = parse_fit_sections(fit_path.read_text(encoding="utf-8", errors="replace"))
                area = sections.get("SalvageAreaRect3")
                if area is not None and {"left", "right", "top", "bottom"} <= area.keys():
                    rect = pygame.Rect(
                        int(area["left"]),
                        int(area["top"]),
                        int(area["right"]) - int(area["left"]),
                        int(area["bottom"]) - int(area["top"]),
                    )
            self._salvage_list_rect = rect
        return cast("pygame.Rect | None", self._salvage_list_rect)

    @property
    def pilot_review_layout(self) -> ButtonLayout | None:
        """W17 PilotReview 屏官方布局（lazy 缓存）：MCUI_MR_Layout.fit 同 fit 双屏
        （MissionResults.cpp:71-91 直源——打捞屏后驾驶员检阅屏）。

        PilotReviewScreen.cpp:125-126 LogisticsScreen::init 四前缀族直源——
        PilotReviewStatic0..18 铺底 + PilotReviewButton0（DONE @641,512）。
        缺失/零解析 → None（渲染层程序化面板回退）。"""
        return self._fit_button_layout(
            SALVAGE_FIT_RELPATH, static_prefix="PilotReviewStatic", button_prefix="PilotReviewButton"
        )

    @property
    def pilot_review_list_rect(self) -> pygame.Rect | None:
        """PilotReviewRect0 列表区（lazy 缓存）：PilotReviewArea.cpp:138 pilotListBox
        .init(rects[0]) 直源——fit 实证 29,75 → 586,569。缺失/键不全 → None。"""
        if self._pilot_review_list_rect is _FIT_UNPARSED:
            self._pilot_review_list_rect = self._read_fit_rect("PilotReviewRect0")
        return cast("pygame.Rect | None", self._pilot_review_list_rect)

    @property
    def pilot_review_kia_rect(self) -> pygame.Rect | None:
        """PilotReviewKIABox 首条 KIA 条目框（lazy 缓存）：DeadPilotListItem.cpp:375
        s_area->init(file, "PilotReviewKIABox") 直源——fit 实证 26,0 226×87
        （相对列表区滚动域坐标）。缺失/键不全 → None。"""
        if self._pilot_review_kia_rect is _FIT_UNPARSED:
            self._pilot_review_kia_rect = self._read_fit_rect("PilotReviewKIABox")
        return cast("pygame.Rect | None", self._pilot_review_kia_rect)

    def _read_fit_rect(self, section: str) -> pygame.Rect | None:
        """SALVAGE_FIT_RELPATH 单节 Rect 读取（left/right/top/bottom 小写键——
        salvage_list_rect 同构泛化）。缺失/键不全 → None。"""
        fit_path = self.root / "Data" / SALVAGE_FIT_RELPATH
        if not fit_path.is_file():
            return None
        sections = parse_fit_sections(fit_path.read_text(encoding="utf-8", errors="replace"))
        area = sections.get(section)
        if area is None or not {"left", "right", "top", "bottom"} <= area.keys():
            return None
        return pygame.Rect(
            int(area["left"]),
            int(area["top"]),
            int(area["right"]) - int(area["left"]),
            int(area["bottom"]) - int(area["top"]),
        )

    @property
    def loading_screen_layout(self) -> ButtonLayout | None:
        """mcl_loadingscreen.fit 官方载入屏解析（lazy 缓存，C1）：LoadScreen.cpp:344-346
        LogisticsScreen::init(file, "Static", ..., "AnimObject") 直源——AnimObject 前缀
        静态件泛化消费（18 statics 四边条带拼底 800×600，初帧 = 门合拢态原位；
        AnimObject17 官方脏数据 VHeight=48d 容错跳过）。门滑入/滑出动画
        （AnimationTopIn/Out 等八块）本波挂起留痕（静态初帧口径）。
        缺失/零解析 → None（渲染层回退程序化载入屏逐字节不变）。"""
        return self._fit_button_layout(LOADING_SCREEN_FIT_RELPATH, static_prefix="AnimObject", button_prefix=None)

    @property
    def options_layout(self) -> ButtonLayout | None:
        """mcl_options.fit 官方选项屏解析（lazy 缓存，C2）：OptionsScreenWrapper.cpp:36
        直源——Static0..38 铺底 + Button0..5（四页签 graphics/audio/gameplay/hotkeys
        + cancel/accept；OptionsArea.cpp:115 LogisticsScreen::init 同构前缀族）。
        缺失/零解析 → None（渲染层回退程序化选项屏逐字节不变）。"""
        return self._fit_button_layout(OPTIONS_FIT_RELPATH)

    @property
    def mechlopedia_layout(self) -> ButtonLayout | None:
        """mcl_en.fit 官方百科主屏解析（lazy 缓存，C3）：Mechlopedia.cpp:55 直源
        （LogisticsScreen::init Static/Text/Rect/Button 前缀族）——Static0..34 铺底 +
        Button0..7（页签/退出）。缺失/零解析 → None（回退程序化百科逐字节不变）。"""
        return self._fit_button_layout(MECHLOPEDIA_FIT_RELPATH)

    @property
    def mechlopedia_list_rect(self) -> pygame.Rect | None:
        """mcl_en.fit [Rect0] 官方列表区（lazy 缓存，C3）：Mechlopedia.cpp:67
        listBox.init(rects[0]) 直源——fit 注释「subheading list box」实证
        (25,268) 240×243。缺失/键不全 → None（回退程序化列表区）。"""
        if self._pedia_list_rect is _FIT_UNPARSED:
            rect: pygame.Rect | None = None
            fit_path = self.root / "Data" / MECHLOPEDIA_FIT_RELPATH
            if fit_path.is_file():
                sections = parse_fit_sections(fit_path.read_text(encoding="utf-8", errors="replace"))
                area = sections.get("Rect0")
                if area is not None and {"XLocation", "YLocation", "Width", "Height"} <= area.keys():
                    rect = pygame.Rect(
                        int(area["XLocation"]),
                        int(area["YLocation"]),
                        int(area["Width"]),
                        int(area["Height"]),
                    )
            self._pedia_list_rect = rect
        return cast("pygame.Rect | None", self._pedia_list_rect)

    @property
    def splash_logo(self) -> SplashLogoParts | None:
        """mcl_splashscreenintro.fit [AnimObject1] splash logo 件（lazy 缓存，C4）：
        MainMenu.cpp:56 SplashIntro::init 直源——logo tga @ XLocation,YLocation
        W×H（官方 fit 注释「// logo」实证）。件缺/图未命中 → None（回退程序化
        标题卡逐字节不变）。黑幕/白闪矩形件（AnimObject0/2 无 FileName）与
        淡入淡出动画（rectfade/logofade0/rect2fade）挂起留痕。"""
        if self._splash_logo is _FIT_UNPARSED:
            parts: SplashLogoParts | None = None
            fit_path = self.root / "Data" / SPLASH_FIT_RELPATH
            if fit_path.is_file():
                sections = parse_fit_sections(fit_path.read_text(encoding="utf-8", errors="replace"))
                area = sections.get("AnimObject1")
                if area is not None:
                    # 官方 fit 脏数据：AnimObject1 两次「l XLocation = 0」且无
                    # YLocation 键——按官方意图 (0,0) 互兑兜底（实测 800×600 画布
                    # 左上 logo 位）。
                    x_loc = area.get("XLocation", area.get("YLocation"))
                    y_loc = area.get("YLocation", area.get("XLocation"))
                    width, height = area.get("Width"), area.get("Height")
                    file_name = area.get("FileName")
                    if (
                        isinstance(x_loc, int)
                        and isinstance(y_loc, int)
                        and isinstance(width, int)
                        and isinstance(height, int)
                        and isinstance(file_name, str)
                    ):
                        logo = self._art_tga_surface(file_name)
                        if logo is not None:
                            parts = SplashLogoParts(dest=(x_loc, y_loc), size=(width, height), logo=logo)
            self._splash_logo = parts
        return cast("SplashLogoParts | None", self._splash_logo)

    def official_font(self, size: int) -> object | None:
        """官方 .d3f 字体（lazy 缓存，C5）：Assets/Graphics/AgencyFB 档位
        （fit 注释「use agency fb 14/17」直源语义——size≤15→14、16-18→17、
        ≥19→20）。解析失败/缺文件 → None（调用方回退系统字体口径）。"""
        from pymc2.infrastructure.d3f_font import D3FFont, parse_d3f

        size = int(size)
        if size in self._d3f_fonts:
            return cast("D3FFont | None", self._d3f_fonts[size])
        pick = 14 if size <= 15 else (17 if size <= 18 else 20)
        d3f_path = self.root / "Assets" / "Graphics" / f"agencyfb{pick}.d3f"
        font: D3FFont | None = parse_d3f(d3f_path) if d3f_path.is_file() else None
        self._d3f_fonts[size] = font
        return cast("D3FFont | None", font)

    def weapon_bolt_colors(self, weapon_id: str) -> WeaponBoltColors | None:
        """武器 id → 官方四段弹色（波3，lazy 缓存）：Data/Objects/{stem}.fit
        [BoltProjectileData] 直源——FrontRGB/MidEdgeRGB/MiddleRGB/BackRGB
        （weaponbolt.cpp:224-238 readIdULong；BGR→RGB 按 :304-306 bgrTorgb），
        MidEdge/Middle 缺省 0x00ffffff（:156-162 缺省链）、EdgeAlpha/BoltAlpha
        缺省 255。RGB 全 0 件（ac/erppc/mg/plaser 实证——非彩色路径）与激光系
        ProjectileLaserData 调色板索引色（ppc.fit uc f0Color=233——反查挂起
        留痕）不映射。无映射/缺件/缺 Front 或 Back（官方 Fatal 面）→ None
        （调用方回退程序化色系）。"""
        key = str(weapon_id).strip().lower()
        if key in self._bolt_colors:
            return self._bolt_colors[key]
        result = self._parse_bolt_colors(_BOLT_FIT_BY_WEAPON.get(key, ""))
        self._bolt_colors[key] = result
        return result

    def weapon_bolt_params(self, weapon_id: str) -> WeaponBoltParams | None:
        """W4：武器 .fit [BoltProjectileData] 几何参数直源（同 weapon_bolt_colors
        定位链；无段/无文件 → None——ppc 等 beam 类无段实证）。"""
        key = weapon_id.strip().lower()
        if key in self._bolt_params:
            return self._bolt_params[key]
        result = self._parse_bolt_params(_BOLT_FIT_BY_WEAPON.get(key, ""))
        self._bolt_params[key] = result
        return result

    def _parse_bolt_params(self, stem: str) -> WeaponBoltParams | None:
        try:
            stem = stem.strip().lower()
            if not stem:
                return None
            objects_dir = self.root / "Data" / "Objects"
            if not objects_dir.is_dir():
                return None
            path = objects_dir / f"{stem}.fit"
            if not path.is_file():
                target = f"{stem}.fit"
                match = next((p for p in objects_dir.iterdir() if p.is_file() and p.name.lower() == target), None)
                if match is None:
                    return None
                path = match
            section = parse_fit_sections(path.read_bytes().decode(errors="replace")).get("BoltProjectileData")
        except OSError:
            return None
        if section is None:
            return None
        values: list[float] = []
        for field in ("ProjectileLength", "BulgeLength", "BulgeWidth", "Velocity"):
            raw = section.get(field)
            if not isinstance(raw, (int, float)):
                return None
            values.append(float(raw))
        return WeaponBoltParams(*values)

    def weapon_fx_effects(self) -> dict[str, tuple[str | None, str | None, str | None, str | None]]:
        """W4：Data/Objects/Effects.csv 武器→fx 特效名映射直读（官方 weaponfx.cpp
        数据源，列序 weaponId/Effect/Flare/Hit/ObjectNumber/Miss/WeaponName 实测）。
        键 = Weapon Name 小写；值 = (trail, flare, hit, miss)（NONE → None）。
        文件缺失 → {}（wtype 级映射回退口径不变）。"""
        if self._weapon_fx is not None:
            return self._weapon_fx
        mapping: dict[str, tuple[str | None, str | None, str | None, str | None]] = {}
        path = self.root / "Data" / "Objects" / "Effects.csv"
        if path.is_file():
            for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
                fields = [field.strip() for field in raw.split(",")]
                if len(fields) < 7 or not fields[0].isdigit() or fields[6] in ("", "Weapon Name"):
                    continue

                def _name(value: str) -> str | None:
                    return None if value in ("", "NONE") else value

                mapping[fields[6].lower()] = (
                    _name(fields[1]),
                    _name(fields[2]),
                    _name(fields[3]),
                    _name(fields[5]),
                )
        self._weapon_fx = mapping
        return mapping

    def mission_fit(self, mission_name: str) -> object | None:
        """官方任务 .fit（波5，lazy 缓存）：Data/Missions/{name}.fit →
        MissionFitDef（敌方编制/任务元数据/光照直读）。缺件/缺段 → None
        （调用方回退程序化编制口径）。"""
        from pymc2.infrastructure.mission_fit import MissionFitDef, parse_mission_fit

        key = str(mission_name).strip().lower()
        if key in self._mission_fits:
            return cast("MissionFitDef | None", self._mission_fits[key])
        missions_dir = self.root / "Data" / "Missions"
        path: Path | None = None
        if missions_dir.is_dir():
            exact = missions_dir / f"{key}.fit"
            if exact.is_file():
                path = exact
            else:
                path = next((p for p in missions_dir.iterdir() if p.is_file() and p.name.lower() == f"{key}.fit"), None)
        result = parse_mission_fit(path) if path is not None else None
        self._mission_fits[key] = result
        return cast("MissionFitDef | None", result)

    def _parse_bolt_colors(self, stem: str) -> WeaponBoltColors | None:
        stem = stem.strip().lower()
        if not stem:
            return None
        objects_dir = self.root / "Data" / "Objects"
        if not objects_dir.is_dir():
            return None
        path = objects_dir / f"{stem}.fit"
        if not path.is_file():
            match = next((p for p in objects_dir.iterdir() if p.is_file() and p.name.lower() == f"{stem}.fit"), None)
            if match is None:
                return None
            path = match
        try:
            section = parse_fit_sections(path.read_bytes().decode(errors="replace")).get("BoltProjectileData")
        except OSError:
            return None
        if section is None:
            return None
        front, back = section.get("FrontRGB"), section.get("BackRGB")
        if not isinstance(front, int) or not isinstance(back, int):
            return None  # 官方 Fatal 面（weaponbolt.cpp:226/238）
        mid_edge = section.get("MidEdgeRGB")
        middle = section.get("MiddleRGB")
        edge_alpha = section.get("EdgeAlpha")
        bolt_alpha = section.get("BoltAlpha")

        def rgb(value: object, default: int) -> tuple[int, int, int]:
            raw = value if isinstance(value, int) else default
            return (raw & 0xFF, (raw >> 8) & 0xFF, (raw >> 16) & 0xFF)  # BGR→RGB（bgrTorgb 语义）

        def alpha(value: object) -> int:
            return value if isinstance(value, int) else 255

        return WeaponBoltColors(
            front=rgb(front, 0xFFFFFF),
            mid_edge=rgb(mid_edge, 0xFFFFFF),
            middle=rgb(middle, 0xFFFFFF),
            back=rgb(back, 0xFFFFFF),
            edge_alpha=max(0, min(255, alpha(edge_alpha))),
            bolt_alpha=max(0, min(255, alpha(bolt_alpha))),
        )

    @property
    def loading_bar(self) -> LoadingBarParts | None:
        """mcl_loadingscreen.fit [LoadingBar] 官方进度条双件（lazy 缓存，C1）：
        前景 FileName（Bar）+ 底图 backgroundFileName（BarEmpty）@ XLocation,YLocation
        W×H（800 口径 251,203 297×32）。件不全/图未命中 → None（回退程序化进度条）。"""
        if self._loading_bar is _FIT_UNPARSED:
            parts: LoadingBarParts | None = None
            fit_path = self.root / "Data" / LOADING_SCREEN_FIT_RELPATH
            if fit_path.is_file():
                sections = parse_fit_sections(fit_path.read_text(encoding="utf-8", errors="replace"))
                area = sections.get("LoadingBar")
                if area is not None:
                    dest = _section_pos(area, "XLocation", "YLocation")
                    width, height = area.get("Width"), area.get("Height")
                    fill_name, back_name = area.get("FileName"), area.get("backgroundFileName")
                    if (
                        dest is not None
                        and isinstance(width, int)
                        and isinstance(height, int)
                        and isinstance(fill_name, str)
                        and isinstance(back_name, str)
                    ):
                        fill = self._art_tga_surface(fill_name)
                        back = self._art_tga_surface(back_name)
                        if fill is not None and back is not None:
                            parts = LoadingBarParts(dest=dest, size=(width, height), fill=fill, back=back)
            self._loading_bar = parts
        return cast("LoadingBarParts | None", self._loading_bar)

    def _art_tga_surface(self, file_name: str) -> pygame.Surface | None:
        """Art 贴图名 → Surface：_sprites 索引（Art 目录已全量收录）→ Data/Art
        按需补载 → None。stem 小写归一（官方 CharLower 口径）。"""
        stem = file_name.lower().removesuffix(".tga")
        surface = self._sprites.get(stem)
        if surface is not None:
            return surface
        tga_path = self.root / "Data" / "Art" / f"{stem}.tga"
        if tga_path.is_file():
            return _load_surface(tga_path)
        return None

    def _fit_button_layout(
        self,
        relpath: Path,
        static_prefix: str = _BUTTON_STATIC_PREFIX,
        button_prefix: str | None = _BUTTON_PREFIX,
    ) -> ButtonLayout | None:
        """fit 布局 → ButtonLayout 共享管线（V5/V5b/V5c 六屏同构）：段解析 + 图集
        查找（_sprites 索引先行，Data/Art 按需补载）→ _build_button_layout（前缀
        泛化——后勤壳各屏自定义命名直通）。"""
        cached = self._fit_layout_cache.get(relpath, _FIT_UNPARSED)
        if cached is not _FIT_UNPARSED:
            return cast("ButtonLayout | None", cached)
        fit_path = self.root / "Data" / relpath
        layout: ButtonLayout | None = None
        if fit_path.is_file():
            sections = parse_fit_sections(fit_path.read_text(encoding="utf-8", errors="replace"))
            sheets = dict(self._sprites)
            art_dir = self.root / "Data" / "Art"
            for section in sections.values():
                file_name = section.get("FileName")
                if not isinstance(file_name, str):
                    continue
                stem = file_name.lower().removesuffix(".tga")
                if stem in sheets:
                    continue
                tga_path = art_dir / f"{stem}.tga"
                if tga_path.is_file():
                    sheet = _load_surface(tga_path)
                    if sheet is not None:
                        sheets[stem] = sheet
            layout = _build_button_layout(sections, sheets, static_prefix=static_prefix, button_prefix=button_prefix)
        self._fit_layout_cache[relpath] = layout
        return layout

    @property
    def fx_library(self) -> FxLibrary | None:
        """Data/Effects/mc2.fx 官方特效库直源解析（lazy 缓存，V4）。

        全 904 spec 流消费到 EOF 为成功口径（parse_fx_library）；文件缺失或流损坏
        （FxParseError）→ None——FXDirector 降级现状程序化特效，零行为差。"""
        if self._fx_library_loaded:
            return self._fx_library
        self._fx_library_loaded = True
        path = self.root / "Data" / "Effects" / "mc2.fx"
        if not path.is_file():
            return None
        try:
            self._fx_library = parse_fx_library(path.read_bytes())
        except FxParseError:
            self._fx_library = None
        return self._fx_library

    def _family_pool(self, family: str) -> tuple[pygame.Surface, ...]:
        """族 → 候选帧元组（V11）：该族生物群系 JPG 派生帧（stem 排序 + 帧行主序）在前，
        该族 TGA（stem 排序）在后；来源缺省返回空元组（由调用方决定回退链）。"""
        sequences = tuple(
            frame
            for stem in sorted(self._ground_sequences)
            if ground_family(stem) == family
            for frame in self._ground_sequences[stem]
        )
        tiles = tuple(self._ground_tiles[stem] for stem in sorted(self._ground_tiles) if ground_family(stem) == family)
        return sequences + tiles

    def ground_pool(self, terrain_kind: str) -> tuple[pygame.Surface, ...]:
        """terrain_kind → 候选纹理元组（V11 族池）：grass=Forest 派生帧（缺族回退
        detail 系列）、dirt=Desert 派生帧（缺族回退 detail 系列）、rock=Volcanic/
        Lunar/Tundra 派生帧、water=Water 系列（64 + Defaults）、road=2lanedirt 按
        帧号；Cement 城镇地形与未登记 kind 恒空池。回退链保证旧缓存（仅 Detail/
        Cement）行为与 V1 逐像素一致（结果确定，seed 取模选张帧内确定性）。"""
        kind = terrain_kind.strip().lower()
        cached = self._ground_pools.get(kind)
        if cached is not None:
            return cached
        pool: tuple[pygame.Surface, ...] = ()
        if kind == "grass":
            pool = self._family_pool("grass") or self._family_pool(LEGACY_GROUND_PREFIX)
        elif kind == "dirt":
            pool = self._family_pool("dirt") or self._family_pool(LEGACY_GROUND_PREFIX)
        elif kind == "rock":
            pool = self._family_pool("rock")
        elif kind == "water":
            pool = self._family_pool("water")
        elif kind == "road":
            pool = self._overlay_sequences.get(ROAD_SEQUENCE_PREFIX, ())
        self._ground_pools[kind] = pool
        return pool

    def ground_tile_by_index(
        self,
        texture_id: int,
        terrain_type: int,
        fallback_kind: str = "grass",
    ) -> pygame.Surface | None:
        """pak texture_id → Textures/64/ TGA（查表优先）→ triple fallback → None。

        W1 任务 1：pak packet 0 textureData 字段（u32@16）→ 官方纹理优先渲染，
        triple fallback chain：
            1. texture_id in _texture_index → load TGA → force alpha=255 → scale to 64px
            2. texture_id not in _texture_index → load "undefined.tga" (stem="undefined")
            3. "undefined.tga" missing → ground_pool(fallback_kind)[0] (JPG pool first frame)
            4. ground_pool empty → None (renderer draws solid color tile)

        Args:
            texture_id: pak packet 0 textureData 字段（u32）
            terrain_type: pak packet 0 terrainType 字段（u32，当前版本未消费）
            fallback_kind: JPG 池回退族（grass/dirt/rock/water/cement）

        Returns:
            纹理 Surface（64×64 px 缩放），优先 TGA；TGA 不存在时回退 ground_pool；
            ground_pool 返回空列表时返回 None（调用方兜底程序化色块）。
        """
        # 路径 1：texture_id 查表 → Textures/64/*.tga
        tga_path = self._texture_index.get(texture_id)
        if tga_path is not None:
            surface = _load_surface(tga_path, opaque=True)  # alpha=255 强制不透明
            if surface is not None:
                # 缩放到 64×64 px（统一 tile 渲染尺寸）
                if surface.get_size() != (64, 64):
                    surface = pygame.transform.scale(surface, (64, 64))
                return surface

        # 路径 2：undefined.tga fallback
        if self._undefined_tga_path is not None and self._undefined_tga_path.is_file():
            surface = _load_surface(self._undefined_tga_path, opaque=True)
            if surface is not None:
                if surface.get_size() != (64, 64):
                    surface = pygame.transform.scale(surface, (64, 64))
                return surface

        # 路径 3：JPG 池回退（V1.1 程序化池）
        pool = self.ground_pool(fallback_kind)
        if pool:
            return pool[0]  # 取首帧（确定性回退）

        # 路径 4：None（渲染层回退程序化色块）
        return None

    def knows_texture(self, texture_id: int) -> bool:
        """texture_id 是否命中 Textures/64/ 查表索引（W1 §1.4.1 保守门控）。

        Day-1 实测（2026-11-28）：mc2_01.pak textureData 值域 16711680-16777945
        （≈0xFF02DA / 0xFFFFFF99，打包 RGBA 颜色），"纹理索引"假设证伪 → 渲染侧
        仅在索引命中时启用 TGA 查表，未命中回退 JPG 池（零破坏）。
        """
        return texture_id in self._texture_index

    def resolve_ground(self, terrain_kind: str, seed: int = 0) -> pygame.Surface | None:
        """terrain_kind → 地面纹理：候选池按 ``seed % len`` 确定性选张（同 seed 同结果，
        帧内确定性）；池空（未注入资产/未登记 kind）→ None（渲染层回退程序化色块）。"""
        pool = self.ground_pool(terrain_kind)
        if not pool:
            return None
        return pool[seed % len(pool)]

    def scaled_ground_tile(self, terrain_kind: str, seed: int, size_px: int) -> pygame.Surface | None:
        """解析并缩放到 tile 绘制尺寸（按 (kind, 归一化 seed, size) 缓存，避免逐帧 smoothscale）。"""
        pool = self.ground_pool(terrain_kind)
        if not pool:
            return None
        normalized = seed % len(pool)
        cache_key = (terrain_kind.strip().lower(), normalized, size_px)
        if cache_key in self._ground_scaled_cache:
            return self._ground_scaled_cache[cache_key]
        surface = pool[normalized]
        scaled: pygame.Surface | None = surface
        if surface.get_size() != (size_px, size_px):
            scaled = pygame.transform.smoothscale(surface, (size_px, size_px))
        self._ground_scaled_cache[cache_key] = scaled
        return scaled

    def resolve_environment(self, kind: str) -> pygame.Surface | None:
        """环境物件 kind → 精灵：别名表（tree/greenhouse/mech_wreck 等）→ ``_x``/``_dam``
        变体派生 → 包含匹配（最短 stem 优先）→ None；结果缓存。"""
        key = kind.strip().lower()
        if not key:
            return None
        if key in self._env_resolve_cache:
            return self._env_resolve_cache[key]
        sprite = self._lookup_environment(self._environment_candidates(key))
        self._env_resolve_cache[key] = sprite
        return sprite

    def scaled_environment_sprite(self, kind: str, size_px: int) -> pygame.Surface | None:
        """解析并缩放到装饰绘制尺寸（逐 (kind, size) 缓存）；未命中 → None。"""
        cache_key = (kind.strip().lower(), size_px)
        if cache_key in self._env_scaled_cache:
            return self._env_scaled_cache[cache_key]
        sprite = self.resolve_environment(kind)
        scaled: pygame.Surface | None = sprite
        if sprite is not None and sprite.get_size() != (size_px, size_px):
            scaled = pygame.transform.smoothscale(sprite, (size_px, size_px))
        self._env_scaled_cache[cache_key] = scaled
        return scaled

    def _environment_candidates(self, key: str) -> tuple[str, ...]:
        """kind → 候选 stem 序列：别名直译；``_x``/``_dam`` 后缀按 MC2 命名约定
        追加「基名+变体词」（去下划线直拼：tree_x → a_pine&palmx）与「基名本身」
        两个变体候选（greenhouse_dam 命中受损变体、tree_x 命中摧毁变体）。"""
        stem = ENVIRONMENT_ALIASES.get(key, key)
        candidates = [stem]
        for suffix in ENVIRONMENT_VARIANT_SUFFIXES:
            if key.endswith(suffix):
                base = ENVIRONMENT_ALIASES.get(key[: -len(suffix)], key[: -len(suffix)])
                candidates.append(base + suffix.lstrip("_"))
                candidates.append(base)
        return tuple(candidates)

    def _lookup_environment(self, candidates: tuple[str, ...]) -> pygame.Surface | None:
        """环境精灵匹配：先精确，再包含（最短 stem 优先，结果确定）。"""
        for stem in candidates:
            surface = self._sprites.get(stem)
            if surface is not None:
                return surface
        for stem in candidates:
            matches = [s for s in self._sprites if stem in s]
            if matches:
                return self._sprites[min(matches, key=lambda s: (len(s), s))]
        return None
