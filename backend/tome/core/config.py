import os
from pathlib import Path
from typing import Self

from pydantic import NonNegativeInt, PositiveFloat, PositiveInt, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Validate deployment settings before starting the API or worker."""

    model_config = SettingsConfigDict(
        env_file=os.getenv("TOME_ENV_FILE", (".env", ".env.local")) or None,
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: str
    qdrant_url: str
    upload_dir: Path
    llm_api_key: SecretStr
    llm_model: str
    llm_base_url: str
    llm_timeout: PositiveFloat = 60.0
    answer_minutes: PositiveInt = 5
    jwt_secret: SecretStr
    jwt_ttl_minutes: PositiveInt = 60
    max_upload_bytes: PositiveInt = 25_000_000
    # Tokens per chunk, with roughly a tenth of that as overlap. Published sweeps put the
    # sweet spot near 512 for retrieval: below it chunks fragment, and past about a thousand
    # the embedding signal dilutes. The model reads 8192, so the window is not the limit here.
    chunk_size: PositiveInt = 512
    chunk_overlap: NonNegativeInt = 50
    max_attempts: PositiveInt = 3
    # A job processing longer than this lost its worker and is taken again.
    stale_minutes: PositiveInt = 60
    poll_seconds: PositiveFloat = 0.5
    # Fuse the search results, rescore a shortlist and keep the best passages.
    top_k: PositiveInt = 30
    rerank_limit: PositiveInt = 12
    rerank_top_n: PositiveInt = 6
    history_limit: PositiveInt = 20
    # Passages pushed through the reranker at once. Batches are padded to their longest
    # passage, so on a small CPU one at a time is measurably faster than a full batch.
    # This is the reranker's batch only: the vector store keeps its own, much larger one.
    rerank_batch: PositiveInt = 1

    # Formats the parser handles. Text files are read directly, the rest go through AnyDoc.
    allowed_extensions: set[str] = {
        ".pdf", ".docx", ".doc", ".odt", ".rtf", ".pptx", ".xlsx", ".epub", ".csv",
        ".md", ".markdown", ".txt",
    }

    @model_validator(mode="after")
    def check(self) -> Self:
        """Reject unusable credentials, endpoints and chunk settings."""
        if len(self.jwt_secret.get_secret_value().strip().encode()) < 32:
            raise ValueError("JWT_SECRET must contain at least 32 bytes")
        if not self.llm_api_key.get_secret_value().strip():
            raise ValueError("LLM_API_KEY is required")
        if not self.llm_model.strip() or not self.llm_base_url.strip():
            raise ValueError("LLM_MODEL and LLM_BASE_URL are required")
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("Chunk overlap must be smaller than chunk size")
        return self


# Read once at import so a missing variable fails at startup, not at first request.
settings = Settings()
