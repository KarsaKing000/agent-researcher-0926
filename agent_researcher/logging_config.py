import logging
import os

from agent_researcher.config import LOG_LEVEL


def setup_logging() -> None:
    logging.basicConfig(
        level=getattr(logging,LOG_LEVEL,logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )