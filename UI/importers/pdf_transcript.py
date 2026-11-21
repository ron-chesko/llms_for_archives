"""
PDF transcript importer — turns an oral history transcript PDF into an SRT
the existing pipeline can run unchanged.

PDF transcripts have no timestamps, so cue times are ESTIMATED from word
count (default 150 words per minute). They are fine for reading, chapters,
summaries and scores, but not for seeking in a recording. Every conversion
reports timing="estimated" so the UI and exports can say so.

Steps:
  1. Extract text per page (pypdf).
  2. Drop repeated page headers/footers and bare page numbers.
  3. Split the preamble (everything before the first speaker turn) from the
     body, and read interview facts from the preamble when it has them.
  4. Find speaker labels ("MR. AMATO:", "JA:", "Q:") and split into turns.
  5. Resolve labels to full names using the people named in the preamble.
  6. Pack each turn into short cues and assign estimated times.

CLI (from UI/):
    python -m importers.pdf_transcript input.pdf [more.pdf ...] --out DIR
"""

import argparse
import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Tuple

WORDS_PER_MINUTE = 150
CUE_TARGET_WORDS = 14       # close to the civil-rights SRTs (~14 words/segment)
CUE_MAX_WORDS = 22
TURN_GAP_SECONDS = 0.5

HEADER_SCAN_LINES = 6       # only the top/bottom of each page can be header/footer
FOOTER_SCAN_LINES = 3
MIN_LABEL_COUNT = 3         # a label must start at least this many turns

