"""Export content selection and the trust cap (PROTOCOL §17.4, §17.6)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from app.core.config import Settings
from app.core.errors import AppError
from app.core.ids import new_id, sha256_text, utcnow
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


def _exported_document() -> SimpleNamespace:
    """A locally approved document whose row carries editorial-only identity fields."""
    now = utcnow()
    document_id = new_id("doc")
    return SimpleNamespace(
        id=document_id,
        version=1,
        content_hash=sha256_text("Exported text."),
        title="Exported report",
        publisher="Federal Statistical Office of Germany (Destatis)",
        authors=["A. Author"],
        publication_date=None,
        url="https://example.test/report",
        doi=None,
        dataset_id=None,
        source_quality="A",
        source_quality_basis={
            "source": "document_override",
            "list_version": "2026-12-01",
            "entry": "editorial:usr_local_editor",
            "declared_grade": "A",
        },
        domain_tags=["economy"],
        language="en",
        license="CC-BY-4.0",
        redistribution="metadata_only",
        curator_organization=None,
        origin_instance_id="inst_own",
        origin_document_id=document_id,
        origin_version=1,
        via_instance_id=None,
        peer_approved_at=None,
        peer_summary=None,
        content_type="text/markdown",
        state="approved",
        warnings=[],
        duplicate_of=None,
        submitted_by="usr_reporter",
        approved_by="usr_local_editor",
        approved_at=now,
        notes="internal note: do not publish the source contact",
        approval_method="editor",
        figures=[],
        deleted=False,
        created_at=now,
        updated_at=now,
    )


async def test_a_local_direct_approval_is_exported_as_an_editorial_one() -> None:
    """The peer protocol has no direct value yet, so the local method never leaks (D155)."""
    document = _exported_document()
    document.approval_method = "direct"
    bundle = await build_bundle(  # type: ignore[arg-type]
        document,
        None,
        instance=SimpleNamespace(id="inst_own"),
        settings=_settings(),
        session=SimpleNamespace(),
    )
    assert document.approval_method == "direct"
    assert bundle.document.approval.method == "editor"
    assert bundle.approval.method == "editor"
    assert bundle.document.approval.note is None


async def test_the_bundle_carries_no_approver_identity_and_no_internal_note() -> None:
    """FED-14: the export leaked ``editorial:usr_…`` in the grade basis and the note."""
    bundle = await build_bundle(  # type: ignore[arg-type]
        _exported_document(),
        None,
        instance=SimpleNamespace(id="inst_own"),
        settings=_settings(),
        session=SimpleNamespace(),
    )
    payload = bundle.model_dump(mode="json")
    exported_document = payload["document"]
    assert "approved_by" not in exported_document["approval"]
    assert exported_document["approval"]["note"] is None
    # The editorial entry names the acting user; the rest of the basis is provenance.
    assert exported_document["source_quality_basis"] == {
        "source": "document_override",
        "list_version": "2026-12-01",
        "declared_grade": "A",
    }
    rendered = bundle.model_dump_json()
    assert "usr_local_editor" not in rendered
    assert "editorial:" not in rendered
    assert "do not publish the source contact" not in rendered
