"""PyMC2 入口：M5 战役演示（任务链+整备闭环）+ M6 脚本驱动 + M4 AI 指挥官。

游戏循环体拆为 create_game / handle_event / run_frame，供 e2e 测试以 dummy
驱动 + event.post 复用同一套逻辑。玩家全部战术指令以 TacticalOrder
（origin=PLAYER）经 OrderDispatcher 下发；AiCommander 每帧经 update()
按 N tick 间隔产出指令，与玩家指令同源同路径。自动交战（M7）：FREE 姿态机甲
对射程内最近敌机甲自动锁定开火，由 BattleService.tick 产出 origin=SELF 指令
经同一 dispatcher 下发（显式指定目标优先，HOLD 火力纪律不自动开火）。

两种模式（命令行）：
- 默认 = **交互模式**：真人可玩。玩家侧机甲不经 AiCommander（框选/右键移动/
  F 火力姿态走既有 handle_event 输入链路，指令 origin=PLAYER 经
  OrderDispatcher 下发；开火交给自动交战），敌方保留 AiCommander goal 分解；
  键盘操控（用户反馈：Mac 上鼠标移动不便）：方向键/WASD 选中组沿方向移动
  KEYBOARD_MOVE_TILES 格（编队平行偏移；单击一段、长按连续续段），Q 键托管
  开关（挂上/解除玩家侧 AiCommander，辅助决策语义：手动指令覆盖 AI，
  下一决策周期 AI 可能重新接管）；
- ``--demo`` = 双侧 AI 自动演示（原 main 行为）：玩家侧也由 AiCommander 指挥
  （Q 键托管无效）。

两种模式均沿用 M5 任务链 + 首关任务脚本 + 结算/整备文本摘要。
MC2 资产默认自动发现（env ``PYMC2_MC2_ASSETS`` → ``~/.pymc2/mc2-assets``），
``--mc2-assets <本地路径>`` 显式覆盖；未发现/加载失败时降级程序化绘制
（仅限本机学习，不打包不再分发）。
"""

from __future__ import annotations

import argparse
import contextlib
import math
import os
import random
import sys
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pygame

from pymc2.domain.elevation import ElevationGrid, MutableElevationGrid, generate_hills
from pymc2.domain.entities.mech import MAP_TILES, TILE_SIZE_PX, Faction, FireMode, Mech
from pymc2.domain.entities.mech_chassis import MechLocation
from pymc2.domain.loadout import LoadoutConfig
from pymc2.domain.mission_systems import ArtilleryStrike
from pymc2.domain.orders.tactical_order import OrderOrigin, OrderType, TacticalOrder
from pymc2.domain.save_game import build_save, restore_battle
from pymc2.domain.scripting.mission_script import (
    ScriptContext,
    ScriptEngine,
    load_mission_script,
)
from pymc2.domain.terrain_rules import default_road_tiles
from pymc2.infrastructure.keymap import BINDINGS, load_key_bindings  # W11 键位重映射
from pymc2.infrastructure.mc2_assets import ButtonLayout, MC2AssetPack, default_pack_root
from pymc2.infrastructure.mission_pak import (
    MissionTerrain,
    WaterParams,
    load_mission_pak,
    load_mission_water,
    scenario_tune_from_fit,  # W9 任务曲直源（mission fit scenarioTuneNum）
)
from pymc2.infrastructure.prefs import DEFAULT_VIEW as DEFAULT_CAMERA_VIEW
from pymc2.infrastructure.prefs import (
    load_camera_views,
    load_volumes,
    load_window_prefs,
    save_camera_views,
    save_volumes,
    save_window_prefs,
)
from pymc2.presentation.audio import AudioBus
from pymc2.presentation.briefing import (
    BriefingData,
    build_briefing_data,
    draw_briefing,
    is_confirm_key,
    official_deploy_rect,
)
from pymc2.presentation.camera_ctl import CameraController
from pymc2.presentation.force_group_bar import draw_force_group_bar
from pymc2.presentation.keyboard_ref import draw_keyboard_ref
from pymc2.presentation.load_screen import (
    LOAD_SCREEN_MIN_S,
    IntroScreenState,
    LoadScreenState,
    draw_intro_screen,
    draw_load_screen,
)
from pymc2.presentation.logistics_shell import SHELL_OFFSET  # C1 载入屏画布居中（与整备壳同源）
from pymc2.presentation.main_menu import (
    OFFICIAL_MISSION_LIST_RECT,
    MainMenuState,
    MissionSelectState,
    draw_main_menu,
    draw_mission_select,
    mission_list_step,
    mission_titles,
    official_menu_rects,
)
from pymc2.presentation.mech_lab import MechLabState, draw_mech_lab, handle_mech_lab_event
from pymc2.presentation.mechlopedia import (
    MechlopediaState,
    draw_mechlopedia,
    handle_mechlopedia_event,
)
from pymc2.presentation.operation_select import OPERATION_BACK, OperationSelectState, draw_operation_select
from pymc2.presentation.options_menu import (
    OptionsMenuState,
    draw_options_menu,
    handle_options_click,
    handle_options_event,
)
from pymc2.presentation.particles import FXDirector
from pymc2.presentation.pilot_panel import PilotPanelState, draw_pilot_panel, handle_pilot_event
from pymc2.presentation.pilot_review import (
    PILOT_REVIEW_CONFIRM,
    PilotReviewEntry,
    PilotReviewState,
    draw_pilot_review_screen,
)
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX, Renderer, plan_decorations
from pymc2.presentation.renderer3d import Renderer3D
from pymc2.presentation.salvage_screen import SALVAGE_CONFIRM, SalvageItem, SalvageMechState, draw_salvage_screen
from pymc2.presentation.screen_transition import ScreenSwitch, ScreenTransition
from pymc2.presentation.tactical_hud import bake_minimap
from pymc2.services.ai_commander import AiCommander
from pymc2.services.battle_service import BattleService, create_m2_battle
from pymc2.services.campaign_state import C_BILLS, CampaignState, start_campaign
from pymc2.services.mission_chain import MissionChain, MissionDef, MissionResult
from pymc2.services.mission_pak_builder import MissionPakBuildError, build_battle_from_mission_pak
from pymc2.services.order_dispatcher import OrderDispatcher
from pymc2.services.refit_service import HIRE_COST_RP, ROSTER_UNIT_PREFIX, RefitService, assign_pilot
from pymc2.services.salvage_service import SALVAGE_BASE_RP, SalvageService
from pymc2.services.save_service import SaveError, SaveService
from pymc2.services.sensor_service import DEFAULT_SENSOR_RADIUS_TILES

SAVE_KEY = pygame.K_o  # W4 快存（交互模式专属，--demo 忽略）
LOAD_KEY = pygame.K_i  # W4 快读
ROSTER_KEY = pygame.K_r  # W8 驾驶员面板（D6；键位冲突核对：WASD/方向键/F/Q/L/O/I/M 已占，R 空闲）
MECHLOPEDIA_KEY = pygame.K_p  # G3 机体百科（键位冲突核对：P 空闲；ESC 退）
KEYBOARD_REF_KEY = pygame.K_h  # G3 键位帮助浮层（键位冲突核对：H 空闲；任意键关）
BATTLE_LOG_KEY = pygame.K_v  # R9 战报追踪浮层开关（键位冲突核对：V 空闲）
_SAVE_SERVICE = SaveService()

# F-B 相机视图预设（官方 F2-F5 召回 / CTRL+F2-F5 赋槽——missiongui.cpp:2413-2434
# setCameraView(0-3) + cameraAssign0-3 直源；键位空闲已核：F2-F5 未绑定）。
CAMERA_VIEW_KEYS = (pygame.K_F2, pygame.K_F3, pygame.K_F4, pygame.K_F5)

FIRE_MODE_KEY = pygame.K_f  # W11 缺省显示值；消费点走 BINDINGS 查表（重绑即时生效）
AUTO_COMMAND_KEY = pygame.K_q  # 托管开关（用户反馈：Q 键，A 回归左移；消费点同上走 BINDINGS）
PAUSE_KEY = pygame.K_SPACE  # 2.16 暂停切换（结算 overlay 独立循环先消费空格=继续，互斥）
PANEL_TAB_KEY = pygame.K_TAB  # H5 底栏页签循环（原版 buttons 12-14 点击切页——Mac 键位重排 TAB）
JUMP_KEY = pygame.K_j  # 2.29 JumpJet（原版按钮 ID=4 语义；键位空闲已核：J 未绑定）
# T6-3 变速（RTT 时间控制——原版仅暂停，REPLICATION_REVIEW §3 D1）：[ 减速 / ] 加速
# （键位空闲已核：方括号未绑定）；档位序列含 1.0 = 原速复位。
TIME_SCALE_DOWN_KEY = pygame.K_LEFTBRACKET
TIME_SCALE_UP_KEY = pygame.K_RIGHTBRACKET
TIME_SCALES = (0.25, 0.5, 1.0, 2.0, 4.0)

# H2 攻击模式键组（原版 commands 表 missiongui.cpp:198-209 直源；Mac 键盘裁决
# 2026-12-18：WASD/方向键移动保留（用户反馈 touchpad 移动不便）→ 原版攻击模式
# 组加 Option(ALT) 前缀重排——原版语义全保留 + 前缀留痕；全表进 H 帮助浮层）。
ATTACK_MODE_KEYS: dict[int, str] = {
    pygame.K_s: "short",  # 原版 KEY_S 短程攻击（mState_SHRTRNG_ATTACK）
    pygame.K_m: "medium",  # 原版 KEY_M 中程攻击
    pygame.K_l: "long",  # 原版 KEY_L 远程攻击
    pygame.K_a: "energy",  # 原版 KEY_A 能量武器
    pygame.K_d: "default",  # 原版 KEY_D 默认攻击
}
ATTACK_MODE_RANGE_FACTOR: dict[str, float] = {
    "short": 1 / 3,  # 射程三档上界（原版 S/M/L 射程层语义的同构近似）
    "medium": 2 / 3,
    "long": 1.0,
}
ATTACK_MODE_LABELS: dict[str, str] = {
    "short": "短程攻击",
    "medium": "中程攻击",
    "long": "远程攻击",
    "energy": "能量武器",
    "default": "默认攻击",
}
# H2 部位瞄准（原版小键盘 2/5/8 = 腿/臂/头，missiongui.cpp:219-221 aimLeg/aimArm/
# aimHead；Mac 无小键盘 → ALT+2/5/8 重排；legs/arms 双侧组取单侧单弹丸近似）。
AIM_MODE_KEYS: dict[int, MechLocation] = {
    pygame.K_2: MechLocation.LL,
    pygame.K_5: MechLocation.RA,
    pygame.K_8: MechLocation.HEAD,
}
AIM_MODE_LABELS: dict[MechLocation, str] = {
    MechLocation.LL: "腿部",
    MechLocation.RA: "手臂",
    MechLocation.HEAD: "头部",
}
AIRSTRIKE_KEY = pygame.K_u  # H2 空袭（原版小键盘 * sendAirstrike，missiongui.cpp:268；Mac 无小键盘重排）
# H3 指令键组（missiongui.cpp:223-227 直源；Mac 保留 PageUp/Down/End 原生键值）。
POWER_DOWN_KEY = pygame.K_PAGEDOWN  # 原版 KEY_NEXT powerDown（停机）
POWER_UP_KEY = pygame.K_PAGEUP  # 原版 KEY_PRIOR powerUp（启机）
EJECT_KEY = pygame.K_END  # 原版 KEY_END eject（弹射）
RUN_KEY = pygame.K_SPACE  # 原版 KEY_SPACE changeSpeed 跑/走（SHIFT 前缀重排——SPACE 保留暂停）
RUN_SPEED_FACTOR = 1.5  # 跑/走档速度系数（原版 changeSpeed 默认速度档语义同构近似）
SENSOR_STRIKE_KEY = pygame.K_k  # H3 传感器打击（原版小键盘 / sendSensorStrike，missiongui.cpp:269；Mac 无小键盘重排）
FORMATION_KEY_FIRST = pygame.K_1  # 2.14 编队：K_1..K_9（Ctrl+数字创建 / 裸数字召回；现无 K_1-9 绑定）
FORMATION_KEY_LAST = pygame.K_9
FORMATION_INDEX_FIRST = 1
FORMATION_INDEX_LAST = 9
# 键盘移动键位（用户反馈：Mac 上鼠标移动操作不便）：方向键四方向全支持；
# WASD 全向（Q 键托管让出 A 后四键齐备）。KEYDOWN 触发单击一段；
# 长按由 run_frame 每帧轮询续段（_poll_held_move）。
# W11：箭头组固定保留（防重绑失联）+ WASD 四向走 BINDINGS 查表（重绑即时生效）。
MOVE_ARROW_DIRECTIONS: dict[int, tuple[int, int]] = {
    pygame.K_UP: (0, -1),
    pygame.K_DOWN: (0, 1),
    pygame.K_LEFT: (-1, 0),
    pygame.K_RIGHT: (1, 0),
}


def _move_key_directions() -> dict[int, tuple[int, int]]:
    """箭头组 + BINDINGS 四向（WASD 缺省）合成查表——keymap 重绑后即时生效。"""
    return {
        **MOVE_ARROW_DIRECTIONS,
        BINDINGS["move_up"]: (0, -1),
        BINDINGS["move_down"]: (0, 1),
        BINDINGS["move_left"]: (-1, 0),
        BINDINGS["move_right"]: (1, 0),
    }


MOVE_KEY_DIRECTIONS: dict[int, tuple[int, int]] = _move_key_directions()  # 模块级缺省快照（存量引用兼容）
KEYBOARD_MOVE_TILES = 5  # 单次按键沿方向移动的格数（模块常量，可调）
MAX_FRAME_DT_S = 0.1
# W13 固定逻辑步长（高帧率 B2）：模拟只消费固定 1/60 步长序列（确定性——
# 回放/锁步前提；真实时钟抖动不入模拟）。渲染帧解耦：accumulator 累积真实
# elapsed → N 子步 + 渲染插值（render_alpha）。存量 run_frame(game, dt) 直调
# 语义零扰动（测试/回放确定性输入域）。
SIMULATION_DT_S = 1.0 / 60.0
MAX_SIM_STEPS_PER_FRAME = 6  # 螺旋死亡钳制（= MAX_FRAME_DT_S / SIMULATION_DT_S 上取整域）
CLICK_MAX_DRAG_PX = 4.0  # 拖拽位移低于该阈值视为单击（保留 M1 单击选中路径）
MAX_RETRIES_PER_MISSION = 3  # demo 同任务连续战败上限（防自动演示死循环）
SETTLEMENT_CONFIRM_TIMEOUT_S = 6.0  # 结算画面停留上限（按键/点击可提前继续）
SETTLEMENT_CONTINUE_KEYS = frozenset({pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE})
# R9 结算屏防误触（R5 简报冷却同口径）：战斗连点余波会「即开即关」结算屏——
# 打开首 24 帧（0.4s）确认零消费；QUIT 恒受理。
SETTLEMENT_MISCONFIRM_GUARD_FRAMES = 24
# R10-④ 出击部署缓冲（用户反馈「点击出击就已经开始战斗」——官方简报后有部署摆位
# 阶段再开战）：确认进战斗后 3 秒冻结期，倒计时后开战；期间玩家可下令摆位（指令
# 即刻受理、tick 冻结生效于开战）。
DEPLOY_FREEZE_S = 3.0


def _default_script_path() -> Path:
    """示例任务脚本路径（仓库 data/missions，与 cwd 无关）。"""
    return Path(__file__).resolve().parents[2] / "data" / "missions" / "m1_river_crossing.json"


