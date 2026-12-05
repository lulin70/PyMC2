"""UI 字体解析单点（W9 视觉返工 D2）：系统 CJK 字体探测 + 渲染缓存。

pygame 内置字体无 CJK 字形（中文渲染为豆腐块）。本模块按平台候选序列用
``pygame.font.match_font`` 逐个探测系统 CJK 字体，并以「双字像素差」校验真实
字形：无字形字体的 .notdef 豆腐块对任意字符输出同一像素，两字渲染结果相同
即判伪——比字体名匹配更可靠（同名 ttc 首面可能无 CJK 覆盖）。

命中 → 返回系统 CJK 字体（``has_cjk=True``）；全部落空（打包/CI 无 CJK 环境）
→ 回退 pygame 默认字体（``has_cjk=False``），调用方据此把中文文案 ASCII 化
（presentation.ascii_fallback_text）。字体路径模块级缓存（lru_cache 渲染缓存
一次），Font 实例每次现构造（跨 pygame.font quit/init 周期安全）。
"""

from __future__ import annotations

from functools import cache

import pygame

# 平台候选序列（pygame.get_fonts 规范名 = 小写去空格；两种写法都探测）：
# macOS（PingFang/STHeiti/Songti/Hiragino）→ Linux（Noto Sans CJK/WenQuanYi/
# Source Han）→ Windows（微软雅黑/黑体/宋体）。
_CJK_FONT_CANDIDATES = (
    "pingfang",
    "pingfangsc",
    "stheitimedium",
    "stheiti",
    "songti",
    "songtitc",
    "hiragino sans gb",
    "hiraginosansgb",
    "noto sans cjk sc",
    "notosanscjksc",
    "noto sans cjk",
    "notosanscjk",
    "wenquanyi micro hei",
    "wenquanyimicrohei",
    "wenquanyi zen hei",
    "wenquanyizenhei",
    "source han sans",
    "sourcehansans",
    "microsoft yahei",
    "microsoftyahei",
    "msyh",
    "simhei",
    "simsun",
    "nsimsun",
)

# 字形校验探针：两个不同汉字（豆腐块路径下渲染结果相同 → 判无 CJK 字形）。
_CJK_PROBE_CHARS = ("渡", "河")


def ascii_fallback_text(text: str) -> str:
    """无 CJK 字形时的文案降级：仅保留 ASCII 可见字符（中文段剔除，纯中文
    输入折叠为空串——调用方据此省略该段）。"""
    return "".join(ch for ch in text if ch.isascii() and ch.isprintable())


def _renders_distinct_glyphs(font: pygame.font.Font) -> bool:
    """双字像素差校验：探针两字渲染合成到黑底后字节不同 → 字体具备真实 CJK 字形。

    文字面元的字形形状存于 alpha 通道（RGB 恒白）——必须先合成到不透明底面再取
    RGB 字节，否则形状信息丢失、豆腐块与真字形判不出差异。"""
    try:
        plates = []
        for ch in _CJK_PROBE_CHARS:
            glyph = font.render(ch, True, (255, 255, 255))
            width, height = glyph.get_size()
            plate = pygame.Surface((max(1, width), max(1, height)))
            plate.blit(glyph, (0, 0))
            plates.append(pygame.image.tobytes(plate, "RGB"))
    except Exception:  # noqa: BLE001 - 渲染异常视同无字形
        return False
    return plates[0] != plates[1]


@cache
def _resolve_cjk_font_path() -> str | None:
    """候选序列逐个探测（match_font 命中路径 + 双字校验通过）；全落空返回 None。

    lru_cache：探测（含逐候选渲染校验）一次性成本，结果全进程复用。"""
    for name in _CJK_FONT_CANDIDATES:
        path = pygame.font.match_font(name)
        if path is None:
            continue
        try:
            font = pygame.font.Font(path, 16)
        except Exception:  # noqa: BLE001 - 字体文件不可用 → 试下一候选
            continue
        if _renders_distinct_glyphs(font):
            return path
    return None


def load_ui_font(size: int) -> tuple[pygame.font.Font | None, bool]:
    """UI 字体解析单点（W9 D2）：返回 ``(字体, 是否 CJK 字形)``。

    探测结果（字体路径）模块级缓存一次；Font 实例每次现构造——pygame.font 在
    测试间 quit/init 后旧实例失效（「font module quit since font created」），
    缓存实例会跨周期炸，路径缓存不炸（str 不可变、Font 由现路径重建）。

    CJK 命中 → 系统 CJK 字体；未命中/无字体环境 → pygame 默认字体（None = 完全
    无字体，调用方按字体缺失路径降级）。"""
    try:
        pygame.font.init()
    except Exception:  # noqa: BLE001 - 无字体环境
        return None, False
    path = _resolve_cjk_font_path()
    if path is not None:
        try:
            return pygame.font.Font(path, size), True
        except Exception:  # noqa: BLE001 - 构造失败 → 回退默认字体
            pass
    try:
        return pygame.font.Font(None, size), False
    except Exception:  # noqa: BLE001 - 无字体环境降级
        return None, False
