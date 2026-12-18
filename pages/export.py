from __future__ import annotations

from pathlib import Path

import streamlit as st

from modules.excel_export import preflight_export
from pipeline import export_all_shops_file, export_for_shop
from storage import list_export_logs, list_recognitions
from ui_helpers import bootstrap_page, shop_options


settings, _boot_info = bootstrap_page()
db_path = settings.db_path

st.title("📥 导出 Excel")
st.caption(
    "导出字段固定为“日期 / 型号 / 数量”。完整识别记录已自动确认；待复核记录会自动跳过，不会阻断其余记录导出。"
)

flash = st.session_state.pop("export_flash", None)
if flash:
    st.success(flash)

all_records = list_recognitions(
    db_path,
    include_deleted=False,
    include_ignored=True,
)
shops = shop_options(settings, db_path)

mode = st.radio(
    "导出方式",
    options=["按店铺导出（单文件）", "全部店铺合并工作簿（每店一个工作表）"],
    horizontal=True,
    key="export_mode",
)
is_all_mode = mode.startswith("全部店铺")
selected_shop = None

if is_all_mode:
    preflight = preflight_export(all_records, None)
else:
    selected_shop = st.selectbox(
        "选择导出店铺",
        options=shops,
        key="export_shop_select",
    )
    preflight = preflight_export(all_records, selected_shop)

summary_cols = st.columns(4)
summary_cols[0].metric("可立即导出", preflight.confirmed_count)
summary_cols[1].metric("待复核（自动跳过）", preflight.unresolved_count)
summary_cols[2].metric("已忽略", preflight.ignored_count)
summary_cols[3].metric("字段有效", len(preflight.exportable))

if preflight.unresolved_count > 0:
    st.info(
        f"有 {preflight.unresolved_count} 条记录仍在待复核，本次会自动跳过；"
        "其余正常记录可直接导出。"
    )

if preflight.issues:
    st.warning("以下问题需要处理：")
    for issue in preflight.issues:
        st.markdown(f"- {issue}")
else:
    scope_text = "全部店铺" if is_all_mode else f"店铺「{selected_shop}」"
    st.success(
        f"已准备 {len(preflight.exportable)} 条记录，可直接导出 {scope_text}。"
    )

if is_all_mode:
    export_clicked = st.button(
        "导出全部店铺（多工作表）",
        type="primary",
        disabled=not preflight.ok,
    )
    if export_clicked:
        try:
            result = export_all_shops_file(db_path, settings.exports_dir)
            st.session_state["last_export"] = {
                "path": str(result.path),
                "filename": result.filename,
                "shop": result.shop,
                "record_count": result.record_count,
                "sheets": result.sheets,
            }
            st.session_state["export_flash"] = (
                f"已导出 {result.record_count} 条记录到 {result.path}（工作表：{', '.join(result.sheets)}）。"
            )
            st.rerun()
        except Exception as exc:
            st.error(f"导出失败：{exc}")
else:
    export_clicked = st.button(
        f"导出店铺「{selected_shop}」退货明细",
        type="primary",
        disabled=not preflight.ok,
    )
    if export_clicked:
        try:
            result = export_for_shop(db_path, settings.exports_dir, selected_shop)
            st.session_state["last_export"] = {
                "path": str(result.path),
                "filename": result.filename,
                "shop": result.shop,
                "record_count": result.record_count,
                "sheets": result.sheets,
            }
            st.session_state["export_flash"] = (
                f"已导出 {result.record_count} 条记录到 {result.path}。"
            )
            st.rerun()
        except Exception as exc:
            st.error(f"导出失败：{exc}")

last_export = st.session_state.get("last_export")
if last_export:
    export_path = Path(last_export["path"])
    if export_path.exists():
        st.info(
            f"最近导出：{last_export['filename']} · 店铺：{last_export['shop']} · "
            f"记录数：{last_export['record_count']} · 工作表：{', '.join(last_export.get('sheets') or [])}"
        )
        st.download_button(
            "下载刚导出的 Excel",
            data=export_path.read_bytes(),
            file_name=last_export["filename"],
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        st.caption(f"文件已保存到：{export_path}")
    else:
        st.warning(f"最近导出文件已不存在：{export_path}")

with st.expander("导出规则"):
    st.markdown(
        "- Excel 字段固定为三列：`日期`、`型号`、`数量`；日期为可排序的日期值，型号为文本，退货数量为负数。\n"
        "- 完整识别记录会自动确认，无需逐条点击确认。\n"
        "- 待复核记录会自动跳过，不阻断其他正常记录导出。\n"
        "- 同一张图片内重复的日期+型号+数量会被提示，避免误重复导出；不同图片的同型号记录允许保留。\n"
        "- 文件名格式：`退货明细_店铺名称_YYYYMMDD.xlsx`；已有同名文件时自动追加序号，不覆盖。"
    )

st.divider()
st.subheader("导出历史")
logs = list_export_logs(db_path)
if not logs:
    st.info("暂无导出记录。")
else:
    st.dataframe(
        [
            {
                "时间": item.get("export_time"),
                "店铺": item.get("shop"),
                "记录数": item.get("record_count"),
                "文件名": item.get("filename"),
                "文件存在": Path(item.get("export_path") or "").exists(),
                "路径": item.get("export_path"),
            }
            for item in logs
        ],
        use_container_width=True,
        hide_index=True,
    )
