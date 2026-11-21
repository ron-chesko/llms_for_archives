"""Agreement scoring — compare a current step output against its benchmark.

Returns {overall: float 0–1, by_field: {...}} or {overall: None, reason: str}
when the step type is unsupported or outputs have incompatible shapes.
"""

from __future__ import annotations


def _jaccard(set_a: set, set_b: set) -> float:
    union = set_a | set_b
    if not union:
        return 1.0
    return len(set_a & set_b) / len(union)


def _score_frac(benchmark_val, curr_val, max_val: float) -> float:
    try:
        return max(0.0, 1.0 - abs(float(benchmark_val) - float(curr_val)) / float(max_val))
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0


def compute_agreement(step_name: str, benchmark: dict, current: dict) -> dict:
    fn = _HANDLERS.get(step_name)
    if fn is None:
        return {"overall": None, "reason": f"No agreement handler for step '{step_name}'"}
    try:
        return fn(benchmark, current)
    except Exception as exc:
        return {"overall": None, "reason": str(exc)}


# ── Step-specific handlers ─────────────────────────────────────────────

def _engagement(benchmark: dict, current: dict) -> dict:
    fields: dict = {}
    scores: list[float] = []

    bs = benchmark.get("overall_score") or {}
    cs = current.get("overall_score") or {}
    b_tot = bs.get("total") if isinstance(bs, dict) else bs
    c_tot = cs.get("total") if isinstance(cs, dict) else cs

    dims_benchmark = benchmark.get("dimension_scores") or {}
    max_total = sum(
        float(v.get("max_possible", 10)) for v in dims_benchmark.values() if isinstance(v, dict)
    ) or 100.0

    if b_tot is not None and c_tot is not None:
        frac = _score_frac(b_tot, c_tot, max_total)
        scores.append(frac)
        fields["overall_score"] = {"benchmark": b_tot, "current": c_tot, "agreement": round(frac, 3)}

    dims_curr = current.get("dimension_scores") or {}
    dim_fields: dict = {}
    for dim, b_dim in dims_benchmark.items():
        if not isinstance(b_dim, dict):
            continue
        c_dim = dims_curr.get(dim) or {}
        b_sc = b_dim.get("score")
        c_sc = c_dim.get("score")
        max_p = float(b_dim.get("max_possible", 10))
        if b_sc is not None and c_sc is not None and max_p > 0:
            frac = _score_frac(b_sc, c_sc, max_p)
            scores.append(frac)
            dim_fields[dim] = {"benchmark": b_sc, "current": c_sc, "agreement": round(frac, 3)}
    if dim_fields:
        fields["dimensions"] = dim_fields

    overall = round(sum(scores) / len(scores), 3) if scores else None
    return {"overall": overall, "by_field": fields}


def _tuning(benchmark: dict, current: dict) -> dict:
    fields: dict = {}
    scores: list[float] = []

    def _main_scores(d: dict) -> dict:
        main = d.get("main_summary") or {}
        return (main.get("scores") or {}) if isinstance(main, dict) else {}

    b_sc = _main_scores(benchmark)
    c_sc = _main_scores(current)
    for key in ("quality", "accuracy"):
        bv, cv = b_sc.get(key), c_sc.get(key)
        if bv is not None and cv is not None:
            frac = _score_frac(bv, cv, 100)
            scores.append(frac)
            fields[f"main_{key}"] = {"benchmark": bv, "current": cv, "agreement": round(frac, 3)}

    b_ch = len(benchmark.get("chapters") or [])
    c_ch = len(current.get("chapters") or [])
    max_ch = max(b_ch, c_ch, 1)
    frac = _score_frac(b_ch, c_ch, max_ch)
    scores.append(frac)
    fields["chapter_count"] = {"benchmark": b_ch, "current": c_ch, "agreement": round(frac, 3)}

    overall = round(sum(scores) / len(scores), 3) if scores else None
    return {"overall": overall, "by_field": fields}


