"""
SQLite persistence layer — presets, runs, step cache.

Ephemeral per-request state stays in _SESSION_STATES (app.py).
This module owns anything that must survive a server restart.
"""

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

_DB_PATH = Path(os.environ.get('DATABASE_PATH', Path(__file__).parent / 'ccr.db'))

STEP_ORDER = [
    "metadata",
    "upload",
    "labeling",
    "toc",
    "chapterization",
    "summarization",
    "questions",
    "tuning",
    "engagement",
    "clips",
    "results",
]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS presets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    settings_json TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    job_id TEXT,
    preset_id INTEGER,
    preset_version INTEGER,
    interview_name TEXT NOT NULL,
    results_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS step_cache (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    step_name TEXT NOT NULL,
    output_json TEXT,
    settings_hash TEXT,
    is_stale INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    UNIQUE(session_id, step_name)
);

CREATE TABLE IF NOT EXISTS batch_jobs (
    id          TEXT PRIMARY KEY,
    session_id  TEXT NOT NULL,
    preset_snapshot_json TEXT NOT NULL,
    total       INTEGER NOT NULL,
    completed   INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'running',
    created_at  TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS batch_interviews (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id          TEXT NOT NULL,
    interview_name  TEXT NOT NULL,
    step_name       TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending',
    error_text      TEXT,
    started_at      TEXT,
    finished_at     TEXT
);

CREATE TABLE IF NOT EXISTS benchmarks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      TEXT NOT NULL,
    interview_name  TEXT NOT NULL,
    step_name       TEXT NOT NULL,
    output_json     TEXT NOT NULL,
    notes           TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    UNIQUE(session_id, interview_name, step_name)
);

