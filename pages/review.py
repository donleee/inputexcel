from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st

from modules.image_process import make_annotated_image, make_zoom_crop, read_image
from modules.review_order import sort_records_for_review, suggest_manual_record_date
from pipeline import (
    add_manual_record,
    delete_record,
    ignore_record,
    recognize_image,
    restore_record,
    save_record_review,
    update_image_shop,
)
from storage import (
    get_image,
    list_corrections,
    list_images,
    list_recognitions,
)
from ui_helpers import (
    bootstrap_page,
    confidence_text,
    format_quantity,
    image_status_label,
    selected_shop_label,
    status_icon,
    status_label,
)


settings, _boot_info = bootstrap_page()
db_path = settings.db_path

st.title("🔍 异常复核")
st.caption(
    "完整记录已自动确认并可导出；只有待复核记录需要处理。对照原图核对日期、型号和数量后，点击一次“确认并保存”即可。"
)

flash = st.session_state.pop("review_flash", None)
if flash:
    st.success(flash)

images = list_images(db_path)
if not images:
    st.info("还没有上传任何图片。")
    if st.button("前往上传与识别", type="primary"):
        st.switch_page("pages/upload.py")
    st.stop()

image_ids = [int(item["id"]) for item in images]
image_map = {int(item["id"]): item for item in images}

requested_id = st.session_state.get("selected_image_id")
if requested_id not in image_ids:
    requested_id = next(
        (
            int(item["id"])
            for item in images
            if int(item.get("needs_review_count") or 0) > 0
        ),
        image_ids[0],
    )
    st.session_state["selected_image_id"] = requested_id
if st.session_state.get("review_synced_target") != requested_id:
    st.session_state["review_image_select"] = requested_id
    st.session_state["review_synced_target"] = requested_id

selected_image_id = int(
    st.selectbox(
        "选择需要处理的图片",
        options=image_ids,
        key="review_image_select",
        format_func=lambda value: (
            f"#{value} · {image_map[value].get('original_filename') or '未命名'} · "
            f"{image_map[value].get('shop') or '未指定店铺'} · "
            f"{image_status_label(image_map[value].get('status'))} · "
            f"待复核 {image_map[value].get('needs_review_count', 0)} / "
            f"已确认 {image_map[value].get('confirmed_count', 0)}"
        ),
    )
)
st.session_state["selected_image_id"] = selected_image_id
st.session_state["review_synced_target"] = selected_image_id

image = get_image(db_path, selected_image_id)
if image is None:
    st.error("选中的图片不存在，请重新选择。")
    st.stop()

records = sort_records_for_review(
    list_recognitions(
        db_path,
        image_id=selected_image_id,
        include_deleted=False,
        include_ignored=True,
    )
)
needs_review_count = sum(1 for record in records if record.get("status") == "needs_review")
confirmed_count = sum(1 for record in records if record.get("status") == "confirmed")
ignored_count = sum(1 for record in records if record.get("status") == "ignored")

header_cols = st.columns([2.2, 1, 1, 1, 1])
with header_cols[0]:
    st.markdown(
        f"**当前图片：** #{selected_image_id} · "
        f"{image.get('original_filename') or Path(image.get('image_path', '')).name}"
    )
    st.caption(
        f"店铺：{selected_shop_label(image.get('shop'))} · "
        f"状态：{image_status_label(image.get('status'))} · "
        f"上传：{image.get('upload_time') or '-'}"
    )
header_cols[1].metric("总记录", len(records))
header_cols[2].metric("待复核", needs_review_count)
header_cols[3].metric("已确认可导出", confirmed_count)
header_cols[4].metric("已忽略", ignored_count)

if image.get("error_message"):
    st.error(f"识别异常：{image['error_message']}")
for warning in image.get("warnings") or []:
    st.warning(warning)

