"""
Parse processing log files and compare metrics between runs.

Uses the sha256 hash in the Session line to verify runs are for the same
source file.  Old logs (before hashing was added) parse fine; sha256 is None.
"""

import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional

# ── regex patterns ────────────────────────────────────────────────────────────

_RE_SESSION   = re.compile(r'\[Session\]\s+Log opened.*?file=(\S+?)(?:\s+sha256=([0-9a-f?]+))?$')
_RE_BLOCKING  = re.compile(r'\[Blocking\]\s+Processed (\d+) segments into (\d+) blocks \(block_size=(\d+)\)')
_RE_CHAPTER   = re.compile(r'\[Chapterization\].*Time: ([\d.]+)s \| Tokens: ([\d,]+) \| Chapters generated: (\d+)')
_RE_MAIN_SUM  = re.compile(r'\[MainSummary\].*Time: ([\d.]+)s \| Tokens: ([\d,]+)')
_RE_CH_SUMS   = re.compile(r'\[ChapterSummaries\].*Complete — (\d+) chapters \| Time: ([\d.]+)s \| Tokens: ([\d,]+)')
_RE_Q_API     = re.compile(r'\[Questions\].*\[model:(.*?)\].*Time: ([\d.]+)s \| Tokens: ([\d,]+)')
_RE_Q_STATS   = re.compile(
    r'\[Questions\]\s+Stats: total=(\d+) \| confidence — high=(\d+), medium=(\d+), low=(\d+) \| '
    r'status — unreviewed=(\d+), verified=(\d+), rejected=(\d+)'
)
_RE_TUNING_F  = re.compile(r'\[Tuning\]\s+FINAL main_summary: accuracy=(\d+)/100, quality=(\d+)/100')
_RE_ENG_API   = re.compile(r'\[Engagement\].*\[model:(.*?)\].*Time: ([\d.]+)s \| Tokens: ([\d,]+)')
_RE_ENG_SCORE = re.compile(r'\[Engagement\]\s+Overall score: (\d+)/100')
_RE_ENG_DIM   = re.compile(r'\[Engagement\]\s+([\w][\w ]+?): (\d+)/(\d+)')
_RE_CLIPS_API = re.compile(r'\[Clips\].*\[model:(.*?)\].*Time: ([\d.]+)s \| Tokens: ([\d,]+)')
_RE_CLIPS_SUM = re.compile(r'\[Clips\]\s+(\d+) clips \| avg score: ([\d.]+) \| total duration: ([\w:]+)')


def _i(s: str) -> int:
    return int(s.replace(',', ''))


# ── public API ────────────────────────────────────────────────────────────────

