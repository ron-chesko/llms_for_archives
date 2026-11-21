"""Export format registry.

To add a new format:
1. Create UI/api/exporters/<format>.py with a class that inherits BaseExporter
2. Implement build() and set all class-level attributes
3. Call register(MyExporter()) at module level
4. Import the module in the auto-register block below
"""

from __future__ import annotations
from abc import ABC, abstractmethod


class BaseExporter(ABC):
    """Base class for all export format handlers."""

    name: str        # unique key: "ohms_chapters", "csv_clips", ...
    label: str       # short label for UI: "Chapters", "Clips"
    description: str # one sentence shown in the export modal
    mimetype: str    # "application/xml", "text/csv", "application/zip"
    extension: str   # file extension without dot: "xml", "csv", "zip"
    group: str       # section heading in the export modal: "OHMS XML", "CSV"
    requires: list[str]  # step names needed: ["summarization"], ["clips"]

    def can_export(self, available: dict[str, bool]) -> bool:
        return all(available.get(req, False) for req in self.requires)

    @abstractmethod
    def build(self, data: dict, defaults: dict) -> bytes:
        """
        Build the export payload.

        data keys: interview_name, metadata, chapters, clips_data,
                   engagement, segments, media_url, host
        defaults: export_settings dict (repository, rights, accession_prefix, …)
        Returns raw bytes ready to send as an HTTP response body.
        """


_REGISTRY: dict[str, BaseExporter] = {}


def register(exporter: BaseExporter) -> None:
    _REGISTRY[exporter.name] = exporter


def get_exporter(name: str) -> BaseExporter | None:
    return _REGISTRY.get(name)


def get_formats() -> list[dict]:
    """Metadata for all registered formats (no availability — caller adds that)."""
    return [
        {
            "name": e.name,
            "label": e.label,
            "description": e.description,
            "mimetype": e.mimetype,
            "extension": e.extension,
            "group": e.group,
            "requires": e.requires,
        }
        for e in _REGISTRY.values()
    ]


# ── Auto-register built-in formats (order controls display order) ──────
from api.exporters import ohms        # noqa: E402, F401
from api.exporters import csv_export  # noqa: E402, F401
