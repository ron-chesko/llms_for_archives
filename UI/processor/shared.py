"""
Shared state, constants, and utilities used across all processor modules.
"""

import os
import re
import json
import time
from typing import Callable, Dict, Any, List, Optional, Tuple
from openai import OpenAI
from difflib import SequenceMatcher

from .profiles import CollectionProfile, load_builtin, render_placeholders


# Topics and events come from the collection profile (ctx.profile.topics,
# ctx.profile.event_names) — see processor/profiles/.

# ── Model choice ───────────────────────────────────────────────────────
# The user picks one model for the whole pipeline. A Claude model runs every
# step on that model; "openai" keeps each step's built-in GPT model.

CLAUDE_MODELS = {
    "claude-opus-5-5": "Claude Opus 5.5",
    "claude-sonnet-5-5": "Claude Sonnet 5.5",
    "claude-haiku-5-5": "Claude Haiku 5.5",
}
OPENAI_CHOICE = "openai"
DEFAULT_CLAUDE_MODEL = "claude-opus-5-5"


def model_options() -> List[Dict[str, str]]:
    """Choices for the model picker, default first."""
    options = [{"id": m, "label": label, "provider": "anthropic"} for m, label in CLAUDE_MODELS.items()]
    options.append({"id": OPENAI_CHOICE, "label": "OpenAI (GPT-4o / GPT-4o-mini per step)", "provider": "openai"})
    return options


def is_claude_key(api_key: str) -> bool:
    return (api_key or "").startswith("sk-ant-")


def resolve_model_choice(choice: Optional[str], api_key: str) -> str:
    """The pipeline model for a picker choice; with no choice, follow the key's provider."""
    if not choice:
        return DEFAULT_CLAUDE_MODEL if is_claude_key(api_key) else OPENAI_CHOICE
    if choice not in CLAUDE_MODELS and choice != OPENAI_CHOICE:
        raise ValueError(f"Unknown model '{choice}'")
    return choice


def key_model_mismatch(api_key: str, choice: str) -> Optional[str]:
    """A plain-language error when the key clearly belongs to the other provider, else None."""
    key = (api_key or "").strip()
    if not key or key == "dev-mode":
        return None
    if choice in CLAUDE_MODELS and not is_claude_key(key):
        return "A Claude model is selected, but this is not a Claude API key (Claude keys start with sk-ant-)."
    if choice == OPENAI_CHOICE and is_claude_key(key):
        return "OpenAI is selected, but this is a Claude API key. Pick a Claude model or enter an OpenAI key."
    return None


# ── Per-token pricing (USD per token) ──────────────────────────────────
# OpenAI: https://openai.com/api/pricing/  (legacy models, still active)
# Claude: https://platform.claude.com/docs/en/about-claude/pricing
# cache_read is the price of prompt tokens served from Claude's prompt cache;
# cache writes cost 1.25x input. Update these when rates change.

MODEL_RATES = {
    "gpt-4o":            {"input": 2.50 / 1_000_000, "output": 10.00 / 1_000_000},
    "gpt-4o-mini":       {"input": 0.15 / 1_000_000, "output":  0.60 / 1_000_000},
    "claude-opus-5-5":   {"input": 4.00 / 1_000_000, "output": 20.00 / 1_000_000, "cache_read": 0.20 / 1_000_000},
    "claude-sonnet-5-5": {"input": 2.00 / 1_000_000, "output": 10.00 / 1_000_000, "cache_read": 0.20 / 1_000_000},
    # Haiku 5.5 rates are for prompts up to 100K tokens; cache_read assumed at 0.1x input.
    "claude-haiku-5-5":  {"input": 0.10 / 1_000_000, "output":  0.50 / 1_000_000, "cache_read": 0.01 / 1_000_000},
}


