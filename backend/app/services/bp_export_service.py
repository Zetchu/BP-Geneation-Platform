"""
BP Investor Pack export orchestrator.

Runs the three renderers (Excel iteration skill → Word deterministic →
PDF via LibreOffice) in a single async job, streams progress over the
WebSocket, and snapshots every artifact to the Data Room under a
timestamped folder.

Job state is kept in an in-memory dict. The `POST /investor-pack` endpoint
returns `202` with a job id; the frontend subscribes to `export_status`
events via the existing WebSocket channel (entity_id = bp_id).
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.agents.neo4j_agent import neo4j_agent
from app.services.data_room_service import get_data_room_service
from app.services.excel_sandbox_service import get_excel_sandbox_service
from app.services.pdf_renderer import docx_bytes_to_pdf, html_to_pdf, pdf_renderer_health
from app.services.websocket_service import get_websocket_service
from app.services.word_renderer import render_bp_docx
from app.skills.bp_excel_iteration_skill import generate_excel_for_bp

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Job state
# ---------------------------------------------------------------------------

@dataclass
class ExportJob:
    job_id: str
    bp_id: str
    entrepreneur_id: Optional[str]
    status: str = "pending"
    step: str = ""
    progress: int = 0
    folder_path: Optional[str] = None  # data-room path like /Exports/2026-04-22_10-30
    files: List[Dict[str, Any]] = field(default_factory=list)
    error: Optional[str] = None
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: Optional[datetime] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "job_id": self.job_id,
            "bp_id": self.bp_id,
            "entrepreneur_id": self.entrepreneur_id,
            "status": self.status,
            "step": self.step,
            "progress": self.progress,
            "folder_path": self.folder_path,
            "files": self.files,
            "error": self.error,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
        }


# In-memory job registry. Keyed by job_id. The authoritative object for a
# RUNNING job (mutated in-place on the event loop); every transition is also
# written through to an (:ExportJob) node so jobs survive a restart.
_JOBS: Dict[str, ExportJob] = {}

# Strong references to in-flight background tasks — asyncio's loop keeps only
# weak refs, so unreferenced tasks can be garbage-collected mid-flight.
_BG_TASKS: set = set()


# ---------------------------------------------------------------------------
# Durability — (:BusinessPlan)-[:HAS_EXPORT_JOB]->(:ExportJob)
# ---------------------------------------------------------------------------

async def _persist_job(job: ExportJob) -> None:
    """Best-effort write-through of the job to Neo4j.

    Never raises: a Neo4j hiccup must not fail an export whose rendering
    succeeded (same posture as the WS publish guard in `_emit`). `files` is a
    list of dicts, which Neo4j node properties can't hold — stored as JSON.
    Datetimes are stored as ISO strings so rehydrated jobs serialize
    byte-identically to live ones in `as_dict()`.
    """
    import json as _json

    from app.agents.neo4j_agent import PLATFORM
    from app.core.neo4j_db import neo4j_conn

    try:
        # MERGE the job FIRST so state always persists even if the BP node is
        # gone (deleted mid-export) — the relationship attaches only when the
        # BP still exists.
        await neo4j_conn.execute_query(
            """
            MERGE (j:ExportJob {id: $job_id, platform: $platform})
            SET j.business_plan_id = $bp_id,
                j.entrepreneur_id = $entrepreneur_id,
                j.status = $status,
                j.step = $step,
                j.progress = $progress,
                j.folder_path = $folder_path,
                j.files_json = $files_json,
                j.error = $error,
                j.started_at = $started_at,
                j.finished_at = $finished_at
            WITH j
            OPTIONAL MATCH (bp:BusinessPlan {id: $bp_id, platform: $platform})
            FOREACH (b IN CASE WHEN bp IS NULL THEN [] ELSE [bp] END |
                MERGE (b)-[:HAS_EXPORT_JOB]->(j))
            """,
            {
                "bp_id": job.bp_id,
                "platform": PLATFORM,
                "job_id": job.job_id,
                "entrepreneur_id": job.entrepreneur_id,
                "status": job.status,
                "step": job.step,
                "progress": job.progress,
                "folder_path": job.folder_path,
                "files_json": _json.dumps(job.files or []),
                "error": job.error,
                "started_at": job.started_at.isoformat(),
                "finished_at": job.finished_at.isoformat() if job.finished_at else None,
            },
        )
    except Exception as e:
        logger.warning(f"[export:{job.job_id}] job persist failed (non-fatal): {e}")


def _job_from_row(row: Dict[str, Any]) -> ExportJob:
    """Rebuild an ExportJob from a persisted (:ExportJob) node's properties."""
    import json as _json

    started_raw = row.get("started_at")
    finished_raw = row.get("finished_at")
    return ExportJob(
        job_id=row["id"],
        bp_id=row.get("business_plan_id", ""),
        entrepreneur_id=row.get("entrepreneur_id"),
        status=row.get("status", "failed"),
        step=row.get("step", ""),
        progress=int(row.get("progress") or 0),
        folder_path=row.get("folder_path"),
        files=_json.loads(row.get("files_json") or "[]"),
        error=row.get("error"),
        started_at=(
            datetime.fromisoformat(started_raw)
            if started_raw
            else datetime.now(timezone.utc)
        ),
        finished_at=datetime.fromisoformat(finished_raw) if finished_raw else None,
    )


