# 智赢跨境全自动化工作台 · 主线总纲 V1

> 基线版本：**V0.66C**　编写日期：2026-12-20　适用目录：`D:\浏览器下载\zhiying_workbench_v03`
>
> 这份文档是项目的**唯一主线**。以后每次改动只允许落在本文定义的三层架构与一条执行链里；
> 与本文冲突的需求，先改本文，再改代码。目的只有一个：不再增加零散模块。

---

## 一、最终目标与硬边界

**一句话目标**：设置一次规则，点击一次开始，程序自动完成整批商品的图片精修与文案改写，并把结果回存到智赢跨境。

| 项目 | 内容 |
|---|---|
| 人工只做 | ①登录智赢 ②打开 AdsPower 并登录 AI ③选商品分类 ④设修图/文案规则与数量 ⑤点「开始 / 继续全流程」 |
| 程序负责 | 定位商品 → 取原图 → 上传豆包 → 发提示词 → 等生成 → 逐张下载 → 回传智赢 → 提交保存 → 取原文案 → AI 改写 → 五项回填 → 保存 → 下一件 |
| 终点 | **只保存进智赢跨境，永不点亚马逊发布**（代码内以 `marketplace_publish_clicked=False` 硬校验） |

硬边界（任何版本不得突破）：

1. 两个**固定豆包对话**（图片一个、文案一个），不新建会话；固定 ID 保存在 `data/fixed_doubao_tabs.json`。
2. 任何"已点击但结果未核实"的动作**绝不重发、不重复添加、不重复提交**；只允许从原任务恢复。
3. 不改原图、不删原图（`originals_deleted` 永远为 False），提交后智赢内保留 2n 张。
4. 不清空 `data/`、`prompts/`、`.venv/` 或用户归档；历史记录是恢复依据。
5. 所有产物按**商品编号**隔离，禁止跨商品混图、混文案。

---

## 二、三层架构（只允许在这三层里改）

```
L1 入口与调度   main.py → workflow_console.py（工作台 GUI）
                 └ batch_workflow.py（连续处理：逐件循环 + 导航下一件）

L2 单件步骤编排  product_steps.py
                 ├ IMAGE_WORKERS = image_send / image_generate / image_download / image_return / image_submit
                 ├ copy_request() = 文案单步
                 └ run_request() = 唯一子进程启动器（超时、报告绑定、退出码、日志）

L3 业务原脚本    auto_draft.py / generation_watch.py / visual_download.py /
                 erp_return.py / erp_submit.py / amazon_copy_flow.py /
                 workflow_integrated.py / next_product.py / copy_native_v39.py
```

**三条铁律**

- 同一件"页面动作"只能有**一个实现**；L1 只准调用 `product_steps.py`，禁止再写点击/粘贴/上传逻辑。
- 新需求先判断归属：调度→L1，步骤顺序与判定→L2，与页面打交道→L3 的原脚本内改。
- 新增文件必须登记进 `PROJECT_MAP.md` 的模块表；只读诊断脚本统一放根目录并命名 `*_probe.py`，不得写库。

---

## 三、唯一执行顺序（batch_workflow.PHASES）

| 序 | phase | 动作 | 通过判据（报告 status） |
|---|---|---|---|
| 1 | preflight | 检查智赢路径、豆包/AdsPower 配置、两个固定对话、.venv | 配置齐全 |
| 2 | start | 按当前筛选列表定位第一件商品 | 红框唯一、编号 9 位 |
| 3 | locate | 核对当前商品编号 | 与计划一致 |
| 4 | image_history | 检查该商品是否已有图片任务 | 无任务 / 命中已核实旧批 / 明确可恢复 |
| 5 | image_archive | 复制原图、归档、准备网页 | `local_workflow_complete` |
| 6 | image_send | 上传原图 + 粘贴提示词 + 发送 | `send_dispatched_unverified` |
| 7 | image_generate | 等待并核实本批生成完成 | `completion_observed` |
| 8 | image_download | 逐张下载原尺寸结果 | `download_file_observed`（数量=count） |
| 9 | image_return | 导入精修图到智赢主图区 | `addition_count_observed` |
| 10 | image_submit | 核对后提交保存图片 | `submission_ui_completed`（观察 2n 槽） |
| 11 | copy | 采集原文 → AI 改写 → 字段核验 → 五项回填 → 提交 | `submission_ui_completed`（五框全非空） |
| 12 | verify | 复核本商品完成状态 | 图片+文案双确认 |
| 13 | next | 从已确认红框定位并点击下一件 | 新品红框唯一 |
| 14 | complete | 生成运行报告 | 结束 |

