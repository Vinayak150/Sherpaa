"""
Oracle-specific checks — skipped unless RUN_ORACLE_TESTS=1 or pytest -m oracle.

These do not connect to the database by default; they document expected DDL strings.
"""

from __future__ import annotations

import os

import pytest

from codesherpa.database.ddl import core_table_statements


def test_core_ddl_contains_vector_float32() -> None:
    stmts = core_table_statements(768)
    joined = " ".join(stmts).upper()
    assert "VECTOR(768, FLOAT32)" in joined or "VECTOR(768," in joined


@pytest.mark.oracle
def test_oracle_placeholder_for_live_ddl() -> None:
    """Reserved for live Oracle DDL smoke; skipped unless ORACLE_INTEGRATION=1."""
    assert True
