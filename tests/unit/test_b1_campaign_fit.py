"""B1 官方战役树解析器单测（docs/GAP_CLOSURE_PLAN_20261222.md 阶段 B 第 1 波）。

官方语义对照：LogisticsMissionInfo.cpp:77-261 init 缺省链（OperationFile/
PurchaseFile/ABLScript/Play* 开关）+ :263-340 readMissionInfo 任务元数据 +
TextID 缺表回退留痕。真实资产环境取证打印 13 组战役树（CI 跳过；本地全量）。
"""

from __future__ import annotations

import pytest

from pymc2.infrastructure.campaign_fit import (
    DEFAULT_DROP_WEIGHT,
    DEFAULT_OPERATION_FILE,
    DEFAULT_PURCHASE_FILE,
    parse_campaign_fit,
    read_mission_settings,
)
from pymc2.infrastructure.mc2_assets import MC2AssetPack, default_pack_root

_CAMPAIGN_TEXT = """FITini

[Campaign]

l GroupCount = 2
l CBills = 80000
st FinalVideo = "cinema5.bik"
l NameID = 60021

[Group0]

l NumberToComplete = 1
l MissionCount = 1
st OperationFile = "MCL_CM_op1_1"
st Video = "STANDIN"
l Tune = 22

[Group0Mission0]

st FileName = "mc2_01"
b\tMandatory = TRUE
st PurchaseFile = "Purchase01"
b\tPlayLogistics = 0
b\tPlaySalvage = 0

[Group1]

l NumberToComplete = 2
l MissionCount = 3
st Video = "CHOICE_1"
l Tune = 22
st ABLScript = "Tutorial1"

[Group1Mission0]
st FileName = "mc2_06"
b\tMandatory = FALSE

[Group1Mission1]
st FileName = "mc2_09"
b\tMandatory = TRUE
b\tHidden = TRUE
st VideoOverride = "NODE_09.bik"

[Group1Mission2]
st FileName = "mc2_10"

FitEnd
"""

_SETTINGS_TEXT = """FITini

[MissionSettings]

st MissionName = "mc2_01"
b\tMissionNameUseResourceString = TRUE
ul MissionNameResourceStringID = 57001
f TimeLimit = -1.000000
f DropWeightLimit = 190.000000
l ResourcePoints = 22000
l AdditionalCBills = 0
b\tArtilleryPieceEnabledDefault = TRUE
b\tRepairVehicleEnabledDefault = FALSE

FitEnd
"""

_REAL_ROOT = default_pack_root()


class TestParseCampaignFit:
    """campaign.fit → 战役树：缺省链逐项对照 LogisticsMissionInfo.cpp 直源。"""

    def test_campaign_header(self) -> None:
        tree = parse_campaign_fit(_CAMPAIGN_TEXT)
        assert tree is not None
        assert (tree.group_count if hasattr(tree, "group_count") else len(tree.groups)) == 2
        assert tree.cbills == 80000
        assert tree.final_video == "cinema5.bik"
        assert tree.name_id == 60021

    def test_group_defaults(self) -> None:
        """组级缺省链：ABLScript 缺省 NONE、OperationFile 缺省官方值（:142-172）。"""
        tree = parse_campaign_fit(_CAMPAIGN_TEXT)
        assert tree is not None
        group0, group1 = tree.groups
        assert group0.operation_file == "MCL_CM_op1_1"
        assert group0.abl_script == "NONE"  # 官方缺省（:144-146）
        assert group0.pre_video == ""
        assert group0.video == "STANDIN"
        assert group0.number_to_complete == 1
        assert group1.operation_file == DEFAULT_OPERATION_FILE  # 无键 → 官方缺省（:171）
        assert group1.abl_script == "Tutorial1"
        assert group1.video == "CHOICE_1"

    def test_mission_defaults_and_explicit(self) -> None:
        """任务级缺省链：Play 四项 true / PlaySelection false / PurchaseFile
        缺省 purchase_All（:224-250）；显式键覆盖。"""
        tree = parse_campaign_fit(_CAMPAIGN_TEXT)
        assert tree is not None
        first = tree.groups[0].missions[0]
        assert first.file_name == "mc2_01"
        assert first.mandatory is True
        assert first.purchase_file == "Purchase01"
        assert first.play_logistics is False  # 显式 0 覆盖
        assert first.play_salvage is False
        assert first.play_pilot_promotion is True  # 缺省（:240-241）
        assert first.play_purchasing is True  # 缺省（:244-245）
        assert first.play_selection is False  # 缺省（:247-250）

        tree1 = tree.groups[1]
        assert tree1.missions[0].purchase_file == DEFAULT_PURCHASE_FILE  # 缺键 → purchase_All
        assert tree1.missions[0].mandatory is False
        hidden = tree1.missions[1]
        assert hidden.hidden is True
        assert hidden.video_override == "NODE_09.bik"  # 官方 :217-218 任务级视频覆盖
        assert tree1.missions[2].video_override == ""

    def test_missing_sections_skipped(self) -> None:
        """组/任务段缺失与官方一致跳过（:133-137/184-191 Assert 后 continue）。"""
        tree = parse_campaign_fit(_CAMPAIGN_TEXT.replace("[Group1Mission2]", "[GroupX]"))
        assert tree is not None
        assert len(tree.groups) == 2
        assert len(tree.groups[1].missions) == 2

    def test_non_campaign_returns_none(self) -> None:
        assert parse_campaign_fit("FITini\n[Other]\nl X = 1\nFitEnd\n") is None
        assert parse_campaign_fit("") is None


