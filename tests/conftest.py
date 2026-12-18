from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest


PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config import Settings


@pytest.fixture
def project_root() -> Path:
    return PROJECT_ROOT


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    project_settings = Settings.for_base_dir(tmp_path)
    project_settings.ensure_directories()
    shutil.copy(
        PROJECT_ROOT / "data" / "products.xlsx",
        project_settings.products_file,
    )
    return project_settings


@pytest.fixture
def demo_image(project_root: Path) -> Path:
    return project_root / "samples" / "demo_slip.png"
