"""Logging setup. Each entry point calls this once, before anything logs."""

import logging

FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def setup(level: int = logging.INFO) -> None:
    """Keep user questions and provider URLs out of routine timing logs."""
    logging.basicConfig(level=level, format=FORMAT)
    logging.getLogger("llama_index.core.chat_engine.condense_plus_context").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)
