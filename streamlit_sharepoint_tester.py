from __future__ import annotations

from typing import Any, Dict, List

import requests
import streamlit as st


DEFAULT_BROWSE_API_URL = "http://localhost:7071/api/sharepoint/get-metadata"
DEFAULT_DRIVES_API_URL = "http://localhost:7071/api/sharepoint/list-drives"
DEFAULT_SITE_URL = "https://delekus.sharepoint.com/sites/DelekFlightDivision"


def _render_tree(node: Dict[str, Any], indent: int = 0) -> None:
    node_type = node.get("type", "unknown")
    name = node.get("name", "(unnamed)")
    web_url = node.get("web_url", "")
    drive_id = node.get("drive_id", "")
    item_id = node.get("item_id", "")
    file_path = node.get("file_path", "")

    prefix = "&nbsp;" * 4 * indent
    icon = "📁" if node_type == "folder" else "📄"
    st.markdown(f"{prefix}{icon} **{name}**", unsafe_allow_html=True)

    details: List[str] = []
    if file_path:
        details.append(f"`file_path`: `{file_path}`")
    if drive_id:
        details.append(f"`drive_id`: `{drive_id}`")
    if item_id:
        details.append(f"`item_id`: `{item_id}`")
    if web_url:
        details.append(f"[web_url]({web_url})")

    if details:
        st.caption(" | ".join(details))

    if node_type == "folder":
        for child in node.get("children", []):
            _render_tree(child, indent + 1)


def _call_list_drives_api(api_url: str, sharepoint_url: str, force_refresh: bool) -> Dict[str, Any]:
    response = requests.post(
        api_url,
        json={
            "sharepoint_url": sharepoint_url,
            "force_refresh": force_refresh,
        },
        timeout=120,
    )
    response.raise_for_status()
    return response.json()


def _call_sharepoint_api(api_url: str, sharepoint_paths: List[str], force_refresh: bool) -> Dict[str, Any]:
    response = requests.post(
        api_url,
        json={
            "sharepoint_paths": sharepoint_paths,
            "force_refresh": force_refresh,
        },
        timeout=120,
    )
    response.raise_for_status()
    return response.json()


def _build_browse_path(site_url: str, drive_name: str, folder_path: str) -> str:
    base = site_url.rstrip("/")
    drive = drive_name.strip().strip("/")
    folder = folder_path.strip().strip("/")
    if not folder:
        return f"{base}/{drive}"
    return f"{base}/{drive}/{folder}"


st.set_page_config(page_title="SharePoint Browser Tester", layout="wide")
st.title("SharePoint Browser Tester")
st.write(
    "Discover a site's document libraries first, then browse any folder-level path and inspect the files returned by the local Azure Function."
)

with st.sidebar:
    st.header("API Settings")
    drives_api_url = st.text_input("List Drives API URL", value=DEFAULT_DRIVES_API_URL)
    browse_api_url = st.text_input("Browse API URL", value=DEFAULT_BROWSE_API_URL)
    force_refresh = st.checkbox("Force refresh caches", value=False)

st.subheader("1. Pick Site")
site_url = st.text_input("SharePoint site URL", value=DEFAULT_SITE_URL)

if st.button("List Document Libraries", type="primary"):
    if not site_url.strip():
        st.warning("Enter a SharePoint site URL first.")
    else:
        with st.spinner("Loading document libraries from SharePoint..."):
            try:
                drives_result = _call_list_drives_api(drives_api_url, site_url.strip(), force_refresh)
            except requests.HTTPError as exc:
                response_text = exc.response.text if exc.response is not None else str(exc)
                st.error(f"HTTP error while calling list-drives API: {response_text}")
            except requests.RequestException as exc:
                st.error(f"Request failed: {exc}")
            else:
                st.session_state["drives_result"] = drives_result
                st.success("Loaded available document libraries.")

drives_result = st.session_state.get("drives_result", {})
drives = drives_result.get("drives", [])

if drives:
    st.subheader("2. Choose Library And Folder")
    drive_names = [drive.get("name", "") for drive in drives if drive.get("name")]
    selected_drive = st.selectbox("Document library", drive_names)
    folder_path = st.text_input(
        "Folder path inside the library",
        placeholder="Examples: Finance/2025 or leave empty for library root",
    )

    browse_path = _build_browse_path(site_url, selected_drive, folder_path)
    st.caption(f"Resolved browse path: `{browse_path}`")

    if st.button("Browse Files In This Folder"):
        with st.spinner("Browsing SharePoint folder..."):
            try:
                result = _call_sharepoint_api(browse_api_url, [browse_path], force_refresh)
            except requests.HTTPError as exc:
                response_text = exc.response.text if exc.response is not None else str(exc)
                st.error(f"HTTP error while calling browse API: {response_text}")
            except requests.RequestException as exc:
                st.error(f"Request failed: {exc}")
            else:
                st.session_state["browse_result"] = result
                st.success("Browse completed.")

    with st.expander("Available document libraries", expanded=False):
        st.json(drives_result)

browse_result = st.session_state.get("browse_result")
if browse_result:
    st.subheader("3. Browse Result")
    st.json(browse_result)

    for item in browse_result.get("results", []):
        st.divider()
        st.markdown(f"### Path: `{item.get('path', '')}`")
        if not item.get("success"):
            st.error(item.get("error", "Unknown error"))
            continue

        tree = item.get("tree")
        if not tree:
            st.warning("No tree was returned for this path.")
            continue

        st.markdown("#### Tree View")
        _render_tree(tree)


st.divider()
st.subheader("How to run")
st.code("streamlit run streamlit_sharepoint_tester.py", language="bash")
