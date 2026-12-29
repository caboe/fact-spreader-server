---
title: The editorial queue
description: Review submitted documents, approve them for the corpus, and change quality, redistribution or deletion for a selection.
---

The editorial queue holds submitted documents until an editor decides what happens to
them. A document becomes citable only after it is approved and the indexer has processed
it; until then it cannot appear in a report. Documents arrive from **Submit documents** as
a single file, a URL, a batch upload or a pasted text; imported documents from a federation peer also wait
here. An administrator can also enable named accounts to approve their own clean, licensed
uploads directly; see [Direct indexing](#direct-indexing) below.

Open **Editorial** in the main navigation. You need the `documents:review` permission,
and because that permission is privileged your account also needs an active second factor
(see [User permissions](../users/)). The page has three tabs: **Queue**, **Contradictions**
and **Corpus gaps**. This page covers the queue; the other two tabs record findings about
the corpus and are not part of the review workflow.

On narrow screens the page stacks in one column: the statistics strip, the indexing
progress, the three tabs and the review workspace, with the search and filter panel between
the tabs and the workspace. From 1024 px it uses a twelve-column grid: the tabs move into
the left rail level with the indexing progress, the search and filter panel sits below
them, and the review workspace takes the right side.

![The top of the editorial queue: the statistics strip, indexing progress at 100 percent, the Queue, Contradictions and Corpus gaps tabs and the search and filter panel](../assets/editorial-overview.png)

## Document roles

Every document has a role: **Evidence** (the default) or **Interpretation**. The
submitter chooses it on the **Submit documents** page (or in the API metadata or a CSV
sidecar) and the editor can confirm or change it at approval or later in the document
panel. A role change is audited. In a CSV or JSON metadata sidecar the role value is
case-insensitive (`Interpretation` works). If a sidecar row is invalid and cannot be
used, its file is uploaded without those sidecar fields, carries a metadata-sidecar
warning (`metadata_sidecar_invalid`) and is kept out of direct indexing so an editor
reviews it.

The role is not a source grade. Interpretation means a short interpretive reading, not
a false statement. Under the default **Interpretations in checks** setting (Admin →
Settings) an interpretation is context only and never counts toward a gate, verdict or
contradiction. With the switch on, an interpretation source can carry a verdict without
the usual source-grade floor. You can enter an optional **Note** on Admin → Settings with
the change; it is stored in the audit log with who changed the setting and when. The
setting affects new checks; it does not rewrite stored results. Evidence items from an
interpretation are labelled in the report.

## What the queue shows

The statistics strip shows `Ready`, `Warnings`, `Duplicates`, `Approved` and `Indexed`
for the instance; each value is also a shortcut for the matching **Show** filter.
**Indexing progress** is its own section: it shows how much of the approved cohort the
indexer has finished, with the percentage and, while indexing is still running, the
running and waiting counts. Documents that are indexing now and documents whose indexing
was aborted are listed under the progress bar, and an aborted job can be restarted from
there. When indexing has failed for documents, the section counts them and offers **Show
failed**.

The filters narrow the list:

| Filter | Values |
| --- | --- |
| **Show** | `Pending` (the default: received, ready, with warnings, parsed and duplicate), `All states`, or one state |
| **Warning type** | one warning code or **All warning types**; visible only when **Show** is **With warnings** |
| **Search** | title, publisher or URL |
| **Source quality** | A, B, C or D |
| **Publisher** | free text |
| **Language** | en, de, fr or es |
| **Origin** | `Local and imported`, `Local only` or `Imported only` |
| **Document role** | `Any` (the default), `Evidence` or `Interpretation` |

Below 640 px the filter panel is collapsed behind the **Search and filters** toggle; from
640 px it is always visible, and from 1024 px it is the left rail of the page. **Reset**
clears the search text and every filter and returns the list to the pending view. Leaving
**With warnings** also clears the warning-type selection, so a hidden filter never narrows
another state. It leaves the chosen sort order in place.

The document list heading shows **Documents (n)** for the rows on the page and the matching
result count on the right. When more documents match the filters than the page shows, a
line below the heading says **Showing X of Y matching documents**. A page holds at most 200
documents and there is no next-page control, so a set larger than that is handled with the
selection in the toolbar below or by narrowing the filters.

Use **Sort by** above the list to order the matching documents by their submitted date,
publication date, source quality, title, publisher or language. The adjacent button names
the current direction and reverses it: oldest or newest first for dates, A–D or D–A for
quality, and A–Z or Z–A for text. The default is submitted date, oldest first. Sorting is
done by the server across every matching document before the 200-row limit. A change may
therefore replace the visible rows and clears the current selection, while the open
document stays open. The chosen order stays active when filters or toolbar actions reload
the list and when **Reset** is used.

Each row shows its submitted date and its publication date when one is recorded. Quality
sorting uses the same effective source-quality grade shown at the end of the row. Missing
publication dates always appear last, whichever direction is chosen.

## Review one document

Select a document to open its details: metadata, warnings, figures and the document text.
The **Review actions** section at the bottom of the document panel gathers the controls
for that document. Actions for several documents sit in the toolbar above the list.
**Warnings** never block a decision, but read them first. A document without warnings is
marked **Preselected**: that means it is a candidate for approval, not that it has been
approved.

To approve a submission, tick **I confirm the licence permits this use.**, check the
**Redistribution** setting and the required **Source quality** in **Review actions**, then
**Approve**. Both start from the values stored on the document: the uploader's source
quality override (or the publisher-resolved grade) and the redistribution metadata
supplied at upload. Change them if needed; the licence confirmation always stays yours
to tick. Approval enqueues indexing; the document becomes citable when its state
reaches `indexed`. **Approve selected documents** applies the same licence confirmation,
the **Redistribution for the selection** and the **Source quality for the selection** to
documents selected on the loaded page; it stays disabled until those are complete. When
all selected documents agree, their shared source quality and redistribution start in
those fields; a mixed grade stays empty and must be chosen for the selection. If
four-eyes review is enabled, you cannot approve a document you submitted yourself;
another editor has to review it.

**Reject** a submission that should not enter the corpus; the reason is recorded.
**Withdraw** a document that is already approved, indexing or indexed: it is removed from
search and new citations stop, while past reports keep their evidence and provenance.
A withdrawn document can be returned with **Return to review** (the approval is cleared
and the same version goes back to the unapproved queue) or, for locally submitted
documents, permanently deleted with **Delete permanently**. The permanent delete
removes the document, its versions and stored raw content but keeps the audit entry and
the federation withdrawal tombstone; past report citations remain readable and are
badged **Withdrawn** in the report's evidence list, with a note that they are no longer
current corpus evidence. Imported documents cannot be deleted permanently: they stay
withdrawn so a later change sent by the peer cannot re-import and auto-approve them when
the peer is set to adopt automatically.
**Reparse original** re-reads the stored file when extraction went wrong; the new version
starts unapproved. If indexing failed, **Restart indexing** queues the document again.

## Selecting documents for a batch action

The **Batch editing** panel (German: **Serienverarbeitung**) sits above the document list
and starts closed. **Open batch editing** expands it; **Close batch editing** collapses it
again. Closing keeps an existing selection and its count, and the panel can be reopened at
any time. **Selection scope** offers exactly two ways to choose documents:

| Scope | What it covers |
| --- | --- |
| **Loaded page** | the documents currently visible in the list; a page holds at most 200 |
| **All matches** | every document that matches the current queue filter, including documents the page did not load |

Selecting a scope sets all documents in it. To work on a subset of the loaded page, choose
**Loaded page** and clear the rows you do not want with their checkboxes. **All matches** is
chosen explicitly; it is never inferred from checking every visible row. When more
documents match than the page shows, its banner says how many are not loaded. In that
scope the row checkboxes are disabled, and **Limit to visible** or **Clear selection** are
the ways out.

Changing a filter or search, or switching to another tab, clears the selection. Reloading
the list with the same filters keeps the scope and updates its count. A selection never
carries over to a different set of filters.

### Approval stays page-scoped

**Approve selected documents** applies only to selected documents on the **Loaded page**.
It needs the licence confirmation, a source quality and a redistribution setting for the
selection. It is not offered for **All matches**, because approval is a separate decision
for each submission. Use the document's own **Approve** button or select the page rows to
approve them.

## Batch actions

The toolbar buttons **Change source quality**, **Change redistribution** and **Delete
selected** open a dialog. It names the exact scope — including the filters when **All
matches** is selected — then asks for the action's setting. **Preview changes** evaluates
that frozen selection on the server and reports how many documents matched, how many are
eligible and how many are skipped, grouped by reason. Only after you confirm that preview
does the action start. Changing a setting requires a new preview; a preview expires after
15 minutes. A preview does not change a document, and only you can start it.

The preview is a snapshot. A document that starts matching afterwards is not added, and a
document that stops being eligible before its turn is skipped with a reason instead of
being changed. Closing the dialog, cancelling or letting the preview expire changes
nothing.

| Action | Acts on | Leaves alone |
| --- | --- | --- |
| Source quality | documents in `approved`, `indexing` or `indexed` | every other state |
| Redistribution | `approved`, `indexing` or `indexed`; imported documents may only narrow | other states and a wider setting for an import |
| Delete | submissions that never entered the corpus | `approved`, `indexing`, `indexed`, `withdrawn` |
| Approve selected documents | `ready`, `warning` or `parsed` on the loaded page | everything else; the button stays disabled |

A document whose value already equals the requested value is skipped as unchanged and not
audited. The confirmation always reports skipped documents; none of them is changed.

### Changing source quality

Use the grade dropdown on a row to change one eligible document, or **Change source
quality** in the toolbar to change the selection. The dialog asks for the grade, an
optional note and a preview. A quality change is editorial metadata: it does not re-index
or enqueue re-checks. It affects later retrieval and reports. Every changed document is
audited with its previous grade; a filtered selection also records one summary entry with
its filters and counts. When a quality action finishes, the corpus version is updated
once, so cached results cannot keep using the old gate grade.

### Changing redistribution and licences

The **Licence** shown in a document's metadata is the source's licence name and is not
changed here. **Redistribution** is the permission that controls what a federation peer
may receive. It is shown read-only in the metadata. **Change redistribution** in the
toolbar changes it for the selection, and the same dialog changes it for one document.

* A reason is required. Every changed document records the previous and new value and the
  reason in its audit entry.
* A local document may be widened or narrowed. An imported document may only stay the
  same or become narrower; a wider request is skipped.
* The change applies to future federation exports. It does not re-index, re-check or change
  the corpus version, and copies already received by a peer cannot be recalled. The dialog
  states this before you confirm.
* A document that already has the requested value is skipped as unchanged.

### Deleting submissions

Only a document that has never entered the corpus can be deleted, most often a detected
duplicate. Approved, indexing, indexed and withdrawn documents must be withdrawn instead;
the dialog reports them as skipped. A single submission can still be deleted with
**Delete document** in its **Review actions**, or **Delete this duplicate** in the duplicate
notice.

Deletion is soft and cannot be undone from the page: the row disappears from the queue,
its content hash stops matching new submissions, and the stored original and versions
remain for the audit trail. The dialog states that deletion cannot be undone. Every deleted
document is audited; a filtered selection also records one summary entry with its filters
and counts.

## Large selections and progress

Up to 200 eligible documents finish while the dialog request is open. Larger selections
continue in the background in committed chunks of 200, so **All matches** works beyond any
single request or page. The toolbar keeps a progress strip for running, paused and failed
actions; it survives a page reload. When the action finishes, the queue reloads and the
page reports how many documents changed and skipped. A failed or paused action can be
retried for its remaining documents or dismissed; changed documents are never changed or
audited twice by a retry.

Each document is checked again under a lock when its turn comes. If its state or value
changed since the preview, it is skipped. If the acting editor loses `documents:review`
or the account becomes inactive, the action pauses before the next chunk and keeps the
remaining documents for a retry. The action list and its progress are visible only to the
editor who started it; every route still requires `documents:review`.

## Direct indexing

Direct indexing removes the editorial click for a trusted submitter, not the safety checks.
It needs two independent keys, both off by default and both set by an administrator:

1. The instance mode **Allow trusted accounts to index documents directly** under
   **Admin → Settings**. The first-run setup wizard offers the same switch.
2. The per-account **Direct indexing** switch under **Admin → Users**. No account,
   including the first administrator, is enabled by the default.

Every change is audited. There is no environment variable and no restart: the API and the
worker read the stored values on each request.

A clean, licensed upload is approved at upload when all of these hold: the mode is
effective, the account flag is on, the account has TOTP, the submitter confirmed the
licence, the submission is not a forced duplicate, the exact content hash is new, the
document state is `ready` or `warning`, and every warning is in the allowlist
(`low_source_grade` or `unsupported_language`). Every other warning, including one added
in a later version, blocks and leaves the file in the editorial queue. The submitter's
source-quality override is an editorial act, so it also stays in the queue. Figures are
allowed; their description stays `editor_checked = false`, and a passage that depends on
it keeps the `figure_unchecked` note in the report.

The detail pane shows **Approved directly by the submitter** in the approval row and a
**Direct** badge in the queue. A directly approved document is `approved` and queues the
normal index job; it becomes citable when its state reaches `indexed`. It creates
contradictions and re-checks like any other approved document.

Four-eyes review suspends the mode while it is on. The stored mode stays on, the admin
settings page says it is suspended, and turning four-eyes off resumes it. Withdrawal and
reparse stay editorial in this version: a submitter cannot withdraw their own direct
document, so a trusted submitter who made a mistake must ask an editor. The duplicate
check is the exact content hash; a forced upload is always treated as an editorial
duplicate override and never direct-indexed.

TOTP is an account prerequisite, not a per-request code. An API key or device token can
direct-index only when its owner's account has the flag and TOTP; a leaked key of an
enabled account can therefore direct-index without an interactive prompt. Keep keys
scoped and revoke them when a device or script is retired.

## Related pages

- [User permissions](../users/) explains the roles and the `documents:review` permission.
- [Federation](../federation/) explains documents imported from another instance, including
  peers whose approval policy adopts documents without a queue decision.