CREATE TABLE IF NOT EXISTS export_settings (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT NOT NULL UNIQUE,
    settings_json TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    doc_type   TEXT NOT NULL DEFAULT 'interview',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS collection_profiles (
    slug         TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'draft',
    profile_json TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    approved_at  TEXT,
    approved_by  TEXT
);

CREATE TABLE IF NOT EXISTS vocab_terms (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_slug TEXT NOT NULL REFERENCES collection_profiles(slug) ON DELETE CASCADE,
    term         TEXT NOT NULL,
    definition   TEXT NOT NULL DEFAULT '',
    source       TEXT NOT NULL DEFAULT 'user',
    status       TEXT NOT NULL DEFAULT 'proposed',
    created_at   TEXT NOT NULL,
    UNIQUE(profile_slug, term)
);
"""


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_DB_PATH), detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    with get_db() as conn:
        conn.executescript(_SCHEMA)
        # Migrations for columns added after initial schema
        _run_migrations(conn)
        _seed_builtin_profiles(conn)


def _run_migrations(conn: sqlite3.Connection) -> None:
    """Apply incremental schema changes that can't be expressed as CREATE TABLE IF NOT EXISTS."""
    runs_cols = {row[1] for row in conn.execute("PRAGMA table_info(runs)")}
    if "job_id" not in runs_cols:
        conn.execute("ALTER TABLE runs ADD COLUMN job_id TEXT")

    cache_cols = {row[1] for row in conn.execute("PRAGMA table_info(step_cache)")}
    if "provenance_json" not in cache_cols:
        conn.execute("ALTER TABLE step_cache ADD COLUMN provenance_json TEXT")

    batch_cols = {row[1] for row in conn.execute("PRAGMA table_info(batch_jobs)")}
    if "preset_id" not in batch_cols:
        conn.execute("ALTER TABLE batch_jobs ADD COLUMN preset_id TEXT")

    # Rename gold_standards → benchmarks for existing databases
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "gold_standards" in tables and "benchmarks" not in tables:
        conn.execute("ALTER TABLE gold_standards RENAME TO benchmarks")

    session_cols = {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}
    if "profile_slug" not in session_cols:
        conn.execute("ALTER TABLE sessions ADD COLUMN profile_slug TEXT")

    # source: 'built-in' rows follow their JSON seed; 'app' rows were created or edited in the app.
    profile_cols = {row[1] for row in conn.execute("PRAGMA table_info(collection_profiles)")}
    if "source" not in profile_cols:
        conn.execute("ALTER TABLE collection_profiles ADD COLUMN source TEXT NOT NULL DEFAULT 'app'")
        conn.execute("UPDATE collection_profiles SET source='built-in' WHERE approved_by='built-in'")


def _seed_builtin_profiles(conn: sqlite3.Connection) -> None:
    """Insert built-in profiles (processor/profiles/*.json) into the database.

    A row still marked source='built-in' (never edited or approved in the app)
    is refreshed from its JSON, so changes shipped in the JSON reach existing
    databases. Once someone edits or approves a profile in the app its row
    becomes source='app' and is never overwritten.

    The JSON's vocabulary goes into vocab_terms (source='built-in', in use).
    """
    from processor.profiles import builtin_slugs, load_builtin
    existing = {
        row["slug"]: row["source"]
        for row in conn.execute("SELECT slug, source FROM collection_profiles")
    }
    for slug in builtin_slugs():
        profile = load_builtin(slug)
        data = profile.to_dict()
        vocabulary = data.pop("vocabulary", [])
        profile_json = json.dumps(data, ensure_ascii=False)
        if slug in existing:
            if existing[slug] != "built-in":
                continue
            conn.execute(
                "UPDATE collection_profiles SET name=?, status=?, profile_json=? WHERE slug=?",
                (profile.name, profile.status, profile_json, slug),
            )
        else:
            now = _now()
            conn.execute(
                """
                INSERT INTO collection_profiles
                    (slug, name, status, profile_json, created_at, updated_at, approved_at, approved_by, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'built-in')
                """,
                (
                    profile.slug, profile.name, profile.status, profile_json, now, now,
                    now if profile.status == "approved" else None,
                    "built-in" if profile.status == "approved" else None,
                ),
            )
        conn.execute("DELETE FROM vocab_terms WHERE profile_slug=? AND source='built-in'", (slug,))
        for v in vocabulary:
            conn.execute(
                """
                INSERT OR IGNORE INTO vocab_terms (profile_slug, term, definition, source, status, created_at)
                VALUES (?, ?, ?, 'built-in', 'approved', ?)
                """,
                (slug, v["term"], v.get("definition", ""), _now()),
            )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── Step cache ─────────────────────────────────────────────────────────

def settings_hash(settings: dict) -> str:
    payload = json.dumps(settings, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def upsert_step_cache(
    session_id: str,
    step_name: str,
    output: dict | list,
    s_hash: str = "",
    provenance: dict | None = None,
) -> None:
    provenance_json = json.dumps(provenance, default=str) if provenance else None
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO step_cache (session_id, step_name, output_json, settings_hash, is_stale, updated_at, provenance_json)
            VALUES (?, ?, ?, ?, 0, ?, ?)
            ON CONFLICT(session_id, step_name) DO UPDATE SET
                output_json    = excluded.output_json,
                settings_hash  = excluded.settings_hash,
                is_stale       = 0,
                updated_at     = excluded.updated_at,
                provenance_json = excluded.provenance_json
            """,
            (session_id, step_name, json.dumps(output, default=str), s_hash, _now(), provenance_json),
        )


def get_step_cache(session_id: str, step_name: str) -> sqlite3.Row | None:
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM step_cache WHERE session_id=? AND step_name=?",
            (session_id, step_name),
        ).fetchone()


def mark_downstream_stale(session_id: str, step_name: str) -> list[str]:
    """Mark all steps after step_name as stale. Returns the list of stale step names."""
    try:
        pivot = STEP_ORDER.index(step_name)
    except ValueError:
        return []
    downstream = STEP_ORDER[pivot + 1:]
    if not downstream:
        return []
    placeholders = ",".join("?" * len(downstream))
    with get_db() as conn:
        conn.execute(
            f"UPDATE step_cache SET is_stale=1, updated_at=? "
            f"WHERE session_id=? AND step_name IN ({placeholders})",
            [_now(), session_id, *downstream],
        )
    return downstream


def get_session_doc_type(session_id: str) -> str:
    with get_db() as conn:
        row = conn.execute(
            "SELECT doc_type FROM sessions WHERE session_id=?", (session_id,)
        ).fetchone()
    return row["doc_type"] if row else "interview"


def set_session_doc_type(session_id: str, doc_type: str) -> None:
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO sessions (session_id, doc_type, created_at, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                doc_type   = excluded.doc_type,
                updated_at = excluded.updated_at
            """,
            (session_id, doc_type, _now(), _now()),
        )


# ── Collection profiles ────────────────────────────────────────────────

def get_session_profile_slug(session_id: str) -> str:
    from processor.profiles import DEFAULT_PROFILE_SLUG
    with get_db() as conn:
        row = conn.execute(
            "SELECT profile_slug FROM sessions WHERE session_id=?", (session_id,)
        ).fetchone()
    return (row["profile_slug"] if row else None) or DEFAULT_PROFILE_SLUG


def set_session_profile_slug(session_id: str, profile_slug: str) -> None:
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO sessions (session_id, profile_slug, created_at, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                profile_slug = excluded.profile_slug,
                updated_at   = excluded.updated_at
            """,
            (session_id, profile_slug, _now(), _now()),
        )


def list_profiles() -> list[dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT slug, name, status, source, updated_at, approved_at, approved_by "
            "FROM collection_profiles ORDER BY name"
        ).fetchall()
    return [dict(r) for r in rows]


def get_profile_record(slug: str) -> dict | None:
    """Row metadata for a profile (status, source, approval) without the profile body."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT slug, name, status, source, created_at, updated_at, approved_at, approved_by "
            "FROM collection_profiles WHERE slug=?",
            (slug,),
        ).fetchone()
    return dict(row) if row else None


def get_profile(slug: str):
    """Return a CollectionProfile with the vocabulary terms in use, or None.

    Vocabulary lives in vocab_terms: terms with status 'approved' are in use,
    'proposed' ones are suggestions waiting for review. A profile with no
    vocab_terms rows at all keeps whatever list its profile_json carries.
    """
    from processor.profiles import CollectionProfile, VocabTerm
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM collection_profiles WHERE slug=?", (slug,)
        ).fetchone()
        if not row:
            return None
        terms = conn.execute(
            "SELECT term, definition, status FROM vocab_terms WHERE profile_slug=? ORDER BY term COLLATE NOCASE",
            (slug,),
        ).fetchall()
    profile = CollectionProfile.from_dict(json.loads(row["profile_json"]))
    profile.status = row["status"]
    if terms:
        profile.vocabulary = [VocabTerm(t["term"], t["definition"]) for t in terms if t["status"] == "approved"]
    return profile


