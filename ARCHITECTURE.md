# ARCHITECTURE.md

## 架构定位

Windows 本地单机 Python 应用：Streamlit 提供本地操作界面，OpenCV 负责图片预处理和表格切割，OCR 后端负责单元格文字识别，SQLite 保存业务数据，OpenPyXL 生成“日期、型号、数量”三列的退货明细工作簿（不含单价）。正常记录自动确认，仅异常记录进入人工复核；所有数据保存在本机，不访问云端服务。

## 技术栈（已锁定）

| 层 | 技术 | 说明 |
| --- | --- | --- |
| 运行环境 | Python 3.12（Windows） | 用户本机已安装 Python 3.12 |
| 本地界面 | Streamlit 1.46 | `st.navigation` 多页面应用 |
| 图像处理 | OpenCV + NumPy + Pillow | Unicode 路径安全读写、透视/倾斜矫正、表格线检测、单元格切割 |
| OCR 基线 | RapidOCR（`rapidocr-onnxruntime`，PP-OCR ONNX 模型） | 默认后端；通过统一 `OCRBackend` 接口可替换为 PaddleOCR 或专用手写模型 |
| OCR 可选 | PaddleOCR | 仅在用户环境已安装时可用，不强制安装 PaddlePaddle |
| 数据处理 | Pandas + OpenPyXL | Excel 明细生成、兼容旧数据读取 |
| 存储 | SQLite3（标准库） | 本地数据库 `data/database.db` |
| 测试 | pytest | 单元测试 + 合成图片端到端测试 |
| 验证 | PowerShell 7 `scripts/verify.ps1` | 基线检查 + 编译 + pytest |

不引入云端 API、消息队列、前端构建链或额外数据库。

## 目录结构

```text
inputexcel/
├─ app.py                      # Streamlit 入口，st.navigation 路由
├─ config.py                   # Settings、路径、阈值、环境变量
├─ storage.py                  # SQLite 建表与 CRUD
├─ pipeline.py                 # 图片识别编排、自动确认、异常复核与导出工作流
├─ requirements.txt
├─ modules/
│  ├─ image_process.py         # 读取/保存、哈希、透视/倾斜矫正、增强、清晰度评估
│  ├─ table_detect.py          # 轨迹网格线检测、局部修复擦线、网格单元格裁切与叠加图
│  ├─ inspection.py            # 检测元数据存档、调试重建、单元格/修正信息汇总与 OCR 结果图
│  ├─ handwriting_ocr.py       # OCRBackend 接口、RapidOCR/PaddleOCR 后端、单元格预处理
│  ├─ date_parser.py           # 日期提取、格式规范化与表格日期归属
│  ├─ data_parser.py           # 型号=数量解析、多记录、忽略规则、日期/型号/数量字段校验
│  ├─ price_match.py           # 旧库兼容：店铺名称规范化，不再参与当前流程
│  ├─ excel_export.py          # 导出前检查、日期/型号/数量三列表格生成（单店/多店）
│  └─ evaluation.py            # 标注集指标计算（P1）
├─ pages/
│  ├─ upload.py                # 上传、自动识别与自动确认页
│  ├─ review.py                # 异常复核页（日期、型号和数量，列优先顺序）
│  ├─ debug.py                 # 图片检测调试页（A 原图 / B 表格边界 / C 单元格切割 / D OCR 结果）
│  └─ export.py                # Excel 导出页（跳过待复核记录）
├─ data/
│  ├─ database.db              # 运行时生成，已加入 .gitignore
│  └─ training/                # 本地训练数据集输出（待人工校对）
├─ uploads/                    # 原图，运行时写入
├─ processed/                  # 预处理图、单元格图、定位叠加图
├─ exports/                    # 导出的 Excel
├─ samples/                    # 合成演示单据
├─ scripts/
│  ├─ agent-preflight.ps1
│  ├─ verify.ps1
│  ├─ start-app.ps1            # 后台启动、健康检查和可选打开浏览器
│  ├─ install-autostart.ps1    # 安装 Windows 开机服务 + 登录自动启动任务
│  ├─ uninstall-autostart.ps1
│  ├─ generate_demo_data.py
│  ├─ import_training_images.py # 原图导入、矫正、网格裁切、OCR 预填与数据集清单
│  ├─ training_calibrations.json # 12 张训练图片的表格四角校准（按原图 SHA-256）
│  └─ evaluate.py
├─ tests/
└─ docs/
   ├─ HARNESS.md
   └─ EVALUATION.md
```

