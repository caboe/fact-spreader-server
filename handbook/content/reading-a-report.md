---
title: Reading a report
description: The sections of a claim report, what the evidence shows, and what the warnings mean.
---

A report has five parts: the overall verdict, the statements, the evidence, the warnings
and, when a persona is selected, a narrative. A check requested with narrative analysis also
carries a separate **Framing / Narrative** section. This page explains what each part means.

## The overall verdict

The overall verdict summarises the statement verdicts of the whole input. It is computed
in code from the individual statements, never written by a model. A misleading frame can
drive the overall verdict even when every single sentence is true. The explanation below
the label names the statements and patterns that decided it.

The card at the top of the report carries the label and that explanation:

![The overall verdict card at the top of a report: True, with the explanation that the approved corpus supports the claim as stated](assets/report-verdict.png)

The seven possible values and the exact rules are on the [Verdicts](../verdicts/) page.

## Statements

Each statement appears with the text that was checked and its own verdict. Below the
verdict, the report lists:

- **What is true** — the part of the statement that the evidence supports.
- **What is missing** — context the statement leaves out, such as a relevant comparison,
  a different time period or a confounder that changes the conclusion.
- **What is unverifiable** — parts the approved corpus cannot settle, with the reason.

The statement card shows the checked text, its verdict and the explanation. This example
lists what the evidence supports:

![A statement card: the claim text, the verdict True and a What is true list with three supported points](assets/report-statement.png)

A statement can be `not_checkable` (for example an opinion or a normative claim) while an
empirical premise inside it is checked separately. The report deliberately does not check
what it cannot decide.

Separately, a report may include a **Framing / Narrative** section when narrative analysis was
requested. It lists framing statements with their framing summary, the argument pattern (`Pattern`) and the context they
leave out (`Missing context`). These statements carry no verdict and do not affect the overall verdict.

An evidence item can also come from a document whose role is **Interpretation**. It is
marked **Interpretation** in the evidence list. With the default instance setting such
sources are context only: they never count toward a gate, a verdict or a contradiction.
An administrator can switch **Interpretations in checks** to let them count as evidence
without the usual source-grade floor.

## Evidence

Every evidence item is a passage from an approved document, shown with:

- the identifier used in the statement,
- the publisher and, where available, the publication date,
- the publisher's quality grade,
- the passage itself and a link to the source when one is stored.

When a cited document has since been withdrawn or permanently deleted, its evidence
item carries a **Withdrawn** badge and a note explaining that the passage comes from the
saved report and is no longer current corpus evidence. Verdicts and text of the saved
report are not rewritten.

An evidence card in the same report shows the identifier, the publisher, the date and the
grade above the passage. The passage stays in the language of the source:

![The start of an evidence card: identifier E1, publisher dpa, publication date 2026-09-05, quality grade A and the first lines of the German source passage](assets/report-evidence.png)

The grade describes the **publisher**, not whether the passage supports the statement.
Whether it counted depends on the instance's gate minimum: a passage graded below the
minimum is shown as context but did not settle a verdict on its own. The
[Verdicts](../verdicts/#the-gate) page explains the minimum, and each statement's
`gate.min_quality` records the value that applied. Independence is judged by origin, not by
how many links point to it: two reports built on the same dataset count once.

A report never invents an evidence item. Identifiers that were not part of the retrieved
candidate set are rejected before the report is built.

## Warnings

Warnings explain why a result is weaker than its label suggests, or why a part of the
pipeline was limited. Common warnings:

| Code | What it means |
| --- | --- |
| `stale_evidence` | A decisive source is older than the topic's staleness window. If the claim is about a current state and every decisive source is stale, the verdict is capped at `insufficient_evidence`; the old figure is still shown as context. Past-scoped and timeless claims are not capped for age. |
| `audit_incomplete` | A material confounder stayed unresolved after targeted re-retrieval. A clean `true` is not possible in that state. |
| `gate_downgraded` | The evidence did not meet the gate, so the verdict was lowered to `insufficient_evidence`. The reason is recorded. |
| `no_matching_document` | No approved document matched the statement. |
| `quote_context_unavailable` | The original context of a quotation could not be retrieved. The wording alone cannot settle it, so the statement is not reported as `true`. |
| `quote_translated` | A quotation was translated. The report says whether the translation is accurate or distorted; it is never called verbatim. |
| `image_authenticity_not_checked` | Text was read from an image, but the image itself was not checked for manipulation. |
| `preliminary_result` | A fast-mode result is shown before the full check has finished. The full check replaces it as a new version. |
| `consistency_fallback` | The persona narrative did not pass the consistency check and was replaced by the deterministic fallback. |
| `output_moderation_replaced` | The rendered narrative was moderated and replaced. The substance is unaffected. |
| `injection_suspected` | The input contained text aimed at instructing the model. It was treated as data, not followed. |

The full machine-readable list is in
[`PROTOCOL.md` §3.12](https://github.com/caboe/fact-spreader-server/blob/main/PROTOCOL.md).
Clients ignore warning codes they do not know.

## Narrative and substance

The **substance** is deterministic: verdicts, evidence, citations and warnings are the
same regardless of persona and response language. The **narrative** is the readable
explanation. It is generated in full, checked against the substance, and only then shown.
If it fails the check, it is withheld or replaced; the substance is never changed to fit
the narrative.

The narrative restates the substance in prose and cites the evidence identifiers:

![The narrative section of a report, with the claim, the verdict and an explanation that cites evidence E1, E4 and E6](assets/report-narrative.png)

## Versions

Reports are versioned per claim. A new version is created when:

- a preliminary fast-mode result is replaced by the full check,
- the corpus changed and the claim was re-checked,
- the configuration changed and the claim was re-checked.

The archive lists the newest version of each claim. Opening a claim shows the whole chain,
so an older report remains readable.

## Searching the archive

Open **Archive** to search checked claims by text. **Only mine** restricts the results to
your own checks. The optional **From** and **To** dates narrow the list to claims checked
in that date range. They work separately or together and also work without a search text;
the range is inclusive at both ends.

The date controls are UTC calendar days, not the local day of your browser. The date beside
each result is shown in UTC as well, so a claim can be checked against the selected bounds
without a time-zone conversion. A date range whose end is before its start is rejected
before a request is sent; the API rejects the same range as well. Empty date fields are
ignored, so clearing both restores the unconstrained search.

## When the corpus has no answer

`insufficient_evidence` means the claim is checkable in principle but the approved corpus
does not settle it. The query is added to the editorial list of corpus gaps, grouped with
similar queries. If you know an approved-quality source that should be covered, submit it
as a document. It becomes citable only after an editor has approved it and indexing has
finished.

Reports also carry a feedback control. Use it when a citation does not support its
statement or when a relevant document is missing; it feeds the editorial review.