async def get_job(job_id: str) -> Optional[ExportJob]:
    """Read-through: the in-memory object is authoritative for running jobs
    (it may be one `_emit` ahead of the persisted row); fall back to Neo4j for
    jobs from before a restart."""
    live = _JOBS.get(job_id)
    if live is not None:
        return live
    from app.agents.neo4j_agent import PLATFORM
    from app.core.neo4j_db import neo4j_conn

    try:
        rows = await neo4j_conn.execute_query(
            "MATCH (j:ExportJob {id: $job_id, platform: $platform}) RETURN j",
            {"job_id": job_id, "platform": PLATFORM},
        )
    except Exception as e:
        logger.warning(f"[export] job load failed: {e}")
        return None
    if not rows:
        return None
    return _job_from_row(dict(rows[0]["j"]))


async def list_jobs_for_bp(bp_id: str) -> List[ExportJob]:
    """Persisted rows overlaid by in-memory jobs (in-memory wins), newest first."""
    from app.agents.neo4j_agent import PLATFORM
    from app.core.neo4j_db import neo4j_conn

    by_id: Dict[str, ExportJob] = {}
    try:
        rows = await neo4j_conn.execute_query(
            """
            MATCH (j:ExportJob {business_plan_id: $bp_id, platform: $platform})
            RETURN j ORDER BY j.started_at DESC LIMIT 50
            """,
            {"bp_id": bp_id, "platform": PLATFORM},
        )
        for row in rows:
            job = _job_from_row(dict(row["j"]))
            by_id[job.job_id] = job
    except Exception as e:
        logger.warning(f"[export] job list load failed: {e}")
    for j in _JOBS.values():
        if j.bp_id == bp_id:
            by_id[j.job_id] = j
    return sorted(by_id.values(), key=lambda j: j.started_at, reverse=True)


async def mark_orphaned_jobs_failed() -> int:
    """Startup reconciliation: a persisted job that isn't terminal has no
    asyncio task anymore (the process restarted mid-export) — mark it failed
    so GET /export/jobs/{id} stays truthful."""
    from app.agents.neo4j_agent import PLATFORM
    from app.core.neo4j_db import neo4j_conn

    try:
        rows = await neo4j_conn.execute_query(
            """
            MATCH (j:ExportJob {platform: $platform})
            WHERE NOT j.status IN ['complete', 'failed']
            SET j.status = 'failed',
                j.step = 'Export interrupted',
                j.error = 'Server restarted during export',
                j.finished_at = $now
            RETURN count(j) AS n
            """,
            {"platform": PLATFORM, "now": datetime.now(timezone.utc).isoformat()},
        )
        n = rows[0]["n"] if rows else 0
        if n:
            logger.info(f"[export] marked {n} orphaned export job(s) as failed")
        return n
    except Exception as e:
        logger.warning(f"[export] orphan reconciliation failed: {e}")
        return 0


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

async def _emit(job: ExportJob, status: str, step: str, progress: int, **extra: Any) -> None:
    """Update the job and push a WebSocket event."""
    job.status = status
    job.step = step
    job.progress = progress
    for k, v in extra.items():
        if hasattr(job, k):
            setattr(job, k, v)
    try:
        await get_websocket_service().publish_export_status(
            business_plan_id=job.bp_id,
            job_id=job.job_id,
            status=status,
            step=step,
            progress=progress,
            folder_path=job.folder_path,
            files=job.files or None,
            error=job.error,
        )
    except Exception as e:
        logger.warning(f"[export:{job.job_id}] WS publish failed: {e}")
    # Write-through so the job survives a restart (best-effort, never raises).
    await _persist_job(job)


def _timestamp_folder_name() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M")