def save_profile(profile, vocab_terms: list[dict] | None = None) -> None:
    """Insert or update a profile edited in the app. Saving sends it back to draft.

    vocab_terms, when given, replaces the profile's vocabulary rows:
    [{"term", "definition", "status": "approved"|"proposed", "source"}].
    """
    data = profile.to_dict()
    data.pop("vocabulary", None)   # stored in vocab_terms
    data["status"] = "draft"
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO collection_profiles (slug, name, status, profile_json, created_at, updated_at, source)
            VALUES (?, ?, 'draft', ?, ?, ?, 'app')
            ON CONFLICT(slug) DO UPDATE SET
                name         = excluded.name,
                status       = 'draft',
                profile_json = excluded.profile_json,
                updated_at   = excluded.updated_at,
                approved_at  = NULL,
                approved_by  = NULL,
                source       = 'app'
            """,
            (profile.slug, profile.name, json.dumps(data, ensure_ascii=False), _now(), _now()),
        )
        if vocab_terms is not None:
            conn.execute("DELETE FROM vocab_terms WHERE profile_slug=?", (profile.slug,))
            seen = set()
            for t in vocab_terms:
                term = (t.get("term") or "").strip()
                if not term or term.lower() in seen:
                    continue
                seen.add(term.lower())
                conn.execute(
                    """
                    INSERT INTO vocab_terms (profile_slug, term, definition, source, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        profile.slug, term, (t.get("definition") or "").strip(),
                        t.get("source") or "user",
                        "proposed" if t.get("status") == "proposed" else "approved",
                        _now(),
                    ),
                )


