from functools import lru_cache
import logging
from typing import Optional

from app.core.config import get_settings
from app.domain.external.memory import MemoryProvider
from app.infrastructure.external.memory.claude_mem import ClaudeMemClient

logger = logging.getLogger(__name__)


@lru_cache()
def get_memory_provider() -> Optional[MemoryProvider]:
    """Get optional Claude-Mem memory provider when explicitly enabled."""
    settings = get_settings()
    if not settings.claude_mem_enabled:
        return None

    logger.info("Initializing Claude-Mem memory provider (url=%s)", settings.claude_mem_url)
    return ClaudeMemClient(
        base_url=settings.claude_mem_url,
        token=settings.claude_mem_token,
        allow_remote=settings.claude_mem_allow_remote,
    )


__all__ = ["ClaudeMemClient", "get_memory_provider"]
