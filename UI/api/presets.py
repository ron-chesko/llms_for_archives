"""
Preset API — save, load, list, and delete named settings snapshots.
"""

import json
from flask import Blueprint, request, jsonify

from db import (
    list_presets, list_preset_names, list_preset_versions,
    save_preset, get_preset, delete_preset,
)

presets_bp = Blueprint("presets", __name__)


def _app():
    import app as _a
    return _a


# ── Helpers ────────────────────────────────────────────────────────────

def _sid():
    return _app()._get_session_id()


def _row_to_dict(row) -> dict:
    return {k: row[k] for k in row.keys()}


def _mask_api_key(settings: dict) -> dict:
    """Return a copy of settings with api_key masked."""
    out = dict(settings)
    if "api_key" in out:
        out["api_key"] = "***"
    return out


# ── Routes ─────────────────────────────────────────────────────────────

@presets_bp.route("/api/presets", methods=["GET"])
def api_list_presets():
    rows = list_presets(_sid())
    return jsonify([_row_to_dict(r) for r in rows])


@presets_bp.route("/api/presets", methods=["POST"])
def api_save_preset():
    body = request.get_json(silent=True) or {}
    name = (body.get("name") or "").strip()
    notes = (body.get("notes") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400

    a = _app()
    settings = a._capture_batch_params()
    preset_id = save_preset(_sid(), name, settings, notes)
    row = get_preset(preset_id)
    return jsonify(_row_to_dict(row)), 201


@presets_bp.route("/api/presets/names", methods=["GET"])
def api_list_preset_names():
    return jsonify(list_preset_names(_sid()))


@presets_bp.route("/api/presets/<name>/versions", methods=["GET"])
def api_list_preset_versions(name: str):
    rows = list_preset_versions(_sid(), name)
    return jsonify([
        {"id": r["id"], "version": r["version"], "notes": r["notes"], "created_at": r["created_at"]}
        for r in rows
    ])


@presets_bp.route("/api/presets/<int:preset_id>", methods=["GET"])
def api_get_preset(preset_id: int):
    row = get_preset(preset_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    d = _row_to_dict(row)
    d["settings"] = _mask_api_key(json.loads(d.pop("settings_json")))
    return jsonify(d)


_PRESET_FIELD_MAP = {
    "block_size": "block_size",
    "labeling_sys_prompt": "labeling_sys_prompt",
    "labeling_user_prompt": "labeling_user_prompt",
    "chapterization_sys_prompt": "chapterization_sys_prompt",
    "chapterization_user_prompt": "chapterization_user_prompt",
    "main_summary_sys_prompt": "main_summary_sys_prompt",
    "main_summary_user_prompt": "main_summary_user_prompt",
    "chapter_sys_prompt": "chapter_sys_prompt",
    "chapter_user_prompt": "chapter_user_prompt",
    "questions_sys_prompt": "questions_sys_prompt",
    "questions_user_prompt": "questions_user_prompt",
    "questions_rewrite_sys_prompt": "questions_rewrite_sys_prompt",
    "questions_rewrite_user_prompt": "questions_rewrite_user_prompt",
    "questions_context_max_rows": "questions_context_max_rows",
    "questions_context_before_chars": "questions_context_before_chars",
    "questions_context_after_chars": "questions_context_after_chars",
    "question_placement": "question_placement",
    "eval_sys_prompt": "eval_sys_prompt",
    "eval_user_prompt": "eval_user_prompt",
    "revision_sys_prompt": "revision_sys_prompt",
    "revision_user_prompt": "revision_user_prompt",
    "quality_threshold": "quality_threshold",
    "accuracy_threshold": "accuracy_threshold",
    "max_retries": "max_retries",
    "engagement_sys_prompt": "engagement_sys_prompt",
    "engagement_rubric": "engagement_rubric",
    "engagement_schema": "engagement_schema",
    "clips_token_limit": "clips_token_limit",
    "steps_enabled": "steps_enabled",
    "llm_model": "llm_model",
}


def _apply_settings_to_state(settings: dict) -> None:
    a = _app()
    s = a.state
    previous_model = s.get("llm_model")
    for preset_key, state_key in _PRESET_FIELD_MAP.items():
        if preset_key in settings:
            s[state_key] = settings[preset_key]
    if s.get("llm_model") != previous_model:
        s["processor"] = None   # rebuild the model client for the preset's model
    # Presets saved before collection profiles existed have no profile_slug; keep the session's.
    if settings.get("profile_slug"):
        a.set_current_profile(settings["profile_slug"])


@presets_bp.route("/api/presets/<int:preset_id>/load", methods=["POST"])
def api_load_preset(preset_id: int):
    """Copy preset settings into the current session state."""
    row = get_preset(preset_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    _apply_settings_to_state(json.loads(row["settings_json"]))
    return jsonify({"ok": True, "preset_id": preset_id, "name": row["name"]})


@presets_bp.route("/api/presets/<int:preset_id>/restore", methods=["POST"])
def api_restore_preset(preset_id: int):
    """Create a new version from an old one and load it into session state."""
    old_row = get_preset(preset_id)
    if not old_row:
        return jsonify({"error": "not found"}), 404

    settings = json.loads(old_row["settings_json"])
    new_id = save_preset(_sid(), old_row["name"], settings, f"Restored from v{old_row['version']}")
    _apply_settings_to_state(settings)

    new_row = get_preset(new_id)
    return jsonify({
        "ok": True,
        "new_id": new_id,
        "new_version": new_row["version"],
        "name": old_row["name"],
    })


@presets_bp.route("/api/presets/<int:preset_id>", methods=["DELETE"])
def api_delete_preset(preset_id: int):
    if not get_preset(preset_id):
        return jsonify({"error": "not found"}), 404
    delete_preset(preset_id)
    return jsonify({"ok": True})