with st.expander("店铺设置与重新识别"):
    shop_col, save_shop_col, reprocess_col = st.columns([1.4, 1, 1])
    new_shop_value = shop_col.text_input(
        "图片所属店铺",
        value=image.get("shop") or "默认店铺",
        key=f"review_shop_{selected_image_id}",
    )
    if save_shop_col.button("保存店铺", use_container_width=True):
        try:
            update_image_shop(db_path, selected_image_id, new_shop_value)
            st.session_state["review_flash"] = (
                f"店铺已更新为「{new_shop_value.strip() or '默认店铺'}」。"
            )
            st.rerun()
        except Exception as exc:
            st.error(str(exc))
    if reprocess_col.button("重新识别该图片", use_container_width=True):
        with st.spinner("正在重新识别…"):
            try:
                result = recognize_image(selected_image_id, settings, db_path=db_path)
                st.session_state["review_flash"] = (
                    f"重新识别完成：{result.get('records', 0)} 条记录，"
                    f"{result.get('confirmed', 0)} 条已自动确认，"
                    f"{result.get('needs_review', 0)} 条待复核。"
                )
                st.rerun()
            except Exception as exc:
                st.error(f"重新识别失败：{exc}")
    st.caption("重新识别会覆盖该图片当前的识别结果。")

if image.get("status") == "uploaded" and not records:
    st.info("该图片已上传但尚未识别。")
    if st.button("开始识别", type="primary"):
        with st.spinner("正在识别…"):
            try:
                result = recognize_image(selected_image_id, settings, db_path=db_path)
                st.session_state["review_flash"] = (
                    f"识别完成：{result.get('records', 0)} 条记录。"
                )
                st.rerun()
            except Exception as exc:
                st.error(f"识别失败：{exc}")
    st.stop()

if records:
    overview_rows = []
    for record in records:
        issues = record.get("issues") or []
        overview_rows.append(
            {
                "ID": record["id"],
                "状态": status_icon(record.get("status")),
                "置信度": f"{float(record.get('confidence') or 0.0) * 100:.1f}%",
                "日期": record.get("date") or "",
                "型号": record.get("model") or "",
                "数量": record.get("quantity"),
                "原始文本": " / ".join((record.get("raw_text") or "").splitlines()),
                "问题": "；".join(issues),
            }
        )
    with st.expander(f"识别结果总览（{len(records)} 条）", expanded=True):
        st.dataframe(overview_rows, use_container_width=True, hide_index=True)

record_ids = [int(record["id"]) for record in records]
record_map = {int(record["id"]): record for record in records}
selected_record: dict[str, Any] | None = None
if record_ids:
    if st.session_state.get("review_record_image") != selected_image_id:
        default_record = next(
            (int(r["id"]) for r in records if r.get("status") == "needs_review"),
            record_ids[0],
        )
        st.session_state["review_record_select"] = default_record
        st.session_state["review_record_image"] = selected_image_id
    elif st.session_state.get("review_record_select") not in record_ids:
        st.session_state["review_record_select"] = record_ids[0]

    def _record_label(record_id: int) -> str:
        record = record_map[record_id]
        return (
            f"#{record_id} · {record.get('date') or '无日期'} · "
            f"{record.get('model') or '无型号'} · "
            f"数量 {format_quantity(record.get('quantity'))} · "
            f"{status_label(record.get('status'))} · "
            f"置信度 {float(record.get('confidence') or 0.0) * 100:.1f}%"
        )

    selected_record_id = int(
        st.selectbox(
            "选择并定位记录",
            options=record_ids,
            key="review_record_select",
            format_func=_record_label,
        )
    )
    selected_record = record_map[selected_record_id]
else:
    selected_record = None
    selected_record_id = None

original_path = Path(image.get("image_path") or "")
processed_path = Path(image.get("processed_path") or image.get("image_path") or "")
original_image = None
processed_image = None
try:
    original_image = read_image(original_path)
except Exception as exc:
    st.error(f"无法读取原始图片：{exc}")
try:
    processed_image = read_image(processed_path) if processed_path.exists() else original_image
except Exception:
    processed_image = original_image

left_col, right_col = st.columns([1.05, 1.15])

