"""D1 全流程模拟真实用户 e2e（GAP_CLOSURE_PLAN §2 阶段 D 终审，用户规则 3
发布前口径）：真实战役树三线打通（选线 → 起跑 → 全敌歼灭 → 结算推进官方矩阵）
+ 全屏位图走查（真资产九屏截图 uat_d1 目检）+ 性能基准取证（run_frame 满载
战局帧耗时——仅取证不优化，§5 裁决留痕）。无真实 MC2 资产环境 skipif
（CI 跳过；本地全量取证）。"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

import pymc2.main as main_module
from pymc2.domain.entities.mech import Faction, Mech, MechLocation, Weapon
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root
from pymc2.infrastructure.mission_pak import MissionTerrain, TerrainGrid
from pymc2.presentation.load_screen import IntroScreenState, LoadScreenState, draw_intro_screen, draw_load_screen
from pymc2.presentation.main_menu import MainMenuState, MissionSelectState, draw_main_menu, draw_mission_select
from pymc2.presentation.mechlopedia import MechlopediaState, draw_mechlopedia
from pymc2.presentation.operation_select import OperationSelectState, draw_operation_select
from pymc2.presentation.options_menu import OptionsMenuState, draw_options_menu
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.presentation.salvage_screen import SalvageItem, SalvageMechState, draw_salvage_screen
from pymc2.services.battle_service import BattleService
from pymc2.services.campaign_state import CampaignState
from pymc2.services.mission_chain import MissionChain

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)
SHOT_DIR = "docs/assets/uat_d1"
GROUP_INDEX = 5  # CHOICE_1：4 任务 / NumberToComplete=2 / 1 初始 Hidden（B2 直源）
_REAL_ROOT = default_pack_root()

pytestmark = pytest.mark.skipif(_REAL_ROOT is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")


@pytest.fixture()
def screen() -> Iterator[pygame.Surface]:
    pygame.init()
    pygame.display.set_caption("PyMC2 D1 UAT")
    try:
        yield pygame.display.set_mode(SCREEN_SIZE)
    finally:
        pygame.quit()


def _pack() -> MC2AssetPack:
    assert _REAL_ROOT is not None
    return MC2AssetPack.load(_REAL_ROOT)


def _victory_battle() -> BattleService:
    """胜利战局（test_b2 同款直源语义）：敌机 CT 摧毁 → alive False → is_victory。"""
    battle = BattleService()
    battle.add_mech(Mech("px-01", Faction.PLAYER, 100.0, 100.0, weapon=Weapon("mlaser", 10, 300.0, 2.0)))
    enemy = Mech("ex-01", Faction.ENEMY, 300.0, 100.0, weapon=Weapon("mlaser", 10, 300.0, 2.0))
    enemy.chassis.apply_damage(MechLocation.CT, 100.0)  # CT 摧毁（官方摧毁规则派生）
    battle.add_mech(enemy)
    return battle


def _kill_all_enemies(battle: BattleService) -> None:
    """全敌歼灭（官方 is_victory 敌全灭语义——模拟真实用户打赢一局）。"""
    for mech in list(battle.mechs.values()):
        if mech.faction is Faction.ENEMY and mech.alive:
            mech.chassis.apply_damage(MechLocation.CT, 10**6)  # CT 摧毁


class TestThreeLineCampaignJourney:
    """战役三线打通（模拟真实用户全流程：链级贯通选线/起跑/作战/结算/推进）。"""

    def test_group5_three_lines_complete_and_advance(self) -> None:
        pack = _pack()
        tree = pack.campaign_tree
        assert tree is not None
        state = CampaignState(campaign_id="d1_journey", group_index=GROUP_INDEX)
        titles = {m.file_name: pack.mission_display_name(m.file_name) for g in tree.groups for m in g.missions}
        chain = MissionChain(tree=tree, titles=titles)

        available = chain.available(state)
        assert len(available) == 3  # 4 线 − 1 初始 Hidden（官方 getCurrentMissions 语义）
        visible_ids = {m.mission_id for _i, m in available}

        completed_lines: list[str] = []
        hidden_unlocked_at: int | None = None
        for step in range(4):  # 三可见线 + 解锁的 Hidden mandatory 线（官方矩阵全旅程）
            if state.group_index != GROUP_INDEX:
                break  # 全组完成进组（setMissionComplete 直源）——提前收口即官方语义
            options = chain.available(state)
            assert options, "可选线耗尽但组指针未推进（官方矩阵异常）"
            state.mission_index = options[0][0]  # 选线（MSG_FIRST_MISSION+i 首条未完成）
            mission_id = chain.current_def(state).mission_id
            battle = chain.start_mission(state)  # 真实起跑（名册 + 敌编制程序化构建）
            assert chain.is_victory(battle) is False  # 起跑时敌未灭（战斗真实态）
            _kill_all_enemies(battle)
            result = chain.complete_mission(state, battle)
            assert result.victory is True
            assert result.mission_id == mission_id
            completed_lines.append(mission_id)
            # 达标（NumberToComplete=2）即解锁 Hidden（官方 :840-855 分支）
            if hidden_unlocked_at is None and any(m.mission_id not in visible_ids for _i, m in chain.available(state)):
                hidden_unlocked_at = step + 1

        assert len(completed_lines) == 4  # 三可见线 + 解锁的 Hidden mandatory 线全打通
        assert visible_ids <= set(completed_lines)
        assert state.completed_missions == completed_lines
        assert hidden_unlocked_at == 2  # 第 2 线结算达标 → Hidden 解锁（NumberToComplete=2 直源）
        assert state.group_index == GROUP_INDEX + 1  # Hidden mandatory 线补完 → 进组
        assert chain.has_next(state)  # 后续战役组可续（13 组战役树）


class TestOfficialScreensWalkthrough:
    """全屏位图走查（真资产九屏：官方布局在场 → 位图路径逐屏截图目检）。"""

    def test_nine_screens_official_bitmaps(self, screen: pygame.Surface) -> None:
        pack = _pack()
        tree = pack.campaign_tree
        assert tree is not None
        Path(SHOT_DIR).mkdir(parents=True, exist_ok=True)
        captured: list[str] = []

        def snap(name: str) -> None:
            pygame.image.save(screen, f"{SHOT_DIR}/{name}.png")
            assert pygame.image.load(f"{SHOT_DIR}/{name}.png").get_size() == SCREEN_SIZE
            captured.append(name)

        # 1 主菜单（mcl_mm.fit）
        menu = MainMenuState()
        draw_main_menu(screen, menu, pack.main_menu_layout)
        snap("d1_main_menu")
        # 2 任务选择（MCL_CM_Layout.fit）
        select = MissionSelectState(("渡河突破口", "荒漠遭遇战", "城市巷战"))
        draw_mission_select(screen, select, pack.mission_select_layout)
        snap("d1_mission_select")
        # 3 作战线选择（组 5 OperationFile.fit 覆盖层）
        group = tree.groups[GROUP_INDEX]
        op_layout = pack.operation_layout(group.operation_file)
        assert op_layout is not None
        op_select = OperationSelectState(tuple(m.title for _i, m in chain_available(pack, GROUP_INDEX)))
        draw_operation_select(screen, op_select, op_layout, (0, 0), pack.mission_select_layout)
        snap("d1_operation_select")
        # 4 选项屏（mcl_options.fit）
        draw_options_menu(screen, OptionsMenuState(0.7, 0.4), pack.options_layout)
        snap("d1_options")
        # 5 机体百科（mcl_en.fit）
        roster = [Mech("px-01", Faction.PLAYER, 0.0, 0.0), Mech("px-02", Faction.PLAYER, 0.0, 0.0)]
        draw_mechlopedia(screen, MechlopediaState(roster), pack.mechlopedia_layout, pack.mechlopedia_list_rect)
        snap("d1_mechlopedia")
        # 6 载入屏（mcl_loadingscreen.fit + 官方字体 C5）
        load_state = LoadScreenState("m1 渡河突破口")
        load_state.update(0.5)
        draw_load_screen(
            screen, load_state, pack.loading_screen_layout, pack.loading_bar, official_font=pack.official_font(17)
        )
        snap("d1_load_screen")
        # 7 开场 splash（splashscreenintro.fit）
        intro_state = IntroScreenState()
        intro_state.skip()
        draw_intro_screen(screen, intro_state, pack.splash_logo)
        snap("d1_intro")
        # 8 打捞屏（MCUI_MR_Layout.fit）
        salvage_state = SalvageMechState(
            items=[SalvageItem("ex-01", "残骸甲", 29), SalvageItem("ex-02", "残骸乙", 17)],
            cbills=100,
        )
        salvage_state.checked.add("ex-01")
        draw_salvage_screen(screen, salvage_state, pack.salvage_layout)
        snap("d1_salvage")
        # 9 战场 HUD（create_game + run_frame 官方面板）
        battle = _victory_battle()
        battle.add_mech(Mech("ex-02", Faction.ENEMY, 400.0, 200.0, weapon=Weapon("mlaser", 10, 300.0, 2.0)))
        rows = [[2 for _ in range(40)] for _ in range(40)]
        terrain = MissionTerrain(terrain=TerrainGrid(vertices_per_side=41, tiles=rows), objects=())
        game = main_module.create_game(
            screen, service=battle, asset_pack=pack, projection="top", mission_terrain=terrain
        )
        main_module.run_frame(game, 1 / 60)
        snap("d1_battle_hud")

        assert captured == [
            "d1_main_menu",
            "d1_mission_select",
            "d1_operation_select",
            "d1_options",
            "d1_mechlopedia",
            "d1_load_screen",
            "d1_intro",
            "d1_salvage",
            "d1_battle_hud",
        ]


def chain_available(pack: MC2AssetPack, group_index: int) -> list[tuple[int, object]]:
    """组 5 可选线（B2 官方语义直读——OperationSelectState 文案构造用）。"""
    tree = pack.campaign_tree
    assert tree is not None
    state = CampaignState(campaign_id="d1_walk", group_index=group_index)
    chain = MissionChain(tree=tree)
    return list(chain.available(state))


class TestPerfBaseline:
    """性能基准取证（§5：仅取证不优化——帧耗时数据留痕评估报告）。"""

    def test_run_frame_baseline(self, screen: pygame.Surface) -> None:
        pack = _pack()
        battle = _victory_battle()
        for i in range(3):
            battle.add_mech(
                Mech(f"px-{i + 2:02d}", Faction.PLAYER, 200.0 + i * 40, 120.0, weapon=Weapon("ppc", 200, 420.0, 2.0))
            )
            battle.add_mech(
                Mech(f"ex-{i + 2:02d}", Faction.ENEMY, 400.0 + i * 40, 240.0, weapon=Weapon("mlaser", 25, 300.0, 2.0))
            )
        rows = [[2 for _ in range(40)] for _ in range(40)]
        terrain = MissionTerrain(terrain=TerrainGrid(vertices_per_side=41, tiles=rows), objects=())
        game = main_module.create_game(
            screen, service=battle, asset_pack=pack, projection="top", mission_terrain=terrain
        )
        pygame.mouse.set_pos(SCREEN_SIZE[0] // 2, SCREEN_SIZE[1] // 2)

        frames = 120
        started = time.perf_counter()
        for _ in range(frames):
            main_module.run_frame(game, 1 / 60)
        elapsed = time.perf_counter() - started
        avg_ms = elapsed / frames * 1000
        print(f"\n[D1 性能基准] run_frame 均值 {avg_ms:.2f} ms/帧（{frames} 帧 / {elapsed:.2f}s，满载战局）")
        assert avg_ms < 100.0, f"帧耗时异常：{avg_ms:.2f} ms/帧（>100ms CI 护栏）"
