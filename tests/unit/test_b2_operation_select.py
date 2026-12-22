"""B2 Operation 选择屏 + 分支逻辑单元测试。

官方直源对齐：LogisticsMissionInfo.cpp:785-868 setMissionComplete（进组/解锁/
续关三分支矩阵）+ MissionSelectionScreen.cpp:236-310（按钮语义）；无资产回退
（demo 单指针逐字节）与旧档兼容（缺键缺省）。
"""

from __future__ import annotations

import pygame
import pytest

from pymc2.domain.entities.mech import Faction, Mech, MechLocation, Weapon
from pymc2.infrastructure.campaign_fit import (
    CampaignDef,
    GroupDef,
    MissionDef,
    advance_after_complete,
    available_missions,
    completed_in_group,
    hidden_unlocked,
)
from pymc2.presentation.operation_select import OPERATION_BACK, OperationSelectState
from pymc2.services.battle_service import BattleService
from pymc2.services.campaign_state import CampaignState
from pymc2.services.mission_chain import MISSION_CHAIN, MissionChain


def _mission(name: str, *, mandatory: bool = True, hidden: bool = False, video: str = "") -> MissionDef:
    return MissionDef(
        file_name=name,
        mandatory=mandatory,
        purchase_file="purchase_All",
        hidden=hidden,
        video_override=video,
        play_logistics=True,
        play_salvage=True,
        play_pilot_promotion=True,
        play_purchasing=True,
        play_selection=False,
    )


def _group(*missions: MissionDef, number_to_complete: int = 1) -> GroupDef:
    return GroupDef(
        number_to_complete=number_to_complete,
        mission_count=len(missions),
        operation_file="MCL_CM_op1_1",
        video="grp.tga",
        tune=0,
        pre_video="",
        abl_script="NONE",
        missions=list(missions),
    )


def _tree(*groups: GroupDef) -> CampaignDef:
    return CampaignDef(name_id=0, cbills=0, final_video="end.tga", groups=list(groups))


def _battle(victory: bool) -> BattleService:
    battle = BattleService()
    battle.add_mech(Mech("p1", Faction.PLAYER, 100.0, 100.0, weapon=Weapon("mlaser", 10, 300.0, 2.0)))
    enemy = Mech("ex-01", Faction.ENEMY, 300.0, 100.0, weapon=Weapon("mlaser", 10, 300.0, 2.0))
    if victory:
        enemy.chassis.apply_damage(MechLocation.CT, 100.0)  # CT 摧毁 → alive False（官方摧毁规则派生）
    battle.add_mech(enemy)
    return battle


class TestAdvanceAfterComplete:
    def test_single_mission_group_advances_stage(self) -> None:
        tree = _tree(_group(_mission("m1")), _group(_mission("m2")))
        verdict = advance_after_complete(tree, 0, ["m1"])
        assert (verdict.group_index, verdict.mission_index, verdict.unlocked_hidden) == (1, 0, False)
        assert verdict.video_override is None

    def test_number_reached_mandatory_left_unlocks_hidden(self) -> None:
        """官方 :840-855 解锁分支：达标但 Mandatory 未全完 → 全组 hidden=0 +
        Hidden 视频覆盖组视频 + 续 nextAvailableMission。"""
        tree = _tree(
            _group(
                _mission("m1", mandatory=False),
                _mission("m2", mandatory=True),
                _mission("m3", mandatory=True, hidden=True, video="m3v.tga"),
                number_to_complete=1,
            )
        )
        verdict = advance_after_complete(tree, 0, ["m1"])
        assert verdict.group_index == 0
        assert verdict.mission_index == 1  # 首个未完成（官方 nextAvailableMission 不感知 Hidden）
        assert verdict.unlocked_hidden is True
        assert verdict.video_override == "m3v.tga"

    def test_number_reached_all_optional_left_advances(self) -> None:
        """达标且未完成任务全非 Mandatory → 进组（官方 :836-839）。"""
        tree = _tree(
            _group(_mission("m1", mandatory=False), _mission("m2", mandatory=False), number_to_complete=1),
            _group(_mission("m3")),
        )
        verdict = advance_after_complete(tree, 0, ["m1"])
        assert (verdict.group_index, verdict.mission_index, verdict.unlocked_hidden) == (1, 0, False)

    def test_number_not_reached_stays_in_group(self) -> None:
        tree = _tree(_group(_mission("m1"), _mission("m2"), number_to_complete=2))
        verdict = advance_after_complete(tree, 0, ["m1"])
        assert (verdict.group_index, verdict.mission_index, verdict.unlocked_hidden) == (0, 1, False)

    def test_final_group_boundary_early_return(self) -> None:
        """官方 :786-789：currentStage >= groupCount 早退（指针不变）。"""
        tree = _tree(_group(_mission("m1")))
        verdict = advance_after_complete(tree, 1, ["m1"])
        assert (verdict.group_index, verdict.mission_index, verdict.unlocked_hidden) == (1, 0, False)


