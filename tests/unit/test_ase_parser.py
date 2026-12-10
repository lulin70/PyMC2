"""ase_parser 单测：合成 .ase 文本覆盖解析字段与容错（真 MC2 资产零入库）。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from helpers.ase_fixture import (
    WALK_POS_Z,
    WALK_ROT_ANGLE,
    WALK_TRACK_TICKS,
    write_arrow_ase,
    write_two_frame_ase,
    write_walk_ase,
)
from pymc2.infrastructure.ase_parser import AseParseError, parse_ase


class TestParseAse:
    def test_parses_nodes_vertices_faces(self, tmp_path: Path) -> None:
        path = tmp_path / "TestMech.ase"
        write_arrow_ase(path)
        scene = parse_ase(path)
        assert [node.name for node in scene.nodes] == ["tm_arrow"]
        node = scene.nodes[0]
        assert node.vertices == (
            (-8.0, -12.0, 0.0),
            (8.0, -12.0, 0.0),
            (0.0, 16.0, 0.0),
            (0.0, 0.0, 2.0),
        )
        assert [(face.a, face.b, face.c) for face in node.faces] == [(0, 1, 2), (0, 2, 3)]
        assert [face.mtlid for face in node.faces] == [0, 1]

    def test_parses_uvs_and_materials(self, tmp_path: Path) -> None:
        path = tmp_path / "TestMech.ase"
        write_arrow_ase(path)
        scene = parse_ase(path)
        node = scene.nodes[0]
        assert node.uvs[0] == (0.5, 0.5)
        assert node.face_uvs == ((0, 1, 2), (0, 2, 1))
        assert scene.material_diffuses == ((0.5, 0.5, 0.5),)
        assert scene.frame_count == 1

    def test_missing_header_raises(self, tmp_path: Path) -> None:
        path = tmp_path / "bad.ase"
        path.write_text("*SOMETHING_ELSE {\n}\n", encoding="ascii")
        with pytest.raises(AseParseError, match="header"):
            parse_ase(path)

    def test_no_mesh_nodes_raises(self, tmp_path: Path) -> None:
        path = tmp_path / "helper_only.ase"
        path.write_text(
            '*3DSMAX_ASCIIEXPORT\t200\n*HELPEROBJECT {\n\t*NODE_NAME "joint_root"\n}\n',
            encoding="ascii",
        )
        with pytest.raises(AseParseError, match="no renderable mesh"):
            parse_ase(path)

    def test_helperobject_not_a_node(self, tmp_path: Path) -> None:
        path = tmp_path / "TestMech.ase"
        write_arrow_ase(path)  # 内含 *HELPEROBJECT joint_root
        scene = parse_ase(path)
        assert all(node.name != "joint_root" for node in scene.nodes)

    def test_face_without_mtlid_defaults_zero(self, tmp_path: Path) -> None:
        path = tmp_path / "TestMech.ase"
        write_arrow_ase(path, with_mtlid=False)
        scene = parse_ase(path)
        assert all(face.mtlid == 0 for face in scene.nodes[0].faces)

    def test_crlf_line_endings(self, tmp_path: Path) -> None:
        path = tmp_path / "TestMech.ase"
        write_arrow_ase(path)
        path.write_bytes(path.read_text(encoding="ascii").replace("\n", "\r\n").encode("ascii"))
        scene = parse_ase(path)
        assert len(scene.nodes) == 1
        assert len(scene.nodes[0].vertices) == 4

    def test_animation_scene_takes_timevalue_zero(self, tmp_path: Path) -> None:
        """动画场景（同一 GEOMOBJECT 两个 *MESH 子块）：取 TIMEVALUE 0 帧而非后续采样。"""
        path = tmp_path / "TestMechWalk.ase"
        write_two_frame_ase(path)
        scene = parse_ase(path)
        assert scene.frame_count == 2
        assert [node.name for node in scene.nodes] == ["tm_frame"]
        assert scene.nodes[0].vertices == ((-8.0, -12.0, 0.0), (8.0, -12.0, 0.0))  # TIMEVALUE 0 块

    def test_latin1_high_bytes_tolerated(self, tmp_path: Path) -> None:
        path = tmp_path / "TestMech.ase"
        write_arrow_ase(path)
        raw = path.read_text(encoding="ascii").replace("tm_arrow", "TestMëch")
        path.write_bytes(raw.encode("latin-1"))
        scene = parse_ase(path)
        assert scene.nodes[0].name == "TestMëch"


class TestParseAnimationTracks:
    """W5 FR-1：CONTROL 轨迹解析（U1-U8）。"""

    def test_u1_static_scene_animation_none(self, tmp_path: Path) -> None:
        """静态场景（零 CONTROL 行）：animation=None，网格字段与既有口径一致。"""
        path = tmp_path / "TestMech.ase"
        write_arrow_ase(path)
        scene = parse_ase(path)
        assert scene.animation is None
        assert [node.name for node in scene.nodes] == ["tm_arrow"]

    def test_u2_animation_tracks_parsed(self, tmp_path: Path) -> None:
        """动画 fixture：pos/rot 轨迹归属节点、kind、样本 tick 逐字段正确。"""
        path = tmp_path / "TestMechWalk.ase"
        write_walk_ase(path)
        scene = parse_ase(path)
        anim = scene.animation
        assert anim is not None
        by_key = {(t.node_name, t.kind): t for t in anim.tracks}
        pos, rot = by_key[("tm_arrow", "pos")], by_key[("tm_arrow", "rot")]
        assert [s.tick for s in pos.samples] == list(WALK_TRACK_TICKS)
        assert [s.value for s in pos.samples] == [(0.0, 0.0, z) for z in WALK_POS_Z]
        assert [s.value for s in rot.samples] == [(0.0, 0.0, 1.0, a) for a in WALK_ROT_ANGLE]
        assert ("tm_static", "pos") not in by_key  # 无轨迹节点不产轨迹

    def test_u3_u4_sample_values_precision(self, tmp_path: Path) -> None:
        """POS/ROT 样本浮点逐值相等（5 位小数 fixture 精度无损）。"""
        path = tmp_path / "TestMechWalk.ase"
        write_walk_ase(path)
        anim = parse_ase(path).animation
        assert anim is not None
        pos = next(t for t in anim.tracks if t.kind == "pos")
        assert pos.samples[1].value == (0.0, 0.0, 2.0)
        rot = next(t for t in anim.tracks if t.kind == "rot")
        assert rot.samples[2].value == (0.0, 0.0, 1.0, 0.6)

    def test_u5_bad_sample_line_skipped(self, tmp_path: Path) -> None:
        """坏样本行（截断/非数值）跳过：其余样本与轨迹完整（FR-1.3）。"""
        path = tmp_path / "TestMechWalk.ase"
        write_walk_ase(path)
        lines = path.read_text(encoding="ascii").splitlines()
        lines = [line for line in lines if "0.0000\t0.0000\t2.0000" not in line]  # 删 tick160 POS 样本
        lines.append("\t\t\t*CONTROL_POS_SAMPLE 999\tnot-a-number\t1.0\t2.0")  # 加坏行
        path.write_text("\n".join(lines), encoding="ascii")
        anim = parse_ase(path).animation
        assert anim is not None
        pos = next(t for t in anim.tracks if t.kind == "pos")
        assert [s.tick for s in pos.samples] == [0, 320, 480]  # tick160 丢失，坏行不入

    def test_u6_corrupt_track_block_dropped(self, tmp_path: Path) -> None:
        """轨迹块结构损坏（无样本）：该轨迹丢弃，其余轨迹保留（FR-1.3）。"""
        path = tmp_path / "TestMechWalk.ase"
        write_walk_ase(path)
        text = path.read_text(encoding="ascii")
        start = text.index("*CONTROL_ROT_TRACK {")
        end = text.index("}", start) + 1
        text = text[:start] + "*CONTROL_ROT_TRACK {\n\t\t}" + text[end:]  # 清空 rot 样本
        path.write_text(text, encoding="ascii")
        anim = parse_ase(path).animation
        assert anim is not None
        assert [t.kind for t in anim.tracks] == ["pos"]

    def test_u6b_all_tracks_lost_animation_none(self, tmp_path: Path) -> None:
        """全部轨迹损坏 → animation=None（回退静态，不抛异常，FR-1.3）。"""
        path = tmp_path / "TestMechWalk.ase"
        write_walk_ase(path)
        text = path.read_text(encoding="ascii")
        text = text.replace("*CONTROL_POS_SAMPLE", "*BROKEN_SAMPLE").replace("*CONTROL_ROT_SAMPLE", "*BROKEN_SAMPLE")
        path.write_text(text, encoding="ascii")
        assert parse_ase(path).animation is None

    def test_u7_samples_sorted_ascending(self, tmp_path: Path) -> None:
        """乱序 fixture：解析输出样本 tick 严格升序。"""
        path = tmp_path / "TestMechWalk.ase"
        write_walk_ase(path)
        text = path.read_text(encoding="ascii")
        pos_start = text.index("*CONTROL_POS_TRACK {")
        pos_end = text.index("}", pos_start)
        block = text[pos_start:pos_end]
        samples = [line for line in block.splitlines() if "CONTROL_POS_SAMPLE" in line]
        shuffled = "\n".join([block.splitlines()[0]] + samples[::-1])  # 块头 + 样本倒序
        path.write_text(text[:pos_start] + shuffled + text[pos_end:], encoding="ascii")
        anim = parse_ase(path).animation
        assert anim is not None
        pos = next(t for t in anim.tracks if t.kind == "pos")
        ticks = [s.tick for s in pos.samples]
        assert ticks == sorted(ticks)

    def test_u8_official_madcatwalk_count(self) -> None:
        """官方计数（有资产条件执行，CI 无资产 skip）：27 轨迹 + 753 样本 = 780 行。"""
        official = Path(os.environ.get("PYMC2_MC2_ASSETS", str(Path.home() / ".pymc2" / "mc2-assets")))
        walk = official / "Data" / "TGL" / "MadcatWalk.ase"
        if not walk.is_file():
            pytest.skip("official MC2 assets not available (CI)")
        anim = parse_ase(walk).animation
        assert anim is not None
        assert len(anim.tracks) == 27
        assert sum(len(t.samples) for t in anim.tracks) == 753
        assert (anim.first_tick, anim.last_tick) == (4960, 9760)

    def test_u9_track_attribution_nearest_preceding(self, tmp_path: Path) -> None:
        """轨迹归属 = 块前最近 *NODE_NAME（U9 归属钉；历史 bug：re .search 左most
        语义返回全文首名——官方 walk/fall 全部轨迹误归首节点 → bake 恒等空转）。"""
        path = tmp_path / "TestMechWalk.ase"
        write_walk_ase(path)
        text = path.read_text(encoding="ascii")
        second_block = (
            "*GEOMOBJECT {\n"
            '\t*NODE_NAME "tm_second"\n'
            "\t*MESH {\n"
            "\t\t*TIMEVALUE 0\n"
            "\t\t*MESH_NUMVERTEX 1\n\t\t*MESH_NUMFACES 1\n"
            "\t\t*MESH_VERTEX_LIST {\n"
            "\t\t\t*MESH_VERTEX 0\t0.0000\t0.0000\t0.0000\n"
            "\t\t}\n"
            "\t\t*MESH_FACE_LIST {\n"
            "\t\t\t*MESH_FACE    0:    A:    0 B:    0 C:    0 AB:    1 BC:    1 CA:    1\t*MESH_MTLID 0\n"
            "\t\t}\n"
            "\t}\n"
            "\t*TM_ANIMATION {\n"
            "\t\t*CONTROL_POS_TRACK {\n"
            "\t\t\t*CONTROL_POS_SAMPLE 160\t2.0000\t0.0000\t0.0000\n"
            "\t\t}\n"
            "\t}\n"
            "}\n"
        )
        path.write_text(text + second_block, encoding="ascii")
        anim = parse_ase(path).animation
        assert anim is not None
        by_name = {t.node_name: t for t in anim.tracks}
        assert "tm_second" in by_name  # 新块轨迹归 tm_second（非全文首名节点）
        assert by_name["tm_second"].samples[0].value == (2.0, 0.0, 0.0)
        assert ("tm_arrow", "pos") in {(t.node_name, t.kind) for t in anim.tracks}  # 原归属不受扰