class TestMissionSettings:
    """任务 fit [MissionSettings] 元数据（readMissionInfo :263-340 直源）。"""

    def test_explicit_and_defaults(self) -> None:
        info = read_mission_settings(_SETTINGS_TEXT)
        assert info is not None
        assert info.mission_name == "mc2_01"
        assert info.resource_points == 22000
        assert info.additional_cbills == 0
        assert info.drop_weight == 190.0
        assert info.enable_artillery_piece is True  # 显式覆盖（官方缺省 0）
        assert info.enable_repair_truck is False
        assert info.enable_air_strike is True  # 缺省链（:319-333）
        assert info.enable_mine_layer is True
        assert info.enable_scout_copter is True
        assert info.enable_salvage_craft is True
        assert info.enable_sensor_strike is True

    def test_drop_weight_default_300(self) -> None:
        """DropWeightLimit 缺键 → 官方缺省 300（:312-316）。"""
        text = 'FITini\n[MissionSettings]\nst MissionName = "m"\nFitEnd\n'
        info = read_mission_settings(text)
        assert info is not None
        assert info.drop_weight == DEFAULT_DROP_WEIGHT

    def test_missing_block_and_fallback_name(self) -> None:
        assert read_mission_settings("FITini\n[Other]\nl X = 1\n") is None
        info = read_mission_settings("FITini\n[MissionSettings]\nFitEnd\n", fallback_name="mc2_xx")
        assert info is not None
        assert info.mission_name == "mc2_xx"  # TextID 缺表 → FileName 回退留痕


class TestRealAssetTree:
    """真实资产直读取证（skipif CI）：13 组战役树 + 打印取证。"""

    @pytest.mark.skipif(
        _REAL_ROOT is None or not (_REAL_ROOT / "Data" / "Campaign" / "campaign.fit").is_file(),
        reason="无真实 MC2 资产环境（CI 跳过；本地全量取证）",
    )
    def test_official_campaign_tree(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert _REAL_ROOT is not None
        pack = MC2AssetPack.load(_REAL_ROOT)
        assert pack is not None
        tree = pack.campaign_tree
        assert tree is not None
        assert len(tree.groups) == 13  # 官方 GroupCount（campaign.fit 直读）
        assert tree.cbills == 80000
        total_missions = sum(len(group.missions) for group in tree.groups)
        assert total_missions == 24  # 官方 mc2_01..mc2_24
        assert tree.groups[0].missions[0].file_name == "mc2_01"
        assert tree.groups[0].missions[0].play_logistics is False  # 首关无后勤（官方注释留痕）
        hidden_by_group = {i: sum(1 for m in g.missions if m.hidden) for i, g in enumerate(tree.groups)}
        choice_groups = [i for i, n in hidden_by_group.items() if n]  # CHOICE_N 分支组
        # 打印取证（B1 验收口径：官方战役树数据直读）
        print(f"[B1] campaign.fit: {len(tree.groups)} groups / {total_missions} missions / CBills={tree.cbills}")
        for i, group in enumerate(tree.groups):
            print(
                f"[B1]   Group{i}: missions={len(group.missions)} "
                f"need={group.number_to_complete} hidden={hidden_by_group[i]} "
                f"op={group.operation_file} video={group.video} tune={group.tune}"
            )
        assert choice_groups == [5, 7, 8, 10]  # 官方四分支组（CHOICE_1..4）
        captured = capsys.readouterr()
        assert "[B1] campaign.fit: 13 groups" in captured.out
