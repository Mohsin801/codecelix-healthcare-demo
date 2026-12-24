import hmac


def same_secret(given: str, expected: str) -> bool:
    """Compare in constant time. An empty secret never matches."""
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())
