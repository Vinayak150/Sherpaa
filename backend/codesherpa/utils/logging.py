"""Logging — optional JSON lines for production observability."""

from __future__ import annotations

import logging
import sys

try:
    from pythonjsonlogger.json import JsonFormatter as _JsonFormatter
except ImportError:  # pragma: no cover
    from pythonjsonlogger.jsonlogger import JsonFormatter as _JsonFormatter

from codesherpa.config import get_settings
from codesherpa.utils.request_id_filter import RequestIdFilter


class _JsonWithRequestId(_JsonFormatter):
    """Ensure request_id appears as a top-level JSON field."""

    def add_fields(self, log_record: dict, record: logging.LogRecord, message_dict: dict) -> None:
        super().add_fields(log_record, record, message_dict)
        rid = getattr(record, "request_id", None)
        if rid and rid != "-":
            log_record["request_id"] = rid


def configure_logging() -> None:
    settings = get_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    root = logging.getLogger()
    if root.handlers:
        return
    root.setLevel(level)
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RequestIdFilter())
    if settings.log_json:
        handler.setFormatter(
            _JsonWithRequestId(
                "%(asctime)s %(name)s %(levelname)s %(request_id)s %(message)s",
                rename_fields={"levelname": "level", "asctime": "ts"},
            )
        )
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s")
        )
    root.addHandler(handler)
