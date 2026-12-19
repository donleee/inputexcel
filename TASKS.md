# TASKS.md

## Current Task

### V1.10 妙搭云端：原图原位放大与双向拖动查看

#### Goal

把“放大查看”从独立弹窗改为直接作用于复核页“原始手写单据”卡片内的原图，并支持鼠标拖动和触屏左右、上下滑动查看局部；保留识别框点击定位、键盘聚焦、删除与忽略，不改识别数据与本地存储结构。

#### Current Behavior

复核页原图窗口虽可滚动，但“放大查看”会另开一个 Dialog，内层容器使用 `overflow-hidden`，用户只能切换缩放比例，无法像在原始单据上一样双向拖动或滑动。V1.10 已移除独立放大弹窗和顶部“放大查看”入口，将 100%–260% 缩放与“还原 100%”控件放入原始单据卡片；主 `SlipImageViewer` 接收 `zoom` 原位放大，鼠标/触控笔按住后更新 `scrollLeft/scrollTop` 平移，触屏交由 `touch-action: pan-x pan-y` 原生双向滑动，拖动通过 4px 阈值与 click capture 避免误触识别框；同时支持键盘方向键平移。缩放或切换图片时保持/重置合理视野，不改变 bbox、IndexedDB 与 SQLite。

#### Expected Behavior

1. 点击原图卡片内的放大/缩小按钮，只在原“原始手写单据”区域修改图片尺寸，不出现独立弹窗。
2. 默认 100%，每次 ±20%，范围 100%–260%；“还原 100%”恢复适配宽度。
3. 放大后或原图超出视口时，可用鼠标按住向左右/上下拖动画布，触屏可用左滑/右滑/上滑/下滑查看局部；滚动条与键盘方向键同样可用。
4. 点击识别框仍定位右侧记录并居中；拖动结束后不会误触框；识别框键盘聚焦、删除/忽略与日期行为保持不变。
5. 版本显示 V1.10，妙搭云端重新构建并发布；现有记录刷新后直接按新查看方式工作。

#### Acceptance Criteria

- [x] `ReviewPage.tsx` 移除独立放大 Dialog，缩放控件位于原始手写单据卡片并原位传入 `SlipImageViewer`
- [x] `SlipImageViewer.tsx` 支持鼠标/触控笔拖拽平移、触屏双向滑动、键盘方向键平移和拖动防误触，保留框点击/聚焦与空心样式
- [x] `APP_VERSION` 更新为 `V1.10`，`tests/ui-regressions.test.mjs` 覆盖原位缩放、无弹窗、拖拽平移与防误触
- [x] 妙搭 `npm test`（72 项）、`type:check`、`oxlint`、`stylelint`、Nest/Vite 生产构建通过
- [x] 提交 `6ef1db5` 推送 `sprint/default`；Release `7720996128846843150` 状态 `finished`、`error_logs=[]`
- [x] 线上验证：页面版本 `V1.10`；100% → 120% 原位缩放无 Dialog，鼠标斜向拖动后 `scrollLeft 32.8 → 112`、`scrollTop 0 → 82.4`，还原 100%；拖动识别框保持蓝色未误选，单击识别框仍定位并高亮
- [x] 根目录 `scripts/verify.ps1` 退出码 0（Python 182 项通过）

## 历史任务（V1.9）

### V1.9 妙搭云端：销售清单逐格识别与数量规则修复

#### Goal

修复妙搭云端 V1.8 对“销售清单”多列手写格误配对的问题：每个手写格只生成一条记录，同一行左右相邻的两个型号不得合并进同一个框或互相当作数量；无等号按数量 1 计（`-1`），有等号按等号后的数字记录，有加法先求和，并发布线上 V1.9。

#### Current Behavior

V1.8 的识别 Prompt 允许按“同一行左右两列分别写型号和数量”识别，导致复核框横跨相邻两格，并把相邻型号写入数量列（如 `80031` 数量 `-6330`、`999=2` 数量 `-60283`）。V1.9 已改为逐“格”识别：同一行左右相邻型号绝不配对；`m` 只填纯型号；无等号 `q=-1`，`型号=数量` 取等号后数量，`2+1`/`2+1+1` 求和。客户端 `resolveModelQuantity` 在 `buildRecordFromOcr` 与带内收尾前兜底拆分 `m` 内嵌的 `=数量`、修复 `|q|>=1000` 的“型号当数量”，并保留 `q=-5` 等独立数量。`APP_VERSION` 为 `V1.9`，不改变 IndexedDB/SQLite 结构。历史图片不会自动重算，需对受影响图片执行“重新识别”。

#### Expected Behavior

1. 每个手写格独立识别为一条记录，bbox 只覆盖该格型号及紧随其后的等号/数量，不跨相邻格。
2. 数量规则：无等号为 `-1`；等号后数字取负；`2+1`、`2+1+1` 先求和后取负；数量不得为相邻型号。
3. 列优先复核顺序、导出、日期预填、删除/忽略与重新识别等既有行为保持不变。
4. V1.9 云端发布完成；线上真实接口探测每格独立且无重叠框。

#### Acceptance Criteria

- [x] `server/capabilities/return-slip-image-to-json.json` Prompt 改为逐格识别，严格限定数量规则与 bbox 范围
- [x] `client/src/lib/return-slip-business.ts` 新增 `resolveModelQuantity` 并接入 `buildRecordFromOcr`；`return-slip-ocr-merge.ts` 在带内去重/冲突前使用同一解析
- [x] `APP_VERSION` 更新为 `V1.9`；`tests/return-slip-business.test.mjs`、`tests/return-slip-ocr-merge.test.mjs`、`tests/ui-regressions.test.mjs` 增加/更新回归
- [x] 云端 `npm test` 72 项、`type:check`、`oxlint`、`stylelint`、Nest/Vite 生产构建通过
- [x] 提交 `d36602f` 推送 `sprint/default`；Release `7720988059181321469` 状态 `finished`、`error_logs=[]`
- [x] 线上真实接口探测目标图 `350_2`：局部带 46 条、0 个重叠框、框宽 30–60/1000；`80031`/`6330` 为 `-1`，`999=2` → `-2`，`557=2+1` → `-3`，`6687` → `-7`，`26816` → `-5`；复核页 112 个识别框背景透明、未选中 1px/选中 2px 轮廓，最大框宽 9% 原图
- [x] 根目录 `scripts/verify.ps1` 通过

## 历史任务（销售清单训练）

### 分析 6 张“销售清单”新记录方式图片并生成训练数据

#### Goal

按用户新规则（只有型号、后面没有等号时数量为 1；数量可能写成 `2+1` 等加法）分析 6 张 2026-12-19 销售清单照片，与旧训练数据比对，生成待人工校对的训练数据集，并让本地解析器支持新规则。

#### Current Behavior

