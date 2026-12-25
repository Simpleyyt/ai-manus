"""Opt-in Claude-Mem local HTTP worker client (`http://127.0.0.1:37777`).

Enforces verified worker routes, 3-step progressive disclosure with
``countAccess: false`` on automated reads, strict project isolation,
loopback-by-default transport safety, and iterative fixed-point redaction
of nested/unclosed ``<private>`` tags and credentials before saving.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

import httpx

from app.domain.external.memory import MemoryProvider
from app.domain.models.tool_result import ToolResult

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "http://127.0.0.1:37777"
USER_AGENT = "claude-mem-ai-manus/0.1.0"
DEFAULT_TIMEOUT_SECONDS = 10.0
DEFAULT_MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_FORBIDDEN_BROWSER_HEADERS = ("origin", "referer", "sec-fetch-")

_OBS_ID_RE = re.compile(r"#(\d+)\b")
_CLOSED_PRIVATE_RE = re.compile(
    r"<private\b[^>]*>(?:(?!</?private\b).)*?</private\s*>",
    re.IGNORECASE | re.DOTALL,
)
_UNCLOSED_PRIVATE_RE = re.compile(
    r"<private\b[^>]*>.*$",
    re.IGNORECASE | re.DOTALL,
)
_STRAY_CLOSE_PRIVATE_RE = re.compile(r"</private\s*>", re.IGNORECASE)

_PRIVATE_KEY_BLOCK_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|$)",
    re.IGNORECASE,
)
_BEARER_RE = re.compile(r"\bbearer\s+[A-Za-z0-9._~+/=-]{6,}", re.IGNORECASE)
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (_PRIVATE_KEY_BLOCK_RE, "[REDACTED_PRIVATE_KEY]"),
    (_BEARER_RE, "Bearer [REDACTED]"),
    (re.compile(r"\bsk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{8,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{12,}\b"), "[REDACTED_TOKEN]"),
    (re.compile(r"\bgh[opusr]_[A-Za-z0-9_]{8,}\b"), "[REDACTED_TOKEN]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{10,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bAKIA[0-9A-Z]{12,}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"\bxox[bpas]-[0-9A-Za-z-]{8,}\b"), "[REDACTED_SLACK_TOKEN]"),
)


def validate_worker_url(base_url: str, *, allow_remote: bool = False) -> str:
    """Validate and normalize the Claude-Mem worker base URL."""
    raw = (base_url or "").strip()
    if not raw:
        raise ValueError("Claude-Mem base URL must not be empty")

    parsed = urlsplit(raw)
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"Unsupported Claude-Mem URL scheme: {parsed.scheme!r}")
    if parsed.username or parsed.password:
        raise ValueError("Claude-Mem URL must not embed credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("Claude-Mem base URL must not include query or fragment")

    hostname = (parsed.hostname or "").lower()
    if not hostname:
        raise ValueError("Claude-Mem URL must include a hostname")
    if not allow_remote and hostname not in _LOOPBACK_HOSTS:
        raise ValueError(
            f"Refusing non-loopback Claude-Mem host {hostname!r} without allow_remote=True"
        )

    netloc = parsed.netloc
    path = parsed.path.rstrip("/")
    return f"{scheme}://{netloc}{path}"


def strip_private_tags(value: str) -> str:
    """Iteratively strip nested/reconstructed and unclosed <private> blocks to EOF."""
    current = value
    while True:
        updated = current
        while True:
            inner = _CLOSED_PRIVATE_RE.sub("", updated)
            if inner == updated:
                break
            updated = inner
        updated = _UNCLOSED_PRIVATE_RE.sub("", updated)
        updated = _STRAY_CLOSE_PRIVATE_RE.sub("", updated)
        if updated == current:
            return updated
        current = updated


def redact_sensitive_text(value: str) -> str:
    """Strip <private> blocks (nested and unclosed) and scrub credentials."""
    if not value:
        return value
    cleaned = strip_private_tags(value)
    for pattern, replacement in _SECRET_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def redact_metadata(value: Any) -> Any:
    """Recursively redact metadata keys and values."""
    if isinstance(value, str):
        return redact_sensitive_text(value)
    if isinstance(value, dict):
        redacted: Dict[str, Any] = {}
        for key, item in value.items():
            clean_key = redact_sensitive_text(key) if isinstance(key, str) else str(key)
            redacted[clean_key] = redact_metadata(item)
        return redacted
    if isinstance(value, (list, tuple)):
        return [redact_metadata(item) for item in value]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return redact_sensitive_text(str(value))


def _validate_project(project: Optional[str]) -> str:
    """Fail closed when project is missing, None, empty, or whitespace-only."""
    if not isinstance(project, str) or not project.strip():
        raise ValueError("project is required and must be a non-empty string")
    return project.strip()


def _matches_project(item: Any, project: str) -> bool:
    if not isinstance(item, dict):
        return False
    if "project" in item:
        return item.get("project") == project
    return True


def _filter_by_project(items: Any, project: str) -> List[Dict[str, Any]]:
    if not isinstance(items, list):
        return []
    return [item for item in items if _matches_project(item, project)]


def _parse_observation_ids(text: str) -> List[int]:
    ids: List[int] = []
    seen: set[int] = set()
    for match in _OBS_ID_RE.findall(text or ""):
        obs_id = int(match)
        if obs_id not in seen:
            seen.add(obs_id)
            ids.append(obs_id)
    return ids


def _extract_search_ids(observations: List[Dict[str, Any]]) -> List[int]:
    ids: List[int] = []
    seen: set[int] = set()
    for item in observations:
        raw_id = item.get("id")
        if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id > 0:
            if raw_id not in seen:
                seen.add(raw_id)
                ids.append(raw_id)
    return ids


class ClaudeMemClient(MemoryProvider):
    """Async HTTP client for the local Claude-Mem worker (:37777)."""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        token: Optional[str] = None,
        *,
        allow_remote: bool = False,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ):
        self.base_url = validate_worker_url(base_url, allow_remote=allow_remote)
        self.token = token.strip() if isinstance(token, str) and token.strip() else None
        self.allow_remote = allow_remote
        self.timeout = timeout
        self.max_response_bytes = max_response_bytes
        self._transport = transport

    def _build_headers(self, *, json_body: bool = False) -> Dict[str, str]:
        headers: Dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        if json_body:
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["X-Claude-Mem-Token"] = self.token
            headers["Authorization"] = f"Bearer {self.token}"
        # Belt-and-suspenders guard: never emit browser headers.
        return {
            k: v
            for k, v in headers.items()
            if not k.lower().startswith(_FORBIDDEN_BROWSER_HEADERS)
        }

    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_payload: Optional[Dict[str, Any]] = None,
    ) -> Any:
        url = f"{self.base_url}{path}"
        headers = self._build_headers(json_body=json_payload is not None)
        async with httpx.AsyncClient(
            timeout=self.timeout,
            transport=self._transport,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            async with client.stream(
                method,
                url,
                params=params,
                json=json_payload,
                headers=headers,
            ) as response:
                if 300 <= response.status_code < 400:
                    raise ValueError(
                        f"Unexpected redirect ({response.status_code}) from Claude-Mem worker"
                    )
                response.raise_for_status()

                content_length = response.headers.get("content-length")
                if content_length is not None:
                    try:
                        if int(content_length) > self.max_response_bytes:
                            raise ValueError("Claude-Mem response exceeded max_response_bytes")
                    except ValueError as exc:
                        if "exceeded" in str(exc):
                            raise

                chunks: List[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > self.max_response_bytes:
                        raise ValueError("Claude-Mem response exceeded max_response_bytes")
                    chunks.append(chunk)

                raw = b"".join(chunks)
                if not raw:
                    return {}
                return json.loads(raw.decode("utf-8"))

    async def health(self) -> ToolResult[Dict[str, Any]]:
        """Probe GET /api/health without crashing when worker is offline."""
        try:
            data = await self._request_json("GET", "/api/health")
            if not isinstance(data, dict):
                data = {"raw": data}
            return ToolResult(success=True, data=data)
        except Exception as exc:
            logger.warning("Claude-Mem health check failed: %s", exc)
            return ToolResult(
                success=False,
                message=f"Claude-Mem worker unavailable: {exc}",
                data={"status": "offline"},
            )

    async def search(
        self,
        query: str,
        project: str,
        obs_type: Optional[str] = None,
        limit: int = 10,
    ) -> ToolResult[Dict[str, Any]]:
        """Step 1 index discovery via GET /api/search?format=json (+ semantic fallback)."""
        try:
            clean_project = _validate_project(project)
        except ValueError as exc:
            return ToolResult(
                success=False,
                message=str(exc),
                data={
                    "observations": [],
                    "sessions": [],
                    "prompts": [],
                    "semantic_ids": [],
                    "totalResults": 0,
                    "query": query,
                },
            )

        clean_query = (query or "").strip()
        bounded_limit = max(1, min(int(limit), 50))
        params: Dict[str, Any] = {
            "query": clean_query,
            "project": clean_project,
            "limit": bounded_limit,
            "format": "json",
        }
        if obs_type and obs_type.strip():
            params["type"] = obs_type.strip()

        try:
            data = await self._request_json("GET", "/api/search", params=params)
            if not isinstance(data, dict):
                raise ValueError("Unexpected /api/search response shape")

            observations = _filter_by_project(data.get("observations"), clean_project)
            sessions = _filter_by_project(data.get("sessions"), clean_project)
            prompts = _filter_by_project(data.get("prompts"), clean_project)

            semantic_context = ""
            semantic_ids: List[int] = []
            # Step 1b: semantic fallback only when Step 1 returned no observation IDs
            # AND query length >= 3 characters.
            if not _extract_search_ids(observations) and len(clean_query) >= 3:
                try:
                    sem_data = await self._request_json(
                        "POST",
                        "/api/context/semantic",
                        json_payload={
                            "q": clean_query,
                            "project": clean_project,
                            "limit": bounded_limit,
                            "format": "index",
                        },
                    )
                    if isinstance(sem_data, dict):
                        semantic_context = str(sem_data.get("context") or "")
                        semantic_ids = _parse_observation_ids(semantic_context)
                except Exception as sem_exc:
                    logger.debug("Claude-Mem semantic fallback unavailable: %s", sem_exc)

            return ToolResult(
                success=True,
                data={
                    "observations": observations,
                    "sessions": sessions,
                    "prompts": prompts,
                    "semantic_context": semantic_context,
                    "semantic_ids": semantic_ids,
                    "totalResults": len(observations) + len(sessions) + len(prompts) + len(semantic_ids),
                    "query": clean_query,
                    "project": clean_project,
                },
            )
        except Exception as exc:
            logger.warning("Claude-Mem search failed: %s", exc)
            return ToolResult(
                success=False,
                message=f"Claude-Mem search failed: {exc}",
                data={
                    "observations": [],
                    "sessions": [],
                    "prompts": [],
                    "semantic_context": "",
                    "semantic_ids": [],
                    "totalResults": 0,
                    "query": clean_query,
                    "project": clean_project,
                },
            )

    async def timeline(
        self,
        project: str,
        anchor: Optional[int] = None,
        query: Optional[str] = None,
        depth_before: int = 3,
        depth_after: int = 3,
    ) -> ToolResult[Dict[str, Any]]:
        """Step 2 chronological context via GET /api/timeline (anchor XOR query)."""
        try:
            clean_project = _validate_project(project)
            clean_query = query.strip() if isinstance(query, str) and query.strip() else None
            has_anchor = anchor is not None
            has_query = clean_query is not None
            if has_anchor == has_query:
                raise ValueError(
                    "Exactly one of 'anchor' or 'query' must be provided (mutually exclusive)"
                )
            if has_anchor and (isinstance(anchor, bool) or not isinstance(anchor, int) or anchor <= 0):
                raise ValueError("anchor must be a positive integer observation ID")
        except ValueError as exc:
            return ToolResult(
                success=False,
                message=str(exc),
                data={"text": "", "ids": [], "project": project},
            )

        params: Dict[str, Any] = {
            "project": clean_project,
            "depth_before": max(0, int(depth_before)),
            "depth_after": max(0, int(depth_after)),
        }
        if anchor is not None:
            params["anchor"] = anchor
        else:
            params["query"] = clean_query

        try:
            data = await self._request_json("GET", "/api/timeline", params=params)
            if not isinstance(data, dict):
                raise ValueError("Unexpected /api/timeline response shape")
            content = data.get("content")
            text = ""
            if isinstance(content, list) and content:
                first = content[0]
                if isinstance(first, dict):
                    text = str(first.get("text") or "")
            ids = _parse_observation_ids(text)
            return ToolResult(
                success=True,
                data={"text": text, "ids": ids, "project": clean_project},
            )
        except Exception as exc:
            logger.warning("Claude-Mem timeline failed: %s", exc)
            return ToolResult(
                success=False,
                message=f"Claude-Mem timeline failed: {exc}",
                data={"text": "", "ids": [], "project": clean_project},
            )

    async def get_observations(
        self,
        ids: List[int],
        project: str,
        limit: Optional[int] = None,
    ) -> ToolResult[Dict[str, Any]]:
        """Step 3 full observations via POST /api/observations/batch (countAccess=False)."""
        try:
            clean_project = _validate_project(project)
        except ValueError as exc:
            return ToolResult(
                success=False,
                message=str(exc),
                data={"observations": [], "count": 0},
            )

        clean_ids: List[int] = []
        seen: set[int] = set()
        for raw_id in ids or []:
            if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id > 0:
                if raw_id not in seen:
                    seen.add(raw_id)
                    clean_ids.append(raw_id)

        if not clean_ids:
            return ToolResult(
                success=True,
                data={"observations": [], "count": 0, "project": clean_project},
            )

        effective_limit = max(1, min(int(limit) if limit is not None else len(clean_ids), 100))
        payload = {
            "ids": clean_ids,
            "project": clean_project,
            "countAccess": False,
            "limit": effective_limit,
        }
        try:
            data = await self._request_json(
                "POST", "/api/observations/batch", json_payload=payload
            )
            if isinstance(data, list):
                raw_observations = data
            elif isinstance(data, dict):
                raw_observations = data.get("observations") or []
            else:
                raise ValueError("Unexpected /api/observations/batch response shape")

            observations = _filter_by_project(raw_observations, clean_project)
            return ToolResult(
                success=True,
                data={
                    "observations": observations,
                    "count": len(observations),
                    "project": clean_project,
                },
            )
        except Exception as exc:
            logger.warning("Claude-Mem batch fetch failed: %s", exc)
            return ToolResult(
                success=False,
                message=f"Claude-Mem batch fetch failed: {exc}",
                data={"observations": [], "count": 0, "project": clean_project},
            )

    async def recall(
        self,
        query: str,
        project: str,
        obs_type: Optional[str] = None,
        limit: int = 5,
        include_timeline: bool = True,
        depth_before: int = 2,
        depth_after: int = 2,
    ) -> ToolResult[Dict[str, Any]]:
        """3-step progressive disclosure: search -> optional timeline -> batch fetch."""
        search_result = await self.search(
            query=query,
            project=project,
            obs_type=obs_type,
            limit=limit,
        )
        if not search_result.success:
            return search_result

        sdata = search_result.data or {}
        candidate_ids = _extract_search_ids(sdata.get("observations") or [])
        for sem_id in sdata.get("semantic_ids") or []:
            if sem_id not in candidate_ids:
                candidate_ids.append(sem_id)

        timeline_text = ""
        if include_timeline and candidate_ids:
            tl_result = await self.timeline(
                project=project,
                anchor=candidate_ids[0],
                depth_before=depth_before,
                depth_after=depth_after,
            )
            if tl_result.success and tl_result.data:
                timeline_text = tl_result.data.get("text") or ""

        bounded_ids = candidate_ids[: max(1, min(int(limit), 50))]
        observations: List[Dict[str, Any]] = []
        if bounded_ids:
            batch_result = await self.get_observations(
                ids=bounded_ids,
                project=project,
                limit=len(bounded_ids),
            )
            if not batch_result.success:
                return batch_result
            observations = (batch_result.data or {}).get("observations") or []

        return ToolResult(
            success=True,
            data={
                "query": sdata.get("query", query),
                "project": sdata.get("project", project),
                "observations": observations,
                "sessions": sdata.get("sessions") or [],
                "prompts": sdata.get("prompts") or [],
                "timeline": timeline_text,
                "semantic_context": sdata.get("semantic_context") or "",
                "totalResults": len(observations),
            },
        )

    async def save_memory(
        self,
        text: str,
        project: str,
        title: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        cwd: Optional[str] = None,
    ) -> ToolResult[Dict[str, Any]]:
        """Opt-in durable save via POST /api/memory/save with full pre-save redaction."""
        try:
            clean_project = _validate_project(project)
        except ValueError as exc:
            return ToolResult(success=False, message=str(exc), data={"saved": False})

        redacted_text = redact_sensitive_text(text or "").strip()
        if not redacted_text:
            return ToolResult(
                success=False,
                message="Memory text is empty after redaction; nothing saved",
                data={"saved": False, "skipped": True},
            )

        payload: Dict[str, Any] = {
            "text": redacted_text,
            "project": clean_project,
        }
        if title is not None:
            redacted_title = redact_sensitive_text(title).strip()
            if redacted_title:
                payload["title"] = redacted_title
        if metadata is not None:
            payload["metadata"] = redact_metadata(metadata)
        if cwd is not None and cwd.strip():
            payload["cwd"] = cwd.strip()

        try:
            data = await self._request_json("POST", "/api/memory/save", json_payload=payload)
            if not isinstance(data, dict):
                data = {"raw": data}
            return ToolResult(success=True, data=data)
        except Exception as exc:
            logger.warning("Claude-Mem save failed: %s", exc)
            return ToolResult(
                success=False,
                message=f"Claude-Mem save failed: {exc}",
                data={"saved": False},
            )
