"""Database-related errors."""


class DatabaseError(Exception):
    """Base database error."""


class OracleNotConfiguredError(DatabaseError):
    """Oracle credentials or DSN missing."""


class SchemaError(DatabaseError):
    """DDL or schema mismatch."""


class VectorSearchFailed(DatabaseError):
    """Vector similarity SQL failed; do not treat as empty result set."""


class SemanticVectorSearchFailed(DatabaseError):
    """Semantic memory vector search failed."""
