"""B2 Operation 选择屏 e2e（真资产 skipif——CI 无资产跳过；本地全量取证）。

官方作战线选择旅程（MissionSelectionScreen.cpp:236-310 直源语义）：战役树
CHOICE 分支组（组 5）多任务可选 → 官方 OperationFile.fit（MCL_CM_op1_6）位图
铺底 + 任务按钮接管命中 → 点击选线 → 链解析起跑对应任务。程序化回退面板
截图对照（无资产逐字节回退红线）。截图留痕（docs/assets/uat_b2/）。
"""

from __future__ import annotations

import pathlib

import pygame
import pytest

from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.operation_select import OperationSelectState, draw_operation_select
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.campaign_state import CampaignState
from pymc2.services.mission_chain import MissionChain

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_b2"
OFFSET = (0, 0)
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


def test_official_operation_select_journey() -> None:
    """官方作战线选择旅程：CHOICE 组 3 可选线 → 官方按钮命中选线 → 链起跑对应任务。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    pack = MC2AssetPack.load(_REAL_ROOT)
    tree = pack.campaign_tree
    assert tree is not None  # B1：官方战役树直读（13 组 / 24 任务）
    group_index = 5  # CHOICE_1：4 任务 / NumberToComplete=2 / 1 初始 Hidden
    state = CampaignState(campaign_id="uat_b2", group_index=group_index)
    titles = {m.file_name: pack.mission_display_name(m.file_name) for g in tree.groups for m in g.missions}
    chain = MissionChain(tree=tree, titles=titles)
    available = chain.available(state)
    assert len(available) == 3  # 4 线 − 1 初始 Hidden（官方 getCurrentMissions 语义）

    group = tree.groups[group_index]
    layout = pack.operation_layout(group.operation_file)
    assert layout is not None  # MCL_CM_op1_6.fit 官方作战线覆盖层直读
    base_layout = pack.mission_select_layout  # MCL_CM_Layout 底图（官方合成口径）
    assert base_layout is not None
    select = OperationSelectState(tuple(m.title for _idx, m in available))
    origin = draw_operation_select(screen, select, layout, OFFSET, base_layout)
    assert len(select._button_rects) == 3  # Button0..2 = 可选任务（MSG_FIRST_MISSION+i 直源）

    # 官方地图标记命中：点击 Button1 → 选中第 2 条作战线（列表命中走 origin/step）
    rect1 = select._button_rects[1]
    click = pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=rect1.center, button=1)
    picked = select.handle(click, origin, 36)
    assert picked == 1
    state.mission_index = available[picked][0]
    mission = chain.current_def(state)
    assert mission.mission_id == available[picked][1].mission_id  # 选线 → 起跑对应任务（setMission 直源语义）
    assert mission.mission_id in titles

    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, f"{SHOT_DIR}/b2_operation_official.png")
    assert pygame.image.load(f"{SHOT_DIR}/b2_operation_official.png").get_size() == SCREEN_SIZE


def test_programmatic_operation_fallback() -> None:
    """无官方布局 → 程序化面板回退（键盘/列表命中同官方语义）。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    select = OperationSelectState(("第三条线", "第四条线"))
    origin = draw_operation_select(screen, select, None, OFFSET)
    select.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN), origin, 36)
    assert select.selected == 1
    confirm = select.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN), origin, 36)
    assert confirm == 1
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, f"{SHOT_DIR}/b2_operation_fallback.png")
    assert pygame.image.load(f"{SHOT_DIR}/b2_operation_fallback.png").get_size() == SCREEN_SIZE
