# BP Agent Studio

An AI-native platform where **entrepreneurs co-author investor-ready business
plans** with a Deep Agent, and **investors discover, follow, audit, and
analyse** those plans with a parallel agent dedicated to consumption.

Two personas, one Neo4j graph, one Kimi K2.5 brain, three roles
(`entrepreneur` / `investor` / `admin`).

---

## What's in the box

### Entrepreneur side
- **Deep Agent co-author** that drafts an 8-tab × N-card BP structure with
  HITL approvals and a deterministic review loop
- **Data Room** for source documents (PDFs, transcripts, decks); the agent
  reads the room before writing
- **Investor Pack export** — sandbox-iterated Excel + Word + PDF, with
  formulas wired and review-and-fix loops
- **Per-BP visibility** (`private` / `followship` / `public`) + a 1–2 sentence
  **public teaser** that's always visible to browsing investors
- **Followers panel** — accept / deny investor follow requests, revoke active
  followers

### Investor side
- **Browseable entrepreneur feed** with reduced info (name, company, BP
  teasers, follow status)
- **Investor's own Deep Agent** — `audit_bp`, `summarize_bp`,
  `draft_investment_memo`, RAG `search_bps`, `transform_bp_with_template`
- **Hybrid RAG search** — natural-language → tag filters + vector search +
  LLM rerank with 0–10 fit scores
- **Transform** — Investment Memo (DOCX) and Deal Scorecard (XLSX) generated
  deterministically from any BP the investor has access to
- **Saved searches** + per-investor artefacts library

### Admin side
- **Read-everything dashboard** at `/admin` — Stats / Users / Entrepreneurs /
  Investors / BPs / Artefacts
- No moderation actions in v1 (suspend, override visibility, edit-any are
  fast-follow)

---

## Architecture

```
┌──────────────────────────── Frontend (React + TS + Tailwind + Vite) ───────────────────────────┐
│                                                                                                 │
│   /                      Public landing                                                         │
│   /for-entrepreneurs     Marketing                                                              │
│   /for-investors         Marketing                                                              │
│   /login  /signup        Auth (JWT in HttpOnly cookie)                                          │
│   /app                   Role dispatcher                                                        │
│                                                                                                 │
│   /app/entrepreneur                Entrepreneur home — stats, follow requests, BP cards         │
│   /workspace/:eid/:bpId            BP authoring workspace (CopilotKit chat sidebar)             │
│                                                                                                 │
│   /investor/:iid                   Investor home — 3 tabs (Entrepreneurs/BPs/Following)         │
│   /investor/:iid/bp/:bpId          Read-only BP view + investor agent chat                      │
│   /entrepreneurs/:eid              Public-to-investor entrepreneur profile                      │
│                                                                                                 │
│   /admin                           Admin dashboard                                              │
│                                                                                                 │
└────────────────────────────────────────┬──────────────────────────────────────────────────────┘
                                         │ JWT cookie + (dev) X-API-Key fallback
                                         ▼
┌────────────────────────── Backend (FastAPI + Deep Agents + Kimi K2.5) ────────────────────────┐
│                                                                                                 │
│   /api/v1/auth/{signup,login,logout,me,me/password,claim}                                       │
│   /api/v1/copilot/runtime               CopilotKit AG-UI streaming endpoint                     │
│                                         (forks on X-Actor-Type header → entrepreneur            │
│                                          OR investor Deep Agent)                                │
│                                                                                                 │
│   /api/v1/entrepreneurs/*               Entrepreneur CRUD + BP CRUD + cards                     │
│   /api/v1/entrepreneurs/discover        Browseable feed (investor/admin only)                   │
│   /api/v1/entrepreneurs/{id}/profile    Public profile, visibility-aware BP list                │
│                                                                                                 │
│   /api/v1/investors/*                   Investor CRUD + visible BP feed + saved searches        │
│   /api/v1/investors/{id}/search         Hybrid RAG (parse → tag-filter → vector → rerank)       │
│   /api/v1/investors/{id}/follows/{eid}  Follow request                                          │
│   /api/v1/entrepreneurs/{eid}/follow-requests/{iid}/{accept|deny|revoke}                        │
│   /api/v1/entrepreneurs/{eid}/invitations/{iid}                                                 │
│   /api/v1/investors/{iid}/bps/{bpId}/transform     Memo / scorecard generation                  │
│                                                                                                 │
│   /api/v1/business-plans/{id}/{visibility,tags,tags/auto}                                       │
│   /api/v1/embeddings/{backfill,search}  Sentence-transformer pipeline                           │
│   /api/v1/admin/{stats,users,entrepreneurs,investors,bps,artefacts}                             │
│                                                                                                 │
└────────────────────────────────────────┬──────────────────────────────────────────────────────┘
                                         ▼
┌──────────────────────────────────── Neo4j 5.13+ ───────────────────────────────────────────────┐
│                                                                                                 │
│   (:User {role})─[:HAS_PROFILE]─►(:Entrepreneur│:Investor)                                      │
│                                                                                                 │
│   (:Entrepreneur)─[:HAS_BP]─►(:BusinessPlan {visibility, teaser_md})                            │
│       └─[:HAS_BP]─►(:BusinessPlan)─[:HAS_TAB]─►(:Tab)─[:HAS_CARD]─►(:Card {embedding})          │
│                                                                                                 │
│   (:Investor)─[:CAN_VIEW {status, source}]─►(:Entrepreneur)                                     │
│   (:BusinessPlan)─[:TAGGED]─►(:Tag {namespace, value})                                          │
│   (:Investor)─[:HAS_ARTEFACT]─►(:InvestorArtefact)─[:DERIVED_FROM]─►(:BusinessPlan)             │
│   (:Investor)─[:HAS_SAVED_SEARCH]─►(:SavedSearch)                                               │
│                                                                                                 │
│   Native vector index on :Card.embedding (cosine, 384-dim, all-MiniLM-L6-v2)                    │
│                                                                                                 │
└─────────────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## Getting Started

### Prerequisites

- Python 3.10+
- Node.js 18+
- Neo4j 5.13+ (Desktop or Aura)
- Kimi (Moonshot) API key — `https://api.moonshot.ai/v1`