def _cost_for_call(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    cache_write_tokens: int = 0,
    cache_read_tokens: int = 0,
) -> float:
    """Compute USD cost for a single API call."""
    rates = MODEL_RATES.get(model)
    if not rates:
        # Unknown model — fall back to gpt-4o rates as conservative estimate
        rates = MODEL_RATES["gpt-4o"]
    return (
        prompt_tokens * rates["input"]
        + cache_write_tokens * rates["input"] * 1.25
        + cache_read_tokens * rates.get("cache_read", rates["input"])
        + completion_tokens * rates["output"]
    )


# ── Processor Context ──────────────────────────────────────────────────
# Lightweight object that holds all shared state. Passed to every module.

class ProcessorContext:
    """Holds the model client, collection profile, facts, rubric, keywords, and config."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        chapter_block_size: int = 23,
        min_chapter_words: int = 75,
        max_chapter_length_ratio: float = 2.0,
        use_keyword_collection: bool = True,
        rubric_path: str = 'StandardizedRubric_1.md',
        toc_model: str = "gpt-4o-mini",
        prompts_dir: str = 'processor_prompts',
        facts_path: Optional[str] = None,
        profile: Optional[CollectionProfile] = None,
        llm_model: Optional[str] = None,
    ):
        """facts_path: overrides the profile's facts_file. Leave None to use the profile.
        llm_model: a CLAUDE_MODELS id or "openai"; None follows the key's provider."""
        self.api_key = api_key or os.getenv('ANTHROPIC_API_KEY') or os.getenv('OPENAI_API_KEY')
        if not self.api_key:
            raise ValueError("API key required. Enter a Claude or OpenAI key, or set ANTHROPIC_API_KEY / OPENAI_API_KEY.")

        self.llm_model = resolve_model_choice(llm_model, self.api_key)
        self.provider = "anthropic" if self.llm_model in CLAUDE_MODELS else "openai"
        if self.provider == "anthropic":
            import anthropic
            self.client = anthropic.Anthropic(api_key=self.api_key)
        else:
            self.client = OpenAI(api_key=self.api_key)
        self.toc_model = toc_model
        self.chapter_block_size = chapter_block_size
        self.min_chapter_words = min_chapter_words
        self.max_chapter_length_ratio = max_chapter_length_ratio
        self.use_keyword_collection = use_keyword_collection
        self.prompts_dir = prompts_dir
        self.profile: CollectionProfile = profile or load_builtin()

        # Facts — inline profile facts, else a facts file, else none
        self.facts: Dict[str, Any] = {}
        if self.profile.facts:
            self.facts = dict(self.profile.facts)
            print(f"Loaded {len(self.facts)} historical facts from profile '{self.profile.slug}'")
        elif facts_path or self.profile.facts_file:
            self._load_facts(facts_path or self.profile.facts_file)
        else:
            print(f"No reference facts for profile '{self.profile.slug}'")

        # Rubric
        self.rubric = ""
        if rubric_path and os.path.exists(rubric_path):
            try:
                with open(rubric_path, 'r', encoding='utf-8') as f:
                    self.rubric = f.read()
                print(f"Loaded rubric from {rubric_path}")
            except Exception as e:
                print(f"Could not load rubric: {e}")

        # Token usage counter (accumulated across all API calls)
        self.total_tokens_used: int = 0

        # ── Cost tracking ──────────────────────────────────────────
        # Each API call appends a record here.
        self.call_log: List[Dict[str, Any]] = []
        self.total_prompt_tokens: int = 0
        self.total_completion_tokens: int = 0
        self.total_cost_usd: float = 0.0

        # Keywords
        self.standard_keywords: List[str] = []
        self.keyword_definitions: Dict[str, str] = {}
        if use_keyword_collection:
            if self.profile.keyword_source == "firestore":
                self._load_keyword_collection()
            elif self.profile.vocabulary:
                self.standard_keywords = sorted(v.term for v in self.profile.vocabulary)
                self.keyword_definitions = {v.term: v.definition for v in self.profile.vocabulary}
                print(f"Loaded {len(self.standard_keywords)} keywords from profile '{self.profile.slug}'")
            else:
                self.use_keyword_collection = False

        # Attached by app.py after context creation (optional)
        self.logger = None
        self.progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None

    def _load_facts(self, facts_path: str):
        try:
            with open(facts_path, 'r') as f:
                self.facts = json.load(f)
            print(f"Loaded {len(self.facts)} historical facts")
        except FileNotFoundError:
            print("No facts file found")
            self.facts = {}

    def _load_keyword_collection(self):
        try:
            from firebase_config import get_firebase_config, get_service_account_path, setup_firebase_environment
            from firebase_data_manager import FirebaseDataManager

            print("Loading standardized keywords from Firestore...")
            setup_firebase_environment()

            firebase_config = get_firebase_config()
            service_account_path = get_service_account_path()

            data_manager = FirebaseDataManager(
                firebase_config=firebase_config,
                service_account_path=service_account_path
            )

            if not data_manager.db:
                print("Could not connect to Firebase, using fallback keywords")
                self.use_keyword_collection = False
                return

            for collection_name in ['events_and_topics', 'keywords_cleaned', 'keywords']:
                try:
                    keywords_ref = data_manager.db.collection(collection_name)
                    docs = keywords_ref.stream()
                    keywords_data = []
                    for doc in docs:
                        doc_data = doc.to_dict()
                        keyword = doc_data.get('keyword', doc.id)
                        definition = doc_data.get('definition', '')
                        keywords_data.append(keyword)
                        self.keyword_definitions[keyword] = definition

                    if keywords_data:
                        self.standard_keywords = sorted(keywords_data)
                        print(f"Loaded {len(self.standard_keywords)} keywords from '{collection_name}'")
                        return
                except Exception as e:
                    print(f"Could not load from '{collection_name}': {e}")
                    continue

            print("Could not load keywords from any collection, using fallback")
            self.use_keyword_collection = False

        except Exception as e:
            print(f"Error loading keyword collection: {e}")
            self.use_keyword_collection = False

    def get_cost_summary(self) -> Dict[str, Any]:
        """Return a summary of all API costs so far."""
        return {
            "total_calls": len(self.call_log),
            "total_prompt_tokens": self.total_prompt_tokens,
            "total_completion_tokens": self.total_completion_tokens,
            "total_tokens": self.total_tokens_used,
            "total_cost_usd": round(self.total_cost_usd, 6),
            "calls": self.call_log,
        }