## 分层与依赖方向

```text
app.py / pages/*
      ↓
pipeline.py + storage.py
      ↓
modules/*（纯业务/图像/IO 函数）
```

- `modules/*` 不导入 Streamlit，不直接依赖全局数据库连接，便于单元测试。
- `storage.py` 只依赖标准库和 `config.py`，不实现 OCR 或复核规则。
- `pipeline.py` 组合各模块，负责事务边界和状态转换。
- `pages/*` 只做展示、收集输入和调用 `pipeline.py` / `storage.py`。
- 禁止页面直接写 SQL；页面通过 `storage.py` 访问数据。

## 数据流

```text
上传图片
  → 校验格式/大小/清晰度提示 → SHA-256 去重 → 保存 uploads/ 原图 → images 记录
  → image_process: 透视矫正 → 倾斜矫正 → 灰度/CLAHE/去噪 → processed/ 预处理图
  → table_detect: 提取横竖线 → 最大网格连通域（限制表格有效区域）→ 自由区域连通域 → 单元格坐标/裁剪图 → 仅空心单元格边界框与元数据存档
  → storage.cells: 保存 cell_id / 行列 / 坐标 / 裁切图 / OCR 文本 / 置信度 / is_empty
  → handwriting_ocr: 逐单元格识别（空白格跳过，低置信度原图回退）
  → data_parser: 解析型号=数量、多条记录、忽略斜线/汇总行
  → date_parser: 关联表头/左侧日期列并规范化短日期
  → 字段与置信度校验：日期/型号/数量完整且 ≥0.90 → confirmed；否则 → needs_review
  → 异常复核（仅 needs_review：修改日期/型号/数量后一次确认，或忽略/删除/补录）
  → excel_export: 跳过 needs_review / ignored，检查字段和同图重复
  → 新三列工作簿 → exports/ + export_logs
```

## 离线训练数据准备

```text
指定原图或目录
  → 原图复制 + SHA-256 记录
  → EXIF 转正
  → 校准四角 / 自动检测四角
  → 透视矫正
  → 轨迹网格检测
  → 生成 rectified / clean / overlay
  → 按版式裁切（grid 单格；sales-list 宽格拆两列、跳过表头合计行）
  → 提取有效墨迹并紧裁
  → 可选 RapidOCR 预填
  → manifest.json / annotations.csv / annotations.jsonl / splits.json
```

- 训练数据脚本为 `scripts/import_training_images.py`，支持 `--layout grid`（默认）与 `--layout sales-list`（销售清单：宽列拆两列、只保留有记录的后序列、必要时保留备注列）。校准输入为 `scripts/training_calibrations.json`（旧 6 张退货网格 + 新 6 张销售清单）。
- 数据集输出到 `data/training/<dataset_name>/`，包含 `raw/`、`images/`、`rectified/`、`overlays/`、`cells/` 与标注清单。
- `label_text` 默认留空，`ocr_text` 只是预填建议；人类确认前，`label_status` 保持 `needs_label` 或 `needs_review`，不得用于模型微调或准确率验收。
- `splits.json` 按整页划分 train / validation / test，避免同一页面的裁剪同时进入不同集合。
- 已有数据集：`data/training/return_slips_20261218`（旧 6 张网格退货单）、`data/training/sales_lists_20261219`（新 6 张销售清单）；分析见 `docs/SALES_LIST_DATASET_20261219.md`。

## 核心数据契约

### images

`id, image_path, image_hash(UNIQUE), upload_time, original_filename, processed_path, shop, status, width, height, blur_score, warnings(JSON), error_message, processed_time`

- 原图路径写入后不再修改。
- `status`: `uploaded / processed / failed`。

