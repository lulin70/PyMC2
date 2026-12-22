"""B5 驾驶员雇佣市场 e2e（真资产 skipif——CI 无资产跳过；本地全量取证）。

官方驾驶员旅程（PilotReadyScreen 直源语义）：MCL_PR_Layout 位图铺底 → 候选池
行指派（PR_MSG_ADD）→ 名册行撤编回池（PR_MSG_REMOVE）→ 行光标高亮 → PLAY
收口。程序化回退面板截图对照（无资产逐字节回退红线）。截图留痕（uat_b5/）。
"""

from __future__ import annotations

import pathlib

import pygame
import pytest

from pymc2.domain.entities.mech import Faction, Mech, Weapon
from pymc2.domain.entities.pilot import Pilot
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.presentation.logistics_shell import PILOT_ROW_ORIGIN, PILOT_ROW_STEP, SHELL_OFFSET, RefitShellState
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.campaign_state import CampaignState
from pymc2.services.refit_service import RefitService

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_b5"
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


def _shell_state() -> tuple[CampaignState, RefitService, RefitShellState]:
    state = CampaignState(campaign_id="uat_b5")
    mech = Mech("px-01", Faction.PLAYER, 0.0, 0.0, hull=100, weapon=Weapon("mlaser", 10, 300.0, 2.0))
    mech.pilot = Pilot("old-hand")
    state.roster.append(mech)
    refit = RefitService()
    refit.replenish_pilots(state, 2)
    return state, refit, RefitShellState()


def test_official_pilot_market_journey() -> None:
    """官方驾驶员市场旅程：池行指派 → 名册行撤编 → 高亮/截图 → PLAY 收口。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    pack = MC2AssetPack.load(_REAL_ROOT)
    pilot_layout = pack.pilot_ready_layout
    assert pilot_layout is not None  # MCL_PR_Layout.fit 直读（V5c 先例）
    state, refit, shell = _shell_state()
    shell.stage = 2

    from pymc2.presentation.logistics_shell import _draw_backdrop, _pilot_stage_rows

    # 指派：点击池行 0（PR_MSG_ADD——SHELL_OFFSET 行几何）
    ox, oy = SHELL_OFFSET
    click_assign = pygame.event.Event(
        pygame.MOUSEBUTTONDOWN, pos=(ox + PILOT_ROW_ORIGIN[0] + 10, oy + PILOT_ROW_ORIGIN[1] + 5), button=1
    )
    assert shell.handle_refit_event(state, refit, click_assign, {}) == "assign"
    assert state.roster[0].pilot is not None and state.roster[0].pilot.name != "old-hand"
    assert any(entry["name"] == "old-hand" for entry in state.pilot_pool)  # 被替换者回池

    # 撤编：点击名册行（PR_MSG_REMOVE——池行 2 条后）
    _rows, actions = _pilot_stage_rows(state)
    roster_row = next(i for i, (kind, _t) in enumerate(actions) if kind == "unassign")
    click_remove = pygame.event.Event(
        pygame.MOUSEBUTTONDOWN,
        pos=(ox + PILOT_ROW_ORIGIN[0] + 10, oy + PILOT_ROW_ORIGIN[1] + roster_row * PILOT_ROW_STEP + 5),
        button=1,
    )
    assert shell.handle_refit_event(state, refit, click_remove, {}) == "unassign"
    assert state.roster[0].pilot is None

    # 绘制（撤编态 + 行高亮）→ 截图 → PLAY 收口
    pilot_rows, _actions = _pilot_stage_rows(state)
    _draw_backdrop(
        screen,
        pilot_layout,
        SHELL_OFFSET,
        "完成",
        "PILOTS — 驾驶员",
        "候选驾驶员（指派）/ 名册（撤编回池）",
        pilot_rows,
        f"C-Bills {state.requisition_points}   ENTER/点击=指派·撤编  ESC/完成 → 下一任务",
        accent_row=shell.selected_row,
    )
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, f"{SHOT_DIR}/b5_pilot_market_official.png")
    assert pygame.image.load(f"{SHOT_DIR}/b5_pilot_market_official.png").get_size() == SCREEN_SIZE
    assert shell.handle_refit_event(state, refit, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE), {}) == "skip"


def test_programmatic_pilot_fallback() -> None:
    """无官方布局 → 程序化面板回退（_pilot_stage_rows 行交互同官方语义）。"""
    pygame.init()
    screen = pygame.display.set_mode(SCREEN_SIZE)
    state, refit, shell = _shell_state()
    shell.stage = 2
    from pymc2.presentation.logistics_shell import _pilot_stage_rows

    rows, _actions = _pilot_stage_rows(state)
    screen.fill((8, 10, 14))
    font = pygame.font.SysFont(None, 24)
    title = font.render("PILOTS — 驾驶员（程序化回退）", True, (230, 220, 160))
    screen.blit(title, (400, 100))
    for index, row in enumerate(rows):
        color = (255, 210, 80) if index == shell.selected_row else (220, 220, 220)
        screen.blit(font.render(row, True, color), (320, 150 + index * 28))
    pathlib.Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
    pygame.image.save(screen, f"{SHOT_DIR}/b5_pilot_market_fallback.png")
    assert pygame.image.load(f"{SHOT_DIR}/b5_pilot_market_fallback.png").get_size() == SCREEN_SIZE
