"""Password hashing utilities.

Provides a consistent interface for hashing and verifying secrets.
Currently a thin wrapper; replace the algorithm here without touching
call sites.

Note: Authentication is NOT implemented in Sprint 2.
      This module is a placeholder for future use.
"""

import hashlib
import hmac
import os


def generate_secret(n_bytes: int = 32) -> str:
    """Generate a cryptographically secure random hex token.

    Args:
        n_bytes: Number of random bytes. Defaults to 32 (256-bit token).

    Returns:
        A hex-encoded string of ``n_bytes`` random bytes.
    """
    return os.urandom(n_bytes).hex()


def constant_time_compare(a: str, b: str) -> bool:
    """Compare two strings in constant time to prevent timing attacks.

    Args:
        a: First string.
        b: Second string.

    Returns:
        True if both strings are equal.
    """
    return hmac.compare_digest(
        hashlib.sha256(a.encode()).digest(),
        hashlib.sha256(b.encode()).digest(),
    )
