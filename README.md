# 手写货号识别与退货明细自动录入系统 V1.10

一个在 Windows 本地运行的手写退货单处理工具：上传手机拍摄的手写记录图片，经过预处理与表格切割，识别并导出“日期、型号、数量”（不包含单价）。字段完整且把握充足的记录自动确认，仅少量待复核记录需要人工处理。

核心流程：**上传图片 → 自动识别 → 待确认红框提示 → 直接导出 Excel（复核可选）**

## 核心能力

- 图片上传：JPG/JPEG/PNG 批量上传，保存原图，SHA-256 检测重复图片。
- 图片处理：透视矫正、倾斜矫正、灰度/对比度增强、去噪、表格线与单元格检测；原图始终只读保留。
- 识别解析：提取日期、型号和数量，支持 `型号=数量`、数量加法（如 `557=2+1` 记数量 `-3`）、只有型号没有等号时数量按 1 计（记 `-1`）、多记录解析、负数转换、日期列/表头归属、斜线与汇总数字排除；日期可识别也可手工补填。
- 自动确认：有效日期、型号和数量、置信度不低于阈值的记录直接进入可导出状态，不再要求批量确认。
- 异常复核：只处理低置信度或字段不完整的记录；对照原图后一次点击“确认并保存”即可，也可修改日期/型号/数量、忽略、删除、恢复或补录。
- 检测框显示：正式页面只显示空心细线的单元格边界框（每格一框，限制在表格有效区域内，不覆盖文字）；OCR 识别文字标签仅在“检测调试”页显示。
- Excel 导出：本地 Python 版字段为 `日期 / 型号 / 数量`，待复核记录自动跳过，支持单店文件与多店多工作表；妙搭云端 V1.10 扩展为 `日期 / 型号 / 数量 / 状态 / 说明 / 核对图片` 六列，全部有效记录按原稿列优先扫描顺序从上到下、再从左到右下一列排列，待确认内容穿插在扫描原位并附手写区域图片，无需先复核也能从已完成图片卡片或识别结果页直接导出。日期写为可排序的 Excel 日期并显示为“12月10日”，不导出单价。
- 本地留痕：SQLite 保存图片、单元格、识别结果、修正历史和导出日志。

## 环境与安装

- Windows 10/11
- Python 3.12
- 依赖见 `requirements.txt`：Streamlit、OpenCV、NumPy、Pillow、RapidOCR（ONNX Runtime）、Pandas、OpenPyXL、pytest。

```powershell
cd "D:\New project\inputexcel"
C:\Python312\python.exe -m pip install -r requirements.txt
```

默认 OCR 后端为 RapidOCR（PP-OCR ONNX 模型），不需要安装 PaddlePaddle。若本机已自行安装 PaddleOCR/PaddlePaddle，可通过环境变量切换：

```powershell
$env:RETURN_APP_OCR_BACKEND = "paddleocr"  # rapidocr / paddleocr / auto
```

其他配置项及其默认值见 `.env.example`。

## 启动

```powershell
cd "D:\New project\inputexcel"
.\scripts\start-app.ps1 -OpenBrowser
```

脚本会后台启动 Streamlit、等待健康检查通过后再打开 `http://127.0.0.1:8501`，日志写入 `logs/`。

### 电脑重启后自动启动

本机已注册两个计划任务：

- `HandwritingReturnSlipApp-Boot`：开机后延迟 15 秒以 S4U 方式在后台启动本地 Streamlit 服务（无需先登录 Windows，监听 `127.0.0.1:8501`）。
- `HandwritingReturnSlipApp`：登录 Windows 后延迟 10 秒检查服务健康状态，必要时启动服务并打开 `http://127.0.0.1:8501`；服务已由开机任务启动时只打开浏览器。

两个任务均设置为失败后每隔 1 分钟自动重试，最多 3 次，电池供电时也允许启动。启动日志写入 `logs/app-start.log`。

```powershell
# 重新安装或修复自动启动任务（同时注册开机任务与登录任务）
.\scripts\install-autostart.ps1

# 立即演练两个计划任务
Start-ScheduledTask -TaskName HandwritingReturnSlipApp-Boot
Start-ScheduledTask -TaskName HandwritingReturnSlipApp

# 查看任务和启动日志
Get-ScheduledTask -TaskName 'HandwritingReturnSlipApp*'
Get-Content .\logs\app-start.log -Tail 20

# 取消自动启动（同时移除两个任务）
.\scripts\uninstall-autostart.ps1
```

## 使用说明

