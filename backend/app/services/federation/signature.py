"""RFC 9421 HTTP Message Signatures for federation requests (PROTOCOL §17.3).

Only the GET-only v2 surface exists, so exactly ``@method``, ``@authority``, ``@path`` and
``@query`` are signed. The verifier rebuilds the signature base from the request and the
header's verbatim ``@signature-params`` value, so a signer and verifier cannot disagree
about parameter order. Verification failures carry the problem codes of §17.3/§17.8 and
never reveal which key exists.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import Request

from app.core.errors import AppError
from app.services.federation.identity import (
    b64url_decode,
    b64url_encode,
    public_key_from_b64,
)

SIGNATURE_COMPONENTS: tuple[str, ...] = ("@method", "@authority", "@path", "@query")
SIGNATURE_LABEL = "sig1"
SIGNATURE_ALG = "ed25519"
MAX_SKEW_SECONDS = 300
NONCE_TTL_SECONDS = 600
MIN_NONCE_BYTES = 16
MAX_NONCE_BYTES = 32

_COMPONENT_LIST = re.compile(r'^\(\s*((?:"[^"]*"\s*)*)\)\s*;')
_COMPONENT_NAME = re.compile(r'"([^"]*)"')
_CREATED = re.compile(r";created=(\d+)")
_NONCE = re.compile(r';nonce="([^"]+)"')
_KEYID = re.compile(r';keyid="([^"]+)"')
_ALG = re.compile(r';alg="([^"]+)"')
_SIGNATURE_HEADER = re.compile(rf"^{SIGNATURE_LABEL}=:([A-Za-z0-9_=+/-]+):$")


@dataclass(frozen=True)
class ParsedSignature:
    created: int
    nonce: str
    keyid: str
    instance_id: str
    kid: str


def authority_for_url(url: str) -> str:
    """``host[:port]`` with the default port and any userinfo removed."""
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if ":" in host:  # IPv6 literal
        host = f"[{host}]"
    port = parsed.port
    if port is None:
        return host
    if (parsed.scheme == "https" and port == 443) or (parsed.scheme == "http" and port == 80):
        return host
    return f"{host}:{port}"


def _query_value(url_query: str) -> str:
    # RFC 9421 §2.2.7: the value is "?" plus the query string, even when it is empty.
    return "?" + url_query


def request_path(request: Request) -> str:
    """Return the ``@path`` component exactly as the client sent it.

    RFC 9421 signs the request-target path, not a decoded form of it. Starlette's
    ``request.url.path`` is percent-decoded, so verifying against it lets a proxy that
    decodes differently change the signed value; the raw path bytes are used instead
    (finding FED-11).
    """
    raw = request.scope.get("raw_path")
    if isinstance(raw, bytes) and raw:
        return raw.decode("latin-1")
    return request.url.path


def _signature_base(*, method: str, authority: str, path: str, query: str, params: str) -> str:
    return "\n".join(
        (
            f'"@method": {method.upper()}',
            f'"@authority": {authority}',
            f'"@path": {path}',
            f'"@query": {query}',
            f'"@signature-params": {params}',
        )
    )


def new_nonce() -> str:
    """24 random bytes, base64url, inside the 16-32 byte window of §17.3."""
    return b64url_encode(secrets.token_bytes(24))


def sign_headers(
    method: str,
    url: str,
    *,
    private_key: Ed25519PrivateKey,
    keyid: str,
    created: int | None = None,
    nonce: str | None = None,
) -> dict[str, str]:
    """Build the two signature headers for one request."""
    parsed = urlsplit(url)
    created = int(datetime.now(UTC).timestamp()) if created is None else created
    nonce = nonce or new_nonce()
    params = (
        f'("@method" "@authority" "@path" "@query");created={created};'
        f'nonce="{nonce}";keyid="{keyid}";alg="{SIGNATURE_ALG}"'
    )
    base = _signature_base(
        method=method,
        authority=authority_for_url(url),
        path=parsed.path or "/",
        query=_query_value(parsed.query),
        params=params,
    )
    signature = b64url_encode(private_key.sign(base.encode("utf-8")))
    return {
        "Signature-Input": f"{SIGNATURE_LABEL}={params}",
        "Signature": f"{SIGNATURE_LABEL}=:{signature}:",
    }


def _invalid(detail: str, code: str = "signature_invalid") -> AppError:
    return AppError(401, code, detail)


def parse_signature_headers(request: Request, *, now: datetime | None = None) -> ParsedSignature:
    """Parse and sanity-check the headers; never verifies the signature itself."""
    signature_input = request.headers.get("Signature-Input", "")
    signature_header = request.headers.get("Signature", "")
    if not signature_input or not signature_header:
        raise _invalid("The request is not signed.")
    if not signature_input.startswith(f"{SIGNATURE_LABEL}="):
        raise _invalid("The signature label is not accepted.")
    params = signature_input[len(SIGNATURE_LABEL) + 1 :].strip()

    component_match = _COMPONENT_LIST.match(params)
    if component_match is None:
        raise _invalid("The signature component list is missing.")
    components = tuple(_COMPONENT_NAME.findall(component_match.group(1)))
    if components != SIGNATURE_COMPONENTS:
        raise _invalid("The signature covers an unexpected component list.")

    created_match = _CREATED.search(params)
    nonce_match = _NONCE.search(params)
    keyid_match = _KEYID.search(params)
    alg_match = _ALG.search(params)
    if not (created_match and nonce_match and keyid_match and alg_match):
        raise _invalid("The signature parameters are incomplete.")
    if alg_match.group(1).casefold() != SIGNATURE_ALG:
        raise _invalid("The signature algorithm is not ed25519.")

    created = int(created_match.group(1))
    current = int((now or datetime.now(UTC)).timestamp())
    if abs(current - created) > MAX_SKEW_SECONDS:
        raise _invalid(
            "The signature creation time is outside the allowed window.",
            "signature_expired",
        )

    nonce = nonce_match.group(1)
    try:
        nonce_bytes = b64url_decode(nonce)
    except Exception as exc:
        raise _invalid("The signature nonce is not base64url.") from exc
    if not MIN_NONCE_BYTES <= len(nonce_bytes) <= MAX_NONCE_BYTES:
        raise _invalid("The signature nonce has the wrong length.")

    keyid = keyid_match.group(1)
    instance_id, separator, kid = keyid.partition("/")
    if not separator or not instance_id or not kid:
        raise _invalid("The signature key id is not instance_id/kid.")

    signature_match = _SIGNATURE_HEADER.match(signature_header.strip())
    if signature_match is None:
        raise _invalid("The signature value is malformed.")
    return ParsedSignature(
        created=created,
        nonce=nonce,
        keyid=keyid,
        instance_id=instance_id,
        kid=kid,
    )


def verify_request_signature(
    request: Request,
    *,
    public_key_b64: str,
    expected_authority: str,
    parsed: ParsedSignature | None = None,
) -> ParsedSignature:
    """Verify the signature over the four components and the configured authority."""
    parsed = parsed or parse_signature_headers(request)
    signature_header = request.headers.get("Signature", "").strip()
    signature_match = _SIGNATURE_HEADER.match(signature_header)
    assert signature_match is not None  # parse_signature_headers checked it
    params = request.headers["Signature-Input"][len(SIGNATURE_LABEL) + 1 :].strip()
    base = _signature_base(
        method=request.method,
        authority=expected_authority,
        path=request_path(request),
        query=_query_value(request.url.query),
        params=params,
    )
    try:
        public_key_from_b64(public_key_b64).verify(
            b64url_decode(signature_match.group(1)), base.encode("utf-8")
        )
    except (InvalidSignature, ValueError) as exc:
        raise _invalid("The request signature does not verify.") from exc
    return parsed