class TestAvailableMissions:
    def test_completed_excluded_and_hidden_gated(self) -> None:
        group = _group(_mission("m1"), _mission("m2", hidden=True), _mission("m3"), number_to_complete=2)
        assert [m.file_name for _i, m in available_missions(group, ["m1"])] == ["m3"]  # Hidden 未解锁不可选
        assert hidden_unlocked(group, ["m1"]) is False  # 完成数 1 < NumberToComplete 2

    def test_hidden_unlocked_after_threshold(self) -> None:
        group = _group(_mission("m1"), _mission("m2", hidden=True), number_to_complete=1)
        assert hidden_unlocked(group, ["m1"]) is True
        assert [m.file_name for _i, m in available_missions(group, ["m1"])] == ["m2"]

    def test_completed_in_group_counts(self) -> None:
        group = _group(_mission("m1"), _mission("m2"))
        assert completed_in_group(group, ["m1"]) == 1
        assert completed_in_group(group, ["m1", "m2"]) == 2


class TestCampaignStateSerialization:
    def test_roundtrip_with_group_fields(self) -> None:
        state = CampaignState(campaign_id="c", mission_index=2, group_index=5, completed_missions=["mc2_01", "mc2_02"])
        restored = CampaignState.from_dict(state.to_dict())
        assert restored.group_index == 5
        assert restored.completed_missions == ["mc2_01", "mc2_02"]

    def test_old_save_defaults(self) -> None:
        """旧档缺键 → group_index 0 / completed 空表（零迁移）。"""
        restored = CampaignState.from_dict(
            {"campaign_id": "c", "mission_index": 1, "requisition_points": 10, "roster": []}
        )
        assert restored.group_index == 0
        assert restored.completed_missions == []


class TestMissionChainTreeMode:
    def test_demo_path_byte_identical(self) -> None:
        """tree=None → demo 单指针语义不变（逐字节回退红线）。"""
        chain = MissionChain()
        state = CampaignState(campaign_id="demo")
        assert chain.tree is None
        assert chain.current_def(state) is MISSION_CHAIN[0]
        chain.complete_mission(state, _battle(victory=True))
        assert state.mission_index == 1
        assert state.completed_missions == []

    def test_tree_current_def_procedural_mapping(self) -> None:
        tree = _tree(_group(_mission("mc2_01")), _group(_mission("mc2_02"), _mission("mc2_03", hidden=True)))
        chain = MissionChain(tree=tree, titles={"mc2_01": "首战"})
        state = CampaignState(campaign_id="official", group_index=1)
        state.mission_index = 0
        mission = chain.current_def(state)
        assert mission.mission_id == "mc2_02"
        assert mission.title == "mc2_02"  # titles 缺键 → FileName 回退
        assert chain.has_next(state) is True
        assert len(chain.available(state)) == 1  # Hidden 未解锁不可选

    def test_tree_completion_advances_group(self) -> None:
        tree = _tree(_group(_mission("mc2_01")), _group(_mission("mc2_02"), _mission("mc2_03")))
        chain = MissionChain(tree=tree)
        state = CampaignState(campaign_id="official", requisition_points=0)
        state.mission_index = 0
        result = chain.complete_mission(state, _battle(victory=True))
        assert result.victory is True
        assert state.completed_missions == ["mc2_01"]
        assert state.group_index == 1
        assert state.mission_index == 0

    def test_tree_defeat_keeps_pointer(self) -> None:
        tree = _tree(_group(_mission("mc2_01"), _mission("mc2_02")))
        chain = MissionChain(tree=tree)
        state = CampaignState(campaign_id="official", group_index=0)
        result = chain.complete_mission(state, _battle(victory=False))
        assert result.victory is False
        assert state.completed_missions == []
        assert state.group_index == 0

    def test_tree_choice_group_multi_available(self) -> None:
        """CHOICE 组（真资产形态）：单线完成后组内余线全可选。"""
        tree = _tree(
            _group(_mission("m1")),
            _group(_mission("m2"), _mission("m3"), _mission("m4"), number_to_complete=1),
        )
        chain = MissionChain(tree=tree)
        state = CampaignState(campaign_id="official", group_index=1, completed_missions=["m2"])
        state.mission_index = 1
        available = chain.available(state)
        assert [m.mission_id for _idx, m in available] == ["m3", "m4"]