6 张新图（`C:\Users\Administrator\Desktop\2\微信图片_20261219161240_350_2.jpg` 等）为印刷“销售清单”表头被当作多列手写台账使用：宽列（序号 + 名称及规格）内常有左右两列手写记录，部分页面使用 7 列（006 使用备注列）；每格多为单独型号或 `型号=数量`，另有 `型号=2+1+1` 加法数量。`scripts/import_training_images.py` 新增 `--layout sales-list`：识别表头与合计行并跳过、宽格按墨迹空隙拆两列并保留内外边距、只保留有记录的后序列、备注有内容时保留；`scripts/training_calibrations.json` 追加 6 张新图的 SHA-256 与四角校准。数据集已生成到 `data/training/sales_lists_20261219`：6 张图、1272 个网格单元、793 个非空单格候选、736 条 OCR 预填；`label_text` 全部为空。`modules/data_parser.py` 支持无等号型号默认数量 1、数量加法求和、仍对歧义短文本送复核。妙搭云端 Prompt 与客户端解析兜底已同步同一规则并通过云端测试/类型检查/lint/生产构建，后续已纳入 V1.9 提交 `d36602f` 并发布云端。

#### Expected Behavior

1. 6 张销售清单照片完成 EXIF 转正、四角校准透视矫正、宽列拆分、单格裁切与 OCR 预填。
2. 旧/新数据在记录格式、等号占比、加法数量、列结构与 OCR 覆盖率上可对比，新增分析文档 `docs/SALES_LIST_DATASET_20261219.md`。
3. 本地解析：`557=2+1` → 数量 `-3`；`6330`（无等号）→ 数量 `-1`；歧义短文本和日期样文本不自动确认。
4. 训练数据不把 OCR 预填当人工真值：`label_text` 为空，`label_status` 为 `needs_review`/`needs_label`，人工校对前不得用于模型微调或准确率验收。
5. 旧数据集与旧测试保持通过；`scripts/verify.ps1` 退出码 0。
6. 不自动修改云端 AI 模型或发布云端版本（本轮只同步源码并通过本地云端验证）。

#### Acceptance Criteria

- [x] `modules/data_parser.py` 支持 `型号=数量`、数量加法表达式、无等号合法型号默认 `quantity=-1`；单字符/短数字/日期样/歧义文本仍 `unresolved`
- [x] `tests/test_parser.py` 新增无等号数量 1（数字/字母数字型号、多记录）、数量加法、日期样与歧义数字等回归；`pytest` 77 项通过
- [x] `scripts/import_training_images.py` 支持 `--layout sales-list`，跳过表头/合计行、宽列拆两列并保留边距、保留有记录的备注列；`scripts/training_calibrations.json` 追加 6 张图校准
- [x] `tests/test_training_dataset.py` 新增宽列拆分、单列保留、边缘网格线残留、表头/合计跳过、边距保留回归；8 项通过
- [x] 生成 `data/training/sales_lists_20261219`：6 张图、1272 网格单元、793 个候选、736 条 OCR 预填；`label_text` 全部为空；表头/合计混入 0
- [x] 新旧统计比对完成并写入 `docs/SALES_LIST_DATASET_20261219.md`（旧 988 候选/946 OCR/340 含等号 vs 新 793/736/27）
- [x] README / PRODUCT / ARCHITECTURE / TASKS 同步新规则、数据集与对比结论
- [x] 妙搭云端 Prompt 与客户端解析兜底同步规则（`npm test` 69 项、`type:check`、`oxlint`、`stylelint`、Nest/Vite 生产构建通过；后续在 V1.9 提交 `d36602f` 并发布）
- [x] `scripts/verify.ps1` 通过（最终验收见 Status）

## 历史任务（Windows 自动启动）

### 修复 Windows 重启后本地应用自动启动

#### Goal

确保电脑重启后本地 Streamlit 应用（`http://127.0.0.1:8501`）自动恢复：无需登录即可在开机后启动服务，登录 Windows 后自动打开浏览器；启动失败自动重试，卸载脚本能完整清理两个任务。

#### Current Behavior

妙搭云端版不依赖本机、始终在线；本地 Python/Streamlit 版通过计划任务自启动。原先仅有一个登录触发的 `HandwritingReturnSlipApp`（Interactive，延迟 10 秒）且没有失败重试；由于本机未开启自动登录，重启后停在登录界面时服务不会启动。现注册两个任务：`HandwritingReturnSlipApp-Boot`（AtStartup，延迟 15 秒，S4U，无浏览器）负责开机拉起服务；`HandwritingReturnSlipApp`（AtLogOn，延迟 10 秒，Interactive）负责登录后检查健康并打开浏览器。两个任务均配置失败后每隔 1 分钟重试、最多 3 次。`install-autostart.ps1` 同时注册两个任务，`uninstall-autostart.ps1` 同时移除两个任务。

#### Expected Behavior

1. 重启后无需登录 Windows，本地服务在开机约 15 秒后由 `HandwritingReturnSlipApp-Boot` 启动并监听 `127.0.0.1:8501`。
2. 登录 Windows 约 10 秒后，`HandwritingReturnSlipApp` 检查健康状态：服务未运行时启动服务并打开浏览器，已运行时只打开浏览器。
3. 任一任务启动失败时，每隔 1 分钟自动重试，最多 3 次。
4. `install-autostart.ps1` / `uninstall-autostart.ps1` 支持自定义任务名并同时处理开机与登录两个任务。
5. 文档同步说明开机任务与登录任务的分工。

#### Acceptance Criteria

- [x] `scripts/install-autostart.ps1` 新增开机任务 `HandwritingReturnSlipApp-Boot`（AtStartup、S4U、15 秒延迟、无浏览器），两个任务均配置 `RestartCount=3`、`RestartInterval=PT1M`、`StartWhenAvailable`
- [x] `scripts/uninstall-autostart.ps1` 同时移除登录任务与开机任务，支持 `-TaskName` / `-BootTaskName`
- [x] 实测开机任务（S4U，会话 0）：停掉现有服务后触发 `HandwritingReturnSlipApp-Boot`，LastTaskResult=0，Streamlit PID 4964 在任务结束后仍存活，健康检查 200
- [x] 实测登录任务：服务已运行时只记录 “Service already running” 并打开浏览器（LastTaskResult=0）；冷启动时在交互会话 1 启动 Streamlit PID 15512，健康检查 200、首页 200
- [x] 临时任务名安装/卸载回归：两个临时任务成功注册并完全移除，真实任务保持 Ready
- [x] `scripts/verify.ps1` 通过

## 历史任务（V1.8）

### V1.8 妙搭云端：移除独立“导出明细”页面

#### Goal

“导出明细”独立页面已无用：导出已统一通过上传页已完成图片卡片与识别结果页直接发起。移除侧栏“导出明细”入口、`/export` 路由及 `ExportPage` 页面（含导出范围选择与导出历史列表），清理指向该页的死链接；保留单张直接导出、Excel 六列格式、扫描顺序穿插及全部既有识别/复核功能，不改变 IndexedDB、SQLite 或识别数据结构。完成版本号 V1.8 并发布妙搭云端。

#### Current Behavior

