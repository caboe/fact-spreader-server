"""Export content selection and the trust cap (PROTOCOL §17.4, §17.6)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from app.core.config import Settings
from app.core.errors import AppError
from app.core.ids import sha256_text
from app.services.federation.content import build_content, select_excerpt
from app.services.federation.export import build_bundle
from app.services.federation.sync import effective_grade


def _settings() -> Settings:
    return Settings(app_env="test", federation_max_document_bytes=1000)


def test_a_long_document_is_cut_to_the_absolute_excerpt_cap() -> None:
    text = "word " * 20_000  # 100,000 characters, 10 % is 10,000 -> the 1,500 cap wins
    excerpt = select_excerpt(text)
    assert 0 < len(excerpt) <= 1500
    assert len(excerpt) < len(text)


def test_a_short_document_is_cut_to_ten_percent() -> None:
    text = "abcdefghij" * 100  # 1,000 characters
    excerpt = select_excerpt(text)
    assert len(excerpt) <= 100


def test_the_excerpt_ends_on_a_paragraph_boundary() -> None:
    text = "A" * 100 + "\n\n" + "B" * 5000
    excerpt = select_excerpt(text)
    assert excerpt == "A" * 100
    assert "\n\n" not in excerpt


def test_content_mode_follows_the_redistribution_value() -> None:
    document = SimpleNamespace(redistribution="metadata_only", figures=[])
    content, warnings = build_content(document, None, settings=_settings())
    assert content.mode == "metadata_only"
    assert content.markdown is None
    assert warnings == []


def test_a_full_text_document_larger_than_the_cap_falls_back_to_an_excerpt() -> None:
    document = SimpleNamespace(redistribution="full_text", figures=[])
    version = SimpleNamespace(content_md="A" * 2000 + "\n\n" + "B" * 20_000)
    content, warnings = build_content(document, version, settings=_settings())
    assert content.mode == "excerpt"
    assert content.truncated is True
    assert content.sha256 == sha256_text(content.markdown or "")
    assert {warning.code for warning in warnings} == {"federation_excerpt_fallback"}


def test_a_full_text_document_under_the_cap_is_served_whole() -> None:
    document = SimpleNamespace(redistribution="full_text", figures=[])
    version = SimpleNamespace(content_md="Hello world.\n\nSecond paragraph.")
    content, _warnings = build_content(document, version, settings=_settings())
    assert content.mode == "full_text"
    assert content.markdown == version.content_md
    assert content.truncated is False


def test_the_trust_cap_is_the_worse_of_declared_and_cap() -> None:
    assert effective_grade("A", "B")[0] == "B"
    assert effective_grade("C", "B")[0] == "C"
    assert effective_grade("B", "A")[0] == "B"
    grade, basis = effective_grade(None, "B")
    assert grade == "D"
    assert basis == {
        "source": "peer_declared",
        "declared_grade": "D",
        "trust_cap": "B",
    }


@pytest.mark.parametrize(
    ("via_instance_id", "origin_instance_id", "origin_document_id"),
    [
        ("inst_peer", "inst_peer", "doc_peer"),  # imported: never re-exported
        (None, "inst_peer", "doc_peer"),  # the origin instance is not this one
        (None, "inst_own", "doc_peer"),  # the origin document is not this row
    ],
)
async def test_a_document_this_instance_does_not_own_cannot_be_exported(
    via_instance_id: str | None, origin_instance_id: str, origin_document_id: str
) -> None:
    """H7: an imported or foreign document must never be served as locally authored."""
    document = SimpleNamespace(
        id="doc_own",
        deleted=False,
        state="approved",
        via_instance_id=via_instance_id,
        origin_instance_id=origin_instance_id,
        origin_document_id=origin_document_id,
    )
    with pytest.raises(AppError) as refused:
        await build_bundle(  # type: ignore[arg-type]
            document,
            None,
            instance=SimpleNamespace(id="inst_own"),
            settings=_settings(),
            session=SimpleNamespace(),
        )
    assert refused.value.status == 403
    assert refused.value.code == "not_owned"
