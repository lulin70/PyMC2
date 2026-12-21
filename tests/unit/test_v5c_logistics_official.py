"""V5c 任务选择/机库/购买/驾驶员官方位图化单测（合成布局，CI 无资产可跑）。

直源依据（MissionBegin.cpp:246/276/324/302）：MCL_CM_Layout.fit（CMStatic0..36
战役地图 + CMRect3=(439,92) 255×255 任务列表区——CMRect 用 left/right/top/bottom
键）、MCL_MB_Layout.fit / mcl_m$.fit / MCL_PR_Layout.fit（三屏 BACK/PLAY 标准角
(5,536)/(666,536) 128×59）。整备壳状态机 RefitShellState 事件序列直测。"""

from __future__ import annotations

from collections.abc import Iterator

import pygame
import pytest

from pymc2.infrastructure.mc2_assets import (
    ButtonLayout,
    MC2AssetPack,
    PanelPiece,
    default_pack_root,
)
from pymc2.presentation.logistics_shell import (
    BACK_DEST,
    BUY_ROW_DEST,
    PLAY_DEST,
    RefitShellState,
    corner_rects,
)
from pymc2.presentation.main_menu import (
    OFFICIAL_MISSION_LIST_RECT,
    MissionSelectState,
    draw_mission_select,
    mission_list_step,
)
from pymc2.services.campaign_state import CampaignState
from pymc2.services.refit_service import HIRE_COST_RP, RefitService

WINDOW = (1280, 720)
OFFSET = (240, 60)  # 官方 800×600 画布 → 窗口居中
_REAL_ROOT = default_pack_root()


@pytest.fixture(scope="module", autouse=True)
def _pygame_font() -> Iterator[None]:
    pygame.font.init()
    try:
        yield
    finally:
        pygame.font.quit()


def _solid(width: int, height: int, color: tuple[int, int, int]) -> pygame.Surface:
    surface = pygame.Surface((width, height), pygame.SRCALPHA)
    surface.fill(color)
    return surface


def _std_layout(back_color: tuple[int, int, int], play_color: tuple[int, int, int]) -> ButtonLayout:
    """合成标准后勤屏布局：背景铺底 + BACK/PLAY 标准角（dest 直源）。"""
    return ButtonLayout(
        pieces=(
            PanelPiece(name="Static0", dest=(0, 0), surface=_solid(800, 600, (30, 34, 40))),
            PanelPiece(name="Button0", dest=BACK_DEST, surface=_solid(128, 59, back_color)),
            PanelPiece(name="Button1", dest=PLAY_DEST, surface=_solid(128, 59, play_color)),
        ),
        canvas_origin=(0, 0),
        canvas_size=(800, 600),
        rp_text_pos=None,
        help_text_pos=None,
        dropteam_origin=None,
        dropteam_stride=160,
        compalette_top_pos=None,
    )


class TestMissionSelectOfficial:
    def test_official_list_origin_and_hit(self) -> None:
        """官方任务列表：origin = CMRect3 + offset；行命中走官方区宽 255。"""
        layout = ButtonLayout(
            pieces=(PanelPiece(name="CMStatic0", dest=(0, 0), surface=_solid(800, 600, (28, 32, 40))),),
            canvas_origin=(0, 0),
            canvas_size=(800, 600),
            rp_text_pos=None,
            help_text_pos=None,
            dropteam_origin=None,
            dropteam_stride=160,
            compalette_top_pos=None,
        )
        select = MissionSelectState(("1. 第一关", "2. 第二关"))
        surface = pygame.Surface(WINDOW)
        origin = draw_mission_select(surface, select, layout, OFFSET)
        assert origin == (OFFICIAL_MISSION_LIST_RECT.x + OFFSET[0], OFFICIAL_MISSION_LIST_RECT.y + OFFSET[1])
        assert surface.get_at((OFFSET[0] + 400, OFFSET[1] + 300))[:3] == (28, 32, 40)  # 底图铺底
        step = mission_list_step(2)
        row2 = (origin[0] + 100, origin[1] + step + 10)
        assert (
            select.handle(
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=row2, button=1),
                origin,
                step,
                OFFICIAL_MISSION_LIST_RECT.w,
            )
            == 1
        )
        # 区外点击不命中（程序化 480 宽 vs 官方 255 宽口径隔离）
        outside = (origin[0] + 400, origin[1] + 10)
        assert (
            select.handle(
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=outside, button=1),
                origin,
                step,
                OFFICIAL_MISSION_LIST_RECT.w,
            )
            is None
        )

    def test_no_layout_fallback_unchanged(self) -> None:
        """无布局 → 程序化任务列表面板逐字节不变（存量口径）。"""
        select = MissionSelectState(("1. 第一关",))
        surface = pygame.Surface(WINDOW)
        surface.fill((8, 10, 14))
        draw_mission_select(surface, select)
        assert surface.get_at((640, 300))[:3] == (16, 24, 32)  # _PANEL_COLOR 程序化面板