妙搭云端 V1.8 侧栏导航仅保留“上传识别”（`/`）与“识别结果”（`/review`）；`/export` 不再注册路由，访问时显示“页面不存在”；`ExportPage` 页面、导出历史列表及相关死链接已删除。上传页每张已完成图片卡片仍可直接“导出明细 Excel”，识别结果页仍可直接“导出 Excel”，两者共用同一单张导出逻辑，保持六列格式、列优先扫描顺序穿插与核对图片嵌入。历史导出日志数据仍保留在浏览器 IndexedDB 的 `exportLogs` 对象仓库中，不做结构变更或迁移。

#### Expected Behavior

1. 侧栏不再出现“导出明细”入口；访问 `/export` 不再进入旧导出页。
2. 上传页不再有顶部“直接导出 Excel”跳转按钮，但每张已完成图片卡片的“导出明细 Excel”保持可用。
3. 识别结果页保留“直接导出 Excel”按钮，移除“去导出 Excel”旧跳转链接。
4. 单张导出功能、Excel 六列格式、扫描顺序穿插、日期合并、核对图片、识别与复核行为不变。
5. 不修改识别数据、IndexedDB/SQLite 结构；已有本地数据刷新后照常使用。
6. `APP_VERSION` 显示 `V1.8`，妙搭云端完成构建、发布与线上验证。

#### Acceptance Criteria

- [x] 删除 `client/src/pages/ExportPage/ExportPage.tsx`，`app.tsx` 移除 `ExportPage` 懒加载与 `/export` 路由，`Layout.tsx` 移除“导出明细”导航项及 `FileSpreadsheet` 图标导入
- [x] `UploadPage.tsx` 移除顶部“直接导出 Excel”死链接，保留已完成卡片“导出明细 Excel”直导；`ReviewPage.tsx` 移除“去导出 Excel”死链接及未使用的 `ArrowRight` 导入，保留“直接导出 Excel”
- [x] `tests/ui-regressions.test.mjs` 更新 `APP_VERSION` 为 `V1.8`，新增独立导出页已从路由、导航和页面文件中移除的回归断言
- [x] 本地 `npm test`（67 项）、`type:check`、`oxlint`、`stylelint`、Nest + Vite 生产构建通过（构建产物无 `ExportPage` 分包）
- [x] V1.8 妙搭云端发布并线上验证（commit `be6c944`，Release `7720637659698580713`，`finished`、`error_logs=[]`）：线上页面版本徽标 `V1.8`，导航仅“上传识别 / 识别结果”两项，页面无任何 `/export` 链接，访问 `/export` 显示“页面不存在”，上传卡片“导出明细 Excel”仍可用

## 历史任务（V1.7）

### V1.7 妙搭云端：待确认红框、免复核直接导出、按扫描顺序穿插导出

#### Goal

自动识别后，待确认记录用红色空心框提示但不要求先做异常复核；上传页每张已完成单据可直接导出 Excel；导出明细按原稿列优先扫描顺序排列（先左列从上到下，再右侧下一列从上到下），待确认内容穿插在对应扫描位置，不得统一集中到 Excel 末尾。完成版本号 V1.6（红框与直导）及 V1.7（扫描顺序穿插）并发布妙搭云端。

#### Current Behavior

妙搭云端 V1.7 识别框仅保留空心外沿线：待确认（needs_review / legacy pending）未选中为 1px 红色，选中为 2px 红色；已确认未选中为蓝框，选中为琥珀色加粗；背景透明，不遮挡型号和数量。上传页已完成卡片的主按钮为“导出明细 Excel”，直接以当前单据全部未删除、未忽略记录生成六列工作簿；无需先进入异常复核。`arrangeRecordsForExport` 将所有有效记录统一按 `sortRecordsForReview` 的列优先扫描位置排序，已确认与待确认按原稿顺序穿插，不把待确认追加到末尾；连续相同日期的行合并日期单元格，待确认行附状态、原因说明和按 bbox 裁剪的核对图片（无坐标时使用整张单据缩略图）。已忽略和软删除记录不导出；IndexedDB、SQLite 和识别数据结构未改变。

#### Expected Behavior

1. 识别后待确认记录显示红色空心框，已确认保持蓝色，选中框明显加粗且不遮挡任何笔迹。
2. 上传页已完成卡片可直接“导出明细 Excel”，当前单据没有待复核事项时也可导出。
3. Excel 六列固定为日期、型号、数量、状态、说明、核对图片；全部记录按原稿列优先扫描顺序排列，待确认行穿插在对应扫描位置而非集中末尾。
4. 连续且日期相同的记录合并日期单元格；待确认行带“待确认”状态、原因说明和对应手写裁剪图片，无坐标时用整张缩略图。
5. 忽略、软删除记录不导出；导出不改变识别记录、修正记录或 IndexedDB 结构。
6. `APP_VERSION` 显示 `V1.7`，妙搭云端完成构建、发布与线上验证。

#### Acceptance Criteria

- [x] `return-slip-review-marker.ts` 统一识别框状态：待确认红色、已确认蓝色、选中琥珀色/红色加粗，无半透明填充，悬停仅改颜色
- [x] `exportSingleSlipExcel` 复用单张导出：过滤已忽略/软删除、按当前单据生成文件名、嵌入核对图片并返回待确认数量；上传页卡片与复核页共用
- [x] `arrangeRecordsForExport` 改为全部有效记录按 `sortRecordsForReview` 扫描顺序排列，待确认穿插在原位；连续同日期合并规则覆盖穿插后的行序
- [x] 回归测试覆盖 66 项，包含待确认/已确认穿插、多列多行扫描顺序、连续日期合并、忽略/删除排除、红/蓝/琥珀框和单张直导入口
- [x] 本地 `npm test`（66 项）、`type:check`、`oxlint`、`stylelint`、Nest/Vite 生产构建与根目录 `scripts/verify.ps1`（168 项 Python 测试）通过
- [x] 本地浏览器实测：上传卡片直接导出 149 条（148 已确认 + 1 待确认）；复核页识别框背景透明，待确认红色、已确认蓝色，选中加粗
- [x] V1.6 妙搭云端发布（commit `6bfd92d`，Release `7720632116500925721`，`finished`、`error_logs=[]`）
- [x] V1.7 妙搭云端发布并线上验证（commit `09ed4aa`，Release `7720634815725554903`，`finished`、`error_logs=[]`，页面版本 `V1.7`）：线上 346_2 单张直导生成 145 条（144 已确认 + 1 待确认），Excel 型号列与复核页扫描顺序 145/145 完全一致，唯一待确认行位于第 141 行（夹在第 140/142 行已确认记录之间），日期合并 `A2:A93 / A94:A146`，核对图片正常嵌入

## 历史任务（V1.4 及以前）

### Goal

