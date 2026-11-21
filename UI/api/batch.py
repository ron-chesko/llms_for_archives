"""
Batch API — Phase 3 full implementation.

Endpoints:
  POST /api/batch/estimate                               — pre-run cost/time estimate
  POST /api/batch/start                                  — upload SRTs + start batch job
  GET  /api/batch/jobs                                   — list all jobs for session
  GET  /api/batch/<job_id>/status                        — job status + interview×step matrix
  POST /api/batch/<job_id>/interviews/<name>/steps/<step>/retry — retry a single cell
  DELETE /api/batch/<job_id>                             — cancel / delete a job
"""

import io
import json
import os
import shutil
import tempfile
import threading
import zipfile
from flask import Blueprint, jsonify, request

batch_bp = Blueprint("batch", __name__)

# In-process map of job_id → temp SRT directory (for retry lookups)
_JOB_SRT_DIRS: dict[str, str] = {}
_JOB_SRT_DIRS_LOCK = threading.Lock()

# Steps tracked in the per-interview status matrix
_TRACKED_STEPS = [
    "labeling", "toc", "chapterization", "summarization",
    "questions", "tuning", "engagement", "clips",
]

# Map progress_fn step name strings → tracked batch step names
_STEP_NAME_MAP: dict[str, str] = {
    "Labeling": "labeling",
    "Building TOC": "toc",
    "Chapterization": "chapterization",
    "Main summary": "summarization",
    "Chapter summaries": "summarization",
    "Question detection": "questions",
    "Tuning main summary": "tuning",
    "Scoring chapters": "tuning",
    "Engagement scoring": "engagement",
    "Clip extraction": "clips",
}

# Estimated output tokens per step (for /estimate endpoint)
_OUTPUT_TOKEN_ESTIMATES: dict[str, int] = {
    "labeling": 200,
    "toc": 400,
    "chapterization": 300,
    "summarization": 800,
    "questions": 600,
    "tuning": 1200,
    "engagement": 800,
    "clips": 1500,
}

# Approximate minutes per enabled step per interview
_MINUTES_ESTIMATES: dict[str, float] = {
    "labeling": 2.0,
    "toc": 0.5,
    "chapterization": 1.0,
    "summarization": 1.5,
    "questions": 2.0,
    "tuning": 3.0,
    "engagement": 1.0,
    "clips": 1.5,
}

# gpt-4o-mini rates (default estimate)
_RATE_IN = 0.15 / 1_000_000
_RATE_OUT = 0.60 / 1_000_000


# ── Late-import helpers (avoid circular imports) ───────────────────────

def _app():
    import app as _a
    return _a


def _sid() -> str:
    return _app()._get_session_id()


def _capture_params() -> dict:
    return _app()._capture_batch_params()


# ── Endpoints ──────────────────────────────────────────────────────────