with left_col:
    st.subheader("原图与单元格定位")
    selected_coords = None
    if selected_record is not None:
        coords = selected_record.get("coordinates") or []
        if isinstance(coords, list) and len(coords) == 4:
            selected_coords = coords

    tab_locate, tab_original, tab_zoom = st.tabs(
        ["📍 单元格定位图", "🖼 原始图片", "🔎 单元格放大"]
    )
    with tab_locate:
        if processed_image is not None:
            if selected_coords is not None:
                annotated = make_annotated_image(
                    processed_image,
                    selected_coords,
                    color=(0, 0, 255),
                    thickness=2,
                    padding=3,
                )
                st.image(
                    annotated,
                    caption=f"预处理定位图（红框为记录 #{selected_record_id}）",
                    use_container_width=True,
                )
            else:
                st.image(
                    processed_image,
                    caption="预处理定位图（该记录为人工补录或无坐标）",
                    use_container_width=True,
                )
        else:
            st.info("没有可显示的图片。")
    with tab_original:
        if original_image is not None and original_path.exists():
            st.image(str(original_path), caption="原始图片文件（未修改）", use_container_width=True)
        else:
            st.info("原始图片文件不可用。")
    with tab_zoom:
        if selected_coords is not None and processed_image is not None:
            zoom = make_zoom_crop(
                processed_image,
                selected_coords,
                padding=10,
                min_height=260,
                max_scale=4.0,
            )
            if zoom is not None:
                st.image(
                    zoom,
                    caption=f"记录 #{selected_record_id} 所在单元格放大",
                    use_container_width=True,
                )
            else:
                st.info("无法裁剪该单元格。")
        else:
            st.info("该记录没有单元格坐标（可能是人工补录），无法定位和放大。")

    overlay_path = settings.processed_dir / f"image_{selected_image_id}_grid.png"
    if overlay_path.exists():
        with st.expander("查看单元格边界图"):
            st.image(str(overlay_path), use_container_width=True)
            st.caption(
                "每个单元格一个空心边界框（已限制在表格有效区域内）；"
                "文字识别标签仅在“检测调试”页显示。"
            )

with right_col:
    st.subheader("记录处理")
    st.caption("正常记录已自动确认；仅待复核记录需要一次确认。")

    if selected_record is None:
        st.info("本图片没有可核对的识别记录。可在下方“补录遗漏记录”手动添加。")
    else:
        confidence_value = float(selected_record.get("confidence") or 0.0)
        st.markdown(
            f"**记录 #{selected_record_id}** · {status_icon(selected_record.get('status'))} · "
            f"{confidence_text(confidence_value, settings)}"
        )
        st.code(selected_record.get("raw_text") or "（无原始文本）", language=None)
        issues = selected_record.get("issues") or []
        if issues:
            st.warning("问题：" + "；".join(issues))
        st.caption(
            f"识别时间：{selected_record.get('created_time') or '-'} · "
            f"更新时间：{selected_record.get('updated_time') or '-'}"
        )

        if selected_record.get("status") == "ignored":
            st.info("该记录已忽略，不会进入导出。")
            if st.button("恢复为待复核", key=f"restore_{selected_record_id}"):
                try:
                    restore_record(db_path, selected_record_id)
                    st.session_state["review_flash"] = f"记录 #{selected_record_id} 已恢复。"
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
        else:
            with st.form(key=f"edit_form_{selected_record_id}"):
                form_col1, form_col2, form_col3 = st.columns(3)
                date_input = form_col1.text_input(
                    "日期",
                    value=selected_record.get("date") or "",
                    placeholder="2026-12-14 或 12月14日",
                    key=f"edit_date_{selected_record_id}",
                )
                model_input = form_col2.text_input(
                    "型号",
                    value=selected_record.get("model") or "",
                    placeholder="例如 82831 / BG23569",
                    key=f"edit_model_{selected_record_id}",
                )
                quantity_input = form_col3.text_input(
                    "数量（填正数会自动转为负数）",
                    value=(
                        format_quantity(selected_record.get("quantity"))
                        if selected_record.get("quantity") is not None
                        else ""
                    ),
                    placeholder="2 或 -2",
                    key=f"edit_qty_{selected_record_id}",
                )
                submit_clicked = st.form_submit_button(
                    (
                        "确认并保存"
                        if selected_record.get("status") == "needs_review"
                        else "保存修改"
                    ),
                    type="primary",
                    use_container_width=True,
                )

            if submit_clicked:
                try:
                    save_record_review(
                        db_path,
                        selected_record_id,
                        model_value=model_input,
                        quantity_value=quantity_input,
                        date_value=date_input,
                        default_year=settings.default_year,
                    )
                    st.session_state["review_flash"] = (
                        f"记录 #{selected_record_id} 已保存并纳入导出。"
                    )
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

            danger_col_a, danger_col_b = st.columns(2)
            with danger_col_a:
                if st.button(
                    "忽略该记录",
                    key=f"ignore_{selected_record_id}",
                    use_container_width=True,
                ):
                    ignore_record(db_path, selected_record_id)
                    st.session_state["review_flash"] = f"记录 #{selected_record_id} 已忽略。"
                    st.rerun()
            with danger_col_b:
                delete_confirm = st.checkbox(
                    "确认删除",
                    key=f"delete_confirm_{selected_record_id}",
                )
                if st.button(
                    "删除记录",
                    key=f"delete_{selected_record_id}",
                    disabled=not delete_confirm,
                    use_container_width=True,
                ):
                    delete_record(db_path, selected_record_id)
                    st.session_state["review_flash"] = f"记录 #{selected_record_id} 已删除。"
                    st.session_state.pop("review_record_select", None)
                    st.rerun()

            with st.expander("查看该记录的修改历史"):
                history = list_corrections(db_path, recognition_id=selected_record_id)
                if not history:
                    st.caption("暂无修改记录。")
                else:
                    st.dataframe(
                        [
                            {
                                "时间": item.get("correction_time"),
                                "操作": item.get("action"),
                                "字段": item.get("field"),
                                "原值": item.get("original_value") or "",
                                "修正值": item.get("corrected_value") or "",
                            }
                            for item in history
                        ],
                        use_container_width=True,
                        hide_index=True,
                    )