class TestRefitShell:
    def _state(self, rp: int = 100) -> CampaignState:
        return CampaignState(campaign_id="test", mission_index=0, requisition_points=rp)

    def test_corner_rects(self) -> None:
        """官方角按钮 = BACK (5,536)+off / PLAY (666,536)+off（三屏同几何）。"""
        rects = corner_rects(_std_layout((70, 76, 88), (40, 90, 180)), OFFSET)
        assert rects["back"].topleft == (5 + OFFSET[0], 536 + OFFSET[1]) and rects["back"].size == (128, 59)
        assert rects["play"].topleft == (666 + OFFSET[0], 536 + OFFSET[1])

    def test_keyboard_journey_advance_and_done(self) -> None:
        """键盘旅程：机库 ENTER → 购买 ENTER（RP 不足则推进）→ 驾驶员 ENTER → done。"""
        shell = RefitShellState()
        state = self._state(rp=0)  # RP 不足 → ENTER 普通推进
        refit = RefitService()
        rects = corner_rects(_std_layout((70, 76, 88), (40, 90, 180)), OFFSET)
        enter = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)
        assert shell.handle_refit_event(state, refit, enter, rects) == "" and shell.stage == 1
        assert shell.handle_refit_event(state, refit, enter, rects) == "" and shell.stage == 2
        assert shell.handle_refit_event(state, refit, enter, rects) == "done"

    def test_purchase_hire_via_enter_and_row_click(self) -> None:
        """购买交互：ENTER 购入一台（不推进）；购入行点击同效；RP 扣减hire 复用。"""
        shell = RefitShellState()
        state = self._state(rp=100)
        refit = RefitService()
        rects = corner_rects(_std_layout((70, 76, 88), (40, 90, 180)), OFFSET)
        shell.handle_refit_event(
            state, refit, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN), rects
        )  # 机库 → 购买
        before = state.requisition_points
        assert (
            shell.handle_refit_event(state, refit, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN), rects)
            == "hire"
        )
        assert state.requisition_points == before - HIRE_COST_RP and shell.stage == 1 and len(shell.hired) == 1
        buy_click = pygame.event.Event(
            pygame.MOUSEBUTTONDOWN, pos=(BUY_ROW_DEST[0] + OFFSET[0] + 100, BUY_ROW_DEST[1] + OFFSET[1] + 8), button=1
        )
        assert shell.handle_refit_event(state, refit, buy_click, rects) == "hire" and len(shell.hired) == 2

    def test_back_skip_terminates(self) -> None:
        """BACK/ESC = 快进结束整备（skip 哨兵——战役循环进下一任务）。"""
        shell = RefitShellState()
        state = self._state()
        rects = corner_rects(_std_layout((70, 76, 88), (40, 90, 180)), OFFSET)
        back_click = pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=rects["back"].center, button=1)
        assert shell.handle_refit_event(state, RefitService(), back_click, rects) == "skip"
        assert (
            shell.handle_refit_event(
                state, RefitService(), pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE), rects
            )
            == "skip"
        )

    def test_quit_sentinel(self) -> None:
        """QUIT 事件 → 'quit'（战役循环收口退出）。"""
        assert (
            RefitShellState().handle_refit_event(self._state(), RefitService(), pygame.event.Event(pygame.QUIT), {})
            == "quit"
        )


@pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")
class TestRealAssetLayouts:
    def test_real_four_layouts(self) -> None:
        """真库口径：四 layout 解析（CM 无按钮段/三屏 BACK-PLAY 标准角直源）。"""
        pack = MC2AssetPack.load(_REAL_ROOT)
        cm = pack.mission_select_layout
        assert cm is not None and cm.canvas_size == (800, 600)
        assert all(not piece.name.startswith("Button") for piece in cm.pieces)  # CM 无按钮段
        for layout in (pack.mech_bay_layout, pack.pilot_ready_layout, pack.purchase_layout):
            assert layout is not None and layout.canvas_size == (800, 600)
            rects = corner_rects(layout, OFFSET)
            assert rects["back"].topleft == (5 + OFFSET[0], 536 + OFFSET[1])
            assert rects["play"].topleft == (666 + OFFSET[0], 536 + OFFSET[1])
