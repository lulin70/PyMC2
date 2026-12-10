"""3DSMAX ASCII 场景（.ase）解析器：提取可渲染网格清单（P4 画面补齐）。

格式勘测见 docs/P4_DESIGN_20261121.md §2（实测 MadCat.ase，4579 行）：
- ``*GEOMOBJECT`` 块 = 可渲染网格节点：``*NODE_NAME`` + ``*NODE_TM`` + ``*MESH``；
- ``*MESH`` 顶点为**世界坐标**（导出已烘焙节点变换，无需重建骨骼层级）；
- 动画场景每帧一个 ``*MESH`` 子块（``*TIMEVALUE`` 采样），本解析器只取 TIMEVALUE 0
  （或首个）MESH 块——单静态帧满足 8 朝向预渲染，逐帧动画不在 P4 范围；
- ``*HELPEROBJECT``（骨骼/哑助手）不产节点；灯光体积/命中标记等杂项网格由
  渲染管线按节点名过滤（mesh_render.EXCLUDED_NODE_PREFIXES）。

许可红线不变：.ase 仅从本机 ``~/.pymc2/mc2-assets`` 加载（零入库），仓库内只有
测试用自造 fixture 文本。
"""

from __future__ import annotations

import re
from bisect import bisect_left
from dataclasses import dataclass
from pathlib import Path

ASE_EXPORT_MAGIC = "*3DSMAX_ASCIIEXPORT"

_FACE_RE = re.compile(r"A:\s*(-?\d+)\s+B:\s*(-?\d+)\s+C:\s*(-?\d+)")
_MTLID_RE = re.compile(r"\*MESH_MTLID\s+(-?\d+)")
_VERTEX_RE = re.compile(r"^\*MESH_VERTEX\s+(-?\d+)\s+(\S+)\s+(\S+)\s+(\S+)")
_TVERT_RE = re.compile(r"^\*MESH_TVERT\s+(-?\d+)\s+(\S+)\s+(\S+)")
_TFACE_RE = re.compile(r"^\*MESH_TFACE\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)")
_DIFFUSE_RE = re.compile(r"^\*MATERIAL_DIFFUSE\s+(\S+)\s+(\S+)\s+(\S+)")
_TIMEVALUE_RE = re.compile(r"^\s*\*TIMEVALUE\s+(\d+)", re.MULTILINE)
_MESH_OPEN_RE = re.compile(r"^\*MESH\s*\{")

# W5 动画轨迹：*CONTROL_POS_TRACK / *CONTROL_ROT_TRACK 块 + 样本行（axis-angle）。
_TRACK_OPEN_RE = re.compile(r"\*CONTROL_(POS|ROT)_TRACK\s*\{")
_TRACK_SAMPLE_RES: dict[str, re.Pattern[str]] = {
    "pos": re.compile(r"\*CONTROL_POS_SAMPLE\s+(-?\d+)\s+(\S+)\s+(\S+)\s+(\S+)"),
    "rot": re.compile(r"\*CONTROL_ROT_SAMPLE\s+(-?\d+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)"),
}
_NODE_NAME_RE = re.compile(r'\*NODE_NAME\s+"([^"]+)"')
_NODE_PARENT_RE = re.compile(r'\*NODE_PARENT\s+"([^"]+)"')
_OBJECT_OPEN_RE = re.compile(r"\*(?:HELPEROBJECT|GEOMOBJECT)\s*\{")
_TM_POS_RE = re.compile(r"\*TM_POS\s+(\S+)\s+(\S+)\s+(\S+)")
_TM_ROTAXIS_RE = re.compile(r"\*TM_ROTAXIS\s+(\S+)\s+(\S+)\s+(\S+)")
_TM_ROTANGLE_RE = re.compile(r"\*TM_ROTANGLE\s+(\S+)")
_TM_OPEN_RE = re.compile(r"\*NODE_TM\s*\{")


class AseParseError(Exception):
    """解析结构性失败（缺导出头 / 无可渲染网格）。"""


@dataclass(frozen=True)
class AseFace:
    """三角面：三个顶点索引 + 材质槽（*MESH_MTLID，缺省 0）。"""

    a: int
    b: int
    c: int
    mtlid: int = 0


