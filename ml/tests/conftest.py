"""Pytest configuration for the CodeSentra ML test suite."""

import sys
from pathlib import Path

# Make the codesentra_ml package importable from the tests directory
_ml_root = Path(__file__).resolve().parents[1]
if str(_ml_root) not in sys.path:
    sys.path.insert(0, str(_ml_root))