### cells

`id, image_id, cell_id, date, row_index, col_index, row_span, col_span, coordinates(JSON), cell_path, raw_text, confidence, is_header`

- 同一图片内 `cell_id` 唯一；保存空白单元格以便追溯。
- `coordinates = [x1, y1, x2, y2]`，对应预处理图坐标。

### recognition

`id, image_id, cell_id, date(YYYY-MM-DD), model, quantity, price, price_source, raw_text, confidence, coordinates(JSON), cell_path, row_index, col_index, sub_index, status, issues(JSON), is_deleted, created_time, updated_time`

- `quantity`: 退货为负数，非 0 整数。
- 当前流程写入并读取 `date`、`model`、`quantity`、`confidence`、`status`；`price`、`price_source` 为旧库兼容字段，不参与当前识别、复核或导出。
- `status`: `needs_review`（需复核）、`confirmed`（已确认）、`ignored`（已忽略/软删除）；旧数据中的 `pending` 在启动迁移和导出预检中按完整高置信度规则处理。
- `is_deleted=1` 表示已删除，所有查询/导出排除。
- `issues`: 人类可读问题列表（缺少日期、缺少型号/数量、数量非负、低置信度等）。

### products

`id, shop, model, price, effective_date`

- 仅保留旧数据库兼容；当前版本不读取、不展示、不匹配、不导出价格。

### corrections

`id, recognition_id, field, original_value, corrected_value, action, correction_time`

- `action`: `edit / add / delete / confirm / ignore / status_change`。
- 永久追加，不更新历史行。

### export_logs

`id, export_path, export_time, record_count, shop, filename`

## 状态机

```text
新识别记录
  ├─ 日期、型号和数量完整有效且置信度 ≥ 90% → confirmed（自动确认）
  └─ 低置信度 / 缺少或无效日期、型号、数量 → needs_review

needs_review
  ├─ 人工编辑日期/型号/数量并“确认并保存” → confirmed
  ├─ 忽略 → ignored
  └─ 删除 → is_deleted=1, status=ignored

confirmed
  ├─ 再次编辑保存 → 字段有效时保持/回到 confirmed，否则 needs_review
  └─ 导出 → 仅导出 confirmed 且字段有效；needs_review 自动跳过；同图重复阻止导出
```

## 文件与数据所有权

- `data/database.db`：运行时状态；通过 `RETURN_APP_DB_PATH` 可覆盖。
- `data/products.xlsx`（如存在）：旧版兼容文件，当前流程不读取。
- `uploads/`：原图；不覆盖同名文件，重名时追加唯一前缀/时间戳。
- `processed/`：可再生成的中间结果和单元格图。
- `data/training/`：待人工校对的训练数据集；与运行时 SQLite 数据相互独立。
- `exports/`：新文件；若目标文件名存在则追加 `_2`、`_3`，绝不覆盖已有文件。
- 测试使用临时目录和临时数据库，不接触生产数据。

## 配置

见 `.env.example`。环境变量：

- `RETURN_APP_DB_PATH`
- `RETURN_APP_UPLOAD_DIR`
- `RETURN_APP_PROCESSED_DIR`
- `RETURN_APP_EXPORTS_DIR`
- `RETURN_APP_OCR_BACKEND`（`rapidocr` / `paddleocr` / `auto`）
- `RETURN_APP_HIGH_CONFIDENCE`（默认 `0.98`）
- `RETURN_APP_MEDIUM_CONFIDENCE`（默认 `0.90`，自动确认阈值）
- `RETURN_APP_MAX_UPLOAD_MB`（默认 `20`）
- 旧版环境变量 `RETURN_APP_PRODUCTS_FILE` 仍可解析但不影响当前流程；`RETURN_APP_DEFAULT_YEAR` 用于给缺少年份的短日期补年份。

## 安全与隐私

- 全部本地处理，不上传图片或数据。
- 不在代码、日志、文档或数据库默认值中保存密钥。
- 用户上传文件按白名单后缀和可解码性校验；导出文件名过滤 Windows 非法字符。
