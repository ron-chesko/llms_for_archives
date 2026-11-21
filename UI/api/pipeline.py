"""
Pipeline API — JSON endpoints for the React Tune workspace.

All handlers use late imports from app.py to avoid circular imports
at module load time (app.py imports this blueprint, so top-level
imports of app symbols would fail).
"""

import hashlib
import json
import os
import time
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request, session
from werkzeug.utils import secure_filename

from db import (
    clear_step_cache,
    delete_benchmark,
    get_all_step_statuses,
    get_benchmark,
    get_profile_record,
    get_run,
    get_session_doc_type,
    get_step_cache,
    get_step_provenance,
    list_runs,
    mark_downstream_stale,
    save_benchmark,
    save_run,
    set_session_doc_type,
    settings_hash,
    upsert_step_cache,
    ensure_user,
)
from api.stream import push_event, progress_callback as make_progress_cb

pipeline_bp = Blueprint("pipeline", __name__)


# ── Lazy access to app.py helpers ─────────────────────────────────────

def _app():
    import app as _a
    return _a


def _sid() -> str:
    return _app()._get_session_id()


def _state():
    return _app().state


def _ctx():
    return _app().get_ctx()


# ── Helpers ────────────────────────────────────────────────────────────

def _step_status_for_api(step_id: str, cache_statuses: dict, state) -> str:
    """Compute a status string for the React frontend."""
    a = _app()
    cache = cache_statuses.get(step_id, {})
    if cache.get("is_stale"):
        return "stale"
    pipeline_steps = a.get_pipeline_steps(state, active_step="")
    for s in pipeline_steps:
        if s["id"] == step_id:
            if s["status"] == "success":
                return "done"
            if s["status"] in ("danger", "warning"):
                return "error"
            if s["status"] == "off":
                return "disabled"
            if cache.get("has_output"):
                return "done"
            return "not_run"
    return "not_run"


def _emit_stale(sid: str, stale_steps: list[str]) -> None:
    if stale_steps:
        push_event(sid, "step_stale", {"steps": stale_steps})


def _prompt_hash(body: dict, extra_keys: list[str] | None = None) -> str:
    keys = ["sys_prompt", "user_prompt"] + (extra_keys or [])
    payload = {k: body.get(k, "") for k in keys}
    return settings_hash(payload)


# ── Session endpoints ──────────────────────────────────────────────────

@pipeline_bp.route("/api/session/state", methods=["GET"])
def api_session_state():
    sid = _sid()
    ensure_user(sid)
    a = _app()
    s = a.state

    cache = get_all_step_statuses(sid)
    pipeline_steps = a.get_pipeline_steps(s, active_step="")

    steps_out = []
    for step in pipeline_steps:
        step_id = step["id"]
        c = cache.get(step_id, {})
        status = _step_status_for_api(step_id, cache, s)
        steps_out.append({
            "id": step_id,
            "label": step["label"],
            "description": step["description"],
            "status": status,
            "is_stale": c.get("is_stale", False),
            "has_output": c.get("has_output", False),
            "updated_at": c.get("updated_at"),
        })

    metrics = a.get_metrics_summary(s)

    doc_type_name = get_session_doc_type(sid)
    from processor.doc_types import get_doc_type
    dt = get_doc_type(doc_type_name)
    profile_slug = a.current_profile_slug()
    profile_record = get_profile_record(profile_slug) or {}

    return jsonify({
        "session_id": sid,
        "profile": {
            "slug": profile_slug,
            "name": profile_record.get("name", profile_slug),
            "status": profile_record.get("status", "unknown"),
        },
        "interview_name": os.path.basename(s.get("srt_path") or "") or None,
        "steps": steps_out,
        "metrics": metrics,
        "steps_enabled": s.get("steps_enabled", {}),
        "dev_mode": bool(session.get("dev_mode", False)),
        "doc_type": doc_type_name,
        "doc_type_steps": dt.steps if dt else [],
        "llm_model": s.get("llm_model"),
        # Set when the transcript was converted from a PDF: timing is estimated.
        "transcript_import": s.get("transcript_import"),
    })


@pipeline_bp.route("/api/doc-types", methods=["GET"])
def api_doc_types():
    from processor.doc_types import get_all
    return jsonify([dt.to_dict() for dt in get_all()])


@pipeline_bp.route("/api/models", methods=["GET"])
def api_models():
    """Model choices for the picker beside the API key box (default first)."""
    from processor.shared import model_options
    return jsonify(model_options())


@pipeline_bp.route("/api/session/reset", methods=["POST"])
def api_session_reset():
    sid = _sid()
    _app()._reset_downstream()
    clear_step_cache(sid)
    return jsonify({"ok": True})


# ── Upload ─────────────────────────────────────────────────────────────