# ── Model call ─────────────────────────────────────────────────────────

def call_openai_json(
    ctx: ProcessorContext,
    system_prompt: str,
    user_prompt: str,
    model: str = "gpt-4o",
    max_tokens: int = 1500
) -> Dict[str, Any]:
    """Send system+user prompt to the session's model, return parsed JSON dict.

    Every step calls this one function. `model` is the step's built-in GPT model;
    when the session uses Claude, the request goes to ctx.llm_model instead and
    `model` only sets how hard Claude thinks (see _call_claude_json).

    {{placeholders}} in either prompt are filled from ctx.profile here, so every
    step — and every prompt edited in the UI — gets the collection's wording.
    """
    system_prompt = render_placeholders(system_prompt, ctx.profile)
    user_prompt = render_placeholders(user_prompt, ctx.profile)
    if ctx.provider == "anthropic":
        return _call_claude_json(ctx, system_prompt, user_prompt, model, max_tokens)
    max_retries = 3
    for attempt in range(max_retries):
        try:
            response = ctx.client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                max_tokens=max_tokens,
                temperature=0.2,
                response_format={"type": "json_object"}
            )

            content = response.choices[0].message.content
            if hasattr(response, 'usage') and response.usage:
                prompt_tok = response.usage.prompt_tokens or 0
                completion_tok = response.usage.completion_tokens or 0
                total_tok = response.usage.total_tokens or 0

                call_cost = _cost_for_call(model, prompt_tok, completion_tok)

                # Accumulate totals
                ctx.total_tokens_used += total_tok
                ctx.total_prompt_tokens += prompt_tok
                ctx.total_completion_tokens += completion_tok
                ctx.total_cost_usd += call_cost

                # Log this call
                ctx.call_log.append({
                    "model": model,
                    "prompt_tokens": prompt_tok,
                    "completion_tokens": completion_tok,
                    "total_tokens": total_tok,
                    "cost_usd": round(call_cost, 6),
                })

            try:
                parsed = json.loads(content)
                return clean_markdown_from_dict(parsed)
            except json.JSONDecodeError as e:
                print(f"Error parsing JSON response: {e}")
                print(f"Raw response: {content}")
                return {"error": f"Failed to parse JSON: {str(e)}"}

        except Exception as e:
            error_str = str(e)
            if "429" in error_str and attempt < max_retries - 1:
                wait = 2 ** attempt
                print(f"Rate limited (429). Waiting {wait}s before retry {attempt + 2}/{max_retries}...")
                time.sleep(wait)
                continue
            print(f"Error calling OpenAI API: {e}")
            return {"error": f"API call failed: {error_str}"}