def approve_profile(slug: str, approved_by: str) -> None:
    """Mark a profile approved. The row becomes source='app' so the JSON seed no longer overwrites it."""
    with get_db() as conn:
        conn.execute(
            "UPDATE collection_profiles SET status='approved', approved_at=?, approved_by=?, source='app' WHERE slug=?",
            (_now(), approved_by, slug),
        )


def delete_profile(slug: str) -> None:
    with get_db() as conn:
        conn.execute("DELETE FROM vocab_terms WHERE profile_slug=?", (slug,))
        conn.execute("DELETE FROM collection_profiles WHERE slug=?", (slug,))
        conn.execute("UPDATE sessions SET profile_slug=NULL WHERE profile_slug=?", (slug,))


def list_vocab_terms(profile_slug: str) -> list[dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, term, definition, source, status FROM vocab_terms WHERE profile_slug=? ORDER BY term",
            (profile_slug,),
        ).fetchall()
    return [dict(r) for r in rows]


def upsert_vocab_term(
    profile_slug: str, term: str, definition: str = "", source: str = "user", status: str = "proposed"
) -> None:
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO vocab_terms (profile_slug, term, definition, source, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(profile_slug, term) DO UPDATE SET
                definition = excluded.definition,
                status     = excluded.status
            """,
            (profile_slug, term.strip(), definition, source, status, _now()),
        )


def clear_step_cache(session_id: str) -> None:
    with get_db() as conn:
        conn.execute("DELETE FROM step_cache WHERE session_id=?", (session_id,))


def get_all_step_statuses(session_id: str) -> dict[str, dict]:
    """Return {step_name: {output_json, is_stale, settings_hash, updated_at}} for all cached steps."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM step_cache WHERE session_id=?", (session_id,)
        ).fetchall()
    return {
        row["step_name"]: {
            "is_stale": bool(row["is_stale"]),
            "settings_hash": row["settings_hash"],
            "updated_at": row["updated_at"],
            "has_output": row["output_json"] is not None,
        }
        for row in rows
    }


# ── Presets ────────────────────────────────────────────────────────────

def list_presets(user_id: str) -> list[sqlite3.Row]:
    with get_db() as conn:
        return conn.execute(
            "SELECT id, name, version, notes, created_at FROM presets WHERE user_id=? ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()


def list_preset_names(user_id: str) -> list[dict]:
    """Return one entry per distinct preset name, with the latest version info."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT name,
                   MAX(version)    AS latest_version,
                   MAX(id)         AS latest_id,
                   MAX(created_at) AS latest_at
            FROM presets
            WHERE user_id=?
            GROUP BY name
            ORDER BY MAX(created_at) DESC
            """,
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def list_preset_versions(user_id: str, name: str) -> list[sqlite3.Row]:
    """Return all versions of a named preset, newest first."""
    with get_db() as conn:
        return conn.execute(
            "SELECT id, version, notes, created_at FROM presets WHERE user_id=? AND name=? ORDER BY version DESC",
            (user_id, name),
        ).fetchall()


def _without_secrets(settings: dict) -> dict:
    """Copy of settings without API keys. Keys live only in the browser session's memory;
    ccr.db is tracked in git, so nothing secret may be written to it."""
    return {k: v for k, v in settings.items() if k != "api_key"}


def save_preset(user_id: str, name: str, settings: dict, notes: str = "") -> int:
    settings_json = json.dumps(_without_secrets(settings), default=str)
    with get_db() as conn:
        row = conn.execute(
            "SELECT MAX(version) FROM presets WHERE user_id=? AND name=?",
            (user_id, name),
        ).fetchone()
        next_version = (row[0] or 0) + 1
        cur = conn.execute(
            "INSERT INTO presets (user_id, name, version, settings_json, notes, created_at) VALUES (?,?,?,?,?,?)",
            (user_id, name, next_version, settings_json, notes, _now()),
        )
        return cur.lastrowid


def get_preset(preset_id: int) -> sqlite3.Row | None:
    with get_db() as conn:
        return conn.execute("SELECT * FROM presets WHERE id=?", (preset_id,)).fetchone()


def delete_preset(preset_id: int) -> None:
    with get_db() as conn:
        conn.execute("DELETE FROM presets WHERE id=?", (preset_id,))


def get_step_provenance(session_id: str, step_name: str) -> dict | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT provenance_json FROM step_cache WHERE session_id=? AND step_name=?",
            (session_id, step_name),
        ).fetchone()
    if not row or not row["provenance_json"]:
        return None
    return json.loads(row["provenance_json"])