@pipeline_bp.route("/api/upload", methods=["POST"])
def api_upload():
    """Accept an SRT file and configure the session for a new interview."""
    a = _app()
    sid = _sid()
    ensure_user(sid)

    api_key = (request.form.get("api_key") or "").strip()
    llm_model_raw = (request.form.get("llm_model") or "").strip() or None
    block_size = int(request.form.get("block_size") or 23)
    youtube_url = (request.form.get("youtube_url") or "").strip()
    primary_source_raw = (request.form.get("primary_source_json") or "").strip()
    steps_enabled_raw = (request.form.get("steps_enabled") or "").strip()
    doc_type = (request.form.get("doc_type") or "interview").strip()
    profile_slug = (request.form.get("profile_slug") or "").strip()
    if profile_slug and not get_profile_record(profile_slug):
        return jsonify({"error": f"Unknown collection '{profile_slug}'"}), 400

    primary_source = None
    if primary_source_raw:
        try:
            primary_source = json.loads(primary_source_raw)
        except (json.JSONDecodeError, ValueError):
            pass

    steps_enabled = {}
    if steps_enabled_raw:
        try:
            steps_enabled = json.loads(steps_enabled_raw)
        except (json.JSONDecodeError, ValueError):
            pass

    from processor.shared import resolve_model_choice, key_model_mismatch
    effective_key = api_key or a.state.get("api_key") or ""
    try:
        llm_model = resolve_model_choice(llm_model_raw, effective_key)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    mismatch = key_model_mismatch(effective_key, llm_model)
    if mismatch:
        return jsonify({"error": mismatch}), 400

    srt_file = request.files.get("srt_file")
    if not srt_file or not srt_file.filename:
        return jsonify({"error": "No transcript file provided"}), 400

    filename = secure_filename(srt_file.filename)
    upload_dir = a._session_upload_dir()
    transcript_import = None
    if filename.lower().endswith(".pdf"):
        # PDF transcripts are converted to SRT with estimated timestamps.
        from importers.pdf_transcript import import_pdf, primary_source_from_report, PdfImportError
        pdf_path = os.path.join(upload_dir, filename)
        srt_file.save(pdf_path)
        try:
            srt_path, transcript_import = import_pdf(pdf_path, upload_dir)
        except PdfImportError as e:
            return jsonify({"error": str(e)}), 422
        if not primary_source:
            primary_source = primary_source_from_report(transcript_import)
    elif filename.lower().endswith(".srt"):
        srt_path = os.path.join(upload_dir, filename)
        srt_file.save(srt_path)
    else:
        return jsonify({"error": "Upload an .srt transcript or a .pdf transcript."}), 400

    # Parse SRT — segments are SRTSegment objects (not dicts)
    try:
        from srt_parser import parse_srt_file
        segments = parse_srt_file(srt_path)
        plaintext = " ".join(seg.text for seg in segments)
    except Exception as e:
        return jsonify({"error": f"Failed to parse SRT: {e}"}), 422

    # Reset all downstream state
    a._reset_downstream()
    clear_step_cache(sid)

    s = a.state
    s["api_key"] = effective_key
    s["llm_model"] = llm_model
    s["block_size"] = block_size
    s["srt_path"] = srt_path
    s["segments"] = segments           # List[SRTSegment] objects
    s["plaintext_transcript"] = plaintext
    s["primary_source_info"] = primary_source
    s["transcript_import"] = transcript_import
    s["youtube_url"] = youtube_url
    if profile_slug:
        a.set_current_profile(profile_slug)

    # Build text blocks using the existing processor module
    try:
        ctx = a.get_ctx()
        ctx.chapter_block_size = block_size
        from processor.blocking import build_text_blocks
        text_blocks = build_text_blocks(ctx, segments, plaintext)
        s["text_blocks"] = text_blocks
    except Exception as e:
        return jsonify({"error": f"Failed to build text blocks: {e}"}), 500

    if youtube_url:
        import re
        m = re.search(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})", youtube_url)
        s["youtube_video_id"] = m.group(1) if m else None

    if steps_enabled:
        for k, v in steps_enabled.items():
            if k in s.get("steps_enabled", {}):
                s["steps_enabled"][k] = bool(v)

    set_session_doc_type(sid, doc_type)

    return jsonify({
        "ok": True,
        "interview_name": os.path.basename(srt_path),
        "block_count": len(text_blocks),
        "segment_count": len(segments),
        "session_id": sid,
    })


def _seg_to_dict(seg) -> dict:
    """Convert SRTSegment object to JSON-serializable dict."""
    return {
        "index": seg.index,
        "start_time": seg.start_time,
        "end_time": seg.end_time,
        "text": seg.text,
        "start_seconds": seg.get_start_seconds(),
        "end_seconds": seg.get_end_seconds(),
    }


# ── Prompts endpoint ───────────────────────────────────────────────────

@pipeline_bp.route("/api/steps/prompts", methods=["GET"])
def api_steps_prompts():
    """Return all current prompt values so the frontend can populate textareas."""
    a = _app()
    s = a.state
    lp = a.load_prompt_file

    def get_or_load(state_key: str, filename: str) -> str:
        val = s.get(state_key) or ""
        if not val:
            val = lp(filename)
            s[state_key] = val
        return val

    return jsonify({
        "metadata": {
            "sys": get_or_load("interview_metadata_sys_prompt", "interview_metadata_system.txt"),
            "user": get_or_load("interview_metadata_user_prompt", "interview_metadata_user.txt"),
        },
        "labeling": {
            "sys": get_or_load("labeling_sys_prompt", "label_text_blocks_for_toc_system.txt"),
            "user": get_or_load("labeling_user_prompt", "label_text_blocks_for_toc_user.txt"),
        },
        # TOC is deterministic — no user-configurable prompts
        "toc": {},
        "chapterization": {
            "sys": get_or_load("chapterization_sys_prompt", "detect_topic_transitions_system.txt"),
            "user": get_or_load("chapterization_user_prompt", "detect_topic_transitions_user.txt"),
        },
        # "summarization" key matches the pipeline step ID
        "summarization": {
            "sys": get_or_load("main_summary_sys_prompt", "generate_main_summary_system.txt"),
            "user": get_or_load("main_summary_user_prompt", "generate_main_summary_user.txt"),
            "chapter_sys": get_or_load("chapter_sys_prompt", "generate_chapter_system.txt"),
            "chapter_user": get_or_load("chapter_user_prompt", "generate_chapter_user.txt"),
        },
        "questions": {
            "sys": get_or_load("questions_sys_prompt", "generate_questions_system.txt"),
            "user": get_or_load("questions_user_prompt", "generate_questions_user.txt"),
            "rewrite_sys": get_or_load("questions_rewrite_sys_prompt", "rewrite_questions_system.txt"),
            "rewrite_user": get_or_load("questions_rewrite_user_prompt", "rewrite_questions_user.txt"),
        },
        "tuning": {
            # "sys"/"user" aliases let the generic drawer show the eval prompts
            "sys": get_or_load("eval_sys_prompt", "score_summary_system.txt"),
            "user": get_or_load("eval_user_prompt", "score_summary_user.txt"),
            "revision_sys": get_or_load("revision_sys_prompt", "regenerate_main_summary_system.txt"),
            "revision_user": get_or_load("revision_user_prompt", "regenerate_main_summary_user.txt"),
            "quality_threshold": s.get("quality_threshold", 80),
            "accuracy_threshold": s.get("accuracy_threshold", 80),
            "max_retries": s.get("max_retries", 3),
        },
        "engagement": {
            "sys": get_or_load("engagement_sys_prompt", "engagement_system.txt"),
            "rubric": get_or_load("engagement_rubric", "engagement_rubric.txt"),
            "schema": get_or_load("engagement_schema", "engagement_schema.txt"),
        },
        "clips": {
            "token_limit": s.get("clips_token_limit", 30000),
            "sections": _get_clips_sections(s, lp),
        },
    })