保留剔除单价的精简流程，恢复日期识别、复核编辑与三列导出；复核列表按原手写稿列优先顺序排列，识别框只画空心细线不遮挡笔迹；修复云端复核页识别框重复叠加：重叠分片识别出的同一条记录只保留一条、切边碎片框不再输出、代表框取最居中的分片；已完成的图片提供“重新识别”入口（确认后先清除该图片旧记录再重新生成）；日期通过日历点选补填（不可手打），补录遗漏时自动预填有效日期且仍可点选修改，识别漏项入口放在数据下方并可插到最前、最后或指定记录之后；云端复核页显示版本号，上传时显示处理总进度条、逐张阶段进度条和已用/本次耗时，原图窗口固定并支持图内滚动与放大/缩小，右侧记录随页面滚动；云端 AI 完整且达到合理把握的记录自动确认，避免整单逐条复核；导出的 Excel 将日期相同的连续行合并日期显示；保证 Windows 登录后软件自动启动；把 6 张真实手写退货单整理为待人工校对的训练数据集；完成版本号 +0.1（V1.0 → V1.1）；按 V1.2 计划取消重叠分片，改为不重叠行带识别（行带失败时只在墨迹最少行继续不重叠二分，带内收尾、不同带永不合并），并修复「放大查看」弹窗缩放条被挤出视口导致缩放控件不显示的问题，完成版本号 +0.1（V1.1 → V1.2）；按《手写货号识别系统——检测框异常修复方案》完成本地 Python 版检测框修复：单元格边界只画空心细线并限制在表格有效区域内、每格一框；单元格补充 is_empty 空白标记并跳过空白格 OCR；检测元数据存档；新增图片检测调试页（A 原始图片 / B 表格边界图 / C 单元格切割图 / D OCR 识别结果），支持逐单元格查看原图定位、编号、裁切图、OCR 原始文本、识别置信度与人工修正结果；按 V1.3 修复密集手写单识别不全：失败行带最小高度随图片宽度自适应（120–360px）、失败细分最大深度 4、跨非重叠行带按列继承日期，同一张真实单据线上重新识别由 30 条恢复为 162 条（日期全覆盖、识别框 0 重叠），完成版本号 +0.1（V1.2 → V1.3）；V1.4：日期继承改为按带日期锚点的列簇归属（同列唯一日期向该列及右侧未标注列延续、距离 ≤ 220；同列混日期且 ≥ 2 列判定为逐行日期登记型、不自动填日期），并修复「重新识别」被刷新/关闭中断后卡片停在「处理中」无法重试的问题，完成版本号 +0.1（V1.3 → V1.4）。

### Current Behavior

本地 Python/Streamlit 版与妙搭云端版均导出“日期、型号、数量”三列，日期保存为可排序的 Excel 日期并显示为“12月10日”，单价保持剔除；两个版本导出时均会把相同日期的连续行合并日期单元格并只显示一次。云端 AI 对清晰记录常返回 80% 把握，现将自动确认下限调整为 75%，缺字段、识别冲突或低于 75% 的记录仍需复核；本地 PP-OCR 默认阈值保持 90%。云端复核页标题旁显示 `V1.3`；复核页与补录弹窗的日期字段改为日历点选（中文日历，只读按钮触发，不可手输）；上传与重新识别显示本次处理总进度条、逐张阶段进度条（切分→生成识别区域→逐区域识别 n/N→整理→保存→完成）及已用时间/本次耗时。桌面端原图卡片固定在视口内，原图可在固定窗口内上下滚动，右侧待核对记录随页面滚动，定位记录时原图自动滚到对应识别框。「放大查看」弹窗改为受视口约束的纵向布局（最大高度 92dvh，图片区域内部滚动），缩放条（缩小 / 当前比例 / 放大 / 重置为 140%）固定在顶部始终可见，支持 100%–260%，每次 ±20%。识别流水线曾把大图横向切成 4 个重叠 45% 的竖条分别调用 AI 再做跨分片聚类去重，但 AI 框抖动会漏合并，复核页仍堆叠多个框并重复生成记录。V1.2 改为不重叠行带：竖版且高度 ≥ 900px 的图片按横向墨迹投影在理想切线附近找墨迹最少行切开（每带约 450–1100px，互不重叠并覆盖整图），高度 < 900 或非竖版整图作为单带；识别失败时仅对失败行带在墨迹最少行不重叠二分。V1.3 起失败二分的最小带高随图片宽度自适应（`resolveMinSplitBandHeight` = `max(120, min(360, round(width × 0.12)))`：1080 宽约 130px、4284 宽 360px），失败细分最大深度由 2 提升到 4，修复密集小图被 360px 最小带高卡住而报「部分区域识别失败」、整段漏识别的问题；无日期记录按同列日期锚点继承日期（`propagateColumnDates`：单日期直接继承，多日期要求锚点横向跨度 ≥ 350 并按最近列锚点继承，锚点冲突不猜测）。不同行带永不合并，只在同一带内按框重合（≥ 0.5）收尾：同内容留置信度最高的一条，同框不同内容保留高置信度并降为待复核（0.65），bbox 通过 transformSliceBBox 含 offsetY 映射回原图后继续列优先排序。已完成的图片卡片新增“重新识别”，确认后清除该图旧记录并重新生成；历史记录不会在刷新时自动重算，需对受影响的已完成图片执行一次“重新识别”。每条有效记录操作栏右侧均有“补录遗漏”入口并默认插到当前记录之后，底部通用入口保留并可选最前、最后或任意有效记录之后，锚点失效时回退末尾。打开补录弹窗时，日期优先预填插入位置对应记录的有效日期，其次当前选中记录，最后本单据最后一条有效日期；忽略、删除与无日期记录不参与预填，没有有效日期时保持空白，预填后仍可点选修改。复核顺序按列优先，识别框为空心细线且不覆盖笔迹，刷新后顺序保持稳定。Windows 计划任务 `HandwritingReturnSlipApp` 已安装并通过模拟启动验证。训练数据方面，`scripts/import_training_images.py` 已对 6 张真实图片完成 EXIF 转正、四角校准、透视矫正、轨迹网格检测、擦线修复、单格裁切与 OCR 预填；正式数据集位于 `data/training/return_slips_20261218`，包含 1200 个网格单元、988 个非空候选单格和 946 条 OCR 预填，`label_text` 全部为空，仍需人工校对。本地 Python 版检测框流程原用 `draw_table_overlay` 在所有单元格上画 2px 蓝色矩形并叠加行列文字标签，且网格线贯穿整张图片（超出表格区域）；同时 `cells` 表没有空白标记，也缺少独立的图片检测调试页面。现已改为空心细线单元格边界（表框琥珀色、网格线裁剪到表框内、每格一框、不覆盖文字、支持选中高亮与调试编号），`cells` 增加 `is_empty`（旧库自动迁移并回填），空白格跳过 OCR 且不生成记录；识别时把 `table_box`、横竖线、检测方法、透视/倾斜矫正信息写入 `processed/image_N_detection.json`；新增“检测调试”页 `pages/debug.py`，按 A 原始图片 → B 表格边界图 → C 单元格切割图 → D OCR 识别结果四阶段展示，并支持逐单元格查看编号、行列、x/y/宽/高、是否空白、裁切图、原图定位、OCR 原始文本、置信度与人工修正结果。V1.4 起多日期多列单据的日期按带日期锚点的列簇归属（`propagateColumnDates`：锚点按 x 间距 > 25 聚成日期列，同列唯一日期被该列未写日期记录与右侧未标注列继承，距离 ≤ 220，其次向左；列内混有 ≥ 2 种日期且这样的列 ≥ 2 则判定为逐行日期登记型单据、完全不自动填写）；上传页加载时把遗留 `processing` 图片自动置为 `failed` 并提示“上次识别被中断（页面刷新或关闭），请点击

