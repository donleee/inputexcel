from __future__ import annotations

import re
from pathlib import Path

import streamlit as st

from config import APP_NAME
from modules.image_process import (
    assess_image_quality,
    compute_hash_bytes,
    validate_upload,
)
from pipeline import bootstrap_database, recognize_image
from storage import (
    create_image,
    find_image_by_hash,
    get_image,
    list_images,
)
from ui_helpers import (
    bootstrap_page,
    image_status_label,
    shop_options,
)


settings, _boot_info = bootstrap_page()
db_path = settings.db_path

st.title("📤 上传与识别")
st.caption(
    "上传手机拍摄的手写退货单（JPG/PNG），系统识别日期、型号和数量；完整记录自动确认，待复核记录可直接跳过。"
)

shops = shop_options(settings, db_path)
default_shop = st.session_state.get("active_shop") or (
    "奥康" if "奥康" in shops else shops[0]
)

shop_col, custom_col = st.columns([1, 1])
with shop_col:
    if default_shop not in shops:
        shops = [default_shop] + shops
    selected_shop = st.selectbox(
        "店铺归属",
        options=shops,
        index=shops.index(default_shop),
        key="upload_shop_select",
        help="店铺名称只用于导出文件和多店铺工作表划分。",
    )
with custom_col:
    custom_shop = st.text_input(
        "自定义店铺名称（可选，填写后优先使用）",
        key="upload_shop_custom",
        placeholder="例如：奥康",
    )
active_shop = custom_shop.strip() or selected_shop

uploaded_files = st.file_uploader(
    "选择手写单据图片",
    type=["jpg", "jpeg", "png"],
    accept_multiple_files=True,
    key="upload_files",
    help=f"单张图片不超过 {settings.max_upload_mb} MB；重复图片会自动识别并跳过。",
)

option_col, button_col = st.columns([2, 1])
with option_col:
    auto_recognize = st.checkbox(
        "上传后自动识别",
        value=True,
        key="upload_auto_recognize",
    )
with button_col:
    process_clicked = st.button(
        "上传并开始识别",
        type="primary",
        use_container_width=True,
        disabled=not uploaded_files,
    )


def _safe_filename(name: str) -> str:
    base = Path(name).name
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base).strip(" .")
    return cleaned or "upload.png"


if process_clicked and uploaded_files:
    if not active_shop:
        st.error("请先选择或填写店铺名称。")
    else:
        st.session_state["active_shop"] = active_shop
        new_count = 0
        duplicate_count = 0
        failed_count = 0
        total_records = 0
        total_review = 0
        last_image_id: int | None = None

        progress = st.progress(0.0, text="正在处理上传图片…")
        total_files = len(uploaded_files)
        for index, uploaded in enumerate(uploaded_files, start=1):
            progress.progress(
                (index - 1) / max(1, total_files),
                text=f"正在处理 {index}/{total_files}：{uploaded.name}",
            )
            data = uploaded.getvalue()
            valid, reason, decoded = validate_upload(
                uploaded.name, data, settings.max_upload_mb
            )
            if not valid or decoded is None:
                st.error(f"「{uploaded.name}」无法上传：{reason}")
                failed_count += 1
                continue

            image_hash = compute_hash_bytes(data)
            existing = find_image_by_hash(db_path, image_hash)
            if existing is not None:
                duplicate_count += 1
                last_image_id = int(existing["id"])
                st.warning(
                    f"「{uploaded.name}」与已上传图片重复（图片 ID {existing['id']}，"
                    f"上传时间 {existing['upload_time']}），已跳过重复处理。"
                )
                continue

            quality = assess_image_quality(decoded)
            height, width = decoded.shape[:2]
            safe_name = _safe_filename(uploaded.name)
            target_path = settings.upload_dir / f"{image_hash[:16]}_{safe_name}"
            try:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                if not target_path.exists():
                    target_path.write_bytes(data)
                image_row, created = create_image(
                    db_path,
                    image_path=target_path,
                    image_hash=image_hash,
                    original_filename=uploaded.name,
                    shop=active_shop,
                    width=width,
                    height=height,
                    blur_score=quality.blur_score,
                    warnings=quality.warnings,
                    status="uploaded",
                )
            except Exception as exc:
                st.error(f"「{uploaded.name}」保存失败：{exc}")
                failed_count += 1
                continue

            if not created:
                duplicate_count += 1
                last_image_id = int(image_row["id"])
                st.warning(
                    f"「{uploaded.name}」与已有图片重复（图片 ID {image_row['id']}），已跳过。"
                )
                continue

            new_count += 1
            image_id = int(image_row["id"])
            last_image_id = image_id
            if quality.warnings:
                for warning in quality.warnings:
                    st.warning(f"「{uploaded.name}」：{warning}")

            if auto_recognize:
                try:
                    result = recognize_image(image_id, settings, db_path=db_path)
                except Exception as exc:
                    failed_count += 1
                    st.error(f"「{uploaded.name}」识别失败：{exc}")
                    continue
                total_records += int(result.get("records", 0))
                total_review += int(result.get("needs_review", 0))
                if result.get("success"):
                    st.success(
                        f"「{uploaded.name}」上传并识别完成（图片 ID {image_id}）："
                        f"{result.get('records', 0)} 条记录，"
                        f"{result.get('confirmed', 0)} 条已自动确认，"
                        f"{result.get('needs_review', 0)} 条待复核。"
                    )
                else:
                    st.warning(
                        f"「{uploaded.name}」已上传（图片 ID {image_id}），"
                        f"但{result.get('message') or '表格定位失败'}；请到人工核对页补录。"
                    )
                for warning in result.get("warnings") or []:
                    if warning not in quality.warnings:
                        st.info(f"「{uploaded.name}」提示：{warning}")
            else:
                st.success(
                    f"「{uploaded.name}」已保存（图片 ID {image_id}），尚未识别。"
                )

        progress.progress(1.0, text="上传处理完成")
        metric_cols = st.columns(5)
        metric_cols[0].metric("新上传", new_count)
        metric_cols[1].metric("重复跳过", duplicate_count)
        metric_cols[2].metric("失败", failed_count)
        metric_cols[3].metric("识别记录", total_records)
        metric_cols[4].metric("待复核", total_review)

        if last_image_id is not None:
            st.session_state["selected_image_id"] = last_image_id
            action_cols = st.columns(2)
            if action_cols[0].button("查看或修改识别结果", type="primary"):
                st.switch_page("pages/review.py")
            if action_cols[1].button("直接去导出 Excel"):
                st.switch_page("pages/export.py")