### Backend

```bash
cd backend
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# Edit .env — set NEO4J_*, KIMI_API_KEY, JWT_SECRET, etc.

uvicorn app.main:app --reload --port 8000
```

The startup banner tells you the auth mode:

```
WARNING  AUTH MODE: service-auth ENABLED — X-API-Key + thin headers accepted alongside JWT.
WARNING  JWT_SECRET is the default dev sentinel — set a strong secret in env before production.
```

### Frontend

```bash
cd frontend
npm install
npm run dev   # http://localhost:5174
```

Vite proxies `/api/*` to `:8000`, so you can use the app without setting
`VITE_API_URL`.

### First user

```bash
# Open http://localhost:5174 → Sign up
# Pick "I'm an entrepreneur" or "I'm an investor"
# Or POST /api/v1/auth/signup directly with role="admin" (dev only)
```

For an admin account in dev, use the API directly (admin signup is gated
behind `ENABLE_SERVICE_AUTH=true` and protected by `STUDIO_API_KEY` if set):

```bash
curl -X POST http://localhost:8000/api/v1/auth/signup \
     -H "Content-Type: application/json" \
     -d '{"email":"admin@dev.local","password":"changeme","role":"admin"}'
```

---

## Roles + URL map

| Role | Lands on | Can also see |
|---|---|---|
| `entrepreneur` | `/app/entrepreneur` | `/workspace/:eid/:bpId` (own BPs only) |
| `investor` | `/investor/:iid` | `/entrepreneurs/:eid` (browse), `/investor/:iid/bp/:bpId` (read-only BP) |
| `admin` | `/admin` | Everything — entrepreneur workspaces, investor consoles, all BPs (incl. private) |

Default redirect: `/app` reads the JWT and routes to the right home.

---

## Key concepts

### Visibility tiers

Every BP has one of three tiers (`Entrepreneur.discoverable` is a separate,
profile-level switch):

| Tier | Who sees it |
|---|---|
| `private` (default) | Only the owning entrepreneur (and admins). Investors can't even tell it exists. |
| `followship` | Investors with `:CAN_VIEW {status: 'active'}` to the owner. Title + teaser are visible to all browsing investors; full content unlocks on follow. |
| `public` | Every logged-in investor. Full content visible. |

Encoded in a single Cypher chokepoint at
`backend/app/services/visibility_service.py` so the rule can't drift.

### Follow flow

Two paths to grant access:

- **Investor → Entrepreneur (request)**: investor calls `request_follow` →
  `:CAN_VIEW {status: 'pending'}`. Entrepreneur accepts → `'active'`. Or
  denies → `'denied'`.
- **Entrepreneur → Investor (invite)**: entrepreneur calls `invite_investor` →
  `:CAN_VIEW {status: 'active', source: 'entrepreneur_invite'}` immediately.

Idempotent via Cypher `MERGE`. Revoke flips an active edge to `'denied'`.

### Tagging + embeddings + RAG

