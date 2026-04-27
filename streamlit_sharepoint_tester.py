from __future__ import annotations

from typing import Any, Dict, List

import requests
import streamlit as st


DEFAULT_API_URL = "http://localhost:7071/api/sharepoint/get-metadata"


def _render_tree(node: Dict[str, Any], indent: int = 0) -> None:
    node_type = node.get("type", "unknown")
    name = node.get("name", "(unnamed)")
    web_url = node.get("web_url", "")
    drive_id = node.get("drive_id", "")
    item_id = node.get("item_id", "")
    file_path = node.get("file_path", "")

    prefix = "    " * indent
    icon = "[DIR]" if node_type == "folder" else "[FILE]"
    st.markdown(f"{prefix}{icon} **{name}**")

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
        st.caption(f"{prefix}" + " | ".join(details))

    if node_type == "folder":
        for child in node.get("children", []):
            _render_tree(child, indent + 1)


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


st.set_page_config(page_title="SharePoint Browser Tester", layout="wide")
st.title("SharePoint Browser Tester")
st.write("Use this page to test the local `/api/sharepoint/get-metadata` endpoint.")

with st.sidebar:
    st.header("API Settings")
    api_url = st.text_input("API URL", value=DEFAULT_API_URL)
    force_refresh = st.checkbox("Force refresh caches", value=False)

st.subheader("SharePoint Inputs")
paths_text = st.text_area(
    "Enter one SharePoint path or URL per line",
    height=180,
    placeholder=(
        "https://contoso.sharepoint.com/sites/MySite/Shared Documents\n"
        "https://contoso.sharepoint.com/sites/MySite/Shared Documents/FolderA"
    ),
)

sharepoint_paths = [line.strip() for line in paths_text.splitlines() if line.strip()]

if st.button("Browse SharePoint", type="primary"):
    if not sharepoint_paths:
        st.warning("Enter at least one SharePoint path or URL.")
    else:
        with st.spinner("Calling SharePoint metadata endpoint..."):
            try:
                result = _call_sharepoint_api(api_url, sharepoint_paths, force_refresh)
            except requests.HTTPError as exc:
                response_text = exc.response.text if exc.response is not None else str(exc)
                st.error(f"HTTP error while calling the API: {response_text}")
            except requests.RequestException as exc:
                st.error(f"Request failed: {exc}")
            else:
                st.success("API call completed.")

                st.subheader("Response Summary")
                st.json(result)

                for item in result.get("results", []):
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
