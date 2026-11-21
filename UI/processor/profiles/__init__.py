"""
Collection profiles — everything about a collection's subject matter that the
pipeline used to hard-code for civil rights.

A profile supplies:
  - topics and events that labeling, chapters and clips must choose from
  - wording that prompt templates fill in through {{placeholders}}
  - keyword rules (too-broad terms) and an optional vocabulary
  - optional reference facts (off unless the profile provides them)

Prompt files and the tuning rubric contain {{name}} placeholders. They are
filled in by render_placeholders() at the moment a prompt is sent to the
model (shared.call_openai_json), so prompts edited in the UI keep working.

Placeholder syntax:
  {{name}}             value of the placeholder
  {{name|upper}}       upper-cased value
  {{name|capitalize}}  first letter upper-cased
A placeholder alone on its line is a block: every line of a multi-line value
gets that line's indentation. Unknown names are left as written.

Built-in profiles live next to this file as <slug>.json. The database copy
(db.py) is what the app uses; the JSON is the seed.
"""

import json
import os
import re
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

_HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PROFILE_SLUG = "civil_rights"

# Generic broad terms every collection should avoid as keywords.
GENERIC_BROAD_TERMS = {
    "politics": 0.4, "history": 0.4, "society": 0.4,
    "community": 0.2, "education": 0.2, "leadership": 0.2,
}


@dataclass
class Event:
    name: str
    date: str = ""      # shown in parentheses in the clip taxonomy, e.g. "1955" or "1960+"
    period: str = ""    # grouping heading in the clip taxonomy, e.g. "1950s"


@dataclass
class VocabTerm:
    term: str
    definition: str = ""


