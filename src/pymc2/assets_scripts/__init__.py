"""准 ABL 任务脚本重写资产（W8 D7，语义手工重写口径）。

PoC 定案（W8_REQUIREMENTS §1.1）：官方 ABL 脚本不在任务 pak 内（原版从 missionPath
打开独立 .abl/.abx，资产未随 Shared Source 提供）→ 复刻口径 = 依据原版引擎语义
（ablmc2.cpp 宿主函数 + ablrtn.cpp FSM）+ .fit 任务布置实测数据 手工重写准 ABL 源，
每条对照项标注来源（fit 数据 / 引擎语义 / 语义推导），复刻程度诚实可审计（FR-3.1）。
"""

from __future__ import annotations
