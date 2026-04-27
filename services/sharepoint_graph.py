from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

import aiohttp
import utils.config as config


GRAPH_BASE_URL = "https://graph.microsoft.com/v1.0"
TOKEN_URL_TEMPLATE = "https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
TOKEN_REFRESH_BUFFER_SECONDS = 120
DEFAULT_GRAPH_TIMEOUT_SECONDS = 60
DEFAULT_GRAPH_MAX_CONCURRENCY = 5


class SharePointGraphError(Exception):
    """Raised when SharePoint Graph browsing cannot complete."""


@dataclass(frozen=True)
class ParsedSharePointPath:
    original_input: str
    hostname: str
    normalized_path: str


@dataclass(frozen=True)
class ResolvedSharePointPath:
    original_input: str
    hostname: str
    site_path: str
    drive_name: str
    folder_path: str
    site_id: str
    drive_id: str
    item_id: str
    item_name: str


class SharePointGraphService:
    def __init__(self) -> None:
        self.tenant_id = (config.TENANT_ID or os.getenv("TENANT_ID") or "").strip()
        self.client_id = (config.CLIENT_ID or os.getenv("CLIENT_ID") or "").strip()
        self.client_secret = (config.CLIENT_SECRET or os.getenv("CLIENT_SECRET") or "").strip()

        if not self.tenant_id or not self.client_id or not self.client_secret:
            raise ValueError("TENANT_ID, CLIENT_ID, and CLIENT_SECRET are required")

        max_concurrency_raw = (
            config.GRAPH_MAX_CONCURRENCY
            or os.getenv("GRAPH_MAX_CONCURRENCY")
            or str(DEFAULT_GRAPH_MAX_CONCURRENCY)
        )
        try:
            max_concurrency = max(1, int(max_concurrency_raw))
        except ValueError:
            max_concurrency = DEFAULT_GRAPH_MAX_CONCURRENCY

        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._token_lock = asyncio.Lock()
        self._site_cache: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self._drives_cache: Dict[str, List[Dict[str, Any]]] = {}
        self._token: Optional[str] = None
        self._token_expires_at: float = 0.0

    def clear_caches(self) -> None:
        self._site_cache.clear()
        self._drives_cache.clear()
        self._token = None
        self._token_expires_at = 0.0

    async def browse_paths(
        self,
        sharepoint_paths: List[str],
        *,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        if force_refresh:
            self.clear_caches()

        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=DEFAULT_GRAPH_TIMEOUT_SECONDS)) as session:
            results = await asyncio.gather(
                *[self._browse_single_path(session, raw_path) for raw_path in sharepoint_paths],
                return_exceptions=True,
            )

        response_results = []
        for raw_path, result in zip(sharepoint_paths, results):
            if isinstance(result, Exception):
                response_results.append(
                    {
                        "path": raw_path,
                        "success": False,
                        "error": str(result),
                    }
                )
                continue
            response_results.append(
                {
                    "path": raw_path,
                    "success": True,
                    "tree": result["tree"],
                }
            )

        return {"success": True, "results": response_results}

    async def list_drives(
        self,
        sharepoint_url: str,
        *,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        if force_refresh:
            self.clear_caches()

        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=DEFAULT_GRAPH_TIMEOUT_SECONDS)
        ) as session:
            parsed = self._parse_input_path(sharepoint_url)
            site = await self._resolve_site_only(session, parsed)
            drives = await self._get_drives(session, site["id"])

        return {
            "success": True,
            "hostname": parsed.hostname,
            "site_path": parsed.normalized_path,
            "site_id": site["id"],
            "drives": [
                {
                    "id": drive.get("id", ""),
                    "name": drive.get("name", ""),
                    "web_url": drive.get("webUrl", ""),
                    "drive_type": drive.get("driveType", ""),
                }
                for drive in drives
            ],
        }

    async def _browse_single_path(self, session: aiohttp.ClientSession, raw_path: str) -> Dict[str, Any]:
        parsed = self._parse_input_path(raw_path)
        resolved = await self._resolve_path(session, parsed)
        tree = await self._build_tree(session, resolved)
        return {"resolved": resolved, "tree": tree}

    def _parse_input_path(self, raw_path: str) -> ParsedSharePointPath:
        value = (raw_path or "").strip()
        if not value:
            raise ValueError("SharePoint path cannot be empty")

        if "://" not in value and not value.startswith("//"):
            if value.startswith("/"):
                raise ValueError("SharePoint path must include a hostname or full URL")
            value = f"https://{value}"

        parsed = urlparse(value)
        hostname = (parsed.hostname or "").strip().lower()
        if not hostname:
            raise ValueError(f"Could not parse hostname from SharePoint path: {raw_path}")

        normalized_path = self._extract_server_relative_path(parsed)
        if not normalized_path.startswith("/"):
            normalized_path = f"/{normalized_path}"
        normalized_path = normalized_path.rstrip("/") or "/"

        return ParsedSharePointPath(
            original_input=raw_path,
            hostname=hostname,
            normalized_path=normalized_path,
        )

    def _extract_server_relative_path(self, parsed) -> str:
        query = parse_qs(parsed.query or "", keep_blank_values=False)
        for key in ("id", "RootFolder"):
            values = query.get(key)
            if values:
                candidate = unquote(values[0]).strip()
                if candidate.startswith("/"):
                    return candidate

        raw_path = unquote(parsed.path or "").strip() or "/"
        forms_marker = "/Forms/"
        marker_index = raw_path.find(forms_marker)
        if marker_index >= 0:
            raw_path = raw_path[:marker_index]
        return raw_path

    async def _resolve_path(
        self,
        session: aiohttp.ClientSession,
        parsed: ParsedSharePointPath,
    ) -> ResolvedSharePointPath:
        segments = [segment for segment in parsed.normalized_path.split("/") if segment]
        if len(segments) < 3:
            raise ValueError(
                "SharePoint path must include a site path and document library, "
                f"received: {parsed.normalized_path}"
            )

        candidate_site_paths = self._candidate_site_paths(segments)
        candidate_errors: List[str] = []
        for site_path, remaining_segments in candidate_site_paths:
            site = await self._try_get_site(session, parsed.hostname, site_path)
            if not site:
                continue
            if not remaining_segments:
                raise ValueError(
                    "SharePoint path must include a document library after the site path"
                )

            drive_name = unquote(remaining_segments[0]).strip()
            folder_path = "/".join(unquote(segment).strip() for segment in remaining_segments[1:] if segment.strip())
            drives = await self._get_drives(session, site["id"])
            drive = next(
                (
                    item
                    for item in drives
                    if (item.get("name") or "").strip().lower() == drive_name.lower()
                ),
                None,
            )
            if not drive:
                candidate_errors.append(
                    f"Drive '{drive_name}' was not found in site '{site_path}'"
                )
                continue

            try:
                item = await self._resolve_drive_item(session, drive["id"], folder_path)
            except SharePointGraphError as exc:
                candidate_errors.append(
                    f"Site '{site_path}' drive '{drive_name}' failed to resolve item '{folder_path}': {exc}"
                )
                continue

            return ResolvedSharePointPath(
                original_input=parsed.original_input,
                hostname=parsed.hostname,
                site_path=site_path,
                drive_name=drive_name,
                folder_path=folder_path,
                site_id=site["id"],
                drive_id=drive["id"],
                item_id=item["id"],
                item_name=item.get("name") or drive_name,
            )

        if candidate_errors:
            raise SharePointGraphError("; ".join(candidate_errors))

        raise SharePointGraphError(
            f"Could not resolve a SharePoint site from path '{parsed.normalized_path}'"
        )

    async def _resolve_site_only(
        self,
        session: aiohttp.ClientSession,
        parsed: ParsedSharePointPath,
    ) -> Dict[str, Any]:
        segments = [segment for segment in parsed.normalized_path.split("/") if segment]
        if len(segments) < 2:
            raise ValueError(
                "SharePoint site URL must include a site path, "
                f"received: {parsed.normalized_path}"
            )

        site = await self._try_get_site(session, parsed.hostname, parsed.normalized_path)
        if not site:
            raise SharePointGraphError(
                f"Could not resolve site '{parsed.normalized_path}' on '{parsed.hostname}'"
            )
        return site

    def _candidate_site_paths(self, segments: List[str]) -> List[Tuple[str, List[str]]]:
        candidates: List[Tuple[str, List[str]]] = []
        for index in range(len(segments) - 1, 1, -1):
            site_path = "/" + "/".join(segments[:index])
            remaining_segments = segments[index:]
            candidates.append((site_path, remaining_segments))
        return candidates

    async def _try_get_site(
        self,
        session: aiohttp.ClientSession,
        hostname: str,
        site_path: str,
    ) -> Optional[Dict[str, Any]]:
        cache_key = (hostname, site_path)
        if cache_key in self._site_cache:
            return self._site_cache[cache_key]

        try:
            site = await self._graph_get(session, f"/sites/{hostname}:{site_path}")
        except SharePointGraphError as exc:
            if "HTTP 404" in str(exc):
                return None
            raise

        self._site_cache[cache_key] = site
        return site

    async def _get_drives(self, session: aiohttp.ClientSession, site_id: str) -> List[Dict[str, Any]]:
        if site_id in self._drives_cache:
            return self._drives_cache[site_id]

        drives = await self._graph_get_paged(session, f"/sites/{site_id}/drives")
        self._drives_cache[site_id] = drives
        return drives

    async def _resolve_drive_item(
        self,
        session: aiohttp.ClientSession,
        drive_id: str,
        folder_path: str,
    ) -> Dict[str, Any]:
        if not folder_path:
            return await self._graph_get(session, f"/drives/{drive_id}/root")

        encoded_path = "/".join(self._encode_path_segment(segment) for segment in folder_path.split("/") if segment)
        return await self._graph_get(session, f"/drives/{drive_id}/root:/{encoded_path}")

    async def _build_tree(
        self,
        session: aiohttp.ClientSession,
        resolved: ResolvedSharePointPath,
    ) -> Dict[str, Any]:
        item = await self._graph_get(session, f"/drives/{resolved.drive_id}/items/{resolved.item_id}")
        initial_relative_path = resolved.folder_path if resolved.folder_path else ""
        return await self._tree_from_item(
            session,
            resolved.drive_id,
            item,
            initial_relative_path,
            is_root=True,
        )

    async def _tree_from_item(
        self,
        session: aiohttp.ClientSession,
        drive_id: str,
        item: Dict[str, Any],
        relative_path: str,
        *,
        is_root: bool = False,
    ) -> Dict[str, Any]:
        name = item.get("name") or ""
        item_id = item.get("id") or ""
        web_url = item.get("webUrl") or ""
        current_path = relative_path or name

        if item.get("folder") is not None:
            children = await self._list_children(session, drive_id, item_id)
            child_trees = await asyncio.gather(
                *[
                    self._tree_from_item(
                        session,
                        drive_id,
                        child,
                        self._join_folder_path("" if is_root and not relative_path else current_path, child.get("name") or ""),
                    )
                    for child in children
                ]
            )
            return {
                "name": name,
                "type": "folder",
                "web_url": web_url,
                "children": child_trees,
                "drive_id": drive_id,
                "item_id": item_id,
            }

        return {
            "name": name,
            "type": "file",
            "web_url": web_url,
            "file_path": current_path,
            "drive_id": drive_id,
            "item_id": item_id,
        }

    async def _list_children(
        self,
        session: aiohttp.ClientSession,
        drive_id: str,
        item_id: str,
    ) -> List[Dict[str, Any]]:
        return await self._graph_get_paged(session, f"/drives/{drive_id}/items/{item_id}/children")

    async def _graph_get_paged(
        self,
        session: aiohttp.ClientSession,
        path_or_url: str,
    ) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        next_ref: Optional[str] = path_or_url

        while next_ref:
            payload = await self._graph_get(session, next_ref)
            items.extend(payload.get("value", []))
            next_ref = payload.get("@odata.nextLink")

        return items

    async def _graph_get(self, session: aiohttp.ClientSession, path_or_url: str) -> Dict[str, Any]:
        token = await self._get_access_token(session)
        url = path_or_url if path_or_url.startswith("http") else f"{GRAPH_BASE_URL}{path_or_url}"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }

        async with self._semaphore:
            async with session.get(url, headers=headers) as response:
                text = await response.text()
                if response.status >= 400:
                    raise SharePointGraphError(
                        f"Graph request failed with HTTP {response.status}: {text[:500]}"
                    )
                if not text:
                    return {}
                return await response.json()

    async def _get_access_token(self, session: aiohttp.ClientSession) -> str:
        now = time.time()
        if self._token and now < self._token_expires_at:
            return self._token

        async with self._token_lock:
            now = time.time()
            if self._token and now < self._token_expires_at:
                return self._token

            data = {
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "client_credentials",
                "scope": "https://graph.microsoft.com/.default",
            }
            token_url = TOKEN_URL_TEMPLATE.format(tenant_id=self.tenant_id)

            async with session.post(token_url, data=data) as response:
                text = await response.text()
                if response.status >= 400:
                    raise SharePointGraphError(
                        f"Token request failed with HTTP {response.status}: {text[:500]}"
                    )
                payload = await response.json()

            access_token = payload.get("access_token")
            expires_in = int(payload.get("expires_in", 3600))
            if not access_token:
                raise SharePointGraphError("Token response did not include access_token")

            refresh_buffer = min(TOKEN_REFRESH_BUFFER_SECONDS, max(0, expires_in // 10))
            self._token = access_token
            self._token_expires_at = time.time() + max(0, expires_in - refresh_buffer)
            return access_token

    def _encode_path_segment(self, segment: str) -> str:
        # Microsoft Graph path addressing expects encoded path segments but preserves '/'
        from urllib.parse import quote

        return quote(segment, safe="")

    def _join_folder_path(self, parent_path: str, name: str) -> str:
        if not parent_path:
            return name
        if parent_path.endswith(f"/{name}") or parent_path == name:
            return parent_path
        return f"{parent_path}/{name}"
