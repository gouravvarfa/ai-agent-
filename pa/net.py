"""One set of trusted certificates for every outgoing connection.

Python's HTTP library trusts only its own list (certifi). Antivirus programs that scan HTTPS (Avast, for one) sign
the traffic with a certificate that only Windows knows, and every request then fails. So the computer's
own list is trusted as well. Certificates are always checked.
"""
from __future__ import annotations

import ssl
from functools import lru_cache

import certifi


@lru_cache(maxsize=1)
def tls() -> ssl.SSLContext:
    context = ssl.create_default_context(cafile=certifi.where())
    context.load_default_certs()
    return context