def _get_clips_sections(s, lp) -> dict:
    """Return clips prompt sections from session state, loading from files if needed."""
    from processor.clips import PROMPT_SECTIONS
    sections = s.get("clips_prompt_sections") or {}
    if not sections:
        for section_id, _label, filename in PROMPT_SECTIONS:
            sections[section_id] = lp(filename)
        s["clips_prompt_sections"] = sections
    return sections


# ── Step output endpoint ───────────────────────────────────────────────

def _normalize_cached_output(step_id: str, output):
    """Unwrap legacy cache formats produced before list outputs were stored directly."""
    if not isinstance(output, dict):
        return output
    keys = list(output.keys())
    # Old _run_step wrapped any non-dict as {"result": <value>}
    if keys == ["result"] and isinstance(output.get("result"), list):
        return output["result"]
    # Old dev-mode labeling stored {"block_topics": [...]}
    if step_id == "labeling" and "block_topics" in output and isinstance(output["block_topics"], list):
        return output["block_topics"]
    return output


@pipeline_bp.route("/api/steps/<step_id>/output", methods=["GET"])
def api_step_output(step_id: str):
    sid = _sid()
    row = get_step_cache(sid, step_id)
    if not row or not row["output_json"]:
        # Fall back to in-memory state
        output = _get_in_memory_output(step_id)
        if output is None:
            return jsonify({"output": None, "is_stale": False})
        return jsonify({"output": output, "is_stale": False, "source": "memory"})
    output = _normalize_cached_output(step_id, json.loads(row["output_json"]))
    return jsonify({
        "output": output,
        "is_stale": bool(row["is_stale"]),
        "settings_hash": row["settings_hash"],
        "updated_at": row["updated_at"],
    })


def _get_in_memory_output(step_id: str):
    s = _state()
    mapping = {
        "metadata": s.get("interview_metadata"),
        "labeling": s.get("block_topics"),
        "toc": s.get("toc_bundle"),
        "chapterization": s.get("chapter_breaks"),
        "summarization": {"main": s.get("main_summary"), "chapters": s.get("chapters")},
        "questions": s.get("questions_rows"),
        "tuning": s.get("tuning_results"),
        "engagement": s.get("engagement_scores"),
        "clips": s.get("clips_data"),
    }
    return mapping.get(step_id)


# ── Transcript endpoint ────────────────────────────────────────────────

@pipeline_bp.route("/api/transcript/full", methods=["GET"])
def api_transcript_full():
    s = _state()
    segments = s.get("segments")
    if not segments:
        return jsonify({"error": "No transcript loaded"}), 404
    return jsonify({"segments": [_seg_to_dict(seg) for seg in segments]})


@pipeline_bp.route("/api/transcript/segments", methods=["GET"])
def api_transcript_segments():
    from_ms = request.args.get("from_ms", type=float)
    to_ms = request.args.get("to_ms", type=float)
    s = _state()
    segments = s.get("segments") or []
    if from_ms is not None and to_ms is not None:
        from_s = from_ms / 1000
        to_s = to_ms / 1000
        segments = [seg for seg in segments
                    if seg.get_end_seconds() >= from_s and seg.get_start_seconds() <= to_s]
    return jsonify({"segments": [_seg_to_dict(seg) for seg in segments]})


# ── Step run endpoints ─────────────────────────────────────────────────

def _run_step(step_id: str, runner, output_key: str | None, body: dict):
    """
    Shared wrapper for all step run handlers.
    - Emits SSE progress events
    - Writes result to step_cache
    - Marks downstream steps stale
    - Returns JSON output
    """
    sid = _sid()
    s = _state()
    a = _app()

    push_event(sid, "progress", {"step": step_id, "detail": "Starting…", "running": True, "current": 0, "total": 0})

    try:
        ctx = a.get_ctx()
        ctx.progress_callback = make_progress_cb(sid)

        t0 = time.time()
        tok0 = ctx.total_tokens_used
        call_count_before = len(getattr(ctx, "call_log", None) or [])

        output = runner(ctx, s, body)

        elapsed = time.time() - t0
        tokens = ctx.total_tokens_used - tok0
        a._record_step_metric(step_id.capitalize(), elapsed, tokens)

        if output_key:
            s[output_key] = output

        step_calls = (getattr(ctx, "call_log", None) or [])[call_count_before:]
        provenance = None
        if step_calls:
            provenance = {
                "model": step_calls[-1].get("model", "unknown"),
                "total_cost_usd": round(sum(c.get("cost_usd", 0) for c in step_calls), 6),
                "prompt_tokens": sum(c.get("prompt_tokens", 0) for c in step_calls),
                "completion_tokens": sum(c.get("completion_tokens", 0) for c in step_calls),
                "generated_at": datetime.now(timezone.utc).isoformat(),
            }

        s_hash = _prompt_hash(body)
        upsert_step_cache(
            sid, step_id,
            output if isinstance(output, (dict, list)) else {"result": output},
            s_hash,
            provenance=provenance,
        )
        stale = mark_downstream_stale(sid, step_id)
        _emit_stale(sid, stale)

        push_event(sid, "step_done", {"step": step_id, "status": "done"})
        return jsonify({"ok": True, "output": output})

    except Exception as exc:
        push_event(sid, "step_done", {"step": step_id, "status": "error", "error": str(exc)})
        return jsonify({"error": str(exc)}), 500


