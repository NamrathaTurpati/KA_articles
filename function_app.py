"""
Azure Durable Functions: knowledge article workflow.
HTTP trigger accepts article_title + source_files (multipart or base64), writes files to temp,
then orchestration receives file paths only (no base64 in durable payload).

Large recordings: raise HTTP max body in host.json / app settings, or POST JSON with
source_blobs (download from storage) so the request stays small.
"""

import base64
import json
import logging
import os
import re
import uuid
from typing import Any, Dict, List
import tempfile

import azure.functions as func
import azure.durable_functions as df
from azure.storage.blob import BlobServiceClient
from datetime import datetime, timezone

import utils.config  # noqa: F401 — load .env for local dev
from utils.exception_handler import validate_session_id
from utils.ka_job_table import try_insert_job_processing, try_finalize_job
from utils.sharepoint_selection_table import save_selected_files
from services.ka import (
    build_combined_transcript,
    extract_text_from_local_file,
    generate_knowledge_article_docx,
    load_extractions_from_file_results,
    write_output_docx,
)
from services.sharepoint_graph import SharePointGraphService

myApp = df.DFApp(http_auth_level=func.AuthLevel.FUNCTION)
logger = logging.getLogger("durable")
logger.setLevel(logging.INFO)
sharepoint_graph_service: SharePointGraphService | None = None



def _parse_payload(req: func.HttpRequest) -> Dict[str, Any]:
    """JSON body first, then form fields (same pattern as ref_function_app)."""
    try:
        body = req.get_json()
        if isinstance(body, dict):
            return body
    except ValueError:
        pass
    try:
        form = req.form
        out: Dict[str, Any] = {}
        for k in form.keys():
            vals = form.getlist(k)
            out[k] = vals if len(vals) > 1 else vals[0]
        return out
    except Exception:
        return {}


def _storage_connection_string() -> str:
    return (
        os.environ.get("AZURE_STORAGE_CONNECTION_STRING")
        or os.environ.get("AzureWebJobsStorage")
        or ""
    )


def _json_response(body: Dict[str, Any], status_code: int = 200) -> func.HttpResponse:
    return func.HttpResponse(
        json.dumps(body),
        status_code=status_code,
        headers={"Content-Type": "application/json"},
    )


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "on"}
    return bool(value)


def _get_sharepoint_graph_service() -> SharePointGraphService:
    global sharepoint_graph_service
    if sharepoint_graph_service is None:
        sharepoint_graph_service = SharePointGraphService()
    return sharepoint_graph_service


def _download_source_blobs(base_dir: str, payload: Dict[str, Any]) -> List[Dict[str, str]]:
    """Copy blobs already in the storage account into the session folder (small HTTP body)."""
    raw = payload.get("source_blobs")
    if not raw:
        return []
    items = [raw] if isinstance(raw, dict) else list(raw)
    conn = _storage_connection_string()
    if not conn:
        raise ValueError(
            "source_blobs requires AZURE_STORAGE_CONNECTION_STRING or AzureWebJobsStorage"
        )
    bsc = BlobServiceClient.from_connection_string(conn)
    saved: List[Dict[str, str]] = []
    for i, ref in enumerate(items):
        if not isinstance(ref, dict):
            continue
        container = ref.get("container") or ref.get("container_name")
        blob_name = ref.get("blob") or ref.get("blob_name") or ref.get("name")
        if not container or not blob_name:
            raise ValueError(
                "Each source_blobs item needs 'container' and 'blob' (or blob_name / name)"
            )
        dest_name = ref.get("filename") or os.path.basename(blob_name.replace("\\", "/"))
        if not dest_name or dest_name in (".", ".."):
            dest_name = f"source_{i + 1}.bin"
        dest_name = os.path.basename(dest_name)
        local_path = os.path.join(base_dir, dest_name)
        blob_client = bsc.get_blob_client(container=container, blob=blob_name)
        with open(local_path, "wb") as f:
            f.write(blob_client.download_blob().readall())
        saved.append({"path": local_path, "filename": dest_name})
        logger.info("Downloaded blob %s/%s -> %s", container, blob_name, local_path)
    return saved


