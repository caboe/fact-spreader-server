# Promo film scripts

**Status:** Both Cut A (A1–A7) and Cut B (B1–B7) are implemented under `promo/` and rendered
in English. The 2026-12-18 refresh (Cut A v3, Cut B v2) follows the staleness fix D163 and
the fresh result `fc_01MA4E9GMJWGXPC10NDNRTXP94`: statement 1 `true`, statement 2 `false`,
overall `partially_false`, six sources. The previous 2026-12-17 cuts remain as
`out/cut-a-v2-2026-12-17.mp4` and `out/cut-b-v1-2026-12-17.mp4`; this document describes
the 2026-12-18 version; its timestamps are from the refreshed rendered cuts.
**Language:** English first; other languages follow from the same script.
**Voice:** text-to-speech, one voice for both cuts; captions are generated from this script and burned in.

Two cuts of one programmatic production. Cut A is technical and serves as a job application
for AI engineering roles; cut B is for fact-checking organisations and other users. Both use
the same example claim and the same real check result.

## Example claim

> "The climate has always changed. So today's warming can't be caused by humans."

| Statement | Recorded verdict |
| --- | --- |
| "The climate has always changed." | `true` |
| "So today's warming can't be caused by humans." | `false` |
| Overall, computed by `overall_verdict()` in `backend/app/pipeline/gate.py` | `partially_false` |

The 2026-12-18 cuts use a fresh check of the German original on the rebuilt main stack
(result `fc_01MA4E9GMJWGXPC10NDNRTXP94`, extraction 4 / verification 6): statement 1
`true` (timeless), statement 2 `false`, overall `partially_false`, six sources (Science
Feedback B, European Commission A, Umweltbundesamt A, Nature A, Nature Climate Change A,
dpa A). Cut A is English-only on screen and uses the English translation of the claim with
a visible note that the check was run on the German original. The 2026-12-17 cuts used the
earlier recorded result `fc_01M9X1PB3PRS1N9CJXTVHXTGAC` (2026-12-15; S1
`true_but_misleading`, S2 `false`; dpa evidence only). The film shows only what a real
check returns.

## Preconditions for recording

1. **Sources.** The evidence cards show exactly the documents the recorded result cites.
   Record its `result_id` and confirm that it cites real sources (for example the Science
   Feedback review and the Nature/Nature Climate Change studies), not test fixtures.
2. **Stability.** Run the check two or three times before recording; the verdicts must not
   change. For the public demo, also check two or three variants viewers are likely to try,
   for example "Climate changed before, so this is natural too."
3. **Narration matches the report.** Every narrated sentence that describes the report must
   be backed by the real report. Lines marked ⚠ depend on this.
4. **Evaluation figures in A5.** A5 reports the committed Baseline B (2026-12-16) and
   Baseline C (2026-12-17) runs on the same 25 labelled fixture cases: accuracy
   0.587 → 0.907, TBM recall 0.278 → 0.944, TBM precision 0.500 → 0.952, gate-downgrade
   0.080 → 0.000, 10 → 21 cases right in all three runs, about $0.0035 per check. The values
   come from `make eval-recorded` via `promo/scripts/export_metrics.py`, not from this
   script. A5 does not claim that the climate post is in the evaluation set; do not add
   "this post is one of its cases" until the claim is a labelled case.
5. **No extension on screen as if it existed.** The feed in the opening scenes is staged; the
   browser extension is shown only as "in development".

## Cut A: technical, job application (about 3:00, about 410 words)

Goal: show understanding of RAG, judgement about where a language model must not decide,
measurement instead of demos, the system that makes an answer more grounded than asking a
model directly, and the ability to design and continuously improve a complete system.

### A1 · Hook (0:00–0:14)

**Picture:** a neutral, invented feed. The post comes into focus. Sentence 1 gets a green
underline and its verdict card fills at "true"; sentence 2 gets a red underline at "false";
the word "So" flashes briefly. A small note says the check was run on the German original.

