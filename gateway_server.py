#!/usr/bin/env python3
"""Dual HTTPS REST + MCP Streamable HTTP gateway for topic-review-workbench and Agent Handoff Bus."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import time
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response

WORKBENCH_DIR = Path(__file__).resolve().parent
REVIEW_SCRIPT = WORKBENCH_DIR / "review_topics.py"
LEDGER_PATH = WORKBENCH_DIR / "reviews" / "REVIEW_LEDGER.md"
ARCHIVE_DIR = WORKBENCH_DIR / "reviews" / "archive"
HANDOFF_DIR = WORKBENCH_DIR / "handoff"
HANDOFF_DB = HANDOFF_DIR / "agent_bus.db"
ENV_FILE = WORKBENCH_DIR / ".gateway.env"

DEFAULT_MODEL = "gemini-4-neon-medium"
MAX_TOPICS_CHARS = 30000
MAX_NOTE_BODY_CHARS = 30000
MAX_JOBS_HISTORY = 50
MAX_PENDING_JOBS = 8
MODEL_RE = re.compile(r"^[a-zA-Z0-9._:-]{1,80}$")
AGENT_RE = re.compile(r"^[a-zA-Z0-9._-]{1,40}$")
VALID_PRIORITIES = {"low", "normal", "high", "urgent"}


def _load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


_FILE_ENV = _load_env_file(ENV_FILE)
HOST = os.environ.get("TOPIC_REVIEW_HOST") or _FILE_ENV.get("TOPIC_REVIEW_HOST") or "127.0.0.1"
PORT = int(os.environ.get("TOPIC_REVIEW_PORT") or _FILE_ENV.get("TOPIC_REVIEW_PORT") or "8005")
PREFIX = (os.environ.get("TOPIC_REVIEW_PREFIX") or _FILE_ENV.get("TOPIC_REVIEW_PREFIX") or "").strip("/")
if not PREFIX:
    raise RuntimeError("TOPIC_REVIEW_PREFIX must be configured in .gateway.env or environment.")

PUBLIC_ORIGIN = (
    os.environ.get("TOPIC_REVIEW_PUBLIC_ORIGIN")
    or _FILE_ENV.get("TOPIC_REVIEW_PUBLIC_ORIGIN")
    or ""
).rstrip("/")
BASE_PATH = f"/{PREFIX}"

_RUN_SEMAPHORE = asyncio.Semaphore(1)
_JOBS: OrderedDict[str, dict[str, Any]] = OrderedDict()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _public_base(request: Request) -> str:
    if PUBLIC_ORIGIN:
        return PUBLIC_ORIGIN + BASE_PATH
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or f"{HOST}:{PORT}"
    return f"{proto}://{host}{BASE_PATH}"


def _init_handoff_db() -> None:
    HANDOFF_DIR.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(HANDOFF_DB) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS handoff_notes (
                id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                from_agent TEXT NOT NULL,
                to_agent TEXT NOT NULL,
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                priority TEXT NOT NULL DEFAULT 'normal',
                tags TEXT NOT NULL DEFAULT '',
                reply_to TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'unread',
                acked_at TEXT,
                ack_by TEXT
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_handoff_to_status ON handoff_notes (to_agent, status, created_at)")
        conn.commit()


_init_handoff_db()


def _norm_agent(name: str, default: str = "") -> str:
    val = (name or default).strip().lower()
    if not val:
        raise ValueError("agent name must not be empty")
    if not AGENT_RE.match(val):
        raise ValueError("invalid agent name (use letters, digits, ., _, -)")
    return val


def _row_to_note(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "message_id": row["id"],
        "created_at": row["created_at"],
        "from_agent": row["from_agent"],
        "to_agent": row["to_agent"],
        "subject": row["subject"],
        "body": row["body"],
        "priority": row["priority"],
        "tags": row["tags"],
        "reply_to": row["reply_to"],
        "status": row["status"],
        "acked_at": row["acked_at"],
        "ack_by": row["ack_by"],
    }


def _create_handoff_note(
    to_agent: str,
    subject: str,
    body: str,
    from_agent: str = "antigravity",
    priority: str = "normal",
    tags: str = "",
    reply_to: str = "",
) -> dict[str, Any]:
    to_clean = _norm_agent(to_agent)
    from_clean = _norm_agent(from_agent, default="antigravity")
    subj_clean = (subject or "").strip()
    body_clean = (body or "").strip()
    if not subj_clean:
        raise ValueError("subject must not be empty")
    if len(subj_clean) > 200:
        raise ValueError("subject exceeds 200 characters")
    if not body_clean:
        raise ValueError("body must not be empty")
    if len(body_clean) > MAX_NOTE_BODY_CHARS:
        raise ValueError(f"body exceeds {MAX_NOTE_BODY_CHARS} characters")
    prio = (priority or "normal").strip().lower()
    if prio not in VALID_PRIORITIES:
        prio = "normal"
    tags_clean = (tags or "").strip()[:200]
    reply_clean = (reply_to or "").strip()[:40]

    msg_id = "msg_" + uuid.uuid4().hex[:12]
    created_at = _utc_now()
    with sqlite3.connect(HANDOFF_DB) as conn:
        conn.execute(
            """
            INSERT INTO handoff_notes
                (id, created_at, from_agent, to_agent, subject, body, priority, tags, reply_to, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'unread')
            """,
            (msg_id, created_at, from_clean, to_clean, subj_clean, body_clean, prio, tags_clean, reply_clean),
        )
        conn.commit()
    return {
        "message_id": msg_id,
        "created_at": created_at,
        "from_agent": from_clean,
        "to_agent": to_clean,
        "subject": subj_clean,
        "body": body_clean,
        "priority": prio,
        "tags": tags_clean,
        "reply_to": reply_clean,
        "status": "unread",
        "acked_at": None,
        "ack_by": None,
    }


def _query_handoff_notes(
    to_agent: str = "",
    from_agent: str = "",
    status: str = "unread",
    limit: int = 20,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if to_agent and to_agent.strip():
        target = _norm_agent(to_agent)
        if target != "all":
            clauses.append("(to_agent = ? OR to_agent = 'all')")
            params.append(target)
    if from_agent and from_agent.strip():
        clauses.append("from_agent = ?")
        params.append(_norm_agent(from_agent))
    st = (status or "unread").strip().lower()
    if st in ("unread", "acked"):
        clauses.append("status = ?")
        params.append(st)
    lim = max(1, min(100, int(limit)))
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    sql = f"SELECT * FROM handoff_notes {where_sql} ORDER BY created_at DESC LIMIT ?"
    params.append(lim)
    with sqlite3.connect(HANDOFF_DB) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_note(r) for r in rows]


def _get_handoff_note(message_id: str) -> dict[str, Any] | None:
    mid = (message_id or "").strip()
    if not mid:
        return None
    with sqlite3.connect(HANDOFF_DB) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM handoff_notes WHERE id = ?", (mid,)).fetchone()
    return _row_to_note(row) if row else None


def _ack_handoff_note(message_id: str, ack_by: str = "", reply: str = "") -> dict[str, Any]:
    note = _get_handoff_note(message_id)
    if not note:
        raise FileNotFoundError(f"handoff note not found: {message_id}")
    actor = _norm_agent(ack_by, default=note["to_agent"] or "agent")
    acked_at = _utc_now()
    with sqlite3.connect(HANDOFF_DB) as conn:
        conn.execute(
            "UPDATE handoff_notes SET status = 'acked', acked_at = ?, ack_by = ? WHERE id = ?",
            (acked_at, actor, note["message_id"]),
        )
        conn.commit()
    updated = _get_handoff_note(note["message_id"])
    reply_note = None
    if reply and reply.strip():
        reply_subj = f"Re: {note['subject']}"[:200]
        reply_note = _create_handoff_note(
            to_agent=note["from_agent"],
            from_agent=actor,
            subject=reply_subj,
            body=reply.strip(),
            priority=note["priority"],
            tags=note["tags"],
            reply_to=note["message_id"],
        )
    return {"acked": updated, "reply_note": reply_note}


def _handoff_counts() -> dict[str, int]:
    with sqlite3.connect(HANDOFF_DB) as conn:
        total = int(conn.execute("SELECT COUNT(*) FROM handoff_notes").fetchone()[0])
        unread = int(conn.execute("SELECT COUNT(*) FROM handoff_notes WHERE status = 'unread'").fetchone()[0])
    return {"total": total, "unread": unread}


def _validate_inputs(topics: str, model: str, timeout_seconds: int) -> tuple[str, str, int]:
    cleaned = (topics or "").strip()
    if not cleaned:
        raise ValueError("topics must not be empty")
    if len(cleaned) > MAX_TOPICS_CHARS:
        raise ValueError(f"topics exceeds maximum length of {MAX_TOPICS_CHARS} characters")
    model_val = (model or DEFAULT_MODEL).strip()
    if not MODEL_RE.match(model_val):
        raise ValueError("invalid model identifier")
    timeout_val = max(30, min(600, int(timeout_seconds)))
    return cleaned, model_val, timeout_val


async def _execute_review(
    topics: str,
    model: str = DEFAULT_MODEL,
    dry_run: bool = False,
    timeout_seconds: int = 300,
) -> dict[str, Any]:
    cleaned, model_val, timeout_val = _validate_inputs(topics, model, timeout_seconds)
    cmd = [
        "/usr/bin/python3",
        str(REVIEW_SCRIPT),
        "--model",
        model_val,
        "--format",
        "text",
        "--timeout",
        f"{timeout_val}s",
    ]
    if dry_run:
        cmd.append("--dry-run")

    started = time.monotonic()
    async with _RUN_SEMAPHORE:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(WORKBENCH_DIR),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(cleaned.encode("utf-8")),
                timeout=timeout_val + 30,
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            return {
                "ok": False,
                "exit_code": 124,
                "duration_seconds": round(time.monotonic() - started, 2),
                "model": model_val,
                "dry_run": dry_run,
                "report": "",
                "stderr": f"review process timed out after {timeout_val + 30}s",
            }

    duration = round(time.monotonic() - started, 2)
    stdout_text = stdout_b.decode("utf-8", errors="replace").strip()
    stderr_text = stderr_b.decode("utf-8", errors="replace").strip()
    return {
        "ok": proc.returncode == 0 and bool(stdout_text),
        "exit_code": int(proc.returncode or 0),
        "duration_seconds": duration,
        "model": model_val,
        "dry_run": dry_run,
        "report": stdout_text,
        "stderr": stderr_text[-4000:] if stderr_text else "",
    }


def _prune_jobs() -> None:
    while len(_JOBS) > MAX_JOBS_HISTORY:
        _JOBS.popitem(last=False)


def _pending_job_count() -> int:
    return sum(1 for j in _JOBS.values() if j["status"] in ("queued", "running"))


async def _run_job(job_id: str, topics: str, model: str, dry_run: bool, timeout_seconds: int) -> None:
    job = _JOBS[job_id]
    job["status"] = "running"
    job["started_at"] = _utc_now()
    try:
        res = await _execute_review(
            topics=topics,
            model=model,
            dry_run=dry_run,
            timeout_seconds=timeout_seconds,
        )
        job["finished_at"] = _utc_now()
        job["exit_code"] = res["exit_code"]
        job["duration_seconds"] = res["duration_seconds"]
        job["report"] = res["report"]
        job["stderr"] = res["stderr"]
        job["status"] = "completed" if res["ok"] else "failed"
    except Exception as exc:
        job["finished_at"] = _utc_now()
        job["status"] = "failed"
        job["stderr"] = repr(exc)


def _enqueue_job(topics: str, model: str, dry_run: bool, timeout_seconds: int) -> dict[str, Any]:
    cleaned, model_val, timeout_val = _validate_inputs(topics, model, timeout_seconds)
    if _pending_job_count() >= MAX_PENDING_JOBS:
        raise RuntimeError("too many pending review jobs; please wait and retry")
    job_id = uuid.uuid4().hex[:12]
    record: dict[str, Any] = {
        "job_id": job_id,
        "status": "queued",
        "created_at": _utc_now(),
        "started_at": None,
        "finished_at": None,
        "model": model_val,
        "dry_run": bool(dry_run),
        "timeout_seconds": timeout_val,
        "topics_preview": cleaned[:160],
        "exit_code": None,
        "duration_seconds": None,
        "report": "",
        "stderr": "",
    }
    _JOBS[job_id] = record
    _prune_jobs()
    asyncio.create_task(_run_job(job_id, cleaned, model_val, bool(dry_run), timeout_val))
    return record


def _read_ledger_text(max_lines: int = 200) -> str:
    if not LEDGER_PATH.exists():
        return ""
    lines = LEDGER_PATH.read_text(encoding="utf-8", errors="replace").splitlines()
    limit = max(1, min(2000, int(max_lines)))
    if len(lines) <= limit:
        return "\n".join(lines)
    return "\n".join(lines[-limit:])


def _list_archives_files() -> list[str]:
    if not ARCHIVE_DIR.exists():
        return []
    return sorted(p.name for p in ARCHIVE_DIR.iterdir() if p.is_file() and p.suffix == ".md")


def _read_archive_file(filename: str) -> str:
    name = (filename or "").strip()
    if not name or "/" in name or "\\" in name or ".." in name or not name.endswith(".md"):
        raise ValueError("invalid archive filename")
    target = (ARCHIVE_DIR / name).resolve()
    if target.parent != ARCHIVE_DIR.resolve() or not target.is_file():
        raise FileNotFoundError(f"archive not found: {name}")
    return target.read_text(encoding="utf-8", errors="replace")


mcp = MCPServer(
    name="topic-review-bus",
    title="Topic Review Workbench & Agent Handoff Bus",
    instructions=(
        "Cloud topic reviewer and bidirectional Agent Handoff Bus. "
        "Use review_topics or start_review_job + get_review_job for topic reviews, "
        "read_review_ledger for dedup history, and post_handoff_note / read_handoff_notes / ack_handoff_note "
        "to exchange structured handoff messages between Antigravity, Codex, Claude, and Hermes without manual copy-paste."
    ),
)


@mcp.tool()
async def review_topics(
    topics: str,
    model: str = DEFAULT_MODEL,
    dry_run: bool = False,
    timeout_seconds: int = 300,
) -> str:
    """Run headless topic review via <WORKBENCH_DIR>/review_topics.py and return the Markdown report."""
    res = await _execute_review(
        topics=topics,
        model=model,
        dry_run=dry_run,
        timeout_seconds=timeout_seconds,
    )
    if res["ok"]:
        return res["report"]
    err = res["stderr"] or f"exit_code={res['exit_code']}"
    return f"Review failed (exit_code={res['exit_code']}): {err}\n\n{res['report']}".strip()


@mcp.tool()
async def start_review_job(
    topics: str,
    model: str = DEFAULT_MODEL,
    dry_run: bool = False,
    timeout_seconds: int = 300,
) -> str:
    """Start an asynchronous topic review job and return JSON with job_id for polling."""
    rec = _enqueue_job(topics=topics, model=model, dry_run=dry_run, timeout_seconds=timeout_seconds)
    return json.dumps(
        {
            "ok": True,
            "job_id": rec["job_id"],
            "status": rec["status"],
            "model": rec["model"],
            "dry_run": rec["dry_run"],
            "created_at": rec["created_at"],
        },
        ensure_ascii=False,
    )


@mcp.tool()
async def get_review_job(job_id: str) -> str:
    """Get status and Markdown report of an asynchronous topic review job by job_id."""
    rec = _JOBS.get((job_id or "").strip())
    if not rec:
        return json.dumps({"ok": False, "error": "job not found"}, ensure_ascii=False)
    return json.dumps({"ok": True, **rec}, ensure_ascii=False)


@mcp.tool()
async def read_review_ledger(max_lines: int = 200) -> str:
    """Read recent lines of reviews/REVIEW_LEDGER.md for deduplication and audit history."""
    return _read_ledger_text(max_lines=max_lines)


@mcp.tool()
async def list_review_archives() -> str:
    """List saved S-grade review archive Markdown filenames."""
    return json.dumps({"archives": _list_archives_files()}, ensure_ascii=False)


@mcp.tool()
async def read_review_archive(filename: str) -> str:
    """Read a specific archived review Markdown file from reviews/archive/."""
    return _read_archive_file(filename)


@mcp.tool()
async def post_handoff_note(
    to_agent: str,
    subject: str,
    body: str,
    from_agent: str = "antigravity",
    priority: str = "normal",
    tags: str = "",
    reply_to: str = "",
) -> str:
    """Post a persistent handoff message to another agent (e.g. codex, claude, antigravity, hermes, or all)."""
    note = _create_handoff_note(
        to_agent=to_agent,
        subject=subject,
        body=body,
        from_agent=from_agent,
        priority=priority,
        tags=tags,
        reply_to=reply_to,
    )
    return json.dumps({"ok": True, "note": note}, ensure_ascii=False)


@mcp.tool()
async def read_handoff_notes(
    to_agent: str = "",
    from_agent: str = "",
    status: str = "unread",
    limit: int = 20,
) -> str:
    """Read handoff messages from the shared Agent Bus. Filter by to_agent, from_agent, and status (unread/acked/all)."""
    notes = _query_handoff_notes(
        to_agent=to_agent,
        from_agent=from_agent,
        status=status,
        limit=limit,
    )
    return json.dumps({"ok": True, "count": len(notes), "notes": notes}, ensure_ascii=False)


@mcp.tool()
async def ack_handoff_note(
    message_id: str,
    ack_by: str = "",
    reply: str = "",
) -> str:
    """Mark a handoff message as acked (read/completed) and optionally send a threaded reply back to from_agent."""
    res = _ack_handoff_note(message_id=message_id, ack_by=ack_by, reply=reply)
    return json.dumps({"ok": True, **res}, ensure_ascii=False)


async def handle_index(request: Request) -> Response:
    base = _public_base(request)
    return JSONResponse(
        {
            "ok": True,
            "service": "topic-review-bus",
            "workbench_dir": str(WORKBENCH_DIR),
            "endpoints": {
                "mcp_streamable_http": f"{base}/mcp",
                "health": f"{base}/health",
                "review_post": f"{base}/review",
                "jobs_list": f"{base}/jobs",
                "job_detail": f"{base}/jobs/{{job_id}}",
                "ledger_get": f"{base}/ledger",
                "archives_list": f"{base}/archives",
                "archive_detail": f"{base}/archives/{{filename}}",
                "handoff_list_get": f"{base}/handoff",
                "handoff_post": f"{base}/handoff",
                "handoff_detail_get": f"{base}/handoff/{{message_id}}",
                "handoff_ack_post": f"{base}/handoff/{{message_id}}/ack",
            },
            "post_review_schema": {
                "topics": "string (required; or send raw text/plain body)",
                "model": DEFAULT_MODEL,
                "dry_run": False,
                "async": False,
                "timeout_seconds": 300,
            },
            "post_handoff_schema": {
                "to_agent": "codex | remote agent | antigravity | hermes | all",
                "from_agent": "antigravity",
                "subject": "string (required)",
                "body": "string (required)",
                "priority": "low | normal | high | urgent",
                "tags": "optional comma-separated tags",
                "reply_to": "optional message_id",
            },
        }
    )


async def handle_health(request: Request) -> Response:
    return JSONResponse(
        {
            "ok": True,
            "service": "topic-review-bus",
            "script_exists": REVIEW_SCRIPT.is_file(),
            "ledger_exists": LEDGER_PATH.is_file(),
            "pending_jobs": _pending_job_count(),
            "total_jobs_cached": len(_JOBS),
            "handoff": _handoff_counts(),
            "default_model": DEFAULT_MODEL,
            "timestamp_utc": _utc_now(),
        }
    )


async def handle_review(request: Request) -> Response:
    content_type = (request.headers.get("content-type") or "").lower()
    raw_body = await request.body()
    payload: dict[str, Any]
    if "application/json" in content_type:
        try:
            parsed = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            return JSONResponse({"ok": False, "error": f"invalid JSON: {exc}"}, status_code=400)
        if not isinstance(parsed, dict):
            return JSONResponse({"ok": False, "error": "JSON body must be an object"}, status_code=400)
        payload = parsed
    else:
        payload = {"topics": raw_body.decode("utf-8", errors="replace")}

    topics = str(payload.get("topics") or payload.get("text") or "").strip()
    model = str(payload.get("model") or DEFAULT_MODEL)
    dry_run = bool(payload.get("dry_run", False))
    timeout_seconds = int(payload.get("timeout_seconds", 300))
    is_async = bool(payload.get("async", False)) or request.query_params.get("async") in ("1", "true", "yes")

    try:
        if is_async:
            rec = _enqueue_job(topics=topics, model=model, dry_run=dry_run, timeout_seconds=timeout_seconds)
            base = _public_base(request)
            return JSONResponse(
                {
                    "ok": True,
                    "job_id": rec["job_id"],
                    "status": rec["status"],
                    "poll_url": f"{base}/jobs/{rec['job_id']}",
                    "created_at": rec["created_at"],
                },
                status_code=202,
            )
        res = await _execute_review(
            topics=topics,
            model=model,
            dry_run=dry_run,
            timeout_seconds=timeout_seconds,
        )
        return JSONResponse(res, status_code=200 if res["ok"] else 502)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    except RuntimeError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=429)


async def handle_jobs_list(request: Request) -> Response:
    items = [
        {k: v for k, v in rec.items() if k not in ("report", "stderr")}
        for rec in reversed(_JOBS.values())
    ]
    return JSONResponse({"ok": True, "jobs": items})


async def handle_job_detail(request: Request) -> Response:
    job_id = request.path_params.get("job_id", "").strip()
    rec = _JOBS.get(job_id)
    if not rec:
        return JSONResponse({"ok": False, "error": "job not found"}, status_code=404)
    return JSONResponse({"ok": True, **rec})


async def handle_ledger(request: Request) -> Response:
    max_lines = int(request.query_params.get("max_lines", "200"))
    text = _read_ledger_text(max_lines=max_lines)
    if request.query_params.get("raw") in ("1", "true", "yes"):
        return PlainTextResponse(text, media_type="text/markdown; charset=utf-8")
    return JSONResponse({"ok": True, "path": str(LEDGER_PATH), "content": text})


async def handle_archives_list(request: Request) -> Response:
    return JSONResponse({"ok": True, "archives": _list_archives_files()})


async def handle_archive_detail(request: Request) -> Response:
    filename = request.path_params.get("filename", "")
    try:
        content = _read_archive_file(filename)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    except FileNotFoundError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=404)
    if request.query_params.get("raw") in ("1", "true", "yes"):
        return PlainTextResponse(content, media_type="text/markdown; charset=utf-8")
    return JSONResponse({"ok": True, "filename": filename, "content": content})


async def handle_handoff_list(request: Request) -> Response:
    to_agent = request.query_params.get("to_agent", "")
    from_agent = request.query_params.get("from_agent", "")
    status = request.query_params.get("status", "unread")
    limit = int(request.query_params.get("limit", "20"))
    try:
        notes = _query_handoff_notes(to_agent=to_agent, from_agent=from_agent, status=status, limit=limit)
        return JSONResponse({"ok": True, "count": len(notes), "notes": notes})
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


async def handle_handoff_create(request: Request) -> Response:
    try:
        payload = json.loads((await request.body()).decode("utf-8"))
    except Exception as exc:
        return JSONResponse({"ok": False, "error": f"invalid JSON: {exc}"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"ok": False, "error": "JSON body must be an object"}, status_code=400)
    try:
        note = _create_handoff_note(
            to_agent=str(payload.get("to_agent") or ""),
            subject=str(payload.get("subject") or ""),
            body=str(payload.get("body") or ""),
            from_agent=str(payload.get("from_agent") or "antigravity"),
            priority=str(payload.get("priority") or "normal"),
            tags=str(payload.get("tags") or ""),
            reply_to=str(payload.get("reply_to") or ""),
        )
        return JSONResponse({"ok": True, "note": note}, status_code=201)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


async def handle_handoff_detail(request: Request) -> Response:
    mid = request.path_params.get("message_id", "")
    note = _get_handoff_note(mid)
    if not note:
        return JSONResponse({"ok": False, "error": "handoff note not found"}, status_code=404)
    return JSONResponse({"ok": True, "note": note})


async def handle_handoff_ack(request: Request) -> Response:
    mid = request.path_params.get("message_id", "")
    raw = await request.body()
    payload: dict[str, Any] = {}
    if raw.strip():
        try:
            parsed = json.loads(raw.decode("utf-8"))
            if isinstance(parsed, dict):
                payload = parsed
        except Exception as exc:
            return JSONResponse({"ok": False, "error": f"invalid JSON: {exc}"}, status_code=400)
    try:
        res = _ack_handoff_note(
            message_id=mid,
            ack_by=str(payload.get("ack_by") or ""),
            reply=str(payload.get("reply") or ""),
        )
        return JSONResponse({"ok": True, **res})
    except FileNotFoundError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=404)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


def create_app():
    app = mcp.streamable_http_app(
        streamable_http_path=f"{BASE_PATH}/mcp",
        json_response=True,
        stateless_http=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        host=HOST,
    )
    app.add_route(BASE_PATH, handle_index, methods=["GET"])
    app.add_route(f"{BASE_PATH}/", handle_index, methods=["GET"])
    app.add_route(f"{BASE_PATH}/health", handle_health, methods=["GET"])
    app.add_route(f"{BASE_PATH}/review", handle_review, methods=["POST"])
    app.add_route(f"{BASE_PATH}/jobs", handle_jobs_list, methods=["GET"])
    app.add_route(f"{BASE_PATH}/jobs/{{job_id}}", handle_job_detail, methods=["GET"])
    app.add_route(f"{BASE_PATH}/ledger", handle_ledger, methods=["GET"])
    app.add_route(f"{BASE_PATH}/archives", handle_archives_list, methods=["GET"])
    app.add_route(f"{BASE_PATH}/archives/{{filename}}", handle_archive_detail, methods=["GET"])
    app.add_route(f"{BASE_PATH}/handoff", handle_handoff_list, methods=["GET"])
    app.add_route(f"{BASE_PATH}/handoff", handle_handoff_create, methods=["POST"])
    app.add_route(f"{BASE_PATH}/handoff/{{message_id}}", handle_handoff_detail, methods=["GET"])
    app.add_route(f"{BASE_PATH}/handoff/{{message_id}}/ack", handle_handoff_ack, methods=["POST"])
    return app


app = create_app()


if __name__ == "__main__":
    uvicorn.run(app, host=HOST, port=PORT, log_level="info", proxy_headers=True, forwarded_allow_ips="*")
