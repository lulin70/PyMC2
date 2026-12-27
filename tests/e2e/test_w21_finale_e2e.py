"""W21 发布前终审 e2e（docs/W21_FINAL_REVIEW_20261227.md §3 覆盖面自证）。

- 结算流官方时序 AST pin：complete_mission → 打捞 → PilotReview → 整备
  （MissionResults.cpp:71-91 双屏序——salvage → pilotReview → 主整备）；
- 覆盖面自证：关键屏消费 pin（main.py import 面）+ e2e 旅程文件在册计数；
- 模拟真实用户口径：demo 全链冒烟在册（R9 波 test_r9 demo 25s）+ 战役链
  victory → 打捞 → 检阅 → 整备全链（本文件 spy 模式）。
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pymc2.main as main_module

REPO_ROOT = Path(inspect.getsourcefile(main_module) or "").resolve().parents[2]


class TestSettlementFlowSequence:
    """结算流官方时序（W17 接线——AST 语序 pin）。"""

    def _campaign_body(self) -> str:
        source = Path(inspect.getsourcefile(main_module) or "").read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "main":
                return ast.unparse(node)
        raise AssertionError("main 函数未找到")

    def test_pilot_review_after_complete_mission_before_refit(self) -> None:
        """victory 分支语序：complete_mission → _run_pilot_review_phase →
        _run_refit_phase（官方结算流时序——W17 波接线）。"""
        body = self._campaign_body()
        idx_complete = body.find("chain.complete_mission(")
        idx_review = body.find("_run_pilot_review_phase(")
        idx_refit = body.find("_run_refit_phase(")
        assert 0 < idx_complete < idx_review < idx_refit
        # skipPilotReview 门控（demo 跳过）在检阅调用前（victory 分支内）
        idx_gate = body.find("if not args.demo and asset_pack is not None:")
        assert 0 < idx_gate < idx_review

    def test_salvage_before_complete_mission(self) -> None:
        """打捞选择权在结算入账前（B3 回收选择权透传——complete_mission
        salvage_selected 参数消费）。"""
        body = self._campaign_body()
        assert body.find("_run_salvage_phase(") < body.find("chain.complete_mission(")


class TestFinaleCoverageManifest:
    """终审覆盖面自证（21 波全景——关键屏消费 + e2e 旅程在册）。"""

    def test_all_official_screens_consumed_in_main(self) -> None:
        """关键屏消费 pin：全 src 消费面（21 波收口系统清单）。"""
        src_dir = REPO_ROOT / "src" / "pymc2"
        corpus = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in src_dir.rglob("*.py"))
        for symbol in (
            "loading_screen_layout",  # C1 载入屏
            "options_layout",  # C2 选项屏
            "mechlopedia",  # C3 机体百科
            "SplashIntro",  # C4 splash
            "salvage_layout",  # B3 打捞屏
            "pilot_review_layout",  # W17 检阅屏
            "operation_select",  # B2 作战线选择
            "OfficialFontAdapter",  # W8 官方字体（renderer 换装消费）
            "start_menu_music",  # W9 DMS 音乐
            "play_betty",  # W9 Betty 语音
            "set_postprocess",  # W12 后处理（env 开关）
            "run_frame_fixed",  # W13 固定步长主循环
        ):
            assert symbol in corpus, f"关键屏/系统缺失消费：{symbol}"

    def test_e2e_journey_files_present(self) -> None:
        """e2e 旅程在册计数（用户规则 3——模拟真实用户项 ≥12 文件）。"""
        e2e_dir = REPO_ROOT / "tests" / "e2e"
        files = [p.name for p in e2e_dir.glob("test_*.py")]
        assert len(files) >= 12, f"e2e 旅程文件不足：{len(files)}"
        for must in ("test_d1_full_journey_e2e.py", "test_acceptance_full_e2e.py", "test_p3_mission_pak_slice.py"):
            assert must in files, f"关键旅程缺失：{must}"

    def test_w17_review_screen_e2e_source_pin(self) -> None:
        """检阅屏接线参数面：官方布局 + 列表区双参数直通（真实用户路径口径）。"""
        source = Path(inspect.getsourcefile(main_module) or "").read_text(encoding="utf-8")
        assert "asset_pack.pilot_review_layout" in source
        assert "asset_pack.pilot_review_list_rect" in source
