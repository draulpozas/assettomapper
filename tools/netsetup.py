"""HTTPS trust for every download of the mapper (urllib).

Python on Windows trusts only the root certificates that Windows already has. A PC that is not up to date, or fresh, may
lack one that a data server uses (the IGN's servicios.idee.es uses HARICA), and the download stops with
`CERTIFICATE_VERIFY_FAILED ... self-signed certificate in certificate chain`. Importing this module adds the roots of
`certifi` (Mozilla's list, in requirements.txt) to those of Windows. Verification stays on: nothing is accepted that no
known root signs. A company root can be added with the environment variable SSL_CERT_FILE=<file.pem>, which OpenSSL
reads by itself.
"""
from __future__ import annotations

import ssl
import urllib.request


def install() -> None:
    try:
        import certifi
        ctx = ssl.create_default_context()
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:                # no certifi, or an unreadable bundle: keep Python's own behaviour
        return
    urllib.request.install_opener(urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx)))


install()