Closed-vocabulary tags across 6 namespaces (`stage`, `sector`,
`business_model`, `region`, `raise_size`, `customer`). Auto-tagging via
Kimi reads BP content and writes `:TAGGED` edges. Cards are embedded with
`sentence-transformers/all-MiniLM-L6-v2` (384-dim) into a Neo4j native
vector index, debounced subscriber re-embeds on card updates.

Investor RAG pipeline (7 steps):

1. Parse query (Kimi) → `{tag_filters, residual}`
2. Tag-filter Cypher → candidate BPs
3. Intersect with `visible_bps_for(investor_id)` (visibility chokepoint)
4. Embed residual → 384-dim vector
5. Vector-search across cards in candidates
6. Group by BP, take best-matching card per BP
7. LLM rerank → 0–10 fit score + one-sentence rationale

### Transform (investor side)

Two deterministic templates ship in v1 under
`backend/app/skills/investor_templates/`:

- `memo_template.render_memo` → one-page Investment Memo (DOCX)
- `scorecard_template.render_scorecard` → 10-axis weighted Deal Scorecard (XLSX)

Outputs are stored as `:InvestorArtefact` nodes attached to the investor,
with files on disk under `backend/investor-artefacts/`. Custom
investor-uploaded templates are deferred to v2.

### Deep Agents

The agent runtime (`backend/app/deepagents/`) wraps the
`langchain-deepagents` SDK with a Neo4j storage backend. Two personas, two
toolbelts:

- **Entrepreneur**: file ops on cards (read / write / edit), Data Room,
  research, Investor Pack export — all writes
- **Investor**: read-access (gated by visibility), audit / summarise /
  draft memo, RAG search, transform — never writes BP content

Both share the same CopilotKit runtime
(`/api/v1/copilot/runtime`). The route forks on the `X-Actor-Type` header.

---

## Project structure

```
bp_agent_studio/
├── backend/
│   ├── app/
│   │   ├── agents/                       Legacy + active agents (neo4j_agent is the BP CRUD layer)
│   │   ├── deepagents/                   Deep Agent factories + tools
│   │   │   ├── bp_agent.py                 entrepreneur agent factory
│   │   │   ├── investor_agent.py           investor agent factory
│   │   │   ├── investor_prompts.py
│   │   │   ├── investor_tools.py
│   │   │   ├── tools.py                    entrepreneur tools (file ops + skills)
│   │   │   ├── prompts.py                  entrepreneur system prompt
│   │   │   └── neo4j_storage_backend.py    file-ops ↔ Tab/Card mapping
│   │   ├── api/routes/
│   │   │   ├── auth.py                     /auth/*
│   │   │   ├── admin.py                    /admin/*
│   │   │   ├── copilot.py                  CopilotKit runtime (forks on X-Actor-Type)
│   │   │   ├── entrepreneurs.py
│   │   │   ├── investors.py                investor + follow + transform endpoints
│   │   │   ├── tags.py                     tag CRUD + embeddings
│   │   │   ├── data_room.py
│   │   │   └── export.py                   Investor Pack export
│   │   ├── services/
│   │   │   ├── auth_service.py             :User CRUD + JWT
│   │   │   ├── visibility_service.py       single-source-of-truth read rule
│   │   │   ├── follow_service.py           :CAN_VIEW edge management
│   │   │   ├── tagging_service.py          tag CRUD + auto-tag (Kimi) + tag-filter Cypher
│   │   │   ├── embedding_service.py        sentence-transformers + Neo4j vector index
│   │   │   ├── embedding_subscriber.py     debounced re-embed on card updates
│   │   │   ├── rag_service.py              7-step hybrid pipeline
│   │   │   ├── transform_service.py        memo/scorecard rendering + artefacts
│   │   │   ├── investor_service.py         :Investor CRUD + saved searches
│   │   │   ├── entrepreneur_service.py     :Entrepreneur CRUD + browse + public profile
│   │   │   └── data_room_service.py
│   │   ├── skills/
│   │   │   ├── investor_templates/         memo + scorecard renderers
│   │   │   ├── bp_excel_iteration_skill.py Investor Pack core
│   │   │   └── …
│   │   ├── core/
│   │   │   ├── auth_dependencies.py        current_user / require_role
│   │   │   ├── config.py                   JWT_SECRET, ENABLE_SERVICE_AUTH, etc.
│   │   │   └── neo4j_db.py                 connection + schema
│   │   └── main.py                          FastAPI app, middleware, router wiring
│   ├── requirements.txt
│   └── .env.example
│
├── frontend/
│   ├── src/
│   │   ├── pages/
│   │   │   ├── LandingPage.tsx             /
│   │   │   ├── ForEntrepreneursPage.tsx
│   │   │   ├── ForInvestorsPage.tsx
│   │   │   ├── LoginPage.tsx
│   │   │   ├── SignupPage.tsx
│   │   │   ├── AppRouter.tsx               /app — role dispatcher
│   │   │   ├── EntrepreneurHomePage.tsx    /app/entrepreneur
│   │   │   ├── EntrepreneurPublicProfilePage.tsx   /entrepreneurs/:id
│   │   │   ├── WorkspacePage.tsx           /workspace/:eid/:bpId
│   │   │   ├── InvestorWorkspacePage.tsx   /investor/:iid (3 tabs)
│   │   │   ├── InvestorBPViewPage.tsx      /investor/:iid/bp/:bpId
│   │   │   └── AdminDashboardPage.tsx      /admin
│   │   ├── components/
│   │   │   ├── RouteGuard.tsx              auth gate + role check
│   │   │   ├── MarketingNav.tsx
│   │   │   ├── UserMenu.tsx                logout + role/email
│   │   │   ├── BPVisibilitySelector.tsx    eye-button popover
│   │   │   ├── BPTeaserEditor.tsx
│   │   │   ├── EntrepreneurDiscoverableToggle.tsx
│   │   │   ├── EntrepreneurCard.tsx        investor browse grid
│   │   │   ├── FollowRequestPanel.tsx
│   │   │   ├── InvestorSearchBar.tsx       RAG search + saved searches
│   │   │   ├── InvestorArtefactsPanel.tsx
│   │   │   ├── DataRoomPanel.tsx
│   │   │   └── …
│   │   ├── contexts/
│   │   │   └── AuthContext.tsx             useAuth() + login/signup/logout
│   │   ├── services/
│   │   │   ├── api.ts                      entrepreneur + tags + admin
│   │   │   ├── investorApi.ts              investor + follow + RAG + transform
│   │   │   └── dataRoomApi.ts
│   │   ├── App.tsx
│   │   └── main.tsx
│   ├── package.json
│   └── vite.config.ts
│
├── docs/                                   architectural notes + brainstorm transcripts
└── README.md
```