@dataclass(frozen=True)
class AseMeshNode:
    """单个可渲染网格节点：世界坐标顶点 + 面清单 + UV（MAX v=0 在底部）。"""

    name: str
    vertices: tuple[tuple[float, float, float], ...]
    faces: tuple[AseFace, ...]
    uvs: tuple[tuple[float, float], ...]
    face_uvs: tuple[tuple[int, int, int], ...]


@dataclass(frozen=True)
class AseTrackSample:
    """轨迹样本：tick + 数值（POS: (x, y, z)；ROT: 轴角 (x, y, z, angle_rad)）。"""

    tick: int
    value: tuple[float, ...]


@dataclass(frozen=True)
class AseAnimTrack:
    """单节点单类轨迹：归属 *NODE_NAME + 样本序列（tick 升序）。"""

    node_name: str
    kind: str  # "pos" | "rot"
    samples: tuple[AseTrackSample, ...]


@dataclass(frozen=True)
class AseAnimation:
    """场景动画：轨迹清单 + 全场景 tick 跨度（W5 行走动画烘焙输入）。"""

    tracks: tuple[AseAnimTrack, ...]
    first_tick: int
    last_tick: int


@dataclass(frozen=True)
class AseJoint:
    """骨架节点（HELPEROBJECT/GEOMOBJECT 通用）：静态局部 TM + 父名（层级动画）。

    官方 walk/fall 文件语义（实测 MadcatWalk.ase）：动画轨迹挂在 joint_* 骨架
    关节上，蒙皮网格（mc_*）经 *NODE_PARENT 挂接——bake 按链式世界矩阵传播。
    静态 TM = 绑定姿态（与动画首 tick 样本一致，实测留痕）。"""

    name: str
    parent: str
    pos: tuple[float, float, float]
    rot: tuple[float, float, float, float]  # 轴角 (x, y, z, angle_rad)


@dataclass(frozen=True)
class AseScene:
    """解析结果：网格节点清单（仅含网格节点）+ 材质 diffuse 色 + 帧数统计。

    animation：CONTROL 轨迹（无轨迹场景恒 None——MadCat.ase 等静态文件零改动）；
    joints：骨架节点表（层级动画输入；静态文件恒空元组）。"""

    nodes: tuple[AseMeshNode, ...]
    material_diffuses: tuple[tuple[float, float, float], ...]
    frame_count: int
    animation: AseAnimation | None = None
    joints: tuple[AseJoint, ...] = ()


def _parse_face_line(stripped: str) -> AseFace | None:
    """*MESH_FACE 行 → AseFace（A/B/C 索引 + MTLID；坏行 None 跳过）。

    ``*MESH_FACENORMAL`` 前缀带 ``N`` 与本模式不匹配，天然区分。"""
    if not stripped.startswith("*MESH_FACE"):
        return None
    match = _FACE_RE.search(stripped)
    if match is None:
        return None
    mtlid_match = _MTLID_RE.search(stripped)
    return AseFace(
        a=int(match.group(1)),
        b=int(match.group(2)),
        c=int(match.group(3)),
        mtlid=int(mtlid_match.group(1)) if mtlid_match is not None else 0,
    )


class _MeshBlock:
    """单个 *MESH 子块的累积状态（顶点/面/UV 行按前缀分流）。"""

    def __init__(self) -> None:
        self.timevalue: int | None = None
        self.vertices: list[tuple[float, float, float]] = []
        self.faces: list[AseFace] = []
        self.uvs: list[tuple[float, float]] = []
        self.face_uvs: list[tuple[int, int, int]] = []

    def feed(self, stripped: str) -> None:
        tv = re.match(r"^\*TIMEVALUE\s+(\d+)", stripped)
        if tv is not None:
            self.timevalue = int(tv.group(1))
            return
        vertex = _VERTEX_RE.match(stripped)
        if vertex is not None:
            self.vertices.append((float(vertex.group(2)), float(vertex.group(3)), float(vertex.group(4))))
            return
        face = _parse_face_line(stripped)
        if face is not None:
            self.faces.append(face)
            return
        tvert = _TVERT_RE.match(stripped)
        if tvert is not None:
            self.uvs.append((float(tvert.group(2)), float(tvert.group(3))))
            return
        tface = _TFACE_RE.match(stripped)
        if tface is not None:
            self.face_uvs.append((int(tface.group(2)), int(tface.group(3)), int(tface.group(4))))

    def build(self, name: str) -> AseMeshNode | None:
        """网格非空才产节点（空网格助手节点跳过）。"""
        if not self.vertices or not self.faces:
            return None
        return AseMeshNode(
            name=name,
            vertices=tuple(self.vertices),
            faces=tuple(self.faces),
            uvs=tuple(self.uvs),
            face_uvs=tuple(self.face_uvs),
        )


