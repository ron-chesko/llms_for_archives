"""
Collection profile API — which collection the session is processing, and
creating, editing and approving collection profiles.

Endpoints:
  GET    /api/profiles                  — all profiles (slug, name, status, source)
  POST   /api/profiles                  — {"name", "copy_from"} create a draft copy of a profile
  GET    /api/profiles/<slug>           — one profile with its vocabulary terms and problems
  PUT    /api/profiles/<slug>           — {"profile": {...}, "vocabulary_terms": [...]} save (back to draft)
  POST   /api/profiles/<slug>/approve   — {"approved_by"} approve, refused while problems remain
  DELETE /api/profiles/<slug>           — delete a profile created in the app
  GET    /api/session/profile           — the session's current profile slug
  POST   /api/session/profile           — {"slug": "..."} switch the session's profile

A profile must be approved before it can run a batch; drafts can be used to
test single interviews in the Tune workspace.
"""

import os
import re

from flask import Blueprint, request, jsonify

from db import (
    list_profiles, get_profile, get_profile_record, list_vocab_terms,
    save_profile, approve_profile, delete_profile,
)
from processor.profiles import (
    CollectionProfile, DEFAULT_PROFILE_SLUG, builtin_slugs, check_profile,
)

profiles_bp = Blueprint("profiles", __name__)

# Fields the editor may change. slug, status, facts and keyword_source are managed elsewhere.
_LOCKED_FIELDS = {"slug", "status", "facts_file", "facts", "keyword_source", "vocabulary"}


def _app():
    import app as _a
    return _a


def _prompt_texts() -> dict:
    """Default prompt templates (and the tuning rubric) the profile fills in."""
    a = _app()
    texts = {}
    prompts_dir = a._find_path("processor_prompts")
    if prompts_dir and os.path.isdir(prompts_dir):
        for fname in sorted(os.listdir(prompts_dir)):
            # clips_system.txt is the old single-file clip prompt; the pipeline now
            # assembles clips_01..07 instead (processor/clips.py PROMPT_SECTIONS).
            if fname.endswith(".txt") and fname != "clips_system.txt":
                with open(os.path.join(prompts_dir, fname), encoding="utf-8") as f:
                    texts[fname[:-4]] = f.read()
    rubric = a._find_path("StandardizedRubric_1.md")
    if rubric and os.path.isfile(rubric):
        with open(rubric, encoding="utf-8") as f:
            texts["tuning rubric"] = f.read()
    return texts


def _profile_payload(slug: str) -> dict | None:
    profile = get_profile(slug)
    record = get_profile_record(slug)
    if not profile or not record:
        return None
    data = profile.to_dict()
    data.pop("vocabulary", None)
    return {
        "profile": data,
        "record": record,
        "vocabulary_terms": list_vocab_terms(slug),
        "problems": check_profile(profile, _prompt_texts()),
        "is_builtin": slug in builtin_slugs(),
        "is_default": slug == DEFAULT_PROFILE_SLUG,
    }


def _forget_cached_context() -> None:
    """The next pipeline step rebuilds its context, so it sees the saved profile."""
    _app().state["processor"] = None


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "collection"
    slug, n = base, 2
    while get_profile_record(slug):
        slug, n = f"{base}_{n}", n + 1
    return slug


# ── Profiles ───────────────────────────────────────────────────────────

@profiles_bp.route("/api/profiles", methods=["GET"])
def api_list_profiles():
    return jsonify({"profiles": list_profiles()})


