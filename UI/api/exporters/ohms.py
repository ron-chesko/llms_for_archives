"""OHMS XML 5.4 exporter — chapters, clips, and both (ZIP)."""

from __future__ import annotations
import io
import xml.etree.ElementTree as ET
import zipfile

from api.exporters import BaseExporter, register
from api.exporters.utils import partial_transcript, full_transcript, srt_to_seconds


# ── Low-level builders (used by batch export too) ──────────────────────

def make_point(
    time_sec: int,
    title: str,
    partial: str,
    subjects: str,
    keywords: str,
    synopsis: str,
    tag: str,
) -> ET.Element:
    point = ET.Element("point")
    ET.SubElement(point, "time").text = str(time_sec)
    ET.SubElement(point, "title").text = title or ""
    ET.SubElement(point, "partial_transcript").text = partial or ""
    ET.SubElement(point, "keywords").text = keywords or ""
    ET.SubElement(point, "subjects").text = subjects or ""
    ET.SubElement(point, "synopsis").text = synopsis or ""
    ET.SubElement(point, "tag").text = tag or ""
    ET.SubElement(point, "gpspoints")
    ET.SubElement(point, "hyperlinks")
    return point


def chapter_points(chapters: list, segments: list) -> list:
    points = []
    for ch in chapters:
        time_sec = srt_to_seconds(ch.get("start_time") or "")
        title = ch.get("title") or ""
        synopsis = ch.get("summary") or ""
        keywords = ", ".join(ch.get("keywords") or [])
        category = ch.get("main_topic_category") or ""
        events = ch.get("related_events") or []
        subjects = "|".join(p for p in ([category] + events) if p)
        partial = partial_transcript(segments, time_sec)
        points.append(make_point(time_sec, title, partial, subjects, keywords, synopsis, "chapter"))
    points.sort(key=lambda p: int(p.findtext("time") or 0))
    return points


def clip_points(clips_data: dict, segments: list) -> list:
    points = []
    for clip in clips_data.get("clips") or []:
        time_sec = srt_to_seconds(clip.get("timestamp_start") or "")
        title = clip.get("clip_title") or ""
        tags_obj = clip.get("thematic_tags") or {}
        main_topics = tags_obj.get("main_topics") or []
        key_events = tags_obj.get("key_events") or []
        extra_kw = tags_obj.get("additional_keywords") or []
        subjects = "|".join(main_topics)
        keywords = ", ".join(extra_kw)
        content = clip.get("content_summary") or {}
        synopsis = content.get("primary_focus") or ""
        excerpts = clip.get("transcript_excerpts") or {}
        opening = excerpts.get("opening_lines") or {}
        partial = opening.get("text") or partial_transcript(segments, time_sec)
        score = (clip.get("scores") or {}).get("total_score")
        tag_parts = ["clip"] + key_events
        if score is not None:
            tag_parts.append(f"score:{score}")
        tag = "|".join(tag_parts)
        points.append(make_point(time_sec, title, partial, subjects, keywords, synopsis, tag))
    points.sort(key=lambda p: int(p.findtext("time") or 0))
    return points


