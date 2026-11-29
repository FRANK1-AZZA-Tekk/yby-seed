"""Notas do vault, episódios Mem0 e busca local (palavra-chave e semântica)."""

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
    "EmbeddingProvider",
    "EmbeddingUnavailableError",
    "EpisodeGuard",
    "EpisodePipeline",
    "EpisodeSaveResult",
    "Hit",
    "Mem0HttpClient",
    "OllamaEmbeddingClient",
    "PendingEpisode",
    "PendingEpisodeQueue",
    "RemoteStoreError",
    "SearchResult",
    "SemanticHit",
    "SemanticIndex",
    "Vault",
    "VaultError",
    "chunk_markdown",
    "episode_fingerprint",
    "post_with_retry",
    "vault_from_env",
]