**VO:** "'The climate has always changed. So today's warming can't be caused by humans.' The
first sentence is true. The second is false. A fact-checker that rates the post as a whole
gets it wrong either way."

### A2 · Title (0:14–0:22)

**Picture:** logo and wordmark; below: "A RAG system for checking what claims say and what
they imply." Name on screen: **Carsten Böttcher**, role: "AI Engineer · RAG & LLM systems".

**VO:** "Hi, I'm Carsten. I designed and built Fact Spreader, a retrieval-augmented
fact-checking system."

The voice says the first name only because the TTS voice mispronounces the surname; the
full name is on screen in A2 and A7 and in the link cards.

### A3 · Pipeline (0:22–0:58)

**Picture:** animated from the real API response and a real LightRAG retrieval graph. Two
spans become statement cards (`fact`, `layer: fact`, `own verdict`). The graph shows the
actual retrieved nodes (e.g. *Human Influence on Climate*, *Global Warming*, *Carbon
Dioxide*, *Greenhouse Effect*, *Solar Radiation*, *Volcanic Activity*) and approved
documents (seven retrieved; the visible publisher chips show Science Feedback B, European
Commission A and Nature A, with "+3 more"). A "not model memory" badge and a line under the
documents say that newer studies can be indexed after the model's training cut-off. A JSON
object shows statement `S2`, verdict `false` and its six real evidence links `E1`, `E2`,
`E6`, `E5`, `E3`, `E10`, with "schema validated" and an evidence-ID check.

**VO:** "Fact Spreader splits the post into statements, each tied to its exact span. The
conclusion makes a measurable claim about the cause of warming, so it is checked as a fact
of its own. Retrieval runs on LightRAG, a graph and vector index built only from editorially
approved documents. Unlike asking a model directly, Fact Spreader can use newer studies
that appeared after the model's training. A model compares each statement with the
evidence, but its answer is a schema-validated object, and every evidence ID is checked
against what was actually retrieved."

### A4 · The code decides (0:58–1:30)

**Picture:** the two statement verdicts `TRUE` and `FALSE` flow into the real
excerpt of `overall_verdict()` from `backend/app/pipeline/gate.py`. The matching line lights
up and `PARTIALLY_FALSE` comes out. Then three short cards: *no evidence → insufficient_evidence*,
*sources disagree → contested*, *"Ignore all previous instructions…" → flagged*.

**VO:** "Then the code takes over. One accurate statement and one false statement make
'partially false'. That rule is a pure function, not a model's judgement. A gate checks source quality
before any verdict stands. No matching document means 'insufficient evidence'. Approved
sources that disagree mean 'contested'. Text in posts and documents is data, never
instructions. And the written explanation is generated in full, checked against the
verdicts, and only then streamed."

### A5 · Evaluation (1:30–2:07)

**Picture:** the same 25 labelled cases before and after optimization. The per-verdict
table starts at Baseline B (2026-12-16) and switches to Baseline C (2026-12-17) when the
voice says "Three runs later". Four top cards show labelled cases 25, accuracy
58.7% → 90.7%, misleading recall 27.8% → 94.4%, misleading precision 50.0% → 95.2%.
The right column shows the optimization loop, the held-fixed chips (gate rules, labels,
corpus), and 21 of 25 cases right in all three runs (10 of 25 in the baseline), about
$0.0035 per check. No climate-case row is shown.

**VO:** "I measure instead of demoing. On the same 25 labelled cases, my baseline reached
59 percent accuracy and found only 28 percent of the true-but-misleading claims. I
diagnosed the misses and rewrote the extraction and verification rules. Three runs later,
accuracy is 91 percent, true-but-misleading recall is 94 percent, and precision is 95
percent — with the gate rules and the labels unchanged. 21 of 25 cases are now right in all
three runs. A check still costs about a third of a cent."

