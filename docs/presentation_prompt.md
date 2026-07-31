# Prompt for AI presentation agent

Create a professional slide presentation (16:9) for a Data Science / Computer Science capstone project defense. The presentation should be 14 slides, clean modern design (dark accent color, generous whitespace, one idea per slide, diagrams over text walls). Audience: university professors and capstone reviewers — technically literate, but not familiar with the project. Length target: a 15-minute talk.

## Project facts (use these, do not invent others)

- **Title:** BP Agent Studio: A Multi-Agent AI Platform for Business-Plan Generation and Investment Analysis
- **Authors:** Haythem Ben Jbara (backend) and David Kraljic (frontend)
- **Repository:** https://github.com/Zetchu/BP-Geneation-Platform
- **One-liner:** An AI-native platform where entrepreneurs co-author investor-ready business plans with an LLM "Deep Agent", and investors audit, fact-check, search and transform those plans with a second agent — all grounded in a Neo4j graph.

**The problem (two-sided):**
- Founders: writing an investor-ready business plan is slow and expertise-heavy — structuring the narrative (problem, market, product, team, financials, ask), grounding claims in verifiable market data, keeping the document consistent as it evolves.
- Investors: high volume of heterogeneous plans to screen, audit, fact-check and compare under time pressure; memo and scorecard writing is repetitive.

**The solution — three cooperating LLM Deep Agents (all on Kimi K2.6 via Moonshot's OpenAI-compatible API, LangGraph + Deep Agents framework, temperature 0.6):**
1. **Entrepreneur agent** — co-authors a structured plan (8 tabs × N markdown cards stored as a Neo4j graph). Every write goes through human-in-the-loop (HITL) approval dialogs rendered in the UI (ask_user_choice, confirm_action, confirm_assumptions). Has ~20 tools: graph-backed file operations (a custom Neo4j storage backend maps write_file/edit_file onto Tab/Card nodes), a Data Room for source documents (PDF extraction + OCR), market/competitor/pricing research via web search (Kimi native $web_search + Tavily fallback with daily budgets), and Excel financial-model skills with a sandboxed iteration loop.
2. **Investor agent** — strictly read-only on plans, visibility-gated. Tools: audit_bp (0–10 scores across 8 axes + verdict + follow-up questions), challenge_bp (adversarial bear case), fact_check_bp (extracts verifiable claims → verifies against live web search → verdict per claim with source URLs), summarize_bp, draft_investment_memo, plus deterministic template transforms producing a one-page investment memo (.docx) and a weighted 10-axis deal scorecard (.xlsx with live formulas).
3. **Admin agent** — tag governance: promotes / merges / skips proposed tags into a 6-namespace master taxonomy (stage, sector, business model, region, raise size, customer) with a CHILD_OF hierarchy, using embedding-similarity thresholds (≥0.6 merge, <0.3 promote).

**Hybrid RAG search (investor side):** LLM parses the query into tag filters + residual text → tags resolved against the master taxonomy → hierarchy expansion → graph match of tagged plans → intersection with the investor's visibility set (private / followship / public tiers) → scoring → optional LLM rerank to a 0–10 fit score with rationale. Embeddings: sentence-transformers all-MiniLM-L6-v2 (384-dim) in a Neo4j native cosine vector index.

**Data model (Neo4j, no SQL database):** Entrepreneur → HAS_BP → BusinessPlan → HAS_TAB → Tab → HAS_CARD → Card (markdown + embedding); TAGGED edges to Tag nodes; CAN_VIEW edges (follow relationships with pending/active/denied status); InvestorArtefact nodes DERIVED_FROM plans for full provenance.

**Tech stack:** FastAPI + Neo4j 5 + LangChain/LangGraph/Deep Agents backend; React 18 + TypeScript + TailwindCSS + CopilotKit (AG-UI protocol, SSE streaming chat with generative UI and HITL widgets) frontend; JWT auth with three roles; exports via python-docx, openpyxl, WeasyPrint.

**Evaluation plan (results pending — present as methodology with targets, do NOT fabricate numbers):**
- BP quality: 8-axis rubric, LLM-as-a-judge calibrated against human ratings (target Spearman ρ ≥ 0.6); target ≥ +1.5 points over baseline.
- Factual grounding: claim-verification precision, target ≥ 80% (vs ~50–60% expected for one-shot generation).
- Retrieval: Precision@5 ≥ 0.7, ≥ +15pp over pure vector search (Precision@5 / Recall@10 / MRR).
- Tag governance accuracy ≥ 85%; scripted multi-turn scenario success ≥ 90%.
- Baselines: (a) single-prompt Kimi K2.6 generating the whole plan in one pass, no tools/search; (b) pure MiniLM cosine similarity retrieval.
- Data: self-built suite of 30–50 balanced founder scenarios; Kaggle Crunchbase startup-investments dataset (~54k companies) as grounding/retrieval corpus; logged web-search results for reproducibility. Validation: 30/70 dev/held-out split, paired Wilcoxon test, 5-fold CV over retrieval queries.

## Slide plan

1. **Title** — project title, both authors, capstone defense, date.
2. **The problem** — two-sided pain (founder side / investor side), one stat-style hook line.
3. **The idea** — one diagram: three agents around a shared Neo4j graph; entrepreneur writes (with HITL), investor reads/analyzes, admin curates the taxonomy.
4. **Live product tour** — screenshots placeholders: entrepreneur workspace with chat sidebar + HITL approval dialog; investor workspace with search + audit report.
5. **Entrepreneur Deep Agent** — tool belt visual (graph file-ops, Data Room, web research, Excel skills), HITL loop diagram: propose → approve/edit → write to graph.
6. **Investor Deep Agent** — audit / challenge / fact-check / memo; show the fact-check pipeline: extract claims → web search → verdict + source URL.
7. **Deterministic artefacts** — memo (.docx) and 10-axis weighted scorecard (.xlsx) mockups; why deterministic templates instead of free generation (auditable, gap-revealing).
8. **Graph data model** — the Neo4j schema diagram (nodes + key edges incl. visibility and provenance).
9. **Hybrid RAG search** — the 7-step pipeline as a horizontal flow; why tags + hierarchy + visibility beat plain vector search.
10. **Tag governance agent** — proposed→pending→promote/merge lifecycle, similarity thresholds.
11. **Architecture & stack** — FastAPI / Neo4j / LangGraph / React / CopilotKit block diagram with SSE streaming path.
12. **Evaluation methodology** — metrics table with targets and baselines (label clearly "targets — experiments in progress").
13. **Demo & usage** — how a founder and an investor each use it end-to-end; export formats.
14. **Conclusions & next steps** — what's built, what's being measured, future work (thinking-mode agents, larger eval, multi-language), repo link, thank-you.

## Style notes
- Prefer diagrams and short labeled callouts; max ~30 words of body text per slide.
- Consistent iconography for the three agents (e.g., pen = entrepreneur, magnifier = investor, shield = admin).
- Put speaker notes under every slide: 2–4 sentences of what to say, including one anticipated reviewer question per technical slide.
- Where screenshots are referenced, insert clearly marked placeholders — do not generate fake UI screenshots.