### Expected Behavior

1. 启动 `app.py` 后可在本地浏览器完成：上传图片 → 自动识别 → 正常记录自动确认 → 仅复核异常 → 导出 Excel。
2. 导出字段固定为“日期、型号、数量”；日期为可排序的 Excel 日期，型号为文本，退货数量为负数。
3. 日期不要求必须来自手写识别；识别缺失时可在复核页通过日历点选补填（不可手打），识别漏项可手动补录；补录时自动预填当前单据的有效日期并允许点选修改。
4. 复核列表按原稿列优先顺序排列，识别框只保留空心细线，不覆盖型号和数量。
5. 待复核记录自动跳过，不阻断其他正常记录导出；同图日期+型号+数量重复时提示并阻止导出。
6. 不出现单价输入、单价导出、价格资料页面或批量确认步骤。
7. 登录 Windows 约 10 秒后自动检查并启动本地服务，再打开浏览器。
8. 自动化测试、统一验证脚本与启动健康检查通过。
9. 云端复核页可见版本号，原图固定窗口可独立滚动且右侧记录可连续滚动。
10. 云端清晰完整记录无需逐条复核；真正缺字段、低把握或识别冲突的记录才进入待复核。
11. 导出 Excel 中日期相同的连续行合并日期单元格，日期只显示一次。
12. 竖版长图按不重叠行带识别，每行笔迹只送入模型一次，复核页一行一条记录、一个识别框；行带失败时只在墨迹最少行继续不重叠二分（最小带高随图片宽度自适应 120–360px、失败细分最大深度 4）；不同行带永不合并，同一行带内同框内容冲突降为待复核；缺失日期的记录按同列日期锚点继承日期。
13. 已完成的图片可经确认后“重新识别”，清除该图旧识别记录并按当前去重规则重新生成。
14. 6 张真实手写退货单可生成批次、页图、网格叠加图、单格图与待校对标注文件；未人工核对的 `ocr_text` 不作为真值。
15. 云端上传/重新识别时显示本次处理总进度条、逐张阶段进度条与已用时间/本次耗时。
16. 云端复核页与补录弹窗的日期字段通过中文日历点选，不可手打；标题旁版本号显示 `V1.4`。
17. 「放大查看」弹窗内的缩放条始终可见，支持缩小/放大/重置，缩放比例 140% → 160% → 180% → 160% 正常切换。
18. 本地 Python 版正式页面只显示空心细线单元格边界（每格一框、限制在表格有效区域内、不覆盖笔迹）；OCR 识别文字标签仅出现在检测调试页。
19. 单元格数据保存唯一 `cell_id`、行列、`x/y/width/height`（由坐标派生）、裁切图路径与 `is_empty`；空白单元格不调用 OCR、不生成商品记录；每条识别结果可通过 `cell_id` 追溯到原始单元格。
20. 新增“检测调试”页：展示 A 原始图片、B 表格边界图、C 单元格切割图、D OCR 识别结果四个阶段；选择单元格可查看原图定位、裁切图、编号、OCR 原始文本、识别置信度与人工修正结果。

### Acceptance Criteria