@profiles_bp.route("/api/profiles", methods=["POST"])
def api_create_profile():
    body = request.get_json(silent=True) or {}
    name = (body.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Give the new collection a name."}), 400
    source = get_profile((body.get("copy_from") or DEFAULT_PROFILE_SLUG).strip())
    if not source:
        return jsonify({"error": "The profile to copy from was not found."}), 400

    data = source.to_dict()
    data.update(slug=_slugify(name), name=name, status="draft",
                description=(body.get("description") or "").strip(),
                keyword_source="profile", facts_file=None, facts={})
    terms = [
        {"term": t["term"], "definition": t["definition"], "status": t["status"], "source": t["source"]}
        for t in list_vocab_terms(source.slug)
    ]
    profile = CollectionProfile.from_dict(data)
    save_profile(profile, terms)
    return jsonify(_profile_payload(profile.slug)), 201


@profiles_bp.route("/api/profiles/<slug>", methods=["GET"])
def api_get_profile(slug: str):
    payload = _profile_payload(slug)
    if not payload:
        return jsonify({"error": "not found"}), 404
    return jsonify(payload)


@profiles_bp.route("/api/profiles/<slug>", methods=["PUT"])
def api_update_profile(slug: str):
    existing = get_profile(slug)
    if not existing:
        return jsonify({"error": "not found"}), 404
    body = request.get_json(silent=True) or {}
    edits = body.get("profile") or {}
    if not isinstance(edits, dict):
        return jsonify({"error": "profile must be an object"}), 400

    data = existing.to_dict()
    for key, value in edits.items():
        if key in CollectionProfile.__dataclass_fields__ and key not in _LOCKED_FIELDS:
            data[key] = value
    try:
        data["broad_terms"] = {
            str(k).strip().lower(): min(1.0, max(0.0, float(v)))
            for k, v in (data.get("broad_terms") or {}).items() if str(k).strip()
        }
        for list_key in ("topics", "clip_example_events", "clip_example_keywords",
                         "broad_substrings", "broad_terms_examples"):
            data[list_key] = [str(x).strip() for x in (data.get(list_key) or []) if str(x).strip()]
        data["events"] = [
            {"name": str(e.get("name", "")).strip(), "date": str(e.get("date", "")).strip(),
             "period": str(e.get("period", "")).strip()}
            for e in (data.get("events") or [])
        ]
        profile = CollectionProfile.from_dict(data)
    except (TypeError, ValueError, AttributeError) as exc:
        return jsonify({"error": f"Some fields have the wrong shape: {exc}"}), 400

    terms = body.get("vocabulary_terms")
    if terms is not None and not isinstance(terms, list):
        return jsonify({"error": "vocabulary_terms must be a list"}), 400
    save_profile(profile, terms)
    _forget_cached_context()
    return jsonify(_profile_payload(slug))


@profiles_bp.route("/api/profiles/<slug>/approve", methods=["POST"])
def api_approve_profile(slug: str):
    payload = _profile_payload(slug)
    if not payload:
        return jsonify({"error": "not found"}), 404
    if payload["problems"]:
        return jsonify({
            "error": "Fix the problems listed before approving this collection.",
            "problems": payload["problems"],
        }), 400
    approved_by = ((request.get_json(silent=True) or {}).get("approved_by") or "").strip() or "app user"
    approve_profile(slug, approved_by[:80])
    _forget_cached_context()
    return jsonify(_profile_payload(slug))


@profiles_bp.route("/api/profiles/<slug>", methods=["DELETE"])
def api_delete_profile(slug: str):
    if not get_profile_record(slug):
        return jsonify({"error": "not found"}), 404
    if slug in builtin_slugs():
        return jsonify({"error": "Built-in collections can't be deleted."}), 400
    delete_profile(slug)
    _forget_cached_context()
    return jsonify({"ok": True})


# ── Session's current profile ──────────────────────────────────────────

@profiles_bp.route("/api/session/profile", methods=["GET"])
def api_get_session_profile():
    slug = _app().current_profile_slug()
    record = get_profile_record(slug)
    return jsonify({
        "slug": slug,
        "name": record["name"] if record else slug,
        "status": record["status"] if record else "unknown",
    })


@profiles_bp.route("/api/session/profile", methods=["POST"])
def api_set_session_profile():
    slug = (request.get_json(silent=True) or {}).get("slug", "").strip()
    if not slug or not get_profile(slug):
        return jsonify({"error": f"unknown profile '{slug}'"}), 400
    _app().set_current_profile(slug)
    return jsonify({"ok": True, "slug": slug})
