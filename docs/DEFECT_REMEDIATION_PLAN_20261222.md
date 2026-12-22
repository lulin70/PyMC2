# 缺陷弥补总方案（Defect Remediation Plan）——2026-12-22

> 任务：终版审计缺陷 3-7 后续优化弥补，按项目生命周期推进。
> 依据：官方源码/资产实证（~/.pymc2/mc2-assets，只读零入库）+ PyMC2 现状
> （缺口总方案 17 波收口 commit 0ee46f5，全量 1784 passed 2 skipped）。
> 规范：ASD-STE100；每项给直源依据与验收口径；每波独立 commit+CI success。

## §1 缺陷总账（终版审计 §5 缺陷清单 3-7 项）

| # | 缺陷 | 直源依据（S1 已考证） | 现状 |
|---|---|---|---|
| 缺3 | CJK 官方字形未接（挂起留痕） | gos_DBCS（Font3D_DBCS_Storage.hpp）= 运行时表面渲染；Font3D.hpp FontInfo.hFontTTF = GDI TTF 句柄；d3f CharCount 33-256 单字节 | 系统已走系统 TTF——语义考证待闭环 |
| 缺4 | d3f 多纹理扫描挂起（dwSize 语义未定） | Font3D.hpp:35-56：D3DFontData1（sig "D3F4"）+ D3DFontTexture{dwSize;bPixels[]} + bTexture[256] 每字符纹理索引 | 单纹理文件尾反推口径在用；dwSize=纹理边长实证（256↔65536=256²、128↔16384=128²） |
| 缺5 | bolt .obj RGB 未解析（程序化色系） | weaponbolt.cpp:156-162（MidEdge/Middle 缺省 0x00ffffff）+ :224-238 四段 RGB 读取 + :304-306 bgrTorgb 官方 BGR→RGB；真值在武器 .fit [BoltProjectileData]（ac5 FrontRGB=65535 等） | 三弹种程序化色系在用 |
| 缺6 | 3D 管线 gesture 程序化脉冲 | ASE Hit/Fall/GetUp CONTROL 轨迹已解析（A3）；mech3d.cpp gesture 帧步进语义（mech3d.py:9 留痕） | renderer3d.py:606 hit_pulse 正弦近似 |
| 缺7 | 树模式任务内容程序化循环 | 官方任务 .fit 24 个（Data/Missions/mc2_XX.fit）：[Part N]（TeamID 0=玩家 PlayerPart/1=敌方、CSVFile=机甲名、PositionX/Y/Rotation/Damage、ObjectProfile pv=载具/PM=机甲）+ [MissionSettings]（ResourcePoints/DropWeightLimit）+ [Cameras]（Day/Sunset/Night 光照 + LightDirPitch/Yaw——可反哺 A5） | mission_chain 程序化编制循环 |

## §2 分波弥补计划（五波 + 终审）

| 波 | 范围 | 直源依据 | 验收 |
|---|---|---|---|
| 波1 | d3f 解析器收口：dwSize=纹理边长语义 + 多纹理块遍历（头表 + N×(4+dwSize²)）+ bTexture 每字符纹理选择 + 旧格式 D3DF 兼容 | Font3D.hpp:35-56 + 28 个真实 d3f 实证（20 新 / 11 旧） | 解析器过全部真实 d3f 定向测试（挂起消除） |
| 波2 | CJK 官方语义闭环：gos_DBCS 全消息运行时渲染语义实证 + 混排整串回退口径钉测 + 留痕升级（挂起→已考证） | gos_DBCS（m_msg 整条消息）+ Font3D hFontTTF | 语义测试钉住「纯 ASCII→d3f 字形 / 含 CJK→整串系统 TTF」双口径 |
| 波3 | 弹种色直源：武器 .fit [BoltProjectileData] 四段 RGB（BGR→RGB 官方转换）→ bolt 渲染渐变取色；缺字段回退官方缺省 0x00ffffff | weaponbolt.cpp:156-162/224-238/304-306 + ac5/snipercannon/gauss_lt/flamer 真值 | 三弹种开火观感区分 + 真实弹色 uat 截图 |
| 波4 | 3D 管线 gesture 接入：hit 方向四象限 → ASE Hit/Fall/GetUp CONTROL 轨迹幅度 → pitch/roll 偏移（替换正弦脉冲）；GetUp 接起身相位 | A3 gesture 管线 + mech3d.cpp 帧步进语义 | 3D 视角受击/起身观感 uat 截图 |
| 波5 | 树模式任务 .fit 回放：mission_fit.py 解析 [Part N]/[Warrior N]/[MissionSettings] → 敌方编制/位置/损伤官方直读（替换程序化循环）；[Cameras] 光照 → A5 set_light 接线 | mc2_01.fit 实证（TeamID 语义/CSVFile/光照字段） | 树模式关卡用官方编制 e2e（敌方阵容打印取证）+ uat |
| 终审 | 全流程模拟真实用户 e2e（官方任务全旅程）+ 性能基准 + 评估报告 | 缺陷 3-7 全部闭环 | 四门禁 + e2e + 报告落档 |

## §3 排序原则与依赖

1. **波1 先行**：d3f 解析器是字体基础设施，波2 依赖其正确性。
2. **波2 随后**：字体语义闭环收尾，消除挂起留痕。
3. **波3/4 独立**，观感收益直接（每次开火/受击可见）。
4. **波5 收尾**：任务内容最大波，依赖前四波不动其口径。
5. 终审 = 用户规则 3（发布前模拟真实用户 e2e）。

## §4 统一验收口径（每波）

DevSquad 五步工作流：S1 官方直源考证（文件:行号留痕）→ S2 裁决（范围+回退口径）→
S3 实现 → S4 四门禁（ruff format/check、mypy、全量 `.venv/bin/python -m pytest`）+
uat 截图目检 + e2e 旅程 → S5 commit+push+CI success。全程：官方资产零入库（只读）、
无资产逐字节回退、incidental 截图还原（排除当波 uat 目录）。

## §5 范围外（裁决留痕）

- 缺陷 1（.bik 视频）/ 缺陷 2（TextID 字符串表）：资产制约不可弥补，维持既有近似口径。
- 缺陷 8（雪程序化）：官方无雪系统实证，维持近似口径。
- 缺陷 9（main.py 拆分/性能优化）：工程债非玩家体验项，维持不优先（性能 7.12ms/帧已达标）。
- 波5 范围限敌方编制+光照+任务元数据（ResourcePoints/DropWeightLimit）；官方 ABL 脚本
  逻辑（Objectives/Conditions/Actions 触发器）超单机复刻范围，不做。

## 变更记录

* 2026-12-22 初版：终版审计缺陷 3-7 五波排程；S1 直源考证完成
  （Font3D.hpp d3f 双格式语义 / gos_DBCS 运行时渲染 / weaponbolt.cpp 四段 RGB
  bgrTorgb / ASE 轨迹幅度 / mc2_01.fit TeamID-Part 语义 24 任务实证）。