def parse_args(argv: Sequence[str] = ()) -> argparse.Namespace:
    """命令行参数：默认交互模式（真人手操 vs 敌方 AI），``--demo`` 双侧 AI 自动演示。"""
    parser = argparse.ArgumentParser(
        prog="pymc2",
        description=(
            "PyMC2 实时战术（MechCommander 2 复刻学习项目）。"
            "默认交互模式：框选 → 右键移动 → 射程内自动交战开火 → F 火力姿态；"
            "--demo 切双侧 AI 自动演示。"
        ),
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="双侧 AI 自动演示（玩家侧机甲也由 AiCommander 指挥，无人交互）",
    )
    parser.add_argument(
        "--mc2-assets",
        type=Path,
        default=None,
        metavar="PATH",
        help=(
            "显式指定本地 MechCommander 2 Shared Source checkout 路径（含 Data/ 目录）；"
            "缺省自动发现（env PYMC2_MC2_ASSETS → ~/.pymc2/mc2-assets），未发现则程序化绘制；"
            "仅限本机学习加载、不打包不再分发"
        ),
    )
    parser.add_argument(
        "--terrain",
        choices=("flat", "hills"),
        default="flat",
        help="地形高程（P1-A）：flat=全零平面（默认，存量战局不变）；hills=确定性丘陵"
        "（terrace 渲染 + 移动代价 + 爬升限制；任务脚本 elevation 键可覆盖）",
    )
    parser.add_argument(
        "--projection",
        choices=("top", "isometric", "true3d"),
        default="true3d",
        help="投影模式（W3/T4-1/R3）：true3d=真 3D（默认——MC2 官方战斗即真 3D "
        "Direct3D 管线，MCLib/mech3d.cpp；GLScene + Camera3D——SHIFT+方向键旋转/"
        "俯仰、滚轮缩放、右键拖拽，仅渲染层）；top=顶视正交（旧默认，逐字节存量）；"
        "isometric=固定 30° 倾角仿射斜投影（仅渲染层，逻辑层世界坐标不变）",
    )
    parser.add_argument(
        "--mission-pak",
        type=Path,
        default=None,
        metavar="PATH",
        help=(
            "P3 内容驱动试玩：官方 MC2 任务 .pak 路径（如 ~/.pymc2/mc2-assets/Data/Missions/"
            "tut_01.pak，只读本机缓存）——解析地形高程与单位布置构建单场战局"
            "（同名 .fit 布置 + ../Objects/object2.pak 类型表自动推导）；"
            "缺省关闭，走存量战役链"
        ),
    )
    parser.add_argument(
        "--editor-map",
        type=Path,
        default=None,
        metavar="PATH",
        help=(
            "C1 编辑器地图试玩：--editor 保存的 JSON 路径（data/editor/）——"
            "ElevationGrid 直构 + 单位白名单放置构建单场交互战局；缺省关闭"
        ),
    )
    parser.add_argument(
        "--editor",
        action="store_true",
        help="C1 打开任务编辑器 GUI（顶视画刷绘制 → S 保存 data/editor/ → ESC 退出）",
    )
    parser.add_argument(
        "--fps",
        type=int,
        default=0,
        metavar="N",
        help=(
            "W13 渲染帧率上限（战斗循环；0=解锁——高刷屏满速，模拟仍固定 1/60 步长"
            "确定性推进 + 插值呈现；低功耗/风扇控制可 --fps 60 回退）"
        ),
    )
    return parser.parse_args(list(argv))


@dataclass
class Camera:
    """视口左上角的世界坐标（W7 自由相机：仅输入驱动变化，不再硬跟随机甲）。"""

    x: float = 0.0
    y: float = 0.0
    # W7 缩放档位（D2）：0=ZoomIn 140px / 1=ZoomNormal 300px / 2=ZoomOut 351.8px。
    # 缺省 2 = 存量现档（ALTITUDE_SCREEN_PX），默认渲染输出与 W6 逐字节一致。
    zoom_index: int = 2


@dataclass
class Game:
    """一局游戏的全部运行时状态。"""

    screen: pygame.Surface
    service: BattleService
    # T4-1：真 3D 适配器与经典渲染器同协议（projection="true3d" → Renderer3D）。
    renderer: Renderer | Renderer3D
    dispatcher: OrderDispatcher = field(default_factory=OrderDispatcher)
    commander: AiCommander | None = None  # M4：注入则启用 AI 指挥官决策循环
    player_commander: AiCommander | None = None  # Q 键托管：玩家侧 AI 指挥官（None=真人手操）
    demo_mode: bool = False  # --demo 标记：Q 键托管无效（双侧 AI 已就位）
    camera: Camera = field(default_factory=Camera)
    # W7 表现三件套（默认构造即可用，测试零注入）：相机控制 / 特效导演 / 音频总线。
    camera_ctl: CameraController = field(default_factory=CameraController)
    fx: FXDirector = field(default_factory=FXDirector)
    audio: AudioBus = field(default_factory=AudioBus)
    drag_start: tuple[float, float] | None = None
    drag_current: tuple[float, float] | None = None
    # R5 选择框修复：拖拽起止屏幕坐标（true3d 世界≠屏幕——框选判定/点击阈值
    # 必须走屏幕空间「所见即所选」MC2 语义；top 模式两坐标恒等存量不变）。
    drag_start_screen: tuple[int, int] | None = None
    drag_current_screen: tuple[int, int] | None = None
    # 2.33 简报防误触（R5 用户实机反馈）：打开帧号——首 24 帧内确认键零消费
    # （载入屏任意键跳过连按易误触直接开战）。
    briefing_open_frame: int = 0
    # R4 Mac 人体工学：相机拖拽态（OPTION+左键 / 右键拖拽——true3d 旋转俯仰）。
    # 右键语义 = 拖拽旋转、抬起未拖才派上下文指令（missiongui cameraClicked 同构）。
    camera_drag_mode: str | None = None  # "option" | None
    camera_drag_last: tuple[int, int] | None = None
    right_down_pos: tuple[int, int] | None = None
    right_dragged: bool = False
    frames: int = 0
    running: bool = True
    # W13 固定步长 accumulator + 渲染插值系数（run_frame_fixed 消费；存量
    # run_frame 直调路径 tick_accum 不用、render_alpha 恒 1.0 = 插值直通）。
    tick_accum: float = 0.0
    render_alpha: float = 1.0
    # Wave V3 面板槽位内容：任务名 + RP（None=槽位不画；RP 每帧由 main 回写，
    # grant_rp 触发器中途入账在面板可见）。
    mission_id: str | None = None
    requisition_points: int | None = None
    # W2 装配编辑器：屏幕状态分派（FR-4.1 L 键切换；lab 激活时战斗输入/推进挂起，
    # 战局状态不变）。
    screen_state: str = "battle"  # "battle" | "mech_lab" | "roster" | "briefing"（2.33）| "mechlopedia"（G3）
    mech_lab: MechLabState | None = None
    # V5 官方装配 Lab 屏：mcl_mc.fit 解析结果（create_game 从 pack 注入；None=纯程序化）。
    lab_layout: ButtonLayout | None = None
    # V5b 官方主菜单/简报布局（create_game 从 pack 注入；None=程序化回退）。
    main_menu_layout: ButtonLayout | None = None
    briefing_layout: ButtonLayout | None = None
    briefing_offset: tuple[int, int] = (0, 0)
    briefing_deploy_rect: pygame.Rect | None = None  # 官方 PLAY 按钮屏矩形（None=键盘-only）
    pilot_panel: PilotPanelState | None = None  # W8 驾驶员面板状态（R 键惰性创建）
    mechlopedia: MechlopediaState | None = None  # G3 机体百科状态（P 键惰性创建）
    mechlopedia_layout: ButtonLayout | None = None  # C3：官方 mcl_en.fit 布局（None=程序化回退）
    mechlopedia_list_rect: pygame.Rect | None = None  # C3：官方 Rect0 列表区（None=程序化列表区）
    show_keyboard_ref: bool = False  # G3 键位帮助浮层（H 键翻转；任意键关闭）
    # R9 战报追踪浮层（用户反馈：战败/战胜不清楚——战斗详情供 debug，将来可关）：
    # combat_hook 事件环形队列（击毁/重创/阵亡/回收/摧毁对象），V 键开关。
    # R10-① 用户反馈「不明显」：(文本, 颜色) 分级——击毁橙/阵亡红/重创黄/回收绿/对象灰。
    battle_log: deque[tuple[str, tuple[int, int, int]]] = field(default_factory=lambda: deque(maxlen=6))
    battle_log_visible: bool = True
    # H2 攻击模式/瞄准/空袭状态（原版 mState_* 语义：按键选择状态 → 下一步点击执行）。
    attack_mode: str | None = None  # "short"/"medium"/"long"/"energy"/"default"（ALT+S/M/L/A/D）
    aim_mode: MechLocation | None = None  # 部位瞄准（ALT+2/5/8；下次攻击生效一次）
    airstrike_mode: bool = False  # 空袭区域选择（ALT+U；右键地面落弹）
    run_mode: bool = False  # H3 跑/走档（SHIFT+SPACE 切换——原版 KEY_SPACE changeSpeed）
    panel_tab: int = 0  # H5 底栏页签（TAB 循环：0=TACMAP/1=INFO/2=VEHICLE——controlGui.cpp:2779-2808）
    # 2.33 任务简报（M2）：screen_state="briefing" 时渲染三区块；RETURN/空格确认进
    # battle。briefing 态事件路由先于暂停路由（handle_event 分派顺序），空格确认与
    # 2.16 暂停互斥零串扰（批 A 结算 overlay 先例同款）。
    briefing: BriefingData | None = None
    # R10-④ 出击部署缓冲：简报确认后 3 秒冻结期（倒计时 overlay + tick/AI 挂起，
    # 玩家可下令摆位）；None = 无部署期（demo/读档口径）。
    deploy_timer_s: float | None = None
    # W4 存档：战役状态引用（存档需 RP/名册/任务指针；读档后整体替换）。
    campaign: CampaignState | None = None
    # 2.16 暂停（M2）：空格切换；暂停期 run_frame 跳过 service.tick 但事件路由照常，
    # 指令入 command_buffer；恢复逐帧出队（每帧 1 条保序）。结算 overlay 走独立事件
    # 循环（_show_settlement），空格=继续先于暂停路由，互斥不冲突。
    paused: bool = False
    command_buffer: list[TacticalOrder] = field(default_factory=list)
    # 2.14 编队快捷键（M2）：Ctrl+1-9 创建（存选中 ID 集），1-9 召回全选。
    formations: dict[int, list[str]] = field(default_factory=dict)
    # T6-3 变速（RTT 时间控制）：战场时间流倍率（0.25..4.0 档位）——只缩放
    # 模拟段 dt（run_frame）；相机/输入/暂停/结算 UI 全用真实时间。
    time_scale: float = 1.0
    # F-B 相机视图预设四槽 (altitude_px, pitch_deg)——F2-F5 召回 / CTRL+F2-F5
    # 赋槽（官方 View0-3Zoom/Tilt 语义，MechCmd2.cpp:1359-1389）；组合根读档，
    # IO 不入默认工厂（缺省槽 = 官方缺省 300px/35°）。
    camera_views: list[tuple[float, float]] = field(
        default_factory=lambda: [DEFAULT_CAMERA_VIEW for _ in range(len(CAMERA_VIEW_KEYS))]
    )
    # A4 屏切换过渡（mainmenu.cpp InAnim/OutAnim 直源）：create_game 从 pack 注入
    # mcl_mm.fit 剪辑；None = 无资产 → 切屏直赋（输出逐字节不变，零资产红线）。
    screen_transition: ScreenTransition | None = None


# R10-① 战报颜色分级（用户反馈「不明显」——事件类型一色一位，扫一眼分清敌我态势）。
BATTLE_LOG_COLOR_KILL = (255, 140, 60)  # 击毁（橙）
BATTLE_LOG_COLOR_DEATH = (255, 80, 80)  # 阵亡（红）
BATTLE_LOG_COLOR_CRIPPLED = (255, 210, 80)  # 重创警告（黄）
BATTLE_LOG_COLOR_RECOVER = (120, 220, 120)  # 回收残骸（绿）
BATTLE_LOG_COLOR_OBJECT = (170, 180, 190)  # 摧毁场景对象（灰）


def _bind_combat_hook(game: Game) -> None:
    """W7 combat_hook 注册（D5）：fire/impact/destroy 同帧双分发——FXDirector 与
    AudioBus 各自消费（特效发射 + 音效触发对齐事件帧，FR-3.2）。读档重建 service
    后需重挂（_quickload 调用同函数）。"""

    def _dispatch(kind: str, payload: dict) -> None:
        game.fx.on_event(kind, payload)
        game.audio.on_event(kind, payload)
        # R9 战报追踪：战斗详情入环形队列（V 键浮层开关——debug 可关）；R10-① 分级配色。
        if kind == "destroy":
            target_id = str(payload["target_id"])
            color = BATTLE_LOG_COLOR_DEATH if target_id.startswith("px-") else BATTLE_LOG_COLOR_KILL
            game.battle_log.append((f"击毁 {target_id}", color))
        elif kind == "object_recovered":
            game.battle_log.append(
                (f"回收残骸 +{round(float(payload['hull_ratio']) * SALVAGE_BASE_RP)} RP", BATTLE_LOG_COLOR_RECOVER)
            )
        elif kind == "object_destroyed":
            game.battle_log.append(("摧毁场景对象", BATTLE_LOG_COLOR_OBJECT))
        elif kind == "radio":
            event = payload.get("event")
            unit = payload.get("unit_id", "?")
            if event == "mechcrippled":
                game.battle_log.append((f"警告：{unit} 完好率不足 40%", BATTLE_LOG_COLOR_CRIPPLED))
            elif event == "deathscream":
                game.battle_log.append((f"{unit} 阵亡", BATTLE_LOG_COLOR_DEATH))
        # H4 战场打捞（TACTICAL_ORDER_RECOVER）：残骸按完好度折算 RP 即时入账
        # （折算口径与战后 SalvageService.salvage_value 同式——单一公式两处消费）。
        if kind == "object_recovered" and game.requisition_points is not None:
            game.requisition_points += round(float(payload["hull_ratio"]) * SALVAGE_BASE_RP)

    game.service.combat_hook = _dispatch


def create_game(
    screen: pygame.Surface,
    *,
    service: BattleService | None = None,
    commander: AiCommander | None = None,
    asset_pack: MC2AssetPack | None = None,
    demo_mode: bool = False,
    mission_id: str | None = None,
    requisition_points: int | None = None,
    projection: str = "top",
    mission_terrain: MissionTerrain | None = None,  # 验收波：pak 纹理/水域注入透传（None 恒等）
    water_params: WaterParams | None = None,  # T4-1：fit [Water] 参数（true3d 水面；None 恒等）
    mission_crop: tuple[int, int] = (0, 0),  # T4-1：pak 裁剪窗原点（true3d 网格切片对齐逻辑层）
    mission_name: str = "",  # T5-11：任务名（colormap burnin 全图纹理链）
) -> Game:
    """组装一局战斗（service/commander/asset_pack 可注入以便测试固定随机源与 AI/资产开关）。

    自动交战接线：service.dispatcher 指向本局 dispatcher——BattleService.tick 产出的
    SELF 源自动交战指令与玩家/指挥官指令同源同路径（无需接线的直构战局保持关闭）。
    mission_id/requisition_points：V3 面板槽位内容（默认 None → 槽位不画）。
    projection：W3 投影模式（"top"|"isometric"|"true3d"）——true3d 走 Renderer3D。
    mission_terrain：pak 纹理映射数据源（Renderer 同名参数透传；水域 tile 派生 +
    pak 纹理铺贴；默认 None → 渲染输出与存量逐字节一致）。
    """
    battle = service if service is not None else create_m2_battle()
    if projection == "true3d":
        # T4-1：真 3D 渲染器（Renderer 同协议适配器——GL 世界 + NDC HUD 叠加）。
        renderer: Renderer | Renderer3D = Renderer3D(
            screen,
            asset_pack=asset_pack,
            elevation=battle.elevation,
            projection=projection,
            mission_terrain=mission_terrain,
            water_params=water_params,
            mission_crop=mission_crop,
            mission_name=mission_name,
        )
    else:
        renderer = Renderer(
            screen,
            asset_pack=asset_pack,
            elevation=battle.elevation,
            projection=projection,
            mission_terrain=mission_terrain,
        )
    game = Game(
        screen=screen,
        service=battle,
        # P1-A：Renderer 高程单一数据源（service.elevation；flat/未注入 → 渲染零改动）。
        renderer=renderer,
        commander=commander,
        demo_mode=demo_mode,
        mission_id=mission_id,
        requisition_points=requisition_points,
    )
    game.service.dispatcher = game.dispatcher
    # R3：true3d 开局相机对准玩家编队（MC2 任务开始镜头落在机降点——玩家机甲群
    # 质心居中）。top/isometric 保持存量 (0,0)（渲染逐字节回归红线不动）。
    if projection == "true3d":
        players = [m for m in battle.mechs.values() if m.faction is Faction.PLAYER and m.alive]
        if players:
            center_x = sum(m.x for m in players) / len(players)
            center_y = sum(m.y for m in players) / len(players)
            game.camera.x = center_x - screen.get_width() / 2
            game.camera.y = center_y - screen.get_height() / 2
    # V5 官方装配 Lab 屏（mcl_mc.fit lazy 解析缓存；无资产包/解析失败 → None 程序化回退）。
    game.lab_layout = asset_pack.mech_lab_layout if asset_pack is not None else None
    # V5b 官方主菜单/简报布局（mcl_mm.fit / mcl_mn.fit lazy 解析缓存；同回退口径）。
    game.main_menu_layout = asset_pack.main_menu_layout if asset_pack is not None else None
    game.briefing_layout = asset_pack.briefing_layout if asset_pack is not None else None
    # C3 官方百科布局 + 列表区（mcl_en.fit lazy 解析缓存；无资产包/解析失败 → None 程序化回退）。
    game.mechlopedia_layout = asset_pack.mechlopedia_layout if asset_pack is not None else None
    game.mechlopedia_list_rect = asset_pack.mechlopedia_list_rect if asset_pack is not None else None
    # A4 屏切换过渡剪辑（mcl_mm.fit [InAnim]/[OutAnim] lazy 缓存；无资产包 → None 直切）。
    transition_clips = asset_pack.screen_transition_clips if asset_pack is not None else None
    game.screen_transition = ScreenTransition(transition_clips[0], transition_clips[1]) if transition_clips else None
    # V4 mc2.fx 直源库注入（lazy 解析缓存；无资产包/损坏流 → None 程序化特效回退）。
    # A1：纹理查表回调（pack._sprites 小写 stem 索引——FX 名 → Data/TGL/128 tga）。
    if asset_pack is not None:
        game.fx.set_fx_library(asset_pack.fx_library, lambda name: asset_pack._sprites.get(name.lower()))
        game.fx.set_weapon_effects(asset_pack.weapon_fx_effects())  # W4：Effects.csv 武器→fx 名映射
    else:
        game.fx.set_fx_library(None)
    # T-C5：AudioBus 官方音效资产注入（惰性首触发时 sfx_index 取 wav；None=合成恒等）。
    game.audio.set_asset_pack(asset_pack)
    # W7 表现接线（D5/D6）：combat_hook 同帧双分发 + 粒子层注入渲染尾段
    # （池空时零 blit → 默认渲染输出与存量逐字节一致，含 top 回归钉）。
    _bind_combat_hook(game)
    game.renderer.set_particle_layer(game.fx)
    # 2.22 森林视觉（W9 目检返工缺陷 1）：renderer 判定源 = service.forest_tiles 注入
    # 集合（terrain_rules 同源；pak 森林枚举未逆明 → 组合根暂空集，接线就位）。
    game.renderer.set_forest_tiles(battle.forest_tiles or frozenset())
    # 2.18 地形破坏：crater → tick 尾重烘焙回调（默认 flat/只读网格零触发，存量渲染
    # 零改动；读档后重挂见 _quickload，与 _bind_combat_hook 同惯例）。
    game.service.terrain_changed_hook = game.renderer.rebuild_terrain
    if asset_pack is not None:
        # 环境点缀（Wave V1）：非道路空 tile 确定性撒点（避开出生格）；纯装饰——
        # 不阻挡移动不参与命中，对齐让路协商语义。无资产包时保持原状零改动。
        occupied = {mech.tile for mech in game.service.mechs.values()}
        game.renderer.set_decorations(plan_decorations(occupied))
    # T-C2 官方帧预热（FC：lazy bake ~200ms/族 → 战前一次性前置，首帧零卡顿；
    # 无资产包零操作，资产缺失输出不变）。renderer 委托内部判空，此处无条件调用。
    game.renderer.preload_mech_frames(sorted(mech.id for mech in battle.mechs.values()))
    # F-B 相机视图预设读档（官方 View0-3Zoom/Tilt；缺档/损坏回缺省不炸）。
    game.camera_views = load_camera_views()
    # F-C 双音量读档（官方 MusicVolume/BettyVolume 键；缺档回缺省）。
    game.audio.set_volumes(*load_volumes())
    return game


