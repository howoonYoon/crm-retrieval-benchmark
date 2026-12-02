"""Compatibility entry point for the retrieval metrics plot."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation.retrieval.plot_results import main, plot_metrics  # noqa: E402


if __name__ == "__main__":
    main()
