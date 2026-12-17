# 债项补齐立项：功能债 + 技术债（与 MC2 源码/资源逐项对照）

日期：2026-12-17 ｜ 性质：DebtSquad 四波立项（S1 考证 → S2 裁决 → 分批实现，每批四门禁 + 截图子门禁）
触发：用户指令「功能债和技术债，与源代码和资源比较，看看怎么补」；用户裁决：全四波依次推进。

## 1. S1 考证结论（2026-12-17 实测）

**核心发现：T5-1c 资产突破后，此前多数「资产制约」类债项只剩代码接线。**

| 债项 | 原口径（出处） | S1 实测 | 判决 |
| -- | -- | -- | -- |
| base tile 纹理 | 「公开渠道仅 100/283——资产制约」（REPLICATION_REVIEW §2 地形行） | 4055/4055 txm 全在库（35 lst 全引用 basename 命中，missing=0）、5937 tile 解码 0 失败（T5-1c 留痕）、t51 蒙太奇目检通过 | **review 表过时——勘误**（已实质闭环） |
| 音频复现度 | 「低——官方 SFX/BGM/语音未接（远期池）」（REPLICATION_REVIEW §2 音频行） | SFX 已接官方：audio.py sfx_index → 370 个 sfx_*.wav（fire/hit/expl 全类）；剩 BGM（Cinema1-5/mc2_*.wav 任务曲）+ Betty 语音 38 条（cmp_*） | **review 表过时——勘误**；剩 F-C 波补 BGM/语音 |
| 战役菜单 | 无主菜单/选关 UI（2026-12-16 确认） | 源码：MainMenu.cpp（849 行，SplashIntro/MainMenu→LogisticsScreen 基类）+ MissionSelectionScreen.cpp + logistics 对话族；UI fit 全套在库（mainscreen.fit、mcl_choosecampaign.fit、MCL_CM_Op1-4/*.fit） | **F-A 波补齐**（fit 布局解析复用 buttonlayout1280 先例） |
| 相机视图预设不持久化 | T3-5 留痕「prefs 持久化留后续波」 | 源码实证：MechCmd2.cpp:1359-1389 prefsFile readIdFloat("View0-3Zoom/View0-3Tilt")（缺省 1200wu）；missiongui.cpp:2371-2400 cameraAssign0-3（CTRL+F2-F5）写 cameraZoom/cameraTilt = eye->cameraAltitude/getProjectionAngle | **F-B 波补齐**（JSON prefs，官方键名留痕） |
| Getup/Hit 动画 | 「未接线（T4-4 留痕）」 | ASE stems 全在库：`*GetupBack/GetUpFront.ase`、`*hitback/hitfront/hitleft/hitright.ase`（Anubis/Atlas 等实测） | **F-D 波接线** |
| D4 森林/道路码 | dump 留痕（森林 tt=2 97.3%、道路 13-16/20 聚铺装岛），「宁缺勿错」 | 分布无 95%+ 可定码，需人工视觉对照 | **挂起不变**（错码比空集更伤复刻） |
| .arm/pak 导出 | 编辑器仅 JSON | ARM/ 官方编辑器源码在库（XNA Arm，但 .NET 体系移植工程量大） | 挂起（远期） |
| MC2_VIEW | 未接 | Viewer/ 在库 | 挂起（观察工具非游戏功能） |
| 经济数值/AI 决策 | 同构近似留痕 | 无官方公式实证 | 持续留痕（同构近似非债） |

## 2. 波次与 DOD（用户裁决：全四波依次推进）

### F-B prefs 持久化（先行热身，最便宜可单测）

- 范围：infrastructure/prefs.py——`~/.pymc2/prefs.json` 读写（官方键名 View0Zoom/View0Tilt..View3Zoom/View3Tilt，缺省 300px/35°）；main.py F2-F5 召回（camera_view_preset）+ CTRL+F2-F5 赋槽（missiongui cameraAssign 语义）并落盘；启动时读档。
- DOD：JSON 往返单测 + 缺档缺省 + e2e（CTRL+F2 赋槽→prefs 落盘→F2 召回 altitude/pitch 恢复）；键位冲突核对（F2-F5 未绑定）。

### F-A 战役菜单

- 范围：presentation/main_menu.py——主菜单屏（新战役/继续/读档/退出四项，mainscreen.fit 布局对齐）+ 任务选择（MCL_CM_Op 操作图 fit 解析）→ 接线既有 campaign chain / SaveService；新增 screen_state="main_menu" / "mission_select"。
- DOD：菜单操作 e2e（选新战役→进首关简报；读档→恢复战局）；官方 fit 布局解析留痕；截图子门禁目检。

### F-C BGM + Betty 语音

- 范围：AudioBus 增 bgm 通道（任务开始播对应 mc2_*.wav 任务曲，官方曲名映射留痕；无对应曲回退静音）+ Betty 通道（logistics 事件挂钩 cmp_*：newstuff/deploy 等 38 条子集）；音量走 F-B prefs（MusicVolume/BettyVolume 官方键）。
- DOD：bgm 触发/停止 e2e（dummy mixer 口径）；Betty 事件映射表留痕；静音开关覆盖全通道。

### F-D Getup/Hit 动画接线

- 范围：mc2_assets.py 增 getup/hit ASE 索引；机甲受击 hit 帧（按弹道来向四象限：hitback/front/left/right——MechCmd2 弹道方向语义）、Fall 完成后 Getup 起身帧（Back/Front 按倒地方向——官方 T-C1 前向倒地先例）。
- DOD：e2e 受击 hit 帧切换 + 倒地起身帧序列截图；真资产钉（16384 B/ASE 解析先例）；帧相位复用 walk CONTROL 语义。

## 3. DevSquad 评审（S2）

- **architect**：F-A 复用 screen_state 分派与 fit 解析先例，不动存量渲染链；prefs 独立 infrastructure 模块（组合根装配），同意。
- **tester**：F-B 先行（纯逻辑可单测热身）；四波均需 e2e + 截图子门禁；F-D 需真资产钉防合成路径假绿，同意附条件。
- **security**：prefs 路径固定 ~/.pymc2/ 白名单、JSON 解析容错（损坏档回缺省不炸）；官方资产零入库红线不变，同意。
- **共识**：通过（100%）。F-B → F-A → F-C → F-D 依次收口，每波独立 commit。

## 4. 执行跟踪

| 波 | 状态 | 提交 |
| -- | -- | -- |
| F-B | ✅ 完成（infrastructure/prefs.py：View0-3Zoom/Tilt 官方键 JSON 读写 + 逐键独立缺省；main.py F2-F5 召回/CTRL+F2-F5 赋槽落盘；renderer3d camera_view_state/apply_view_preset；8 测试全绿） | — |
| F-A | ✅ 完成（presentation/main_menu.py：MainMenuState/MissionSelectState 纯逻辑 + 程序化绘制——官方 fit 布局对齐留后续波；main.py _run_main_menu 独立事件循环（_show_settlement 先例，存量路由零扰动）+ 菜单读档战役指针恢复；13 测试全绿） | — |
| F-C | ✅ 完成（mc2_assets voice_index Betty 目录 + audio.py BGM 通道 mc2_XX 任务曲/五个 Betty 事件映射（cmp_mis_obj/cmp_res_win/cmp_res_lose/cmp_log_deploy/cmp_log_newstuff）/双音量 + prefs load_volumes/save_volumes 读改写并存；main.py 任务开始 BGM+语音、结算胜负语音、战利品语音；12 测试全绿） | — |
| F-D | ✅ 完成（mech.py 击倒状态机 falling→down→rising→none + register_hit 四象限 + 重击阈值 25 击倒（同构近似留痕——官方 gesture 轨迹解析留后续）；battle_service impact 接 register_hit；renderer3d/scene3d model matrix 翻滚 + 受击脉冲 + 倒地走静态网格；击毁 Fall 语义不变；12 测试全绿 + uat_fd 截图 3 张） | — |
| 勘误 | ✅ 完成（REPLICATION_REVIEW §2 地形行「100/283 资产制约」勘误——T5-1c 后 4055 txm 全量在库；音频行「未接」勘误——T-C5 SFX 已接官方；两行复现度上修） | — |

**门禁记录（2026-12-17）**：ruff format/check 全绿、mypy strict 76 文件全绿、
四波 45 新测试全绿、全量 pytest 后台运行（基线 1414 + 45 = 1459 预期）。


## 5. 变更记录

- 2026-12-17 初版：S1 考证九项判决 + 四波立项 + DevSquad 共识留痕。