---

## 四、三种工作模式的落位

| 模式 | 目标 | 现在的实现 | 结论 |
|---|---|---|---|
| A 仅图片 | 图→保存 | 可跑，但只能走"完整"链路，第 11 步 `copy` 无跳过开关 | **缺开关**（待 V0.69） |
| B 仅文案 | 文案→保存 | 仅"高级工具"里单步执行 `amazon_copy_flow.py`，不能批量 | **缺批量入口**（待 V0.69） |
| C 完整 | 图+文案 | 现主线，唯一被验证过的链路 | 当前主攻方向 |

V0.69 的实现方式已定：`batch_workflow.py` 增加 `--mode image|copy|full`，只是**跳过某些 phase**，不新增任何页面逻辑。

---

## 五、进度核对表（截至 2026-12-20 17:47，证据来自 data/ 实测报告）

测试商品 **988475822**，任务 **20261220-161004-07b460c6-988671d1335f**，列表共 111 件。

| 阶段 | 功能 | 代码 | 实机证据 | 状态 |
|---|---|---|---|---|
| 01 | 基础设置（智赢路径/下载/归档/AI） | ✅ | `data/config.json`（exe、download、output 齐全） | ✅ 实机通过 |
| 02 | 智赢定位、分类→开发、红框商品 | ✅ | `category_selection.json` 16:25；批量 16:59 定位首件 988475822 | ✅ 实机通过 |
| 03 | 右键全部复制原图 + 归档 | ✅ | `originals\20261220-161004\01-03.jpg`+manifest | ✅ 实机通过 |
| 04 | 建立修图任务、上传附件到草稿 | ✅ | `auto_draft_result.json` 16:10:35 `send_dispatched=True`，附件与提示词均已发出 | ✅ 实机通过（原 04E 已过） |
| 05 | 等待与识别生成结果 | ✅ | `generation_result.json` 16:56:53 `completion_observed`，3 张，`gallery_system_marker` + 页脚 OCR 校验 | ✅ 实机通过 |
| 06 | 逐张下载精修图 | ✅ | `visual_download_result.json` 16:57:53，3 张 2048×2048 + sha256 | ✅ 实机通过 |
| 07 | 回传智赢（添加精修图） | ✅ | `erp_return_result.json` 16:57:57 `stopped_before_dispatch` | ⛔ **当前唯一阻塞** |
| 08 | 图片提交保存 | ✅ | 无（依赖 07） | ⏳ 未执行 |
| 09 | 原始文案采集 | ✅ | `amazon_copy_test_result.json` 16:26，`source_saved=True`，ASIN B0H8MS98SF | ✅ 实机通过 |
| 10 | 文案生成与五项回填 | ✅ | 同上 `stopped_before_send`（phase=paste_ai） | ⚠️ 已到发送前，未跑通 |
| 11 | 商品保存（图+文案） | ✅ | 无 | ⏳ 未执行 |
| 12 | 批量循环 / 断点恢复 | ✅ | `batch_workflow_result.json` 16:59 `stopped`，`phase=image_history`，0 件 | ⛔ 被历史保护拦住 |
| 13 | 工作台整合（GUI） | 🟡 | `start_workbench.bat` 可启动，版本 V0.66C，`release_full_check.json` 1029 项测试 0 失败 | 🟡 可用，未闭环 |

**结论**：代码完成度 **13/13 步都有实现**，实机完成度 **6/13**（01–06、09 通过）。
真正的缺口不是"功能没写"，而是**一件商品从未完整闭环**。这正是之前模块散落的根因：每一步都单独测过，但没有一条被证明能一次跑到底的链。

---

## 六、当前唯一阻塞点（已定位到函数）

`erp_return.py: assess_slots()` → `run_windows()` 第 218 行 `require(state=='ready_to_add', ...)`。

判定规则（期望 vs 实际）：

| 检查项 | 规则要求 | 本次实测 |
|---|---|---|
| 主图槽数 | `count == expected` → 3 | 3 ✅ |
| 橙框数量 | `orange == 0` | **2** ❌ |
| 结果 | `ready_to_add` | `count_or_markers_mismatch` → 停止，未点添加 |

