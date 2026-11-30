"""Shared test_suite fixtures."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolated_media_root(settings, tmp_path):
    """Ensure uploaded images and generated PDFs in tests never pollute repository media/."""
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    settings.MEDIA_ROOT = media_dir
