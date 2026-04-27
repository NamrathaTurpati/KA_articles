"""
Azure Table Storage rows for knowledge-article jobs (status, timing, file metadata).
Uses AZURE_STORAGE_CONNECTION_STRING (or AzureWebJobsStorage) and AZURE_KA_TABLE_NAME.
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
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
    return os.environ.get("AZURE_KA_TABLE_NAME", "kajobs")


def _table_client():
    conn = _connection_string()
    if not conn:
        raise ValueError("Missing AZURE_STORAGE_CONNECTION_STRING or AzureWebJobsStorage")
    name = _table_name()
    svc = TableServiceClient.from_connection_string(conn)
    try:
        svc.create_table_if_not_exists(table_name=name)
    except Exception as e:
        logger.warning("create_table_if_not_exists: %s", e)
    return svc.get_table_client(table_name=name)


def _file_types_from_names(filenames: List[str]) -> str:
    exts = []
    for fn in filenames:
        if not fn:
            continue
        base = os.path.basename(fn)
        dot = base.rfind(".")
        exts.append(base[dot:].lower() if dot >= 0 else "")
    uniq = sorted({e for e in exts if e})
    return ",".join(uniq) if uniq else "unknown"


def insert_job_processing(
    *,
    session_id: str,
    instance_id: str,
    file_names: List[str],
    start_time: datetime,
) -> None:
    """Insert row when orchestration starts (process_status=processing)."""
    client = _table_client()
    pk, rk = str(session_id), str(instance_id)
    entity: Dict[str, Any] = {
        "PartitionKey": pk,
        "RowKey": rk,
        "user_id": "",
        "session_id": pk,
        "instance_id": rk,
        "file_names": json.dumps(file_names),
        "file_type": _file_types_from_names(file_names),
        "total_files": len(file_names),
        "email_status": "sent",
        "start_time": start_time,
        "process_status": "processing",
        "message": "Processing started",
    }
    client.upsert_entity(mode=UpdateMode.MERGE, entity=entity)


def finalize_job(
    *,
    session_id: str,
    instance_id: str,
    start_time_iso: str,
    process_status: str,
    message: str,
) -> None:
    """Merge completion_time, duration_secs, process_status, message."""
    client = _table_client()
    try:
        start = datetime.fromisoformat(start_time_iso.replace("Z", "+00:00"))
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
    except ValueError:
        start = datetime.now(timezone.utc)
    end = datetime.now(timezone.utc)
    duration_secs = int(max(0, (end - start).total_seconds()))

    pk, rk = str(session_id), str(instance_id)
    entity = {
        "PartitionKey": pk,
        "RowKey": rk,
        "completion_time": end,
        "duration_secs": duration_secs,
        "process_status": process_status,
        "message": (message or "")[:32000],
    }
    # Upsert merge: survives if insert was skipped/failed or racing workers
    client.upsert_entity(mode=UpdateMode.MERGE, entity=entity)


def try_insert_job_processing(**kwargs) -> None:
    try:
        insert_job_processing(**kwargs)
    except Exception:
        logger.exception("Failed to insert KA job table row (processing)")


def try_finalize_job(**kwargs) -> None:
    try:
        finalize_job(**kwargs)
    except Exception:
        logger.exception("Failed to update KA job table row (finalize)")
