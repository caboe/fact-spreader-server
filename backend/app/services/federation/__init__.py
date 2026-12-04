"""Federation services (PROTOCOL §17, IMPLEMENT_V2).

The package is split along the trust boundary: ``identity``/``signature`` authenticate a
peer, ``export`` produces bundles from locally owned documents, ``peers`` records who may
pull and ``sync`` imports what a peer serves. Nothing here calls a model.
"""

from __future__ import annotations

FEDERATION_PROTOCOL_VERSION = "fcp-fed/1"
FEDERATION_PROTOCOL_MAJOR = "fcp-fed/1"