@pipeline_bp.route("/api/steps/metadata/run", methods=["POST"])
def api_run_metadata():
    body = request.get_json(silent=True) or {}
    a = _app()

    sys_prompt = body.get("sys_prompt") or a.load_prompt_file("interview_metadata_system.txt")
    user_prompt = body.get("user_prompt") or a.load_prompt_file("interview_metadata_user.txt")

    s = _state()
    s["interview_metadata_sys_prompt"] = sys_prompt
    s["interview_metadata_user_prompt"] = user_prompt

    if a._is_dev_mode():
        output = {
            "interviewee_name": "Dev Mode Interviewee",
            "interviewer_name": "Dev Mode Interviewer",
            "interview_date": "2000-01-01",
            "location": "Dev City, WA",
            "organization": "Dev Archive",
            "description": "A mock interview for development testing.",
            "subjects": ["Civil Rights", "Local History"],
            "language": "en",
        }
        s["interview_metadata"] = output
        sid = _sid()
        upsert_step_cache(sid, "metadata", output, "dev")
        stale = mark_downstream_stale(sid, "metadata")
        _emit_stale(sid, stale)
        push_event(sid, "step_done", {"step": "metadata", "status": "done"})
        return jsonify({"ok": True, "output": output})

    def runner(ctx, s, body):
        from processor.metadata import extract_interview_metadata
        return extract_interview_metadata(
            ctx,
            transcript_head=s.get("plaintext_transcript", "")[:4000],
            primary_source_info=s.get("primary_source_info"),
            system_prompt=sys_prompt,
            user_prompt=user_prompt,
        )

    return _run_step("metadata", runner, "interview_metadata", body)


@pipeline_bp.route("/api/steps/labeling/run", methods=["POST"])
def api_run_labeling():
    body = request.get_json(silent=True) or {}
    a = _app()
    s = _state()

    sys_p = body.get("sys_prompt") or a.load_prompt_file("label_text_blocks_for_toc_system.txt")
    user_p = body.get("user_prompt") or a.load_prompt_file("label_text_blocks_for_toc_user.txt")
    s["labeling_sys_prompt"] = sys_p
    s["labeling_user_prompt"] = user_p

    if not s.get("text_blocks"):
        return jsonify({"error": "No transcript loaded"}), 400

    if a._is_dev_mode():
        output = a._dev_block_topics(s["text_blocks"])
        sid = _sid()
        s["block_topics"] = output
        upsert_step_cache(sid, "labeling", output, "dev")
        stale = mark_downstream_stale(sid, "labeling")
        _emit_stale(sid, stale)
        push_event(sid, "step_done", {"step": "labeling", "status": "done"})
        return jsonify({"ok": True, "output": output})

    def runner(ctx, s, body):
        from processor.labeling import label_text_blocks
        return label_text_blocks(ctx, s["text_blocks"], system_prompt=sys_p, user_prompt=user_p)

    return _run_step("labeling", runner, "block_topics", body)


@pipeline_bp.route("/api/steps/toc/run", methods=["POST"])
def api_run_toc():
    s = _state()
    sid = _sid()
    a = _app()

    if not s.get("block_topics"):
        return jsonify({"error": "Labeling must run first"}), 400

    push_event(sid, "progress", {"step": "toc", "detail": "Building TOC…", "running": True})
    try:
        t0 = time.time()
        if a._is_dev_mode():
            import copy
            output = copy.deepcopy(a._DEV_TOC_BUNDLE)
        else:
            from processor.toc import build_hierarchical_toc
            topics = a.load_profile(a.current_profile_slug()).topics
            output = build_hierarchical_toc(s["text_blocks"], s["block_topics"], topics)
        a._record_step_metric("TOC", time.time() - t0, 0)
        s["toc_bundle"] = output
        upsert_step_cache(sid, "toc", output if isinstance(output, dict) else {"result": output}, "")
        stale = mark_downstream_stale(sid, "toc")
        _emit_stale(sid, stale)
        push_event(sid, "step_done", {"step": "toc", "status": "done"})
        return jsonify({"ok": True, "output": output})
    except Exception as exc:
        push_event(sid, "step_done", {"step": "toc", "status": "error", "error": str(exc)})
        return jsonify({"error": str(exc)}), 500


@pipeline_bp.route("/api/steps/chapterization/run", methods=["POST"])
def api_run_chapterization():
    body = request.get_json(silent=True) or {}
    a = _app()
    s = _state()

    sys_p = body.get("sys_prompt") or a.load_prompt_file("detect_topic_transitions_system.txt")
    user_p = body.get("user_prompt") or a.load_prompt_file("detect_topic_transitions_user.txt")
    s["chapterization_sys_prompt"] = sys_p
    s["chapterization_user_prompt"] = user_p

    if not s.get("text_blocks"):
        return jsonify({"error": "No transcript loaded"}), 400

    if a._is_dev_mode():
        from processor.chapterization import build_chapter_preview
        sid = _sid()
        breaks = a._dev_chapter_breaks(s["text_blocks"])
        preview = build_chapter_preview(breaks, s.get("segments") or [], s.get("plaintext_transcript", ""))
        s["chapter_breaks"] = breaks
        s["chapter_breaks_preview"] = preview
        output = {"chapter_breaks": breaks, "chapter_breaks_preview": preview}
        upsert_step_cache(sid, "chapterization", output, "dev")
        stale = mark_downstream_stale(sid, "chapterization")
        _emit_stale(sid, stale)
        push_event(sid, "step_done", {"step": "chapterization", "status": "done"})
        return jsonify({"ok": True, "output": output})

    def runner(ctx, s, body):
        from processor.chapterization import detect_topic_transitions, build_chapter_preview
        breaks = detect_topic_transitions(
            ctx, s["text_blocks"], s.get("block_topics"),
            system_prompt=sys_p, user_prompt=user_p
        )
        preview = build_chapter_preview(breaks, s.get("segments") or [], s.get("plaintext_transcript", ""))
        s["chapter_breaks"] = breaks
        s["chapter_breaks_preview"] = preview
        return {"chapter_breaks": breaks, "chapter_breaks_preview": preview}

    return _run_step("chapterization", runner, None, body)