def _load_asset_pack(explicit_root: Path | None) -> MC2AssetPack | None:
    """加载 MC2 资产包：``--mc2-assets`` 显式路径优先，否则自动发现（env → ~/.pymc2）。

    加载成功打印摘要；候选无效/零命中维持降级提示；完全无候选则静默（程序化绘制）。
    """
    root = explicit_root if explicit_root is not None else default_pack_root()
    if root is None:
        return None
    asset_pack = MC2AssetPack.load(root)
    if asset_pack is not None:
        print(f"[PyMC2] MC2 资产已加载：{root}（{asset_pack.tga_count} 张，机甲精灵已启用）")
    else:
        print(f"[PyMC2] {root} 下未找到有效 Data/TGL 或 Data/Art 资产，降级程序化绘制")
    return asset_pack


def _world_pos(game: Game, screen_pos: tuple[int, int]) -> tuple[float, float]:
    """屏幕坐标 → 世界坐标（W3：委托 Renderer 单一逆变换入口，isometric 两段式高程回补）。"""
    return game.renderer.screen_to_world(screen_pos[0], screen_pos[1], game.camera.x, game.camera.y)


def update_camera(game: Game, dt: float = 0.0, mouse_pos: tuple[int, int] | None = None) -> None:
    """W7 自由相机（FR-1.1 硬跟随移除，D1）：边缘滚动/中键拖拽经 CameraController，
    滚轮缩放在事件层（handle_event），钳制沿用现口径（camera_ctl.clamp_camera）。

    dt=0（缺省）→ 无位移仅钳制（读档/结算画面等无输入路径）；mouse_pos 缺省读
    真实鼠标（headless dummy 恒 (0,0)：落入边缘带但相机在原点，钳制后零位移——
    存量 e2e 零扰动）。选中/移动指令不再拉动镜头（对齐 MC2 无 follow-mech 实证）。
    """
    pos = pygame.mouse.get_pos() if mouse_pos is None else mouse_pos
    game.camera_ctl.update(game, pos, dt)


def _left_click_action(game: Game, world: tuple[float, float]) -> None:
    """R6 Mac 单指全流程（用户实机反馈「移动很麻烦」——触控板双指点按=右键太别扭）：
    左键单击 = 模式确认（空袭/攻击/瞄准——与右键执行同语义）> 点己方单位 = 选择 >
    选中时点地面/对象 = 上下文指令（移动/占领/打捞/维修——_handle_right_click 同路
    由）> 无选中点空地 = 清选（存量 select_at 空点口径）。拖拽仍走框选（R5 屏幕空间）。"""
    if game.airstrike_mode or game.attack_mode is not None or game.aim_mode is not None:
        _handle_right_click(game, world)
        return
    if game.service.unit_at(world[0], world[1], faction=Faction.PLAYER) is not None:
        game.service.select_at(world[0], world[1])
        return
    if game.service.selected_ids:
        _handle_right_click(game, world)
        return
    game.service.select_at(world[0], world[1])


def _finish_selection_drag(game: Game, end_pos: tuple[float, float]) -> None:
    """结束左键操作：位移极小视为单击（单选），否则按矩形框选（多选）。

    R5 选择框修复：true3d 走屏幕空间（拖距阈值/框选判定均按屏幕投影——所见即
    所选 MC2 语义；此前世界 AABB 与屏幕框在旋转/缩放相机下错位+世界拖距阈值
    随缩放失真）；top/isometric 保持世界坐标存量口径（渲染逐字节回归红线）。"""
    start = game.drag_start
    start_screen = game.drag_start_screen
    end_screen = game.drag_current_screen
    game.drag_start = None
    game.drag_current = None
    game.drag_start_screen = None
    game.drag_current_screen = None
    if start is None:
        return
    renderer = game.renderer
    if isinstance(renderer, Renderer3D) and start_screen is not None and end_screen is not None:
        sx0, sy0 = start_screen
        sx1, sy1 = end_screen
        if math.hypot(sx1 - sx0, sy1 - sy0) <= CLICK_MAX_DRAG_PX:
            _left_click_action(game, end_pos)  # R6：单击 = 单指全流程（选择/移动/模式确认）
            return
        left, right = sorted((sx0, sx1))
        top, bottom = sorted((sy0, sy1))
        picked: list[str] = []
        for mech in game.service.mechs.values():
            if mech.faction is not Faction.PLAYER or not mech.alive:
                continue
            ux, uy = renderer.world_to_screen(mech.x, mech.y, game.camera.x, game.camera.y)
            if left <= ux <= right and top <= uy <= bottom:
                picked.append(mech.id)
        game.service.selected_ids = picked
        return
    drag_px = math.hypot(end_pos[0] - start[0], end_pos[1] - start[1])
    if drag_px <= CLICK_MAX_DRAG_PX:
        _left_click_action(game, end_pos)  # R6：top/iso 同口径
    else:
        game.service.select_in_rect(start[0], start[1], end_pos[0], end_pos[1])


def _dispatch_or_buffer(game: Game, order: TacticalOrder) -> bool:
    """2.16 暂停指令路由单点：暂停期指令入 command_buffer（恢复逐帧出队保序），
    非暂停经 dispatcher 直发。返回是否有指令被接受/缓冲。"""
    if game.paused:
        game.command_buffer.append(order)
        return True
    return game.dispatcher.dispatch(order, game.service)


def _issue_order_action(game: Game, order_type: OrderType) -> None:
    """H3 单位动作指令统一入口（power/eject/withdraw）：选中组 → dispatcher
    （暂停期入 2.16 缓冲；dispatch 按 unit_ids 逐单位调 service 方法）。"""
    if not game.service.selected_ids:
        return
    game.service.systems.call_radio("acknowledge", game.service.selected_ids[0])
    _dispatch_or_buffer(
        game,
        TacticalOrder(
            order_type=order_type,
            unit_ids=tuple(game.service.selected_ids),
            origin=OrderOrigin.PLAYER,
            target_tile=None,
            target_unit_id=None,
        ),
    )