def _first_mesh_block(block: str) -> _MeshBlock | None:
    """GEOMOBJECT 块文本 → TIMEVALUE 0（或首个）*MESH 子块的累积结果。

    括号深度相对 MESH 开括号计数（嵌套 *MESH_VERTEX_LIST 等子块正确消化）；
    动画场景的后续 *MESH 子块不覆盖首采集（单静态帧语义）。"""
    first: _MeshBlock | None = None
    zero: _MeshBlock | None = None
    current: _MeshBlock | None = None
    depth = 0
    for raw in block.splitlines():
        stripped = raw.strip()
        if current is None:
            if _MESH_OPEN_RE.match(stripped) is not None:
                current = _MeshBlock()
                depth = stripped.count("{") - stripped.count("}")
            continue
        depth += stripped.count("{") - stripped.count("}")
        if depth <= 0:
            if first is None:
                first = current
            if current.timevalue == 0 and zero is None:
                zero = current
            current = None
            continue
        current.feed(stripped)
    return zero if zero is not None else first


def _node_name(block: str) -> str:
    match = _NODE_NAME_RE.search(block)
    return match.group(1) if match is not None else ""


def _track_block(text: str, body_start: int) -> str:
    """轨迹块开括号后文本 → 花括号配平的块体（嵌套子块正确消化；失配截到尾）。"""
    depth = 1
    for match in re.finditer(r"[{}]", text[body_start:]):
        depth += 1 if match.group() == "{" else -1
        if depth == 0:
            return text[body_start : body_start + match.start()]
    return text[body_start:]


def _parse_track(block: str, node_name: str, kind: str) -> AseAnimTrack | None:
    """轨迹块体 → AseAnimTrack（坏样本行逐条跳过；零有效样本 → None）。

    样本按 tick 升序排序输出（官方文件升序，fixture 乱序容忍）。"""
    pattern = _TRACK_SAMPLE_RES[kind]
    samples: list[AseTrackSample] = []
    for line in block.splitlines():
        match = pattern.search(line.strip())
        if match is None:
            continue
        try:
            value = tuple(float(match.group(i)) for i in range(2, len(match.groups()) + 1))
        except ValueError:  # 非数值样本行（损坏）→ 丢弃该样本
            continue
        samples.append(AseTrackSample(tick=int(match.group(1)), value=value))
    if not samples:
        return None
    samples.sort(key=lambda s: s.tick)
    return AseAnimTrack(node_name=node_name, kind=kind, samples=tuple(samples))


def _parse_animation(text: str) -> AseAnimation | None:
    """全文本 → AseAnimation（无 CONTROL 轨迹 / 全部轨迹损坏 → None）。

    轨迹归属节点 = 块位置之前最近的 *NODE_NAME（轨迹内嵌于 GEOMOBJECT/HELPEROBJECT
    块，节点名先于动画段）。"""
    tracks: list[AseAnimTrack] = []
    # 节点名位置预扫描（一次 finditer；逐轨迹二分取「最近前驱」）。
    name_positions = [(m.start(), m.group(1)) for m in _NODE_NAME_RE.finditer(text)]
    name_keys = [p for p, _ in name_positions]
    for match in _TRACK_OPEN_RE.finditer(text):
        node = ""
        # 归属 = 轨迹块前**最近**的 *NODE_NAME（历史 bug 留痕：re .search 左most
        # 语义返回全文首名——官方 walk/fall 文件首节点恒 joint_root，全部轨迹误归
        # → bake 恒等空转、walk/Fall 相位零位移；最近前驱修正）。
        hi = bisect_left(name_keys, match.start())
        if hi > 0:
            node = name_positions[hi - 1][1]
        track = _parse_track(_track_block(text, match.end()), node, match.group(1).lower())
        if track is not None:
            tracks.append(track)
    if not tracks:
        return None
    ticks = [s.tick for track in tracks for s in track.samples]
    return AseAnimation(tracks=tuple(tracks), first_tick=min(ticks), last_tick=max(ticks))