---

## Environment variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `NEO4J_URI` | Yes | `bolt://localhost:7687` | Neo4j Bolt URL |
| `NEO4J_USER` | Yes | `neo4j` | |
| `NEO4J_PASSWORD` | Yes | `password` | |
| `KIMI_API_KEY` | Yes | — | Moonshot API key |
| `KIMI_API_BASE` | No | `https://api.moonshot.ai/v1` | |
| `JWT_SECRET` | **Yes (prod)** | `dev-only-CHANGE-ME-please` | A strong random secret. Loud warning if left at default. |
| `JWT_EXPIRY_SECONDS` | No | `3600` | Session expiry |
| `JWT_COOKIE_SECURE` | No | `false` | Flip to `true` in production (HTTPS) |
| `ENABLE_SERVICE_AUTH` | No | `true` | When `true`, `X-API-Key` + thin headers (`X-Entrepreneur-Id` / `X-Investor-Id`) work alongside JWT. **Set to `false` in production.** |
| `STUDIO_API_KEY` | No | empty | If set, the legacy thin-header path requires this. Also gates admin signup. |

A `.env.example` is shipped — copy it to `.env` and fill in the secrets.

---

## Auth modes

The platform supports two auth paths simultaneously (controlled by
`ENABLE_SERVICE_AUTH`):

1. **JWT auth** (browser path) — email + password → JWT in `bpas_jwt`
   HttpOnly cookie. `current_user` dependency reads the cookie. `Bearer`
   header also accepted for non-browser callers.
2. **Service auth** (dev / scripts) — `X-API-Key` + one of
   `X-Entrepreneur-Id` / `X-Investor-Id` / `X-Admin-Id`. Synthesises a
   `CurrentUser` without a real `:User` node. **Disabled in production**
   (`ENABLE_SERVICE_AUTH=false`).

---

## Out of scope (v1)

- Email verification at signup, password reset (admin can manually reset)
- OAuth (LinkedIn / Google), magic-link login
- Profile photos / avatars
- Real-time notifications (follow accepted, new BP from someone you follow)
- Profile slugs (URLs are UUIDs)
- Admin moderation actions (suspend, override visibility, edit-any)
- Rate limiting / abuse protection — needed before any open signup
- Audit logging for admin actions
- Custom investor-uploaded templates (only memo + scorecard ship)
- Account deletion (admin can drop manually)

---

## License & intent

Private development repo. Not licensed for external distribution at this
stage.