def peek_log_hash(path: str) -> Optional[str]:
    """Read just enough of the log to find the sha256.  Returns None if absent."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for _ in range(30):
                line = f.readline()
                if not line:
                    break
                if "[Session]" in line:
                    mo = re.search(r'sha256=([0-9a-f]{8})', line)
                    return mo.group(1) if mo else None
    except OSError:
        pass
    return None


def list_log_files(logs_dir: str) -> List[Dict[str, str]]:
    """Return .log files in logs_dir, newest first, with sha256 presence pre-checked."""
    if not os.path.isdir(logs_dir):
        return []
    entries = []
    for name in os.listdir(logs_dir):
        if name.endswith('.log'):
            full = os.path.join(logs_dir, name)
            h = peek_log_hash(full)
            entries.append({
                "filename": name,
                "path":     full,
                "mtime":    os.path.getmtime(full),
                "sha256":   h,          # None means old format / no hash
            })
    entries.sort(key=lambda x: x["mtime"], reverse=True)
    return entries


def parse_log_file(path: str) -> Dict[str, Any]:
    """Parse a single log file and return a structured metrics dict."""
    result: Dict[str, Any] = {
        "log_file":        os.path.basename(path),
        "log_date":        None,
        "session":         None,
        "interview_file":  None,
        "sha256":          None,
        "blocking":        None,
        "chapterization":  None,
        "main_summary":    None,
        "chapter_summaries": None,
        "questions_api":   None,
        "questions_stats": None,
        "tuning_main":     None,
        "engagement_api":  None,
        "engagement_score": None,
        "engagement_dims": [],
        "clips_api":       None,
        "clips_summary":   None,
    }

    base = os.path.basename(path)
    m = re.match(r'(\d{8})_(\w+)\.log', base)
    if m:
        try:
            result["log_date"] = datetime.strptime(m.group(1), "%Y%m%d").strftime("%Y-%m-%d")
            result["session"]  = m.group(2)
        except ValueError:
            pass

    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.rstrip()

                if "[Session]" in line:
                    mo = _RE_SESSION.search(line)
                    if mo and result["interview_file"] is None:
                        result["interview_file"] = mo.group(1)
                        result["sha256"]          = mo.group(2)

                elif "[Blocking]" in line:
                    mo = _RE_BLOCKING.search(line)
                    if mo and result["blocking"] is None:
                        result["blocking"] = {
                            "segments":   int(mo.group(1)),
                            "blocks":     int(mo.group(2)),
                            "block_size": int(mo.group(3)),
                        }

                elif "[Chapterization]" in line:
                    mo = _RE_CHAPTER.search(line)
                    if mo:
                        result["chapterization"] = {
                            "time_s":     float(mo.group(1)),
                            "tokens":     _i(mo.group(2)),
                            "n_chapters": int(mo.group(3)),
                        }

                elif "[MainSummary]" in line:
                    mo = _RE_MAIN_SUM.search(line)
                    if mo:
                        result["main_summary"] = {
                            "time_s": float(mo.group(1)),
                            "tokens": _i(mo.group(2)),
                        }

                elif "[ChapterSummaries]" in line and "Complete" in line:
                    mo = _RE_CH_SUMS.search(line)
                    if mo:
                        result["chapter_summaries"] = {
                            "n_chapters": int(mo.group(1)),
                            "time_s":     float(mo.group(2)),
                            "tokens":     _i(mo.group(3)),
                        }

                elif "[Questions]" in line:
                    if "[model:" in line:
                        mo = _RE_Q_API.search(line)
                        if mo:
                            result["questions_api"] = {
                                "model":  mo.group(1),
                                "time_s": float(mo.group(2)),
                                "tokens": _i(mo.group(3)),
                            }
                    elif "Stats:" in line:
                        mo = _RE_Q_STATS.search(line)
                        if mo:
                            result["questions_stats"] = {
                                "total":      int(mo.group(1)),
                                "high":       int(mo.group(2)),
                                "medium":     int(mo.group(3)),
                                "low":        int(mo.group(4)),
                                "unreviewed": int(mo.group(5)),
                                "verified":   int(mo.group(6)),
                                "rejected":   int(mo.group(7)),
                            }

                elif "[Tuning]" in line and "FINAL main_summary" in line:
                    mo = _RE_TUNING_F.search(line)
                    if mo:
                        result["tuning_main"] = {
                            "accuracy": int(mo.group(1)),
                            "quality":  int(mo.group(2)),
                        }

                elif "[Engagement]" in line:
                    if "[model:" in line:
                        mo = _RE_ENG_API.search(line)
                        if mo:
                            result["engagement_api"] = {
                                "model":  mo.group(1),
                                "time_s": float(mo.group(2)),
                                "tokens": _i(mo.group(3)),
                            }
                    elif "Overall score:" in line:
                        mo = _RE_ENG_SCORE.search(line)
                        if mo:
                            result["engagement_score"] = int(mo.group(1))
                    elif re.search(r'\w[\w ]+: \d+/\d+', line):
                        mo = _RE_ENG_DIM.search(line)
                        if mo:
                            result["engagement_dims"].append({
                                "label": mo.group(1).strip(),
                                "score": int(mo.group(2)),
                                "max":   int(mo.group(3)),
                            })

                elif "[Clips]" in line:
                    if "[model:" in line:
                        mo = _RE_CLIPS_API.search(line)
                        if mo:
                            result["clips_api"] = {
                                "model":  mo.group(1),
                                "time_s": float(mo.group(2)),
                                "tokens": _i(mo.group(3)),
                            }
                    elif "clips |" in line:
                        mo = _RE_CLIPS_SUM.search(line)
                        if mo:
                            result["clips_summary"] = {
                                "n_clips":   int(mo.group(1)),
                                "avg_score": float(mo.group(2)),
                                "duration":  mo.group(3),
                            }

    except OSError:
        pass

    return result


def compare_runs(parsed_runs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Group parsed runs and compute per-metric comparison rows.

    Returns a dict with:
      runs        — list of parsed run dicts
      common_hash — shared sha256 prefix if all runs agree, else None
      hash_mismatch — True if runs appear to be for different source files
      sections    — list of {title, rows} where each row is
                    {label, values: [v0, v1, ...], deltas: [None, d1, ...]}
                    values/deltas are strings ready for display.
    """
    hashes = [r["sha256"] for r in parsed_runs if r.get("sha256") and r["sha256"] != "????????"]
    unique  = set(hashes)
    hash_mismatch = len(unique) > 1
    common_hash   = next(iter(unique)) if len(unique) == 1 else None

    sections = _build_sections(parsed_runs)

    return {
        "runs":          parsed_runs,
        "common_hash":   common_hash,
        "hash_mismatch": hash_mismatch,
        "n_runs":        len(parsed_runs),
        "sections":      sections,
    }


