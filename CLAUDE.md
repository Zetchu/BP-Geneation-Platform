# BP Agent Studio - Development Guidelines

## Project Overview
BP Agent Studio is the AI-powered Business Plan generation platform — entrepreneur Deep Agent + investor Deep Agent + admin tag-governance agent, all on Kimi K2.6 via Moonshot.

**Kimi version note (2026-04):** Upgraded K2.5 → K2.6. Same dual-mode contract (instant temp=0.6 / thinking temp=1.0). Deep Agents stay in instant mode because LangChain's OpenAI-compatible adapter doesn't pass Kimi's `thinking` toggle nor `builtin_function` tools — for agent-facing web search we use a Tavily wrapper rather than Kimi's native `$web_search`.

## Key Design Decisions

### Data Architecture
- **Neo4j Only**: No PostgreSQL - all data stored in Neo4j graph database
- **Graph Model**: Entrepreneur → BusinessPlan → Tab → Card
- **No Auth**: Simplified flow without JWT authentication

### Agent Architecture
- **BPCopilotAgent**: Entrepreneur-side Deep Agent on Kimi K2.6 (instant mode via LangChain)
- **InvestorAgent**: Investor-side Deep Agent on K2.6 (read-only on BPs, audit/memo/transform/RAG/fact-check)
- **AdminAgent**: Tag-governance Deep Agent — promotes/merges proposed tags into the master vocabulary (P6)
- **Tool Handlers**: Functions for updating BP content in Neo4j

### Frontend
- **Selection Page**: New/existing entrepreneur selection
- **Workspace Page**: BP viewer + CopilotKit sidebar chat
- **No Login**: Direct access, entrepreneur ID stored in sessionStorage

## Tech Stack

### Backend
- Python 3.10+
- FastAPI
- Neo4j Python Driver
- httpx (for async HTTP)

### Frontend
- React 18 + TypeScript
- CopilotKit v1.51
- TailwindCSS
- React Router v6

## Project Structure

```
bp_agent_studio/
├── backend/
│   └── app/
│       ├── agents/           # AI agents
│       ├── api/routes/       # API endpoints
│       ├── core/             # Config & DB
│       ├── services/         # Business logic
│       └── main.py
├── frontend/
│   └── src/
│       ├── pages/            # React pages
│       ├── services/         # API client
│       └── App.tsx
└── README.md
```

## Development Commands

### Backend
```bash
cd backend
source venv/bin/activate
# The reload excludes are load-bearing: exports write into bp-sandbox/ and
# data-room/ under backend/, and without the excludes the file watcher
# restarts uvicorn mid-export, silently killing the in-memory job.
uvicorn app.main:app --reload --port 8000 \
  --reload-exclude 'bp-sandbox/*' --reload-exclude 'bp_sandbox/*' \
  --reload-exclude 'data-room/*' --reload-exclude 'investor-artefacts/*'
```

### Frontend
```bash
cd frontend
npm run dev
```

## API Conventions

### Endpoints
- `/api/v1/entrepreneurs/` - Entrepreneur CRUD
- `/api/v1/copilot/runtime` - CopilotKit protocol

### CopilotKit Protocol
- SSE streaming for chat responses
- Event types: RUN_STARTED, TEXT_MESSAGE_*, STATE_SNAPSHOT, RUN_FINISHED
- Headers: X-Entrepreneur-Id, X-Business-Plan-Id

## Neo4j Schema

```cypher
(:Entrepreneur {id, name, company, industry})
  -[:HAS_BP]->
(:BusinessPlan {id, title, status})
  -[:HAS_TAB]->
(:Tab {id, name, slug, order_index})
  -[:HAS_CARD]->
(:Card {id, title, content_md, order_index})
```

## Key Files to Understand

1. **backend/app/services/kimi_service.py** - AI integration with tool calling
2. **backend/app/api/routes/copilot.py** - CopilotKit runtime endpoint
3. **backend/app/services/entrepreneur_service.py** - Neo4j operations
4. **frontend/src/pages/WorkspacePage.tsx** - Main UI with CopilotKit

## Environment Variables

Required in `backend/.env`:
```
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=password
KIMI_API_KEY=your-kimi-key
# OR
OPENAI_API_KEY=your-openai-key


## Notes for Development

- Agent state is tied to entrepreneur ID
- BP content updates go directly to Neo4j
- Frontend refreshes BP data after each chat message
- Tool calling is used to save generated content
