---
title: The editorial queue
description: Review submitted documents, approve them for the corpus, and change quality or delete documents in bulk.
---

The editorial queue holds submitted documents until an editor decides what happens to
them. A document becomes citable only after it is approved and the indexer has processed
it; until then it cannot appear in a report. Documents arrive from **Submit documents** as
a single file, a URL or a batch upload; imported documents from a federation peer also wait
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

Below 640 px the filter panel is collapsed behind the **Search and filters** toggle; from
640 px it is always visible, and from 1024 px it is the left rail of the page. **Reset**
clears the search text and every filter and returns the list to the pending view. Leaving
**With warnings** also clears the warning-type selection, so a hidden filter never narrows
another state.

The document list heading shows **Documents (n)** for the rows on the page and the matching
result count on the right. When more documents match the filters than the page shows, a
line below the heading says **Showing X of Y matching documents**. A page holds at most 200
documents and there is no next-page control, so a set larger than that is handled with the
all-matching selection below or by narrowing the filters.

## Review one document

Select a document to open its details: metadata, warnings, figures and the document text.
The **Review actions** section at the bottom of the document panel gathers the decision and
batch controls. **Warnings** never block a decision, but read them first. A document
without warnings is marked **Preselected**: that means it is a candidate for approval, not
that it has been approved.

To approve a submission, tick **I confirm the licence permits this use.**, choose the
**Redistribution** setting in the metadata and a required **Source quality**, then
**Approve**. Approval enqueues indexing; the document becomes citable when its state
reaches `indexed`. **Approve selected** applies the same licence confirmation, the
redistribution setting and the **Source quality for the selection** to the documents
selected on the page; it stays disabled until a grade is chosen. If four-eyes review is
enabled, you cannot approve a document you submitted yourself; another editor has to
review it.

**Reject** a submission that should not enter the corpus; the reason is recorded.
**Withdraw** a document that is already approved, indexing or indexed: it is removed from
search and new citations stop, while past reports keep their evidence and provenance.
**Reparse original** re-reads the stored file when extraction went wrong; the new version
starts unapproved. If indexing failed, **Restart indexing** queues the document again.

## Page selection and all-matching selection

The checkbox **Select all on this page** in the **Review actions** selects only the documents
loaded on the current page, never the rest of the filtered set; the selected count sits
next to it.

When the whole page is selected and more documents match the filters, a banner appears:
**All N documents on this page are selected.** It offers **Select all N matching
documents.**, which switches the selection to every document matching the current filters,
including documents the page never loaded. The banner then reads **All N matching
documents are selected.** and offers **Clear selection**. If every match fits on the page,
the page selection already covers the filtered set and no banner appears.

The two modes act on different sets:

| Mode | What is selected | Quality and delete act on | Approve selected acts on |
| --- | --- | --- | --- |
| Page selection | the documents loaded on the page | the selected documents | the selected documents |
| All matching | every document matching the filters | every eligible matching document, after a dry-run confirmation | nothing: approval stays page-scoped |

Approval deliberately stays page-scoped, because it needs one licence confirmation, one
redistribution choice and one source grade per document. In all-matching mode the page
says **Approval applies to the page selection only.** and **Approve selected** is
disabled; clear the selection and select the page rows to approve them.

Changing a filter, reloading the list or choosing **Clear selection** clears the selection.
A selection is never carried across pages or filter changes.

## Changing source quality

You can change the source grade of a document that is `approved`, `indexing` or
`indexed`. Use the grade dropdown on a row, the **Source quality override** with **Apply
quality** in the **Review actions** for a page selection, or the same override in all-matching
mode.

- **Page selection:** the override can be applied when every selected document is
  approved, indexing or indexed. A mixed selection that contains a document in another
  state leaves **Apply quality** disabled and the page explains why.
- **All matching:** choosing a grade and applying it first previews the selection. If none
  of the matching documents can be changed, the page says so and nothing happens.
  Otherwise a confirmation names the exact numbers: how many of the matching documents are
  eligible, how many will be skipped because they cannot take a grade, and the target
  grade. Only after you confirm does the change run.

A quality change is editorial metadata: it does not re-index the document and does not
enqueue re-checks. Every changed document is audited with its previous grade; an
all-matching change also records one summary entry with the filters and the counts.

## Deleting submissions

Only a document that has never entered the corpus can be deleted, most often a detected
duplicate. `approved`, `indexing`, `indexed` and `withdrawn` documents cannot be
deleted, because they are or were citable; withdraw them instead. The page describes this
limit next to the delete controls.

- **One document:** **Delete document** in the **Review actions** of an eligible submission,
  or **Delete this duplicate** in the duplicate notice.
- **Page selection:** **Delete selected** deletes the selected documents that may be
  deleted and leaves the corpus documents in the selection alone. The confirmation counts
  only the deletable documents.
- **All matching:** **Delete selected** first previews the selection. It names how many of
  the matching documents can be deleted, how many are skipped because they have entered
  the corpus, and then asks you to confirm the deletion. If none can be deleted, the page
  says so and nothing happens.

Each deletion asks for confirmation in an in-app dialog that names the document or the
number of deletable documents; cancelling changes nothing.

Deletion is soft and cannot be undone from the page: the row disappears from the queue and
the batch, its content hash stops matching new submissions, and the stored original and
its versions stay for the audit trail. Every deleted document is audited; an all-matching
delete also records one summary entry with the filters and the counts. To take a citable
document out of the corpus, use **Withdraw**, not delete.

## Mixed selections, the 5000 cap and confirmation

A selection can contain documents in different states, so each bulk action changes only
the documents it may change and reports the rest as skipped:

| Action | Eligible documents | Skipped |
| --- | --- | --- |
| Quality | `approved`, `indexing`, `indexed` | every other state |
| Delete | any state except `approved`, `indexing`, `indexed`, `withdrawn` | corpus and withdrawn documents |
| Approve selected | `ready`, `warning`, `parsed` (the whole page selection must qualify) | everything else: the button stays disabled |

The confirmation for an all-matching action always shows the exact numbers first: matched
documents, eligible documents and skipped documents. The action then covers every eligible
match, not only the loaded page.

An all-matching action is limited to 5000 eligible documents. If a filter matches more
than that, the server refuses the action with a selection-too-large message and changes
nothing; narrow the filters and run it again. The limit applies to the eligible documents,
not to all matches, and explicit page selections are limited to 200 documents instead.

The preview and the action are two separate requests. If the eligible set changes in
between, for example because another editor approved a document that was in the filter,
the server refuses the action with a selection-changed message and applies nothing.
Reload the list and review the new counts before you confirm again.

Bulk actions run synchronously: the page waits for the result and then reloads the queue.
A filtered action over many documents can take a moment, and a cancel in the browser does
not stop a request the server has already accepted. Approve, quality and delete changes
are always audited with the acting editor.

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
