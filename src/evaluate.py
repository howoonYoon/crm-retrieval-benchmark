"""Compatibility imports for existing retrieval review scripts."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation.retrieval.evaluate import *  # noqa: F403, E402
