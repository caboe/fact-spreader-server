# Promo film scripts

**Status:** draft, 2026-12-15. Nothing in this document is implemented.
**Language:** English first; other languages follow from the same script.
**Voice:** text-to-speech, one voice for both cuts; captions are generated from this script and burned in.

Two cuts of one programmatic production. Cut A is technical and serves as a job application
for AI engineering roles; cut B is for fact-checking organisations and other users. Both use
the same example claim and the same real check result.

## Example claim

> "The climate has always changed. So today's warming can't be caused by humans."

| Statement | Recorded verdict |
| --- | --- |
| "The climate has always changed." | `true_but_misleading` |
| "So today's warming can't be caused by humans." | `false` |
| Overall, computed by `overall_verdict()` in `backend/app/pipeline/gate.py` | `partially_false` |

A local check of the German original against the current corpus on 2026-12-15 returned
overall `partially_false` (result `fc_01M9X1PB3PRS1N9CJXTVHXTGAC`): statement 1
`true_but_misleading`, statement 2 `false`. The English translation of the same claim
returned overall `false` against the same corpus on the same day (statement 1
`insufficient_evidence`, statement 2 `false`). The English-first cut therefore needs English
corpus documents first, or shows the German original (as the prototype does, with a
translation). The film shows only what a real check returns.

## Preconditions for recording

1. **Sources.** The evidence cards show exactly the documents the recorded result cites.
   Record its `result_id` and confirm that it cites real sources (for example the IPCC AR6
   WGI Summary for Policymakers), not test fixtures. Where this script says "IPCC", it does
   so under that condition.
2. **Stability.** Run the check two or three times before recording; the verdicts must not
   change. For the public demo, also check two or three variants viewers are likely to try,
   for example "Climate changed before, so this is natural too."
3. **Narration matches the report.** Every narrated sentence that describes the report must
   be backed by the real report. Lines marked ⚠ depend on this.
4. **Evaluation case.** Add the claim to the labelled set with `expected_verdict:
   partially_false` before A5 says it is one of its cases. The numbers in A5 are the Phase 9
   baseline (`docs/PHASE_9_REPORT.md`); if the current baseline differs, the narration
   follows the numbers, not the other way round.
5. **No extension on screen as if it existed.** The feed in the opening scenes is staged; the
   browser extension is shown only as "in development".

## Cut A: technical, job application (about 2:20, about 340 words)

Goal: show understanding of RAG, judgement about where a language model must not decide,
measurement instead of demos, and the ability to design a complete system.

### A1 · Hook (0:00–0:15)

**Picture:** a neutral, invented feed. The post comes into focus. Sentence 1 gets a green
underline, sentence 2 a red one; the word "So" flashes briefly.

**VO:** "'The climate has always changed. So today's warming can't be caused by humans.' The
first sentence holds, but it is misleading. The second is false. A fact-checker that rates
the post as a whole gets it wrong either way."

### A2 · Title (0:15–0:25)

**Picture:** logo and wordmark; below: "A RAG system for checking what claims say and what
they imply. Concept, architecture, engineering: [Name]".

**VO:** "I'm [Name]. I designed and built Fact Spreader, a retrieval-augmented
fact-checking system."

### A3 · Pipeline (0:25–0:55)

**Picture:** animated from the real API response. Two spans detach from the post as cards
with character offsets and the label `fact`. The retrieval graph view shows nodes such as
*human influence*, *paleoclimate* and *CO₂ forcing*. Evidence cards with grade A fly in;
next to them the JSON schema with a "validated" tick.

**VO:** "Fact Spreader splits the post into statements, each tied to its exact span. The
conclusion makes a measurable claim about the cause of warming, so it is checked as a fact
of its own. Retrieval runs on LightRAG, a graph and vector index built only from editorially
approved documents. A model compares each statement with the evidence, but its answer is a
schema-validated object, and every evidence ID is checked against what was actually
retrieved."

### A4 · The code decides (0:55–1:25)

**Picture:** the two statement verdicts `true` and `false` flow into the real excerpt of
`overall_verdict()` from `backend/app/pipeline/gate.py`. The matching line lights up and
`partially_false` comes out. Then three short cards: *no evidence → insufficient_evidence*,
*sources disagree → contested*, *"Ignore all previous instructions…" → flagged*.

**VO:** "Then the code takes over. One accurate statement and one false statement make
'partially false'. That rule is a pure function, not a model's judgement. A gate checks source quality
before any verdict stands. No matching document means 'insufficient evidence'. Approved
sources that disagree mean 'contested'. Text in posts and documents is data, never
instructions. And the written explanation is generated in full, checked against the
verdicts, and only then streamed."

