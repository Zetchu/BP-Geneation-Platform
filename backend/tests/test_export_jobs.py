"""
Tests for durable Investor Pack export jobs (`bp_export_service`).

Neo4j is mocked — these verify the persistence round-trip keeps `as_dict()`
byte-identical (the REST/WS contract) and the read-through overlay semantics.
Run from the backend dir:  ``python -m pytest tests/test_export_jobs.py``
"""

import asyncio
import json
from datetime import datetime, timezone

import pytest

from app.services import bp_export_service as svc
from app.services.bp_export_service import ExportJob, _job_from_row


def _run(coro):
    return asyncio.run(coro)


def _sample_job(**over) -> ExportJob:
    base = dict(
        job_id="job-1",
        bp_id="bp-1",
        entrepreneur_id="ent-1",
        status="complete",
        step="Done",
        progress=100,
        folder_path="/Exports/2026-07-06_10-00",
        files=[{"name": "BP.xlsx", "path": "/Exports/BP.xlsx", "file_type": "xlsx", "file_size": 1234}],
        error=None,
        started_at=datetime(2026, 7, 6, 10, 0, tzinfo=timezone.utc),
        finished_at=datetime(2026, 7, 6, 10, 5, tzinfo=timezone.utc),
    )
    base.update(over)
    return ExportJob(**base)


def _row_for(job: ExportJob) -> dict:
    """Simulate the (:ExportJob) node properties `_persist_job` writes."""
    return {
        "id": job.job_id,
        "business_plan_id": job.bp_id,
        "entrepreneur_id": job.entrepreneur_id,
        "status": job.status,
        "step": job.step,
        "progress": job.progress,
        "folder_path": job.folder_path,
        "files_json": json.dumps(job.files or []),
        "error": job.error,
        "started_at": job.started_at.isoformat(),
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


def test_round_trip_as_dict_is_byte_identical():
    """A rehydrated job must serialize exactly like the live one — the
    frontend ExportJob interface depends on these keys/formats."""
    job = _sample_job()
    rebuilt = _job_from_row(_row_for(job))
    assert rebuilt.as_dict() == job.as_dict()


def test_round_trip_running_job_without_finish():
    job = _sample_job(status="excel_running", progress=30, finished_at=None, files=[])
    rebuilt = _job_from_row(_row_for(job))
    assert rebuilt.as_dict() == job.as_dict()


@pytest.fixture
def patch_query(monkeypatch):
    """Install a fake neo4j_conn.execute_query returning canned rows."""

    calls = {}

    def _install(rows):
        async def fake(query, params=None, database=None):
            calls["query"] = query
            calls["params"] = params
            return rows

        from app.core import neo4j_db

        monkeypatch.setattr(neo4j_db.neo4j_conn, "execute_query", fake)
        return calls

    return _install


def test_get_job_prefers_in_memory(patch_query, monkeypatch):
    """The live object may be one _emit ahead of the persisted row — it wins."""
    live = _sample_job(status="pdf_running", progress=80)
    monkeypatch.setitem(svc._JOBS, live.job_id, live)
    patch_query([{"j": _row_for(_sample_job(status="word_done", progress=60))}])
    got = _run(svc.get_job(live.job_id))
    assert got is live


def test_get_job_falls_back_to_neo4j(patch_query, monkeypatch):
    monkeypatch.setattr(svc, "_JOBS", {})
    persisted = _sample_job(job_id="job-old", status="failed", error="Server restarted during export")
    patch_query([{"j": _row_for(persisted)}])
    got = _run(svc.get_job("job-old"))
    assert got is not None
    assert got.status == "failed"
    assert got.as_dict() == persisted.as_dict()


def test_list_jobs_overlay_in_memory_wins(patch_query, monkeypatch):
    stale = _sample_job(job_id="job-2", status="excel_running", progress=20)
    live = _sample_job(job_id="job-2", status="complete", progress=100)
    monkeypatch.setattr(svc, "_JOBS", {live.job_id: live})
    patch_query([{"j": _row_for(stale)}])
    jobs = _run(svc.list_jobs_for_bp("bp-1"))
    assert len(jobs) == 1
    assert jobs[0].status == "complete"