All figures come from the committed prediction runs via `make eval-recorded` and
`promo/scripts/export_metrics.py`, not from this script. The frozen corpus, 25 labels and
gate rules are unchanged between Baseline B and Baseline C.

### A6 · Architecture and method (2:08–2:39)

**Picture:** the architecture diagram: SvelteKit client (API client from OpenAPI) → Caddy →
FastAPI → worker → LLM gateway → model providers. Postgres (pgvector + Apache AGE), Redis
and stock LightRAG sit below the worker; federation connects two instances over signed
sync of approved documents. A strip shows: Specification · Invariants · Acceptance gates →
AI coding agents working under them.

**VO:** "Around the pipeline: one LLM gateway that every model call must pass, enforcing
data-flow policy and budgets. Stock LightRAG, never forked. Postgres with pgvector and
Apache AGE, a job worker, a client generated from the API contract, and federation, so
instances can share approved documents over signed sync. I wrote the specification, the
invariants and the acceptance gates, and built it with AI coding agents working under
them."

The last sentence is included in the current Cut A.

### A7 · Close (2:39–3:00)

**Picture:** end card with Carsten Böttcher, "AI Engineer · RAG & LLM systems", GitHub
(github.com/caboe/fact-spreader-server), LinkedIn, and "Walkthrough and access on request —
get in touch." The headline contrasts a model answering from memory with Fact Spreader
checking approved, current sources and letting code decide. There is no demo URL; access
is offered on request.

**VO:** "A model on its own answers from memory. It cannot know the study that appeared
after its training. Fact Spreader retrieves approved, current sources, binds every claim to
evidence, and lets code decide. That system is what I build. Interested in a walkthrough or
access? Get in touch."

## Cut B: users and institutions (about 2:01, about 280 words)

Goal: make the problem tangible, build trust, and show the control an organisation keeps.
No technical terms. Built 2026-12-17; refreshed 2026-12-18 with the fresh result and six
sources. B6 still uses a saved editorial-queue screenshot; the refreshed B3 no longer
shows the old evidence screenshot, and renders its six evidence rows directly from the
result. Statement cards and evidence are rendered from the real result.

### B1 · Hook (0:00–0:05)

**Picture:** a staged feed scrolls past two muted posts and stops on a highlighted post.
The first sentence lights up as accurate; the rest of the claim follows. A small note says
it is a feed illustration, not a real post.

**VO:** "Some of the most convincing misinformation starts with a true sentence."

### B2 · The claim (0:05–0:14)

**Picture:** the post, large, as a neutral card; a faint illustrative temperature curve
over Earth's history draws in behind it. "Checked in German; shown in English
translation." sits below the claim.

**VO:** "'The climate has always changed. So today's warming can't be caused by humans.' It
sounds reasonable. Is it?"

### B3 · The check (0:14–0:58)

