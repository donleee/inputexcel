from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st

from modules.image_process import make_annotated_image, make_zoom_crop, read_image
from modules.inspection import (
    build_cell_inspection_rows,
    detection_metadata_path,
    draw_ocr_result_overlay,
    load_detection_metadata,
    reconstruct_detection,
)
from modules.table_detect import (
    draw_cell_boundary_overlay,
    draw_table_boundary_overlay,
)
from storage import (
    get_image,
    list_cells,
    list_corrections,
    list_images,
    list_recognitions,
)
from ui_helpers import (
    bootstrap_page,
    confidence_text,
    format_quantity,
    image_status_label,
    status_label,
)


settings, _boot_info = bootstrap_page()
db_path = settings.db_path

st.title("🧪 图片检测调试")
st.caption(
    "按 A 原始图片 → B 表格边界 → C 单元格切割 → D OCR 结果逐段检查定位问题。"
    "正式复核页只显示空心单元格边界；识别文字标签仅在本调试页显示。"
)

images = list_images(db_path)
if not images:
    st.info("还没有上传任何图片。请先到“上传与识别”上传一张手写退货单。")
    if st.button("前往上传与识别", type="primary"):
        st.switch_page("pages/upload.py")
    st.stop()

image_ids = [int(item["id"]) for item in images]
image_map = {int(item["id"]): item for item in images}

if st.session_state.get("debug_image_select") not in image_ids:
    st.session_state["debug_image_select"] = image_ids[0]
selected_image_id = int(
    st.selectbox(
        "选择要调试的图片",
        options=image_ids,
        key="debug_image_select",
        format_func=lambda value: (
            f"#{value} · {image_map[value].get('original_filename') or '未命名'} · "
            f"{image_status_label(image_map[value].get('status'))}"
        ),
    )
)
image = get_image(db_path, selected_image_id)
if image is None:
    st.error("选中的图片不存在，请重新选择。")
    st.stop()

cells = list_cells(db_path, selected_image_id)
recognitions = list_recognitions(
    db_path,
    image_id=selected_image_id,
    include_deleted=True,
    include_ignored=True,
)
corrections = list_corrections(db_path, image_id=selected_image_id)
inspection_rows = build_cell_inspection_rows(cells, recognitions, corrections)

metadata_path = detection_metadata_path(settings.processed_dir, selected_image_id)
metadata = load_detection_metadata(metadata_path)
detection = reconstruct_detection(metadata, cells)

original_path = Path(image.get("image_path") or "")
processed_path = Path(image.get("processed_path") or image.get("image_path") or "")
original_image = None
processed_image = None
if original_path.exists():
    try:
        original_image = read_image(original_path)
    except Exception as exc:
        st.error(f"无法读取原始图片：{exc}")
if processed_path.exists():
    try:
        processed_image = read_image(processed_path)
    except Exception as exc:
        st.warning(f"无法读取预处理图片，将使用原始图片：{exc}")
        processed_image = original_image
else:
    processed_image = original_image

empty_cells = sum(1 for row in inspection_rows if row["is_empty"])
inked_cells = len(inspection_rows) - empty_cells
summary_cols = st.columns(5)
summary_cols[0].metric("图片状态", image_status_label(image.get("status")))
summary_cols[1].metric("单元格", len(inspection_rows))
summary_cols[2].metric("有笔迹单元格", inked_cells)
summary_cols[3].metric("空白单元格（跳过 OCR）", empty_cells)
summary_cols[4].metric("OCR 记录", len(recognitions))
if image.get("error_message"):
    st.error(f"识别异常：{image['error_message']}")
for warning in image.get("warnings") or []:
    st.warning(warning)

with st.expander("A · 原始图片", expanded=True):
    if original_image is not None:
        st.image(
            original_image,
            caption=(
                f"原始上传图片（只读保留）：{original_path.name} · "
                f"{original_image.shape[1]} × {original_image.shape[0]}"
            ),
            use_container_width=True,
        )
    else:
        st.info("原始图片文件不存在。")