`before_slots` 实测：3 个 `image_candidate`（其中槽1、槽3 `orange_border=True`）+ 1 个 `placeholder`；`upload_dispatched=False`，`erp_modified=False`。

两种可能，必须用证据分开：

- **A** 智赢里确实残留了 2 张"未保存的新图"（上一轮部分添加），此时橙框=未保存新图——那么应当人工确认后放弃本批、或改判定为"已存在部分新增，先请人核对"。
- **B** 橙框在本产品上另有含义（选中/主图标记/图片自带橙色边缘误判），此时是检测器误报，应修正 `orange_border()` 而不是放松安全规则。

**决断方式（不改业务逻辑先取证）**：运行只读探针 `probe_slots.bat` → 保存当前主图区整屏截图 → 人工/程序判读橙框含义 → 再决定改哪一侧。
修复后**从原任务 `image_return` 续跑**（图已下载、未回传），不重发、不重下、不新建任务。

---

## 七、数据契约（已实测，勿改路径）

```
C:\Users\123456\ZYing_Output\<商品编号>\
├ originals\<job前缀>\01.jpg 02.jpg 03.jpg + manifest.json      # 原图（只增不删）
└ image_jobs\<job_id>\
    ├ job.json / prompt.txt / auto_draft.json / batch_paste_attempt.json
    ├ generation.json / visual_download.json
    ├ output\  input\  review_results\
    ├ erp_return\001.png 002.png 003.png + return.json          # 实际回传用图
    └ erp_submit.json                                            # 保存结果
```

- 浏览器下载目录：`D:\浏览器下载`（豆包默认落点，再复制进 `image_jobs`）
- 运行报告：`data\{auto_draft,generation,visual_download,erp_return,erp_submit,batch_workflow}_result.json`
- 过程日志：`data\worker_logs\`（单步）与 `data\batch_history\`（整批）
- 文案：`data\amazon_sources\`、`data\copy_test_history\`、`data\copy_history\`
- **判断某商品做过什么，只看它自己的 `image_jobs\<job_id>`，不看全局最后一份报告。**

---

## 八、变更纪律（每次开发照此执行）

1. 一版只解一个阻塞点，版本号 +0.01，`VERSION` 常量、`README`、`PROJECT_MAP` 三处同步。
2. 改完必跑 `check_before_test.bat`（当前基线：1029 项、0 失败），失败不放行。
3. 实机顺序永远是：**1 件 → 2 件 → 全列表**；任何一次"0 件停止"都按报告定位，不重跑碰运气。
4. 禁止为绕过保护而放松判定；先取证、再改判定或改检测器，二选一，写进 CHANGELOG。
5. 新增能力必须能回答"它属于 L1/L2/L3 哪一层、复用了哪个原脚本"；答不出来就不做。
6. 历史报告只追加不覆盖；恢复一律走原任务，不新建。

---

## 九、下一步（四阶段，按序推进，不并行）

| 阶段 | 版本 | 内容 | 验收标准 |
|---|---|---|---|
| S1 单件图片闭环 | V0.67 | 探针取证 → 修 `erp_return` 判定 → 从原任务续跑 → `erp_submit` 保存 | 988475822 一次跑完：3 原图 + 3 精修 = 6 槽保存，`submission_ui_completed` |
| S2 单件文案闭环 | V0.68 | 定位 `stopped_before_send`（paste_ai）→ 五项回填核验 → 提交 | 五框全非空、字符规则通过、`submission_ui_completed` |
| S3 单件完整 + 模式开关 | V0.69 | 图+文案串起来；加 `--mode image/copy/full` | 同一件商品 C 模式一次到底，A/B 模式各自可跑 |
| S4 批量与恢复 | V0.70 | 2 件 → 全列表；断点续跑、失败清单、运行统计 | 连续 10 件无人工干预，报告可逐件追溯 |

后续待办（不进主线，做完 S4 再议）：ChatGPT 平台适配、分批上传（8 张拆 3/3/2）、图片质量自动检测、运行状态面板细化。

---

## 十、版本与文件

- 入口：`start_workbench.bat`；自检：`check_before_test.bat`
- 架构说明：`PROJECT_MAP.md`（模块分工与调用关系）
- 使用说明：`README.txt`；历史：`CHANGELOG_LEGACY.txt`
- 本文件：`MASTER_PLAN.md`（主线总纲，唯一权威；每次升版更新第五节进度表）
- 只读诊断：`slot_probe.py` + `probe_slots.bat`（采集主图区截图，不点击、不写库）
