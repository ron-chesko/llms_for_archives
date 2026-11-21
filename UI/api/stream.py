"""
SSE stream — replaces the /api/run_progress and /batch/status polling endpoints.

Each browser session gets a per-sid queue. Backend code calls push_event()
to send events; the SSE generator in the open EventSource connection picks
them up and forwards them to the browser.

Event types (per-session stream):
  progress   — {step, current, total, detail, percent, running}
  step_done  — {step, status}
  step_stale — {steps: [list of step ids now stale]}

Event types (per-job batch stream):
  batch_step — {interview, step, status, error}
  batch_done — {job_id, completed, total}
"""

import json
import queue
import threading
from flask import Blueprint, Response, stream_with_context

stream_bp = Blueprint("stream", __name__)

_queues: dict[str, queue.Queue] = {}
_queues_lock = threading.Lock()

_batch_queues: dict[str, queue.Queue] = {}
_batch_queues_lock = threading.Lock()


def _get_queue(sid: str) -> queue.Queue:
    with _queues_lock:
        if sid not in _queues:
            _queues[sid] = queue.Queue(maxsize=200)
        return _queues[sid]


def push_event(sid: str, event_type: str, data: dict) -> None:
    """Push an SSE event into sid's queue. Safe to call from any thread."""
    q = _get_queue(sid)
    msg = {"event": event_type, "data": data}
    try:
        q.put_nowait(msg)
    except queue.Full:
        # Drop oldest, then insert — keeps the queue moving under load
        try:
            q.get_nowait()
        except queue.Empty:
            pass
        try:
            q.put_nowait(msg)
        except queue.Full:
            pass


def progress_callback(sid: str):
    """Return a callable suitable for ProcessorContext.progress_callback."""
    def _cb(payload: dict) -> None:
        total = int(payload.get("total") or 0)
        current = int(payload.get("current") or 0)
        pct = round((current / total) * 100) if total > 0 else None
        push_event(sid, "progress", {
            **payload,
            "running": True,
            "percent": max(0, min(100, pct)) if pct is not None else None,
        })
    return _cb


def _get_batch_queue(job_id: str) -> queue.Queue:
    with _batch_queues_lock:
        if job_id not in _batch_queues:
            _batch_queues[job_id] = queue.Queue(maxsize=500)
        return _batch_queues[job_id]


def push_batch_event(job_id: str, event_type: str, data: dict) -> None:
    """Push a batch SSE event. Safe to call from any thread."""
    q = _get_batch_queue(job_id)
    msg = {"event": event_type, "data": data}
    try:
        q.put_nowait(msg)
    except queue.Full:
        try:
            q.get_nowait()
        except queue.Empty:
            pass
        try:
            q.put_nowait(msg)
        except queue.Full:
            pass


@stream_bp.route("/api/stream/batch/<job_id>")
def sse_batch_stream(job_id: str):
    def generate():
        q = _get_batch_queue(job_id)
        while True:
            try:
                item = q.get(timeout=25)
                if item is None:
                    yield "event: close\ndata: {}\n\n"
                    return
                yield f"event: {item['event']}\ndata: {json.dumps(item['data'])}\n\n"
            except queue.Empty:
                yield ": heartbeat\n\n"

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@stream_bp.route("/api/stream/<sid>")
def sse_stream(sid: str):
    def generate():
        q = _get_queue(sid)
        while True:
            try:
                item = q.get(timeout=25)
                if item is None:
                    yield "event: close\ndata: {}\n\n"
                    return
                yield f"event: {item['event']}\ndata: {json.dumps(item['data'])}\n\n"
            except queue.Empty:
                # Heartbeat — keeps the connection alive through proxies
                yield ": heartbeat\n\n"

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