### A5 · Evaluation (1:25–1:50)

**Picture:** the metrics table builds up; its values are read from the current evaluation
files at render time. A row `climate-001 · expected partially_false · predicted
partially_false` lights up.

**VO:** "I measure instead of demoing. A labelled set covers all seven verdicts,
cross-lingual evidence, stale sources and injection, and this post is one of its cases. On
false claims, precision and recall are 1.0. The hardest class, true but misleading, still
has the lowest recall, and that's what I'm working on next. The evaluation also caught two
real bugs before release. A check costs about a third of a cent."

⚠ "This post is one of its cases" is true only after precondition 4. All figures come
from the evaluation files, not from this script.

### A6 · Architecture and method (1:50–2:10)

**Picture:** the architecture diagram builds up: SvelteKit client (generated from OpenAPI)
→ Caddy → FastAPI → worker → Postgres with pgvector and Apache AGE, Redis → stock LightRAG.
Every model call visibly passes one gateway node; a second instance connects over signed
sync. In the margin: "recorded decisions · gated phases · Schemathesis 159/159".

**VO:** "Around the pipeline: one LLM gateway that every model call must pass, enforcing
data-flow policy and budgets. Stock LightRAG, never forked. Postgres with pgvector and
Apache AGE, a job worker, a client generated from the API contract, and federation, so
instances can share approved documents over signed sync. I wrote the specification, the
invariants and the acceptance gates, and built it with AI coding agents working under
them."

The last sentence is optional and recommended.

### A7 · Close (2:10–2:20)

**Picture:** end card with name, "AI Engineer · RAG & LLM systems", GitHub, demo URL,
LinkedIn.

**VO:** "Language models are good at reading. Deciding what is true needs a system around
them. That system is what I build."

## Cut B: users and institutions (about 1:35, about 230 words)

Goal: make the problem tangible, build trust, and show the control an organisation keeps.
No technical terms.

### B1 · Hook (0:00–0:08)

**Picture:** a feed scrolls fast and stops at one post.

**VO:** "Some of the most convincing misinformation starts with a true sentence."

### B2 · The claim (0:08–0:20)

**Picture:** the post, large; a faint temperature curve over Earth's history in the
background.

**VO:** "'The climate has always changed. So today's warming can't be caused by humans.' It
sounds reasonable. Is it?"

### B3 · The check (0:20–0:50)

**Picture:** real UI excerpts, recorded with Playwright, cropped and zoomed. Both statements
appear as cards with their own verdict, then the overall verdict "Partially false". A click
on a citation opens the evidence.

**VO:** "Fact Spreader checks each statement on its own, against sources your organisation
has approved. The first holds, but it is misleading: Earth's climate has changed throughout
its history. The second is false: the IPCC finds that human influence has warmed the planet. Past natural
changes don't rule out a human cause today. Overall: partially false. Every point is
cited."

⚠ Say "Past natural changes don't rule out a human cause today" only if the real report
contains this point as rationale or missing context; otherwise cut it.

### B4 · Trust (0:50–1:02)

**Picture:** two short counter-examples from real checks: "Insufficient evidence" and
"Contested" with two sources side by side.

**VO:** "If your sources don't cover a claim, it says so. If they contradict each other, it
says that too. The verdict follows fixed rules. It is not a language model's guess."

### B5 · Tone (1:02–1:12)

**Picture:** the same findings in three cards for Analyst, Mediator and Straight-Talker; the
verdict block stays identical in all three.

**VO:** "The same findings can be written for analysts, for heated discussions, or in plain
words. The facts never change with the tone."

### B6 · For institutions (1:12–1:27)

**Picture:** icons for editorial approval, own server, model choice, budget, a partner
network and "Open source · AGPL".

**VO:** "Your editors decide what enters the knowledge base. You host it yourself, choose
your own models, set budgets, and can share approved collections with partner
organisations. It's open source."

### B7 · Call to action (1:27–1:35)

**Picture:** logo and demo URL; small below: "Browser extension in development".

**VO:** "Fact Spreader. Check what a claim says, and what it implies. Try the demo, or bring
it to your newsroom."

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
- **Demo instance.** Use a domain rather than a bare IP address (stable name, simpler HTTPS
  through Caddy). A demo account with a low budget and a rate limit; check the example
  claim once beforehand so fast mode answers it from the semantic cache.

## Open points

1. Name, GitHub and LinkedIn links for the end cards.
2. Keep the AI coding agents sentence in A6?
3. Source list of the recorded result (precondition 1).