with st.expander("B · 表格边界图", expanded=True):
    if detection is None or processed_image is None:
        st.info("暂无表格检测结果，无法显示表格边界。")
    else:
        boundary_overlay = draw_table_boundary_overlay(
            processed_image, detection
        )
        table_box_text = (
            f"{detection.table_box}"
            if detection.table_box is not None
            else "未检测到"
        )
        st.image(
            boundary_overlay,
            caption=(
                f"表格有效区域 table_box={table_box_text} · "
                f"竖线 {len(detection.x_lines)} 条 · "
                f"横线 {len(detection.y_lines)} 条 · "
                f"检测方法 {detection.method or '-'} · "
                f"元数据来源 {'检测存档' if metadata is not None else '旧数据重建'}"
            ),
            use_container_width=True,
        )
        if metadata is not None:
            st.caption(
                "透视矫正："
                f"{'已应用' if metadata.get('perspective_applied') else '未应用'} · "
                f"倾斜矫正：{float(metadata.get('skew_angle') or 0.0):+.2f}° · "
                f"检测时间：{metadata.get('generated_at') or '-'}"
            )
        if detection.reason:
            st.warning(f"检测说明：{detection.reason}")

with st.expander("C · 单元格切割图", expanded=True):
    if processed_image is None or detection is None or not inspection_rows:
        st.info("暂无单元格切割结果。")
    else:
        row_by_cell = {row["cell_id"]: row for row in inspection_rows}
        cell_ids = [row["cell_id"] for row in inspection_rows]
        if st.session_state.get("debug_cell_select") not in cell_ids:
            st.session_state["debug_cell_select"] = cell_ids[0]
        selected_cell_id = st.selectbox(
            "选择单元格（点击查看原图、裁切图与 OCR 结果）",
            options=cell_ids,
            key="debug_cell_select",
            format_func=lambda value: (
                f"{value} · r{row_by_cell[value]['row_index']}"
                f"c{row_by_cell[value]['column_index']} · "
                f"{'空白' if row_by_cell[value]['is_empty'] else '有笔迹'} · "
                f"{row_by_cell[value]['raw_text'].strip() or '（无文本）'}"
            ),
        )
        selected_row = row_by_cell[selected_cell_id]
        cell_overlay = draw_cell_boundary_overlay(
            processed_image,
            detection,
            show_cell_ids=True,
            selected_cell_id=selected_cell_id,
            empty_cell_ids={
                row["cell_id"] for row in inspection_rows if row["is_empty"]
            },
        )
        st.image(
            cell_overlay,
            caption=(
                "单元格切割边界：每个单元格一个空心框，灰色为空白单元格，"
                f"琥珀色为当前选中单元格 {selected_cell_id}"
            ),
            use_container_width=True,
        )
        st.dataframe(
            [
                {
                    "单元格编号": row["cell_id"],
                    "行": row["row_index"],
                    "列": row["column_index"],
                    "x": row["x"],
                    "y": row["y"],
                    "width": row["width"],
                    "height": row["height"],
                    "空白": "是" if row["is_empty"] else "否",
                    "OCR 原始文本": " / ".join(
                        row["raw_text"].splitlines()
                    ),
                    "置信度": (
                        f"{row['confidence'] * 100:.1f}%"
                        if row["raw_text"]
                        else "-"
                    ),
                    "裁切图路径": row["cell_path"] or "",
                }
                for row in inspection_rows
            ],
            use_container_width=True,
            hide_index=True,
        )

        detail_cols = st.columns([1.05, 1.15])
        with detail_cols[0]:
            tab_crop, tab_locate, tab_raw = st.tabs(
                ["单元格裁切图", "原图定位", "原始照片"]
            )
            with tab_crop:
                cell_path = selected_row.get("cell_path")
                if cell_path and Path(cell_path).exists():
                    st.image(
                        str(cell_path),
                        caption=f"单元格 {selected_cell_id} 裁切图",
                        use_container_width=True,
                    )
                else:
                    st.info("该单元格没有裁切图文件。")
                zoom = make_zoom_crop(
                    processed_image,
                    selected_row.get("coordinates"),
                    padding=10,
                    min_height=220,
                    max_scale=4.0,
                )
                if zoom is not None:
                    st.image(
                        zoom,
                        caption="单元格放大（含定位留白）",
                        use_container_width=True,
                    )
            with tab_locate:
                located = make_annotated_image(
                    processed_image,
                    selected_row.get("coordinates"),
                    color=(0, 150, 235),
                    thickness=2,
                    padding=4,
                )
                st.image(
                    located,
                    caption=f"预处理定位图（琥珀框为单元格 {selected_cell_id}）",
                    use_container_width=True,
                )
            with tab_raw:
                if original_image is not None:
                    st.image(
                        original_image,
                        caption="原始上传照片（未修改，未叠加检测框）",
                        use_container_width=True,
                    )
                else:
                    st.info("原始图片不可用。")
        with detail_cols[1]:
            st.markdown(
                f"**单元格编号：** `{selected_cell_id}` · "
                f"r{selected_row['row_index']}c{selected_row['column_index']} · "
                f"{'空白（已跳过 OCR）' if selected_row['is_empty'] else '有笔迹'}"
            )
            st.caption(
                f"坐标 x={selected_row['x']} y={selected_row['y']} · "
                f"宽 {selected_row['width']} × 高 {selected_row['height']}"
            )
            st.markdown("**OCR 原始结果**")
            st.code(selected_row["raw_text"] or "（空白单元格，未调用 OCR）", language=None)
            if selected_row["raw_text"]:
                st.markdown("**识别置信度**")
                st.caption(
                    confidence_text(selected_row["confidence"], settings)
                    + f" · 日期归属：{selected_row['date'] or '无'}"
                )
            records = selected_row.get("records") or []
            st.markdown("**识别记录**")
            if not records:
                st.caption("该单元格没有生成商品记录。")
            for record in records:
                issues = record.get("issues") or []
                st.write(
                    f"#{record.get('id')} · {status_label(record.get('status'))} · "
                    f"日期 {record.get('date') or '无'} · "
                    f"型号 {record.get('model') or '无'} · "
                    f"数量 {format_quantity(record.get('quantity'))} · "
                    f"置信度 {float(record.get('confidence') or 0.0) * 100:.1f}%"
                )
                if issues:
                    st.caption("问题：" + "；".join(issues))
            st.markdown("**人工修正结果**")
            latest = selected_row.get("latest_correction")
            if latest is None:
                st.caption("暂无人工修正记录。")
            else:
                st.write(
                    f"最近修正：{latest.get('field') or '-'} · "
                    f"{latest.get('original_value') or '（空）'} → "
                    f"{latest.get('corrected_value') or '（空）'} · "
                    f"{latest.get('action') or '-'} · "
                    f"{latest.get('correction_time') or '-'}"
                )
                history = selected_row.get("corrections") or []
                if len(history) > 1:
                    with st.expander(f"全部修正历史（{len(history)} 条）"):
                        st.dataframe(
                            [
                                {
                                    "字段": item.get("field"),
                                    "原值": item.get("original_value"),
                                    "修正值": item.get("corrected_value"),
                                    "动作": item.get("action"),
                                    "时间": item.get("correction_time"),
                                }
                                for item in history
                            ],
                            use_container_width=True,
                            hide_index=True,
                        )

