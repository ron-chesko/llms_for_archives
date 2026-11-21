"""
Document type registry — controls which pipeline steps are active and
what metadata fields are rendered for a given document type.

Built-in types:
  interview — oral history / interview transcript (all steps, OHMS exports)
  lecture   — recorded lecture (no engagement/clips, CSV-focused)
  podcast   — podcast episode (chapters + summary only)

To add a new type, create a DocumentType and call register().
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class FieldDef:
    label: str
    type: str          # "text" | "textarea" | "tags"
    placeholder: str = ""
    required: bool = False


@dataclass
class MetadataSchema:
    fields: Dict[str, FieldDef]
    field_order: List[str]

    def to_dict(self) -> dict:
        return {
            "fields": {
                k: {
                    "label": v.label,
                    "type": v.type,
                    "placeholder": v.placeholder,
                    "required": v.required,
                }
                for k, v in self.fields.items()
            },
            "field_order": self.field_order,
        }


@dataclass
class DocumentType:
    name: str
    label: str
    description: str
    steps: List[str]              # step IDs active for this type
    metadata_schema: MetadataSchema
    default_exporters: List[str]  # registry keys from api/exporters

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "label": self.label,
            "description": self.description,
            "steps": self.steps,
            "metadata_schema": self.metadata_schema.to_dict(),
            "default_exporters": self.default_exporters,
        }


_REGISTRY: Dict[str, DocumentType] = {}


def register(doc_type: DocumentType) -> None:
    _REGISTRY[doc_type.name] = doc_type


def get_doc_type(name: str) -> Optional[DocumentType]:
    return _REGISTRY.get(name) or _REGISTRY.get("interview")


def get_all() -> List[DocumentType]:
    return list(_REGISTRY.values())


# ── Built-in document types ────────────────────────────────────────────

_INTERVIEW_SCHEMA = MetadataSchema(
    fields={
        "interviewee_name": FieldDef("Interviewee", "text", "Full name"),
        "interviewer_name": FieldDef("Interviewer", "text", "Full name"),
        "interview_date":   FieldDef("Interview date", "text", "YYYY-MM-DD"),
        "location":         FieldDef("Location", "text", "City, State"),
        "organization":     FieldDef("Organization", "text"),
        "description":      FieldDef("Description", "textarea", "Brief description of the interview"),
        "subjects":         FieldDef("Subjects", "tags", "Add subject and press Enter"),
        "language":         FieldDef("Language", "text", "en"),
    },
    field_order=[
        "interviewee_name", "interviewer_name", "interview_date",
        "location", "organization", "description", "subjects", "language",
    ],
)

register(DocumentType(
    name="interview",
    label="Interview",
    description="Oral history / interview transcript",
    steps=["labeling", "toc", "chapterization", "summarization", "questions", "tuning", "engagement", "clips"],
    metadata_schema=_INTERVIEW_SCHEMA,
    default_exporters=[
        "ohms_chapters", "ohms_clips", "ohms_both",
        "csv_chapters", "csv_clips", "csv_engagement",
    ],
))


_LECTURE_SCHEMA = MetadataSchema(
    fields={
        "speaker_name":  FieldDef("Speaker", "text", "Full name"),
        "institution":   FieldDef("Institution", "text"),
        "course_title":  FieldDef("Course / series", "text"),
        "lecture_date":  FieldDef("Lecture date", "text", "YYYY-MM-DD"),
        "description":   FieldDef("Description", "textarea", "Brief description of the lecture"),
        "subjects":      FieldDef("Subjects", "tags", "Add subject and press Enter"),
        "language":      FieldDef("Language", "text", "en"),
    },
    field_order=[
        "speaker_name", "institution", "course_title",
        "lecture_date", "description", "subjects", "language",
    ],
)

register(DocumentType(
    name="lecture",
    label="Lecture",
    description="Recorded lecture or educational talk",
    steps=["labeling", "toc", "chapterization", "summarization"],
    metadata_schema=_LECTURE_SCHEMA,
    default_exporters=["csv_chapters"],
))


_PODCAST_SCHEMA = MetadataSchema(
    fields={
        "show_name":      FieldDef("Show name", "text"),
        "episode_title":  FieldDef("Episode title", "text"),
        "episode_number": FieldDef("Episode number", "text", "e.g. S02E04"),
        "host_name":      FieldDef("Host(s)", "text"),
        "guest_names":    FieldDef("Guest(s)", "tags", "Add guest and press Enter"),
        "release_date":   FieldDef("Release date", "text", "YYYY-MM-DD"),
        "description":    FieldDef("Description", "textarea", "Episode summary"),
        "subjects":       FieldDef("Tags", "tags", "Add tag and press Enter"),
        "language":       FieldDef("Language", "text", "en"),
    },
    field_order=[
        "show_name", "episode_title", "episode_number",
        "host_name", "guest_names", "release_date",
        "description", "subjects", "language",
    ],
)

register(DocumentType(
    name="podcast",
    label="Podcast",
    description="Podcast episode transcript",
    steps=["labeling", "toc", "chapterization", "summarization"],
    metadata_schema=_PODCAST_SCHEMA,
    default_exporters=["csv_chapters"],
))