def _joint_of_block(block: str) -> AseJoint | None:
    """对象块文本 → AseJoint（无 NODE_NAME 块 None）。

    静态 TM 取块内首个 *NODE_TM（TM_POS 缺省 0、ROT 缺省恒等——BAD 导出容忍）。"""
    name_match = _NODE_NAME_RE.search(block)
    if name_match is None:
        return None
    parent_match = _NODE_PARENT_RE.search(block)
    pos = (0.0, 0.0, 0.0)
    rot = (0.0, 0.0, 1.0, 0.0)
    tm = _TM_OPEN_RE.search(block)
    if tm is not None:
        tm_slice = block[tm.start() : tm.start() + 2000]
        pos_match = _TM_POS_RE.search(tm_slice)
        if pos_match is not None:
            pos = (float(pos_match.group(1)), float(pos_match.group(2)), float(pos_match.group(3)))
        axis_match = _TM_ROTAXIS_RE.search(tm_slice)
        angle_match = _TM_ROTANGLE_RE.search(tm_slice)
        if axis_match is not None and angle_match is not None:
            rot = (
                float(axis_match.group(1)),
                float(axis_match.group(2)),
                float(axis_match.group(3)),
                float(angle_match.group(1)),
            )
    return AseJoint(
        name=name_match.group(1),
        parent=parent_match.group(1) if parent_match is not None else "",
        pos=pos,
        rot=rot,
    )


def _parse_joints(text: str) -> tuple[AseJoint, ...]:
    """全文本 → 骨架节点表（HELPEROBJECT/GEOMOBJECT 块平铺扫描，兄弟块按开括号切分）。

    同名节点（官方文件 NODE_NAME 在 TM 子块重复出现）取首见——块内首 NODE_NAME
    即块头名。零骨架（无对象块）→ 空元组。"""
    opens = list(_OBJECT_OPEN_RE.finditer(text))
    joints: list[AseJoint] = []
    seen: set[str] = set()
    for i, match in enumerate(opens):
        end = opens[i + 1].start() if i + 1 < len(opens) else len(text)
        joint = _joint_of_block(text[match.start() : end])
        if joint is not None and joint.name not in seen:
            seen.add(joint.name)
            joints.append(joint)
    return tuple(joints)


def parse_ase(path: Path) -> AseScene:
    """解析 .ase 文本 → AseScene（网格节点清单，世界坐标顶点）。

    结构性失败（缺导出头 / 无网格节点）抛 AseParseError；坏行逐条跳过
    （官方文件含杂项段不致命）。frame_count 为全场景 TIMEVALUE 去重数
    （动画规模统计，本切片不消费逐帧采样）。"""
    text = path.read_text(encoding="latin-1")
    if ASE_EXPORT_MAGIC not in text:
        raise AseParseError(f"missing {ASE_EXPORT_MAGIC} header: {path}")
    material_diffuses = tuple(
        (float(m.group(1)), float(m.group(2)), float(m.group(3)))
        for m in (_DIFFUSE_RE.match(line.strip()) for line in text.splitlines())
        if m is not None
    )
    nodes: list[AseMeshNode] = []
    for block in re.split(r"\*GEOMOBJECT\s*\{", text)[1:]:
        mesh = _first_mesh_block(block)
        if mesh is None:
            continue
        node = mesh.build(_node_name(block))
        if node is not None:
            nodes.append(node)
    if not nodes:
        raise AseParseError(f"no renderable mesh nodes: {path}")
    frame_count = len(set(_TIMEVALUE_RE.findall(text)))
    return AseScene(
        nodes=tuple(nodes),
        material_diffuses=material_diffuses,
        frame_count=max(frame_count, 1),
        animation=_parse_animation(text),
        joints=_parse_joints(text),
    )
