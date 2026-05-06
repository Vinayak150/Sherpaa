import os
import sys
from pathlib import Path

import pytest

# Repo root contains backend package
_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "oracle: requires live Oracle (skipped unless ORACLE_INTEGRATION=1)"
    )
    config.addinivalue_line(
        "markers", "integration: heavier API / service tests (optional skip via SKIP_INTEGRATION=1)"
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("ORACLE_INTEGRATION", "").strip().lower() not in ("1", "true", "yes"):
        skip_o = pytest.mark.skip(reason="Oracle tests disabled (set ORACLE_INTEGRATION=1)")
        for item in items:
            if "oracle" in item.keywords:
                item.add_marker(skip_o)
    if os.environ.get("SKIP_INTEGRATION", "").strip().lower() in ("1", "true", "yes"):
        skip_i = pytest.mark.skip(reason="SKIP_INTEGRATION=1")
        for item in items:
            if "integration" in item.keywords:
                item.add_marker(skip_i)