@dataclass
class CollectionProfile:
    slug: str
    name: str
    description: str = ""
    status: str = "draft"                 # "draft" | "approved"

    # Wording used inside prompts
    subject: str = ""                     # mid-sentence form: "civil rights"
    subject_title: str = ""               # heading form: "Civil Rights"
    subject_article: str = ""             # "a" / "an" before subject; derived when empty
    community_term: str = ""              # what people take part in: "movement"
    participant_term: str = ""            # a person taking part: "activist"
    participation_term: str = ""          # the activity: "activism"
    evaluator_specialty: str = ""         # "the American Civil Rights Movement"
    history_scope: str = ""               # "Civil Rights history (1940s-1980s)"
    activity_examples: str = ""           # "protests, organizing, legal work"
    self_context_example: str = ""        # "the NAACP, which is..."
    topic_flow_example: str = ""          # "personal background -> specific events -> ..."
    summary_style_example: str = ""       # one good main-summary sentence

    # Scoring prompt examples (summary/chapter scorers)
    known_figures_examples: str = ""      # "Medgar Evers, Rosa Parks, Martin Luther King Jr."
    name_example_correct: str = ""        # a real name the transcript garbles: "Medgar Evers"
    name_example_garbled: str = ""        # how speech-to-text garbles it: "Megahevers"
    name_example_wrong: str = ""          # a different real name: "Malcolm X"
    feedback_add_example: str = ""        # a specific detail a scorer might ask to add

    # Taxonomy
    topics: List[str] = field(default_factory=list)
    events: List[Event] = field(default_factory=list)

    # Clip prompt examples
    clip_example_events: List[str] = field(default_factory=list)
    clip_example_keywords: List[str] = field(default_factory=list)
    clip_example_json: str = ""

    # Keywords
    broad_terms: Dict[str, float] = field(default_factory=lambda: dict(GENERIC_BROAD_TERMS))
    broad_substrings: List[str] = field(default_factory=list)
    broad_terms_examples: List[str] = field(default_factory=list)
    keyword_source: str = "profile"       # "profile" (vocabulary below) | "firestore" (legacy loader)
    vocabulary: List[VocabTerm] = field(default_factory=list)

    # Reference facts: inline facts win over facts_file; neither means no facts.
    facts_file: Optional[str] = None
    facts: Dict[str, Dict[str, str]] = field(default_factory=dict)

    # ── Convenience ─────────────────────────────────────────────────────

    @property
    def event_names(self) -> List[str]:
        return [e.name for e in self.events]

    def article(self) -> str:
        if self.subject_article:
            return self.subject_article
        return "an" if self.subject[:1].lower() in "aeiou" else "a"

    def missing_fields(self) -> List[str]:
        """Fields prompts need that are still empty. A profile should not be approved with any."""
        needed = [
            "subject", "subject_title", "community_term", "participant_term", "participation_term",
            "evaluator_specialty", "history_scope", "activity_examples", "self_context_example",
            "topic_flow_example", "summary_style_example", "known_figures_examples",
            "name_example_correct", "name_example_garbled", "name_example_wrong",
            "feedback_add_example", "clip_example_json",
        ]
        missing = [f for f in needed if not str(getattr(self, f)).strip()]
        if len(self.topics) < 2:
            missing.append("topics (at least 2)")
        if len(self.clip_example_events) < 2:
            missing.append("clip_example_events (2)")
        if not self.clip_example_keywords:
            missing.append("clip_example_keywords")
        return missing

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CollectionProfile":
        data = dict(data)
        data["events"] = [e if isinstance(e, Event) else Event(**e) for e in data.get("events", [])]
        data["vocabulary"] = [
            v if isinstance(v, VocabTerm) else VocabTerm(**v) for v in data.get("vocabulary", [])
        ]
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in known})

    # ── Placeholder values ──────────────────────────────────────────────

    def placeholders(self) -> Dict[str, str]:
        values = {
            "subject": self.subject,
            "subject_title": self.subject_title,
            "subject_article": self.article(),
            "community_term": self.community_term,
            "participant_term": self.participant_term,
            "participation_term": self.participation_term,
            "evaluator_specialty": self.evaluator_specialty,
            "history_scope": self.history_scope,
            "activity_examples": self.activity_examples,
            "self_context_example": self.self_context_example,
            "topic_flow_example": self.topic_flow_example,
            "summary_style_example": self.summary_style_example,
            "known_figures_examples": self.known_figures_examples,
            "name_example_correct": self.name_example_correct,
            "name_example_garbled": self.name_example_garbled,
            "name_example_wrong": self.name_example_wrong,
            "feedback_add_example": self.feedback_add_example,
            "topics_numbered_bold": "\n".join(f"{i}. **{t}**" for i, t in enumerate(self.topics, 1)),
            "events_by_period": _events_by_period(self.events),
            "topic_coverage_json": ",\n".join(f'"{t}": 0' for t in self.topics),
            "example_keywords_json": ",\n".join(json.dumps(k, ensure_ascii=False) for k in self.clip_example_keywords),
            "clip_example_json": self.clip_example_json,
        }
        for i, t in enumerate(self.topics, 1):
            values[f"topic_{i}"] = t
        for i, e in enumerate(self.clip_example_events, 1):
            values[f"example_event_{i}"] = e
        return values


def _events_by_period(events: List[Event]) -> str:
    groups: List[List[Event]] = []
    for e in events:
        if groups and groups[-1][0].period == e.period:
            groups[-1].append(e)
        else:
            groups.append([e])
    out = []
    for group in groups:
        lines = [f"**{group[0].period}:**"] if group[0].period else []
        lines += [f"- {e.name} ({e.date})" if e.date else f"- {e.name}" for e in group]
        out.append("\n".join(lines))
    return "\n\n".join(out)


# ── Rendering ──────────────────────────────────────────────────────────

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-z0-9_]+)\s*(?:\|\s*([a-z]+)\s*)?\}\}")
_FILTERS = {
    "upper": str.upper,
    "capitalize": lambda s: s[:1].upper() + s[1:],
}


def render_placeholders(text: str, profile: Optional["CollectionProfile"]) -> str:
    """Fill {{placeholders}} in a prompt from the profile."""
    if not text or "{{" not in text or profile is None:
        return text
    values = profile.placeholders()

    def value_for(m: "re.Match") -> Optional[str]:
        name, flt = m.group(1), m.group(2)
        if name not in values:
            return None
        v = values[name]
        return _FILTERS[flt](v) if flt in _FILTERS else v

    out_lines = []
    for line in text.split("\n"):
        m = _PLACEHOLDER_RE.fullmatch(line.strip())
        if m and "\n" in (values.get(m.group(1)) or ""):
            indent = line[: len(line) - len(line.lstrip())]
            out_lines.append("\n".join(indent + l if l else l for l in value_for(m).split("\n")))
            continue
        out_lines.append(_PLACEHOLDER_RE.sub(lambda mm: value_for(mm) if value_for(mm) is not None else mm.group(0), line))
    return "\n".join(out_lines)


