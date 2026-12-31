"""Compatibility export. CLI orchestration now lives in src.entrypoints.cli."""

from src.entrypoints.cli import run_ai

__all__ = ["run_ai"]