def _clips(benchmark: dict, current: dict) -> dict:
    fields: dict = {}
    scores: list[float] = []

    b_clips = benchmark.get("clips") or []
    c_clips = current.get("clips") or []
    b_count = len(b_clips)
    c_count = len(c_clips)
    max_count = max(b_count, c_count, 1)
    frac = _score_frac(b_count, c_count, max_count)
    scores.append(frac)
    fields["clip_count"] = {"benchmark": b_count, "current": c_count, "agreement": round(frac, 3)}

    def _avg_score(clips: list) -> float | None:
        sc = []
        for clip in clips:
            s = clip.get("scores") or {}
            ts = (s.get("total_score") or s.get("total")) if isinstance(s, dict) else None
            if ts is not None:
                try:
                    sc.append(float(ts))
                except (TypeError, ValueError):
                    pass
        return round(sum(sc) / len(sc), 1) if sc else None

    b_avg = _avg_score(b_clips)
    c_avg = _avg_score(c_clips)
    if b_avg is not None and c_avg is not None:
        frac = _score_frac(b_avg, c_avg, 100)
        scores.append(frac)
        fields["avg_score"] = {"benchmark": b_avg, "current": c_avg, "agreement": round(frac, 3)}

    overall = round(sum(scores) / len(scores), 3) if scores else None
    return {"overall": overall, "by_field": fields}


def _toc(benchmark: dict, current: dict) -> dict:
    fields: dict = {}
    scores: list[float] = []

    b_toc = benchmark.get("toc") or []
    c_toc = current.get("toc") or []

    b_count = len(b_toc)
    c_count = len(c_toc)
    max_c = max(b_count, c_count, 1)
    frac = _score_frac(b_count, c_count, max_c)
    scores.append(frac)
    fields["topic_count"] = {"benchmark": b_count, "current": c_count, "agreement": round(frac, 3)}

    def _words(toc_list: list) -> set:
        words: set = set()
        for entry in toc_list:
            topic = (entry.get("topic") or "").lower()
            words.update(topic.split())
        return words

    jac = _jaccard(_words(b_toc), _words(c_toc))
    scores.append(jac)
    fields["topic_labels"] = {"agreement": round(jac, 3)}

    overall = round(sum(scores) / len(scores), 3) if scores else None
    return {"overall": overall, "by_field": fields}


def _summarization(benchmark: dict, current: dict) -> dict:
    fields: dict = {}
    scores: list[float] = []

    b_main = benchmark.get("main") or {}
    c_main = current.get("main") or {}

    b_themes = {t.lower() for t in (b_main.get("key_themes") or [])} if isinstance(b_main, dict) else set()
    c_themes = {t.lower() for t in (c_main.get("key_themes") or [])} if isinstance(c_main, dict) else set()
    jac = _jaccard(b_themes, c_themes)
    scores.append(jac)
    fields["key_themes"] = {"agreement": round(jac, 3)}

    b_txt = (b_main.get("summary") or "") if isinstance(b_main, dict) else ""
    c_txt = (c_main.get("summary") or "") if isinstance(c_main, dict) else ""
    if b_txt == c_txt:
        scores.append(1.0)
        fields["summary_text"] = {"changed": False, "word_overlap": 1.0}
    else:
        jac_txt = _jaccard(set(b_txt.lower().split()), set(c_txt.lower().split()))
        scores.append(jac_txt)
        fields["summary_text"] = {"changed": True, "word_overlap": round(jac_txt, 3)}

    overall = round(sum(scores) / len(scores), 3) if scores else None
    return {"overall": overall, "by_field": fields}


def _labeling(benchmark: dict, current: dict) -> dict:
    fields: dict = {}
    scores: list[float] = []

    def _primary_topics(output) -> set:
        blocks = output if isinstance(output, list) else (output.get("block_topics") or [])
        return {(b.get("main_topic_category") or b.get("primary_topic") or "").lower() for b in blocks if isinstance(b, dict)}

    b_topics = _primary_topics(benchmark)
    c_topics = _primary_topics(current)
    jac = _jaccard(b_topics, c_topics)
    scores.append(jac)
    fields["primary_topics"] = {"agreement": round(jac, 3)}

    def _block_count(output) -> int:
        blocks = output if isinstance(output, list) else (output.get("block_topics") or [])
        return len(blocks)

    b_count = _block_count(benchmark)
    c_count = _block_count(current)
    max_c = max(b_count, c_count, 1)
    frac = _score_frac(b_count, c_count, max_c)
    scores.append(frac)
    fields["block_count"] = {"benchmark": b_count, "current": c_count, "agreement": round(frac, 3)}

    overall = round(sum(scores) / len(scores), 3) if scores else None
    return {"overall": overall, "by_field": fields}


_HANDLERS = {
    "engagement": _engagement,
    "tuning": _tuning,
    "clips": _clips,
    "toc": _toc,
    "summarization": _summarization,
    "labeling": _labeling,
}
