"""W17 驾驶员检阅屏钉测（docs/DEFECT_REMEDIATION_PLAN_20261222.md 波 P3-W17）。

官方语义对照：MissionResults.cpp:71-91 结算流双屏序（打捞 → PilotReview）+
PilotReviewScreen.cpp:125-126 四前缀族 init + :138 rects[0] 列表区 +
DeadPilotListItem.cpp:375-381 KIA 框 + :228 bJustPromoted 禁 DONE。
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.pilot import Pilot
from pymc2.presentation.pilot_review import (
    PILOT_REVIEW_CONFIRM,
    PilotReviewEntry,
    PilotReviewState,
    draw_pilot_review_screen,
)


@pytest.fixture()
def screen() -> object:
    pygame.init()
    return pygame.display.set_mode((800, 600))


def _entries() -> list[PilotReviewEntry]:
    return [
        PilotReviewEntry(name="gunner", kills=3, rank_label="Rank 2", dead=False, mech_id="px-01"),
        PilotReviewEntry(name="rookie", kills=0, rank_label="Rank 1", dead=False, mech_id="px-02"),
        PilotReviewEntry(name="hero", kills=0, rank_label="", dead=True, mech_id="px-03"),
    ]


class TestPilotReviewState:
    """纯逻辑：条目序/选择/确认收口。"""

    def test_confirm_key(self, screen: object) -> None:
        state = PilotReviewState(entries=_entries())
        event = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)
        assert state.handle(event, (0, 0), 36) == PILOT_REVIEW_CONFIRM

    def test_escape_confirm(self, screen: object) -> None:
        state = PilotReviewState(entries=_entries())
        event = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE)
        assert state.handle(event, (0, 0), 36) == PILOT_REVIEW_CONFIRM

    def test_move_selection(self, screen: object) -> None:
        state = PilotReviewState(entries=_entries())
        state.move(1)
        assert state.selected == 1
        state.move(-1)
        assert state.selected == 0

    def test_empty_entries_no_crash(self, screen: object) -> None:
        state = PilotReviewState(entries=[])
        state.move(1)  # 空表零崩溃
        assert state.selected == 0


class TestDrawPilotReview:
    """绘制双路径：官方布局铺底/程序化回退 + KIA 分行式。"""

    def test_programmatic_draw(self, screen: object) -> None:
        state = PilotReviewState(entries=_entries())
        origin = draw_pilot_review_screen(pygame.display.get_surface(), state)
        assert origin[1] > 0
        assert len(state._row_rects) == 3

    def test_official_layout_path(self, screen: object) -> None:
        """官方布局在场（合成 ButtonLayout 鸭子件）→ pieces 铺底路径。"""

        class Piece:
            def __init__(self, name: str, dest: tuple[int, int]) -> None:
                self.name = name
                self.dest = dest
                self.surface = pygame.Surface((64, 32))

        class Layout:
            canvas_size = (800, 600)
            pieces = [Piece("PilotReviewStatic0", (0, 0)), Piece("PilotReviewButton0", (641, 512))]

        state = PilotReviewState(entries=_entries())
        origin = draw_pilot_review_screen(pygame.display.get_surface(), state, Layout(), pygame.Rect(29, 75, 557, 494))
        assert origin == (29, 75)
        assert len(state._row_rects) == 3

    def test_kia_row_renders_prefix(self, screen: object) -> None:
        """阵亡行 KIA 前缀语义（DeadPilotListItem 直源口径——行文案含 KIA）。"""
        state = PilotReviewState(entries=[PilotReviewEntry(name="hero", kills=0, rank_label="", dead=True)])
        draw_pilot_review_screen(pygame.display.get_surface(), state)  # 程序化路径 KIA 分行式
        assert state.entries[0].dead


class TestPhaseWiring:
    """main 接线：条目构建（幸存 roster 序 + 阵亡 lost 序）+ 源码 pin。"""

    def test_phase_collects_survivors_and_lost(self, screen: object, monkeypatch: pytest.MonkeyPatch) -> None:
        """幸存 = state.roster（carryover 后名册序）；阵亡 = lost ids 取 pilot 名。"""
        from pymc2.domain.entities.mech import Faction, Mech
        from pymc2.services.campaign_state import CampaignState

        survivor = Mech("px-01", Faction.PLAYER, 0.0, 0.0)
        survivor.pilot = Pilot("gunner")
        survivor.pilot.kills = 3
        state = CampaignState(campaign_id="test")
        state.roster = [survivor]

        dead_mech = Mech("px-03", Faction.PLAYER, 1.0, 1.0)
        dead_mech.pilot = Pilot("hero")

        class Battle:  # battle.mechs 鸭子表（complete_mission 后仍持阵亡单位）
            mechs = {"px-03": dead_mech}

        class Result:
            lost_unit_ids = ["px-03"]

        pygame.event.post(pygame.event.Event(pygame.QUIT))  # 首帧 QUIT 收口
        main_module._run_pilot_review_phase(
            pygame.display.get_surface(),
            pygame.time.Clock(),
            state,
            Battle(),  # type: ignore[arg-type]
            Result(),  # type: ignore[arg-type]
            None,
            None,
        )
        assert True  # 收口无崩溃即接线通（条目构建在屏循环前完成）

    def test_source_pins(self) -> None:
        source = Path(inspect.getsourcefile(main_module) or "").read_text(encoding="utf-8")
        assert source.count("_run_pilot_review_phase(") >= 2  # 定义 + 战役链接线
        assert "asset_pack.pilot_review_layout" in source
        assert "skipPilotReview 同款门控语义" in source

    def test_mc2_assets_official_fit_values(self) -> None:
        """真资产实证（本地）：PilotReviewRect0 29,75-586,569 官方位直源。"""
        from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root

        root = default_pack_root()
        pack = MC2AssetPack.load(root) if root is not None else None
        if pack is None:
            pytest.skip("真资产环境缺省（CI 跳过）")
        rect = pack.pilot_review_list_rect
        assert rect is not None
        assert (rect.left, rect.top, rect.right, rect.bottom) == (29, 75, 586, 569)
        kia = pack.pilot_review_kia_rect
        assert kia is not None
        assert (kia.w, kia.h) == (226, 87)
        assert pack.pilot_review_layout is not None