def save_source_files(req, payload):
    session_id = str(uuid.uuid4()) # This is the session id for the knowledge article
    base_dir = os.path.join(tempfile.gettempdir(), "sessions", session_id)
    os.makedirs(base_dir, exist_ok=True)

    saved_files = []

    # 🔹 Case 1: Multipart (multiple files)
    if req.files and "source_files" in req.files:
        files = req.files.getlist("source_files")

        for file in files:
            if not file or not file.filename:
                continue

            content = file.read()
            path = os.path.join(base_dir, file.filename)

            with open(path, "wb") as f:
                f.write(content)

            saved_files.append({
                "path": path,
                "filename": file.filename
            })

    # 🔹 Case 2: Base64 (list or single)
    elif payload.get("source_files"):
        contents = payload["source_files"]
        names = payload.get("source_file_names", [])

        # normalize to list
        if not isinstance(contents, list):
            contents = [contents]

        if not isinstance(names, list):
            names = [names]

        for i, b64 in enumerate(contents):
            if not b64:
                continue

            content = base64.b64decode(b64)
            filename = names[i] if i < len(names) and names[i] else f"file_{i+1}.bin"

            path = os.path.join(base_dir, filename)

            with open(path, "wb") as f:
                f.write(content)

            saved_files.append({
                "path": path,
                "filename": filename
            })

    # Case 3: Blobs in storage (recommended for large video — tiny JSON body)
    elif payload.get("source_blobs"):
        saved_files = _download_source_blobs(base_dir, payload)

    else:
        raise ValueError(
            "No inputs: use multipart source_files, JSON source_files (base64), or source_blobs"
        )

    return session_id, saved_files

@myApp.route(route="knowledge-article", methods=["OPTIONS","POST"])
@myApp.durable_client_input(client_name="client")
async def knowledge_article_http(req: func.HttpRequest, client: df.DurableOrchestrationClient) -> func.HttpResponse:
    try:
        payload = _parse_payload(req)
        article_title = (payload.get("article_title") or "").strip()
        if not article_title:
            return func.HttpResponse(
                json.dumps({"error": "article_title is required"}),
                status_code=400,
                headers={"Content-Type": "application/json"},
            )

        try:
            session_id, source_files = save_source_files(req, payload)
        except ValueError as e:
            return func.HttpResponse(
                json.dumps({"error": str(e)}),
                status_code=400,
                headers={"Content-Type": "application/json"},
            )

        if not source_files:
            return func.HttpResponse(
                json.dumps(
                    {
                        "error": "No source files provided",
                        "hint": "Use multipart 'source_files', JSON base64 'source_files', or JSON 'source_blobs' (container+blob) for large files.",
                    }
                ),
                status_code=400,
                headers={"Content-Type": "application/json"},
            )

        instance_id = str(uuid.uuid4())
        start_time = datetime.now(timezone.utc)
        job_started_utc_iso = start_time.isoformat()

        orchestration_input = {
            "session_id": session_id,
            "article_title": article_title,
            "source_files": source_files,
            "instance_id": instance_id,
            "job_started_utc_iso": job_started_utc_iso,
        }

        # Persist table row BEFORE start_new: orchestration can finish on another worker
        # before this HTTP function runs the next line — otherwise finalize hits ResourceNotFound.
        file_names = [sf.get("filename") or "" for sf in source_files]
        try_insert_job_processing(
            session_id=session_id,
            instance_id=instance_id,
            file_names=file_names,
            start_time=start_time,
        )

        await client.start_new(
            "knowledge_article_orchestrator",
            instance_id,
            orchestration_input,
        )
        logger.info(
            "Started knowledge_article_orchestrator instance=%s session=%s files=%s",
            instance_id,
            session_id,
            len(source_files),
        )
        return client.create_check_status_response(req, instance_id)

    except Exception as e:
        logger.exception("knowledge_article_http failed")
        return func.HttpResponse(
            json.dumps({"error": str(e)}),
            status_code=500,
            headers={"Content-Type": "application/json"},
        )


@myApp.route(route="sharepoint/get-metadata", methods=["OPTIONS", "POST"])
async def sharepoint_get_metadata_http(req: func.HttpRequest) -> func.HttpResponse:
    try:
        payload = _parse_payload(req)
        sharepoint_paths = payload.get("sharepoint_paths")
        force_refresh = _coerce_bool(payload.get("force_refresh", False))

        if not isinstance(sharepoint_paths, list) or not sharepoint_paths:
            return _json_response(
                {
                    "success": False,
                    "error": "sharepoint_paths must be a non-empty array",
                },
                status_code=400,
            )

        normalized_paths = [str(item).strip() for item in sharepoint_paths if str(item).strip()]
        if not normalized_paths:
            return _json_response(
                {
                    "success": False,
                    "error": "sharepoint_paths must contain at least one non-empty value",
                },
                status_code=400,
            )

        result = await _get_sharepoint_graph_service().browse_paths(
            normalized_paths,
            force_refresh=force_refresh,
        )
        return _json_response(result)
    except Exception as e:
        logger.exception("sharepoint_get_metadata_http failed")
        return _json_response(
            {
                "success": False,
                "error": str(e),
            },
            status_code=500,
        )