async def _find_last_approved_py(bp_id: str) -> Optional[str]:
    """Look for the most-recent approved BP_Excel_Model.py under /Exports/.

    Returns the absolute storage_path or None if none exist yet.
    """
    dr = get_data_room_service()
    try:
        root = await dr.list_data_room(bp_id, "/Exports")
    except Exception:
        return None

    subfolders = sorted(
        (f.get("path") for f in (root.get("folders") or []) if f.get("path")),
        reverse=True,
    )
    for folder_path in subfolders:
        try:
            listing = await dr.list_data_room(bp_id, folder_path)
        except Exception:
            continue
        for f in listing.get("files") or []:
            if f.get("name") == "BP_Excel_Model.py":
                return f.get("storage_path")
    return None


async def _save_artifact(
    dr,
    bp_id: str,
    folder_path: str,
    filename: str,
    content: bytes,
    created_by: str,
) -> Dict[str, Any]:
    """Upload a single artifact to the Data Room. Returns compact metadata."""
    meta = await dr.upload_file(
        bp_id=bp_id,
        filename=filename,
        binary_content=content,
        parent_path=folder_path,
        created_by=created_by,
        source="agent_generated",
        skip_summary=True,  # these files don't need auto-summaries; we save hand-written ones
    )
    return {
        "name": meta.get("name"),
        "path": meta.get("path"),
        "file_type": meta.get("file_type"),
        "file_size": meta.get("file_size"),
    }


async def run_investor_pack_job(job: ExportJob) -> None:
    """Execute the three-renderer pipeline. Runs in the background."""
    dr = get_data_room_service()
    folder_name = _timestamp_folder_name()
    folder_path = f"/Exports/{folder_name}"

    try:
        # ---- Setup: ensure /Exports and timestamped subfolder exist -------
        await _emit(job, "started", "Preparing export folder", 2)
        # Ensure /Exports exists
        try:
            await dr.create_folder(bp_id=job.bp_id, name="Exports", parent_path="/", created_by="agent:bp-agent")
        except Exception:
            pass  # "already exists" is fine
        await dr.create_folder(
            bp_id=job.bp_id, name=folder_name, parent_path="/Exports", created_by="agent:bp-agent"
        )
        job.folder_path = folder_path

        # ---- Load BP state ------------------------------------------------
        bp_state = await neo4j_agent.get_bp_structure(job.bp_id)
        if not bp_state:
            raise RuntimeError(f"BP {job.bp_id} not found")
        company_name = bp_state.get("company") or bp_state.get("title") or "Company"

        # ---- Step 1: Excel (sandbox iteration) ----------------------------
        await _emit(job, "excel_running", "Preparing Excel sandbox", 10)
        seed_from = await _find_last_approved_py(job.bp_id)
        if seed_from:
            await _emit(
                job, "excel_running",
                f"Iterating from previous sandbox ({Path(seed_from).name})", 12,
            )
        async def _excel_progress(step: str, pct: int) -> None:
            # Liveness during the minutes-long agent phase — without this the
            # UI sits at "Preparing Excel sandbox" and looks stuck.
            await _emit(job, "excel_running", step, pct)

        excel_result = await generate_excel_for_bp(
            bp_id=job.bp_id,
            bp_state=bp_state,
            seed_from_py_path=seed_from,
            progress_cb=_excel_progress,
        )
        if not excel_result.success or not excel_result.xlsx_path:
            # Still save whatever we have and proceed to Word/PDF — partial pack
            # is better than nothing.
            logger.warning(f"[export:{job.job_id}] Excel iteration did not produce xlsx: {excel_result.error}")

        if excel_result.xlsx_path and Path(excel_result.xlsx_path).exists():
            xlsx_bytes = Path(excel_result.xlsx_path).read_bytes()
            xlsx_meta = await _save_artifact(
                dr, job.bp_id, folder_path, "BP_Financial_Model.xlsx",
                xlsx_bytes, created_by="agent:bp-agent",
            )
            job.files.append(xlsx_meta)

        if excel_result.sandbox_py_path and Path(excel_result.sandbox_py_path).exists():
            py_bytes = Path(excel_result.sandbox_py_path).read_bytes()
            py_meta = await _save_artifact(
                dr, job.bp_id, folder_path, "BP_Excel_Model.py",
                py_bytes, created_by="agent:bp-agent",
            )
            job.files.append(py_meta)

        if excel_result.review_log_md:
            log_meta = await _save_artifact(
                dr, job.bp_id, folder_path, "_review_log.md",
                excel_result.review_log_md.encode("utf-8"),
                created_by="agent:bp-agent",
            )
            job.files.append(log_meta)

        await _emit(
            job,
            "excel_done",
            f"Excel: approved={excel_result.approved}, iterations={len(excel_result.review_rounds)}",
            45,
        )

        # ---- Step 2: Word -------------------------------------------------
        await _emit(job, "word_running", "Rendering Word document", 55)
        docx_bytes = render_bp_docx(bp_state)
        docx_meta = await _save_artifact(
            dr, job.bp_id, folder_path, "BP_Document.docx",
            docx_bytes, created_by="agent:bp-agent",
        )
        job.files.append(docx_meta)
        await _emit(job, "word_done", "Word document ready", 70)

        # ---- Step 3: PDF --------------------------------------------------
        await _emit(job, "pdf_running", "Converting to PDF", 80)
        try:
            pdf_bytes = docx_bytes_to_pdf(docx_bytes)
        except Exception as e:
            logger.warning(f"[export:{job.job_id}] docx→pdf failed: {e}; attempting html fallback")
            # Build HTML from the BP and try weasyprint
            try:
                from app.api.routes.export import _render_html
                html = _render_html(bp_state)
                pdf_bytes = html_to_pdf(html)
            except Exception as e2:
                raise RuntimeError(f"PDF failed via both paths: docx={e}; html={e2}")

        pdf_meta = await _save_artifact(
            dr, job.bp_id, folder_path, "BP_Document.pdf",
            pdf_bytes, created_by="agent:bp-agent",
        )
        job.files.append(pdf_meta)
        await _emit(job, "pdf_done", "PDF ready", 95)

        # ---- Mark BP as exported -----------------------------------------
        try:
            await neo4j_agent.set_last_export(
                bp_id=job.bp_id,
                folder_path=folder_path,
                exported_at=datetime.now(timezone.utc),
            )
        except AttributeError:
            # set_last_export not yet added — non-fatal
            logger.info(f"[export:{job.job_id}] neo4j_agent.set_last_export not available; skipping")

        job.finished_at = datetime.now(timezone.utc)
        await _emit(job, "complete", "Investor pack ready", 100)

    except Exception as e:
        logger.exception(f"[export:{job.job_id}] orchestrator crashed")
        job.error = f"{type(e).__name__}: {e}"
        job.finished_at = datetime.now(timezone.utc)
        await _emit(job, "failed", "Export failed", job.progress, error=job.error)