- [x] 图片上传：JPG/PNG、多文件、原图保存、SHA-256 重复检测与提示
- [x] 图像预处理：透视矫正、倾斜矫正、灰度/CLAHE/去噪、清晰度提示
- [x] 表格切割：横竖线检测、合并单元格兼容、空白格记录、单元格图片与坐标
- [x] 日期/型号/数量识别：日期列/表头/行首归属、数字及字母数字型号、等号与数量、多记录/格、斜线与汇总排除
- [x] 自动确认：日期、型号、数量完整且置信度 ≥ 0.90 的记录直接 `confirmed`
- [x] 异常复核：修改日期/型号/数量、一次确认、删除/忽略/恢复；日期通过日历点选补填，漏项入口在数据下方并可插入最前/最后/指定记录之后
- [x] 补录日期预填：优先插入位置对应记录，其次当前选中记录，最后有效记录；忽略/删除/无日期记录不参与，预填后仍可在日历中点选修改
- [x] 复核顺序与定位框：列优先排序稳定；识别框为空心细线，不遮挡笔迹
- [x] Excel 导出：固定“日期 / 型号 / 数量”三列；日期可排序；单价不导出；同图日期+型号+数量重复阻止导出
- [x] 旧版价格数据与产品表兼容，但当前流程不使用
- [x] Windows 登录自动启动脚本与计划任务已安装
- [x] 自动化测试与 `scripts/verify.ps1` 全部通过
- [x] Streamlit 启动与健康检查通过
- [x] 妙搭云端版类型检查、oxlint、stylelint 与生产构建通过
- [x] 妙搭新版本发布并取得完成状态（commit `1c38f92`，Release `7720439984248327467`，`error_logs=[]`）
- [x] 云端显示版本号、原图固定窗口与内部滚动、右侧记录滚动通过浏览器验证（首页标题旁显示 `V1.0`；原图卡滚动后固定在距顶部 96px；图内滚动至所选记录；右侧记录可连续滚动）
- [x] 云端 80% 完整记录自动确认、低把握与冲突仍待复核通过回归测试（页面实测 28 条自动确认、2 条低把握仍待复核）
- [x] 云端与本地导出的相同日期合并单元格通过测试与文件检查（云端下载文件合并 `A2:A29`；Python 导出测试覆盖多日期分组）
- [x] 新版本完成云端发布（commit `8365682`，Release `7720445000815873283`，`finished`，`error_logs=[]`）
- [x] 重叠分片去重与切边碎片抑制：新增纯合并模块 `return-slip-ocr-merge.ts`，11 项回归测试覆盖多分片错位框、三框重叠、相邻行/列保护、读数冲突降级、缺数量补全、包含碎片、无坐标记录与几何回退
- [x] 已完成图片“重新识别”入口（确认对话框、清除该图旧记录与修正记录后重算）
- [x] 新版本云端发布并在线复核页验证（commit `a32ab00`，Release `7720453346712440063`，`finished`，`error_logs=[]`；线上隔离合成数据验证同时间乱序记录按列优先排列、普通/放大视图为空心细线框、已完成卡片显示“重新识别”入口；重叠分片合并去重由 11 项回归测试覆盖，隔离测试数据已清除）
- [x] 补录遗漏日期预填发布并在线验证（commit `4b23dff`，Release `7720456199535332556`，`finished`，`error_logs=[]`；线上隔离合成数据点击 `2026-12-15` 记录的“补录遗漏”后，日期框值为 `2026-12-15`，隔离测试数据已清除）
- [x] 6 张真实手写退货单训练数据导入：6 张原图、6 张校准矫正图、1200 个网格单元、988 个非空单格候选、946 条 OCR 预填，输出至 `data/training/return_slips_20261218`
- [x] 训练数据回归测试覆盖训练集导入、外圈留白、局部纸面修复与 OCR 预填边界
- [x] V1.1 日期日历选择：新增 `DatePicker`（`Popover` + `Calendar`，中文 `zhCN` 日历，只读按钮不可手输），复核页记录编辑器与“补录遗漏”弹窗均改用日期选择器；补录仍自动预填有效日期并可点选修改（`DatePicker.tsx`、`RecordEditor.tsx`、`ReviewPage.tsx`）
- [x] V1.1 上传进度与耗时：新增 `processing-progress.ts`（批次进度合并 `calculateBatchProgress`、`mm:ss`/`hh:mm:ss` 计时 `formatElapsedTime`）；上传与重新识别按 切分→生成识别区域→逐片识别 n/N→合并→保存→完成 更新总进度条、单张阶段进度条，并显示“已用时间/本次耗时”
- [x] V1.1 回归与构建：`tests/ui-regressions.test.mjs` 新增日期日历选择、处理进度/耗时断言，`npm test` 37 项全部通过，`type:check:client`、`type:check:server`、`oxlint`、`stylelint` 与 Nest/Vite 生产构建通过
- [x] V1.1 云端发布并在线验证（commit `1e075b4`，Release `7720502825226521888`，`finished`，`error_logs=[]`；线上隔离合成数据 + 本地 Mock 识别验证：上传进度 20%→28%→46%→60%→74%→100%、已用时间 00:00→00:07、本次耗时 00:07、提取 1 条记录；复核页日期按钮 2026-12-18 打开中文日历点选为 2026-12-15；补录弹窗日期预填 2026-12-18 且为日历按钮；放大查看缩放 140%→160%→180%→160%；隔离测试数据已清除）
- [x] V1.2 不重叠行带识别：新增 `return-slip-ocr-bands.ts`（`planRowBands`/`splitRowBand`/`buildRowInkProfile`/`scaleRowBandOptions`）；`return-slip-ocr.ts` 按墨迹投影切不重叠行带、失败行带不重叠二分（最小带高 360px）；`return-slip-ocr-merge.ts` 重写为带内收尾 `finalizeOcrBandRecords`（同带同框去重与冲突降级、不同带永不合并、含 offsetY 的 bbox 映射回原图、列优先排序）；Prompt 增加只输出完整记录与 `b` 只框本条记录本身；`APP_VERSION` 升至 `V1.2`
- [x] V1.2 行带与带内收尾回归：`tests/return-slip-ocr-bands.test.mjs` 8 项（小图单带、空白行切口、无空白取最少墨迹行、1100/1101 边界、缩放阈值、失败二分不重叠、最小带高 360、墨迹投影）；`tests/return-slip-ocr-merge.test.mjs` 7 项（同带同内容去重、同框冲突降级 0.65、不同带同内容不合并、带内不重叠保留、offsetY 映射、无坐标排最后、列优先排序）；`npm test` 43 项全部通过
- [x] V1.2 放大查看缩放条可见性：`ReviewPage.tsx` 弹窗改为 `flex max-h-[92dvh] flex-col overflow-hidden`，缩放条固定在顶部并显示“缩小/比例/放大/重置为 140%”，图片区 `min-h-0 flex-1` 内部滚动；`tests/ui-regressions.test.mjs` 增加缩放控件可见性与缩放范围断言；`type:check:client`、`type:check:server`、`oxlint`、`stylelint` 与 Nest/Vite 生产构建通过
- [x] V1.2 云端发布并在线验证（commit `1a8e025`，Release `7720509609894792478`，`finished`，`error_logs=[]`；线上隔离合成竖图 900×1800 + 拦截 Mock 识别：仅生成 `band-test-band1.png` / `band-test-band2.png` 两个不重叠行带且各调用一次，带内 3 条重复输出收尾为 2 条，最终 4 条记录对应 4 个不重叠识别框（A100→A200→A300→A400 自上而下）；复核页「放大查看」弹窗缩放条在 1280×720 视口内可见（弹窗 top 29 / bottom 691），缩放比例实测 140% → 160% → 180% → 160%，标题显示 `V1.2`；隔离测试数据已清除，IndexedDB 各表计数归零）
- [x] 妙搭云端 V1.2 重新部署（commit `1a8e025`，Release `7720524971496721700`，`finished`，`error_logs=[]`；首次发布遇平台 `FlowLimitExceeded`，冷却后重试成功；线上地址保持 `https://vo7zyfrtmh.feishuapp.com/app/app_17m5pnsfken`）
- [x] 本地 Python 版检测框显示调整：`modules/table_detect.py` 新增 `draw_table_boundary_overlay` / `draw_cell_boundary_overlay`，`draw_table_overlay` 改为只画空心单元格边界（无填充、无文字标签、1px 细线 + 表格边界 2px 内缩不溢出），网格线与单元格框严格限制在 `table_box` 内；`_attempt_detection` 将单元格坐标裁剪到表格区域；`DetectedCell` 增加 `x/y/width/height` 并在 `to_dict` 输出
- [x] 单元格数据结构与空白过滤：`storage.py` 的 `cells` 表新增 `is_empty INTEGER NOT NULL DEFAULT 0`，`init_db` 对旧库执行 `ALTER TABLE` 迁移并按空 `raw_text` 回填；`pipeline.py` 记录 `is_empty`（空白单元格跳过 OCR、不生成记录）；`modules/inspection.py` 提供 `build_cell_inspection_rows` 汇总单元格几何、裁切图、OCR 文本、置信度与人工修正历史
- [x] 检测元数据与调试页：`pipeline.py` 在识别时写入 `processed/image_N_detection.json`（`table_box`、`x_lines`、`y_lines`、`method`、`cell_count`、`perspective_applied`、`skew_angle`）；新增 `pages/debug.py`（A 原始图片 / B 表格边界图 / C 单元格切割图 / D OCR 识别结果；逐单元格查看裁切图、原图定位、原始照片、OCR 文本、置信度、人工修正结果）并在 `app.py` 注册“检测调试”导航；上传/复核页叠加图入口改为“查看单元格边界图”
- [x] 检测框修复回归与构建：新增 `tests/test_inspection.py`（5 项：元数据往返、旧数据重建、单元格/修正汇总、叠加图区域限制与标签开关、调试页四阶段与导航）；扩展 `tests/test_image.py`（单元格在表格区域内与叠加图不溢出）、`tests/test_pipeline.py`（空白格 `is_empty`、跳过 OCR、元数据落盘）、`tests/test_storage.py`（`is_empty` 迁移与回填）；`pytest -q` 168 项全部通过；调试页 Streamlit AppTest 冒烟无异常
- [x] V1.3 密集手写单修复：`return-slip-ocr-bands.ts` 新增 `resolveMinSplitBandHeight(imageWidth)`（`max(120, min(360, round(width × 0.12)))`，非法宽度回退 360）；`return-slip-ocr.ts` 的 `splitOcrSlice` 改用该自适应最小带高；`UploadPage.tsx` 失败细分最大深度由 2 提升到 4；`return-slip-ocr-merge.ts` 新增 `propagateColumnDates`（单日期全单继承；多日期要求锚点横向跨度 ≥ 350 并按最近列锚点继承，锚点冲突不猜测），`finalizeOcrBandRecords` 排序前调用；`return-slip-image-to-json.json` 第 8 条改为「靠近图片边缘但笔迹完整的记录也必须输出，只有被边缘截断到无法确认的残行才省略」
- [x] V1.3 回归：`tests/return-slip-ocr-bands.test.mjs` 新增自适应最小拆分高度与 534px 子带继续二分断言（3 项）；`tests/return-slip-ocr-merge.test.mjs` 新增跨带按列继承日期、单日期整单继承、多日期跨度不足不猜测（3 项）；`tests/ui-regressions.test.mjs` 更新版本号与 Prompt 断言；`npm test` 47 项全部通过；`type:check:client`、`type:check:server`、`oxlint`、`stylelint` 与 Nest/Vite 生产构建通过
- [x] V1.3 本地隔离妙搭真实 AI 端到端：同一张 `微信图片_20261217211219_338_2.jpg` 修复前 79 条且 `errorMessage=部分区域识别失败`，修复后 162 条、`withBbox=162`、`withDate=162`、`errorMessage=""`、`status=completed`、bbox 纵向 `yMin≈305.5` / `yMax≈946`、0 个重叠框（159 已确认 / 3 待复核）
- [x] V1.3 云端发布并在线验证（commit `0b3a831`，Release `7720538931663146217`，`finished`，`error_logs=[]`；线上页面版本 `V1.3`，对目标单据 `微信图片_20261217211219_338_2.jpg` 执行「重新识别」：耗时 02:42，由 30 条恢复为 162 条有效记录（158 已确认可导出 / 4 待复核 / 0 已忽略），162 个定位框、0 个「日期缺失」、0 条失败提示、0 个重叠框，框纵向归一化覆盖 306–946、横向全覆盖；线上地址 `https://vo7zyfrtmh.feishuapp.com/app/app_17m5pnsfken`）

