"""The pipeline records the prompt versions that actually run.

The runner used to report hardcoded "1" for extraction and moderation even after the
prompts changed. The recorded versions now come from the module constants, so a prompt
bump is visible in a result's pipeline block.
"""

from __future__ import annotations

from app.pipeline.extraction import EXTRACTION_PROMPT_VERSION
from app.pipeline.runner import PROMPT_VERSIONS
from app.pipeline.verification import VERIFICATION_PROMPT_VERSION
from app.services.moderation import MODERATION_PROMPT_VERSION


def test_pipeline_prompt_versions_come_from_the_module_constants() -> None:
    assert PROMPT_VERSIONS == {
        "extract": EXTRACTION_PROMPT_VERSION,
        "verify": VERIFICATION_PROMPT_VERSION,
        "moderation": MODERATION_PROMPT_VERSION,
    }
    assert PROMPT_VERSIONS["extract"] != "1"
    assert PROMPT_VERSIONS["verify"] != "1"
