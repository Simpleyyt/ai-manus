from typing import Any, Dict, List, Optional, Protocol

from app.domain.models.tool_result import ToolResult


class MemoryProvider(Protocol):
    """Persistent memory service gateway interface."""

    async def health(self) -> ToolResult[Dict[str, Any]]:
        """Check whether the local memory worker is reachable and healthy."""
        ...

    async def search(
        self,
        query: str,
        project: str,
        obs_type: Optional[str] = None,
        limit: int = 10,
    ) -> ToolResult[Dict[str, Any]]:
        """Search index entries (with semantic fallback when query length >= 3)."""
        ...

    async def timeline(
        self,
        project: str,
        anchor: Optional[int] = None,
        query: Optional[str] = None,
        depth_before: int = 3,
        depth_after: int = 3,
    ) -> ToolResult[Dict[str, Any]]:
        """Retrieve chronological context around an anchor ID or query."""
        ...

    async def get_observations(
        self,
        ids: List[int],
        project: str,
        limit: Optional[int] = None,
    ) -> ToolResult[Dict[str, Any]]:
        """Fetch full observation records by integer IDs."""
        ...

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
        """Run 3-step progressive disclosure recall (search -> timeline -> batch)."""
        ...

    async def save_memory(
        self,
        text: str,
        project: str,
        title: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        cwd: Optional[str] = None,
    ) -> ToolResult[Dict[str, Any]]:
        """Persist a redacted observation to the memory worker."""
        ...
