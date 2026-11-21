"""
Oral history processor

Split from openai_processor.py into step-based modules.
Each module corresponds to one step of the pipeline. Collection-specific
wording, topics and events come from a CollectionProfile (processor/profiles/);
the default is the Civil Rights History Project profile.

Usage:
    from processor import ProcessorContext, load_builtin
    ctx = ProcessorContext(profile=load_builtin("civil_rights"))
    from processor.blocking import build_text_blocks
    from processor.labeling import label_text_blocks
    from processor.toc import build_hierarchical_toc
    from processor.chapterization import detect_topic_transitions
    from processor.summarization import generate_main_summary, generate_chapters
    from processor.tuning import score_summary, score_chapter, run_tuning_loop
    from processor.engagement import run_engagement_scoring

Step Registry (for extensibility):
    from processor.step_registry import register_step, get_all_steps, PipelineStep
"""

from .shared import ProcessorContext
from .profiles import CollectionProfile, load_builtin, DEFAULT_PROFILE_SLUG

__all__ = [
    "ProcessorContext",
    "CollectionProfile",
    "load_builtin",
    "DEFAULT_PROFILE_SLUG",
]