def _handle_right_click(game: Game, world: tuple[float, float]) -> None:
    """H2 右键模式路由（原版 mState_* 语义：按键选状态 → 右键执行）：空袭区域 >
    攻击模式/部位瞄准 > 默认移动（存量语义——无模式时右键保持纯移动，用户反馈
    「开火自动」不变）。"""
    if game.airstrike_mode:
        game.airstrike_mode = False
        # 空袭（原版 sendAirstrike 同构近似）：G1 炮击系统直引——弹着/FX/音频走
        # 既有 impact 钩（非孤儿）；seed 随机散布（脚本动作显式 seed 语义互补）。
        game.service.systems.strikes.append(ArtilleryStrike(target=world, seed=random.randrange(2**31)))
        return
    if game.attack_mode is not None or game.aim_mode is not None:
        _issue_mode_attack(game, world)
        return
    # H3 占领（TACTICAL_ORDER_CAPTURE 直源）：点中可占领建筑 → 首选中单位进驻。
    obj = next(
        (
            o
            for o in game.service.objects.values()
            if o.captureable and not o.destroyed and math.hypot(o.x - world[0], o.y - world[1]) <= 32.0
        ),
        None,
    )
    if obj is not None and game.service.selected_ids:
        game.service.systems.call_radio("acknowledge", game.service.selected_ids[0])
        _dispatch_or_buffer(
            game,
            TacticalOrder(
                order_type=OrderType.CAPTURE,
                unit_ids=(game.service.selected_ids[0],),
                origin=OrderOrigin.PLAYER,
                target_tile=(int(obj.x) // TILE_SIZE_PX, int(obj.y) // TILE_SIZE_PX),
                target_unit_id=None,
            ),
        )
        return
    # H4 打捞（TACTICAL_ORDER_RECOVER 直源 warrior.cpp orderRecover：目标 = 残骸）。
    wrecks = [(math.hypot(u.x - world[0], u.y - world[1]), u.id) for u in game.service.mechs.values() if not u.alive]
    wreck = min(wrecks) if wrecks else None
    if wreck is not None and wreck[0] <= 32.0 and game.service.selected_ids:
        game.service.systems.call_radio("acknowledge", game.service.selected_ids[0])
        _dispatch_or_buffer(
            game,
            TacticalOrder(
                order_type=OrderType.RECOVER,
                unit_ids=(game.service.selected_ids[0],),
                origin=OrderOrigin.PLAYER,
                target_tile=None,
                target_unit_id=wreck[1],
            ),
        )
        return
    # H4 维修（TACTICAL_ORDER_GETFIXED 直源 warrior.cpp orderGetFixed：目标 = 维修站）。
    bay = next(
        (
            o
            for o in game.service.objects.values()
            if o.refit and not o.destroyed and math.hypot(o.x - world[0], o.y - world[1]) <= 32.0
        ),
        None,
    )
    if bay is not None and game.service.selected_ids:
        game.service.systems.call_radio("acknowledge", game.service.selected_ids[0])
        _dispatch_or_buffer(
            game,
            TacticalOrder(
                order_type=OrderType.GETFIXED,
                unit_ids=(game.service.selected_ids[0],),
                origin=OrderOrigin.PLAYER,
                target_tile=(int(bay.x) // TILE_SIZE_PX, int(bay.y) // TILE_SIZE_PX),
                target_unit_id=None,
            ),
        )
        return
    _issue_context_order(game, world)


def _mode_distance_ok(mode: str, distance: float, weapon_range_px: float) -> bool:
    """H2 攻击模式射程层校验（原版 S/M/L 射程层语义同构近似）：short/medium
    按 1/3、2/3 上界钳制；long 全射程；default/energy 不校验距离。"""
    factor = ATTACK_MODE_RANGE_FACTOR.get(mode)
    if factor is None:
        return True
    return distance <= weapon_range_px * factor


def _enemy_at(game: Game, world: tuple[float, float]) -> str | None:
    """点击拾取敌单位（32px 内最近存活——右键目标语义与框选/选中口径互补）。"""
    best: tuple[float, str] | None = None
    for unit in game.service.mechs.values():
        if not unit.alive or unit.faction is Faction.PLAYER:
            continue
        distance = math.hypot(unit.x - world[0], unit.y - world[1])
        if distance <= 32.0 and (best is None or distance < best[0]):
            best = (distance, unit.id)
    return best[1] if best is not None else None


def _issue_mode_attack(game: Game, world: tuple[float, float]) -> None:
    """H2 攻击模式/部位瞄准执行（原版 TACTICAL_ORDER_ATTACK_OBJECT + attackParams
    同构）：点击敌单位 → 逐选中单位校验射程层/能量武器 → ATTACK_OBJECT 下发
    （aim_location 随指令携带——dispatcher 透传 fire_at；暂停期入 2.16 缓冲）。
    校验不符 → 模式保持 + 语音 ack 静默（原版 mState 等待目标选择语义）。"""
    target_id = _enemy_at(game, world)
    if target_id is None:
        return  # 无目标：模式保持（原版 mState 等待点击目标）
    target = game.service.get(target_id)
    mode = game.attack_mode
    unit_ids: list[str] = []
    for uid in game.service.selected_ids:
        attacker = game.service.get(uid)
        if attacker is None or not attacker.alive or target is None:
            continue
        distance = math.hypot(target.x - attacker.x, target.y - attacker.y)
        if not _mode_distance_ok(mode or "default", distance, attacker.weapon.range_px):
            continue  # 射程层不符（如短程模式下远距目标）——原版射程层语义
        if mode == "energy" and attacker.weapon.heat_per_shot <= 0:
            continue  # 能量武器模式：非能量武器机甲不参与（heat 直源语义）
        unit_ids.append(uid)
    if not unit_ids:
        return  # 全体不符：模式保持
    game.service.systems.call_radio("acknowledge", unit_ids[0])
    _dispatch_or_buffer(
        game,
        TacticalOrder(
            order_type=OrderType.ATTACK_OBJECT,
            unit_ids=tuple(unit_ids),
            origin=OrderOrigin.PLAYER,
            target_tile=None,
            target_unit_id=target_id,
            aim_location=game.aim_mode,
        ),
    )
    game.attack_mode = None  # 一次指令段收口（原版 mState 单次消费语义）
    game.aim_mode = None


def _issue_jump_order(game: Game) -> None:
    """J 键跳跃（2.29）：选中机甲向鼠标世界位置方向跳跃（超距自动截短 ≤4 tile，
    经 battle.jump_toward → jump_mech 校验——与移动指令互斥、冷却 5s）。
    暂停期忽略（跳跃为即时状态变更，不入 2.16 指令缓冲）。"""
    if game.paused or not game.service.selected_ids:
        return
    world = _world_pos(game, pygame.mouse.get_pos())
    tile = (int(world[0]) // TILE_SIZE_PX, int(world[1]) // TILE_SIZE_PX)
    for uid in list(game.service.selected_ids):
        game.service.jump_toward(uid, tile)


def _issue_context_order(game: Game, world: tuple[float, float]) -> None:
    """右键：一律 MOVE_TO_POINT（tile 中心）。

    点中敌方机甲同样移动过去——开火交给自动交战（射程内自动锁定），右键不再承担
    攻击语义（用户反馈：开火应自动，不要右键点敌人）。暂停期入缓冲（2.16）。
    """
    unit_ids = tuple(game.service.selected_ids)
    if not unit_ids:
        return
    # R8：目标 tile 钳制地图内（true3d 点击视野越图边 → 世界坐标越界，机甲会走出
    # 地图永不返回——复现脚本 stress targets 负坐标实证）。
    tile = (
        max(0, min(MAP_TILES - 1, int(world[0]) // TILE_SIZE_PX)),
        max(0, min(MAP_TILES - 1, int(world[1]) // TILE_SIZE_PX)),
    )
    # G1 无线电（radio.cpp 语义）：玩家移动指令 → 首选单位 acknowledge 语音
    # （经 systems.radio_events → tick 尾 combat_hook("radio") → AudioBus）。
    game.service.systems.call_radio("acknowledge", unit_ids[0])
    _dispatch_or_buffer(
        game,
        TacticalOrder(
            order_type=OrderType.MOVE_TO_POINT,
            unit_ids=unit_ids,
            origin=OrderOrigin.PLAYER,
            target_tile=tile,
            target_unit_id=None,
        ),
    )


def _cycle_fire_mode(game: Game) -> None:
    """F 键：按主选中机甲姿态循环 FREE→HOLD→FREE，作用于全部选中单位（暂停期入缓冲）。"""
    primary = game.service.selected
    if primary is None:
        return
    next_order_type = OrderType.FIRE_FREE if primary.fire_mode is FireMode.HOLD else OrderType.FIRE_HOLD
    _dispatch_or_buffer(
        game,
        TacticalOrder(
            order_type=next_order_type,
            unit_ids=tuple(game.service.selected_ids),
            origin=OrderOrigin.PLAYER,
            target_tile=None,
            target_unit_id=None,
        ),
    )


def _toggle_auto_command(game: Game) -> None:
    """Q 键托管（交互模式专属）：挂上/解除玩家侧 AiCommander（goal 分解：后撤>集火>占区）。

    解除不清除已下发指令——移动/攻击执行完自然停止；托管期间手动指令仍可下达
    （辅助决策语义：指令覆盖 AI 决策，下一决策周期 AI 可能重新接管）。
    ``--demo`` 下无效：双侧 AI 已就位，再挂玩家侧指挥官会双重决策。
    """
    if game.demo_mode:
        return
    if game.player_commander is None:
        game.player_commander = AiCommander(Faction.PLAYER)
    else:
        game.player_commander = None


def _clamp_tile(tile: tuple[int, int]) -> tuple[int, int]:
    """tile 坐标钳制在地图内（键盘位移可能越出边界）。"""
    return (max(0, min(MAP_TILES - 1, tile[0])), max(0, min(MAP_TILES - 1, tile[1])))


def _dispatch_formation_move(
    service: BattleService,
    dispatcher: OrderDispatcher,
    dx: int,
    dy: int,
    *,
    sink: Callable[[TacticalOrder], None] | None = None,
    radio_hook: Callable[[str], None] | None = None,  # G1：段首 acknowledge 注入（None = 测试直调静默）
) -> int:
    """键盘移动：选中组沿方向移动 KEYBOARD_MOVE_TILES 格（编队平行偏移）。

    每机以**自身当前 tile** 为基点 + 方向×KEYBOARD_MOVE_TILES → 队形平行平移、
    目标天然互异（标准 RTS 相对队形移动）；仅当多机堆叠同 tile 导致目标撞点时，
    按移动方向横向逐格交替错开（0,+1,-1,+2,-2…，避免全挤同一点触发让路超时
    逃生阀）；目标越界钳制到地图内。返回下发指令数。
    sink（2.16）：指令出口注入（None = dispatcher 直发；暂停期传入缓冲收集器）。
    """
    candidates = [service.get(uid) for uid in service.selected_ids]
    mechs = [m for m in candidates if m is not None and m.alive]
    if not mechs:
        return 0
    first_moved: str | None = None  # G1 无线电：段首 acknowledge 频道来源
    perp_x, perp_y = dy, -dx  # 移动方向旋转 -90°：横向错开方向
    offsets = [0]
    for k in range(1, len(mechs)):
        offsets.extend((k, -k))
    used: set[tuple[int, int]] = set()
    dispatched = 0
    for mech in mechs:
        base = (mech.tile[0] + dx * KEYBOARD_MOVE_TILES, mech.tile[1] + dy * KEYBOARD_MOVE_TILES)
        tile = _clamp_tile(base)
        for offset in offsets:
            candidate = _clamp_tile((base[0] + perp_x * offset, base[1] + perp_y * offset))
            if candidate not in used:
                tile = candidate
                break
        used.add(tile)
        order = TacticalOrder(
            order_type=OrderType.MOVE_TO_POINT,
            unit_ids=(mech.id,),
            origin=OrderOrigin.PLAYER,
            target_tile=tile,
            target_unit_id=None,
        )
        if sink is None:
            dispatcher.dispatch(order, service)
            if first_moved is None:
                first_moved = mech.id
        else:
            sink(order)
        dispatched += 1
    if dispatched and sink is None and first_moved is not None and radio_hook is not None:
        # G1 无线电：键盘移动指令段首 acknowledge（一次每按键段——非逐单位轰炸）。
        radio_hook(first_moved)
    return dispatched


def _quicksave(game: Game) -> None:
    """W4 快存（FR-4）：战局全量 + 战役状态 + RNG 序列位置 → ~/.pymc2/saves/quicksave.json。"""
    if game.campaign is None:
        return
    save = build_save(game.service, game.campaign, game.service._rng)
    try:
        path = _SAVE_SERVICE.save(save)
        print(f"[PyMC2] 战局已保存：{path}")
    except OSError as exc:
        print(f"[PyMC2] 存档失败：{exc}")


def _quickload(game: Game) -> None:
    """W4 快读（FR-4/5）：重建 BattleService/战役状态/高程渲染；ScriptEngine 上下文
    不重挂（设计 §5 实现修订留痕：读档后脚本一次性事件不再触发，比「重触发」更保守，
    胜负判定走单位状态不受影响）。"""
    try:
        save = _SAVE_SERVICE.load()
    except SaveError as exc:
        print(f"[PyMC2] 读档失败（{exc.code}）：{exc.detail}")
        return
    game.service = restore_battle(save, game.service._rng)
    game.service.road_tiles = default_road_tiles()  # 2.23：读档后道路集合重注（注入式集合不入存档）
    # 2.22 森林集合重注（road_tiles 先例：注入式集合不入存档；枚举未逆明 → 空集口径）
    game.renderer.set_forest_tiles(game.service.forest_tiles or frozenset())
    _bind_combat_hook(game)  # W7 D5：读档重建 service 后 combat_hook 重挂（同帧双分发不悬空）
    game.service.terrain_changed_hook = game.renderer.rebuild_terrain  # 2.18：破坏重算回调重挂
    game.campaign = CampaignState.from_dict(save.campaign)
    game.requisition_points = game.campaign.requisition_points
    game.mech_lab = None  # lab 状态闭包引用旧 service 单位，重置防悬空
    game.pilot_panel = None  # W8 面板槽位闭包同理重置（读档后重建）
    game.renderer.rebuild_terrain(game.service.elevation)
    # T-C2：读档增援可能引入 create_game 未见的机甲族 → 同惯例预热（缓存命中近零开销）。
    game.renderer.preload_mech_frames(sorted(game.service.mechs))
    update_camera(game)
    print("[PyMC2] 战局已读取")


def _formation_index(key: int) -> int | None:
    """K_1..K_9 → 编队号 1..9（其余键 None）。"""
    if FORMATION_KEY_FIRST <= key <= FORMATION_KEY_LAST:
        return key - FORMATION_KEY_FIRST + FORMATION_INDEX_FIRST
    return None


def _create_formation(game: Game, index: int) -> None:
    """2.14 Ctrl+数字创建编队：存当前选中 ID 集（Ctrl 态不清框选——只记录不改动）。"""
    game.formations[index] = list(game.service.selected_ids)


def _recall_formation(game: Game, index: int) -> None:
    """2.14 裸数字召回：编队成员全选（阵亡/已亡单位过滤；未定义编队不动现选）。"""
    members = game.formations.get(index)
    if not members:
        return
    game.service.selected_ids = [uid for uid in members if (unit := game.service.get(uid)) is not None and unit.alive]


def handle_event(game: Game, event: pygame.event.Event) -> None:
    """处理单个输入事件（世界坐标 = 屏幕坐标 + 相机偏移）。

    ``PYMC2_INPUT_DEBUG=1`` 时向 stdout 回显全部输入事件与下发的指令，
    用于诊断真机输入链路（事件未到达 vs 指令下发失败）。
    """
    debug = os.environ.get("PYMC2_INPUT_DEBUG") == "1"
    if debug and event.type in (
        pygame.MOUSEBUTTONDOWN,
        pygame.MOUSEBUTTONUP,
        pygame.KEYDOWN,
    ):
        print(
            f"[input] type={event.type} pos={getattr(event, 'pos', None)} "
            f"key={getattr(event, 'key', None)} button={getattr(event, 'button', None)}",
            flush=True,
        )
    if event.type == pygame.QUIT:
        game.running = False
        return
    # A4 过渡期输入屏蔽（mainmenu.cpp 官方语义：动画中菜单不响应——isAnimating
    # 期按钮消息不结算）。无资产（transition None）恒放行——存量路径零改动。
    if game.screen_transition is not None and game.screen_transition.active:
        return
    # W2 装配编辑器事件路由（FR-4.1）：lab 激活时拦截全部输入，仅放行 L 退出。
    if game.screen_state == "mech_lab":
        if event.type == pygame.KEYDOWN and event.key == pygame.K_l:
            _request_screen(game, "battle")
            return
        if game.mech_lab is not None:
            handle_mech_lab_event(game.mech_lab, event)
        return
    # W8 驾驶员面板事件路由（D6/I7）：roster 激活时拦截全部输入，仅放行 R 退出
    # （对齐 mech_lab 分派模式：战斗输入挂起、战局状态不变）。
    if game.screen_state == "roster":
        if event.type == pygame.KEYDOWN and event.key == ROSTER_KEY:
            _request_screen(game, "battle")
            return
        if game.pilot_panel is not None:
            handle_pilot_event(game.pilot_panel, event)
        return
    # G3 机体百科路由（复用 roster 拦截模式）：P/ESC 退出，其余交名册状态机。
    if game.screen_state == "mechlopedia":
        if event.type == pygame.KEYDOWN and event.key in (MECHLOPEDIA_KEY, pygame.K_ESCAPE):
            _request_screen(game, "battle", apply=lambda g: setattr(g, "mechlopedia", None))
            return
        if game.mechlopedia is not None:
            handle_mechlopedia_event(game.mechlopedia, event)
        return
    # 2.33 任务简报事件路由（M2）：briefing 激活时拦截全部输入，仅放行确认键
    # （RETURN/小键盘回车/空格 → 进 battle；V5b 官方 PLAY 按钮点击同效）。
    # 路由先于暂停/战斗输入，空格确认与暂停互斥（结算 overlay 先例同款；
    # QUIT 已在最前统一处理）。
    if game.screen_state == "briefing":
        # R5 防误触：打开首 24 帧（0.4s）确认零消费——载入屏任意键跳过连按
        # 易误触简报确认直接开战（用户实机反馈「没按出击就开战」根因之一）。
        if game.frames - game.briefing_open_frame < 24:
            return
        if event.type == pygame.KEYDOWN and is_confirm_key(event.key):
            # R10-④ 确认进战斗 → 部署缓冲 3s（官方 deploy 摆位阶段语义近似）
            _request_screen(game, "battle", apply=lambda g: setattr(g, "deploy_timer_s", DEPLOY_FREEZE_S))
        elif (
            event.type == pygame.MOUSEBUTTONDOWN
            and event.button == 1
            and game.briefing_deploy_rect is not None
            and game.briefing_deploy_rect.collidepoint(event.pos)
        ):
            # V5b 官方 PLAY 几何接管（mcl_mn.fit Button5 直源）+ R10-④ 部署缓冲
            _request_screen(game, "battle", apply=lambda g: setattr(g, "deploy_timer_s", DEPLOY_FREEZE_S))
        return
    if event.type == pygame.MOUSEMOTION:
        # R4 Mac 人体工学：OPTION+左键拖拽 = 相机旋转/俯仰（Mac 触控板友好——
        # Option 单指拖；不与框选冲突）。鼠标位移 → handle_camera_drag 直传。
        if game.camera_drag_mode == "option" and game.camera_drag_last is not None:
            dx = event.pos[0] - game.camera_drag_last[0]
            dy = event.pos[1] - game.camera_drag_last[1]
            game.camera_drag_last = event.pos
            if isinstance(game.renderer, Renderer3D):
                game.renderer.handle_camera_drag(dx, dy)
            return
        # R4：右键按住拖拽 = 相机旋转/俯仰（增量锚点推进；>4px 才判拖——
        # 双指点按抖动零扰动）。
        if (
            game.right_down_pos is not None
            and getattr(event, "buttons", (0, 0, 0))[2]
            and isinstance(game.renderer, Renderer3D)
        ):
            dx = event.pos[0] - game.right_down_pos[0]
            dy = event.pos[1] - game.right_down_pos[1]
            if abs(dx) + abs(dy) > 4:
                game.right_dragged = True
                game.right_down_pos = event.pos
                game.renderer.handle_camera_drag(dx, dy)
            return
        if game.drag_start is not None:
            game.drag_current = _world_pos(game, event.pos)
            game.drag_current_screen = event.pos  # R5：屏幕坐标同步
        return
    # R4 Mac 人体工学：触控板双指滚动 = 缩放（macOS 不合成 button 4/5——
    # pygame-ce 只发 MOUSEWHEEL；true3d 相机档距 / top·iso 三档缩放两路分流）。
    if event.type == pygame.MOUSEWHEEL:
        if isinstance(game.renderer, Renderer3D):
            game.renderer.handle_wheel(event.y > 0)
        else:
            game.camera_ctl.zoom_wheel(game, 1 if event.y > 0 else -1)
        return
    # W7 镜头事件（D1/D4 契约）：滚轮三档缩放（button 4/5）+ 中键拖拽锚点（button 2）；
    # 仅消费 2/4/5，与左键框选（1）/右键指令（3）零冲突，随后存量路径照常。
    if isinstance(game.renderer, Renderer3D) and event.type == pygame.MOUSEBUTTONDOWN and event.button in (4, 5):
        # T4-1：true3d 相机事件路由——滚轮 = zoomChoiceIn/Out（×5 档距）。
        game.renderer.handle_wheel(event.button == 4)
        return
    game.camera_ctl.handle_event(game, event)
    if event.type == pygame.MOUSEBUTTONDOWN:
        if event.button == 1:
            # R4：OPTION+左键 = 相机拖拽（跳过框选——旋转手势优先）。
            if isinstance(game.renderer, Renderer3D) and getattr(event, "mod", 0) & pygame.KMOD_ALT:
                game.camera_drag_mode = "option"
                game.camera_drag_last = event.pos
                return
            game.drag_start = _world_pos(game, event.pos)
            game.drag_current = game.drag_start
            game.drag_start_screen = event.pos  # R5：屏幕坐标（true3d 屏幕空间框选）
            game.drag_current_screen = event.pos
        elif event.button == 3:
            # R4：右键按下仅记锚（拖拽=旋转、抬起未拖才派指令——修 T3-5 起
            # handle_camera_drag 从未接线的缺陷留痕）。
            game.right_down_pos = event.pos
            game.right_dragged = False
        return
    if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
        if game.camera_drag_mode == "option":
            game.camera_drag_mode = None  # R4：OPTION 旋转手势收口（不派框选）
            game.camera_drag_last = None
            return
        _finish_selection_drag(game, _world_pos(game, event.pos))
        return
    if event.type == pygame.MOUSEBUTTONUP and event.button == 3:
        # R4：右键抬起——未拖拽才派上下文指令（拖拽已旋转收口）。
        if not game.right_dragged and game.right_down_pos is not None:
            _handle_right_click(game, _world_pos(game, game.right_down_pos))
        game.right_down_pos = None
        game.right_dragged = False
        return
    if event.type == pygame.KEYDOWN:
        # G3 键位帮助浮层：显示中任意键关闭（消费本次按键——先于全部键路由）。
        if game.show_keyboard_ref:
            game.show_keyboard_ref = False
            return
        if event.key == pygame.K_ESCAPE and (
            game.attack_mode is not None or game.aim_mode is not None or game.airstrike_mode
        ):
            # H2：ESC 清攻击/瞄准/空袭模式（原版 mState 取消语义近似）；无模式时
            # ESC 保持存量行为（战斗态无绑定——落入后续分支）。
            game.attack_mode = None
            game.aim_mode = None
            game.airstrike_mode = False
            return
        # H2 攻击模式键组（原版 commands 表直源 + Option 前缀重排——Mac 裁决留痕）。
        # 攻击模式（射控层）与部位瞄准（部位层）正交共存（原版 attackParams 同构）；
        # 空袭为独立目标层（右键单动作）→ 激活时清另两态。
        # mod 容错读取（测试构造 KEYDOWN 常不带 mod 属性——存档先例 _camera_view_num 同款）。
        if getattr(event, "mod", 0) & pygame.KMOD_ALT:
            if event.key in ATTACK_MODE_KEYS:
                mode = ATTACK_MODE_KEYS[event.key]
                game.attack_mode = None if game.attack_mode == mode else mode  # 再按同键取消
                return
            if event.key in AIM_MODE_KEYS:
                aim = AIM_MODE_KEYS[event.key]
                game.aim_mode = None if game.aim_mode is aim else aim
                return
            if event.key == AIRSTRIKE_KEY:
                game.airstrike_mode = not game.airstrike_mode
                game.attack_mode = None
                game.aim_mode = None
                return
            if event.key == SENSOR_STRIKE_KEY:
                game.service.sensor_strike(_world_pos(game, pygame.mouse.get_pos()))  # H3 立即脉冲
                return
        # T4-1：SHIFT+方向键 = rotate/tilt、+/− = zoomIn/Out（先于 2D 语义消费；
        # 无 SHIFT 方向键保持 2D 队形移动——键位共存口径）。
        shift = bool(getattr(event, "mod", 0) & pygame.KMOD_SHIFT)
        zoom_keys = (pygame.K_KP_PLUS, pygame.K_EQUALS, pygame.K_KP_MINUS, pygame.K_MINUS)
        if (
            isinstance(game.renderer, Renderer3D)
            and ((shift and event.key in _move_key_directions()) or event.key in zoom_keys)
            and game.renderer.handle_key(event.key, shift)
        ):
            return
        if event.key == pygame.K_l:
            _toggle_mech_lab(game)  # W2 装配编辑器（FR-4.1）
        elif event.key == ROSTER_KEY:
            _toggle_pilot_panel(game)  # W8 驾驶员面板（D6，键位空闲已核）
        elif event.key == MECHLOPEDIA_KEY:
            _toggle_mechlopedia(game)  # G3 机体百科（P 键；roster 同款拦截路由）
        elif event.key == KEYBOARD_REF_KEY:
            game.show_keyboard_ref = True  # G3 键位帮助（H 键开；任意键关——见路由首分支）
        elif event.key == BATTLE_LOG_KEY:
            game.battle_log_visible = not game.battle_log_visible  # R9 战报浮层开关
        elif event.key == SAVE_KEY and not game.demo_mode:
            _quicksave(game)  # W4 存档（FR-4.1）
        elif event.key == LOAD_KEY and not game.demo_mode:
            _quickload(game)  # W4 读档（FR-4.1）
        elif event.key == BINDINGS["fire_mode"]:
            _cycle_fire_mode(game)
        elif event.key == BINDINGS["auto_command"]:
            _toggle_auto_command(game)
        elif event.key == JUMP_KEY:
            _issue_jump_order(game)  # 2.29 JumpJet（J 键；互斥路由经 dispatcher/jump_mech）
        elif event.key == pygame.K_m:
            game.audio.toggle_mute()  # W7 静音开关（FR-3.4，键位空闲已核）
        elif event.key == pygame.K_RETURN and event.mod & pygame.KMOD_ALT:
            _toggle_fullscreen(game)  # W11 全屏切换（Alt+Enter——官方 FullScreen prefs 键同构）
        elif event.key == TIME_SCALE_DOWN_KEY:
            _shift_time_scale(game, -1)  # T6-3 减速
        elif event.key == TIME_SCALE_UP_KEY:
            _shift_time_scale(game, +1)  # T6-3 加速
        elif (view_num := _camera_view_num(event.key)) is not None:
            # F-B 视图预设：F2-F5 召回 / CTRL+F2-F5 赋槽（仅 true3d 消费）。
            _handle_camera_view(game, view_num, bool(event.mod & pygame.KMOD_CTRL))
        elif event.key == PAUSE_KEY:
            if shift:
                game.run_mode = not game.run_mode  # H3 跑/走档（原版 KEY_SPACE changeSpeed 重排）
            else:
                game.paused = not game.paused  # 2.16 暂停切换（结算 overlay 路径先于本路由，互斥）
        elif event.key == PANEL_TAB_KEY:
            game.panel_tab = (game.panel_tab + 1) % 3  # H5 页签循环（TACMAP/INFO/VEHICLE）
        elif event.key == POWER_DOWN_KEY:
            _issue_order_action(game, OrderType.POWER_DOWN)  # H3 停机（KEY_NEXT 直源）
        elif event.key == POWER_UP_KEY:
            _issue_order_action(game, OrderType.POWER_UP)  # H3 启机（KEY_PRIOR 直源）
        elif event.key == EJECT_KEY:
            _issue_order_action(game, OrderType.EJECT)  # H3 弹射（KEY_END 直源）
        elif event.key == pygame.K_w and event.mod & pygame.KMOD_CTRL and event.mod & pygame.KMOD_SHIFT:
            _issue_order_action(game, OrderType.WITHDRAW)  # H3 撤离（Mac 键位重排留痕——原版走 GUI）
        elif (index := _formation_index(event.key)) is not None:
            if event.mod & pygame.KMOD_CTRL:
                _create_formation(game, index)  # 2.14 创建（Ctrl 态不清框选）
            else:
                _recall_formation(game, index)  # 2.14 召回全选
        elif event.key in _move_key_directions():
            dx, dy = _move_key_directions()[event.key]
            if game.paused:
                # 2.16：暂停期键盘移动同样入缓冲（sink 收集，恢复逐帧出队）。
                _dispatch_formation_move(
                    game.service,
                    game.dispatcher,
                    dx,
                    dy,
                    sink=game.command_buffer.append,
                    radio_hook=lambda uid: game.service.systems.call_radio("acknowledge", uid),
                )
            else:
                _dispatch_formation_move(
                    game.service,
                    game.dispatcher,
                    dx,
                    dy,
                    radio_hook=lambda uid: game.service.systems.call_radio("acknowledge", uid),
                )


def _shift_time_scale(game: Game, direction: int) -> None:
    """T6-3 变速档位步进（``[`` 减速 / ``]`` 加速；钳于 TIME_SCALES 序列两端）。

    只改战场时间流倍率（run_frame 模拟段 dt 缩放）；相机/输入/暂停/结算 UI
    全用真实时间（手感不随变速——现代 RTS 惯例）。非法当前值回退 1.0。"""
    try:
        index = TIME_SCALES.index(game.time_scale)
    except ValueError:
        index = TIME_SCALES.index(1.0)
    game.time_scale = TIME_SCALES[max(0, min(len(TIME_SCALES) - 1, index + direction))]


def _camera_view_num(key: int) -> int | None:
    """F2-F5 → 槽位 0-3（CAMERA_VIEW_KEYS 序号）；其余键 None 不消费。"""
    for num, view_key in enumerate(CAMERA_VIEW_KEYS):
        if key == view_key:
            return num
    return None


def _handle_camera_view(game: Game, view_num: int, assign: bool) -> None:
    """F-B 相机视图预设（官方语义）：F2-F5 召回槽位（Camera::setCameraView）；
    CTRL+F2-F5 赋槽 = 当前 altitude/pitch 写槽并落盘 prefs（missiongui.cpp
    cameraAssign0-3 + MechCmd2.cpp prefs 键）。仅 true3d 相机消费（classic 无
    3D 眼——非 true3d 静默忽略，不挡后续键路由）。"""
    if not isinstance(game.renderer, Renderer3D):
        return
    if assign:
        game.camera_views[view_num] = game.renderer.camera_view_state()
        save_camera_views(game.camera_views)
    else:
        game.renderer.apply_view_preset(view_num, game.camera_views[view_num])


def _toggle_pilot_panel(game: Game) -> None:
    """W8 驾驶员面板开关（D6）：R 键进入/退出；退出战局状态不变。

    首次进入惰性创建状态：槽位两态（FR-4.2 口径）——战役名册优先（整备期分配，
    E1/E2 主路径），无名册（mission-pak 沙盒）→ 参战玩家机甲；换绑一律经服务层
    assign_pilot 包装（headless 直测同路径，I9）。
    """
    if game.screen_state == "roster":
        _request_screen(game, "battle")
        return
    if game.campaign is not None and game.campaign.roster:
        units = list(game.campaign.roster)
    else:
        units = [m for m in game.service.mechs.values() if isinstance(m, Mech) and m.faction is Faction.PLAYER]
    if game.pilot_panel is None:
        game.pilot_panel = PilotPanelState(units, on_assign=lambda mech, pilot: assign_pilot(mech, pilot, units))
    else:
        game.pilot_panel.units = units  # 读档/换战后槽位表刷新（旧引用防悬空）
    _request_screen(game, "roster")


def _toggle_mechlopedia(game: Game) -> None:
    """G3 机体百科开关：P 键进入/退出（roster 拦截路由同款）；退出战局状态不变。

    名册 = 参战单位全量（Mech/Vehicle/Turret——百科语义：敌我皆可察看）。"""
    if game.screen_state == "mechlopedia":
        _request_screen(game, "battle", apply=lambda g: setattr(g, "mechlopedia", None))
        return
    game.mechlopedia = MechlopediaState(list(game.service.mechs.values()))
    _request_screen(game, "mechlopedia")


def _toggle_mech_lab(game: Game) -> None:
    """W2 装配编辑器开关（FR-4.1）：L 键进入/退出；退出战局状态不变。

    首次进入时惰性创建状态并注入确认回调（确认 → 应用到玩家首机甲 + 保存
    default_player，FR-5.1 出击路径同源）。
    """
    if game.screen_state == "mech_lab":
        _request_screen(game, "battle")
        return
    if game.mech_lab is None:
        offset = (0, 0)
        if game.lab_layout is not None:
            # V5：官方 800×600 画布 → 窗口居中（画布超窗任一轴 → 钳 0 顶/左对齐）。
            width, height = game.lab_layout.canvas_size
            offset = (max(0, (WINDOW_WIDTH_PX - width) // 2), max(0, (WINDOW_HEIGHT_PX - height) // 2))
        state = MechLabState(layout=game.lab_layout, layout_offset=offset)
        player_mech = next((m for m in game.service.mechs.values() if m.faction is Faction.PLAYER), None)

        def _confirm(config: LoadoutConfig) -> None:
            if isinstance(player_mech, Mech):
                config.apply(player_mech)
            state.service.save(config, "default_player")

        state.on_confirm = _confirm
        game.mech_lab = state
    _request_screen(game, "mech_lab")


def _poll_held_move(game: Game) -> None:
    """长按连续移动（用户反馈：按一次只走一段太短）：每帧轮询按住的移动键续段。

    语义：主选中机甲上一段走完（move_target 为空）且移动键仍按住 → 立即续发
    下一段（编队平行偏移，与单击同函数同语义）——按住期间段间无缝，松开即停。
    单击路径仍走 handle_event KEYDOWN（按下首帧轮询因目标未空自动跳过，不重发）。
    """
    primary = game.service.selected
    if primary is None or primary.move_target is not None:
        return
    pressed = pygame.key.get_pressed()
    for key, (dx, dy) in _move_key_directions().items():
        if pressed[key]:
            _dispatch_formation_move(
                game.service,
                game.dispatcher,
                dx,
                dy,
                radio_hook=lambda uid: game.service.systems.call_radio("acknowledge", uid),
            )
            return


def _toggle_fullscreen(game: Game) -> None:
    """W11 Alt+Enter 全屏切换：prefs FullScreen 翻转落盘 + set_mode 重建
    （SCALED 保留——逻辑 1280×720 不变，全屏物理拉伸）。dummy/不支持环境
    静默（探针容错，功能零损失）。"""
    _, _, full_screen = load_window_prefs()
    full_screen = not full_screen
    save_window_prefs(WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX, full_screen)
    flags = pygame.SCALED | (pygame.FULLSCREEN if full_screen else 0)
    with contextlib.suppress(pygame.error):
        game.screen = pygame.display.set_mode((WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX), flags)


def _request_screen(game: Game, state: str, apply: Callable[[Game], None] | None = None) -> None:
    """A4 统一切屏入口（mainmenu.cpp:254/479-481 直源时序）：有剪辑 → out-anim
    收口后应用（apply 回调携旧屏清理语义）；无资产 → 立即直赋（逐字节回退）。"""
    transition = game.screen_transition
    if transition is not None and transition.has_clips:
        transition.request(ScreenSwitch(state=state, apply=apply))
        return
    if apply is not None:
        apply(game)
    game.screen_state = state


def run_frame(game: Game, dt: float) -> None:
    """处理输入、推进一帧并渲染。

    2.16 暂停（M2）：paused 时跳过 tick/AI/特效（战局冻结），事件路由照常（指令
    入缓冲），相机照常（观察战场）；恢复后每帧出队 1 条缓冲指令（保序）。

    W13：模拟段收敛至 _sim_step（固定步长子步单元）；本函数保持「一次调用 =
    一步模拟 + 一帧渲染」存量语义（测试/回放确定性输入直调零扰动）。主循环
    高帧率路径走 run_frame_fixed（accumulator N 子步 + 插值渲染）。
    """
    for event in pygame.event.get():
        handle_event(game, event)
    # A4 屏切换过渡：状态机每帧推进（out→in 收口帧单次应用切屏载荷——
    # mainmenu.cpp:479-481 endAnim.isDone 才切屏直源时序）。
    _tick_screen_transition(game, dt)
    if _draw_nonbattle_screen(game):
        return
    if game.paused:
        _render_battle(game, dt, paused=True)
        return
    _sim_step(game, dt)
    _render_battle(game, dt)


def _draw_nonbattle_screen(game: Game) -> bool:
    """非战斗屏分支（W2 装配编辑器/W8 驾驶员面板/G3 百科/2.33 简报）：
    战斗推进挂起，仅绘制对应屏（命中绘制 + finish 并返回 True）。"""
    # W2 装配编辑器分支（FR-4.1）：lab 激活时战斗推进挂起，仅绘制装配界面。
    if game.screen_state == "mech_lab" and game.mech_lab is not None:
        draw_mech_lab(game.screen, game.mech_lab)
        _finish_frame(game)
        return True
    # W8 驾驶员面板分支（D6/I7）：roster 激活时战斗推进挂起，仅绘制面板（战局状态不变）。
    if game.screen_state == "roster" and game.pilot_panel is not None:
        draw_pilot_panel(game.screen, game.pilot_panel)
        _finish_frame(game)
        return True
    # G3 机体百科分支（roster 同款）：mechlopedia 激活时战斗推进挂起，仅绘制百科屏。
    if game.screen_state == "mechlopedia" and game.mechlopedia is not None:
        draw_mechlopedia(
            game.screen,
            game.mechlopedia,
            game.mechlopedia_layout,
            game.mechlopedia_list_rect,
            SHELL_OFFSET if game.mechlopedia_layout is not None else (0, 0),
        )
        _finish_frame(game)
        return True
    # 2.33 简报分支（M2）：briefing 激活时战斗推进挂起，仅绘制三区块（确认进 battle）。
    if game.screen_state == "briefing" and game.briefing is not None:
        draw_briefing(game.screen, game.briefing, game.briefing_layout, game.briefing_offset)
        _finish_frame(game)
        return True
    return False


def _sim_step(game: Game, dt: float) -> None:
    """W13 模拟子步（固定步长单元——确定性核心）：一次战场时间推进。

    守卫语义与原 run_frame 分支同源：非战斗屏/暂停零推进；部署期只推倒计时
    （真实域——官方 deploy 摆位窗口），归零开战当帧落穿继续模拟（原 run_frame
    同语义）。事件路由/相机/渲染在渲染帧域（run_frame/run_frame_fixed）不进子步。
    """
    if game.screen_state != "battle" or game.paused:
        return
    if game.deploy_timer_s is not None:
        game.deploy_timer_s = game.deploy_timer_s - dt
        if game.deploy_timer_s <= 0.0:
            game.deploy_timer_s = None  # 开战（落穿继续模拟——原 run_frame 分支直源语义）
        else:
            return  # 部署期冻结：tick/AI/特效挂起（倒计时 overlay 渲染在 _render_battle）
    if game.command_buffer:
        # 2.16 恢复逐帧出队：每逻辑帧 1 条，保序（DOD ≥3 条缓冲恢复语义）。
        buffered = game.command_buffer.pop(0)
        game.dispatcher.dispatch(buffered, game.service)
    _poll_held_move(game)
    if game.commander is not None:
        game.commander.update(game.service, game.dispatcher)
    if game.player_commander is not None:  # Q 键托管：玩家侧 AI 与敌方 AI 同源同路径
        game.player_commander.update(game.service, game.dispatcher)
    dt_sim = dt * game.time_scale  # T6-3：变速只缩放战场时间流（相机下行走真实 dt）
    if game.run_mode:
        dt_sim *= RUN_SPEED_FACTOR  # H3 跑/走档（原版 changeSpeed 默认速度档语义同构近似）
    game.service.tick(dt_sim)
    game.fx.update(game.service, dt_sim)  # W7：拖尾/烟雾/火焰自持发射 + 池推进（D6，tick 前 hook 已挂）
    game.renderer.advance_animation(dt_sim * 1000.0)  # M1 渲染层唯一时钟（水域/热量/闪烁）


def _render_battle(game: Game, dt: float, *, paused: bool = False) -> None:
    """战斗渲染帧（W13 拆分——渲染/收尾域）：相机 + 世界渲染 + 叠加层 + finish。

    paused：暂停观察态（拖框预览照常）；部署期：渲染不含拖框（原分支硬
    None 直源）+ 倒计时 overlay；render_alpha 供插值呈现（存量 1.0 恒等）。"""
    update_camera(game, dt)  # W7 自由相机：边缘滚动/拖拽（dt=帧时长）+ 钳制
    drag_rect: tuple[float, float, float, float] | None = None
    deploy_frozen = game.deploy_timer_s is not None
    if (paused or not deploy_frozen) and game.drag_start is not None and game.drag_current is not None:
        x0, y0 = game.drag_start
        x1, y1 = game.drag_current
        drag_rect = (x0, y0, x1, y1)
    game.renderer.render(
        game.service,
        game.camera.x,
        game.camera.y,
        drag_rect=drag_rect,
        auto_command=game.player_commander is not None,
        show_hints=not game.demo_mode,
        mission_id=game.mission_id,
        requisition_points=game.requisition_points,
        paused=paused,
        time_scale=game.time_scale,
        panel_tab=game.panel_tab,
        render_alpha=game.render_alpha,
    )
    _draw_battle_overlays(game)  # G3 编队栏 + 键位帮助（部署态含倒计时 overlay）
    _finish_frame(game)


def run_frame_fixed(game: Game, elapsed: float) -> None:
    """W13 主循环帧（固定逻辑步长与渲染解耦——高帧率 B2）：

    - accumulator 累积真实 elapsed（钳 MAX_FRAME_DT_S 防螺旋）→ N×SIMULATION_DT_S
      固定子步（模拟只吃固定步长序列——实测抖动不入模拟，回放/锁步确定性前提）；
    - 渲染每循环一帧（插值系数 render_alpha = 残量/步长——机甲/物影
      lerp(prev, cur, alpha) 平滑呈现；零子步高频帧同样出帧）；
    - 事件路由/屏切换过渡每渲染帧一次（原 run_frame 域语义）；
    - 螺旋钳制：单帧至多 MAX_SIM_STEPS_PER_FRAME 子步（超限残量清零——
      低帧率设备不积压）。

    存量 run_frame(game, dt) 直调路径（测试/回放）语义零扰动。"""
    for event in pygame.event.get():
        handle_event(game, event)
    _tick_screen_transition(game, elapsed)
    if _draw_nonbattle_screen(game):
        return
    if game.paused:
        _render_battle(game, elapsed, paused=True)
        return
    game.tick_accum = min(game.tick_accum + elapsed, MAX_FRAME_DT_S)
    steps = min(int(game.tick_accum / SIMULATION_DT_S + 1e-9), MAX_SIM_STEPS_PER_FRAME)
    if steps >= MAX_SIM_STEPS_PER_FRAME:
        game.tick_accum = 0.0  # 超限残量清零（低帧率设备不积压——牺牲时间精度保帧率）
    else:
        game.tick_accum -= steps * SIMULATION_DT_S
    for _ in range(steps):
        _sim_step(game, SIMULATION_DT_S)
    game.render_alpha = game.tick_accum / SIMULATION_DT_S
    _render_battle(game, elapsed)


def _tick_screen_transition(game: Game, dt: float) -> None:
    """A4 过渡状态机推进 + 切屏载荷单次应用（run_frame 头部，分支分派前）。"""
    transition = game.screen_transition
    if transition is None:
        return
    transition.update(dt)
    switch = transition.take_switch()
    if switch is not None:
        if switch.apply is not None:
            switch.apply(game)
        game.screen_state = switch.state


def _finish_frame(game: Game) -> None:
    """A4 帧收尾（flip 前唯一出口）：过渡平移 + 黑罩 + flip + 帧计数。

    平移（aanimobject.cpp:69-72 XDelta/YDelta 瞬态直源）：屏内容整体 blit 偏移，
    空隙露黑（官方菜单本体平移同观感）；|offset|<0.5 → 零操作（idle 态逐字节不变）。
    黑罩（mainmenu.cpp:762/776 interpolateColor 直源）：alpha 0..127 全屏黑 rect。"""
    transition = game.screen_transition
    if transition is not None and transition.active:
        offset_x, offset_y = transition.offset()
        if abs(offset_x) >= 0.5 or abs(offset_y) >= 0.5:
            content = game.screen.copy()
            game.screen.fill((0, 0, 0))
            game.screen.blit(content, (round(offset_x), round(offset_y)))
        dim = transition.dim_alpha()
        if dim > 0:
            overlay = pygame.Surface(game.screen.get_size(), pygame.SRCALPHA)
            overlay.fill((0, 0, 0, dim))
            game.screen.blit(overlay, (0, 0))
    pygame.display.flip()
    game.frames += 1


def _draw_battle_overlays(game: Game) -> None:
    """G3 战场叠加层（渲染尾、flip 前）：编队栏（有编队即绘）+ 键位帮助（H 开启）+ H2 模式提示
    + R9 战报追踪浮层（V 开关）。"""
    if game.formations:
        draw_force_group_bar(game.screen, game.formations, game.service)
    if game.show_keyboard_ref:
        draw_keyboard_ref(game.screen)
    _draw_mode_hint(game)
    _draw_battle_log(game)
    if game.deploy_timer_s is not None:  # R10-④ 部署倒计时（出击后摆位窗口）
        font = pygame.font.SysFont(_HUD_CJK_FONTS, 20, bold=True)
        countdown = f"部署期 {max(game.deploy_timer_s, 0.0):.1f}s"
        text = font.render(f"{countdown} —— 可下令摆位，倒计时后开战", True, _HINT_COLOR)
        surface = game.screen
        surface.blit(text, text.get_rect(midtop=(surface.get_width() // 2, 40)))


def _draw_battle_log(game: Game) -> None:
    """R9 战报追踪浮层（左上角最近 6 条事件，半透明底条——战败/战胜态势一目了然；
    用户裁决：debug 用，将来可关——V 键开关，缺省开）。"""
    if not game.battle_log_visible or not game.battle_log:
        return
    font = pygame.font.SysFont(_HUD_CJK_FONTS, 16)
    surface = game.screen
    lines = list(game.battle_log)
    panel = pygame.Surface((320, 10 + len(lines) * 22), pygame.SRCALPHA)
    panel.fill((0, 0, 0, 160))  # R10-① 底条加深（对比度——用户反馈「不明显」）
    surface.blit(panel, (8, 8))
    for index, (text, color) in enumerate(lines):
        surface.blit(font.render(text, True, color), (16, 12 + index * 22))


_HUD_CJK_FONTS = "PingFang SC, Hiragino Sans GB, STHeiti, Microsoft YaHei, Noto Sans CJK SC, WenQuanYi Micro Hei"
_HINT_COLOR = (255, 210, 80)


def _draw_mode_hint(game: Game) -> None:
    """H2 模式激活提示（原版 mState 光标提示语义近似）：顶栏中心黄字单行。"""
    parts: list[str] = []
    if game.attack_mode is not None:
        parts.append(f"攻击模式：{ATTACK_MODE_LABELS[game.attack_mode]}（右键目标 · ESC 取消）")
    if game.aim_mode is not None:
        parts.append(f"部位瞄准：{AIM_MODE_LABELS[game.aim_mode]}（下次右键攻击生效）")
    if game.airstrike_mode:
        parts.append("空袭：右键选择弹着区（ESC 取消）")
    if not parts:
        return
    font = pygame.font.SysFont(_HUD_CJK_FONTS, 18, bold=True)
    hint = font.render("  |  ".join(parts), True, _HINT_COLOR)
    surface = game.screen
    surface.blit(hint, hint.get_rect(midtop=(surface.get_width() // 2, 8)))


def _apply_terrain(battle_service: BattleService, terrain: str, script_elevation: ElevationGrid | None) -> None:
    """P1-A 地形高程接线：CLI --terrain hills 挂确定性丘陵；任务脚本 elevation 键
    显式声明时后挂覆盖（脚本优先于 CLI）；flat 且脚本无覆盖 → 保持全零平面
    （存量战局零改动）。
    2.18：hills 路径重建为 MutableElevationGrid（rows 数值逐字节一致，is_flat 语义
    不变）——丘陵战局弹坑破坏可用；脚本显式网格保持注入对象原样（身份断言前提）。"""
    if terrain == "hills":
        battle_service.elevation = MutableElevationGrid(generate_hills().rows)
    if script_elevation is not None:
        battle_service.elevation = script_elevation


def _default_object_types_path(pak_path: Path) -> Path:
    """P3 类型表推导：任务 .pak 的 ../Objects/object2.pak（缓存布局约定，存在才用）。"""
    return pak_path.parent.parent / "Objects" / "object2.pak"


def _run_mission_pak_session(
    args: argparse.Namespace,
    screen: pygame.Surface,
    asset_pack: MC2AssetPack | None,
    clock: pygame.time.Clock,
) -> int:
    """P3 内容驱动试玩：官方任务 .pak 构建单场战局（不走战役链/整备，§6.10）。

    玩家侧交互/Demo 与存量主循环同款；victory/defeat 谓词复用 MissionChain 静态口径；
    无敌方单位时提示沙盒试玩（QUIT 退出）。"""
    fit_path = args.mission_pak.with_suffix(".fit")
    object_types_path = _default_object_types_path(args.mission_pak)
    if not fit_path.exists():
        print(f"[PyMC2] 任务布置文件缺失：{fit_path}（.pak 旁应有同名 .fit）")
        return 1
    try:
        result = build_battle_from_mission_pak(args.mission_pak, fit_path, object_types_path)
        # T4-1：true3d 需 pak 地形/水域原数据（3D 网格切片 + 水面参数——2D V11 管线
        # 走量化网格 + JPG 池，不需要）。
        mission = load_mission_pak(args.mission_pak) if args.projection == "true3d" else None
    except (MissionPakBuildError, ValueError) as exc:
        print(f"[PyMC2] 任务 .pak 解析失败：{exc}")
        return 1
    battle = result.service
    print(
        f"[PyMC2] 任务 .pak 已加载：{args.mission_pak.name}"
        f"（单位 {result.units_placed} / 高程 {result.elevation_min:.0f}..{result.elevation_max:.0f}m"
        f" → 量化 0..3 / 裁剪窗 origin={result.crop_origin}）"
    )
    for notice in result.skipped_units[:8]:
        print(f"   [跳过] {notice}")
    if len(result.skipped_units) > 8:
        print(f"   [跳过] …共 {len(result.skipped_units)} 条")
    if result.degraded:
        print("[PyMC2] 未找到 object2.pak 类型表：单位全按机甲降级布置（无载具/炮塔分派）")
    enemies = [unit for unit in battle.mechs.values() if unit.faction is Faction.ENEMY]
    if not enemies:
        print("[PyMC2] 战局无敌方单位：沙盒试玩（QUIT 退出）")
    player_ai = AiCommander(Faction.PLAYER) if args.demo else None
    enemy_ai = AiCommander(Faction.ENEMY, defensive=True)  # R7 官方触发器待机语义
    enemy_ai.squad_map = dict(result.squad_map)  # R12-B ABL 分波组号（fit SquadNum 直源）
    mode_label = "AI Demo" if args.demo else "Interactive"
    pygame.display.set_caption(f"PyMC2 - Mission Pak ({args.mission_pak.stem}) [{mode_label}]")
    game = create_game(
        screen,
        service=battle,
        asset_pack=asset_pack,
        demo_mode=args.demo,
        projection=args.projection,
        mission_terrain=mission,
        # T4-1：pak 战局 fit [Water] 参数 + 裁剪窗原点注入（true3d 水面/网格对齐）。
        water_params=load_mission_water(fit_path) if args.projection == "true3d" else None,
        mission_crop=result.crop_origin,
        mission_name=args.mission_pak.stem,  # T5-11：colormap burnin 全图纹理链
    )
    game.renderer.sensor_radius_tiles = DEFAULT_SENSOR_RADIUS_TILES  # 2.28 雷达三态（HUD 呈现）
    game.renderer.fall_enabled = True  # 2.20 Fall 倒地动画（注入式激活，回归钉默认关口径）
    # T-B D5：pak 会话开局简报（e4_5 三区块先例；数据源 = pak 布置敌情 + 敌全灭回退
    # 目标——pak 无 ABL 目标脚本）。交互模式启用（--demo 无人确认跳过防阻塞，战役
    # 路径同款）；RETURN/空格确认进战斗，QUIT 退出。
    if not args.demo:
        _open_briefing_state(game, args.mission_pak.stem.upper(), args.mission_pak.stem.upper(), None, 0)
    while game.running and not MissionChain.is_victory(battle) and not MissionChain.is_defeat(battle):
        if game.screen_state == "battle" and game.deploy_timer_s is None:  # 2.33/R10-④ 挂起同款
            if player_ai is not None:
                player_ai.update(battle, game.dispatcher)
            enemy_ai.update(battle, game.dispatcher)
        elapsed = min(clock.tick(args.fps) / 1000.0, MAX_FRAME_DT_S)
        run_frame_fixed(game, elapsed)
    if not game.running:
        return 0
    victory = MissionChain.is_victory(battle)
    title = "MISSION ACCOMPLISHED" if victory else "MISSION FAILED"
    print(f"== 任务 .pak 战局结束：{title} ==")
    _show_settlement(game, title, (args.mission_pak.stem.upper(), "PRESS ENTER / SPACE / CLICK TO EXIT"), clock)
    return 0


def _print_settlement(state: CampaignState, result: MissionResult) -> None:
    """打印单任务结算摘要（文本 UI，M5 最小接线）。"""
    lost = "、".join(result.lost_unit_ids) if result.lost_unit_ids else "无"
    verdict = "胜利" if result.victory else "战败"
    print(f"== 任务结算 {result.mission_id}: {verdict} ==")
    print(
        f"   RP +{result.rp_reward}(奖励) +{result.rp_salvage}(salvage)"
        f" → 结余 {state.requisition_points} | 损失: {lost} | 幸存: {' '.join(result.survivor_ids) or '无'}"
    )


def _defeat_is_terminal(state: CampaignState, result: MissionResult) -> bool:
    """战败终局判定：名册全灭后无法再战——战役失败终局，不再重试空名册关卡。

    旧逻辑缺陷：全灭后重试以 0 台己方机甲开局，is_defeat 要求「至少曾有己方
    机甲」永不触发，只能靠连续战败 3 次兜底（软锁，用户真机踩中）。
    """
    return not result.victory and not state.roster


def _settlement_overlay(state: CampaignState, result: MissionResult) -> tuple[str, tuple[str, ...]]:
    """窗口内结算画面文案（ASCII，对齐 HUD 提示行惯例）。

    2.32：货币口径 = C_BILLS 单点映射（与面板槽位/简报三处一致）；存储键
    requisition_points 不变。"""
    title = "MISSION ACCOMPLISHED" if result.victory else "MISSION FAILED"
    lost = " ".join(result.lost_unit_ids) or "none"
    lines = (
        f"{result.mission_id}  {C_BILLS} +{result.rp_reward} reward +{result.rp_salvage} salvage"
        f" = {state.requisition_points}",
        f"LOSSES: {lost}",
        "PRESS ENTER / SPACE / CLICK TO CONTINUE",
    )
    return title, lines


def _open_briefing_state(game: Game, mission_id: str, title: str, objectives: object | None, c_bills: int) -> None:
    """简报态组装（2.33 M2 / T-B D5 单一入口）：三区块数据（缩略图复用 bake_minimap
    底图 / 敌军情报 = 存活敌方单位表 / 目标 = ObjectiveSet）→ screen_state 切
    briefing。战斗推进在确认前挂起（run_frame briefing 分支），AI 指令同样待确认后
    下发（战役路径与 pak 会话共用）。"""
    enemies = tuple(
        (unit.id, unit.hull_ratio)
        for unit in game.service.mechs.values()
        if unit.faction is Faction.ENEMY and unit.alive
    )
    # T4-1：true3d 渲染器无 minimap 底图（v1 简报缩略省略——留痕）。
    minimap = game.renderer.minimap_base if isinstance(game.renderer, Renderer) else None
    thumb = None if minimap is None else bake_minimap(minimap)
    game.briefing = build_briefing_data(mission_id, title, thumb, enemies, objectives, c_bills)
    game.briefing_open_frame = game.frames  # R5 防误触锚点
    # V5b 官方简报布局：官方画布居中偏移 + PLAY 按钮屏幕矩形（None 布局 → 键盘-only）。
    game.briefing_offset = (0, 0)
    game.briefing_deploy_rect = None
    if game.briefing_layout is not None:
        width, height = game.briefing_layout.canvas_size
        game.briefing_offset = (max(0, (WINDOW_WIDTH_PX - width) // 2), max(0, (WINDOW_HEIGHT_PX - height) // 2))
        game.briefing_deploy_rect = official_deploy_rect(game.briefing_layout, game.briefing_offset)
    _request_screen(game, "briefing")


def _open_briefing(
    game: Game,
    mission: MissionDef,
    objectives: object | None,
    c_bills: int,
) -> None:
    """2.33 开局简报（M2）：战役任务入口（数据组装见 _open_briefing_state 单一入口）。
    战斗推进在确认前挂起（run_frame briefing 分支），AI 指令同样待确认后下发。"""
    _open_briefing_state(game, mission.mission_id, mission.title, objectives, c_bills)


def _run_options(
    screen: pygame.Surface,
    clock: pygame.time.Clock,
    audio: AudioBus | None,
    layout: object | None = None,
) -> bool:
    """G3 选项屏（官方 MainMenu Options 项语义）：←→ 调 Music/Betty 音量
    （0.1 步进）→ AudioBus 即时生效 + save_volumes 落盘（prefs 官方键）。
    C2 位图化：layout = 官方 mcl_options.fit 件（asset_pack 注入，缺失 →
    程序化回退）；画布 800×600 居中偏移（240,60）。
    ESC 返回主菜单；QUIT 返回 False（菜单层收口退出）。"""
    state = OptionsMenuState(*load_volumes())
    state.full_screen = load_window_prefs()[2]  # W11 画质页全屏开关（prefs 官方键直源）
    offset = SHELL_OFFSET if layout is not None else (0, 0)
    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                # 波R1：鼠标点击接通（取消/确定钮返回 + 音量条点击设值——用户实机缺陷修复）
                click_action = handle_options_click(
                    state,
                    event.pos,
                    offset=offset,
                    has_layout=layout is not None,
                    screen_size=screen.get_size(),
                )
                if click_action == "back":
                    return True
                if click_action == "changed":
                    if audio is not None:
                        audio.set_volumes(state.music_volume, state.betty_volume)
                    save_volumes(state.music_volume, state.betty_volume)
                if click_action == "display_changed":  # W11：全屏开关翻转 → 重建 set_mode
                    save_window_prefs(WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX, bool(state.full_screen))
                    flags = pygame.SCALED | (pygame.FULLSCREEN if state.full_screen else 0)
                    with contextlib.suppress(pygame.error):
                        screen = pygame.display.set_mode((WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX), flags)
                continue
            action = handle_options_event(state, event)
            if action == "back":
                return True
            if action == "changed":
                if audio is not None:
                    audio.set_volumes(state.music_volume, state.betty_volume)
                save_volumes(state.music_volume, state.betty_volume)
            if action == "display_changed":  # W11：同点击路径（ENTER/←→ 切换）
                save_window_prefs(WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX, bool(state.full_screen))
                flags = pygame.SCALED | (pygame.FULLSCREEN if state.full_screen else 0)
                with contextlib.suppress(pygame.error):
                    screen = pygame.display.set_mode((WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX), flags)
        draw_options_menu(screen, state, layout, offset)
        pygame.display.flip()
        clock.tick(60)


def _run_load_screen(
    screen: pygame.Surface,
    clock: pygame.time.Clock,
    title: str,
    *,
    duration_s: float = LOAD_SCREEN_MIN_S,
    layout: object | None = None,
    bar: object | None = None,
    official_font: object | None = None,
) -> bool:
    """G2 载入屏（LoadScreen 官方语义）：任务确认 → 战场载入前 ≥1.2s 进度步进；
    任意键/点击可跳过。独立事件循环（_show_settlement 先例——存量路由零扰动）。
    C1 位图化：layout/bar = 官方 mcl_loadingscreen.fit 件（asset_pack 注入，
    任一缺失 → 程序化回退）；C5：official_font = 官方 .d3f 字形（LOADING
    文案直源）；画布 800×600 居中偏移（240,60）。
    返回 False = QUIT（调用方收口退出）。"""
    state = LoadScreenState(title, duration_s)
    offset = SHELL_OFFSET if layout is not None and bar is not None else (0, 0)
    while not state.done:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            if event.type in (pygame.KEYDOWN, pygame.MOUSEBUTTONDOWN):
                state.skip()  # 可跳过（官方载入等待的用户主动语义）
        state.update(1 / 60)
        draw_load_screen(screen, state, layout, bar, offset, official_font)
        pygame.display.flip()
        clock.tick(60)
    return True


def _run_intro(
    screen: pygame.Surface,
    clock: pygame.time.Clock,
    audio: AudioBus | None,
    logo: object | None = None,
) -> bool:
    """G2 开场叙事屏（新战役首关前）：Cinema1.wav 音轨 + 标题卡（Movies 实测
    无 bik——挂起留痕）；任意键/点击可跳过。C4 位图化：logo = 官方 SplashIntro
    logo 件（asset_pack 注入，缺失 → 程序化标题卡回退）；画布 800×600 居中
    偏移（240,60）。返回 False = QUIT。"""
    if audio is not None:
        audio.play_cinematic("cinema1")  # 官方过场音轨（Data/Sound 直源；缺曲静默）
    state = IntroScreenState()
    offset = SHELL_OFFSET if logo is not None else (0, 0)
    while not state.done:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            if event.type in (pygame.KEYDOWN, pygame.MOUSEBUTTONDOWN):
                state.skip()  # 可跳过（官方过场 cinematic skip 语义）
        state.update(1 / 60)
        draw_intro_screen(screen, state, logo, offset)
        pygame.display.flip()
        clock.tick(60)
    return True


def _show_settlement(
    game: Game,
    title: str,
    lines: tuple[str, ...],
    clock: pygame.time.Clock,
    *,
    timeout_s: float = SETTLEMENT_CONFIRM_TIMEOUT_S,
    misconfirm_guard_frames: int = SETTLEMENT_MISCONFIRM_GUARD_FRAMES,
) -> None:
    """窗口内结算呈现：重绘战场帧 + 遮罩摘要，回车/空格/点击继续，超时自动继续。

    R9 防误触（用户实证：战斗连点余波「即开即关」结算屏 → APP 突然结束观感）：
    打开首 SETTLEMENT_MISCONFIRM_GUARD_FRAMES 帧确认零消费（R5 简报冷却同口径）；
    QUIT 事件恒受理置 game.running=False 交由调用方收口。
    """
    deadline = time.monotonic() + timeout_s
    frames_open = 0
    while game.running and time.monotonic() < deadline:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                game.running = False
                return
            if frames_open >= misconfirm_guard_frames:
                if event.type == pygame.MOUSEBUTTONDOWN:
                    return
                if event.type == pygame.KEYDOWN and event.key in SETTLEMENT_CONTINUE_KEYS:
                    return
        update_camera(game)
        game.renderer.render(game.service, game.camera.x, game.camera.y)
        game.renderer.draw_settlement_overlay(title, lines)
        pygame.display.flip()
        frames_open += 1
        clock.tick(60)


def _run_salvage_phase(
    screen: pygame.Surface,
    clock: pygame.time.Clock,
    state: CampaignState,
    battle: BattleService,
    layout: ButtonLayout | None,  # B3：MCUI_MR_Layout 官方布局（None=程序化面板）
    list_rect: pygame.Rect | None,  # B3：SalvageAreaRect3 官方列表区
) -> set[str] | None:
    """B3 打捞屏（SalvageMechScreen 官方语义）：勾选要打捞的残骸 → 勾选集合。

    QUIT → None（调用方收口退出）；返回集合（可空）= 玩家选择（未勾选遗弃——
    回收选择权真实语义，官方缺省全不勾直源）。"""
    items = [
        SalvageItem(mech.id, mech.id, SalvageService.salvage_value(mech))
        for mech in battle.mechs.values()
        if mech.faction is Faction.ENEMY and not mech.alive
    ]
    salvage = SalvageMechState(items=items, cbills=state.requisition_points)
    offset = (0, 0)
    if layout is not None:
        width, height = layout.canvas_size
        offset = (max(0, (WINDOW_WIDTH_PX - width) // 2), max(0, (WINDOW_HEIGHT_PX - height) // 2))
    while True:
        origin = draw_salvage_screen(screen, salvage, layout, list_rect, offset)
        pygame.display.flip()
        clock.tick(60)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            outcome = salvage.handle(event, origin, 36, 480)
            if outcome == SALVAGE_CONFIRM:
                return set(salvage.checked)


def _run_pilot_review_phase(
    screen: pygame.Surface,
    clock: pygame.time.Clock,
    state: CampaignState,
    battle: BattleService,
    result: MissionResult,
    layout: ButtonLayout | None,  # W17：PilotReviewStatic/Button 官方布局（None=程序化面板）
    list_rect: pygame.Rect | None,  # W17：PilotReviewRect0 官方列表区
) -> None:
    """W17 驾驶员检阅屏（PilotReviewScreen 官方语义）：结算流打捞屏后第二屏。

    条目 = 幸存（roster 序——carryover 回写后名册即参战幸存序）+ 阵亡
    （result.lost_unit_ids → battle.mechs 取 pilot 名——官方 DeadPilotListItem
    KIA 框语义）；rank 徽标 = gunnery_rank 派生展示口径（promotePilot 显式
    晋级留痕）。QUIT 由 game.running 收口（调用方 while running 域）。"""
    lost_names: dict[str, str] = {}
    for unit_id in result.lost_unit_ids:
        mech = battle.mechs.get(unit_id)
        if mech is not None and mech.pilot is not None:
            lost_names[unit_id] = mech.pilot.name
    entries: list[PilotReviewEntry] = []
    for mech in state.roster:  # 幸存序（官方 ActivePilotListItem 语义）
        if mech.pilot is not None:
            rank = int(mech.pilot.gunnery_rank)
            entries.append(
                PilotReviewEntry(
                    name=mech.pilot.name,
                    kills=mech.pilot.kills,
                    rank_label=f"Rank {rank + 1}",
                    dead=False,
                    mech_id=mech.id,
                )
            )
    for unit_id, pilot_name in lost_names.items():  # 阵亡（官方 DeadPilotListItem KIA 框语义）
        entries.append(PilotReviewEntry(name=pilot_name, kills=0, rank_label="", dead=True, mech_id=unit_id))
    review = PilotReviewState(entries=entries)
    offset = (0, 0)
    if layout is not None:
        width, height = layout.canvas_size
        offset = (max(0, (WINDOW_WIDTH_PX - width) // 2), max(0, (WINDOW_HEIGHT_PX - height) // 2))
    while True:
        origin = draw_pilot_review_screen(screen, review, layout, list_rect, offset)
        pygame.display.flip()
        clock.tick(60)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return
            if review.handle(event, origin, 36, 557) == PILOT_REVIEW_CONFIRM:
                return


def _run_refit_phase(
    state: CampaignState,
    refit: RefitService,
    shell: tuple[pygame.Surface, pygame.time.Clock, tuple[object, object, object]] | None = None,
    artwork: pygame.Surface | None = None,
) -> bool:
    """整备阶段：修复全部受损机甲 → 购入新机甲（V5c 双路径）。返回 False = QUIT。

    shell 非 None 且三布局齐 → 官方位图整备壳（机库/购买/驾驶员 GUI——购买交互
    化，refit.hire 复用；artwork = B6 购买屏机甲立绘，None → 无立绘回退）；
    None/布局缺 → 现状 print 流程逐字节不变（自动购入一台）。"""
    print("== 整备 ==")
    summary: list[str] = []
    for mech in list(state.roster):
        cost = refit.repair_cost(mech)
        if cost > 0 and refit.repair(state, mech.id):
            line = f"修复 {mech.id}（-{cost} {C_BILLS} → 结余 {state.requisition_points}）"
            print(f"   {line}")
            summary.append(line)
    if shell is not None:
        screen, clock, layouts = shell
        if all(layout is not None for layout in layouts):
            from pymc2.presentation.logistics_shell import run_refit_shell

            return run_refit_shell(screen, clock, state, refit, summary, layouts, artwork)
    hired = refit.hire(state)
    if hired is not None:
        print(f"   新购 {hired.id}（-{HIRE_COST_RP} {C_BILLS} → 结余 {state.requisition_points}）")
    return True


def _run_editor(args: argparse.Namespace, screen: pygame.Surface, clock: pygame.time.Clock) -> int:
    """C1 编辑器 GUI 会话（docs/MAP_EDITOR_DESIGN_20261215.md §4）：画刷绘制 +
    S 保存（IO 副作用在组合根——state 纯数据）+ ESC 退出。"""
    from pymc2.presentation.editor import (
        EditorState,
        draw_editor,
        handle_editor_event,
        load_editor_map,
        save_editor_map,
    )

    state = load_editor_map(args.editor_map) if args.editor_map is not None else EditorState()
    print("[PyMC2] 编辑器就绪：1 raise / 2 lower / 3 water / 4 unit(T 轮换) / 5 erase；S 保存；ESC 退出")
    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return 0
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return 0
            if event.type == pygame.KEYDOWN and event.key == pygame.K_s:
                path = save_editor_map(state)
                print(f"[PyMC2] 编辑器地图已保存：{path}")
            else:
                handle_editor_event(state, event, screen.get_size())
        draw_editor(screen, state)
        pygame.display.flip()
        clock.tick(60)


def _run_editor_map_session(
    args: argparse.Namespace, screen: pygame.Surface, asset_pack: MC2AssetPack | None, clock: pygame.time.Clock
) -> int:
    """C1 编辑器地图试玩会话（§5 DOD）：JSON → 战局全链（HUD/指令/交战/渲染）。

    胜负 = 一方全灭（无战役链——单场战局）；ESC/QUIT 提前退出。"""
    from pymc2.services.editor_map import build_battle_from_editor

    built = build_battle_from_editor(args.editor_map)
    game = create_game(
        screen,
        service=built.service,
        asset_pack=asset_pack,
        demo_mode=args.demo,
        projection=args.projection,
        mission_terrain=built.mission_terrain,
        mission_crop=(0, 0),
        mission_name=args.editor_map.stem,
    )
    game.renderer.sensor_radius_tiles = DEFAULT_SENSOR_RADIUS_TILES
    game.mission_id = args.editor_map.stem
    mode_label = "AI Demo" if args.demo else "Interactive"
    pygame.display.set_caption(f"PyMC2 - Editor Map ({args.editor_map.stem}) [{mode_label}]")
    outcome = "DRAW"
    while game.running:
        alive_player = any(m.faction == Faction.PLAYER for m in game.service.mechs.values())
        alive_enemy = any(m.faction == Faction.ENEMY for m in game.service.mechs.values())
        if not alive_enemy:
            outcome = "VICTORY"
            break
        if not alive_player:
            outcome = "DEFEAT"
            break
        elapsed = min(clock.tick(args.fps) / 1000.0, MAX_FRAME_DT_S)
        run_frame_fixed(game, elapsed)
    if game.running:
        _show_settlement(
            game,
            f"MAP {outcome}",
            (f"EDITOR MAP: {args.editor_map.stem}", "PRESS ENTER / SPACE / CLICK TO EXIT"),
            clock,
        )
    return 0


def _load_campaign_state_from_save() -> CampaignState | None:
    """F-A 菜单读档：恢复战役指针（mission_index/RP/名册），从存档任务重开该关
    （战局中 I 键快读仍走 _quickload 战局全量恢复——两路分工留痕）。失败回 None
    （菜单不阻塞，可重选）。"""
    try:
        save = _SAVE_SERVICE.load()
    except SaveError as exc:
        print(f"[PyMC2] 读档失败（{exc.code}）：{exc.detail}")
        return None
    return CampaignState.from_dict(save.campaign)


def _run_operation_select(
    screen: pygame.Surface,
    clock: pygame.time.Clock,
    titles: Sequence[str],
    layout: ButtonLayout | None = None,  # B2：组 OperationFile.fit 覆盖层（None=程序化面板）
    base_layout: ButtonLayout | None = None,  # B2：MCL_CM_Layout 底图（官方合成口径）
) -> int | None:
    """B2 Operation 选择屏（MissionSelectionScreen.cpp:236-310 官方语义）：独立
    事件循环（_run_main_menu 先例）。返回可选任务下标（titles 序）；QUIT → None；
    ESC → 0（自动选首可选——官方 nextAvailableMission 续关语义）。"""
    select = OperationSelectState(tuple(titles))
    offset = (0, 0)
    if layout is not None:
        width, height = layout.canvas_size
        offset = (max(0, (WINDOW_WIDTH_PX - width) // 2), max(0, (WINDOW_HEIGHT_PX - height) // 2))
    while True:
        origin = draw_operation_select(screen, select, layout, offset, base_layout)
        pygame.display.flip()
        clock.tick(60)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            picked = select.handle(event, origin, 36)
            if picked is None:
                continue
            if picked == OPERATION_BACK:
                return 0
            return picked


def _run_main_menu(
    screen: pygame.Surface,
    clock: pygame.time.Clock,
    chain: MissionChain,
    audio: AudioBus | None = None,  # G2：开场叙事 Cinema1.wav（None = 静默叙事卡）
    layout: ButtonLayout | None = None,  # V5b：官方 mcl_mm.fit 布局（None=程序化回退）
    mission_layout: ButtonLayout | None = None,  # V5c：官方 MCL_CM_Layout.fit 布局
    options_layout: ButtonLayout | None = None,  # C2：官方 mcl_options.fit 布局（None=程序化回退）
    splash_logo: object | None = None,  # C4：官方 SplashIntro logo 件（None=程序化标题卡回退）
) -> CampaignState | None:
    """F-A 主菜单（MainMenu→MissionSelection 官方语义 MVP）：独立事件循环
    （_show_settlement 先例——handle_event/run_frame 存量路由零扰动）。

    V5b：官方布局在场 → mcl_mm.fit 底图铺底 + 官方按钮几何接管鼠标命中
    （official_rects 注入 state；文案本地叠加）；None → 程序化面板逐字节不变。
    V5c：任务选择屏官方 MCL_CM_Layout.fit 布局（任务列表叠进官方地图区
    CMRect3——origin/step/width 按官方区直源）。

    新战役 → 任务选择（战役链任务列表，选中 i → state.mission_index = i，战役
    循环从该关起跑；选中首关 → 开场叙事屏 Cinema1.wav+标题卡——G2）；读档 →
    战役指针恢复（失败打印并留在菜单）；退出/QUIT → None。返回继续战役用的
    CampaignState。"""
    menu = MainMenuState()
    offset = (0, 0)
    if layout is not None:
        width, height = layout.canvas_size
        offset = (max(0, (WINDOW_WIDTH_PX - width) // 2), max(0, (WINDOW_HEIGHT_PX - height) // 2))
        menu.official_rects = official_menu_rects(layout, offset)
    if audio is not None:
        audio.start_menu_music()  # W9 主菜单曲（mcl_mm.fit:26 TuneId=27 → DMS27 loop 直源）
    select: MissionSelectState | None = None
    select_origin, select_step, select_width = (0, 0), 36, 480
    select_offset = (0, 0)
    if mission_layout is not None:
        cm_width, cm_height = mission_layout.canvas_size
        select_offset = (max(0, (WINDOW_WIDTH_PX - cm_width) // 2), max(0, (WINDOW_HEIGHT_PX - cm_height) // 2))
    while True:
        if select is None:
            origin = draw_main_menu(screen, menu, layout, offset)
        else:
            origin = draw_mission_select(screen, select, mission_layout, select_offset)
            if mission_layout is not None:
                select_origin = origin  # 官方模式 = CMRect3 屏区左上
                select_step = mission_list_step(len(select.titles))
                select_width = OFFICIAL_MISSION_LIST_RECT.w
            else:
                select_origin, select_step, select_width = origin, 36, 480
        pygame.display.flip()
        clock.tick(60)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return None
            if select is None:
                action = menu.handle(event, origin, 40)
                if action == "quit":
                    return None
                if action == "campaign":
                    if chain.tree is not None:  # B2：官方战役树接管选线 → 直进战役循环（Operations 屏语义）
                        new_state = start_campaign()
                        if not _run_intro(
                            screen, clock, audio, logo=splash_logo
                        ):  # G2/C4：开场叙事（官方 splash logo）
                            return None
                        return new_state
                    select = MissionSelectState(mission_titles(chain.missions))
                elif action == "options":  # G3 选项屏（官方 Options 项语义；ESC 返回菜单）
                    if not _run_options(screen, clock, audio, layout=options_layout):
                        return None
                elif action == "load":
                    loaded = _load_campaign_state_from_save()
                    if loaded is not None:
                        print(f"[PyMC2] 战役已读取：任务 {loaded.mission_index + 1} 起跑")
                        return loaded
            else:
                picked = select.handle(event, select_origin, select_step, select_width)
                if picked is None:
                    continue
                if picked < 0:  # ESC 返回主菜单
                    select = None
                    continue
                state = start_campaign()
                state.mission_index = picked  # 官方 MissionSelection 语义：选中即起跑关
                if picked == 0 and not _run_intro(screen, clock, audio, logo=splash_logo):  # G2/C4：开场叙事
                    return None
                return state


def main(argv: Sequence[str] = ()) -> int:
    """默认交互模式：玩家手操己方机甲 vs 敌方 AI 指挥官；``--demo`` 切双侧 AI 自动演示。"""
    args = parse_args(argv)
    asset_pack = _load_asset_pack(args.mc2_assets)
    pygame.init()
    load_key_bindings()  # W11：键位重映射档（prefs KeyBindings 节——缺省=现行常量）
    try:
        # W11 高 DPI 路径：逻辑分辨率恒 1280×720（布局硬编码零扰动）+ SCALED
        # 物理上屏（Retina 2x 渲染——文字/精灵清晰度第一感知项）+ prefs
        # FullScreen（prefs.cpp:191 官方键直源）。SCALED 不支持环境（dummy/
        # 旧 SDL）回退普通窗口——功能零损失。
        _, _, full_screen = load_window_prefs()
        flags = pygame.SCALED | (pygame.FULLSCREEN if full_screen else 0)
        try:
            screen = pygame.display.set_mode((WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX), flags)
        except pygame.error:
            screen = pygame.display.set_mode((WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX))
        clock = pygame.time.Clock()
        if args.mission_pak is not None:  # P3 内容驱动试玩（缺省关闭，存量路径不变）
            return _run_mission_pak_session(args, screen, asset_pack, clock)
        if args.editor:  # C1 编辑器 GUI（画刷绘制 → S 保存 → ESC 退出）
            return _run_editor(args, screen, clock)
        if args.editor_map is not None:  # C1 编辑器地图试玩（JSON → 战局全链）
            return _run_editor_map_session(args, screen, asset_pack, clock)
        mode_label = "AI Demo" if args.demo else "Interactive"
        pygame.display.set_caption(f"PyMC2 - M5 Campaign / M6 Mission Script ({mode_label})")
        state = start_campaign()
        # B2：官方战役树注入（无资产 → None → demo 单指针逐字节不变）。
        tree = asset_pack.campaign_tree if asset_pack is not None else None
        tree_titles: dict[str, str] = {}
        if tree is not None and asset_pack is not None:
            for group in tree.groups:
                for fit_mission in group.missions:
                    tree_titles.setdefault(
                        fit_mission.file_name, asset_pack.mission_display_name(fit_mission.file_name)
                    )
            if tree_titles:
                print(
                    f"[PyMC2] 官方战役树接管：{len(tree.groups)} 组 / {sum(len(g.missions) for g in tree.groups)} 任务"
                )
        chain = MissionChain(tree=tree, titles=tree_titles, assets=asset_pack)  # 波5：官方任务 .fit 直读注入
        # B2：Operation 选择屏底图（官方合成口径 = CM 战役地图 + 组覆盖层）。
        op_base_layout = asset_pack.mission_select_layout if asset_pack is not None else None
        script = load_mission_script(_default_script_path())
        # 交互模式玩家侧不挂指挥官（指令仅来自真人输入 origin=PLAYER）；--demo 保留双侧 AI。
        player_ai = AiCommander(Faction.PLAYER) if args.demo else None
        enemy_ai = AiCommander(Faction.ENEMY, defensive=True)  # R7 官方触发器待机语义
        refit = RefitService()
        # V5c：官方整备壳三布局（机库/购买/驾驶员；lazy 解析缓存；缺任一 → print 流程回退）。
        refit_bay = asset_pack.mech_bay_layout if asset_pack is not None else None
        refit_purchase = asset_pack.purchase_layout if asset_pack is not None else None
        refit_pilot = asset_pack.pilot_ready_layout if asset_pack is not None else None
        # B6：购买屏机甲立绘（hire 产出 px-NN 的模板 kind = "px" → madcat 候选链；
        # 资产缺 → None 回退）。
        refit_artwork = asset_pack.mech_artwork(ROSTER_UNIT_PREFIX.rstrip("-")) if asset_pack is not None else None

        def _campaign_session(state: CampaignState) -> bool:
            """单轮战役任务循环（F-A 主菜单后调用；R9 终局回主菜单重开）。

            返回 True = 战役终局（名册全灭/重试耗尽）或完成 → 回主菜单；
            False = QUIT → 退出进程。--demo 由调用方单轮收口（终局即退，语义不变）。
            """
            retries = 0
            failed_mission_id: str | None = None
            while chain.has_next(state):
                # B2 Operation 选择屏：树模式先解析当前组可选任务（单可选直选——官方
                # nextAvailableMission 语义）；组内多线且非 demo 非重试 → 玩家选作战线
                # 起跑（MissionSelectionScreen.cpp:236-310 语义）。
                if chain.tree is not None:
                    active_tree = chain.tree  # 局部收窄（树模式守卫——mypy union 消解）
                    available = chain.available(state)
                    if available:
                        state.mission_index = available[0][0]
                    if not args.demo and failed_mission_id is None and asset_pack is not None and len(available) > 1:
                        picked = _run_operation_select(
                            screen,
                            clock,
                            [m.title for _idx, m in available],
                            asset_pack.operation_layout(active_tree.groups[state.group_index].operation_file),
                            op_base_layout,
                        )
                        if picked is None:
                            return False
                        state.mission_index = available[picked][0]
                mission = chain.current_def(state)
                if mission.mission_id != failed_mission_id:
                    retries = 0  # 换关重置重试计数
                roster_ids = " ".join(m.id for m in state.roster) or "无"
                print(f"== 任务开始 {mission.mission_id}: {mission.title}（名册 {roster_ids}）==")
                if not args.demo and not _run_load_screen(  # G2 载入屏：任务确认 → 战场载入前（官方 LoadScreen 语义）
                    screen,
                    clock,
                    f"{mission.mission_id} {mission.title}",
                    layout=(asset_pack.loading_screen_layout if asset_pack is not None else None),  # C1 位图化
                    bar=asset_pack.loading_bar if asset_pack is not None else None,
                    official_font=(asset_pack.official_font(17) if asset_pack is not None else None),  # C5 官方字形
                ):
                    return False
                battle = chain.start_mission(state)
                enemy_ai.squad_map = {
                    spec.unit_id: spec.squad for spec in mission.enemies if spec.squad
                }  # R12-B ABL 分波组号（fit `ul SquadNum` 直源——整组接触激活）
                # 2.23 道路加速：默认地图道路十字（row10/col25）由组合根注入（判定规则
                # 统一 terrain_rules.is_road_tile；直构战局/测试缺省 None 零改动）。
                battle.road_tiles = default_road_tiles()
                _apply_terrain(battle, args.terrain, script.elevation)  # P1-A：地形高程（CLI + 脚本覆盖）
                context = ScriptContext(battle=battle, campaign=state)
                engine = ScriptEngine(script, context)
                if state.mission_index == 0:
                    engine.attach(battle)  # 示例脚本叙事对应首关（增援/RP 奖励/胜负）
                game = create_game(
                    screen, service=battle, asset_pack=asset_pack, demo_mode=args.demo, projection=args.projection
                )
                game.renderer.sensor_radius_tiles = DEFAULT_SENSOR_RADIUS_TILES  # 2.28 雷达三态（HUD 呈现）
                game.renderer.fall_enabled = True  # 2.20 Fall 倒地动画（注入式激活，回归钉默认关口径）
                game.campaign = state  # W4 存档引用（RP/名册/任务指针）
                game.mission_id = mission.mission_id  # V3 面板任务名槽位
                # F-C → W9：任务曲官方直源（mission fit `uc scenarioTuneNum` →
                # SOUND.SND [DigitalMusic] DMS{id}——abl MissionStartTune 链；
                # fit 缺失/无字段/无资产包 → 官方缺省 0）。Betty 目标简报语音
                # （--demo 无人值守跳过防叠音）。
                tune_num = 0
                if asset_pack is not None:
                    mission_fit = asset_pack.root / "Data" / "missions" / f"{mission.mission_id}.fit"
                    tune_num = scenario_tune_from_fit(mission_fit) or 0
                game.audio.start_mission_tune(tune_num)
                if not args.demo:
                    game.audio.play_voice("mission_start")
                if not args.demo:  # 2.33 开局简报（交互模式；--demo 无人确认，跳过防阻塞）
                    _open_briefing(game, mission, script.objectives, state.requisition_points)
                while (
                    game.running
                    and context.outcome is None
                    and not chain.is_victory(battle)
                    and not chain.is_defeat(battle)
                ):
                    # R10-④：部署期 AI/自动交战挂起（2.33 简报挂起同口径）
                    if game.screen_state == "battle" and game.deploy_timer_s is None:
                        if player_ai is not None:
                            player_ai.update(battle, game.dispatcher)
                        enemy_ai.update(battle, game.dispatcher)
                    game.requisition_points = state.requisition_points  # V3 面板 RP 槽位（每帧回写）
                    for betty_id in engine.betty_requests:  # W9 目标语音（objective.cpp:1932 官方直源）
                        game.audio.play_betty(betty_id)
                    engine.betty_requests.clear()
                    elapsed = min(clock.tick(args.fps) / 1000.0, MAX_FRAME_DT_S)
                    run_frame_fixed(game, elapsed)
                if not game.running:
                    return False  # QUIT：直接退出，不做结算
                for message in context.messages:
                    print(f"   [战报] {message}")
                # B3 打捞屏（回收选择权）：胜利 + 资产在场 + 非重试 → 勾选打捞（官方
                # skipSalvageScreen 门控直源——树模式任务 PlaySalvage=False 跳过）；
                # demo/无资产/战败 → None=自动全收（逐字节回退红线）。
                salvage_selection: set[str] | None = None
                if not args.demo and asset_pack is not None and chain.is_victory(battle):
                    play_salvage = True
                    if chain.tree is not None:
                        salvage_group = chain.tree.groups[state.group_index]
                        salvage_mi = min(max(state.mission_index, 0), len(salvage_group.missions) - 1)
                        play_salvage = salvage_group.missions[salvage_mi].play_salvage
                    if play_salvage:
                        salvage_selection = _run_salvage_phase(
                            screen,
                            clock,
                            state,
                            battle,
                            asset_pack.salvage_layout,
                            asset_pack.salvage_list_rect,
                        )
                        if salvage_selection is None:
                            return False
                        if salvage_selection:
                            print(f"   打捞收口：{'、'.join(sorted(salvage_selection))}（未勾选残骸遗弃）")
                        else:
                            print("   打捞收口：放弃全部残骸")
                result = chain.complete_mission(
                    state, battle, rng=battle._rng, salvage_selected=salvage_selection
                )  # 2.19+D7：战利品入结算单一入口；B3 勾选透传
                # F-C → W9：任务结束停曲 + 结算曲官方直源（mission.cpp:684-688
                # WIN/LOSE_TUNE_0 = DMS8/9 单发）+ Betty 结果语音（胜/负官方
                # cmp_res_win/lose——官方 Betty 通道与音乐流并行，同序播放）。
                game.audio.stop_bgm()
                game.audio.play_result_tune(result.victory)
                game.audio.play_voice("victory" if result.victory else "defeat")
                if result.loot:
                    print(f"   战利品入库：{'、'.join(result.loot)}")
                    game.audio.play_voice("loot")  # F-C：战利品入账语音
                _print_settlement(state, result)
                _show_settlement(game, *_settlement_overlay(state, result), clock)
                if not game.running:
                    return False
                if result.victory:
                    failed_mission_id = None  # B2：胜后重进 Operation 选择屏（组内多线时）
                    # W17：驾驶员检阅屏（官方 MissionResults 结算流——打捞后第二屏；
                    # demo 跳过——官方 skipPilotReview 同款门控语义，布局缺 → 程序化面板）
                    if not args.demo and asset_pack is not None:
                        _run_pilot_review_phase(
                            screen,
                            clock,
                            state,
                            battle,
                            result,
                            asset_pack.pilot_review_layout,
                            asset_pack.pilot_review_list_rect,
                        )
                    refit_shell = (
                        (screen, clock, (refit_bay, refit_purchase, refit_pilot)) if asset_pack is not None else None
                    )
                    if not _run_refit_phase(state, refit, refit_shell, refit_artwork):
                        return False  # 整备壳 QUIT → 战役收口退出
                elif _defeat_is_terminal(state, result):
                    print("== 战役失败：名册全灭，战役终局 ==")
                    return True  # R9：回主菜单可重开战役
                else:
                    retries += 1
                    failed_mission_id = result.mission_id
                    if retries >= MAX_RETRIES_PER_MISSION:
                        print("== 战役失败：同任务连续战败 3 次，演示结束 ==")
                        return True  # R9：回主菜单可重开战役
            print(f"== 战役 {state.campaign_id} 完成：全 {len(chain.missions)} 任务结算 ==")
            _show_settlement(
                game,
                "CAMPAIGN COMPLETE",
                (f"ALL {len(chain.missions)} MISSIONS SETTLED", "PRESS ENTER / SPACE / CLICK TO EXIT"),
                clock,
            )
            return game.running  # R9：完成结算后回主菜单（QUIT → False 收口）

        while True:  # R9：终局（名册全灭/重试耗尽/战役完成）回主菜单可重开战役
            if not args.demo:
                menu_audio = AudioBus()
                menu_audio.set_asset_pack(asset_pack)  # G2：开场叙事 Cinema1.wav 官方直源
                # V5b：官方 mcl_mm.fit 布局注入（None → 程序化面板逐字节不变）。
                menu_layout = asset_pack.main_menu_layout if asset_pack is not None else None
                # V5c：官方任务选择 MCL_CM_Layout.fit 注入（None → 程序化列表逐字节不变）。
                mission_layout = asset_pack.mission_select_layout if asset_pack is not None else None
                # C2：官方选项 mcl_options.fit 注入（None → 程序化选项屏逐字节不变）。
                options_layout = asset_pack.options_layout if asset_pack is not None else None
                # C4：官方 SplashIntro logo 注入（None → 程序化标题卡逐字节不变）。
                splash_logo = asset_pack.splash_logo if asset_pack is not None else None
                menu_state = _run_main_menu(
                    screen,
                    clock,
                    chain,
                    audio=menu_audio,
                    layout=menu_layout,
                    mission_layout=mission_layout,
                    options_layout=options_layout,
                    splash_logo=splash_logo,
                )
                if menu_state is None:
                    menu_audio.stop_bgm()  # W9：退出收口停菜单曲（mixer 全局——实例丢弃不停音）
                    return 0
                menu_audio.stop_bgm()  # W9：进战斗前停菜单曲（任务曲新实例接管——官方 STREAM1 单流语义）
                state = menu_state
            if not _campaign_session(state) or args.demo:
                return 0  # QUIT 收口；--demo 单轮语义不变（终局即退）
    finally:
        pygame.quit()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