1. **上传与识别**：选择店铺，上传一张或多张手写退货单图片，点击“上传并开始识别”。重复图片会提示并跳过。
2. **识别结果（可选复核）**：完整记录已自动确认，待确认记录用红色空心框标出，已确认框保持蓝色，选中框加粗。不需要先做异常复核，可直接导出；如需修正，左侧查看原图、定位图和单元格放大图，右侧修改日期、型号或数量后点击一次“确认并保存”。可忽略、软删除、恢复或手动补录遗漏记录。
3. **导出 Excel**：本地 Python 版可直接选择店铺导出或全部店铺合并工作簿导出，本地 Python 版待复核记录会自动跳过。妙搭云端 V1.9 的已完成图片卡片可直接点“导出明细 Excel”，记录按原稿列优先扫描顺序排列，待确认行穿插在对应扫描位置而不是集中到末尾，状态列标记原因并在“核对图片”列嵌入对应手写区域裁剪图；识别结果页也可直接导出当前单据。妙搭云端已移除独立“导出明细”页与导出历史列表，导出统一在卡片或识别结果页完成。已忽略/软删除记录不导出，同图已确认重复记录仍会阻止导出。
4. **检测调试**：按 A 原始图片 → B 表格边界图 → C 单元格切割图 → D OCR 识别结果逐段检查；选择任意单元格可查看编号、行列、坐标、是否空白、裁切图、原图定位、OCR 原始文本、置信度与人工修正结果。

## 数据与文件

```text
data/database.db      运行时 SQLite（已 gitignore）
uploads/              原图（只读保留）
processed/            预处理图、单元格边界图（image_N_grid.png）、检测元数据（image_N_detection.json）、单元格裁剪图
exports/              Excel 导出文件，不覆盖已有文件
data/training/        待人工校对的训练数据集（按数据集名分目录）
logs/                 自动启动与 Streamlit 运行日志
```

SQLite 表：`images`、`cells`、`recognition`、`corrections`、`export_logs`（旧版数据库中的 `products` 表保留兼容，但当前流程不再使用）。删除记录为软删除，修正历史只追加不覆盖。

## 训练数据准备

`scripts/import_training_images.py` 可把手机拍摄的手写退货单转换为待人工校对的单格训练数据集。当前已生成 `data/training/return_slips_20261218`：

- 6 张原图，全部完成透视矫正与 25 行 × 8 列网格检测。
- 1200 个网格单元格，导出 988 个非空单格候选；其中 946 个有 OCR 预填。
- 每页输出原图副本、EXIF 转正图、透视矫正图、擦线图、网格叠加图和单格裁图。
- `annotations.csv` / `annotations.jsonl` 中 `ocr_text` 只是预填建议，`label_text` 保持为空；人工校对后再改为 `verified`。
- `splits.json` 按整页划分 train / validation / test，避免同页泄漏。

重新生成（请先确认目标目录不存在或已备份）：

```powershell
$images = Get-ChildItem -LiteralPath 'C:\Users\Administrator\Desktop\1' -Filter '微信图片_20261218*.jpg' |
    Sort-Object Name | ForEach-Object { $_.FullName }
C:\Python312\python.exe scripts\import_training_images.py `
    --images @images `
    --output-dir 'data\training\return_slips_20261218' `
    --dataset-name 'return_slips_20261218' `
    --calibrations 'scripts\training_calibrations.json'
```

加 `--no-ocr` 可跳过 OCR 预填。训练数据目录是待校对资产，不等于已标注真值；在完成人工校对前不得直接用于模型微调或准确率验收。

当前另有 2026-12-19 的 6 张“销售清单”版式新记录数据，输出至 `data/training/sales_lists_20261219`：

- 6 张原图（EXIF 转正后 4284×5712），1272 个网格单元，793 个非空单格候选；736 个有 OCR 预填，57 个空白。
- OCR 非空中 27 个含等号（3.7%）、709 个不含等号（96.3%）、5 个含 `+`；因此“无等号默认数量 1”和数量加法是这批数据的主要格式。
- 印刷“序号 + 名称及规格”宽格按墨迹空隙拆成两列手写记录；006 的备注列也保留为记录列；表头与合计行已跳过，裁切保留边距。
- `label_text` 仍全部为空，OCR 预填不能作为训练真值；新旧格式对比、逐图统计与日期列组观察见 `docs/SALES_LIST_DATASET_20261219.md`。

生成销售清单版式数据集（`--layout sales-list`）：

```powershell
$images = Get-ChildItem -LiteralPath 'C:\Users\Administrator\Desktop\2' -Filter '微信图片_20261219*.jpg' |
    Sort-Object Name | ForEach-Object { $_.FullName }
C:\Python312\python.exe scripts\import_training_images.py `
    --images @images `
    --output-dir 'data\training\sales_lists_20261219' `
    --dataset-name 'sales_lists_20261219' `
    --calibrations 'scripts\training_calibrations.json' `
    --layout sales-list
```

## 测试与验收

```powershell
# 项目统一验收（基线、PowerShell 语法、Python 编译、pytest）
.\scripts\verify.ps1

# 仅运行测试
C:\Python312\python.exe -m pytest -q

