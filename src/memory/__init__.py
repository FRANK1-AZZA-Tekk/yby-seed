"""Notas do vault, episódios Mem0 e busca local (palavra-chave e semântica)."""

from src.memory.auto_note import (
    LLM_CLASSIFIER_FEW_SHOT_PROMPT,
    LLM_CLASSIFIER_TIMEOUT_SECONDS,
    VOICE_SAVED_CONFIRMATION,
    AutoNoteClassifierError,
    AutoNoteResult,
    LLMClassification,
    MemoryCandidate,
    auto_memory_enabled,
    classify_sensitivity,
    classify_with_local_llm,
    detect_memorizable,
    maybe_save_auto_note,
    parse_llm_classification,
    summarize_for_note,
)
from src.memory.episode_guard import EpisodeGuard, episode_fingerprint
from src.memory.episode_pipeline import EpisodePipeline, EpisodeSaveResult
from src.memory.pending_queue import PendingEpisode, PendingEpisodeQueue
from src.memory.remote_store import Mem0HttpClient, RemoteStoreError, post_with_retry
from src.memory.semantic import (
    EmbeddingProvider,
    EmbeddingUnavailableError,
    OllamaEmbeddingClient,
    SemanticHit,
    SemanticIndex,
    chunk_markdown,
)
from src.memory.vault import Hit, SearchResult, Vault, VaultError, vault_from_env

__all__ = [
    "AutoNoteClassifierError",
    "AutoNoteResult",
    "EmbeddingProvider",
    "EmbeddingUnavailableError",
    "EpisodeGuard",
    "EpisodePipeline",
    "EpisodeSaveResult",
    "Hit",
    "LLMClassification",
    "LLM_CLASSIFIER_FEW_SHOT_PROMPT",
    "LLM_CLASSIFIER_TIMEOUT_SECONDS",
    "Mem0HttpClient",
    "MemoryCandidate",
    "OllamaEmbeddingClient",
    "PendingEpisode",
    "PendingEpisodeQueue",
    "RemoteStoreError",
    "SearchResult",
    "SemanticHit",
    "SemanticIndex",
    "VOICE_SAVED_CONFIRMATION",
    "Vault",
    "VaultError",
    "auto_memory_enabled",
    "chunk_markdown",
    "classify_sensitivity",
    "classify_with_local_llm",
    "detect_memorizable",
    "episode_fingerprint",
    "maybe_save_auto_note",
    "parse_llm_classification",
    "post_with_retry",
    "summarize_for_note",
    "vault_from_env",
]