def build_ohms_xml(metadata: dict, s: dict, points: list, defaults: dict | None = None) -> str:
    """Build a complete OHMS 5.4 XML document string.

    `defaults` carries institution-level fields (repository, rights, etc.).
    Per-interview metadata takes precedence where both supply a value.
    """
    d = defaults or {}
    root = ET.Element("ROOT")
    rec = ET.SubElement(root, "record")

    interviewee = metadata.get("interviewee_name") or ""
    interviewer = metadata.get("interviewer_name") or ""
    date_val = metadata.get("interview_date") or ""
    location = metadata.get("interview_location") or metadata.get("location") or ""
    collection = metadata.get("collection") or metadata.get("organization") or ""
    affiliation = metadata.get("interviewer_affiliation") or ""
    title_honorific = metadata.get("interviewee_title") or ""
    duration = metadata.get("duration_formatted") or ""
    language = metadata.get("language") or "en"

    ET.SubElement(rec, "version").text = "5.4"
    title_text = f"{interviewee} interviewed by {interviewer}" if interviewee else ""
    ET.SubElement(rec, "title").text = title_text

    accession = metadata.get("accession") or d.get("accession_prefix", "")
    ET.SubElement(rec, "accession").text = accession

    ET.SubElement(rec, "interviewee").text = interviewee
    ET.SubElement(rec, "interviewer").text = interviewer
    ET.SubElement(rec, "date").text = date_val
    ET.SubElement(rec, "date_nonpreferred_format").text = date_val

    has_video = bool(s.get("youtube_url") or s.get("youtube_video_id") or s.get("streaming_url"))
    ET.SubElement(rec, "format").text = "video" if has_video else "audio"
    ET.SubElement(rec, "language").text = language

    desc_parts = [f"Interview with {(title_honorific + ' ' + interviewee).strip()}"]
    if date_val:
        desc_parts.append(f"conducted on {date_val}")
    if location:
        desc_parts.append(f"in {location}")
    if interviewer:
        by_line = f"by {interviewer}"
        if affiliation:
            by_line += f" ({affiliation})"
        desc_parts.append(by_line)
    if collection:
        desc_parts.append(f"Part of the {collection}.")
    if duration:
        desc_parts.append(f"Duration: {duration}.")
    long_desc = metadata.get("description") or ""
    full_desc = (", ".join(desc_parts) + ". " + long_desc).strip(". ") + "."
    ET.SubElement(rec, "description").text = full_desc

    subjects_list = metadata.get("subjects") or []
    ET.SubElement(rec, "subject_log").text = "|".join(subjects_list) if subjects_list else ""
    ET.SubElement(rec, "keyword_log")

    ET.SubElement(rec, "repository").text = metadata.get("repository") or d.get("repository", "")
    ET.SubElement(rec, "repository_url").text = d.get("repository_url", "")
    ET.SubElement(rec, "collection_link").text = d.get("collection_link", "")
    ET.SubElement(rec, "series").text = collection
    ET.SubElement(rec, "rights").text = d.get("rights", "")
    ET.SubElement(rec, "usage_statement").text = d.get("usage_statement", "")

    media_url = s.get("youtube_url") or s.get("streaming_url") or ""
    ET.SubElement(rec, "media_url").text = media_url
    if "youtube" in media_url or "youtu.be" in media_url:
        host = "youtube"
    elif media_url:
        host = "other"
    else:
        host = ""
    ET.SubElement(rec, "host").text = host
    ET.SubElement(rec, "sub_host")

    ET.SubElement(rec, "include_language").text = "0"
    ET.SubElement(rec, "translate").text = "0"
    ET.SubElement(rec, "transcript_alt_lang")

    segments = s.get("segments") or []
    ET.SubElement(rec, "transcript").text = full_transcript(segments)

    index_el = ET.SubElement(rec, "index")
    for point in points:
        index_el.append(point)

    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")


# ── Exporter class ─────────────────────────────────────────────────────

class OhmsExporter(BaseExporter):
    group = "OHMS XML"

    def __init__(self, mode: str) -> None:
        self._mode = mode
        if mode == "chapters":
            self.name = "ohms_chapters"
            self.label = "Chapters"
            self.description = "Chapter-indexed — for researchers navigating the full narrative arc"
            self.mimetype = "application/xml"
            self.extension = "xml"
            self.requires = ["summarization"]
        elif mode == "clips":
            self.name = "ohms_clips"
            self.label = "Clips"
            self.description = "Clip-indexed — for public audiences and educational use"
            self.mimetype = "application/xml"
            self.extension = "xml"
            self.requires = ["clips"]
        else:  # both
            self.name = "ohms_both"
            self.label = "Both"
            self.description = "ZIP with both XML files — one per audience"
            self.mimetype = "application/zip"
            self.extension = "zip"
            self.requires = ["summarization", "clips"]

    def _s_ctx(self, data: dict) -> dict:
        return {
            "segments": data.get("segments") or [],
            "youtube_url": data.get("media_url", "") if data.get("host") == "youtube" else "",
            "streaming_url": data.get("media_url", "") if data.get("host") == "other" else "",
        }

    def build(self, data: dict, defaults: dict) -> bytes:
        name = data.get("interview_name", "interview")
        metadata = data.get("metadata") or {}
        chapters = data.get("chapters") or []
        clips_data = data.get("clips_data") or {}
        segments = data.get("segments") or []
        s_ctx = self._s_ctx(data)

        if self._mode == "chapters":
            points = chapter_points(chapters, segments)
            return build_ohms_xml(metadata, s_ctx, points, defaults).encode("utf-8")

        if self._mode == "clips":
            points = clip_points(clips_data, segments)
            return build_ohms_xml(metadata, s_ctx, points, defaults).encode("utf-8")

        # both → ZIP
        ch_xml = build_ohms_xml(metadata, s_ctx, chapter_points(chapters, segments), defaults)
        cl_xml = build_ohms_xml(metadata, s_ctx, clip_points(clips_data, segments), defaults)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(f"{name}_chapters.xml", ch_xml.encode("utf-8"))
            zf.writestr(f"{name}_clips.xml", cl_xml.encode("utf-8"))
        buf.seek(0)
        return buf.read()


# ── Register instances ─────────────────────────────────────────────────
register(OhmsExporter("chapters"))
register(OhmsExporter("clips"))
register(OhmsExporter("both"))