@myApp.route(route="sharepoint/list-drives", methods=["OPTIONS", "POST"])
async def sharepoint_list_drives_http(req: func.HttpRequest) -> func.HttpResponse:
    try:
        payload = _parse_payload(req)
        sharepoint_url = str(payload.get("sharepoint_url") or "").strip()
        force_refresh = _coerce_bool(payload.get("force_refresh", False))

        if not sharepoint_url:
            return _json_response(
                {
                    "success": False,
                    "error": "sharepoint_url is required",
                },
                status_code=400,
            )

        result = await _get_sharepoint_graph_service().list_drives(
            sharepoint_url,
            force_refresh=force_refresh,
        )
        return _json_response(result)
    except Exception as e:
        logger.exception("sharepoint_list_drives_http failed")
        return _json_response(
            {
                "success": False,
                "error": str(e),
            },
            status_code=500,
        )


@myApp.route(route="sharepoint/save-selected-files", methods=["OPTIONS", "POST"])
async def sharepoint_save_selected_files_http(req: func.HttpRequest) -> func.HttpResponse:
    try:
        payload = _parse_payload(req)
        job_id = str(payload.get("job_id") or "").strip()
        files = payload.get("files")

        if not job_id:
            return _json_response(
                {"success": False, "error": "job_id is required"},
                status_code=400,
            )

        if not isinstance(files, list) or not files:
            return _json_response(
                {"success": False, "error": "files must be a non-empty array"},
                status_code=400,
            )

        saved_count = save_selected_files(job_id=job_id, files=files)
        return _json_response(
            {
                "success": True,
                "job_id": job_id,
                "saved_count": saved_count,
            }
        )
    except Exception as e:
        logger.exception("sharepoint_save_selected_files_http failed")
        return _json_response(
            {
                "success": False,
                "error": str(e),
            },
            status_code=500,
        )


@myApp.orchestration_trigger(context_name="context")
def knowledge_article_orchestrator(context: df.DurableOrchestrationContext):
    input_data = context.get_input() or {}
    session_id = input_data.get("session_id", "")
    article_title = input_data.get("article_title", "")
    source_files = input_data.get("source_files", [])
    instance_id = input_data.get("instance_id", "")
    job_started_utc_iso = input_data.get("job_started_utc_iso", "")

    logger.info(
        "knowledge_article_orchestrator: session=%s title=%r count=%s",
        session_id,
        article_title,
        len(source_files),
    )

    result: Dict[str, Any] | None = None
    finalize_status = "failed"
    finalize_message = "Unknown error"

    try:
        context.set_custom_status("Running")
        init = yield context.call_activity("ka_initialize_activity", input_data)

        context.set_custom_status("Processing source files")
        per_file_tasks = [
            context.call_activity(
                "ka_process_source_file",
                {
                    "session_id": init.get("session_id"),
                    "article_title": article_title,
                    "file_path": item.get("path"),
                    "filename": item.get("filename", ""),
                },
            )
            for item in source_files
        ]
        file_results = yield context.task_all(per_file_tasks)

        context.set_custom_status("Creating Knowledge Article")
        result = yield context.call_activity(
            "ka_create_article_activity",
            {
                "session_id": init.get("session_id"),
                "article_title": article_title,
                "file_results": file_results,
            },
        )

        if result.get("status") == "success":
            finalize_status = "completed"
            finalize_message = result.get("message") or "Knowledge article generated successfully."
        else:
            finalize_message = (
                result.get("detail")
                or result.get("message")
                or "Knowledge article step failed"
            )

    except Exception as e:
        logger.exception("knowledge_article_orchestrator failed")
        finalize_message = str(e)
        result = {
            "status": "error",
            "detail": str(e),
            "session_id": session_id,
        }

    yield context.call_activity(
        "ka_job_table_finalize_activity",
        {
            "session_id": session_id,
            "instance_id": instance_id,
            "job_started_utc_iso": job_started_utc_iso,
            "process_status": finalize_status,
            "message": finalize_message,
        },
    )

    context.set_custom_status(
        "Completed" if finalize_status == "completed" else f"Failed: {finalize_message}"
    )
    return result


@myApp.activity_trigger(input_name="payload")
def ka_job_table_finalize_activity(payload: dict) -> dict:
    try_finalize_job(
        session_id=payload.get("session_id") or "",
        instance_id=payload.get("instance_id") or "",
        start_time_iso=payload.get("job_started_utc_iso") or "",
        process_status=payload.get("process_status") or "failed",
        message=payload.get("message") or "",
    )
    return {"ok": True}