# Claude has no "any JSON object" mode (structured outputs need a fixed schema,
# which would break prompts users edit), so the prompt asks for bare JSON and
# _parse_json_reply tolerates code fences or stray text around it.
CLAUDE_JSON_INSTRUCTION = (
    "\n\nRespond with one JSON object only, with no code fences and no text before or after it."
)
# Steps written for GPT-4o-mini are the light ones; think less on those.
_CLAUDE_EFFORT_FOR_STEP_MODEL = {"gpt-4o-mini": "low", "gpt-4o": "medium"}
# Claude always thinks before answering, and thinking counts toward max_tokens.
CLAUDE_THINKING_HEADROOM = 16000
# Server-side refusal fallback ("default" picks the fallback model per refusal category).
# Not offered for Haiku 5.5, which has no server-side fallback.
_CLAUDE_FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5"}


def _call_claude_json(
    ctx: ProcessorContext,
    system_prompt: str,
    user_prompt: str,
    step_model: str,
    max_tokens: int,
) -> Dict[str, Any]:
    import anthropic

    model = ctx.llm_model
    request: Dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens + CLAUDE_THINKING_HEADROOM,
        # Each step's system prompt repeats across chunks, chapters and clip batches; cache it.
        "system": [{
            "type": "text",
            "text": system_prompt + CLAUDE_JSON_INSTRUCTION,
            "cache_control": {"type": "ephemeral"},
        }],
        "messages": [{"role": "user", "content": user_prompt}],
        "output_config": {"effort": _CLAUDE_EFFORT_FOR_STEP_MODEL.get(step_model, "medium")},
    }
    if model in _CLAUDE_FALLBACK_MODELS:
        request["extra_headers"] = {"anthropic-beta": "server-side-fallback-2026-07-01"}
        request["extra_body"] = {"fallbacks": "default"}

    try:
        # Streaming avoids HTTP timeouts on long replies; the SDK retries 429/5xx itself.
        with ctx.client.messages.stream(**request) as stream:
            response = stream.get_final_message()
    except anthropic.AuthenticationError:
        return {"error": "API call failed: the Claude API key was rejected"}
    except anthropic.RateLimitError as e:
        return {"error": f"API call failed: Claude rate limit reached ({e.message})"}
    except anthropic.APIStatusError as e:
        print(f"Error calling Claude API ({e.status_code}): {e.message}")
        return {"error": f"API call failed: {e.status_code} {e.message}"}
    except anthropic.APIConnectionError as e:
        return {"error": f"API call failed: could not reach the Claude API ({e})"}

    _record_claude_usage(ctx, model, response.usage)

    if response.stop_reason == "refusal":
        category = getattr(response.stop_details, "category", None) if response.stop_details else None
        return {"error": f"Claude declined this request (category: {category or 'unspecified'})"}
    if response.stop_reason == "max_tokens":
        return {"error": "Claude's reply was cut off at max_tokens"}

    text = "".join(b.text for b in response.content if b.type == "text")
    return _parse_json_reply(text)


