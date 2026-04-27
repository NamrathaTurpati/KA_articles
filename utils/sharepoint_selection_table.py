from __future__ import annotations

import hashlib
import logging
import os
from typing import Any, Dict, List

from azure.data.tables import TableServiceClient, UpdateMode

logger = logging.getLogger(__name__)


def _connection_string() -> str:
    return (
        os.environ.get("AZURE_STORAGE_CONNECTION_STRING")
        or os.environ.get("AzureWebJobsStorage")
        or ""
    )


def _table_name() -> str:
    return os.environ.get("AZURE_SHAREPOINT_SELECTIONS_TABLE_NAME", "sharepointselectedfiles")


def _table_client():
    conn = _connection_string()
    if not conn:
        raise ValueError("Missing AZURE_STORAGE_CONNECTION_STRING or AzureWebJobsStorage")
    svc = TableServiceClient.from_connection_string(conn)
    name = _table_name()
    try:
        svc.create_table_if_not_exists(table_name=name)
    except Exception as exc:
        logger.warning("create_table_if_not_exists failed: %s", exc)
    return svc.get_table_client(table_name=name)


def _row_key(job_id: str, drive_id: str, item_id: str) -> str:
    raw = f"{job_id}|{drive_id}|{item_id}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def save_selected_files(*, job_id: str, files: List[Dict[str, Any]]) -> int:
    client = _table_client()
    saved_count = 0

    for file_item in files:
        file_path = (file_item.get("file_path") or "").strip()
        web_url = (file_item.get("web_url") or "").strip()
        drive_id = (file_item.get("drive_id") or "").strip()
        item_id = (file_item.get("item_id") or "").strip()
        file_name = (file_item.get("file_name") or "").strip() or os.path.basename(file_path)

        if not file_path or not web_url or not drive_id or not item_id or not file_name:
            raise ValueError(
                "Each file requires file_path, web_url, drive_id, item_id, and file_name"
            )

        entity = {
            "PartitionKey": job_id,
            "RowKey": _row_key(job_id, drive_id, item_id),
            "job_id": job_id,
            "file_path": file_path,
            "web_url": web_url,
            "drive_id": drive_id,
            "item_id": item_id,
            "file_name": file_name,
        }
        client.upsert_entity(mode=UpdateMode.MERGE, entity=entity)
        saved_count += 1

    return saved_count

