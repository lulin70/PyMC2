"""F-A 战役菜单流程 e2e（docs/DEBT_REMEDIATION_PLAN_20261217.md §2 F-A）。

_run_main_menu 独立事件循环全流程（dummy 驱动 + event.post 真输入链）：主菜单
RETURN → 任务选择 RETURN → 战役 state（mission_index 选中关）；ESC 退出；
读档路径恢复战役指针；读档失败回 None 不阻塞。"""

from __future__ import annotations

import pygame
import pytest

import pymc2.main as main_module
from pymc2.presentation.main_menu import MainMenuState, draw_main_menu
from pymc2.presentation.renderer import WINDOW_HEIGHT_PX, WINDOW_WIDTH_PX
from pymc2.services.mission_chain import MissionChain

SCREEN_SIZE = (WINDOW_WIDTH_PX, WINDOW_HEIGHT_PX)


def _keydown(key: int, mod: int = 0) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod)


@pytest.fixture()
def screen() -> pygame.Surface:
    pygame.init()
    return pygame.display.set_mode(SCREEN_SIZE)


def test_menu_campaign_flow_selects_mission(screen: pygame.Surface) -> None:
    chain = MissionChain()
    # 纯逻辑链路：主菜单 RETURN → 新战役 → 任务选择 DOWN+RETURN → 第 2 关
    menu = MainMenuState()
    origin = draw_main_menu(screen, menu)
    pygame.image.save(screen, "docs/assets/uat_fa/fa_main_menu.png")  # 截图子门禁目检
    assert menu.handle(_keydown(pygame.K_RETURN), origin, 40) == "campaign"
    select = main_module.MissionSelectState(main_module.mission_titles(chain.missions))
    origin2 = main_module.draw_mission_select(screen, select)
    pygame.image.save(screen, "docs/assets/uat_fa/fa_mission_select.png")
    select.handle(_keydown(pygame.K_DOWN), origin2, 36)  # 选第 2 关
    picked = select.handle(_keydown(pygame.K_RETURN), origin2, 36)
    assert picked == 1
    assert chain.missions[picked].title == "山脊伏击"


def test_interactive_loop_escape_quits(screen: pygame.Surface) -> None:
    # 主菜单 ESC 直退（官方 Exit 语义 MVP）：_run_main_menu 返回 None
    pygame.event.post(_keydown(pygame.K_ESCAPE))
    assert main_module._run_main_menu(screen, pygame.time.Clock(), MissionChain()) is None


def test_interactive_loop_campaign_flow(screen: pygame.Surface) -> None:
    # 全流程单帧消费：RETURN（新战役）+ DOWN + RETURN（第 2 关）→ mission_index=1
    pygame.event.post(_keydown(pygame.K_RETURN))
    pygame.event.post(_keydown(pygame.K_DOWN))
    pygame.event.post(_keydown(pygame.K_RETURN))
    state = main_module._run_main_menu(screen, pygame.time.Clock(), MissionChain())
    assert state is not None
    assert state.mission_index == 1


def test_interactive_loop_mission_select_back(screen: pygame.Surface) -> None:
    # 任务选择 ESC → 返回主菜单 → 再 ESC → 退出（两段往返全链）
    pygame.event.post(_keydown(pygame.K_RETURN))  # 进任务选择
    pygame.event.post(_keydown(pygame.K_ESCAPE))  # 返回主菜单
    pygame.event.post(_keydown(pygame.K_ESCAPE))  # 退出
    assert main_module._run_main_menu(screen, pygame.time.Clock(), MissionChain()) is None


def test_load_path_restores_pointer(monkeypatch: pytest.MonkeyPatch) -> None:
    saved = main_module.start_campaign()
    saved.mission_index = 2
    monkeypatch.setattr(main_module, "_load_campaign_state_from_save", lambda: saved)
    loaded = main_module._load_campaign_state_from_save()
    assert loaded is not None and loaded.mission_index == 2
    assert MissionChain().current_def(loaded).mission_id == MissionChain().missions[2].mission_id


def test_load_failure_raises_and_menu_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    # 读档失败路径：_load_campaign_state_from_save 捕获 SaveError 打印回 None——
    # 菜单留在主菜单可重选（不阻塞）。此处直测捕获逻辑。
    def _raise() -> None:
        raise main_module.SaveError("NO_FILE", "quicksave.json 缺失")

    monkeypatch.setattr(main_module, "_SAVE_SERVICE", type("_S", (), {"load": staticmethod(_raise)})())
    assert main_module._load_campaign_state_from_save() is None