st.divider()
with st.expander("➕ 补录遗漏记录", expanded=not records):
    anchor_records = [
        record for record in records if record.get("status") != "ignored"
    ]
    anchor_map = {int(record["id"]): record for record in anchor_records}
    position_options = [
        "end",
        "start",
        *[f"after:{int(record['id'])}" for record in anchor_records],
    ]

    def _manual_position_label(option: str) -> str:
        if option == "end":
            return "放到数据最后"
        if option == "start":
            return "放到数据最前"
        anchor_id = int(option.split(":", 1)[1])
        anchor = anchor_map[anchor_id]
        return (
            f"放到 #{anchor_id} · {anchor.get('date') or '无日期'} · "
            f"{anchor.get('model') or '无型号'} · "
            f"数量 {format_quantity(anchor.get('quantity'))} 之后"
        )

    position_key = f"manual_add_position_{selected_image_id}"
    if st.session_state.get(position_key) not in position_options:
        st.session_state[position_key] = "end"
    current_position = st.session_state.get(position_key)
    preferred_record_id = selected_record.get("id") if selected_record else None
    if isinstance(current_position, str) and current_position.startswith("after:"):
        preferred_record_id = int(current_position.split(":", 1)[1])
    date_key = f"manual_add_date_{selected_image_id}"
    if date_key not in st.session_state:
        st.session_state[date_key] = suggest_manual_record_date(
            anchor_records, preferred_record_id
        )

    with st.form("manual_add_form"):
        add_col1, add_col2, add_col3, add_col4 = st.columns(4)
        manual_date = add_col1.text_input(
            "日期",
            placeholder="2026-12-14 或 12月14日",
            key=date_key,
        )
        manual_model = add_col2.text_input(
            "型号",
            value="",
            placeholder="例如 82831",
            key="manual_add_model",
        )
        manual_quantity = add_col3.text_input(
            "数量（填正数会自动转为负数）",
            value="",
            placeholder="2 或 -2",
            key="manual_add_qty",
        )
        manual_position = add_col4.selectbox(
            "插入位置",
            options=position_options,
            format_func=_manual_position_label,
            key=position_key,
        )
        add_submitted = st.form_submit_button("补录并纳入导出", type="primary")
    if add_submitted:
        try:
            if manual_position == "end":
                position_after: str | int | None = None
            elif manual_position == "start":
                position_after = "start"
            else:
                position_after = int(manual_position.split(":", 1)[1])
            new_record = add_manual_record(
                db_path,
                selected_image_id,
                model_value=manual_model,
                quantity_value=manual_quantity,
                date_value=manual_date,
                default_year=settings.default_year,
                position_after=position_after,
            )
            st.session_state["review_record_select"] = int(new_record["id"])
            st.session_state["review_flash"] = (
                f"已补录记录 #{new_record['id']}，自动纳入导出。"
            )
            st.rerun()
        except Exception as exc:
            st.error(str(exc))

if recent_corrections := list_corrections(db_path, image_id=selected_image_id):
    with st.expander(f"🕘 本图片修改记录（{len(recent_corrections)} 条）"):
        st.dataframe(
            [
                {
                    "时间": item.get("correction_time"),
                    "记录 ID": item.get("recognition_id"),
                    "操作": item.get("action"),
                    "字段": item.get("field"),
                    "原值": item.get("original_value") or "",
                    "修正值": item.get("corrected_value") or "",
                }
                for item in recent_corrections[:200]
            ],
            use_container_width=True,
            hide_index=True,
        )