@pipeline_bp.route("/api/steps/summarization/run", methods=["POST"])
def api_run_summarization():
    body = request.get_json(silent=True) or {}
    a = _app()
    s = _state()
    which = body.get("which", "both")   # "main" | "chapters" | "both"

    main_sys = body.get("main_sys_prompt") or a.load_prompt_file("generate_main_summary_system.txt")
    main_user = body.get("main_user_prompt") or a.load_prompt_file("generate_main_summary_user.txt")
    ch_sys = body.get("chapter_sys_prompt") or a.load_prompt_file("generate_chapter_system.txt")
    ch_user = body.get("chapter_user_prompt") or a.load_prompt_file("generate_chapter_user.txt")
    s["main_summary_sys_prompt"] = main_sys
    s["main_summary_user_prompt"] = main_user
    s["chapter_sys_prompt"] = ch_sys
    s["chapter_user_prompt"] = ch_user

    if not s.get("plaintext_transcript"):
        return jsonify({"error": "No transcript loaded"}), 400

    if a._is_dev_mode():
        import copy
        sid = _sid()
        output = {}
        if which in ("main", "both"):
            s["main_summary"] = copy.deepcopy(a._DEV_MAIN_SUMMARY)
            output["main_summary"] = s["main_summary"]
        if which in ("chapters", "both"):
            s["chapters"] = copy.deepcopy(a._DEV_CHAPTERS)
            output["chapters"] = s["chapters"]
        upsert_step_cache(sid, "summarization", output, "dev")
        stale = mark_downstream_stale(sid, "summarization")
        _emit_stale(sid, stale)
        push_event(sid, "step_done", {"step": "summarization", "status": "done"})
        return jsonify({"ok": True, "output": output})

    def runner(ctx, s, body):
        from processor.summarization import generate_main_summary, generate_chapters
        interview_name = os.path.basename(s.get("srt_path") or "")
        output = {}
        if which in ("main", "both"):
            s["main_summary"] = generate_main_summary(
                ctx, s["plaintext_transcript"], interview_name,
                system_prompt=main_sys, user_prompt=main_user,
                primary_source_info=s.get("primary_source_info"),
            )
            output["main_summary"] = s["main_summary"]
        if which in ("chapters", "both") and s.get("chapter_breaks"):
            s["chapters"] = generate_chapters(
                ctx, s.get("segments") or [], interview_name,
                s.get("plaintext_transcript"), s["chapter_breaks"],
                system_prompt=ch_sys, user_prompt=ch_user,
                primary_source_info=s.get("primary_source_info"),
            )
            output["chapters"] = s["chapters"]
        return output

    return _run_step("summarization", runner, None, body)


@pipeline_bp.route("/api/steps/questions/run", methods=["POST"])
def api_run_questions():
    body = request.get_json(silent=True) or {}
    a = _app()
    s = _state()

    if not s.get("steps_enabled", {}).get("questions", True):
        return jsonify({"error": "Questions step is disabled"}), 400

    sys_p = body.get("sys_prompt") or a.load_prompt_file("generate_questions_system.txt")
    user_p = body.get("user_prompt") or a.load_prompt_file("generate_questions_user.txt")
    rw_sys = body.get("rewrite_sys_prompt") or a.load_prompt_file("rewrite_questions_system.txt")
    rw_user = body.get("rewrite_user_prompt") or a.load_prompt_file("rewrite_questions_user.txt")
    s["questions_sys_prompt"] = sys_p
    s["questions_user_prompt"] = user_p
    s["questions_rewrite_sys_prompt"] = rw_sys
    s["questions_rewrite_user_prompt"] = rw_user

    if a._is_dev_mode():
        import copy
        from processor.questions import normalize_question_rows, compute_question_stats
        sid = _sid()
        rows = normalize_question_rows(copy.deepcopy(a._DEV_QUESTIONS_ROWS))
        stats = compute_question_stats(rows)
        s["questions_rows"] = rows
        s["questions_stats"] = stats
        s["questions_ran"] = True
        output = {"questions": rows, "stats": stats}
        upsert_step_cache(sid, "questions", output, "dev")
        stale = mark_downstream_stale(sid, "questions")
        _emit_stale(sid, stale)
        push_event(sid, "step_done", {"step": "questions", "status": "done"})
        return jsonify({"ok": True, "output": output})

    def runner(ctx, s, body):
        from processor.questions import generate_questions, normalize_question_rows, compute_question_stats
        rows = generate_questions(
            ctx=ctx,
            segments=s.get("segments") or [],
            plaintext_transcript=s.get("plaintext_transcript") or "",
            main_summary=s.get("main_summary") or {},
            chapters=s.get("chapters") or [],
            interview_name=os.path.basename(s.get("srt_path") or ""),
            system_prompt=sys_p, user_prompt=user_p,
            rewrite_system_prompt=rw_sys, rewrite_user_prompt=rw_user,
            rewrite_context_max_rows=s.get("questions_context_max_rows", 14),
            rewrite_context_before_chars=s.get("questions_context_before_chars", 220),
            rewrite_context_after_chars=s.get("questions_context_after_chars", 140),
        )
        rows = normalize_question_rows(rows)
        stats = compute_question_stats(rows)
        s["questions_rows"] = rows
        s["questions_stats"] = stats
        s["questions_ran"] = True
        return {"questions": rows, "stats": stats}

    return _run_step("questions", runner, None, body)