async def fail_stale_running_jobs() -> int:
    """Mark persisted jobs stuck in a non-terminal status as failed.

    Export jobs run as in-memory asyncio tasks; a backend restart (deploy,
    crash, dev auto-reload) kills them silently while their persisted row
    stays 'excel_running' forever — the UI then polls a job that can never
    finish. Called once on startup, when by definition no live job exists.
    Returns the number of jobs reconciled.
    """
    from app.agents.neo4j_agent import PLATFORM
    from app.core.neo4j_db import neo4j_conn

    try:
        rows = await neo4j_conn.execute_query(
            """
            MATCH (j:ExportJob {platform: $platform})
            WHERE NOT j.status IN ['complete', 'failed']
            SET j.status = 'failed',
                j.error = 'Backend restarted while the export was running — start a new export.',
                j.finished_at = $now
            RETURN count(j) AS n
            """,
            {"platform": PLATFORM, "now": datetime.now(timezone.utc).isoformat()},
        )
        n = rows[0]["n"] if rows else 0
        if n:
            logger.warning(f"[export] marked {n} stale running job(s) as failed after restart")
        return n
    except Exception as e:
        logger.warning(f"[export] stale-job reconciliation failed: {e}")
        return 0


def enqueue_investor_pack(bp_id: str, entrepreneur_id: Optional[str] = None) -> ExportJob:
    """Create a new job + fire off the background task. Returns the job.

    The caller (API endpoint) should return the job immediately — the work
    proceeds in the event loop.
    """
    job_id = str(uuid.uuid4())
    job = ExportJob(job_id=job_id, bp_id=bp_id, entrepreneur_id=entrepreneur_id)
    _JOBS[job_id] = job

    # Persist the 'pending' row BEFORE the job runs — serialized in one task
    # so it can never race (and clobber) a later write-through from _emit.
    async def _start() -> None:
        await _persist_job(job)
        await run_investor_pack_job(job)

    # Keep a strong reference: the loop only holds weak refs to tasks.
    task = asyncio.create_task(_start())
    _BG_TASKS.add(task)
    task.add_done_callback(_BG_TASKS.discard)
    logger.info(f"[export:{job_id}] enqueued for bp={bp_id}")
    return job


def renderer_health() -> Dict[str, Any]:
    """Diagnostic snapshot for the template-info / healthcheck endpoint."""
    svc = get_excel_sandbox_service()
    try:
        template_path = str(svc._canonical_template_path())
        template_ok = True
    except Exception as e:
        template_path = None
        template_ok = False
    return {
        "excel_template": {"ok": template_ok, "path": template_path},
        "pdf": pdf_renderer_health(),
    }
