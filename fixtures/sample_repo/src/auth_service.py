"""Authentication helpers for the sample app."""

SESSION_COOKIE_NAME = "cs_session"


def verify_token(token: str) -> bool:
    """Verify an opaque session token (fixture stub)."""
    return bool(token and len(token) > 8)


class AuthMiddleware:
    """Placeholder middleware class for exact-name search tests."""

    def __init__(self, secret: str) -> None:
        self.secret = secret

    def validate(self, header: str | None) -> bool:
        return header == f"Bearer {self.secret}"