@pipeline_bp.route("/api/steps/tuning/run", methods=["POST"])
def api_run_tuning():
    body = request.get_json(silent=True) or {}
    a = _app()
    s = _state()

    eval_sys = body.get("eval_sys_prompt") or a.load_prompt_file("score_summary_system.txt")
    eval_user = body.get("eval_user_prompt") or a.load_prompt_file("score_summary_user.txt")
    rev_sys = body.get("revision_sys_prompt") or a.load_prompt_file("regenerate_main_summary_system.txt")
    rev_user = body.get("revision_user_prompt") or a.load_prompt_file("regenerate_main_summary_user.txt")
    s["eval_sys_prompt"] = eval_sys
    s["eval_user_prompt"] = eval_user
    s["revision_sys_prompt"] = rev_sys
    s["revision_user_prompt"] = rev_user
    s["quality_threshold"] = int(body.get("quality_threshold", s.get("quality_threshold", 80)))
    s["accuracy_threshold"] = int(body.get("accuracy_threshold", s.get("accuracy_threshold", 80)))
    s["max_retries"] = int(body.get("max_retries", s.get("max_retries", 3)))

    if not s.get("main_summary"):
        return jsonify({"error": "Summarization must run first"}), 400

    if a._is_dev_mode():
        import copy
        sid = _sid()
        chapters = s.get("chapters") or copy.deepcopy(a._DEV_CHAPTERS)
        # Sample data: one rewrite, so the result card can be previewed without a key.
        output = {
            "main_summary": {
                "summary": s.get("main_summary") or copy.deepcopy(a._DEV_MAIN_SUMMARY),
                "scores": {"accuracy_score": 91, "quality_score": 88, "errors": [],
                           "improvements": ["Could add the year the family moved"]},
                "regenerated": True, "retries": 1,
                "attempts": 2, "stop_reason": "passed",
                "thresholds": {"accuracy": s["accuracy_threshold"], "quality": s["quality_threshold"],
                               "max_attempts": s["max_retries"]},
                "history": [
                    {"attempt": 1, "accuracy_score": 72, "quality_score": 84, "rewritten_after": True,
                     "errors": ["REPLACE: 'moved in 1952' → 'moved in 1955'",
                                "ADD: the narrator's first job after school"],
                     "improvements": []},
                    {"attempt": 2, "accuracy_score": 91, "quality_score": 88, "rewritten_after": False,
                     "errors": [], "improvements": ["Could add the year the family moved"]},
                ],
            },
            "chapters": [
                {"chapter": ch, "scores": {"accuracy_score": 85 + i * 2, "quality_score": 83 + i * 3,
                                           "errors": [] if i else ["REPLACE: 'aunt' → 'grandmother'"]}}
                for i, ch in enumerate(chapters)
            ],
        }
        s["tuning_results"] = output
        upsert_step_cache(sid, "tuning", output, "dev")
        stale = mark_downstream_stale(sid, "tuning")
        _emit_stale(sid, stale)
        push_event(sid, "step_done", {"step": "tuning", "status": "done"})
        return jsonify({"ok": True, "output": output})

    def runner(ctx, s, body):
        from processor.tuning import run_tuning_loop, score_chapters_batch, score_chapter
        from processor.blocking import extract_plaintext_section
        transcript = s.get("plaintext_transcript", "")
        tuning_results = {"main_summary": None, "chapters": []}

        if s.get("main_summary"):
            result = run_tuning_loop(
                ctx,
                summary=s["main_summary"],
                transcript=transcript,
                content_type="main_summary",
                quality_threshold=s["quality_threshold"],
                accuracy_threshold=s["accuracy_threshold"],
                max_retries=s["max_retries"],
                eval_sys_prompt=eval_sys,
                eval_user_prompt=eval_user,
                revision_sys_prompt=rev_sys,
                revision_user_prompt=rev_user,
                primary_source_info=s.get("primary_source_info"),
            )
            tuning_results["main_summary"] = result
            s["main_summary"] = result["summary"]

        if s.get("chapters") and s.get("chapter_breaks"):
            chapter_texts = []
            for i, ch in enumerate(s["chapters"]):
                if i < len(s["chapter_breaks"]):
                    start_idx, end_idx = s["chapter_breaks"][i]
                    ctext = extract_plaintext_section(
                        transcript, s.get("segments") or [], start_idx, end_idx
                    )
                else:
                    ctext = ""
                chapter_texts.append(ctext)

            chapters_with_text = [
                {"chapter": ch, "chapter_text": txt}
                for ch, txt in zip(s["chapters"], chapter_texts)
            ]
            BATCH_THRESHOLD = 15
            batch_results = []
            if len(s["chapters"]) <= BATCH_THRESHOLD:
                batch_results = score_chapters_batch(ctx, chapters_with_text) or []
            if batch_results:
                tuning_results["chapters"] = [
                    {"chapter": ch, "scores": sc}
                    for ch, sc in zip(s["chapters"], batch_results)
                ]
            else:
                # Too many chapters for one call, or the combined call failed:
                # score each chapter on its own (same fallback as batch runs).
                tuning_results["chapters"] = [
                    {"chapter": ch, "scores": score_chapter(ctx, ch, txt)}
                    for ch, txt in zip(s["chapters"], chapter_texts)
                ]

        s["tuning_results"] = tuning_results
        return tuning_results

    return _run_step("tuning", runner, None, body)


@pipeline_bp.route("/api/steps/engagement/run", methods=["POST"])
def api_run_engagement():
    body = request.get_json(silent=True) or {}
    a = _app()
    s = _state()

    if not s.get("steps_enabled", {}).get("engagement", True):
        return jsonify({"error": "Engagement step is disabled"}), 400

    eng_sys = body.get("sys_prompt") or a.load_prompt_file("engagement_system.txt")
    rubric = body.get("rubric") or a.load_prompt_file("engagement_rubric.txt")
    schema_str = body.get("schema") or a.load_prompt_file("engagement_schema.txt")
    s["engagement_sys_prompt"] = eng_sys
    s["engagement_rubric"] = rubric
    s["engagement_schema"] = schema_str

    if not s.get("plaintext_transcript"):
        return jsonify({"error": "No transcript loaded"}), 400

    if a._is_dev_mode():
        import copy
        sid = _sid()
        output = copy.deepcopy(a._DEV_ENGAGEMENT_SCORES)
        s["engagement_scores"] = output
        upsert_step_cache(sid, "engagement", output, "dev")
        stale = mark_downstream_stale(sid, "engagement")
        _emit_stale(sid, stale)
        push_event(sid, "step_done", {"step": "engagement", "status": "done"})
        return jsonify({"ok": True, "output": output})

    srt_path = s.get("srt_path")
    if not srt_path or not os.path.exists(srt_path):
        return jsonify({"error": "SRT file not found — re-upload the interview"}), 400

    def runner(ctx, s, body):
        from processor.engagement import run_engagement_scoring
        with open(srt_path, "r", encoding="utf-8") as f:
            srt_content = f.read()
        pipeline_data = {
            "segments": s.get("segments") or [],
            "plaintext_transcript": s.get("plaintext_transcript", ""),
            "chapter_breaks_preview": s.get("chapter_breaks_preview"),
            "main_summary": s.get("main_summary"),
        }
        result = run_engagement_scoring(
            ctx, srt_content, pipeline_data,
            system_prompt=eng_sys,
            rubric=rubric or None,
            schema_json_text=schema_str or None,
        )
        s["engagement_scores"] = result
        return result

    return _run_step("engagement", runner, None, body)