def _record_claude_usage(ctx: ProcessorContext, model: str, usage: Any) -> None:
    prompt_tok = usage.input_tokens or 0
    cache_write = usage.cache_creation_input_tokens or 0
    cache_read = usage.cache_read_input_tokens or 0
    completion_tok = usage.output_tokens or 0
    total_prompt = prompt_tok + cache_write + cache_read
    call_cost = _cost_for_call(model, prompt_tok, completion_tok, cache_write, cache_read)

    ctx.total_tokens_used += total_prompt + completion_tok
    ctx.total_prompt_tokens += total_prompt
    ctx.total_completion_tokens += completion_tok
    ctx.total_cost_usd += call_cost
    ctx.call_log.append({
        "model": model,
        "prompt_tokens": total_prompt,
        "completion_tokens": completion_tok,
        "total_tokens": total_prompt + completion_tok,
        "cache_read_tokens": cache_read,
        "cache_write_tokens": cache_write,
        "cost_usd": round(call_cost, 6),
    })


def _parse_json_reply(text: str) -> Dict[str, Any]:
    """Parse a JSON object from a model reply, tolerating ```json fences or text around it."""
    candidate = text.strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", candidate, re.S)
    if fenced:
        candidate = fenced.group(1)
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        start, end = candidate.find("{"), candidate.rfind("}")
        try:
            parsed = json.loads(candidate[start:end + 1]) if 0 <= start < end else None
        except json.JSONDecodeError:
            parsed = None
    if not isinstance(parsed, dict):
        print(f"Error parsing JSON response. Raw response: {text[:500]}")
        return {"error": "Failed to parse JSON from the model's reply"}
    return clean_markdown_from_dict(parsed)


# ── Prompt loading ─────────────────────────────────────────────────────

def load_prompt(ctx: ProcessorContext, filename: str) -> str:
    """Load a prompt file from the prompts directory."""
    path = os.path.join(ctx.prompts_dir, filename)
    with open(path, 'r', encoding='utf-8') as f:
        return f.read()


# ── Facts helpers ──────────────────────────────────────────────────────

def get_relevant_facts(ctx: ProcessorContext, text: str) -> List[Dict[str, str]]:
    """Scan text for known events, return matching facts."""
    relevant = []
    text_lower = text.lower()
    for event_name, fact_data in ctx.facts.items():
        if event_name.lower() in text_lower:
            relevant.append({
                "event": event_name,
                "summary": fact_data.get("summary", "")
            })
    return relevant


def format_facts_for_prompt(facts: List[Dict[str, str]]) -> str:
    """Format facts list into text appendable to a prompt."""
    if not facts:
        return ""
    lines = ["\n\nVERIFIED HISTORICAL FACTS (use for accuracy, do not penalize summary for missing facts not in transcript):"]
    for fact in facts:
        lines.append(f"- {fact['event']}: {fact['summary']}")
    return "\n".join(lines)


def format_primary_source_for_prompt(info: Optional[Dict[str, Any]]) -> str:
    """Format interviewee primary source metadata as a prompt block."""
    if not info:
        return ""
    field_labels = [
        ("birth_date", "Birth date"),
        ("birth_place", "Birth place"),
        ("death_date", "Death date"),
        ("interviewer", "Interviewer"),
        ("interview_location", "Interview location"),
        ("interview_date", "Interview date"),
        ("biographical_history", "Biographical history"),
        ("summary", "Reference summary"),
    ]
    lines = ["\n\nINTERVIEWEE REFERENCE INFORMATION (authoritative source — use for correct spellings, dates, and facts):"]
    for key, label in field_labels:
        val = info.get(key)
        if val:
            lines.append(f"{label}: {val}")
    if len(lines) == 1:
        return ""
    return "\n".join(lines)


# ── Keyword helpers ────────────────────────────────────────────────────

