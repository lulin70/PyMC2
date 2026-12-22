"""V5c 任务选择/机库/购买/驾驶员 e2e（docs/VISUAL_INTERACTION_GAP V5 收口余项波）。

真实资产环境（skipif 门控——CI 无资产跳过；本地全量取证）：官方 CM 战役地图
任务列表 + 整备壳三屏（机库/购买/驾驶员）位图底图 + 标准角按钮接管。旅程：
任务选择官方列表点击选中 → 整备壳三屏绘制截图 → 购买交互 RP 扣减 → 快进结束。
截图留痕（docs/assets/uat_v5c/）。"""

from __future__ import annotations

import pathlib

import pygame
import pytest

from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.logistics_shell import RefitShellState, corner_rects
from pymc2.presentation.main_menu import (
    OFFICIAL_MISSION_LIST_RECT,
    MissionSelectState,
    draw_mission_select,
    mission_list_step,
)
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.campaign_state import CampaignState
from pymc2.services.refit_service import RefitService

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_v5c"
OFFSET = (240, 60)
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


def test_official_mission_select_journey() -> None:
    """官方任务选择旅程：CM 战役地图铺底 → 官方列表区命中 → 截图留痕。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    pack = MC2AssetPack.load(_REAL_ROOT)
    layout = pack.mission_select_layout
    assert layout is not None and layout.canvas_size == (800, 600)
    select = MissionSelectState(("1. 第一关", "2. 第二关", "3. 第三关"))
    origin = draw_mission_select(screen, select, layout, OFFSET)
    assert origin == (OFFICIAL_MISSION_LIST_RECT.x + OFFSET[0], OFFICIAL_MISSION_LIST_RECT.y + OFFSET[1])
    step = mission_list_step(3)
    click = pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(origin[0] + 100, origin[1] + step * 2 + 10), button=1)
    assert select.handle(click, origin, step, OFFICIAL_MISSION_LIST_RECT.w) == 2  # 官方区宽命中
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, f"{SHOT_DIR}/v5c_mission_select_official.png")
    assert pygame.image.load(f"{SHOT_DIR}/v5c_mission_select_official.png").get_size() == SCREEN_SIZE


def test_official_refit_shell_journey() -> None:
    """官方整备壳旅程：三屏绘制截图 → 购买交互（RP 扣减 + 名册新增）→ 快进。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    pack = MC2AssetPack.load(_REAL_ROOT)
    bay, purchase, pilot = pack.mech_bay_layout, pack.purchase_layout, pack.pilot_ready_layout
    assert bay is not None and purchase is not None and pilot is not None
    state = CampaignState(campaign_id="uat", mission_index=0, requisition_points=100)
    refit = RefitService()
    shell = RefitShellState()
    rects_by_stage = [corner_rects(bay, OFFSET), corner_rects(purchase, OFFSET), corner_rects(pilot, OFFSET)]
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)

    # 机库屏绘制（名册空态）→ 截图
    from pymc2.presentation.logistics_shell import _draw_backdrop

    _draw_backdrop(screen, bay, OFFSET, "继续", "MECH BAY — 机库", "单位 / 装甲 / 修理", [], "RP 100")
    pygame.image.save(screen, f"{SHOT_DIR}/v5c_mech_bay_official.png")

    # 机库 → 购买：ENTER 推进；购买屏绘制 → 截图；购入交互 ×2（RP 100 → 20）
    shell.handle_refit_event(state, refit, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN), rects_by_stage[0])
    assert shell.stage == 1
    _draw_backdrop(
        screen,
        purchase,
        OFFSET,
        "下一步",
        "PURCHASE — 购买",
        "可用行动",
        ["购入新机甲  -40 C-Bills（点击/ENTER）"],
        "RP 100",
        accent_row=0,
    )
    pygame.image.save(screen, f"{SHOT_DIR}/v5c_purchase_official.png")
    for _ in range(2):
        action = shell.handle_refit_event(
            state, refit, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN), rects_by_stage[1]
        )
        assert action == "hire"
    assert state.requisition_points == 100 - 40 * 2 and len(shell.hired) == 2 and len(state.roster) == 2

    # 购买 → 驾驶员：RP 不足 ENTER 推进；绘制 → 截图；PLAY 角收口
    # （B5 语义：驾驶员阶段 ENTER/点击 = 行交互指派·撤编，推进走 PLAY 角）
    shell.handle_refit_event(state, refit, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN), rects_by_stage[1])
    assert shell.stage == 2
    _draw_backdrop(
        screen, pilot, OFFSET, "完成", "PILOTS — 驾驶员", "驾驶员 / 军衔 / 击杀 / 指派", [], "ENTER/完成 → 下一任务"
    )
    pygame.image.save(screen, f"{SHOT_DIR}/v5c_pilot_ready_official.png")
    assert (
        shell.handle_refit_event(
            state,
            refit,
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=rects_by_stage[2]["play"].center, button=1),
            rects_by_stage[2],
        )
        == "done"
    )

    # 快进口径：BACK 角点击 → skip（新 shell 直接结束）
    fresh = RefitShellState()
    assert (
        fresh.handle_refit_event(
            state,
            refit,
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=rects_by_stage[0]["back"].center, button=1),
            rects_by_stage[0],
        )
        == "skip"
    )
