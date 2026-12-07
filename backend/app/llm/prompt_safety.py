"""Neutralise prompt-delimiter and citation tokens in untrusted text (finding M7).

Every prompt that embeds user, document or model text also uses angle-bracket blocks to
delimit data (``<input>``, ``<substance>``, ``<narrative>``). Without escaping, a value that
contains the closing tag can end its block early and have the rest read as instructions.
The candidate block also uses ``[E#]`` ids, so a statement that contains such a token could
forge a citation.

The transformation is presentation-only: it runs on the prompt copy, never on the stored
text or the evidence set.
"""

from __future__ import annotations

import re

_CANDIDATE_REF = re.compile(r"\[E(\d+)\]")


def neutralise_tags(value: str, tags: tuple[str, ...]) -> str:
    """Escape the opening and closing of every delimiter tag named in ``tags``."""
    for tag in tags:
        value = value.replace(f"<{tag}>", f"&lt;{tag}&gt;")
        value = value.replace(f"</{tag}>", f"&lt;/{tag}&gt;")
    return value


def neutralise_candidate_refs(value: str) -> str:
    """Break ``[E#]`` tokens in untrusted text so they cannot pose as candidate ids."""
    return _CANDIDATE_REF.sub(lambda match: f"[E_{match.group(1)}]", value)
