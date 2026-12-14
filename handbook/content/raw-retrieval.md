---
title: Raw retrieval and graph
description: What the Retrieval page returns, how to read its graph and list views, and why a graph is not a verdict.
---

Raw retrieval is a diagnostic view of the approved corpus. It runs the same retrieval a check
uses and shows the matching passages and the extracted graph records, without checking any
claim. It is not a fact check: it returns no verdict, no gate, no summary, no archive hit and
no corpus gap, and it writes nothing. Passages are leads, not verified evidence.

Open **Raw retrieval** in the main navigation. You need the `search:use` permission. Enter a
query, choose a retrieval mode, set the limits for **Graph candidates** and **Passages**, and
decide whether to **Include entities and relationships**. **Retrieve** sends
`POST /v1/retrieval`; the server calls stock LightRAG's `/query/data` and applies the
relevance cut and live-document filtering before returning the response. The page never calls
LightRAG's answer generation, so a query returns no written answer.

A result appears in this order: the counts and cut summary, the **Retrieved graph** panel
(or its empty-state message), the passage list, and **Response JSON** with the full response.

## Raw retrieval and a check

A check turns an input into statements and decides what the approved corpus can support, so
it returns statements, verdicts, evidence, warnings and a report version. Raw retrieval stops
before that: it returns what the retrieval step produced for one query. It has no statements,
verdicts, gate, summary, evidence audit or warning, it never appears in the archive, and a
query that matches nothing is not recorded as a corpus gap.

| | Check | Raw retrieval |
| --- | --- | --- |
| Input | a claim or passage | a query |
| What it returns | statements, verdicts, evidence and warnings | matching passages and extracted graph records |
| What it writes | nothing to the corpus; it can record a corpus gap | nothing: no corpus write, corpus gap, report or archive entry |
| Its job | decide what the approved corpus supports | show what the retrieval path returned, as leads |

A check uses the same retrieval path and the same relevance cut, so this page is the place to
look when a check or a research query returns nothing, too much or the wrong documents. It is
not a substitute for a check: no passage here has been judged against a statement, and a
relevant-looking passage can still be weak, out of date or misleading. For the check itself,
see [Checking a claim](../checking-a-claim/); for what a report makes of its evidence, see
[Reading a report](../reading-a-report/).

## The query-scoped graph

The **Retrieved graph** panel draws the entities and relationships from the response to your
last query. Its subtitle states the limit in plain terms: entities and relationships come
from the returned records, are not verified facts, and a connection is not a verdict or a
cause. It does not call the server on its own: drawing the graph, switching views,
zooming, selecting a record and showing its sources make no request. It is not a whole-corpus
explorer. You cannot browse records the query did not return, expand a node into its
neighbours or load more of the graph; run a different query, or change the mode or limits, to
see a different subgraph. A new query replaces the previous result, including the graph, its
list and any selection.

This follows from where the data comes from. `POST /v1/retrieval` calls stock LightRAG's
`/query/data` and returns a query-scoped result. The page has no data source of its own:
**Response JSON** contains the same response that the graph and list draw from.

## Graph and list views

The panel has two views of the same response, switched with the **Graph** and **List**
buttons:

- **Graph** draws entities as nodes and relationships as edges. It is the initial view.
- **List** shows the same records as selectable rows, grouped under **Entities**,
  **Endpoint-only nodes** (when present) and **Relationships**.

Both views contain every drawable record and open the same details in the detail panel. The
**List** view is the keyboard-accessible equivalent of the canvas: every entity, endpoint-only
node and relationship can be selected without a pointer, and its details and source links
are the same. All controls are keyboard-operable and meet the 44 × 44 px target size.