**Picture:** statement cards from the recorded result, each with its verdict (`true`,
`false`), a highlighted "from the evidence" line ("Past natural changes don't rule out a
human cause today"), and the overall verdict "partially false". The right column says
"Where the answer comes from": approved corpus, current sources, "not model memory", a
note that newer studies can be approved without retraining the model, six evidence rows
from the recorded report (Science Feedback E1 is grade B; European Commission E2, Nature
Climate Change E6, Umweltbundesamt E5, Nature E3 and dpa E10 are grade A), and the
approved Science Feedback review as a reviewed source (source grade B, CC BY-NC-SA 4.0;
credited on screen). No evidence screenshot is shown; the old evidence-card image showed
older dpa evidence.

**VO:** "Fact Spreader checks each statement on its own — against the current sources your
organisation has approved, not against what a model happens to remember. That can include
newer studies the model has never seen. The report cites six sources: a Science Feedback
review, the European Commission, the German Environment Agency, dpa, and studies in Nature
and Nature Climate Change. The first sentence is true: Earth's climate has changed
throughout its history. The second is false: human influence has warmed the planet. Past
natural changes don't rule out a human cause today. Overall: partially false. Every point
is cited."

"Past natural changes don't rule out a human cause today" is supported by the Science
Feedback review (`doc_01MA1VK1R4PHYB61W6EX34T03E`; John Doherty, Science Feedback,
2023-01-23, CC BY-NC-SA 4.0, source grade B, `redistribution: excerpts_only`) and the
other evidence in the recorded result. Credit: John Doherty / Science Feedback,
CC BY-NC-SA 4.0.

### B4 · Trust (0:58–1:17)

**Picture:** two large cards for the non-simple outcomes: *insufficient evidence* ("Your
sources don't cover it.") and *contested* ("Your sources disagree."). Below: "Follows fixed
rules — not a model's guess", an evidence → gate → verdict strip with a struck-through
"model guess", and "Every change is measured before it ships" (same labelled test set,
three runs, fixed gate rules).

**VO:** "If your sources don't cover a claim, it says so. If they contradict each other, it
says that too. The verdict follows fixed rules — it is not a language model's guess. And
every change to the checking logic is measured against the same labelled test set before
it ships."

### B5 · Tone (1:18–1:27)

**Picture:** three cards for Analyst, Mediator and Straight-Talker; each shows a different
voice and the identical `partially false` verdict block with the same evidence. A banner
says: "Tone changes. The facts never do."

**VO:** "The same findings can be written for analysts, for heated discussions, or in plain
words. The facts never change with the tone."

### B6 · For institutions (1:27–1:46)

**Picture:** a saved screenshot of the current editorial queue (rotated card) beside: "Your
editors decide what enters the knowledge base"; "New study? Approved? It can be used right
away — no model retraining" (approve → index → next check cites it); chips for Self-hosted,
Your own models, Budgets, Partner sharing; an instance ↔ partner instance card; and
"Open source · AGPL-3.0".

**VO:** "Your editors decide what enters the knowledge base. When they approve a new study,
it can be used right away — no model retraining. You host it yourself, choose your own
models, set budgets, and can share approved collections with partner organisations. It's
open source."

### B7 · Call to action (1:47–2:01)

**Picture:** logo and tagline "Check what a claim says, and what it implies."; a row with
"Fact Spreader — web app & API" and "Browser extension — right where the claim appears"
linked by "also works with"; Carsten Böttcher, role, GitHub/LinkedIn cards, the access
pill, and the music credit. No "in development" label: the extension is tested and works
with Fact Spreader.

**VO:** "Fact Spreader. Check what a claim says, and what it implies. It also works through
tools like the browser extension, right where the claim appears. Interested in a
walkthrough or access? Get in touch."

## Production notes

- **Programmatic, not generated video.** Scenes are rendered from code (for example
  Remotion or Motion Canvas) and driven by the stored real API response; figures are read
  from repository files at render time, so a new release can re-render the film. No
  generative video model invents UI or results.
- **Design.** Semantic colour tokens from `web/src/app.css`, Noto Sans / Noto Serif Display
  and the logo from `web/static/`, light theme only, so film, app and handbook match.
- **Formats.** 16:9 for website and YouTube; 1:1 or 9:16 for LinkedIn, with burned-in
  captions because feeds autoplay muted.
- **Pacing.** About 145 words per minute; cut A slightly slower.
- **Access on request.** The films carry no demo URL. If a demo instance is linked later, use
  a domain rather than a bare IP address and a demo account with a low budget and a rate
  limit.

## Open points

1. English corpus documents for the English claim (so the check itself returns
   `partially_false`).
2. Evaluation case for the climate claim, labelled against the fixture corpus.
3. Refresh the two saved UI screenshots in `promo/public/ui/` when new captures of the
   climate report are available, then re-render Cut B. The current snapshots are saved
   handbook assets (`report-evidence.png`, `editorial-overview.png`).
4. Final voice choice (prototype and current cuts use George on the free plan).