st.divider()
st.subheader("上传历史与图片预览")

images = list_images(db_path)
if not images:
    st.info("暂无上传记录。请先选择图片并点击“上传并开始识别”。")
else:
    history_rows = []
    for image in images:
        history_rows.append(
            {
                "ID": image["id"],
                "文件名": image.get("original_filename") or Path(image["image_path"]).name,
                "店铺": image.get("shop") or "",
                "状态": image_status_label(image.get("status")),
                "记录数": image.get("record_count", 0),
                "待复核": image.get("needs_review_count", 0),
                "已确认可导出": image.get("confirmed_count", 0),
                "已忽略/删除": image.get("ignored_count", 0),
                "上传时间": image.get("upload_time") or "",
            }
        )
    st.dataframe(history_rows, use_container_width=True, hide_index=True)

    ids = [int(item["id"]) for item in images]
    if st.session_state.get("selected_image_id") in ids:
        st.session_state["upload_history_select"] = st.session_state["selected_image_id"]
    elif st.session_state.get("upload_history_select") not in ids:
        st.session_state["upload_history_select"] = ids[0]
    image_map = {int(item["id"]): item for item in images}
    selected_id = st.selectbox(
        "选择图片",
        options=ids,
        key="upload_history_select",
        format_func=lambda value: (
            f"#{value} · {image_map[value].get('original_filename') or '未命名'} · "
            f"{image_map[value].get('shop') or '未指定店铺'} · "
            f"{image_status_label(image_map[value].get('status'))}"
        ),
    )
    selected_image = image_map[selected_id]
    st.session_state["selected_image_id"] = selected_id

    preview_col, info_col = st.columns([1.2, 1])
    with preview_col:
        original_path = Path(selected_image["image_path"])
        if original_path.exists():
            st.image(str(original_path), caption="原始图片（保留原文件）", use_container_width=True)
        else:
            st.error(f"原始图片文件不存在：{original_path}")
    with info_col:
        st.write(f"**图片 ID：** {selected_id}")
        st.write(f"**店铺：** {selected_image.get('shop') or '未指定'}")
        st.write(f"**状态：** {image_status_label(selected_image.get('status'))}")
        st.write(f"**上传时间：** {selected_image.get('upload_time') or '-'}")
        if selected_image.get("error_message"):
            st.error(selected_image["error_message"])
        for warning in selected_image.get("warnings") or []:
            st.warning(warning)
        if selected_image.get("processed_path") and Path(selected_image["processed_path"]).exists():
            st.caption(f"预处理图：{selected_image['processed_path']}")
        if selected_image.get("processed_path"):
            overlay_path = (
                settings.processed_dir / f"image_{selected_id}_grid.png"
            )
            if overlay_path.exists():
                with st.expander("查看单元格边界图"):
                    st.image(str(overlay_path), use_container_width=True)

        action_col_a, action_col_b = st.columns(2)
        with action_col_a:
            if st.button("查看或修改", type="primary", use_container_width=True):
                st.switch_page("pages/review.py")
        with action_col_b:
            if st.button("重新识别", use_container_width=True):
                with st.spinner("正在重新识别…"):
                    try:
                        result = recognize_image(selected_id, settings, db_path=db_path)
                        st.success(
                            f"重新识别完成：{result.get('records', 0)} 条记录。"
                        )
                        st.rerun()
                    except Exception as exc:
                        st.error(f"重新识别失败：{exc}")