@pipeline_bp.route("/api/steps/clips/run", methods=["POST"])
def api_run_clips():
    body = request.get_json(silent=True) or {}
    a = _app()
    s = _state()

    if not s.get("steps_enabled", {}).get("clips", True):
        return jsonify({"error": "Clips step is disabled"}), 400

    if not s.get("plaintext_transcript"):
        return jsonify({"error": "No transcript loaded"}), 400

    token_limit = int(body.get("token_limit", s.get("clips_token_limit", 30000)))
    s["clips_token_limit"] = token_limit

    if a._is_dev_mode():
        import copy
        sid = _sid()
        output = copy.deepcopy(a._DEV_CLIPS_DATA)
        s["clips_data"] = output
        upsert_step_cache(sid, "clips", output, "dev")
        stale = mark_downstream_stale(sid, "clips")
        _emit_stale(sid, stale)
        push_event(sid, "step_done", {"step": "clips", "status": "done"})
        return jsonify({"ok": True, "output": output})

    srt_path = s.get("srt_path")
    if not srt_path or not os.path.exists(srt_path):
        return jsonify({"error": "SRT file not found — re-upload the interview"}), 400

    def runner(ctx, s, body):
        from processor.clips import run_clip_extraction
        from app import _assemble_clips_prompt
        with open(srt_path, "r", encoding="utf-8") as f:
            srt_content = f.read()
        sections = s.get("clips_prompt_sections") or {}
        combined = _assemble_clips_prompt(sections)
        interview_name = os.path.basename(srt_path).replace(".srt", "")
        pipeline_data = {
            "segments": s.get("segments") or [],
            "plaintext_transcript": s.get("plaintext_transcript", ""),
            "chapter_breaks_preview": s.get("chapter_breaks_preview"),
            "main_summary": s.get("main_summary"),
            "toc_bundle": s.get("toc_bundle"),
            "interview_name": interview_name,
        }
        result = run_clip_extraction(
            ctx, srt_content, pipeline_data,
            system_prompt=combined,
            token_limit=token_limit,
        )
        s["clips_data"] = result
        return result

    return _run_step("clips", runner, None, body)


@pipeline_bp.route("/api/steps/metadata/update", methods=["POST"])
def api_update_metadata():
    """Merge user edits into interview_metadata without re-running the LLM."""
    body = request.get_json(silent=True) or {}
    s = _state()
    sid = _sid()

    current = s.get("interview_metadata") or {}
    allowed = {"interviewee_name", "interviewer_name", "interview_date",
               "location", "organization", "description", "subjects", "language"}
    for k, v in body.items():
        if k in allowed:
            current[k] = v
    s["interview_metadata"] = current
    upsert_step_cache(sid, "metadata", current, "edited")
    return jsonify({"ok": True, "interview_metadata": current})


@pipeline_bp.route("/api/steps/engagement/update", methods=["POST"])
def api_update_engagement_rubric():
    """Save engagement rubric text to session state without running the LLM."""
    body = request.get_json(silent=True) or {}
    s = _state()
    if "sys" in body:
        s["engagement_sys_prompt"] = body["sys"]
    if "rubric" in body:
        s["engagement_rubric"] = body["rubric"]
    if "schema" in body:
        s["engagement_schema"] = body["schema"]
    return jsonify({"ok": True})


@pipeline_bp.route("/api/steps/clips/sections", methods=["POST"])
def api_update_clips_sections():
    """Save clips prompt sections to session state without running the LLM."""
    body = request.get_json(silent=True) or {}
    sections = body.get("sections", {})
    s = _state()
    existing = s.get("clips_prompt_sections") or {}
    existing.update({k: v for k, v in sections.items() if isinstance(v, str)})
    s["clips_prompt_sections"] = existing
    return jsonify({"ok": True})


# ── Provenance endpoint ────────────────────────────────────────────────

@pipeline_bp.route("/api/steps/<step_id>/provenance", methods=["GET"])
def api_step_provenance(step_id: str):
    provenance = get_step_provenance(_sid(), step_id)
    return jsonify({"provenance": provenance})


# ── Run history + diff endpoints ───────────────────────────────────────

@pipeline_bp.route("/api/runs", methods=["GET"])
def api_list_runs():
    interview_name = request.args.get("interview_name")
    rows = list_runs(_sid(), interview_name)
    return jsonify([dict(r) for r in rows])