![The Retrieval page after a query: the Retrieved graph panel above the passage list, with a selected record's details and source document in the detail panel](assets/raw-retrieval-graph.png)

![The Retrieval page in List view: the returned records as selectable rows, with a selected record's details and source document in the detail panel](assets/raw-retrieval-list.png)

## Getting around the graph

The graph view has these controls:

- **Zoom in** and **Zoom out** change the scale of the drawing; the current zoom is shown as
  a percentage.
- **Fit** zooms and pans so that all nodes are in view.
- **Reset layout** lays the graph out again from its starting positions; it does not change
  which records are drawn.
- **Clear selection** removes the current selection and returns the detail panel to its
  prompt.

Click or tap a node or an edge to select it. The selected node or edge is marked on the
graph, and the detail panel shows that record's details and sources. Choosing another record
replaces the selection; **Clear selection** removes it. Selecting never makes a request: the
details come from the response already on the page. In the **List** view, a row is a button
that selects its record and marks it as pressed, so the same details and sources are
reachable by keyboard.

On a narrow screen the panel stacks in one column: the graph view, then the detail panel,
above the passage list, with the query form above everything. The graph keeps a bounded
height and stays inside the page's content column, so it does not push the page sideways at
any supported width.

![The Retrieval page on a phone: the Retrieved graph panel with its detail panel stacked above the passage list](assets/raw-retrieval-phone.png)

## What the detail panel shows

The detail panel uses only values present in the response. A field the record does not carry
is left out rather than filled with a placeholder.

| Record | Shown |
| --- | --- |
| Entity | name, entity type, description, keywords, weight and source documents |
| Relationship | source and target endpoints, description, keywords, weight and source documents |

**Type** is the entity type the extraction recorded, shown as text. **Weight** is the numeric
weight the extraction recorded for the record; it is not a relevance score, a confidence or a
verdict. The passage-level relevance cut is reported separately above the results.
**Keywords** are shown as plain text; they are labels from the extraction, not a ranking.

**Source documents.** Each record carries source keys of the form
`<document_id>@v<version>` (the `file_path` field). The detail panel looks each key up only
among the documents in the same response and shows the matching document's title and
publisher, with a link when the stored document URL is an absolute `http` or `https` URL.
When the title is missing, the source key is shown instead. A `file_path` is a lookup key,
never a link: a key that matches no document in the response adds no source, and a document
URL that is not a safe http(s) URL is never placed in a link.

**Endpoint-only nodes.** A relationship names its endpoints by `src_id` and `tgt_id`, and an
endpoint may have no entity record in the same response. The graph still draws that name as
a node marked **Endpoint only**, so the relationship is not lost. It appears in the graph and
in its own **Endpoint-only nodes** section in the list, and its details say that it is only
referenced as an endpoint of a returned relationship and that no entity record was returned
for the name; no type, description, keywords, weight or source document is invented for it.
The panel counts
endpoint-only nodes separately in the header (**Endpoint-only nodes: k**, shown only when
there are any) and does not add them to the **Entities** count: an endpoint-only node is not
a returned entity record.

**Not drawable records.** A returned record that is malformed — an entity without a usable
name, or a relationship without usable endpoints — is not drawn in the graph or the list.
The panel reports how many returned records were **Not drawable** and says that they remain
in **Response JSON**; the raw records are shown there unchanged. Every drawable record is
shown: the graph does not sample or hide returned records. Duplicate entity records for the
same exact name share one node, with their unique types, descriptions, keywords and sources
merged and the first finite weight kept; different names are never case-folded or merged.
Parallel relationships remain separate edges and separate rows. Disconnected nodes,
self-loops and cycles are all kept.

## What is filtered before the graph is drawn

The browser draws only what the server returned. Two filters run on the server before the
response reaches the page:

1. **Live documents only.** Every passage, entity and relationship is tied to a source
   document version (its `file_path`, `<document_id>@v<version>`). A record is returned only
   when that version exists and the document is approved or indexed and not deleted. Records
   from withdrawn, deleted, unknown or otherwise non-live documents are removed and counted
   as dropped; when any were removed, the page reports them as **Filtered out**, and the
   response JSON carries the `dropped_*` counts.
2. **Relevance cut.** Passages are scored against the query and kept only when they reach the
   configured floor and stay within the configured margin of the best match — the same cut a
   check applies. An entity or relationship is kept only when one of its source documents
   kept a passage. The cut summary above the graph reports the floor, the margin, the best
   score and how many passages, entities and relationships the cut removed.

The page never refetches records and never adds nodes from passages, the query text or
knowledge outside the response. It never brings back a record the server removed. A node is
drawn only because the response contains that entity, or because a relationship names it as
an endpoint; an edge is drawn only because the response contains that relationship.

Two empty states look different on purpose:

- **Graph not requested.** With **Include entities and relationships** off
  (`include_graph = false`), the response carries no entities or relationships and zero graph
  counts. Passages are still retrieved, and the page says that entity and relationship data
  was not included in this query.
- **No graph records.** With the option on, the response can still have no entity or
  relationship, because none survived the relevance and live-document filters. The page says
  so. If records were returned but none could be drawn, the graph panel says that instead and
  reports the **Not drawable** counts. Neither state means that no passage matched; the
  counts and the passage list show what did.

## Why the graph is not a verdict

An edge is an extracted relationship between two names, not a verified fact. Entities and
relationships come from the extraction over approved documents; no statement has been checked
against them. The graph shows what the extraction recorded and where it came from. It does not
say whether a relationship is true, whether sources agree, or how strong the evidence is.

Read the drawing with these limits:

- **No direction.** Edges have no arrowheads. `src_id` and `tgt_id` are the two endpoint names
  of a relationship record; they do not say that one endpoint causes, supports or precedes
  the other. The missing arrows are deliberate, not missing information.
- **No verdict colouring.** No node or edge is coloured by verdict, truth, source grade or
  confidence. The canvas takes its colours from the interface's semantic tokens for
  surfaces, text, borders and selection, so no colour carries a data scale. Entity types are
  written out in the list and the details, not coded by colour or shape.
- **No confidence or causality.** Weight is extraction metadata, not a confidence score. An
  edge does not claim that one endpoint causes or influences the other, and a cycle in the
  graph is a loop in the records, not a contradiction or a feedback loop.
- **Layout is cosmetic.** Node positions are chosen by the layout algorithm to make the
  drawing readable. Distance, clustering and the order of nodes on screen do not encode
  importance, time, document membership, similarity or confidence.
- **Extraction can be incomplete, wrong or merged.** Relationships are extracted
  automatically and can be missed or mistaken. Entities are joined by exact name, so two
  unrelated mentions of the same name can share a node, and the same thing can appear under
  two names.
- **No evidence of absence.** A record that is not in this graph was not returned for this
  query. It does not mean the corpus has nothing on the subject or that the relationship does
  not exist.

A graph record is not evidence and is never cited in a report. To decide what the corpus
supports, run a check and read its report: [Checking a claim](../checking-a-claim/) and
[Reading a report](../reading-a-report/).

## Limitations

The panel is deliberately narrow:

- **Read-only.** Nothing in the graph or the list can be edited: you cannot add, rename,
  merge, move or delete entities or relationships, or annotate them.
- **Query-scoped.** The graph is the current response only. It is not a whole-corpus
  explorer: there is no browsing the corpus graph, expanding a node's neighbours or loading
  records beyond what the query returned.
- **No LightRAG dashboard or proxy.** The page does not expose LightRAG's own interface and
  does not forward graph requests to LightRAG. LightRAG's answer generation is never called.
- **No corpus or editorial writes.** A query does not submit, approve, withdraw or delete a
  document and records no corpus gap or other editorial entry. Only live approved or indexed
  document versions are returned.
- **No new model calls.** Drawing, selecting, zooming, fitting, resetting the layout and
  switching views make no request and no model call. A query still uses the existing
  retrieval path: LightRAG's keyword and embedding calls and the relevance embeddings go
  through the gateway and its budget rules.
- **The graph view can fail to load.** If the drawing cannot be loaded, the panel says so;
  the **List** view and **Response JSON** still show the same records.