# ── Users ──────────────────────────────────────────────────────────────

def ensure_user(user_id: str) -> None:
    with get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users (id, created_at) VALUES (?,?)",
            (user_id, _now()),
        )


# ── Batch jobs ─────────────────────────────────────────────────────────

# Steps tracked in the per-interview matrix (matches _process_single_interview steps)
BATCH_TRACKED_STEPS = [
    "labeling", "toc", "chapterization", "summarization",
    "questions", "tuning", "engagement", "clips",
]


def create_batch_job(
    session_id: str,
    preset_snapshot: dict,
    interview_names: list[str],
    preset_id: str | None = None,
) -> str:
    """Create a new batch job and pre-populate all (interview, step) cells as pending."""
    import uuid
    job_id = uuid.uuid4().hex
    snapshot_json = json.dumps(_without_secrets(preset_snapshot), default=str)
    now = _now()
    rows = [
        (job_id, name, step, "pending")
        for name in interview_names
        for step in BATCH_TRACKED_STEPS
    ]
    with get_db() as conn:
        conn.execute(
            "INSERT INTO batch_jobs (id, session_id, preset_snapshot_json, preset_id, total, completed, status, created_at)"
            " VALUES (?,?,?,?,?,0,'running',?)",
            (job_id, session_id, snapshot_json, preset_id, len(interview_names), now),
        )
        conn.executemany(
            "INSERT INTO batch_interviews (job_id, interview_name, step_name, status) VALUES (?,?,?,?)",
            rows,
        )
    return job_id


def update_batch_interview(
    job_id: str,
    interview_name: str,
    step_name: str,
    status: str,
    error: str | None = None,
) -> None:
    """Update a single cell in the batch matrix."""
    now = _now()
    with get_db() as conn:
        if status == "running":
            conn.execute(
                "UPDATE batch_interviews SET status=?, started_at=?, error_text=NULL"
                " WHERE job_id=? AND interview_name=? AND step_name=?",
                (status, now, job_id, interview_name, step_name),
            )
        else:
            conn.execute(
                "UPDATE batch_interviews SET status=?, finished_at=?, error_text=?"
                " WHERE job_id=? AND interview_name=? AND step_name=?",
                (status, now, error, job_id, interview_name, step_name),
            )


def complete_batch_job(job_id: str, status: str = "done") -> None:
    """Mark a batch job as finished and increment completed count."""
    with get_db() as conn:
        conn.execute(
            "UPDATE batch_jobs SET status=?, finished_at=?, completed=total"
            " WHERE id=?",
            (status, _now(), job_id),
        )


def increment_batch_completed(job_id: str) -> None:
    with get_db() as conn:
        conn.execute(
            "UPDATE batch_jobs SET completed=completed+1 WHERE id=?", (job_id,)
        )


def get_batch_job(job_id: str) -> sqlite3.Row | None:
    with get_db() as conn:
        return conn.execute("SELECT * FROM batch_jobs WHERE id=?", (job_id,)).fetchone()


def list_batch_jobs(session_id: str) -> list[sqlite3.Row]:
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM batch_jobs WHERE session_id=? ORDER BY created_at DESC",
            (session_id,),
        ).fetchall()


