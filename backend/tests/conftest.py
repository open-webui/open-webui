"""Make the backend importable and keep import-time side effects out of the repo.

Importing ``open_webui.config`` runs alembic migrations and requires a ``WEBUI_SECRET_KEY``.
The tests get a throwaway data directory and skip the migrations.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

DATA_DIR = Path(tempfile.gettempdir()) / 'open-webui-tests'
DATA_DIR.mkdir(exist_ok=True)

os.environ.setdefault('ENABLE_DB_MIGRATIONS', 'false')
os.environ.setdefault('WEBUI_SECRET_KEY', 'pytest-secret-key')
os.environ.setdefault('DATA_DIR', str(DATA_DIR))