@pipeline_bp.route("/api/runs/<int:run_id>", methods=["GET"])
def api_get_run_detail(run_id: int):
    row = get_run(run_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    d = dict(row)
    if d.get("results_json"):
        d["results"] = json.loads(d.pop("results_json"))
    return jsonify(d)


@pipeline_bp.route("/api/runs/<int:id_a>/diff/<int:id_b>", methods=["GET"])
def api_runs_diff(id_a: int, id_b: int):
    run_a = get_run(id_a)
    run_b = get_run(id_b)
    if not run_a or not run_b:
        return jsonify({"error": "one or both runs not found"}), 404

    results_a = json.loads(run_a["results_json"] or "{}")
    results_b = json.loads(run_b["results_json"] or "{}")

    return jsonify({
        "run_a": {"id": id_a, "preset_id": run_a["preset_id"], "preset_version": run_a["preset_version"], "created_at": run_a["created_at"]},
        "run_b": {"id": id_b, "preset_id": run_b["preset_id"], "preset_version": run_b["preset_version"], "created_at": run_b["created_at"]},
        "diff": _diff_runs(results_a, results_b),
    })


def _delta(a_val, b_val) -> dict | None:
    if a_val is None or b_val is None:
        return None
    try:
        a_n = float(a_val)
        b_n = float(b_val)
        delta = round(b_n - a_n, 2)
        direction = "up" if delta > 0 else "down" if delta < 0 else "same"
        return {"a": a_val, "b": b_val, "delta": delta, "direction": direction}
    except (TypeError, ValueError):
        return {"a": a_val, "b": b_val, "changed": a_val != b_val}


def _diff_runs(results_a: dict, results_b: dict) -> dict:
    diff: dict = {}

    # Engagement
    eng_a = results_a.get("engagement") or {}
    eng_b = results_b.get("engagement") or {}
    if eng_a or eng_b:
        eng_diff: dict = {}
        score_a = eng_a.get("overall_score") or {}
        score_b = eng_b.get("overall_score") or {}
        tot_a = score_a.get("total") if isinstance(score_a, dict) else score_a
        tot_b = score_b.get("total") if isinstance(score_b, dict) else score_b
        overall = _delta(tot_a, tot_b)
        if overall:
            eng_diff["overall_score"] = overall
        dims_a = eng_a.get("dimension_scores") or {}
        dims_b = eng_b.get("dimension_scores") or {}
        dim_diff = {}
        for dim in set(dims_a) | set(dims_b):
            cmp = _delta((dims_a.get(dim) or {}).get("score"), (dims_b.get(dim) or {}).get("score"))
            if cmp:
                dim_diff[dim] = cmp
        if dim_diff:
            eng_diff["dimensions"] = dim_diff
        if eng_diff:
            diff["engagement"] = eng_diff

    # Tuning
    tun_a = results_a.get("tuning") or {}
    tun_b = results_b.get("tuning") or {}
    if tun_a or tun_b:
        tun_diff: dict = {}
        main_a = tun_a.get("main_summary") or {}
        main_b = tun_b.get("main_summary") or {}
        scores_a = (main_a.get("scores") or {}) if isinstance(main_a, dict) else {}
        scores_b = (main_b.get("scores") or {}) if isinstance(main_b, dict) else {}
        for k in ("quality", "accuracy"):
            cmp = _delta(scores_a.get(k), scores_b.get(k))
            if cmp:
                tun_diff[f"main_{k}"] = cmp
        ch_cmp = _delta(len(tun_a.get("chapters") or []), len(tun_b.get("chapters") or []))
        if ch_cmp:
            tun_diff["chapter_count"] = ch_cmp
        if tun_diff:
            diff["tuning"] = tun_diff

    # Clips
    clips_a = results_a.get("clips") or {}
    clips_b = results_b.get("clips") or {}
    if clips_a or clips_b:
        clips_diff: dict = {}
        ca = clips_a.get("clips") or []
        cb = clips_b.get("clips") or []
        count_cmp = _delta(len(ca), len(cb))
        if count_cmp:
            clips_diff["clip_count"] = count_cmp

        def _avg_score(clips):
            scores = []
            for c in clips:
                s = c.get("scores") or {}
                ts = s.get("total_score") or s.get("total") if isinstance(s, dict) else None
                if ts is not None:
                    try:
                        scores.append(float(ts))
                    except (TypeError, ValueError):
                        pass
            return round(sum(scores) / len(scores), 1) if scores else None

        avg_cmp = _delta(_avg_score(ca), _avg_score(cb))
        if avg_cmp:
            clips_diff["avg_score"] = avg_cmp
        if clips_diff:
            diff["clips"] = clips_diff

    # Summarization
    sum_a = results_a.get("summarization") or {}
    sum_b = results_b.get("summarization") or {}
    if sum_a or sum_b:
        main_a = sum_a.get("main") or {}
        main_b = sum_b.get("main") or {}
        txt_a = main_a.get("summary") if isinstance(main_a, dict) else None
        txt_b = main_b.get("summary") if isinstance(main_b, dict) else None
        diff["summarization"] = {
            "summary_changed": txt_a != txt_b,
            "key_themes_a": (main_a.get("key_themes") or []) if isinstance(main_a, dict) else [],
            "key_themes_b": (main_b.get("key_themes") or []) if isinstance(main_b, dict) else [],
        }

    return diff


# ── Benchmark endpoints ────────────────────────────────────────────────

@pipeline_bp.route("/api/steps/<step_id>/benchmark", methods=["POST"])
def api_save_benchmark(step_id: str):
    body = request.get_json(silent=True) or {}
    interview_name = (body.get("interview_name") or "").strip()
    notes = (body.get("notes") or "").strip()
    if not interview_name:
        return jsonify({"error": "interview_name is required"}), 400

    sid = _sid()
    row = get_step_cache(sid, step_id)
    if row and row["output_json"]:
        output = json.loads(row["output_json"])
    else:
        output = _get_in_memory_output(step_id)
    if output is None:
        return jsonify({"error": "No output available to save as benchmark"}), 400

    benchmark_id = save_benchmark(sid, interview_name, step_id, output, notes)
    return jsonify({"ok": True, "id": benchmark_id})


@pipeline_bp.route("/api/steps/<step_id>/benchmark", methods=["GET"])
def api_get_benchmark(step_id: str):
    interview_name = request.args.get("interview_name", "").strip()
    if not interview_name:
        return jsonify({"benchmark": None})
    row = get_benchmark(_sid(), interview_name, step_id)
    if not row:
        return jsonify({"benchmark": None})
    return jsonify({"benchmark": {"id": row["id"], "created_at": row["created_at"], "notes": row["notes"]}})


@pipeline_bp.route("/api/benchmark/<int:benchmark_id>", methods=["DELETE"])
def api_delete_benchmark(benchmark_id: int):
    delete_benchmark(benchmark_id)
    return jsonify({"ok": True})


@pipeline_bp.route("/api/steps/<step_id>/agreement", methods=["GET"])
def api_step_agreement(step_id: str):
    interview_name = request.args.get("interview_name", "").strip()
    if not interview_name:
        return jsonify({"agreement": None, "reason": "interview_name required"})

    sid = _sid()
    benchmark_row = get_benchmark(sid, interview_name, step_id)
    if not benchmark_row:
        return jsonify({"agreement": None, "reason": "No benchmark set for this step"})

    benchmark_output = json.loads(benchmark_row["output_json"])

    cache_row = get_step_cache(sid, step_id)
    if cache_row and cache_row["output_json"]:
        current_output = json.loads(cache_row["output_json"])
    else:
        current_output = _get_in_memory_output(step_id)
    if current_output is None:
        return jsonify({"agreement": None, "reason": "No current output to compare"})

    from api.agreement import compute_agreement
    result = compute_agreement(step_id, benchmark_output, current_output)
    return jsonify({"agreement": result, "benchmark_at": benchmark_row["created_at"]})
