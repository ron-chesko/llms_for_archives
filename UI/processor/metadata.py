"""
Interview-level metadata extraction.

Distinct from assign_metadata_*.txt (chapter-level category/event tagging).
This step extracts structured fields describing the interview itself:
interviewee, interviewer, date, location, organization, description, subjects.
"""

import os
from typing import Any

from processor.shared import ProcessorContext, call_openai_json


_METADATA_FIELDS = [
    "interviewee_name",
    "interviewer_name",
    "interview_date",
    "location",
    "organization",
    "description",
    "subjects",
    "language",
]

_DEFAULT_METADATA = {field: None for field in _METADATA_FIELDS}
_DEFAULT_METADATA["subjects"] = []
_DEFAULT_METADATA["language"] = "en"


def extract_interview_metadata(
    ctx: ProcessorContext,
    transcript_head: str,
    primary_source_info: dict | None,
    system_prompt: str,
    user_prompt: str,
) -> dict[str, Any]:
    """
    Call the LLM to extract interview metadata from the transcript header.

    primary_source_info values take precedence over LLM-inferred values —
    the user's explicit entry always wins.
    """
    archivist_context = _format_archivist_context(primary_source_info)

    filled_user = user_prompt.replace(
        "{transcript_head}", transcript_head[:4000]
    ).replace(
        "{archivist_context}", archivist_context
    )

    result = call_openai_json(
        ctx,
        system_prompt=system_prompt,
        user_prompt=filled_user,
        model="gpt-4o-mini",
        max_tokens=600,
    )

    if "error" in result:
        return {**_DEFAULT_METADATA, "_error": result["error"]}

    # Normalise: ensure all expected fields are present
    metadata = {**_DEFAULT_METADATA, **{k: result.get(k) for k in _METADATA_FIELDS}}

    # Archivist-provided values always win
    if primary_source_info:
        for field, value in primary_source_info.items():
            if value and field in metadata:
                metadata[field] = value

    return metadata


def _format_archivist_context(info: dict | None) -> str:
    if not info:
        return "No archivist-provided metadata available."
    lines = ["Archivist-provided metadata (takes precedence if present):"]
    for k, v in info.items():
        if v:
            lines.append(f"  {k}: {v}")
    return "\n".join(lines) if len(lines) > 1 else "No archivist-provided metadata available."