- [x] V1.4 日期列簇归属与中断恢复：`return-slip-ocr-merge.ts` 的 `propagateColumnDates` 改为按带日期锚点列簇归属（`SAME_DATE_COLUMN_GAP=25`、`ANCHOR_COLUMN_MARGIN=10`、`MAX_COLUMN_DATE_DISTANCE=220`、`MIN_PER_RECORD_CONFLICTED_COLUMNS=2`）；新增 `client/src/lib/return-slip-recovery.ts`（`recoverInterruptedImages`、`INTERRUPTED_RECOGNITION_MESSAGE`），`UploadPage.tsx` 首次加载把遗留 `processing` 图片置为 `failed` 并显示重新识别入口；`APP_VERSION` V1.3 → V1.4
- [x] V1.4 回归：`tests/return-slip-ocr-merge.test.mjs` 更新多日期回归并新增多日期多列继承、逐行日期型不填充断言；新增 `tests/return-slip-recovery.test.mjs`（2 项）；`tests/ui-regressions.test.mjs` 版本号更新为 V1.4；`npm test` 51 项全部通过；`type:check:client`、`type:check:server`、`oxlint`、`stylelint` 与 Nest/Vite 生产构建通过；离线模拟真实数据：344_2 的 149 条中 129 条缺日期 → 0 条（列1–2 12-03、列3–4 12-04、列5–7 12-05），346_2 112 → 0，343_2 与 348_2 保持原样不乱填
- [x] V1.4 本地隔离妙搭真实 AI 端到端：`微信图片_20261218093610_344_2.jpg` 本次耗时 00:45 提取 149 条（七列 26/25/25/20/25/25/3），全部带日期（12-03×51、12-04×45、12-05×53），148 已确认可导出 / 1 待复核 / 0 已忽略，0 条「日期缺失」
- [x] V1.4 云端发布并在线验证（commit `e32e745`，Release `7720567526790991155`，`finished`，`error_logs=[]`，上线后页面版本 `V1.4`）：344_2 重新识别耗时 02:24，由 128 条恢复为 149 条（七列 26/25/25/20/25/25/3，149 已确认可导出 / 0 待复核 / 0 忽略、0 条日期缺失，日期 12-03×51、12-04×45、12-05×53）；338_2 的中断卡片在页面加载时自动恢复为「识别失败·上次识别被中断…」可重试，重新识别耗时 01:31 恢复 162 条（160 已确认 / 2 待复核、0 缺日期）；346_2 重新识别耗时 01:00 得 145 条（144 已确认 / 1 待复核，日期 12-10×92、12-12×53）；343_2 重新识别 83 条不变（分段日期型不自动填日期，本次模型带出 16 条日期，其余 67 条待人工点选日期）；348_2 旧结果 89 条经查无人工修改、各列纵向覆盖完整未重识；线上地址 https://vo7zyfrtmh.feishuapp.com/app/app_17m5pnsfken

### Allowed Scope

- 当前工作区 `D:\New project\inputexcel` 内所有项目文件。
- 妙搭项目 `.tmp\miaoda-app` 与其线上发布流程。
- 当前用户的 Windows 登录自动启动计划任务。

### Out of Scope

- 修改淘宝后台、WPS 原始工作簿或任何外部生产系统。
- 多用户权限、自动训练或微调手写模型、ERP 对接。
- 在人工校对的 `label_text` 完成前，把 OCR 预填当作训练真值或用于准确率验收。
- 在缺少至少 300 条真实人工标注记录时宣称真实手写准确率达标。

### Status

COMPLETED（V1.9 妙搭云端已发布并在线验证：commit `d36602f`，Release `7720988059181321469`，`finished`、`error_logs=[]`。Prompt 改为逐格识别，`m` 只保留纯型号，无等号按数量 `-1`，有等号取等号后数字，`2+1`/`2+1+1` 先求和；相邻型号不再配对或作为数量，bbox 只框当前格。客户端 `resolveModelQuantity` 在 OCR 建档与带内收尾前兜底拆分内嵌等号、修复千位数级型号误当数量。云端 `npm test` 72 项、`type:check`、`oxlint`、`stylelint`、Nest/Vite 生产构建通过。线上真实接口对 `350_2` 局部行带返回 46 条、0 个重叠框、框宽 30–60/1000，`80031`/`6330` 为 `-1`、`999=2` 为 `-2`、`557=2+1` 为 `-3`、`6687` 为 `-7`、`26816` 为 `-5`；线上复核页 112 个识别框背景透明，未选中 1px、选中 2px，最大框宽 9% 原图。`scripts/verify.ps1` 通过。）