@myApp.activity_trigger(input_name="payload")
def ka_initialize_activity(payload: dict) -> dict:
    session_id = payload.get("session_id")
    if not session_id:
        session_id = str(uuid.uuid4())
    validate_session_id(session_id)
    out = dict(payload)
    out["session_id"] = session_id
    return out


@myApp.activity_trigger(input_name="payload")
def ka_process_source_file(payload: dict) -> dict:
    """Extract text (or transcribe media) from one uploaded temp file."""
    filename = payload.get("filename") or "unknown"
    file_path = payload.get("file_path") or ""

    if not file_path or not os.path.isfile(file_path):
        return {
            "filename": filename,
            "file_path": file_path,
            "success": False,
            "error": "File not found or path invalid",
            "size_bytes": 0,
            "extracted_path": "",
        }

    try:
        size_bytes = os.path.getsize(file_path)
    except OSError as e:
        return {
            "filename": filename,
            "file_path": file_path,
            "success": False,
            "error": str(e),
            "size_bytes": 0,
            "extracted_path": "",
        }

    try:
        extracted_text = extract_text_from_local_file(file_path)
    except Exception as e:
        logger.exception("Extraction failed for %s", file_path)
        return {
            "filename": filename,
            "file_path": file_path,
            "success": False,
            "error": str(e),
            "size_bytes": size_bytes,
            "extracted_path": "",
        }

    session_id = payload.get("session_id") or ""
    extracted_dir = os.path.join(tempfile.gettempdir(), "sessions", session_id, "extracted")
    os.makedirs(extracted_dir, exist_ok=True)
    stem = re.sub(r"[^\w\-.]+", "_", os.path.splitext(filename)[0])[:80] or "source"
    extracted_path = os.path.join(
        extracted_dir, f"{uuid.uuid4().hex[:10]}_{stem}.txt"
    )
    try:
        with open(extracted_path, "w", encoding="utf-8") as tf:
            tf.write(extracted_text)
    except OSError as e:
        return {
            "filename": filename,
            "file_path": file_path,
            "success": False,
            "error": str(e),
            "size_bytes": size_bytes,
            "extracted_path": "",
        }

    logger.info(
        "ka_process_source_file: %s path=%s (%s bytes, %s chars -> %s) session=%s",
        filename,
        file_path,
        size_bytes,
        len(extracted_text),
        extracted_path,
        payload.get("session_id"),
    )
    return {
        "filename": filename,
        "file_path": file_path,
        "success": True,
        "error": None,
        "size_bytes": size_bytes,
        "extracted_path": extracted_path,
        "extracted_char_count": len(extracted_text),
    }


@myApp.activity_trigger(input_name="payload")
def ka_create_article_activity(payload: dict) -> dict:
    """Combine extracts, run LLM article generation, write .docx next to uploads (local disk only)."""
    session_id = payload.get("session_id")
    article_title = payload.get("article_title") or "Knowledge Article"
    file_results = payload.get("file_results") or []

    extractions = load_extractions_from_file_results(file_results)
    if not extractions:
        return {
            "status": "error",
            "session_id": session_id,
            "article_title": article_title,
            "detail": "No extracted text from any source file.",
            "file_results": file_results,
        }

    combined = build_combined_transcript(extractions)
    if not combined.strip():
        return {
            "status": "error",
            "session_id": session_id,
            "article_title": article_title,
            "detail": "Combined transcript is empty.",
            "file_results": file_results,
        }

    try:
        article_text, docx_bytes = generate_knowledge_article_docx(article_title, combined)
    except Exception as e:
        logger.exception("LLM / docx generation failed")
        return {
            "status": "error",
            "session_id": session_id,
            "article_title": article_title,
            "detail": str(e),
            "file_results": file_results,
        }

    session_root = os.path.join(tempfile.gettempdir(), "sessions", session_id)
    try:
        output_docx_path = write_output_docx(session_root, article_title, docx_bytes)
    except Exception as e:
        logger.exception("Writing output docx failed")
        return {
            "status": "error",
            "session_id": session_id,
            "article_title": article_title,
            "detail": str(e),
            "file_results": file_results,
        }

    preview_len = 2000
    return {
        "status": "success",
        "session_id": session_id,
        "article_title": article_title,
        "total_sources": len(file_results),
        "output_docx_path": output_docx_path,
        "article_text_preview": article_text[:preview_len]
        + ("…" if len(article_text) > preview_len else ""),
        "article_char_count": len(article_text),
        "message": "Knowledge article generated locally (no SharePoint).",
    }