# ── section builders ──────────────────────────────────────────────────────────

def _build_sections(runs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    sections = []

    # Identity
    sections.append(_section("File Identity", runs, [
        ("Interview file", lambda r: r.get("interview_file") or "—"),
        ("SHA-256 (8-char)", lambda r: r.get("sha256") or "n/a (old log)"),
        ("Log date", lambda r: r.get("log_date") or "—"),
        ("Session", lambda r: r.get("session") or "—"),
    ], numeric=False))

    # Blocking
    def _blk(key):
        return lambda r: r["blocking"][key] if r.get("blocking") else None
    sections.append(_section("Blocking", runs, [
        ("Segments",   _blk("segments"),   True),
        ("Blocks",     _blk("blocks"),     True),
        ("Block size", _blk("block_size"), False),
    ]))

    # Chapterization
    def _ch(key):
        return lambda r: r["chapterization"][key] if r.get("chapterization") else None
    sections.append(_section("Chapterization", runs, [
        ("Time (s)",  _ch("time_s"),     True),
        ("Tokens",    _ch("tokens"),     True),
        ("Chapters",  _ch("n_chapters"), True),
    ]))

    # Summaries
    def _ms(key):
        return lambda r: r["main_summary"][key] if r.get("main_summary") else None
    def _cs(key):
        return lambda r: r["chapter_summaries"][key] if r.get("chapter_summaries") else None
    sections.append(_section("Summaries", runs, [
        ("Main — time (s)",       _ms("time_s"),     True),
        ("Main — tokens",         _ms("tokens"),     True),
        ("Chapters — time (s)",   _cs("time_s"),     True),
        ("Chapters — tokens",     _cs("tokens"),     True),
        ("Chapters — count",      _cs("n_chapters"), True),
    ]))

    # Questions
    def _qa(key):
        return lambda r: r["questions_api"][key] if r.get("questions_api") else None
    def _qs(key):
        return lambda r: r["questions_stats"][key] if r.get("questions_stats") else None
    sections.append(_section("Questions", runs, [
        ("Time (s)",          _qa("time_s"),   True),
        ("Tokens",            _qa("tokens"),   True),
        ("Total questions",   _qs("total"),    True),
        ("High confidence",   _qs("high"),     True),
        ("Medium confidence", _qs("medium"),   True),
        ("Low confidence",    _qs("low"),      True),
    ]))

    # Tuning
    def _tm(key):
        return lambda r: r["tuning_main"][key] if r.get("tuning_main") else None
    sections.append(_section("Tuning (main summary)", runs, [
        ("Accuracy /100", _tm("accuracy"), True, True),
        ("Quality /100",  _tm("quality"),  True, True),
    ]))

    # Engagement
    def _ea(key):
        return lambda r: r["engagement_api"][key] if r.get("engagement_api") else None
    eng_rows = [
        ("Time (s)", _ea("time_s"), True, False),
        ("Tokens",   _ea("tokens"), True, False),
        ("Overall score /100", lambda r: r.get("engagement_score"), True, True),
    ]
    # Dimension rows — collect all labels seen across all runs
    dim_labels: List[str] = []
    for r in runs:
        for d in r.get("engagement_dims") or []:
            if d["label"] not in dim_labels:
                dim_labels.append(d["label"])
    for lbl in dim_labels:
        def _dim_score(r, _lbl=lbl):
            for d in r.get("engagement_dims") or []:
                if d["label"] == _lbl:
                    return d["score"]
            return None
        def _dim_max(r, _lbl=lbl):
            for d in r.get("engagement_dims") or []:
                if d["label"] == _lbl:
                    return d["max"]
            return None
        eng_rows.append((f"  {lbl}", lambda r, f=_dim_score, g=_dim_max: _fmt_dim(f(r), g(r)), False))
    sections.append(_section("Engagement", runs, eng_rows))

    # Clips
    def _ca(key):
        return lambda r: r["clips_api"][key] if r.get("clips_api") else None
    def _cv(key):
        return lambda r: r["clips_summary"][key] if r.get("clips_summary") else None
    sections.append(_section("Clips", runs, [
        ("Time (s)",   _ca("time_s"),    True, False),
        ("Tokens",     _ca("tokens"),    True, False),
        ("Clip count", _cv("n_clips"),   True, True),
        ("Avg score",  _cv("avg_score"), True, True),
        ("Duration",   lambda r: (r.get("clips_summary") or {}).get("duration"), False),
    ]))

    return [s for s in sections if _section_has_data(s)]


def _fmt_dim(score, max_val) -> Optional[str]:
    if score is None:
        return None
    if max_val is not None:
        return f"{score}/{max_val}"
    return str(score)


def _section_has_data(section: Dict[str, Any]) -> bool:
    for row in section["rows"]:
        for v in row["vals"]:
            if v not in (None, "—", "n/a (old log)"):
                return True
    return False


def _section(
    title: str,
    runs: List[Dict[str, Any]],
    field_specs,
    numeric: bool = True,
) -> Dict[str, Any]:
    """
    Build a comparison section.

    field_specs: list of (label, extractor_fn, is_numeric, higher_is_better) tuples.
    Elements 3 and 4 are optional; defaults: is_numeric=section numeric, higher_is_better=False.
    higher_is_better=True flips the good/bad color on deltas (used for scores).
    """
    rows = []
    for spec in field_specs:
        label           = spec[0]
        fn              = spec[1]
        is_num          = spec[2] if len(spec) > 2 else numeric
        higher_is_better = spec[3] if len(spec) > 3 else False

        raw_vals = []
        for r in runs:
            try:
                v = fn(r)
            except Exception:
                v = None
            raw_vals.append(v)

        display_vals = [_fmt(v) for v in raw_vals]

        # Deltas: compare each run to the first run that has a value
        base_idx = next((i for i, v in enumerate(raw_vals) if v is not None), None)
        deltas = []
        delta_dirs = []  # "pos" | "neg" | "zero" | None
        for i, v in enumerate(raw_vals):
            if not is_num or i == base_idx or v is None or base_idx is None:
                deltas.append(None)
                delta_dirs.append(None)
            else:
                base = raw_vals[base_idx]
                if base is None:
                    deltas.append(None)
                    delta_dirs.append(None)
                else:
                    try:
                        diff = float(v) - float(base)
                        sign = "+" if diff >= 0 else ""
                        if isinstance(v, float) or isinstance(base, float):
                            deltas.append(f"{sign}{diff:.1f}")
                        else:
                            deltas.append(f"{sign}{int(diff)}")
                        if diff == 0:
                            delta_dirs.append("zero")
                        elif (diff > 0) == higher_is_better:
                            delta_dirs.append("good")
                        else:
                            delta_dirs.append("bad")
                    except (TypeError, ValueError):
                        deltas.append(None)
                        delta_dirs.append(None)

        rows.append({
            "label":      label,
            "vals":       display_vals,
            "deltas":     deltas,
            "delta_dirs": delta_dirs,
        })

    return {"title": title, "rows": rows}


def _fmt(v) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.1f}"
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)
