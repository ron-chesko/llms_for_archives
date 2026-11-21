"""Shared utilities for export handlers — timestamp conversion and transcript helpers."""


def srt_to_seconds(ts: str) -> int:
    """'HH:MM:SS,mmm' or 'HH:MM:SS' → integer seconds."""
    if not ts:
        return 0
    ts = ts.split(",")[0].split(".")[0].strip()
    parts = ts.split(":")
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
        if len(parts) == 2:
            return int(parts[0]) * 60 + int(parts[1])
    except (ValueError, IndexError):
        pass
    return 0


def seconds_to_hms(seconds: int) -> str:
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def seg_text(seg) -> str:
    return seg.text if hasattr(seg, "text") else (seg.get("text") or "")


def seg_start(seg) -> float:
    if hasattr(seg, "get_start_seconds"):
        return seg.get_start_seconds()
    return float(seg.get("start_seconds", 0))


def partial_transcript(segments: list, time_seconds: int, max_chars: int = 250) -> str:
    """Return transcript text starting at or just before time_seconds, up to max_chars."""
    if not segments:
        return ""
    anchor = segments[0]
    for seg in segments:
        if seg_start(seg) <= time_seconds:
            anchor = seg
        else:
            break
    text = ""
    collecting = False
    for seg in segments:
        if seg is anchor:
            collecting = True
        if collecting:
            text += " " + seg_text(seg)
            if len(text) >= max_chars:
                break
    return text.strip()[:max_chars]


def full_transcript(segments: list) -> str:
    return " ".join(seg_text(seg) for seg in segments)
