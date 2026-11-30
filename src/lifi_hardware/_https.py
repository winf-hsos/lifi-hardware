"""Connections to the course server over HTTPS (since 0.11.1).

Python checks the certificate of the course server with its own code. Some
antivirus programs (ESET, Kaspersky, Avast and others) read along on every
HTTPS connection: they open it, check it and sign it again with a
certificate of their own. The browser accepts that, because it asks the
operating system, and the antivirus has registered itself there. Python's
own check does not, and the course server then seems unreachable.

So when Python rejects a certificate, this module asks the operating system
once, as the browser does, with ``truststore``. pip has shipped it since
version 24.2, so nothing extra needs to be installed. The connection is
still checked, only by Windows or macOS instead of Python. If that works,
every later request asks the operating system right away.
"""

from __future__ import annotations

import ssl
import urllib.error
import urllib.request

_system = None    # the context of the operating system, once it was needed


def _system_context():
    """An SSL context that lets the operating system check certificates,
    or None if truststore is not available."""
    try:
        from pip._vendor import truststore
    except Exception:
        try:
            import truststore
        except Exception:
            return None
    try:
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        return None


def is_certificate_error(error):
    reason = getattr(error, "reason", error)
    return (isinstance(reason, ssl.SSLCertVerificationError)
            or "CERTIFICATE_VERIFY_FAILED" in str(error))


def urlopen(request, timeout):
    """urllib.request.urlopen, with the operating system as a second judge
    of the certificate."""
    global _system
    if _system is not None:
        return urllib.request.urlopen(request, timeout=timeout, context=_system)
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.URLError as error:
        if not is_certificate_error(error):
            raise
        context = _system_context()
        if context is None:
            raise
        response = urllib.request.urlopen(request, timeout=timeout, context=context)
        _system = context
        return response


def unreachable(error, advice):
    """The message when the course server cannot be reached: for a
    certificate error only what helps there, otherwise ``advice`` and the
    reason."""
    if error is not None and is_certificate_error(error):
        return "The course server cannot be reached. " + why(error)
    return " ".join(part for part in (advice, why(error)) if part)


def why(error):
    """One sentence on why the course server could not be reached."""
    if error is None:
        return ""
    if is_certificate_error(error):
        return ("Python does not accept the certificate of the course server. "
                "The usual cause is an antivirus that checks HTTPS connections "
                "(such as ESET, Kaspersky or Avast) or a network that reads "
                "along. Open https://lifi.hsos.uber.space/api/health in the "
                "browser: if it works there, exclude python.exe from the "
                "SSL/TLS filtering of the antivirus, or ask Nicolas.")
    reason = getattr(error, "reason", error)
    return f"The connection failed with: {reason}."