# ── Checking a profile before approval ─────────────────────────────────

FIELD_LABELS = {
    "name": "Collection name",
    "subject": "Subject (in a sentence)",
    "subject_title": "Subject (as a heading)",
    "community_term": "Word for the community",
    "participant_term": "Word for a participant",
    "participation_term": "Word for taking part",
    "evaluator_specialty": "Evaluator's specialty",
    "history_scope": "Historical scope",
    "activity_examples": "Examples of activities",
    "self_context_example": "Self-explaining reference example",
    "topic_flow_example": "Typical topic flow",
    "summary_style_example": "Example summary sentence",
    "known_figures_examples": "Well-known people",
    "name_example_correct": "Name: correct spelling",
    "name_example_garbled": "Name: garbled by transcription",
    "name_example_wrong": "Name: a different real person",
    "feedback_add_example": "Example of a detail to add",
    "clip_example_json": "Example clip",
    "topics": "Main topics",
    "events": "Key events",
    "clip_example_events": "Example clip events",
    "clip_example_keywords": "Example clip keywords",
}

_UNFILLED_RE = re.compile(r"\{\{\s*([a-z0-9_]+)\s*(?:\|\s*[a-z]+\s*)?\}\}")


def check_profile(profile: "CollectionProfile", prompt_texts: Dict[str, str]) -> List[Dict[str, str]]:
    """Problems that should block approval, as [{"field", "message"}] in plain language.

    prompt_texts maps a prompt's name to its template text; each one is
    rendered with the profile to find placeholders it would leave unfilled.
    """
    problems: List[Dict[str, str]] = []

    def add(field_name: str, message: str) -> None:
        problems.append({"field": field_name, "message": message})

    if not profile.name.strip():
        add("name", "The collection needs a name.")
    for f in profile.missing_fields():
        key = f.split(" ")[0]
        label = FIELD_LABELS.get(key, key)
        if key == "topics":
            add("topics", "Add at least 2 main topics.")
        elif key == "clip_example_events":
            add(key, "Pick 2 key events to use in the example clip.")
        elif key == "clip_example_keywords":
            add(key, "Add at least one example clip keyword.")
        else:
            add(key, f"{label} is empty.")

    lowered = [t.strip().lower() for t in profile.topics]
    if any(not t for t in lowered):
        add("topics", "One of the main topics is blank.")
    if len(set(lowered)) != len(lowered):
        add("topics", "Two main topics have the same name.")
    names = [e.name.strip() for e in profile.events]
    if any(not n for n in names):
        add("events", "One of the key events has no name.")
    for e in profile.clip_example_events:
        if e not in names:
            add("clip_example_events", f'Example clip event "{e}" is not in the key events list.')

    if profile.clip_example_json.strip():
        try:
            parsed = json.loads(profile.clip_example_json)
            if not isinstance(parsed, dict):
                raise ValueError
        except ValueError:
            add("clip_example_json", "The example clip is not valid JSON (one {...} object).")

    unfilled: Dict[str, List[str]] = {}
    for prompt_name, text in prompt_texts.items():
        for m in _UNFILLED_RE.finditer(render_placeholders(text, profile)):
            unfilled.setdefault(m.group(1), [])
            if prompt_name not in unfilled[m.group(1)]:
                unfilled[m.group(1)].append(prompt_name)
    for name, where in sorted(unfilled.items()):
        hint = ""
        if name.startswith("topic_"):
            hint = f" The prompts need at least {name.split('_')[1]} main topics."
        elif name.startswith("example_event_"):
            hint = " Pick more example clip events."
        add(name, f"Placeholder {{{{{name}}}}} would be left unfilled in: {', '.join(where)}.{hint}")
    return problems


# ── Built-in profiles ──────────────────────────────────────────────────

def builtin_slugs() -> List[str]:
    return sorted(f[:-5] for f in os.listdir(_HERE) if f.endswith(".json"))


def load_builtin(slug: str = DEFAULT_PROFILE_SLUG) -> CollectionProfile:
    with open(os.path.join(_HERE, f"{slug}.json"), encoding="utf-8") as f:
        return CollectionProfile.from_dict(json.load(f))
