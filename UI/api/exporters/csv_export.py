"""CSV exporters — chapters, clips, and engagement."""

from __future__ import annotations
import csv
import io

from api.exporters import BaseExporter, register
from api.exporters.utils import srt_to_seconds, seconds_to_hms


# ── Row builders (used by batch export too) ────────────────────────────

def chapter_header() -> list[str]:
    return [
        "chapter_number", "title", "start_time", "end_time",
        "start_seconds", "end_seconds",
        "main_topic_category", "related_events", "keywords", "summary",
        "quality_score", "accuracy_score",
    ]


def chapter_rows(data: dict) -> list[list]:
    rows = []
    for ch in data.get("chapters") or []:
        qm = ch.get("quality_metrics") or {}
        rows.append([
            ch.get("chapter_number", ""), ch.get("title", ""),
            ch.get("start_time", ""), ch.get("end_time", ""),
            srt_to_seconds(ch.get("start_time") or ""),
            srt_to_seconds(ch.get("end_time") or ""),
            ch.get("main_topic_category", ""),
            "; ".join(ch.get("related_events") or []),
            "; ".join(ch.get("keywords") or []),
            ch.get("summary", ""),
            qm.get("quality_score", ""), qm.get("accuracy_score", ""),
        ])
    return rows


def clip_header() -> list[str]:
    return [
        "clip_id", "clip_title", "timestamp_start", "timestamp_end",
        "start_seconds", "end_seconds", "duration",
        "total_score", "topic_event_total", "engagement_total",
        "topic_relevance", "event_specificity",
        "narrative_power", "emotional_resonance", "accessibility",
        "main_topics", "key_events", "additional_keywords",
        "synopsis", "clip_type", "standalone_quality",
        "content_warnings", "editorial_notes",
    ]


def clip_rows(data: dict) -> list[list]:
    clips_data = data.get("clips_data") or {}
    rows = []
    for clip in clips_data.get("clips") or []:
        scores = clip.get("scores") or {}
        tec = scores.get("topic_event_coverage") or {}
        eq = scores.get("engagement_quality") or {}
        tags = clip.get("thematic_tags") or {}
        content = clip.get("content_summary") or {}
        tech = clip.get("technical_notes") or {}
        ts_start = clip.get("timestamp_start") or ""
        ts_end = clip.get("timestamp_end") or ""
        s0 = srt_to_seconds(ts_start)
        s1 = srt_to_seconds(ts_end)
        rows.append([
            clip.get("clip_id", ""), clip.get("clip_title", ""),
            ts_start, ts_end, s0, s1, seconds_to_hms(max(0, s1 - s0)),
            scores.get("total_score", ""),
            tec.get("total", ""), eq.get("total", ""),
            tec.get("topic_relevance", ""), tec.get("event_specificity", ""),
            eq.get("narrative_power", ""), eq.get("emotional_resonance", ""),
            eq.get("accessibility", ""),
            "; ".join(tags.get("main_topics") or []),
            "; ".join(tags.get("key_events") or []),
            "; ".join(tags.get("additional_keywords") or []),
            content.get("primary_focus", ""), content.get("clip_type", ""),
            tech.get("standalone_quality", ""),
            "; ".join(tech.get("content_warnings") or []),
            tech.get("editorial_notes", ""),
        ])
    return rows


def engagement_header() -> list[str]:
    return ["dimension", "sub_dimension", "score", "max_possible", "pct", "justification"]


def engagement_rows(data: dict) -> list[list]:
    engagement = data.get("engagement") or {}
    rows = []
    overall = engagement.get("overall_score") or {}
    tot = overall.get("total", "")
    max_tot = overall.get("max_possible", 100)
    pct = (f"{round(float(tot) / float(max_tot) * 100, 1)}%"
           if tot != "" and max_tot else "")
    rows.append(["overall", "", tot, max_tot, pct, overall.get("category", "")])

    dims = engagement.get("dimension_scores") or {}
    for dim_name, dim_val in dims.items():
        if not isinstance(dim_val, dict):
            continue
        d_tot = dim_val.get("total", "")
        d_max = dim_val.get("max_possible", "")
        d_pct = (f"{round(float(d_tot) / float(d_max) * 100, 1)}%"
                 if d_tot != "" and d_max else "")
        rows.append([dim_name, "", d_tot, d_max, d_pct,
                     dim_val.get("overall_assessment", "")])
        for sub_key, sub_val in dim_val.items():
            if not isinstance(sub_val, dict) or "score" not in sub_val:
                continue
            s_score = sub_val.get("score", "")
            s_max = sub_val.get("max_possible", "")
            s_pct = (f"{round(float(s_score) / float(s_max) * 100, 1)}%"
                     if s_score != "" and s_max else "")
            rows.append([dim_name, sub_key, s_score, s_max, s_pct,
                         sub_val.get("justification", "")])
    return rows


# ── Exporter class ─────────────────────────────────────────────────────

class CsvExporter(BaseExporter):
    group = "CSV"
    mimetype = "text/csv"
    extension = "csv"

    def __init__(self, what: str) -> None:
        self._what = what
        if what == "chapters":
            self.name = "csv_chapters"
            self.label = "Chapters"
            self.description = "Title, timestamps, topics, keywords, summary, quality scores"
            self.requires = ["summarization"]
        elif what == "clips":
            self.name = "csv_clips"
            self.label = "Clips"
            self.description = "Title, timestamps, all score dimensions, tags, synopsis"
            self.requires = ["clips"]
        else:  # engagement
            self.name = "csv_engagement"
            self.label = "Engagement"
            self.description = "All scoring dimensions with scores, max, % and justifications"
            self.requires = ["engagement"]

    def header(self) -> list[str]:
        if self._what == "chapters":
            return chapter_header()
        if self._what == "clips":
            return clip_header()
        return engagement_header()

    def rows(self, data: dict) -> list[list]:
        if self._what == "chapters":
            return chapter_rows(data)
        if self._what == "clips":
            return clip_rows(data)
        return engagement_rows(data)

    def build(self, data: dict, defaults: dict) -> bytes:  # noqa: ARG002
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(self.header())
        writer.writerows(self.rows(data))
        return buf.getvalue().encode("utf-8-sig")  # BOM for Excel compatibility


# ── Register instances ─────────────────────────────────────────────────
register(CsvExporter("chapters"))
register(CsvExporter("clips"))
register(CsvExporter("engagement"))