@batch_bp.route("/api/batch/estimate", methods=["POST"])
def api_batch_estimate():
    body = request.get_json(silent=True) or {}
    interview_count = max(1, int(body.get("interview_count", 1)))
    steps_enabled_override = body.get("steps_enabled", {})
    preset_id = body.get("preset_id")

    try:
        if preset_id:
            from db import get_preset
            row = get_preset(int(preset_id))
            params = json.loads(row["settings_json"]) if row else {}
        else:
            params = _capture_params()
    except Exception:
        params = {}

    base_enabled = params.get("steps_enabled", {})
    per_step = []
    total_cost = 0.0
    total_minutes = 0.0

    for step in _TRACKED_STEPS:
        enabled = bool(steps_enabled_override.get(step, base_enabled.get(step, True)))

        sys_chars = len(params.get(f"{step}_sys_prompt", "") or "")
        user_chars = len(params.get(f"{step}_user_prompt", "") or "")
        input_tokens = max(500, (sys_chars + user_chars) // 4)
        output_tokens = _OUTPUT_TOKEN_ESTIMATES.get(step, 500)

        step_cost = (input_tokens * _RATE_IN + output_tokens * _RATE_OUT) * interview_count
        step_minutes = _MINUTES_ESTIMATES.get(step, 1.0) * interview_count

        if enabled:
            total_cost += step_cost
            total_minutes += step_minutes

        per_step.append({
            "step": step,
            "enabled": enabled,
            "est_cost_usd": round(step_cost, 5) if enabled else 0.0,
            "est_minutes": round(step_minutes, 1) if enabled else 0.0,
        })

    return jsonify({
        "estimated_cost_usd": round(total_cost, 4),
        "estimated_minutes": round(total_minutes, 1),
        "interview_count": interview_count,
        "note": "Approximate — based on prompt length (chars÷4). Actual cost scales with transcript length.",
        "per_step": per_step,
    })


@batch_bp.route("/api/batch/start", methods=["POST"])
def api_batch_start():
    sid = _sid()
    files = request.files.getlist("srt_files")
    if not files:
        return jsonify({"error": "No transcript files provided"}), 400

    try:
        params = _capture_params()
    except Exception as exc:
        return jsonify({"error": f"Could not read session params: {exc}"}), 400

    # Choices made on the Run page override the session's settings for this batch.
    form = request.form
    if (form.get("profile_slug") or "").strip():
        params["profile_slug"] = form["profile_slug"].strip()
    if (form.get("steps_enabled") or "").strip():
        try:
            chosen = json.loads(form["steps_enabled"])
            params["steps_enabled"] = {**params.get("steps_enabled", {}),
                                       **{k: bool(v) for k, v in chosen.items()}}
        except (ValueError, AttributeError):
            return jsonify({"error": "steps_enabled must be a JSON object"}), 400
    from processor.shared import resolve_model_choice, key_model_mismatch
    api_key = (form.get("api_key") or "").strip() or params.get("api_key") or ""
    if not api_key:
        return jsonify({"error": "Enter your API key before starting a batch."}), 400
    try:
        llm_model = resolve_model_choice((form.get("llm_model") or "").strip() or params.get("llm_model"), api_key)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    mismatch = key_model_mismatch(api_key, llm_model)
    if mismatch:
        return jsonify({"error": mismatch}), 400
    params["api_key"], params["llm_model"] = api_key, llm_model
    # Kept in the session (memory only, never the database) so Retry buttons can reuse it.
    _app().state["api_key"] = api_key

    # Batches need an approved collection profile; drafts are for single-interview tests.
    from db import get_profile_record
    record = get_profile_record(params.get("profile_slug") or "")
    if not record:
        return jsonify({"error": f"Unknown collection '{params.get('profile_slug')}'."}), 400
    if record and record["status"] != "approved":
        return jsonify({
            "error": f'The collection "{record["name"]}" is still a draft. '
                     "Review and approve it on the Collections page before running a batch.",
        }), 400

    preset_id = (request.form.get("preset_id") or "").strip() or None

    tmp_dir = tempfile.mkdtemp(prefix="ccr_batch_")
    srt_files: list[tuple[str, str]] = []
    interview_names: list[str] = []

    from importers.pdf_transcript import import_pdf, PdfImportError

    for f in files:
        # Keep the uploaded name (interview names come from it); drop any folder part.
        fname = os.path.basename((f.filename or "").replace("\\", "/")) or "interview.srt"
        name, ext = os.path.splitext(fname)
        ext = ext.lower()
        if ext not in (".srt", ".pdf"):
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return jsonify({"error": f"{fname} is not an .srt or .pdf transcript."}), 400
        if name in interview_names:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return jsonify({"error": f"Two files are named {name}. Rename one and try again."}), 400
        dest = os.path.join(tmp_dir, fname)
        f.save(dest)
        if ext == ".pdf":
            # Converted to <name>.srt plus <name>.import.json (estimated timing) in the job folder.
            try:
                dest, _report = import_pdf(dest, tmp_dir)
            except PdfImportError as exc:
                shutil.rmtree(tmp_dir, ignore_errors=True)
                return jsonify({"error": str(exc)}), 422
        srt_files.append((name, dest))
        interview_names.append(name)

    from db import create_batch_job
    job_id = create_batch_job(sid, params, interview_names, preset_id=preset_id)

    with _JOB_SRT_DIRS_LOCK:
        _JOB_SRT_DIRS[job_id] = tmp_dir

    threading.Thread(
        target=_batch_worker,
        args=(job_id, sid, srt_files, params, preset_id),
        daemon=True,
    ).start()

    return jsonify({"job_id": job_id, "interview_count": len(srt_files)})


@batch_bp.route("/api/batch/jobs", methods=["GET"])
def api_batch_list():
    from db import list_batch_jobs
    rows = list_batch_jobs(_sid())
    return jsonify([dict(r) for r in rows])


@batch_bp.route("/api/batch/<job_id>/status", methods=["GET"])
def api_batch_job_status(job_id: str):
    from db import get_batch_job, get_batch_matrix
    job = get_batch_job(job_id)
    if not job:
        return jsonify({"error": "Job not found"}), 404
    return jsonify({
        "job": dict(job),
        "matrix": get_batch_matrix(job_id),
    })


@batch_bp.route(
    "/api/batch/<job_id>/interviews/<interview_name>/steps/<step_name>/retry",
    methods=["POST"],
)
def api_batch_retry_step(job_id: str, interview_name: str, step_name: str):
    from db import get_batch_job, update_batch_interview

    job = get_batch_job(job_id)
    if not job:
        return jsonify({"error": "Job not found"}), 404

    params = json.loads(job["preset_snapshot_json"])
    # Saved snapshots never hold the API key; use the one entered in this session.
    params["api_key"] = _app().current_api_key()
    if not params["api_key"]:
        return jsonify({"error": "Enter your API key on the upload form, then retry"}), 400
    srt_path = _find_srt(job_id, interview_name)
    if not srt_path or not os.path.exists(srt_path):
        return jsonify({"error": "SRT file not found; upload original files again to retry"}), 400

    update_batch_interview(job_id, interview_name, step_name, "pending")
    from api.stream import push_batch_event
    push_batch_event(job_id, "batch_step", {
        "interview": interview_name, "step": step_name, "status": "pending", "error": None,
    })

    preset_id = dict(job).get("preset_id")
    threading.Thread(
        target=_retry_worker,
        args=(job_id, job["session_id"], interview_name, srt_path, step_name, params, preset_id),
        daemon=True,
    ).start()
    return jsonify({"ok": True})


@batch_bp.route("/api/batch/<job_id>/export/<format_name>", methods=["GET"])
def api_batch_export(job_id: str, format_name: str):
    """
    Export all completed interviews using a registered format name.

    OHMS formats (ohms_chapters, ohms_clips, ohms_both):
      Returns a ZIP with one XML per interview (ohms_both → two per interview, flat).
    CSV formats (csv_chapters, csv_clips, csv_engagement):
      Returns a single combined CSV with interview_name prepended to every row.
    """
    from db import get_batch_job, list_runs_for_job, get_export_settings
    from api.exporters import get_exporter
    from api.exporters.ohms import chapter_points, clip_points, build_ohms_xml
    from api.exporters.csv_export import CsvExporter

    exporter = get_exporter(format_name)
    if exporter is None:
        return jsonify({"error": f"Unknown export format: {format_name!r}"}), 400

    job = get_batch_job(job_id)
    if not job:
        return jsonify({"error": "Job not found"}), 404

    sid = job["session_id"]
    defaults = get_export_settings(sid)
    runs = list_runs_for_job(job_id)

    if not runs:
        return jsonify({"error": "No completed runs found for this job"}), 400

    job_label = job_id[:8]

    def _run_data(run) -> dict:
        result = json.loads(run["results_json"] or "{}")
        name = run["interview_name"]
        media_url = result.get("youtube_url") or result.get("streaming_url") or ""
        return {
            "interview_name": name,
            "metadata": result.get("interview_metadata") or result.get("metadata") or {},
            "chapters": result.get("chapters") or [],
            "clips_data": result.get("clips_data") or result.get("clips") or {},
            "engagement": result.get("engagement_scores") or result.get("engagement") or {},
            "segments": result.get("segments") or [],
            "media_url": media_url,
            "host": (
                "youtube" if "youtube" in media_url or "youtu.be" in media_url
                else "other" if media_url else ""
            ),
        }

    # ── OHMS batch export → ZIP ────────────────────────────────────────
    if format_name.startswith("ohms_"):
        mode = format_name[5:]  # "chapters", "clips", or "both"
        buf = io.BytesIO()
        file_count = 0
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for run in runs:
                data = _run_data(run)
                name = data["interview_name"]
                metadata = data["metadata"]
                chapters = data["chapters"]
                clips_data = data["clips_data"]
                segments = data["segments"]
                s_ctx = {
                    "segments": segments,
                    "youtube_url": data["media_url"] if data["host"] == "youtube" else "",
                    "streaming_url": data["media_url"] if data["host"] == "other" else "",
                }
                if mode in ("chapters", "both") and chapters:
                    pts = chapter_points(chapters, segments)
                    xml_str = build_ohms_xml(metadata, s_ctx, pts, defaults)
                    zf.writestr(f"{name}_chapters.xml", xml_str.encode("utf-8"))
                    file_count += 1
                if mode in ("clips", "both") and clips_data.get("clips"):
                    pts = clip_points(clips_data, segments)
                    xml_str = build_ohms_xml(metadata, s_ctx, pts, defaults)
                    zf.writestr(f"{name}_clips.xml", xml_str.encode("utf-8"))
                    file_count += 1

        if file_count == 0:
            return jsonify({"error": "No exportable data found — run the required steps first"}), 400

        buf.seek(0)
        return _flask_response(buf.read(), "application/zip",
                               f"batch_{job_label}_{format_name}.zip")

    # ── CSV batch export → combined CSV ───────────────────────────────
    if isinstance(exporter, CsvExporter):
        import csv as csv_mod
        import io as _io
        csv_buf = _io.StringIO()
        writer = csv_mod.writer(csv_buf)
        wrote_header = False
        for run in runs:
            data = _run_data(run)
            rows = exporter.rows(data)
            if rows:
                if not wrote_header:
                    writer.writerow(["interview_name"] + exporter.header())
                    wrote_header = True
                for row in rows:
                    writer.writerow([data["interview_name"]] + row)

        if not wrote_header:
            return jsonify({"error": "No exportable data found — run the required steps first"}), 400

        return _flask_response(csv_buf.getvalue().encode("utf-8-sig"), "text/csv",
                               f"batch_{job_label}_{format_name}.csv")

    return jsonify({"error": f"Batch export not supported for format {format_name!r}"}), 400


def _flask_response(content: bytes, mimetype: str, filename: str):
    from flask import Response
    return Response(
        content,
        mimetype=mimetype,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@batch_bp.route("/api/batch/<job_id>", methods=["DELETE"])
def api_batch_delete(job_id: str):
    from db import get_db
    with get_db() as conn:
        conn.execute("UPDATE batch_jobs SET status='cancelled' WHERE id=?", (job_id,))
        conn.execute("DELETE FROM batch_interviews WHERE job_id=?", (job_id,))
    return jsonify({"ok": True})


# ── Background workers ─────────────────────────────────────────────────

# ── Live per-interview results ─────────────────────────────────────────
# The pipeline saves its partial result after every step; we keep a copy here
# so finished steps can be viewed while the rest of the batch is still running.
# Finished interviews are also saved as runs in the database (save_run).

_LIVE_RESULTS: dict[str, dict[str, dict]] = {}
_LIVE_LOCK = threading.Lock()


def _store_live(job_id: str, interview_name: str, result: dict) -> None:
    import copy
    snapshot = copy.deepcopy({k: v for k, v in result.items() if k != "text_blocks"})
    with _LIVE_LOCK:
        _LIVE_RESULTS.setdefault(job_id, {})[interview_name] = snapshot


def _step_outputs(result: dict) -> dict:
    """Pipeline result -> per-step outputs, in the same shapes the Tune workspace shows."""
    return {
        "labeling": result.get("block_topics"),
        "toc": result.get("toc_bundle"),
        "chapterization": (
            {"chapter_breaks": result.get("chapter_breaks"),
             "chapter_breaks_preview": result.get("chapter_breaks_preview")}
            if result.get("chapter_breaks") is not None else None
        ),
        "summarization": (
            {"main_summary": result.get("main_summary"), "chapters": result.get("chapters")}
            if result.get("main_summary") or result.get("chapters") else None
        ),
        "questions": (
            {"questions": result.get("questions"), "stats": result.get("questions_stats")}
            if result.get("questions") is not None else None
        ),
        "tuning": result.get("tuning_results"),
        "engagement": result.get("engagement_scores"),
        "clips": result.get("clips_data"),
    }


@batch_bp.route("/api/batch/<job_id>/interviews/<interview_name>/outputs", methods=["GET"])
def api_batch_interview_outputs(job_id: str, interview_name: str):
    """Each step's status and, once the step is done, its output for one interview."""
    from db import get_batch_job, get_batch_matrix, list_runs_for_job, BATCH_TRACKED_STEPS
    job = get_batch_job(job_id)
    if not job:
        return jsonify({"error": "Job not found"}), 404
    cells = get_batch_matrix(job_id).get(interview_name)
    if cells is None:
        return jsonify({"error": "Interview not found in this batch"}), 404

    with _LIVE_LOCK:
        result = _LIVE_RESULTS.get(job_id, {}).get(interview_name)
    source = "live"
    if result is None:
        runs = [r for r in list_runs_for_job(job_id) if r["interview_name"] == interview_name]
        result = json.loads(runs[-1]["results_json"] or "{}") if runs else {}
        source = "saved" if runs else "none"

    outputs = _step_outputs(result)
    steps = []
    for step in BATCH_TRACKED_STEPS:
        cell = cells.get(step) or {}
        status = cell.get("status", "pending")
        steps.append({
            "id": step,
            "status": status,
            "error": cell.get("error"),
            "output": outputs.get(step) if status == "done" else None,
        })
    return jsonify({
        "interview": interview_name,
        "job_status": job["status"],
        "source": source,
        "transcript_import": result.get("transcript_import"),
        "steps": steps,
    })


def _batch_worker(job_id: str, session_id: str, srt_files: list, params: dict, preset_id: str | None = None):
    """Process all SRT files sequentially, updating the DB matrix after each step."""
    from app import _process_single_interview
    from db import (
        update_batch_interview, complete_batch_job,
        increment_batch_completed, save_run, BATCH_TRACKED_STEPS,
    )
    from api.stream import push_batch_event

    for name, path in srt_files:
        step_state = {"prev": None}

        def progress_fn(step_name_raw, _name=name, _s=step_state):
            mapped = _STEP_NAME_MAP.get(step_name_raw)
            if not mapped or mapped == _s["prev"]:
                return
            prev = _s["prev"]
            if prev:
                update_batch_interview(job_id, _name, prev, "done")
                push_batch_event(job_id, "batch_step", {
                    "interview": _name, "step": prev, "status": "done", "error": None,
                })
            update_batch_interview(job_id, _name, mapped, "running")
            push_batch_event(job_id, "batch_step", {
                "interview": _name, "step": mapped, "status": "running", "error": None,
            })
            _s["prev"] = mapped

        try:
            result = _process_single_interview(
                path, name, params, progress_fn,
                save_partial_fn=lambda r, _name=name: _store_live(job_id, _name, r),
            )
            _store_live(job_id, name, result)

            # Complete the final tracked step
            if step_state["prev"]:
                update_batch_interview(job_id, name, step_state["prev"], "done")
                push_batch_event(job_id, "batch_step", {
                    "interview": name, "step": step_state["prev"], "status": "done", "error": None,
                })

            # Mark disabled optional steps as skipped
            steps_enabled = params.get("steps_enabled", {})
            for step in BATCH_TRACKED_STEPS:
                if not steps_enabled.get(step, True):
                    update_batch_interview(job_id, name, step, "skipped")
                    push_batch_event(job_id, "batch_step", {
                        "interview": name, "step": step, "status": "skipped", "error": None,
                    })

            pid = int(preset_id) if preset_id else None
            preset_version = None
            if pid:
                from db import get_preset as _gp
                pr = _gp(pid)
                if pr:
                    preset_version = pr["version"]
            save_run(session_id, job_id, name, result, preset_id=pid, preset_version=preset_version)

        except Exception as exc:
            import traceback
            traceback.print_exc()
            err_text = str(exc)
            if step_state["prev"]:
                update_batch_interview(job_id, name, step_state["prev"], "error", err_text)
                push_batch_event(job_id, "batch_step", {
                    "interview": name, "step": step_state["prev"],
                    "status": "error", "error": err_text,
                })
        finally:
            increment_batch_completed(job_id)

    complete_batch_job(job_id, "done")
    push_batch_event(job_id, "batch_done", {
        "job_id": job_id, "total": len(srt_files),
    })


def _retry_worker(
    job_id: str, session_id: str, interview_name: str,
    srt_path: str, step_name: str, params: dict, preset_id: str | None = None,
):
    """Re-run the full pipeline for one interview (simplest correct retry)."""
    from app import _process_single_interview
    from db import update_batch_interview, save_run
    from api.stream import push_batch_event

    update_batch_interview(job_id, interview_name, step_name, "running")
    push_batch_event(job_id, "batch_step", {
        "interview": interview_name, "step": step_name, "status": "running", "error": None,
    })

    try:
        result = _process_single_interview(
            srt_path, interview_name, params, lambda _: None,
            save_partial_fn=lambda r: _store_live(job_id, interview_name, r),
        )
        _store_live(job_id, interview_name, result)
        update_batch_interview(job_id, interview_name, step_name, "done")
        push_batch_event(job_id, "batch_step", {
            "interview": interview_name, "step": step_name, "status": "done", "error": None,
        })
        pid = int(preset_id) if preset_id else None
        preset_version = None
        if pid:
            from db import get_preset as _gp
            pr = _gp(pid)
            if pr:
                preset_version = pr["version"]
        save_run(session_id, job_id, interview_name, result, preset_id=pid, preset_version=preset_version)
    except Exception as exc:
        err = str(exc)
        update_batch_interview(job_id, interview_name, step_name, "error", err)
        push_batch_event(job_id, "batch_step", {
            "interview": interview_name, "step": step_name, "status": "error", "error": err,
        })


def _find_srt(job_id: str, interview_name: str) -> str | None:
    with _JOB_SRT_DIRS_LOCK:
        tmp_dir = _JOB_SRT_DIRS.get(job_id)
    if not tmp_dir:
        return None
    path = os.path.join(tmp_dir, f"{interview_name}.srt")
    return path if os.path.exists(path) else None