def get_batch_matrix(job_id: str) -> dict:
    """Return {interview_name: {step_name: {status, error}}}."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT interview_name, step_name, status, error_text FROM batch_interviews WHERE job_id=?",
            (job_id,),
        ).fetchall()
    matrix: dict = {}
    for row in rows:
        name = row["interview_name"]
        if name not in matrix:
            matrix[name] = {}
        matrix[name][row["step_name"]] = {
            "status": row["status"],
            "error": row["error_text"],
        }
    return matrix


def save_run(
    session_id: str,
    job_id: str | None,
    interview_name: str,
    results: dict,
    preset_id: int | None = None,
    preset_version: int | None = None,
) -> int:
    results_json = json.dumps(results, default=str)
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO runs (user_id, job_id, preset_id, preset_version, interview_name, results_json, created_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (session_id, job_id, preset_id, preset_version, interview_name, results_json, _now()),
        )
        return cur.lastrowid


def list_runs(session_id: str, interview_name: str | None = None) -> list[sqlite3.Row]:
    with get_db() as conn:
        if interview_name:
            return conn.execute(
                "SELECT id, user_id, job_id, preset_id, preset_version, interview_name, created_at"
                " FROM runs WHERE user_id=? AND interview_name=? ORDER BY created_at DESC",
                (session_id, interview_name),
            ).fetchall()
        return conn.execute(
            "SELECT id, user_id, job_id, preset_id, preset_version, interview_name, created_at"
            " FROM runs WHERE user_id=? ORDER BY created_at DESC LIMIT 50",
            (session_id,),
        ).fetchall()


def get_run(run_id: int) -> sqlite3.Row | None:
    with get_db() as conn:
        return conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()


# ── Benchmarks ─────────────────────────────────────────────────────────

def save_benchmark(
    session_id: str,
    interview_name: str,
    step_name: str,
    output: dict,
    notes: str = "",
) -> int:
    output_json = json.dumps(output, default=str)
    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO benchmarks (session_id, interview_name, step_name, output_json, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id, interview_name, step_name) DO UPDATE SET
                output_json = excluded.output_json,
                notes       = excluded.notes,
                created_at  = excluded.created_at
            """,
            (session_id, interview_name, step_name, output_json, notes, _now()),
        )
        return cur.lastrowid


def get_benchmark(session_id: str, interview_name: str, step_name: str) -> sqlite3.Row | None:
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM benchmarks WHERE session_id=? AND interview_name=? AND step_name=?",
            (session_id, interview_name, step_name),
        ).fetchone()


def delete_benchmark(benchmark_id: int) -> None:
    with get_db() as conn:
        conn.execute("DELETE FROM benchmarks WHERE id=?", (benchmark_id,))


def list_benchmarks(session_id: str) -> list[sqlite3.Row]:
    with get_db() as conn:
        return conn.execute(
            "SELECT id, interview_name, step_name, notes, created_at FROM benchmarks"
            " WHERE session_id=? ORDER BY created_at DESC",
            (session_id,),
        ).fetchall()


# ── Export settings ────────────────────────────────────────────────────

_EXPORT_SETTINGS_KEYS = [
    "accession_prefix",
    "repository",
    "repository_url",
    "collection_link",
    "rights",
    "usage_statement",
]


def get_export_settings(session_id: str) -> dict:
    with get_db() as conn:
        row = conn.execute(
            "SELECT settings_json FROM export_settings WHERE session_id=?",
            (session_id,),
        ).fetchone()
    base = {k: "" for k in _EXPORT_SETTINGS_KEYS}
    if not row:
        return base
    return {**base, **json.loads(row["settings_json"])}


def save_export_settings(session_id: str, settings: dict) -> None:
    to_save = {k: str(settings.get(k, "") or "") for k in _EXPORT_SETTINGS_KEYS}
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO export_settings (session_id, settings_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                settings_json = excluded.settings_json,
                updated_at    = excluded.updated_at
            """,
            (session_id, json.dumps(to_save), _now()),
        )


# ── Runs (batch-scoped query) ──────────────────────────────────────────

def list_runs_for_job(job_id: str) -> list[sqlite3.Row]:
    """Return all runs associated with a batch job, including results_json."""
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM runs WHERE job_id=? ORDER BY created_at ASC",
            (job_id,),
        ).fetchall()
