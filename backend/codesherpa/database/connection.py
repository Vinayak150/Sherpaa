"""Oracle connection pool — retries with exponential backoff on acquire."""

from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from typing import Any, Generator, Iterator

import oracledb

from codesherpa.config import Settings, get_settings, sleep_backoff
from codesherpa.database.exceptions import OracleNotConfiguredError

logger = logging.getLogger(__name__)

_pool_lock = threading.Lock()
_pool: oracledb.ConnectionPool | None = None
_pool_key: tuple[str, ...] | None = None


def _pool_fingerprint(settings: Settings) -> tuple[str, ...]:
    return (
        settings.oracle_user,
        settings.oracle_dsn,
        settings.oracle_wallet_dir or "",
        settings.oracle_wallet_password or "",
    )


def create_pool(settings: Settings | None = None) -> oracledb.ConnectionPool:
    global _pool, _pool_key
    s = settings or get_settings()
    if not s.oracle_configured():
        raise OracleNotConfiguredError(
            "Set ORACLE_USER, ORACLE_PASSWORD, and ORACLE_DSN in environment or .env"
        )
    fp = _pool_fingerprint(s)
    with _pool_lock:
        if _pool is not None and _pool_key == fp:
            return _pool
        if _pool is not None:
            try:
                _pool.close()
            except Exception as e:  # noqa: BLE001
                logger.warning("Closing previous pool: %s", e)
            _pool = None
        params: dict[str, Any] = {
            "user": s.oracle_user,
            "password": s.oracle_password,
            "dsn": s.oracle_dsn,
            "min": 1,
            "max": 8,
            "increment": 1,
        }
        if s.oracle_wallet_dir:
            params["config_dir"] = s.oracle_wallet_dir
            params["wallet_location"] = s.oracle_wallet_dir
            params["wallet_password"] = s.oracle_wallet_password
        _pool = oracledb.create_pool(**params)
        _pool_key = fp
        logger.info("Oracle pool created for dsn=%s", s.oracle_dsn)
        return _pool


def get_pool() -> oracledb.ConnectionPool:
    return create_pool()


def _acquire_with_retry(pool: oracledb.ConnectionPool, settings: Settings) -> oracledb.Connection:
    last_err: Exception | None = None
    for attempt in range(max(1, settings.oracle_connect_max_attempts)):
        try:
            return pool.acquire()
        except (oracledb.DatabaseError, oracledb.OperationalError) as e:
            last_err = e
            logger.warning(
                "Oracle acquire attempt %s/%s failed: %s",
                attempt + 1,
                settings.oracle_connect_max_attempts,
                e,
            )
            if attempt + 1 >= settings.oracle_connect_max_attempts:
                break
            sleep_backoff(attempt, settings.oracle_connect_backoff_max_seconds)
    assert last_err is not None
    raise last_err


@contextmanager
def connection_ctx() -> Generator[oracledb.Connection, None, None]:
    s = get_settings()
    pool = get_pool()
    conn = _acquire_with_retry(pool, s)
    try:
        yield conn
    finally:
        pool.release(conn)


class OraclePool:
    """Thin wrapper for tests and explicit dependency injection."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings

    def acquire(self) -> oracledb.Connection:
        pool = create_pool(self._settings)
        s = self._settings or get_settings()
        return _acquire_with_retry(pool, s)

    def release(self, conn: oracledb.Connection) -> None:
        create_pool(self._settings).release(conn)

    @contextmanager
    def connection(self) -> Iterator[oracledb.Connection]:
        pool = create_pool(self._settings)
        s = self._settings or get_settings()
        conn = _acquire_with_retry(pool, s)
        try:
            yield conn
        finally:
            pool.release(conn)


def reset_pool_for_tests() -> None:
    global _pool, _pool_key
    with _pool_lock:
        if _pool is not None:
            try:
                _pool.close()
            except Exception:
                pass
        _pool = None
        _pool_key = None