# 用合成演示单据验证日期、型号、数量解析与评估流程
C:\Python312\python.exe scripts\evaluate.py --manifest samples\demo_ground_truth.json
```

`samples/demo_slip.png` 是合成演示图，评估结果为 100% 只说明流程正确，**不代表真实手写准确率**。真实样张与目标台账见 `samples/real/`，其说明见 `samples/real/README.md`，标注集格式见 `docs/EVALUATION.md`。

## 准确率边界

- 普通 OCR 不等于手写识别；真实手写货号（尤其数字连笔、涂改、密集表格）存在错读风险。
- 货号 ≥95%、数量 ≥98% 是验收目标，当前尚未用至少 300 条人工标注的真实手写记录完成验收，不能宣称已达标。
- 正常记录会自动确认；本地 Python 版待复核记录不会进入 Excel，妙搭云端 V1.10 待确认记录会按原扫描位置穿插随表导出并附核对图片。导出前仍建议抽查原图，防止高置信度误读。
- 如需进一步提升真实手写准确率，可通过 `modules/handwriting_ocr.py` 的 `BaseOCRBackend` 接口接入专用手写识别模型，再用真实标注集校准置信度阈值。

## 妙搭云端版本

项目另附妙搭全栈云端版（目录 `.tmp/miaoda-app`，App ID `app_17m5pnsfken`）：浏览器端完成上传、识别、可选复核和导出，数据保存在当前浏览器 IndexedDB。页面标题旁显示当前版本号 `V1.10`。侧栏仅保留“上传识别”与“识别结果”两个入口，原独立“导出明细”页（含导出范围选择与导出历史列表）已移除，访问 `/export` 显示页面不存在；导出统一从上传页已完成图片卡片或识别结果页直接发起。

上传完成后，每张已完成图片卡片直接提供“导出明细 Excel”，无需先进入异常复核；待确认记录在识别结果原图上显示为红色空心细线框，已确认记录保持蓝色，选中框加粗且不遮挡笔迹。手写识别提取日期、型号和数量，不提取单价；识别漏项可在复核页手动补录。复核页与补录弹窗的日期改为日历点选（补录时仍自动预填有效日期，可再点选修改），不再手工输入。上传后显示本次处理总进度条、逐张处理阶段与进度条，以及已用时间/本次耗时。竖版长图按横向墨迹投影切成互不重叠的行带（每带约 450–1100px），每行笔迹只送入模型一次；行带识别失败时只在墨迹最少行继续不重叠二分（最大深度 4，最小带高随图片宽度自适应 `max(120, min(360, round(width × 0.12)))`，约 120–360px），从结构上消除跨带重复框和重复记录；下半部行带缺失的日期会按列横向位置继承同列已有记录的日期（单日期整单继承；多日期时先按带日期锚点的列簇归属：同列唯一日期向该列全部未写日期记录及右侧未标注列延续、距离 ≤ 220 才继承，若同列混有多种日期且这样的列 ≥ 2 则判为逐行日期登记型单据、不自动填写日期）。复核页固定原图窗口，缩放控件直接位于“原始手写单据”卡片内，不再另开弹窗；支持 100%–260% 原位缩放（默认 100%，每次 ±20%）和还原，放大后可用鼠标拖动或触屏左右、上下滑动查看局部，右侧记录列表随页面滚动；日期、型号、数量完整且把握达到 75% 的记录自动确认，缺字段、识别冲突或把握低于 75% 的记录才进入待确认。

V1.10 将放大查看直接并入“原始手写单据”卡片：原图原位缩放，默认 100%，可通过“缩小 / 放大 / 还原 100%”控制 100%–260%；放大后支持鼠标按住拖动平移、触屏左右/上下滑动和键盘方向键平移。拖动不会误触识别框，识别框点击定位、键盘聚焦、删除与忽略行为保持不变，IndexedDB、SQLite 与识别数据不变。

V1.9 修复“销售清单”多列手写被成对误读的问题：每个手写格独立生成一条记录，同一行左右相邻的两个型号不会合并进同一个框或互相当作数量；`m` 只保留纯型号，无等号按数量 1 计（`-1`），`型号=数量` 取等号后的数字，`2+1`/`2+1+1` 等加法先求和；客户端同时兜底拆分 `m` 中内嵌的 `=数量`，并避免把千位数级型号当数量。识别框为透明背景的空心外沿轮廓，未选中 1px、选中 2px 琥珀色，不遮挡笔迹。

云端导出工作簿共六列（日期 / 型号 / 数量 / 状态 / 说明 / 核对图片），全部有效记录按原稿列优先顺序排列（先从左上向下，再移到右侧下一列从上向下），待确认记录穿插在扫描原位而不是集中到末尾，连续相同日期合并日期单元格，最后一列嵌入对应手写区域裁剪图（缺少坐标时显示整张单据缩略图）；无需先逐条复核即可导出，复核页当前单据也可直接“直接导出 Excel”。忽略与软删除记录不导出。上传页每次打开会把上次因页面刷新/关闭而中断、仍停留在「处理中」的图片自动标记为「识别失败」并提示重新识别。该版本不使用本地 SQLite，与本地 Streamlit 版本相互独立。

已发布线上地址：<https://vo7zyfrtmh.feishuapp.com/app/app_17m5pnsfken>（需飞书登录；访问范围由妙搭应用可见范围/审批配置控制）。
