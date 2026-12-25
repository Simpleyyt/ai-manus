"""Opt-in Claude-Mem progressive disclosure toolkit for AI Manus agents."""

from typing import Any, Dict, List, Optional

from app.domain.external.memory import MemoryProvider
from app.domain.models.tool_result import ToolResult
from app.domain.services.tools.base import BaseToolkit, tool


class ClaudeMemToolkit(BaseToolkit):
    """Domain toolkit exposing Claude-Mem 3-step recall and opt-in save."""

    name: str = "claude_mem"
    instructions: str = """
- Use progressive disclosure when recalling past project work: call `claude_mem_search` or `claude_mem_recall` first, inspect `claude_mem_timeline` around promising IDs, and fetch details with `claude_mem_get_observations`
- Always scope memory operations to an explicit `project` identifier
- Only call `claude_mem_save` for durable decisions or verified fixes when explicitly requested; never store credentials or secrets
"""

    def __init__(
        self,
        memory_provider: MemoryProvider,
        default_project: Optional[str] = None,
    ):
        super().__init__()
        self._memory = memory_provider
        self._default_project = (
            default_project.strip()
            if isinstance(default_project, str) and default_project.strip()
            else None
        )

    def _resolve_project(self, project: Optional[str]) -> Optional[str]:
        if isinstance(project, str):
            return project
        return self._default_project

    @tool
    async def claude_mem_health(self) -> ToolResult:
        """Check whether the local Claude-Mem memory worker is reachable."""
        return await self._memory.health()

    @tool
    async def claude_mem_search(
        self,
        query: str,
        project: Optional[str] = None,
        limit: int = 10,
        obs_type: Optional[str] = None,
    ) -> ToolResult:
        """Search compact memory index entries for a project.

        Args:
            query: Search query terms.
            project: Project identifier (uses configured default if omitted).
            limit: Maximum number of index results to return.
            obs_type: (Optional) Observation type filter (e.g. decision, bugfix).
        """
        return await self._memory.search(
            query=query,
            project=self._resolve_project(project) or "",
            obs_type=obs_type,
            limit=limit,
        )

    @tool
    async def claude_mem_timeline(
        self,
        project: Optional[str] = None,
        anchor: Optional[int] = None,
        query: Optional[str] = None,
        depth_before: int = 3,
        depth_after: int = 3,
    ) -> ToolResult:
        """Fetch chronological timeline context around an anchor ID or query.

        Args:
            project: Project identifier (uses configured default if omitted).
            anchor: (Optional) Integer observation ID to center the timeline on (mutually exclusive with query).
            query: (Optional) Search query to locate an anchor (mutually exclusive with anchor).
            depth_before: Number of entries before the anchor.
            depth_after: Number of entries after the anchor.
        """
        return await self._memory.timeline(
            project=self._resolve_project(project) or "",
            anchor=anchor,
            query=query,
            depth_before=depth_before,
            depth_after=depth_after,
        )

    @tool
    async def claude_mem_get_observations(
        self,
        ids: List[int],
        project: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> ToolResult:
        """Fetch full observation records for selected IDs from search or timeline.

        Args:
            ids: List of positive integer observation IDs.
            project: Project identifier (uses configured default if omitted).
            limit: (Optional) Maximum number of records to return.
        """
        return await self._memory.get_observations(
            ids=ids,
            project=self._resolve_project(project) or "",
            limit=limit,
        )

    @tool
    async def claude_mem_recall(
        self,
        query: str,
        project: Optional[str] = None,
        limit: int = 5,
        obs_type: Optional[str] = None,
        include_timeline: bool = True,
        depth_before: int = 2,
        depth_after: int = 2,
    ) -> ToolResult:
        """Recall past project decisions and context using 3-step progressive disclosure.

        Args:
            query: Search query terms.
            project: Project identifier (uses configured default if omitted).
            limit: Maximum number of full observations to return.
            obs_type: (Optional) Observation type filter.
            include_timeline: Whether to include surrounding timeline context for the top match.
            depth_before: Timeline entries before the top anchor.
            depth_after: Timeline entries after the top anchor.
        """
        return await self._memory.recall(
            query=query,
            project=self._resolve_project(project) or "",
            obs_type=obs_type,
            limit=limit,
            include_timeline=include_timeline,
            depth_before=depth_before,
            depth_after=depth_after,
        )

    @tool
    async def claude_mem_save(
        self,
        text: str,
        project: Optional[str] = None,
        title: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        cwd: Optional[str] = None,
    ) -> ToolResult:
        """Explicitly save a durable decision or verified fix to Claude-Mem.

        Args:
            text: Memory content to persist (private tags and secrets are redacted before saving).
            project: Required project identifier (uses configured default if omitted).
            title: (Optional) Short descriptive title.
            metadata: (Optional) Structured metadata dictionary.
            cwd: (Optional) Working directory associated with the memory.
        """
        return await self._memory.save_memory(
            text=text,
            project=self._resolve_project(project) or "",
            title=title,
            metadata=metadata,
            cwd=cwd,
        )