class TestOperationSelectState:
    def setup_method(self) -> None:
        pygame.init()
        pygame.display.set_mode((100, 100))

    def test_keyboard_navigation_and_confirm(self) -> None:
        select = OperationSelectState(("m3", "m4"), selected=0)
        select.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN), (0, 0), 36)
        assert select.selected == 1
        assert select.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN), (0, 0), 36) == 1
        assert select.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE), (0, 0), 36) == OPERATION_BACK

    def test_keyboard_wrap(self) -> None:
        select = OperationSelectState(("m3", "m4"))
        select.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_UP), (0, 0), 36)
        assert select.selected == 1

    def test_row_click_hit(self) -> None:
        select = OperationSelectState(("m3", "m4"))
        click = pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(10, 36 + 10), button=1)
        assert select.handle(click, (0, 0), 36, 480) == 1

    def test_official_button_rect_takes_priority(self) -> None:
        """官方模式：_button_rects 登记区命中优先于列表行命中（MSG_FIRST_MISSION+i）。"""
        select = OperationSelectState(("m3", "m4"))
        select._button_rects = [pygame.Rect(200, 200, 80, 30)]
        click = pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(210, 210), button=1)
        assert select.handle(click, (0, 0), 36, 480) == 0


_real_pack: object | None = None


def _load_real_pack() -> object | None:
    global _real_pack
    if _real_pack is None:
        from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root

        root = default_pack_root()
        _real_pack = MC2AssetPack.load(root) if root is not None else None
    return _real_pack


@pytest.mark.skipif(_load_real_pack() is None, reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）")
class TestRealAssetOperation:
    def test_operation_layout_case_insensitive_lookup(self) -> None:
        """campaign.fit 组 OperationFile 值（MCL_CM_op1_1）与磁盘大小写不一致 →
        索引化解析双端一致（CI Linux 严格口径）。"""
        pack = _load_real_pack()
        layout = pack.operation_layout("MCL_CM_op1_1")  # type: ignore[attr-defined]
        assert layout is not None

    def test_mission_display_name(self) -> None:
        pack = _load_real_pack()
        name = pack.mission_display_name("mc2_01")  # type: ignore[attr-defined]
        assert isinstance(name, str) and name

    def test_official_tree_choice_groups_available(self) -> None:
        """真资产四分支组（CHOICE_1..4 = groups[5,7,8,10]）：组内多线可选，初始
        Hidden 线不可选（组 5 实证：4 任务 / NumberToComplete=2 / 1 条 Hidden）。"""
        pack = _load_real_pack()
        tree = pack.campaign_tree  # type: ignore[attr-defined]
        assert tree is not None
        group = tree.groups[5]
        assert len(group.missions) == 4
        available = available_missions(group, [])
        assert len(available) == 3
        assert all(not mission.hidden for _idx, mission in available)
