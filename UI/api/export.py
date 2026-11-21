"""
Export route layer — delegates to the format registry in api/exporters/.

Endpoints:
  GET  /api/export/formats             — all registered formats + per-format availability
  GET  /api/export/download/<name>     — stream a download for the named format
  GET  /api/export/settings            — load saved export defaults
  PUT  /api/export/settings            — save export defaults
"""

import json
import os

from flask import Blueprint, Response, jsonify, request

# Importing the package triggers registration of all built-in formats.
import api.exporters as _exporters  # noqa: F401

export_bp = Blueprint("export", __name__)


# ── App helpers ────────────────────────────────────────────────────────

def _sid():
    import app as _a
    return _a._get_session_id()


def _state():
    import app as _a
    return _a.state


def _build_data_dict(sid: str, s: dict) -> dict:
    """Assemble the normalised data dict that all exporters consume."""
    from db import get_step_cache

    def _load(step_name):
        row = get_step_cache(sid, step_name)
        if row and row["output_json"]:
            return json.loads(row["output_json"])
        return None

    metadata = _load("metadata") or {}
    summarization = _load("summarization") or {}
    chapters = summarization.get("chapters") or s.get("chapters") or []
    clips_data = _load("clips") or s.get("clips_data") or {}
    engagement = _load("engagement") or s.get("engagement_scores") or {}
    segments = s.get("segments") or []
    media_url = s.get("youtube_url") or s.get("streaming_url") or ""

    interview_name = os.path.splitext(
        os.path.basename(s.get("srt_path") or "interview.srt")
    )[0]

    return {
        "interview_name": interview_name,
        "metadata": metadata,
        "chapters": chapters,
        "clips_data": clips_data,
        "engagement": engagement,
        "segments": segments,
        "media_url": media_url,
        "host": (
            "youtube" if "youtube" in media_url or "youtu.be" in media_url
            else "other" if media_url
            else ""
        ),
    }


def _availability(data: dict) -> dict[str, bool]:
    return {
        "summarization": bool(data.get("chapters")),
        "clips": bool((data.get("clips_data") or {}).get("clips")),
        "engagement": bool(data.get("engagement")),
    }


# ── Format registry endpoints ──────────────────────────────────────────

@export_bp.route("/api/export/formats", methods=["GET"])
def api_export_formats():
    """Return all registered formats annotated with availability for the current session."""
    from api.exporters import get_formats, get_exporter
    sid = _sid()
    s = _state()
    data = _build_data_dict(sid, s)
    avail = _availability(data)

    formats = []
    for fmt in get_formats():
        exporter = get_exporter(fmt["name"])
        formats.append({
            **fmt,
            "available": exporter.can_export(avail) if exporter else False,
        })
    return jsonify(formats)


@export_bp.route("/api/export/download/<name>", methods=["GET"])
def api_export_download(name: str):
    """Download a single export identified by its registry name."""
    from api.exporters import get_exporter
    from db import get_export_settings

    exporter = get_exporter(name)
    if exporter is None:
        return jsonify({"error": f"Unknown export format: {name!r}"}), 400

    sid = _sid()
    s = _state()
    data = _build_data_dict(sid, s)
    avail = _availability(data)

    if not exporter.can_export(avail):
        missing = [r for r in exporter.requires if not avail.get(r)]
        return jsonify({"error": f"Required steps not complete: {', '.join(missing)}"}), 400

    defaults = get_export_settings(sid)
    content = exporter.build(data, defaults)

    interview_name = data.get("interview_name", "export")
    filename = f"{interview_name}_{name}.{exporter.extension}"

    return Response(
        content,
        mimetype=exporter.mimetype,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Export settings endpoints ──────────────────────────────────────────

@export_bp.route("/api/export/settings", methods=["GET"])
def api_export_settings_get():
    from db import get_export_settings
    return jsonify(get_export_settings(_sid()))


@export_bp.route("/api/export/settings", methods=["PUT"])
def api_export_settings_put():
    from db import save_export_settings
    body = request.get_json(silent=True) or {}
    save_export_settings(_sid(), body)
    return jsonify({"ok": True})


# ── Legacy availability check (kept for any external callers) ──────────

@export_bp.route("/api/export/available", methods=["GET"])
def api_export_available():
    """Backward-compatible availability check — prefer /api/export/formats."""
    sid = _sid()
    s = _state()
    data = _build_data_dict(sid, s)
    avail = _availability(data)
    has_chapters = avail["summarization"]
    has_clips = avail["clips"]
    return jsonify({
        "interview_loaded": bool(s.get("srt_path")),
        "ohms_chapters": has_chapters,
        "ohms_clips": has_clips,
        "ohms_both": has_chapters and has_clips,
        "csv_chapters": has_chapters,
        "csv_clips": has_clips,
        "csv_engagement": avail["engagement"],
    })
