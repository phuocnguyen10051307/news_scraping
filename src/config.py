"""Compatibility exports. New code should import src.core.config."""

from src.core.config import AISettings, PROJECT_ROOT, Settings, load_ai_settings, load_settings

__all__ = ["AISettings", "PROJECT_ROOT", "Settings", "load_ai_settings", "load_settings"]