with st.expander("D · OCR 识别结果", expanded=True):
    if processed_image is None or detection is None:
        st.info("暂无可展示的 OCR 结果。")
    else:
        result_overlay = draw_ocr_result_overlay(
            processed_image, detection, inspection_rows
        )
        st.image(
            result_overlay,
            caption=(
                "OCR 结果图（调试用识别标签，正式复核页不显示；"
                "每条结果均关联单元格编号，可回到 C 阶段查看原图位置）"
            ),
            use_container_width=True,
        )
    if not recognitions:
        st.info("当前图片没有 OCR 识别记录。")
    else:
        st.dataframe(
            [
                {
                    "记录ID": record.get("id"),
                    "单元格": record.get("cell_id"),
                    "状态": status_label(record.get("status")),
                    "日期": record.get("date") or "",
                    "型号": record.get("model") or "",
                    "数量": record.get("quantity"),
                    "OCR 原始文本": " / ".join(
                        (record.get("raw_text") or "").splitlines()
                    ),
                    "置信度": f"{float(record.get('confidence') or 0.0) * 100:.1f}%",
                    "问题": "；".join(record.get("issues") or []),
                    "已删除": "是" if int(record.get("is_deleted") or 0) else "否",
                }
                for record in recognitions
            ],
            use_container_width=True,
            hide_index=True,
        )