_HONORIFIC = r"(?:MR|MRS|MS|MISS|DR|PROF)\.?"
# "MR. AMATO:", "MR.LINGREN:", "JA:", "Q:", "ART LINGREN:"
_LABEL_RE = re.compile(
    rf"^(?P<label>{_HONORIFIC}\s*[A-Z][A-Za-z'\-]+|[A-Z][A-Z'\-]*(?:\s[A-Z][A-Z'\-]+)?):\s+"
)
_PAGE_NUMBER_RE = re.compile(r"^\W*\d{1,4}\W*$")
_MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
_DATE_RE = re.compile(rf"{_MONTH}\s+\d{{1,2}},\s+\d{{4}}")
_SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+(?=[\"'“‘(]?[A-Z0-9])")


@dataclass
class Turn:
    label: str
    speaker: str
    text: str


@dataclass
class Cue:
    index: int
    start: float
    end: float
    text: str


@dataclass
class Conversion:
    source: str
    timing: str = "estimated"
    words_per_minute: int = WORDS_PER_MINUTE
    metadata: Dict[str, str] = field(default_factory=dict)
    speakers: Dict[str, str] = field(default_factory=dict)   # label -> resolved name
    unresolved_labels: List[str] = field(default_factory=list)
    turn_count: int = 0
    cue_count: int = 0
    word_count: int = 0
    estimated_duration: str = ""
    warnings: List[str] = field(default_factory=list)


# ── 1–2. Text extraction and page cleanup ──────────────────────────────

def extract_pages(pdf_path: str) -> List[str]:
    from pypdf import PdfReader
    return [page.extract_text() or "" for page in PdfReader(pdf_path).pages]


def _norm_boilerplate(line: str) -> str:
    return re.sub(r"\d+", "#", line.strip().lower())


def strip_page_boilerplate(pages: List[str]) -> List[str]:
    """Remove lines repeated at the top/bottom of most pages, and page numbers."""
    page_lines = [p.splitlines() for p in pages]
    edge_counts: Counter = Counter()
    for lines in page_lines:
        edges = lines[:HEADER_SCAN_LINES] + lines[-FOOTER_SCAN_LINES:]
        edge_counts.update({_norm_boilerplate(l) for l in edges if l.strip()})

    threshold = max(2, len(pages) // 2)
    repeated = {k for k, n in edge_counts.items() if n >= threshold} if len(pages) >= 3 else set()

    cleaned = []
    for lines in page_lines:
        n = len(lines)
        keep = []
        for i, line in enumerate(lines):
            at_edge = i < HEADER_SCAN_LINES or i >= n - FOOTER_SCAN_LINES
            if at_edge and (_norm_boilerplate(line) in repeated or _PAGE_NUMBER_RE.match(line)):
                continue
            keep.append(line.rstrip())
        cleaned.append("\n".join(keep))
    return cleaned


def _rejoin_split_labels(lines: List[str]) -> List[str]:
    """PDF extraction sometimes breaks a label across lines: 'J' / 'A:  text'."""
    out: List[str] = []
    for line in lines:
        if out and re.fullmatch(r"[A-Z]{1,3}", out[-1].strip()) and re.match(r"^[A-Z]{1,3}:\s", line):
            out[-1] = out[-1].strip() + line
        else:
            out.append(line)
    return out


# ── 3–4. Preamble, labels, turns ───────────────────────────────────────

def _label_key(label: str) -> str:
    return re.sub(r"\s+", "", label.upper())


def find_speaker_labels(lines: List[str]) -> Dict[str, str]:
    """Return {label_key: most common spelling} for labels that start enough lines."""
    spellings: Dict[str, Counter] = {}
    for line in lines:
        m = _LABEL_RE.match(line.strip())
        if m:
            raw = m.group("label")
            spellings.setdefault(_label_key(raw), Counter())[raw] += 1
    return {
        key: counts.most_common(1)[0][0]
        for key, counts in spellings.items()
        if sum(counts.values()) >= MIN_LABEL_COUNT
    }


def split_turns(lines: List[str], labels: Dict[str, str]) -> Tuple[str, List[Tuple[str, str]]]:
    """Return (preamble_text, [(label_key, turn_text), ...])."""
    preamble: List[str] = []
    turns: List[Tuple[str, List[str]]] = []
    for line in lines:
        stripped = line.strip()
        m = _LABEL_RE.match(stripped)
        if m and _label_key(m.group("label")) in labels:
            turns.append((_label_key(m.group("label")), [stripped[m.end():]]))
        elif turns:
            turns[-1][1].append(stripped)
        else:
            preamble.append(stripped)
    return _join_lines(preamble), [(k, _join_lines(body)) for k, body in turns]


def _join_lines(lines: List[str]) -> str:
    text = " ".join(l for l in lines if l)
    text = re.sub(r"(\w) -(?=\w)", r"\1-", text)   # "low -water" -> "low-water"
    return re.sub(r"\s+", " ", text).strip()


# ── 5. Preamble facts and speaker resolution ───────────────────────────

def parse_preamble(preamble: str) -> Dict[str, str]:
    """Best-effort read of interviewee, interviewers, date and place from the preamble.

    Keys match format_primary_source_for_prompt() where they overlap.
    Anything not found is left out rather than guessed.
    """
    meta: Dict[str, str] = {}
    m = re.search(r"conducted with (?P<name>[A-Z][\w.'\- ]+?)(?=,| on | at | in )", preamble)
    if m:
        meta["interviewee"] = m.group("name").strip()

    m = re.search(r"conducted with .+? (?:at|in) (?P<loc>.+?)\.\s", preamble)
    if m:
        loc = re.sub(rf"^(?:on\s+)?{_DATE_RE.pattern},?\s*(?:in|at)?\s*", "", m.group("loc")).strip()
        if loc:
            meta["interview_location"] = loc

    m = re.search(r"The interviewers? (?:is|are|was|were) (?P<who>.+?)\.", preamble)
    if m:
        meta["interviewer"] = m.group("who").strip()

    dates = _DATE_RE.findall(preamble)
    if dates:
        meta["interview_date"] = dates[0]

    m = re.search(r"^(?P<collection>.+? Collection)\b", preamble, re.M)
    if m:
        meta["collection"] = m.group("collection").strip()
    return meta


def _people_from_meta(meta: Dict[str, str]) -> List[str]:
    people = []
    if meta.get("interviewee"):
        people.append(meta["interviewee"])
    if meta.get("interviewer"):
        people += [p.strip() for p in re.split(r",\s*|\s+and\s+", meta["interviewer"]) if p.strip()]
    return people


def resolve_speakers(label_keys: List[str], people: List[str]) -> Dict[str, str]:
    """Map label keys to full names by surname ('MR.AMATO') or initials ('JA')."""
    resolved: Dict[str, str] = {}
    for key in label_keys:
        bare = re.sub(rf"^{_HONORIFIC}", "", key).strip(".")
        for person in people:
            parts = re.findall(r"[A-Za-z'\-]+", person)
            if not parts:
                continue
            surname = parts[-1].upper()
            initials = "".join(p[0] for p in parts).upper()
            if bare == surname or bare == initials or bare == re.sub(r"\s+", "", person.upper()):
                resolved[key] = person
                break
    return resolved


# ── 6. Cues and estimated timing ───────────────────────────────────────

def _split_long(sentence: str) -> List[str]:
    words = sentence.split()
    if len(words) <= CUE_MAX_WORDS:
        return [sentence]
    chunks, current = [], []
    for w in words:
        current.append(w)
        if len(current) >= CUE_TARGET_WORDS and re.search(r"[,;:—–]$", w):
            chunks.append(" ".join(current))
            current = []
        elif len(current) >= CUE_MAX_WORDS:
            chunks.append(" ".join(current))
            current = []
    if current:
        chunks.append(" ".join(current))
    return chunks


def pack_cue_texts(text: str) -> List[str]:
    pieces: List[str] = []
    for sentence in _SENTENCE_END_RE.split(text):
        pieces += _split_long(sentence.strip())
    cues, current = [], []
    for piece in (p for p in pieces if p):
        if current and len(" ".join(current + [piece]).split()) > CUE_MAX_WORDS:
            cues.append(" ".join(current))
            current = []
        current.append(piece)
        if len(" ".join(current).split()) >= CUE_TARGET_WORDS:
            cues.append(" ".join(current))
            current = []
    if current:
        cues.append(" ".join(current))
    return cues


def build_cues(turns: List[Turn], include_speakers: bool = True) -> List[Cue]:
    seconds_per_word = 60.0 / WORDS_PER_MINUTE
    cues: List[Cue] = []
    t = 0.0
    for turn in turns:
        for i, text in enumerate(pack_cue_texts(turn.text)):
            duration = max(1.0, len(text.split()) * seconds_per_word)
            shown = f"{turn.speaker}: {text}" if include_speakers and i == 0 else text
            cues.append(Cue(len(cues) + 1, t, t + duration, shown))
            t += duration
        t += TURN_GAP_SECONDS
    return cues


def _srt_time(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def cues_to_srt(cues: List[Cue]) -> str:
    return "\n".join(
        f"{c.index}\n{_srt_time(c.start)} --> {_srt_time(c.end)}\n{c.text}\n" for c in cues
    )


# ── Public entry point ─────────────────────────────────────────────────

def convert_pdf(pdf_path: str, include_speakers: bool = True) -> Tuple[str, Conversion]:
    """Return (srt_text, conversion_report) for one PDF transcript."""
    report = Conversion(source=os.path.basename(pdf_path))
    raw_pages = extract_pages(pdf_path)
    pages = strip_page_boilerplate(raw_pages)
    lines = _rejoin_split_labels("\n".join(pages).splitlines())

    labels = find_speaker_labels(lines)
    if not labels:
        report.warnings.append("No speaker labels found; the whole text is treated as one speaker.")
    preamble, raw_turns = split_turns(lines, labels)
    if not raw_turns:
        raw_turns = [("UNKNOWN", preamble)]
        preamble = ""

    report.metadata = parse_preamble(preamble)
    # The repeated page header (stripped above) often carries the date and collection name.
    first_header = "\n".join((raw_pages[0] if raw_pages else "").splitlines()[:HEADER_SCAN_LINES])
    for key, value in parse_preamble(first_header).items():
        report.metadata.setdefault(key, value)
    resolved = resolve_speakers(list(labels), _people_from_meta(report.metadata))
    report.speakers = {labels[k]: resolved.get(k, labels[k]) for k in labels}
    report.unresolved_labels = sorted(labels[k] for k in labels if k not in resolved)

    turns = [
        Turn(label=k, speaker=resolved.get(k, labels.get(k, k)), text=text)
        for k, text in raw_turns if text
    ]
    cues = build_cues(turns, include_speakers=include_speakers)

    report.turn_count = len(turns)
    report.cue_count = len(cues)
    report.word_count = sum(len(t.text.split()) for t in turns)
    report.estimated_duration = _srt_time(cues[-1].end if cues else 0).split(",")[0]
    return cues_to_srt(cues), report


# ── App upload helpers ─────────────────────────────────────────────────

MIN_IMPORT_WORDS = 50        # fewer words than this means the PDF has no usable text layer
IMPORT_SUFFIX = ".import.json"


class PdfImportError(ValueError):
    """A PDF that can't be turned into a transcript; the message is meant for the user."""


def import_pdf(pdf_path: str, out_dir: str) -> Tuple[str, Dict]:
    """Convert an uploaded PDF and write <name>.srt and <name>.import.json to out_dir.

    Returns (srt_path, report). Raises PdfImportError with a plain-language
    message when the PDF can't be read or has no text.
    """
    name = os.path.basename(pdf_path)
    try:
        srt_text, report = convert_pdf(pdf_path)
    except Exception as exc:
        raise PdfImportError(
            f"Couldn't read {name}. The file may be damaged or password-protected ({exc.__class__.__name__})."
        ) from exc
    if report.word_count < MIN_IMPORT_WORDS:
        raise PdfImportError(
            f"{name} has no selectable text. It may be a scanned image: run it through OCR "
            "(text recognition) first, then upload it again."
        )
    base = os.path.join(out_dir, os.path.splitext(name)[0])
    with open(base + ".srt", "w", encoding="utf-8") as f:
        f.write(srt_text)
    data = asdict(report)
    with open(base + IMPORT_SUFFIX, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    return base + ".srt", data


def load_import_report(srt_path: str) -> Optional[Dict]:
    """The import report written next to an SRT converted from a PDF, or None."""
    path = os.path.splitext(srt_path)[0] + IMPORT_SUFFIX
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def primary_source_from_report(report: Optional[Dict]) -> Optional[Dict[str, str]]:
    """Interview facts read from the PDF's cover page, as archivist-provided metadata."""
    meta = (report or {}).get("metadata") or {}
    keys = ("interviewee", "interviewer", "interview_date", "interview_location", "collection")
    info = {k: meta[k] for k in keys if meta.get(k)}
    return info or None


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert PDF oral history transcripts to SRT.")
    parser.add_argument("pdf", nargs="+")
    parser.add_argument("--out", required=True, help="output directory for .srt and .import.json")
    parser.add_argument("--no-speakers", action="store_true", help="leave speaker names out of cue text")
    args = parser.parse_args()

    os.makedirs(args.out, exist_ok=True)
    for path in args.pdf:
        srt_text, report = convert_pdf(path, include_speakers=not args.no_speakers)
        base = os.path.join(args.out, os.path.splitext(os.path.basename(path))[0])
        with open(base + ".srt", "w", encoding="utf-8") as f:
            f.write(srt_text)
        with open(base + ".import.json", "w", encoding="utf-8") as f:
            json.dump(asdict(report), f, indent=2, ensure_ascii=False)
        print(f"{report.source}: {report.turn_count} turns, {report.cue_count} cues, "
              f"{report.word_count} words, ~{report.estimated_duration} (estimated)")
        for w in report.warnings:
            print(f"  warning: {w}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