COMPLETED（销售清单新记录方式分析/训练：6 张 2026-12-19 销售清单照片完成转正、四角校准、宽列拆两列与 OCR 预填，输出 `data/training/sales_lists_20261219`（6 张图、1272 网格单元、793 个非空单格候选、736 条 OCR 预填，`label_text` 全部为空，表头/合计混入 0）；与旧数据集对比写入 `docs/SALES_LIST_DATASET_20261219.md`（旧 988 候选/946 OCR/含等号 340，新 793/736/27，新格式 OCR 非空不含等号占 96.3%）；`modules/data_parser.py` 实现无等号型号默认数量 1、`2+1` 加法数量按总和取负；`scripts/import_training_images.py` 新增 `--layout sales-list`；`tests/test_parser.py` 77 项、`tests/test_training_dataset.py` 8 项通过；妙搭云端 Prompt/客户端解析兜底同步规则（后续在 V1.9 提交 `d36602f` 并发布，云端 `npm test` 72 项、`type:check`、`oxlint`、`stylelint`、Nest/Vite 生产构建通过）；`scripts/verify.ps1` 通过。）

COMPLETED（Windows 自动启动修复：新增开机 S4U 任务 `HandwritingReturnSlipApp-Boot`（AtStartup、15 秒延迟、无浏览器）与登录任务 `HandwritingReturnSlipApp`（AtLogOn、10 秒延迟、打开浏览器），均配置失败重试 3 次/1 分钟；实测开机任务在会话 0 拉起 Streamlit、任务结束后服务存活且健康检查 200，登录任务在服务已运行时只打开浏览器、冷启动时在会话 1 拉起服务；临时任务名安装/卸载清理通过；`scripts/verify.ps1` 通过。）

COMPLETED（V1.8 妙搭云端已发布并在线验证：Release `7720637659698580713`（commit `be6c944`，`finished`、`error_logs=[]`），线上页面版本 `V1.8`。移除独立“导出明细”页 `ExportPage`、`/export` 路由、侧栏“导出明细”入口与导出历史列表，并清理上传页“直接导出 Excel”和识别结果页“去导出 Excel”两处指向旧页的死链接；上传页已完成图片卡片“导出明细 Excel”与识别结果页“直接导出 Excel”保持不变，识别、复核、导出逻辑与 IndexedDB 结构未改动。线上验证：版本徽标 `V1.8`，导航仅“上传识别 / 识别结果”，页面无任何 `/export` 链接，访问 `/export` 显示“页面不存在”，上传卡片直导入口仍可用。`npm test` 67 项、`type:check`、`oxlint`、`stylelint`、Nest/Vite 生产构建及根目录 `scripts/verify.ps1`（168 项 Python 测试）全部通过。）

COMPLETED（V1.7 妙搭云端已发布并在线验证：Release `7720634815725554903`（commit `09ed4aa`，`finished`、`error_logs=[]`），线上页面版本 `V1.7`。待确认记录识别框改为红色空心线（已确认保持蓝色、选中加粗），上传页已完成卡片直接提供“导出明细 Excel”，无需先进入异常复核；Excel 导出改为全部有效记录按原稿列优先扫描顺序排列，待确认记录穿插在扫描原位而非集中到末尾，连续相同日期仍合并单元格并随行嵌入核对图片。线上 346_2 实测导出 145 条（144 已确认 + 1 待确认），Excel 型号顺序与复核页 145/145 完全一致，待确认 `300721` 位于第 141 行、夹在第 140 行 `90112` 与第 142 行 `89088` 之间。`npm test` 66 项、`type:check`、`oxlint`、`stylelint`、Nest/Vite 生产构建及根目录 `scripts/verify.ps1`（168 项 Python 测试）全部通过。）

COMPLETED（V1.5 妙搭云端已发布并在线验证：Release `7720628596133514480`（commit `b759f1e`，`finished`、`error_logs=[]`），线上页面版本 `V1.5`。导出 Excel 改为“日期 / 型号 / 数量 / 状态 / 说明 / 核对图片”六列：已确认记录在前并按日期合并连续单元格，待确认记录在后并标出原因，核对图片列嵌入按 bbox 裁剪的手写区域图片；复核页无需先完成复核即可直接导出当前单据。线上 338_2 导出 161 条（全部已确认、0 张图片）；348_2 导出 89 条（10 已确认 + 79 待确认、79 张嵌入图片，F12:F90），文件 4.17 MB；导出明细页显示 627 条可导出（479 已确认 + 148 待确认）。`npm test` 60 项、`type:check`、`oxlint`、`stylelint`、Nest/Vite 生产构建及根目录 `scripts/verify.ps1`（168 项 Python 测试）全部通过。）

COMPLETED（V1.4 云端已发布并在线验证，Release `7720567526790991155`（commit `e32e745`，`finished`、`error_logs=[]`），线上页面版本 `V1.4`：多日期多列单据日期改为按带日期锚点列簇继承（同列唯一日期向该列及右侧未标注列延续、距离 ≤ 220；同列混有多种日期且这样的列 ≥ 2 时判为分段/逐行日期型、不自动填写）；修复「重新识别」被刷新/关闭中断后图片永久停在「处理中」无法重试——上传页加载时把遗留 `processing` 图片标记为 `failed` 并提示重新识别。线上验证：344_2「重新识别」由 128 条恢复为 149 条（149 已确认 / 0 待复核、0 条缺日期，12-03×51 / 12-04×45 / 12-05×53）；338_2 中断卡片自动恢复并可重识，恢复 162 条（160 已确认 / 2 待复核）；346_2 重新识别 145 条全部带日期（12-10×92 / 12-12×53）；343_2 重识 83 条不变（分段日期型 67 条待人工点选）；348_2 保持 89 条。代码：`return-slip-ocr-merge.ts`（`propagateColumnDates` 列簇归属）、`return-slip-recovery.ts`（`recoverInterruptedImages`）、`UploadPage.tsx` 启动恢复、`APP_VERSION` V1.4；`npm test` 51 项、`type:check:client`、`type:check:server`、`oxlint`、`stylelint` 与 Nest/Vite 生产构建通过；根目录 `scripts/verify.ps1` 退出码 0；真实手写准确率和模型微调见后续事项）

### Potential Follow-ups

- 对 `data/training/sales_lists_20261219` 的 793 个候选逐条人工校对，写入 `label_text` 并标 `verified`；斜线、涂改和错裁标 `ignore`。
- 人工核对销售清单 6 张图的日期列组归属（001 三组日期、005 顶部被裁切日期、006 备注列），再决定是否在运行链路自动继承。
- 本地 Streamlit 运行链路目前仍按印刷网格整格 OCR；如需支持销售清单“宽列两列手写”的在线识别，需单独改为 sales-list 版式并验证。
- 使用真实手写图片和至少 300 条人工标注记录验证日期、型号、数量准确率并校准阈值。
- 对 `data/training/return_slips_20261218` 的 988 个候选单格逐条人工校对，处理跨列、跨边线或重复碎片并标记 `ignore`，把确认结果写入 `label_text`。
- 人工标注规模达到要求后，再基于已核对数据评估是否微调专用手写识别模型。
- 如真实手写样本的型号完整识别率不足 95%，通过 `OCRBackend` 接入专用手写识别模型或微调模型。
- 若真实单据存在非规则多行多列表格，使用真实样本扩充表格检测回归测试。
