# 智赢跨境自动化工作台 V0.65C 完整程序项目整理说明

## 1. 设计原则

以用户上传的 V0.63C 为基准，不搬动旧文件，不替换已经通过独立实机测试的业务脚本，不删除历史、配置、提示词或原图。不新增另一套修图、下载、采集、文案填写逻辑。
工作台与批量总控统一调用 product_steps.py，原各业务模块仍是唯一实际操作入口。
V0.65C 在 V0.64C 上增加实际截图中的新版完成标志、同一已发送任务恢复、精简主界面。原统一调度及业务脚本保留。旧版本内部模块保留原版本号，以便追溯测试基线。

## 2. 模块分工（原文件路径不动）

| 分组 | 文件/目录 | 职责 |
|---|---|---|
| 启动与界面 | start_workbench.bat、main.py、workflow_console.py、workbench_visibility.py、prompt_editor.py | 入口、按钮、可见状态、提示词 |
| 连续任务 | batch_workflow.py、next_product.py、product_steps.py | 从首件到最后一件，按商品编号调度，统一执行/报告校验 |
| 原图获取/归档 | workflow_integrated.py、task02*.py、task03*.py、task04a.py | 原商品定位、原图复制与归档、修图任务准备 |
| 浏览器和固定会话 | task04_ads.py、task04_browser.py、task04_focus.py、task04b86.py、task04b86_engine.py、fixed_dialogs.py、fixed_dialog_settings.py | AdsPower/SunBrowser、原有修图和文案对话 |
| 图片发送 | auto_draft.py、auto_send.py、draft_flow.py、native_paste.py、batch_paste.py、attachment_check.py、prompt_paste.py、composer_focus.py、send_evidence.py、doubao_draft_bridge.py | 原来的附件检查、提示词、发送及恢复 |
| 图片等待 | generation_watch.py、generation_vision.py、reply_viewport.py、result_card_vision.py | 等待同一批、滚动露出结果 |
| 方案B下载 | visual_download.py、gallery_download.py、gallery_vision.py | 单图和轮播逐张下载 |
| 图片回填及保存 | return_handoff.py、erp_return.py、erp_submit.py、image_stage.py | 严格核验文件、导入、确认提交 |
| 文案 | amazon_copy_flow.py、amazon_content.py、amazon_dom_bridge.py、amazon_dom_extension/、amazon_source_archive.py、copy_native_v39.py、copy_contract_v39.py、copy_stage.py、copy_task_router.py、copy_panel.py、doubao_reply_bridge.py、erp_field_language.py、erp_empty_counter.py | 采集原文、AI生成、字段核验、提交、恢复 |
| 通用 | core.py、adaptive_wait.py、clipboard_transfer.py、erp_hover.py、erp_batch_dialog.py 等 | 配置、等待、剪贴板、窗口安全 |
| 测试与发布 | test_*.py、release_check.py、release_manifest.json、check_before_test.bat | 原有测试及新增统一入口测试，完整性检查 |
| 本地资料 | data/、prompts/、.venv/、用户设置的归档目录 | 保留，不随更新覆盖 |

## 3. 调用关系

- 高级工具菜单中的原独立操作：workflow_console.py → product_steps.py → 对应原脚本。
- 连续任务：batch_workflow.py → product_steps.py → 同一个原脚本。
- 原图获取仍由 workflow_integrated.run 负责，独立/连续模式不新写归档模块。
- 文案采集/测试/恢复/关键词补充仍使用同一个 amazon_copy_flow.py，由原运行参数区别。
- 统一入口仅处理进程、超时、输出日志、当前运行号/商品/任务号的报告绑定，不操作任何页面。
- 图片及文案使用原来固定的两个豆包正式对话，不创建新的豆包会话；缺少标签时由原模块负责恢复。
- 在确认当前商品图片提交、文案五项保存后，才从已确认的红框定位下一件；最后一件无须再识别下一件。
- 准备点击时鼠标按下或智赢无响应，最长等待15秒并重新确认目标。已记录点击意图后绝不自动重复点击。仍失败时分别说明原因。

实际功能仍由老模块实现，原有独立测试入口仍然有效。后续要修复发送，仅定位原发送模块；要修复连续商品衔接，仅调整调度与导航。禁止将同一套页面点击逻辑复制到总控。

## 4. 报告及故障定位

- data/batch_workflow_result.json：连续处理总进度、失败步骤及批次目录。
- data/worker_logs/：独立功能原脚本进程输出（统一执行模块记录）。
- data/batch_history/：连续运行报告和进程日志（原有批次目录，具体以报告路径为准）。
- 最新运行报告：data/auto_draft_result.json、generation_result.json、visual_download_result.json、erp_return_result.json、erp_submit_result.json、amazon_copy_result.json。
- 文案历史：data/copy_history/、copy_test_history/、amazon_source_history/。
- 原任务归档目录及任务报告是恢复依据；不要清空记录，也不要手动再次发送。
- V0.63C 最新连续运行单次点击首件后停止（0件、未进入修图和文案）。实际商品988475822红框、价格、同控件和总数均通过；缩略图居中放大/裁切导致旧像素匹配失败。V0.64C 保持原像素阈值，增加严格的小范围均匀缩放匹配。
- 当前商品988475822的三张图片与本批完成标志已实际显示。旧模板未匹配新版图标；V0.65C 增加该实际样本。只有同一商品、任务、运行号、对话编号、批号和明确发送记录均相符且没有后续下载/提交记录，才允许从生成核验继续；不重发、不清除历史。

## 5. 安装验证

退出工作台，保留已登录浏览器和两个固定对话；把本完整程序包解压覆盖旧项目 start_workbench.bat 的同一目录。不要清空 data、prompts、.venv 或用户归档。
运行 check_before_test.bat，确认版本 V0.64C 与文件检查通过，先测原未完成商品1件，再测2件，再取消数量限制跑全列表（依现有批量设置）。
本次为离线整理并复现实际报告截图，实际Windows控件、OCR、豆包发送/生成、智赢保存仍需用同一台实机核验。

## 6. 完整程序包范围

所有原发布文件、补充启动脚本及当前提示词均纳入本包。原 Windows .venv、本地 data、缓存不包含；原数据由用户本机保留。README.txt 是当前使用指南，CHANGELOG_LEGACY.txt 保留全部旧版历史说明。
