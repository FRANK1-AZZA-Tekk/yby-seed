"""Notas do vault, episódios Mem0 e busca local."""

from src.memory.auto_note import (
    VOICE_SAVED_CONFIRMATION,
    AutoNoteResult,
    MemoryCandidate,
    auto_memory_enabled,
    classify_sensitivity,
    detect_memorizable,
    maybe_save_auto_note,
    summarize_for_note,
)
from src.memory.episode_guard import EpisodeGuard, episode_fingerprint
from src.memory.episode_pipeline import EpisodePipeline, EpisodeSaveResult
from src.memory.pending_queue import PendingEpisode, PendingEpisodeQueue
from src.memory.remote_store import Mem0HttpClient, RemoteStoreError, post_with_retry
from src.memory.vault import Hit, Vault, VaultError, vault_from_env

__all__ = [
    "AutoNoteResult",
    "EpisodeGuard",
    "EpisodePipeline",
    "EpisodeSaveResult",
    "Hit",
    "Mem0HttpClient",
    "MemoryCandidate",
    "PendingEpisode",
    "PendingEpisodeQueue",
    "RemoteStoreError",
    "VOICE_SAVED_CONFIRMATION",
    "Vault",
    "VaultError",
    "auto_memory_enabled",
    "classify_sensitivity",
    "detect_memorizable",
    "episode_fingerprint",
    "maybe_save_auto_note",
    "post_with_retry",
    "summarize_for_note",
    "vault_from_env",
]