def match_keyword_to_standard(ctx: ProcessorContext, ai_keyword: str) -> str:
    if not ctx.use_keyword_collection or not ctx.standard_keywords:
        return ai_keyword

    ai_lower = ai_keyword.lower().strip()

    # Exact match
    for sk in ctx.standard_keywords:
        if sk.lower() == ai_lower:
            return sk

    # Substring match
    substring_matches = []
    for sk in ctx.standard_keywords:
        if ai_lower in sk.lower():
            substring_matches.append((sk, len(sk)))
    if substring_matches:
        return min(substring_matches, key=lambda x: x[1])[0]

    # Fuzzy match
    best_match = None
    best_sim = 0.0
    for sk in ctx.standard_keywords:
        sim = SequenceMatcher(None, ai_lower, sk.lower()).ratio()
        if sim > best_sim and sim >= 0.6:
            best_sim = sim
            best_match = sk

    if best_match:
        print(f"Matched '{ai_keyword}' -> '{best_match}' (similarity: {best_sim:.2f})")
        return best_match

    print(f"No standard keyword match found for '{ai_keyword}' - using original")
    return ai_keyword


def get_keyword_context_for_ai(ctx: ProcessorContext) -> str:
    if not ctx.use_keyword_collection or not ctx.standard_keywords:
        return ""
    sample = ctx.standard_keywords[:50]
    context = "Available standardized keywords:\n" + ", ".join(sample)
    if len(ctx.standard_keywords) > 50:
        context += f"\n... and {len(ctx.standard_keywords) - 50} more keywords available."
    return context


def calculate_keyword_relevance(
    ai_keyword: str,
    matched_keyword: str,
    ai_position: int,
    profile: Optional[CollectionProfile] = None,
) -> float:
    position_score = 1.0 - (ai_position * 0.1)
    similarity = SequenceMatcher(None, ai_keyword.lower(), matched_keyword.lower()).ratio()

    if ai_keyword.lower() == matched_keyword.lower():
        match_quality = 1.0
    elif ai_keyword.lower() in matched_keyword.lower() or matched_keyword.lower() in ai_keyword.lower():
        match_quality = 0.9
    else:
        match_quality = similarity

    length_bonus = min(0.2, len(matched_keyword.split()) * 0.05)
    specificity_penalty = _calculate_specificity_penalty(matched_keyword, profile or load_builtin())

    relevance = (position_score * 0.4) + (match_quality * 0.5) + length_bonus - specificity_penalty
    return round(max(0.1, relevance), 3)


def _calculate_specificity_penalty(keyword: str, profile: CollectionProfile) -> float:
    """Penalize keywords the profile marks as too broad to be useful."""
    kw = keyword.lower().strip()
    if kw in profile.broad_terms:
        return profile.broad_terms[kw]
    for broad in profile.broad_substrings:
        if broad in kw and len(kw.split()) == 1:
            return 0.1
    return 0.0


# ── Text utilities ─────────────────────────────────────────────────────

def clean_markdown_from_dict(data: Dict[str, Any]) -> Dict[str, Any]:
    cleaned = {}
    for key, value in data.items():
        if isinstance(value, str):
            v = re.sub(r'[#*_`]', '', value)
            v = re.sub(r'\s+', ' ', v).strip()
            cleaned[key] = v
        elif isinstance(value, list):
            cleaned_list = []
            for item in value:
                if isinstance(item, str):
                    item = re.sub(r'[#*_`]', '', item)
                    item = re.sub(r'\s+', ' ', item).strip()
                cleaned_list.append(item)
            cleaned[key] = cleaned_list
        else:
            cleaned[key] = value
    return cleaned


def seconds_to_time_format(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def get_current_timestamp() -> str:
    from datetime import datetime
    return datetime.now().isoformat()


def report_progress(ctx: ProcessorContext, step: str, current: int, total: int, detail: str) -> None:
    callback = getattr(ctx, "progress_callback", None)
    if callback:
        callback({
            "step": step,
            "current": current,
            "total": total,
            "detail": detail,
        })
