from __future__ import annotations

import streamlit as st

from config import APP_NAME, APP_VERSION


st.set_page_config(
    page_title=APP_NAME,
    page_icon="📝",
    layout="wide",
    initial_sidebar_state="expanded",
)

upload_page = st.Page(
    "pages/upload.py",
    title="上传与识别",
    icon=":material/upload_file:",
    default=True,
)
review_page = st.Page(
    "pages/review.py",
    title="人工核对",
    icon=":material/fact_check:",
)
export_page = st.Page(
    "pages/export.py",
    title="导出 Excel",
    icon=":material/download:",
)
debug_page = st.Page(
    "pages/debug.py",
    title="检测调试",
    icon=":material/bug_report:",
    url_path="debug",
)

navigation = st.navigation(
    [upload_page, review_page, export_page, debug_page],
    position="sidebar",
)

with st.sidebar:
    st.markdown(f"**{APP_NAME}**")
    st.caption(f"V{APP_VERSION} · 本地运行 · 数据不上传云端")

navigation.run()
