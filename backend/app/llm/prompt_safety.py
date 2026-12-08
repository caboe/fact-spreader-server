"""Neutralise prompt-delimiter and citation tokens in untrusted text (finding M7).

Every prompt that embeds user, document or model text also uses angle-bracket blocks to
delimit data (``<input>``, ``<substance>``, ``<narrative>``). Without escaping, a value that
contains the closing tag can end its block early and have the rest read as instructions.
The candidate block also uses ``[E#]`` ids, so a statement that contains such a token could
forge a citation.

The matching ignores case and whitespace inside the tag and also recognises the full-width
brackets a model can read as the same delimiter. The transformation is presentation-only:
it runs on the prompt copy, never on the stored text or the evidence set.
"""

from __future__ import annotations

import re

# Every tag this service uses to delimit data in a prompt. Untrusted values are escaped
# against the whole set, so a passage cannot open a block that another prompt wraps.
DELIMITER_TAGS: tuple[str, ...] = (
    "input",
    "context",
    "statement",
    "substance",
    "narrative",
    "candidate",
    "candidates",
    "passage",
    "passages",
    "evidence",
)

_OPEN = r"[<\uff1c]"  # "<" and the full-width less-than sign
_CLOSE = r"[>\uff1e]"  # ">" and the full-width greater-than sign


def _tag_pattern(tag: str) -> re.Pattern[str]:
    # ``</INPUT>``, ``</input >``, ``< input >``, ``</input\n>`` and a full-width
    # U+FF1C/U+FF1E pair all delimit the same block for the model.
    return re.compile(
        _OPEN + r"\s*/?\s*" + re.escape(tag) + r"\s*" + _CLOSE,
        re.IGNORECASE,
    )


_TAG_PATTERNS: dict[str, re.Pattern[str]] = {tag: _tag_pattern(tag) for tag in DELIMITER_TAGS}
_CANDIDATE_REF = re.compile(r"[\[\uff3b\u3010]\s*[Ee]\s*(\d+)\s*[\]\uff3d\u3011]")


def neutralise_tags(value: str, tags: tuple[str, ...] = DELIMITER_TAGS) -> str:
    """Escape opening and closing of every delimiter tag named in ``tags``.

    The escaped form keeps the original case and inner whitespace so the prompt stays
    readable; only the angle brackets are replaced with character references.
    """
    for tag in tags:
        pattern = _TAG_PATTERNS.get(tag) or _tag_pattern(tag)
        value = pattern.sub(
            lambda match: "&lt;" + match.group(0)[1:-1] + "&gt;",
            value,
        )
    return value


def neutralise_candidate_refs(value: str) -> str:
    """Break ``[E#]`` tokens in untrusted text so they cannot pose as candidate ids.

    ``[e1]``, ``[E 1]`` and the full-width U+FF3B/U+FF3D and U+3010/U+3011 forms are
    neutralised too.
    """
    return _CANDIDATE_REF.sub(lambda match: f"[E_{match.group(1)}]", value)
