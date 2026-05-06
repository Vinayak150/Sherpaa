"""Inject request_id into LogRecord for formatters."""

from __future__ import annotations

import logging

from codesherpa.utils.request_context import get_request_id


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        rid = get_request_id()
        record.request_id = rid if rid else "-"  # type: ignore[attr-defined]
        return True
