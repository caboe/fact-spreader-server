---
title: Fact Spreader handbook
description: What Fact Spreader does, what a check returns, and where to start reading.
---

Fact Spreader checks the factual core of a claim. It verifies the claim against a curated
corpus of approved documents, audits what the claim leaves out, and returns a verdict with
citations. It is built for the case where a statement is formally true but misleading.

A report opens with the overall verdict and the explanation that decided it:

![The top of a claim report: the verdict True, with the explanation that the approved corpus supports the claim as stated](assets/report-verdict.png)

The service runs on your own instance. Every answer depends on the documents that instance
has approved and indexed. Fact Spreader does not search the open web for evidence.

## Three things you can do

| Task | You give it | You get |
| --- | --- | --- |
| **Check** | a claim or a passage, as text, file, URL or image | a report with each statement, its verdict, what is true, what is missing, and evidence |
| **Research** | a topic | approved documents and passages, previously checked claims, and an optional cited summary |
| **Submit a document** | a file, a URL or a batch | a document for the editorial queue; it becomes citable only after approval and indexing |

## Start here

- [Signing in](./signing-in/) covers accounts, two-factor authentication and what the
  sign-in box means when a session ends in an open tab.
- [Checking a claim](./checking-a-claim/) explains the inputs, what happens during a check
  and what fast mode changes.
- [Reading a report](./reading-a-report/) walks through the sections of a report and the
  warnings it can carry.
- [Verdicts](./verdicts/) defines the seven verdict values and the rules behind them.
- [Raw retrieval and graph](./raw-retrieval/) explains the diagnostic Retrieval page: what
  it returns, how to read its graph and list views, and why a graph is not a verdict.

## What makes Fact Spreader different

- **The verdict is computed in code.** A model proposes a verdict per statement, but the
  gate, the overall verdict and contradiction detection are deterministic functions over
  the evidence. A model never writes the final label.
- **Evidence is cited, never invented.** Every evidence identifier in a report must exist
  in the retrieved candidate set; anything else is rejected.
- **Leaving things out is part of the check.** The misleadingness audit looks for
  confounders a claim omits, and the report names what is missing instead of stopping at
  the literal wording.
- **Only approved documents count.** Claim text, research queries and uploaded files never
  enter the corpus. A document becomes citable only after approval: usually an editor's,
  and for a trusted account also a direct approval under an administrator's explicit
  policy.
- **The substance is stable.** Verdicts, evidence, citations and warnings do not change
  with the chosen persona or response language. Only the narrative does.

## If you are operating an instance

- [Install on a Linux server](./operating/install-linux/) covers a production deployment
  with Docker Compose, a public hostname, HTTPS and the first-run setup wizard.
- [The editorial queue](./operating/editorial/) covers reviewing submitted documents,
  approving them for the corpus, and changing quality or deleting documents in bulk.

The remaining operator topics, such as providers and models, budgets, retention and
backup, are documented in the repository under `docs/` until their handbook pages are
added.
