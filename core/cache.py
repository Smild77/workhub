"""Small caching helper (e.g. dashboard numbers shared by everyone for 30 s)."""

from django.core.cache import cache


def cached(key: str, ttl: int, compute):
    """Return cache[key], computing and storing it for `ttl` seconds if missing."""
    value = cache.get(key)
    if value is None:
        value = compute()
        cache.set(key, value, ttl)
    return value


def forget(*keys: str) -> None:
    cache.delete_many(keys)
