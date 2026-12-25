import ssl
import urllib.request
from typing import Optional

from app.modules import logging_manager as logm

_LOGGER = logm.get_logger(__name__)
_warned = False


def ssl_context(strict: bool = False) -> ssl.SSLContext:
    """Verifies with the certifi bundle. Without certifi: the system store, or an error when strict."""
    global _warned
    try:
        import certifi

        context = ssl.create_default_context()
        context.load_verify_locations(cafile=certifi.where())
        return context
    except Exception:
        if strict:
            raise
        if not _warned:
            _warned = True
            _LOGGER.warning("certifi is not usable, using the system certificate store", exc_info=True)
        return ssl.create_default_context()


def open_url(request, timeout: Optional[float] = None):
    return urllib.request.urlopen(request, timeout=timeout, context=ssl_context())
