"""Experimental local LLM provider support (task 123).

This module is deliberately *separate* from the CLI provider registry in
:mod:`app.llm_providers`. ADR-009 scopes that registry to CLI workers that
drive the high-risk ``auto`` resume-tailoring flow and explicitly excludes
hosted/HTTP-API providers. The local LLM here is an opt-in, experimental
subsystem for *low-risk* tasks (job-description summary, ATS keyword
extraction, email classification, and — experimentally — resume
suggestions). It must never silently take over full resume tailoring,
claim auditing, or recruiter review; Claude Code remains the default for
those (see :data:`TASK_RISK` and :func:`local_allowed_for_task`).

The subsystem has three parts:

1. **Config + persistence** — a :class:`LocalLLMConfig` stored as JSON in
   the existing :class:`~app.models.AppSetting` key/value table, mirroring
   the masking pattern from :mod:`app.gmail_settings` so an optional API
   key never leaves the backend in plaintext.
2. **Task policy** — :func:`local_allowed_for_task` and friends decide,
   for each task, whether the local provider may run it. High-risk tasks
   default to Claude Code and require an explicit per-task opt-in.
3. **Client** — :class:`LocalLLMClient`, a tiny OpenAI-compatible chat
   client built on the standard library (``urllib``) with JSON-schema
   validation and a single repair retry. No new dependency is added.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from .context_budget import (
    ContextBudget,
    build_context_budget,
    check_context_budget,
)
from .db import SessionLocal
from .local_llm_diagnostics import (
    OUTPUT_STATUS_CONTENT_INVALID_JSON,
    OUTPUT_STATUS_CONTENT_SCHEMA_INVALID,
    OUTPUT_STATUS_CONTENT_VALID,
    OUTPUT_STATUS_THINKING_ONLY,
    OUTPUT_STATUS_TRUNCATED,
    STATUS_FAILED,
    STATUS_FALLBACK,
    STATUS_SUCCEEDED,
    TIMEOUT_CONNECT,
    TIMEOUT_GENERATION,
    TIMEOUT_READ,
    TIMEOUT_STALLED,
    TRANSPORT_STATUS_COMPLETED,
    TRANSPORT_STATUS_FAILED,
    TRANSPORT_STATUS_TIMEOUT,
    diagnostics_store,
)
from .llm_providers import CLAUDE_CODE_PROVIDER_ID
from .models import AppSetting


logger = logging.getLogger(__name__)


LOCAL_LLM_SETTING_KEY = "local_llm_config"

API_KEY_PREVIEW_MASK = "•" * 8  # 8 bullets, matches gmail_settings

# Supported local provider modes. ``openai_compatible`` covers most local
# servers (vLLM, LM Studio, llama.cpp's server, and Ollama's ``/v1``
# OpenAI-compatible surface); it speaks ``POST {base_url}/chat/completions``.
# ``ollama`` is the native-Ollama mode and speaks ``POST {base_url}/api/chat``
# at the server root — the two providers use different endpoints and request
# shapes (task 129).
PROVIDER_OPENAI_COMPATIBLE = "openai_compatible"
PROVIDER_OLLAMA = "ollama"
SUPPORTED_PROVIDER_MODES = (PROVIDER_OPENAI_COMPATIBLE, PROVIDER_OLLAMA)

DEFAULT_BASE_URL = "http://localhost:11434/v1"
DEFAULT_MODEL = "llama3.1:8b"
DEFAULT_TIMEOUT_SECONDS = 60
# Ollama-native models often pay a large first-token / model-load cost on a
# cold start, so a freshly loaded model can take well over a minute to answer
# the first preflight task. The 60s default cuts those off and silently forces
# the deterministic fallback on every run, making the local provider look
# "broken" when it is merely cold. When the user has *not* explicitly
# configured a timeout, the Ollama-native provider therefore gets a longer
# default; an explicit user value always overrides it (task 130).
DEFAULT_OLLAMA_TIMEOUT_SECONDS = 180
DEFAULT_CONTEXT_WINDOW_TOKENS = 8192
DEFAULT_RESERVED_OUTPUT_TOKENS = 1200
DEFAULT_MAX_INPUT_TOKENS = 6500
DEFAULT_ALLOW_COMPRESSION = True
DEFAULT_ALLOW_FALLBACK = True
DEFAULT_ABORT_ON_OVER_BUDGET = False
DEFAULT_OLLAMA_STREAM_IDLE_TIMEOUT_SECONDS = 60.0
OLLAMA_STREAM_IDLE_TIMEOUT_ENV = "LOCAL_LLM_OLLAMA_STREAM_IDLE_TIMEOUT_SECONDS"

# ---- Reasoning ("thinking") controls (task 131) ----------------------
#
# Reasoning-capable local models (DeepSeek-R1, Qwen3, and other Ollama
# models) emit chain-of-thought — usually wrapped in ``<think>...</think>``
# markers — *before* the JSON object the preflight pipeline expects. That
# prose makes :func:`validate_json_payload` fail and discards an otherwise
# usable answer. ``thinking_mode`` controls how that reasoning is handled:
#
# - ``no_thinking``  — ask the model not to reason at all. Kept for backward
#   compatibility; superseded by ``reasoning_mode`` (task 153) for the
#   Ollama-native top-level ``think: false`` signal. Stripping is still the
#   reliable backstop.
# - ``strip_thinking`` — allow the model to think but remove the thinking
#   text from the content *before* parsing. This is the safe default.
# - ``hide_thinking`` — like strip for parsing, but also keep the reasoning
#   out of the surfaced ``content`` so it never reaches persisted artifacts
#   or logs downstream.
#
# Stripping is the reliable mechanism; disabling reasoning is best-effort.
THINKING_MODE_NO_THINKING = "no_thinking"
THINKING_MODE_STRIP = "strip_thinking"
THINKING_MODE_HIDE = "hide_thinking"
SUPPORTED_THINKING_MODES = (
    THINKING_MODE_NO_THINKING,
    THINKING_MODE_STRIP,
    THINKING_MODE_HIDE,
)
# Default to stripping so existing users recover reasoning-model answers
# without reconfiguring.
DEFAULT_THINKING_MODE = THINKING_MODE_STRIP

# ---- Reasoning mode (task 153) ---------------------------------------
#
# ``reasoning_mode`` is the user-facing setting that controls whether
# Ollama-native structured JSON calls send a top-level ``think: false``
# flag. This is separate from ``thinking_mode``, which governs how
# ``<think>`` blocks in the *content* are handled after the fact.
#
# - ``off`` (default) — send top-level ``think: false`` for Ollama-native
#   structured JSON tasks. This is the fast, predictable path: the model
#   spends no budget on reasoning and returns content directly. Different
#   from the Ollama CLI ``--hidethinking`` flag (which hides thinking in the
#   CLI but does not automatically apply to HTTP API calls).
# - ``allowed`` — do not send ``think: false``; the model may reason. Use
#   larger ``num_predict`` budgets to avoid a thinking-only output where the
#   model exhausts its budget on reasoning before producing content.
#
# Note: ``think: false`` must be a **top-level** sibling of ``model``,
# ``messages``, and ``stream`` in the Ollama ``/api/chat`` request. Placing
# it under ``options`` has no effect and produces thinking-only output.
REASONING_MODE_OFF = "off"
REASONING_MODE_ALLOWED = "allowed"
SUPPORTED_REASONING_MODES = (REASONING_MODE_OFF, REASONING_MODE_ALLOWED)
DEFAULT_REASONING_MODE = REASONING_MODE_OFF

# Removes ``<think>...</think>`` and the ``<thinking>...</thinking>`` variant,
# case-insensitively and across newlines (``DOTALL``). The closing tag is
# matched leniently so a mismatched ``<think>...</thinking>`` is still removed.
_THINK_BLOCK_RE = re.compile(
    r"<think(?:ing)?>.*?</think(?:ing)?>", re.IGNORECASE | re.DOTALL
)

# Concise "return JSON only, no reasoning" instruction injected as a leading
# system message for *every* structured (JSON ``response_format``) call, on both
# providers and under every ``thinking_mode``. A low temperature plus an explicit
# JSON-only instruction makes strict-JSON output and instruction-following more
# reliable for small local models and reduces the prose-before-JSON failures the
# strip step would otherwise have to clean up after the fact. This subsumes the
# previous ``no_thinking``-only OpenAI-compatible injection, so the instruction
# is added exactly once (task 141). It remains best-effort — a reasoning-tuned
# model may emit a ``<think>`` block anyway — so the strip step in ``chat_json``
# stays the reliable backstop.
_JSON_ONLY_SYSTEM_PROMPT = (
    "Reply with ONLY the requested JSON object. Do not include any reasoning, "
    "chain-of-thought, <think> blocks, prose, or markdown fences."
)

# Structured (JSON) calls request a deterministic temperature by default: a low
# temperature makes strict-JSON output and instruction-following more reliable
# for small local models. It is kept internal to the client for now — a
# hardcoded default for structured calls, not a persisted setting — and is sent
# using each provider's native field: ``options.temperature`` for the
# Ollama-native surface and a top-level ``temperature`` for the
# OpenAI-compatible surface. Non-structured / free-text calls (e.g.
# ``test_connection``) send no temperature and keep the server's own default
# (task 141).
DEFAULT_JSON_TEMPERATURE = 0

# Stable warning emitted (task 149) when a schema-required call returns reasoning
# but no answer — empty content after stripping thinking. Reused for both
# ``LLMCallResult.error`` and the diagnostic event so the wording is consistent.
THINKING_WITHOUT_CONTENT_WARNING = (
    "model emitted reasoning but no content; use a non-thinking model or lower "
    "the reasoning mode"
)


def strip_thinking(content: Optional[str]) -> Optional[str]:
    """Remove reasoning ("thinking") blocks from model ``content``.

    Pure and unit-testable in isolation: removes ``<think>...</think>`` and
    ``<thinking>...</thinking>`` spans (case-insensitive, multi-line) and
    trims surrounding whitespace so a reasoning model's structured answer is
    left behind. Content with no thinking markers is returned unchanged
    (aside from whitespace trimming). ``None`` passes through as ``None``.
    """
    if not content:
        return content
    return _THINK_BLOCK_RE.sub("", content).strip()


def _normalize_thinking_mode(raw: Any) -> str:
    """Coerce a stored/incoming thinking mode to a known value.

    A missing or unrecognized value falls back to the safe default so an old
    or hand-edited settings row never breaks loading (task 131).
    """
    if isinstance(raw, str) and raw in SUPPORTED_THINKING_MODES:
        return raw
    return DEFAULT_THINKING_MODE


def _normalize_reasoning_mode(raw: Any) -> str:
    """Coerce a stored/incoming reasoning mode to a known value (task 153).

    A missing or unrecognized value falls back to ``off`` so a fresh install
    or hand-edited settings row sends ``think: false`` by default.
    """
    if isinstance(raw, str) and raw in SUPPORTED_REASONING_MODES:
        return raw
    return DEFAULT_REASONING_MODE


# ---- Task policy -----------------------------------------------------
#
# Task ids are the canonical strings recorded in run metadata. The risk
# tier controls the *default* config and whether a task is configurable at
# all. Defaults keep every high-risk output on Claude Code; the user must
# deliberately opt a high-risk task into the local provider.

TASK_JOB_SUMMARY = "job_summary"
TASK_ATS_KEYWORDS = "ats_keywords"
# Task 124 added two more low-risk preflight extraction tasks routed by the
# same policy: structured role-requirement extraction and an (advisory,
# JD-only-first-pass) evidence gap plan. Both are bounded classification work
# that is safe to run locally, so they share the ``low`` risk tier.
TASK_ROLE_REQUIREMENTS = "role_requirements"
TASK_EVIDENCE_GAP_PLAN = "evidence_gap_plan"
TASK_EMAIL_CLASSIFICATION = "email_classification"
TASK_RESUME_SUGGESTIONS = "resume_suggestions"
TASK_RESUME_TAILORING = "resume_tailoring"
TASK_CLAIM_AUDIT = "claim_audit"
TASK_RECRUITER_REVIEW = "recruiter_review"

# ---- Output budget defaults (task 163) ------------------------------
#
# Per-step output token caps sent as ``options.num_predict`` to the Ollama
# server (and ``max_tokens`` for the OpenAI-compatible surface). Values are
# the recommended defaults displayed in Local LLM Settings; users can
# override them per-step. All are non-null: unlimited output is never the
# default, as an uncapped model can run arbitrarily long on a bad request.
#
# These replace the internal-only ``DEFAULT_PREFLIGHT_NUM_PREDICT`` table
# (which was invisible to users) with user-visible and configurable settings.
DEFAULT_OUTPUT_BUDGET_DEFAULT = 1024
DEFAULT_OUTPUT_BUDGET_JOB_SUMMARY = 768
DEFAULT_OUTPUT_BUDGET_ATS_KEYWORDS = 1536
DEFAULT_OUTPUT_BUDGET_ROLE_REQUIREMENTS = 2048
DEFAULT_OUTPUT_BUDGET_EVIDENCE_GAP_PLAN = 3072
# Repair retry: auto-computed as step budget * 1.5, capped at 4096, unless
# the user sets an explicit value.
DEFAULT_OUTPUT_BUDGET_REPAIR_RETRY_MAX = 4096

# Kept for backward compatibility (used when output_budget_default is not yet
# persisted for pre-163 configs, and as a fallback for reasoning_mode=allowed).
DEFAULT_PREFLIGHT_NUM_PREDICT: dict[str, int] = {
    TASK_JOB_SUMMARY: 512,
    TASK_ATS_KEYWORDS: 384,
    TASK_ROLE_REQUIREMENTS: 768,
    TASK_EVIDENCE_GAP_PLAN: 1024,
}

REASONING_PREFLIGHT_NUM_PREDICT_ALLOWED: dict[str, int] = {
    TASK_JOB_SUMMARY: 1536,
    TASK_ATS_KEYWORDS: 1536,
    TASK_ROLE_REQUIREMENTS: 2048,
    TASK_EVIDENCE_GAP_PLAN: 3072,
}

RISK_LOW = "low"
RISK_EXPERIMENTAL = "experimental"
RISK_HIGH = "high"
RISK_CLAUDE_ONLY = "claude_only"

# Every task the policy knows about, with its risk tier. ``recruiter_review``
# is intentionally *not* configurable: it is always Claude Code.
TASK_RISK: dict[str, str] = {
    TASK_JOB_SUMMARY: RISK_LOW,
    TASK_ATS_KEYWORDS: RISK_LOW,
    TASK_ROLE_REQUIREMENTS: RISK_LOW,
    TASK_EVIDENCE_GAP_PLAN: RISK_LOW,
    TASK_EMAIL_CLASSIFICATION: RISK_LOW,
    TASK_RESUME_SUGGESTIONS: RISK_EXPERIMENTAL,
    TASK_RESUME_TAILORING: RISK_HIGH,
    TASK_CLAIM_AUDIT: RISK_HIGH,
    TASK_RECRUITER_REVIEW: RISK_CLAUDE_ONLY,
}

# The tasks that appear as user-toggleable checkboxes in Settings. Order is
# stable so the UI and the persisted dict line up. ``recruiter_review`` is
# excluded — it is Claude-only and not a toggle.
CONFIGURABLE_TASKS: tuple[str, ...] = (
    TASK_JOB_SUMMARY,
    TASK_ATS_KEYWORDS,
    TASK_ROLE_REQUIREMENTS,
    TASK_EVIDENCE_GAP_PLAN,
    TASK_EMAIL_CLASSIFICATION,
    TASK_RESUME_SUGGESTIONS,
    TASK_RESUME_TAILORING,
    TASK_CLAIM_AUDIT,
)

# Default per-task toggles: low-risk tasks on, everything else off. Note the
# subsystem also has a master ``enabled`` switch (default off), so nothing
# runs locally until the user turns the whole thing on.
DEFAULT_ALLOWED_TASKS: dict[str, bool] = {
    TASK_JOB_SUMMARY: True,
    TASK_ATS_KEYWORDS: True,
    TASK_ROLE_REQUIREMENTS: True,
    TASK_EVIDENCE_GAP_PLAN: True,
    TASK_EMAIL_CLASSIFICATION: True,
    TASK_RESUME_SUGGESTIONS: False,
    TASK_RESUME_TAILORING: False,
    TASK_CLAIM_AUDIT: False,
}


class LocalLLMValidationError(ValueError):
    """Raised when an attempt to persist an invalid local LLM config is made."""


@dataclass(frozen=True)
class LocalLLMConfig:
    """The persisted local LLM configuration.

    ``api_key`` is the plaintext key (or ``None``); it stays inside the
    backend and is never returned by :func:`get_settings_view`.
    """

    enabled: bool = False
    provider: str = PROVIDER_OPENAI_COMPATIBLE
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    # Whether ``timeout_seconds`` was explicitly chosen by the user. When
    # False the effective per-call timeout is resolved provider-aware via
    # :attr:`effective_timeout_seconds` (Ollama gets 180s; other providers
    # keep 60s) without baking that default into the stored value. This flag
    # is persisted *implicitly*: ``timeout_seconds`` is stored as ``null`` in
    # the settings JSON when unset and as an integer when explicit, so no new
    # stored field name is introduced (task 130).
    timeout_explicitly_set: bool = False
    allowed_tasks: dict[str, bool] = field(
        default_factory=lambda: dict(DEFAULT_ALLOWED_TASKS)
    )
    context_window_tokens: int = DEFAULT_CONTEXT_WINDOW_TOKENS
    reserved_output_tokens: int = DEFAULT_RESERVED_OUTPUT_TOKENS
    max_input_tokens: Optional[int] = DEFAULT_MAX_INPUT_TOKENS
    # Optional running context length to request from an Ollama server
    # (``options.num_ctx``). ``None`` means "do not request a specific server
    # context; leave the server at its own default". This is independent of
    # ``context_window_tokens``: it configures the *model server*, not
    # JobApplicator's prompt budget, and only applies to the Ollama-native
    # provider (task 126).
    num_ctx: Optional[int] = None
    # Optional per-call cap on the *output* the model server may generate.
    # ``None`` means "do not send an output cap; leave the server at its own
    # default". Unlike ``reserved_output_tokens`` (JobApplicator's internal
    # prompt-budget headroom, which is never sent to the server), this cap is
    # sent to the server as the provider-native field — ``options.num_predict``
    # for the Ollama-native provider and ``max_tokens`` for the
    # OpenAI-compatible provider — so generation is bounded at the source before
    # the deterministic fallback can kick in (task 140).
    max_output_tokens: Optional[int] = None
    # How the model's reasoning ("thinking") output is handled. Defaults to
    # stripping ``<think>`` blocks before JSON parsing so a reasoning model's
    # structured answer is recovered instead of discarded (task 131).
    thinking_mode: str = DEFAULT_THINKING_MODE
    # Whether Ollama-native structured JSON calls send top-level ``think: false``
    # (task 153). ``off`` (default) sends it; ``allowed`` does not.
    reasoning_mode: str = DEFAULT_REASONING_MODE
    allow_compression: bool = DEFAULT_ALLOW_COMPRESSION
    allow_fallback: bool = DEFAULT_ALLOW_FALLBACK
    abort_on_over_budget: bool = DEFAULT_ABORT_ON_OVER_BUDGET
    api_key: Optional[str] = None
    updated_at: Optional[str] = None
    # ---- Per-step output budget controls (task 163) ----------------------
    # User-visible and configurable per-step ``num_predict`` caps. All have
    # non-null defaults so generation is always bounded. ``None`` per-step
    # means "use the default budget" (not "unlimited").
    output_budget_default: int = DEFAULT_OUTPUT_BUDGET_DEFAULT
    output_budget_job_summary: Optional[int] = None
    output_budget_ats_keywords: Optional[int] = None
    output_budget_role_requirements: Optional[int] = None
    output_budget_evidence_gap_plan: Optional[int] = None
    # When None, repair retry budget is auto-computed as step_budget * 1.5
    # capped at DEFAULT_OUTPUT_BUDGET_REPAIR_RETRY_MAX.
    output_budget_repair_retry: Optional[int] = None

    @property
    def context_budget(self) -> ContextBudget:
        return build_context_budget(
            self.context_window_tokens,
            self.reserved_output_tokens,
            self.max_input_tokens,
        )

    @property
    def effective_timeout_seconds(self) -> int:
        """The per-call timeout (seconds) actually applied to a local call.

        An explicit user-configured timeout always wins. Otherwise the
        Ollama-native provider uses a longer default (180s) to absorb a cold
        model's first-token / load latency, while the OpenAI-compatible
        provider keeps the 60s default (task 130).
        """
        if self.timeout_explicitly_set:
            return self.timeout_seconds
        if self.provider == PROVIDER_OLLAMA:
            return DEFAULT_OLLAMA_TIMEOUT_SECONDS
        return self.timeout_seconds

    def output_budget_for_task(self, task: Optional[str]) -> int:
        """Return the ``num_predict`` cap for ``task`` (task 163).

        Priority: per-step user config → per-step constant default →
        ``output_budget_default``. The global ``max_output_tokens`` override
        is handled by the caller before this is called, so it is not checked
        here.
        """
        _per_step_defaults: dict[str, int] = {
            TASK_JOB_SUMMARY: DEFAULT_OUTPUT_BUDGET_JOB_SUMMARY,
            TASK_ATS_KEYWORDS: DEFAULT_OUTPUT_BUDGET_ATS_KEYWORDS,
            TASK_ROLE_REQUIREMENTS: DEFAULT_OUTPUT_BUDGET_ROLE_REQUIREMENTS,
            TASK_EVIDENCE_GAP_PLAN: DEFAULT_OUTPUT_BUDGET_EVIDENCE_GAP_PLAN,
        }
        if task:
            per_step = {
                TASK_JOB_SUMMARY: self.output_budget_job_summary,
                TASK_ATS_KEYWORDS: self.output_budget_ats_keywords,
                TASK_ROLE_REQUIREMENTS: self.output_budget_role_requirements,
                TASK_EVIDENCE_GAP_PLAN: self.output_budget_evidence_gap_plan,
            }.get(task)
            if per_step is not None:
                return per_step
            if task in _per_step_defaults:
                return _per_step_defaults[task]
        return self.output_budget_default

    def repair_budget_for_task(self, task: Optional[str]) -> int:
        """Return the ``num_predict`` cap for a repair-retry call (task 163).

        When a user has configured an explicit repair budget, use it.
        Otherwise auto-compute as 1.5 × the step budget, capped at 4096.
        """
        if self.output_budget_repair_retry is not None:
            return self.output_budget_repair_retry
        step_budget = self.output_budget_for_task(task)
        return min(DEFAULT_OUTPUT_BUDGET_REPAIR_RETRY_MAX, round(step_budget * 1.5))


def default_config() -> LocalLLMConfig:
    """Return the documented defaults for a fresh install."""
    return LocalLLMConfig(allowed_tasks=dict(DEFAULT_ALLOWED_TASKS))


def _normalize_allowed_tasks(raw: Any) -> dict[str, bool]:
    """Coerce a stored/incoming allowed-tasks mapping to the known shape.

    Unknown keys are dropped and missing keys fall back to their default,
    so the persisted toggles always match :data:`CONFIGURABLE_TASKS`.
    """
    result = dict(DEFAULT_ALLOWED_TASKS)
    if isinstance(raw, dict):
        for task in CONFIGURABLE_TASKS:
            if task in raw:
                result[task] = bool(raw[task])
    return result


def _local_provider_label(config: LocalLLMConfig) -> str:
    """Stable provider id recorded in metadata for local runs."""
    if config.provider == PROVIDER_OLLAMA:
        return "local_ollama"
    return "local_openai_compatible"


# ---- Persistence -----------------------------------------------------


def _coerce_output_budget(raw: Any, default: int) -> int:
    """Coerce a stored output budget to a positive integer, falling back to default."""
    if raw is None:
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def _coerce_optional_output_budget(raw: Any) -> Optional[int]:
    """Coerce a stored optional output budget to a positive int or None."""
    if raw is None:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _load_row() -> Optional[dict[str, Any]]:
    with SessionLocal() as session:
        row = session.get(AppSetting, LOCAL_LLM_SETTING_KEY)
        if row is None:
            return None
        try:
            data = json.loads(row.value)
        except (TypeError, json.JSONDecodeError):
            return None
        if not isinstance(data, dict):
            return None
        return data


def get_config() -> LocalLLMConfig:
    """Return the persisted config, or documented defaults when unset."""
    raw = _load_row()
    if raw is None:
        return default_config()
    api_key = raw.get("api_key") or None
    # ``num_ctx`` is optional: missing, null, or a non-integer value all mean
    # "leave the server at its own default" (task 126).
    raw_num_ctx = raw.get("num_ctx")
    try:
        num_ctx = int(raw_num_ctx) if raw_num_ctx is not None else None
    except (TypeError, ValueError):
        num_ctx = None
    # ``max_output_tokens`` is optional in exactly the same way as ``num_ctx``:
    # missing, null, or a non-integer value all mean "send no output cap"
    # (task 140).
    raw_max_output = raw.get("max_output_tokens")
    try:
        max_output_tokens = (
            int(raw_max_output) if raw_max_output is not None else None
        )
    except (TypeError, ValueError):
        max_output_tokens = None
    # ``timeout_seconds`` is optional: a missing, null, or non-integer stored
    # value means "not explicitly configured", so the effective timeout is
    # resolved provider-aware at read time. A stored integer is an explicit
    # user choice that is honoured verbatim (task 130).
    raw_timeout = raw.get("timeout_seconds")
    if raw_timeout is None:
        timeout_seconds = DEFAULT_TIMEOUT_SECONDS
        timeout_explicitly_set = False
    else:
        try:
            timeout_seconds = int(raw_timeout)
            timeout_explicitly_set = True
        except (TypeError, ValueError):
            timeout_seconds = DEFAULT_TIMEOUT_SECONDS
            timeout_explicitly_set = False
    return LocalLLMConfig(
        enabled=bool(raw.get("enabled", False)),
        provider=raw.get("provider") or PROVIDER_OPENAI_COMPATIBLE,
        base_url=raw.get("base_url") or DEFAULT_BASE_URL,
        model=raw.get("model") or DEFAULT_MODEL,
        timeout_seconds=timeout_seconds,
        timeout_explicitly_set=timeout_explicitly_set,
        allowed_tasks=_normalize_allowed_tasks(raw.get("allowed_tasks")),
        context_window_tokens=int(
            raw.get("context_window_tokens") or DEFAULT_CONTEXT_WINDOW_TOKENS
        ),
        reserved_output_tokens=int(
            raw.get("reserved_output_tokens") or DEFAULT_RESERVED_OUTPUT_TOKENS
        ),
        max_input_tokens=(
            int(raw["max_input_tokens"])
            if raw.get("max_input_tokens") is not None
            else None
        ),
        num_ctx=num_ctx,
        max_output_tokens=max_output_tokens,
        thinking_mode=_normalize_thinking_mode(raw.get("thinking_mode")),
        reasoning_mode=_normalize_reasoning_mode(raw.get("reasoning_mode")),
        allow_compression=bool(
            raw.get("allow_compression", DEFAULT_ALLOW_COMPRESSION)
        ),
        allow_fallback=bool(raw.get("allow_fallback", DEFAULT_ALLOW_FALLBACK)),
        abort_on_over_budget=bool(
            raw.get("abort_on_over_budget", DEFAULT_ABORT_ON_OVER_BUDGET)
        ),
        api_key=api_key,
        updated_at=raw.get("updated_at"),
        output_budget_default=_coerce_output_budget(
            raw.get("output_budget_default"), DEFAULT_OUTPUT_BUDGET_DEFAULT
        ),
        output_budget_job_summary=_coerce_optional_output_budget(
            raw.get("output_budget_job_summary")
        ),
        output_budget_ats_keywords=_coerce_optional_output_budget(
            raw.get("output_budget_ats_keywords")
        ),
        output_budget_role_requirements=_coerce_optional_output_budget(
            raw.get("output_budget_role_requirements")
        ),
        output_budget_evidence_gap_plan=_coerce_optional_output_budget(
            raw.get("output_budget_evidence_gap_plan")
        ),
        output_budget_repair_retry=_coerce_optional_output_budget(
            raw.get("output_budget_repair_retry")
        ),
    )


def save_config(
    *,
    enabled: bool,
    provider: str,
    base_url: str,
    model: str,
    timeout_seconds: Optional[int] = None,
    allowed_tasks: dict[str, bool],
    context_window_tokens: int = DEFAULT_CONTEXT_WINDOW_TOKENS,
    reserved_output_tokens: int = DEFAULT_RESERVED_OUTPUT_TOKENS,
    max_input_tokens: Optional[int] = DEFAULT_MAX_INPUT_TOKENS,
    num_ctx: Optional[int] = None,
    max_output_tokens: Optional[int] = None,
    thinking_mode: str = DEFAULT_THINKING_MODE,
    reasoning_mode: str = DEFAULT_REASONING_MODE,
    allow_compression: bool = DEFAULT_ALLOW_COMPRESSION,
    allow_fallback: bool = DEFAULT_ALLOW_FALLBACK,
    abort_on_over_budget: bool = DEFAULT_ABORT_ON_OVER_BUDGET,
    api_key: Optional[str] = None,
    preserve_existing_key: bool = False,
    output_budget_default: int = DEFAULT_OUTPUT_BUDGET_DEFAULT,
    output_budget_job_summary: Optional[int] = None,
    output_budget_ats_keywords: Optional[int] = None,
    output_budget_role_requirements: Optional[int] = None,
    output_budget_evidence_gap_plan: Optional[int] = None,
    output_budget_repair_retry: Optional[int] = None,
) -> LocalLLMConfig:
    """Validate and persist the local LLM config.

    Raises :class:`LocalLLMValidationError` for invalid input. When
    ``preserve_existing_key`` is true and no new ``api_key`` is supplied,
    the previously stored key is retained. The plaintext key is never
    logged.
    """
    provider = (provider or "").strip() or PROVIDER_OPENAI_COMPATIBLE
    if provider not in SUPPORTED_PROVIDER_MODES:
        raise LocalLLMValidationError(
            f"unsupported provider {provider!r}; supported: "
            + ", ".join(SUPPORTED_PROVIDER_MODES)
        )

    base_url = (base_url or "").strip()
    if not base_url:
        raise LocalLLMValidationError("base_url is required")
    if not (base_url.startswith("http://") or base_url.startswith("https://")):
        raise LocalLLMValidationError(
            "base_url must start with http:// or https://"
        )

    model = (model or "").strip()
    if not model:
        raise LocalLLMValidationError("model is required")

    # ``timeout_seconds`` is optional: ``None`` records "not explicitly
    # configured" (stored as null) so the effective timeout is resolved
    # provider-aware at read time without overwriting the stored value. A
    # supplied value must be a positive integer and is honoured verbatim for
    # every provider (task 130).
    if timeout_seconds is None:
        timeout_int: Optional[int] = None
    else:
        try:
            timeout_int = int(timeout_seconds)
        except (TypeError, ValueError) as exc:
            raise LocalLLMValidationError(
                "timeout_seconds must be an integer"
            ) from exc
        if timeout_int <= 0:
            raise LocalLLMValidationError("timeout_seconds must be positive")

    normalized_tasks = _normalize_allowed_tasks(allowed_tasks)
    try:
        budget = build_context_budget(
            context_window_tokens,
            reserved_output_tokens,
            max_input_tokens,
        )
    except ValueError as exc:
        raise LocalLLMValidationError(str(exc)) from exc

    # ``num_ctx`` is validated independently of the context budget: it
    # configures the Ollama server's running context, not JobApplicator's
    # prompt budget. When present it must be a positive integer (task 126).
    if num_ctx is not None:
        try:
            num_ctx = int(num_ctx)
        except (TypeError, ValueError) as exc:
            raise LocalLLMValidationError(
                "num_ctx must be a positive integer"
            ) from exc
        if num_ctx <= 0:
            raise LocalLLMValidationError("num_ctx must be a positive integer")

    # ``max_output_tokens`` is validated like ``num_ctx``: when present it must
    # be a positive integer; ``None`` means "send no output cap". It is the cap
    # actually sent to the server (num_predict / max_tokens), not the internal
    # prompt-budget headroom (task 140).
    if max_output_tokens is not None:
        try:
            max_output_tokens = int(max_output_tokens)
        except (TypeError, ValueError) as exc:
            raise LocalLLMValidationError(
                "max_output_tokens must be a positive integer"
            ) from exc
        if max_output_tokens <= 0:
            raise LocalLLMValidationError(
                "max_output_tokens must be a positive integer"
            )

    # ``thinking_mode`` must be one of the supported reasoning controls. An
    # empty value falls back to the safe default; an unrecognized value is a
    # hard error so a typo cannot silently disable stripping (task 131).
    thinking_mode = (thinking_mode or "").strip() or DEFAULT_THINKING_MODE
    if thinking_mode not in SUPPORTED_THINKING_MODES:
        raise LocalLLMValidationError(
            f"unsupported thinking_mode {thinking_mode!r}; supported: "
            + ", ".join(SUPPORTED_THINKING_MODES)
        )

    # ``reasoning_mode`` controls whether Ollama-native structured JSON calls
    # send top-level ``think: false`` (task 153). An empty value falls back to
    # ``off``; an unrecognized value is a hard error.
    reasoning_mode = (reasoning_mode or "").strip() or DEFAULT_REASONING_MODE
    if reasoning_mode not in SUPPORTED_REASONING_MODES:
        raise LocalLLMValidationError(
            f"unsupported reasoning_mode {reasoning_mode!r}; supported: "
            + ", ".join(SUPPORTED_REASONING_MODES)
        )

    # Resolve the API key: an empty incoming key with preserve flag keeps
    # whatever was previously stored.
    incoming_key = (api_key or "").strip() or None
    if incoming_key is None and preserve_existing_key:
        existing = get_config()
        incoming_key = existing.api_key

    updated_at = datetime.now(timezone.utc).isoformat()
    payload = {
        "enabled": bool(enabled),
        "provider": provider,
        "base_url": base_url,
        "model": model,
        "timeout_seconds": timeout_int,
        "allowed_tasks": normalized_tasks,
        "context_window_tokens": budget.context_window_tokens,
        "reserved_output_tokens": budget.reserved_output_tokens,
        "max_input_tokens": budget.max_input_tokens,
        "num_ctx": num_ctx,
        "max_output_tokens": max_output_tokens,
        "thinking_mode": thinking_mode,
        "reasoning_mode": reasoning_mode,
        "allow_compression": bool(allow_compression),
        "allow_fallback": bool(allow_fallback),
        "abort_on_over_budget": bool(abort_on_over_budget),
        "api_key": incoming_key,
        "updated_at": updated_at,
        "output_budget_default": int(output_budget_default) if output_budget_default > 0 else DEFAULT_OUTPUT_BUDGET_DEFAULT,
        "output_budget_job_summary": output_budget_job_summary,
        "output_budget_ats_keywords": output_budget_ats_keywords,
        "output_budget_role_requirements": output_budget_role_requirements,
        "output_budget_evidence_gap_plan": output_budget_evidence_gap_plan,
        "output_budget_repair_retry": output_budget_repair_retry,
    }
    serialized = json.dumps(payload, sort_keys=True)
    with SessionLocal() as session:
        row = session.get(AppSetting, LOCAL_LLM_SETTING_KEY)
        if row is None:
            row = AppSetting(key=LOCAL_LLM_SETTING_KEY, value=serialized)
            session.add(row)
        else:
            row.value = serialized
        session.commit()

    return LocalLLMConfig(
        enabled=bool(enabled),
        provider=provider,
        base_url=base_url,
        model=model,
        timeout_seconds=(
            timeout_int if timeout_int is not None else DEFAULT_TIMEOUT_SECONDS
        ),
        timeout_explicitly_set=timeout_int is not None,
        allowed_tasks=normalized_tasks,
        context_window_tokens=budget.context_window_tokens,
        reserved_output_tokens=budget.reserved_output_tokens,
        max_input_tokens=budget.max_input_tokens,
        num_ctx=num_ctx,
        max_output_tokens=max_output_tokens,
        thinking_mode=thinking_mode,
        reasoning_mode=reasoning_mode,
        allow_compression=bool(allow_compression),
        allow_fallback=bool(allow_fallback),
        abort_on_over_budget=bool(abort_on_over_budget),
        api_key=incoming_key,
        updated_at=updated_at,
        output_budget_default=int(output_budget_default) if output_budget_default > 0 else DEFAULT_OUTPUT_BUDGET_DEFAULT,
        output_budget_job_summary=output_budget_job_summary,
        output_budget_ats_keywords=output_budget_ats_keywords,
        output_budget_role_requirements=output_budget_role_requirements,
        output_budget_evidence_gap_plan=output_budget_evidence_gap_plan,
        output_budget_repair_retry=output_budget_repair_retry,
    )


def delete_config() -> bool:
    """Remove the persisted config. Returns ``True`` if a row existed."""
    with SessionLocal() as session:
        row = session.get(AppSetting, LOCAL_LLM_SETTING_KEY)
        if row is None:
            return False
        session.delete(row)
        session.commit()
        return True


def task_policy_view() -> list[dict[str, Any]]:
    """Static per-task policy metadata for the Settings UI.

    ``configurable`` is false for Claude-only tasks (recruiter review),
    which the UI renders as informational rather than as a toggle.
    """
    view: list[dict[str, Any]] = []
    for task, risk in TASK_RISK.items():
        view.append(
            {
                "task": task,
                "risk": risk,
                "configurable": task in CONFIGURABLE_TASKS,
                "default_local": DEFAULT_ALLOWED_TASKS.get(task, False),
            }
        )
    return view


def get_settings_view() -> dict[str, Any]:
    """Return a sanitized snapshot for the GET endpoint and Settings UI.

    The plaintext API key is never returned; callers see ``has_api_key``
    and a masked preview.
    """
    config = get_config()
    budget = config.context_budget
    return {
        "enabled": config.enabled,
        "provider": config.provider,
        "base_url": config.base_url,
        "model": config.model,
        # ``timeout_seconds`` echoes the user's explicit choice (``None`` when
        # unset); ``effective_timeout_seconds`` is the provider-aware value
        # actually in force for each local call (task 130).
        "timeout_seconds": (
            config.timeout_seconds if config.timeout_explicitly_set else None
        ),
        "effective_timeout_seconds": config.effective_timeout_seconds,
        "allowed_tasks": dict(config.allowed_tasks),
        "context_window_tokens": budget.context_window_tokens,
        "reserved_output_tokens": budget.reserved_output_tokens,
        "max_input_tokens": budget.max_input_tokens,
        "num_ctx": config.num_ctx,
        "max_output_tokens": config.max_output_tokens,
        "thinking_mode": config.thinking_mode,
        "reasoning_mode": config.reasoning_mode,
        "allow_compression": config.allow_compression,
        "allow_fallback": config.allow_fallback,
        "abort_on_over_budget": config.abort_on_over_budget,
        "has_api_key": bool(config.api_key),
        "api_key_preview": API_KEY_PREVIEW_MASK if config.api_key else "",
        "updated_at": config.updated_at,
        "task_policy": task_policy_view(),
        "output_budget_default": config.output_budget_default,
        "output_budget_job_summary": config.output_budget_job_summary,
        "output_budget_ats_keywords": config.output_budget_ats_keywords,
        "output_budget_role_requirements": config.output_budget_role_requirements,
        "output_budget_evidence_gap_plan": config.output_budget_evidence_gap_plan,
        "output_budget_repair_retry": config.output_budget_repair_retry,
    }


# ---- Task policy decisions -------------------------------------------


def local_allowed_for_task(task: str, config: Optional[LocalLLMConfig] = None) -> bool:
    """True when the local provider may run ``task`` under ``config``.

    The local provider is allowed only when (a) the subsystem is enabled,
    (b) the task is configurable (not Claude-only), and (c) the per-task
    toggle is on. High-risk tasks (resume tailoring, claim audit) default
    to off, so accidental local use is impossible without an explicit
    opt-in. ``recruiter_review`` is never allowed locally.
    """
    cfg = config if config is not None else get_config()
    if not cfg.enabled:
        return False
    if task not in CONFIGURABLE_TASKS:
        return False
    return bool(cfg.allowed_tasks.get(task, False))


def provider_for_task(task: str, config: Optional[LocalLLMConfig] = None) -> str:
    """Return the provider id that should run ``task``.

    Falls back to ``claude_code`` whenever the local provider is not
    permitted, which is the safe default for every high-risk output.
    """
    cfg = config if config is not None else get_config()
    if local_allowed_for_task(task, cfg):
        return _local_provider_label(cfg)
    return CLAUDE_CODE_PROVIDER_ID


def task_run_metadata(
    task: str, config: Optional[LocalLLMConfig] = None
) -> dict[str, Any]:
    """Provider/model metadata to stamp on a run record for ``task``.

    Mirrors the run-metadata shape in the task spec so callers can record
    which provider/model actually produced an artifact.
    """
    cfg = config if config is not None else get_config()
    provider = provider_for_task(task, cfg)
    is_local = provider != CLAUDE_CODE_PROVIDER_ID
    return {
        "task": task,
        "provider": provider,
        "model": cfg.model if is_local else "claude-code",
        "local_llm_enabled": cfg.enabled,
    }


# ---- Schema validation -----------------------------------------------


def validate_json_payload(
    content: Optional[str], required_fields: list[str]
) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    """Parse ``content`` as a JSON object and check required fields.

    Returns ``(data, None)`` on success or ``(None, reason)`` on failure.
    """
    if not content:
        return None, "empty response"
    try:
        data = json.loads(content)
    except (TypeError, json.JSONDecodeError) as exc:
        return None, f"invalid JSON: {exc}"
    if not isinstance(data, dict):
        return None, "expected a JSON object at the top level"
    missing = [f for f in required_fields if f not in data]
    if missing:
        return None, "missing required fields: " + ", ".join(missing)
    return data, None


def _repair_prompt(required_fields: list[str], reason: str) -> str:
    fields = ", ".join(required_fields)
    return (
        "Your previous response was invalid for this schema.\n\n"
        f"Validation error:\n{reason}\n\n"
        f"Required fields: {fields}\n\n"
        "Return corrected JSON only.\n"
        "Do not include markdown.\n"
        "Do not include prose."
    )


# ---- Call result -----------------------------------------------------


@dataclass(frozen=True)
class GenerationMetrics:
    """Server-reported generation telemetry from an Ollama-native response.

    Ollama's native ``/api/chat`` response returns authoritative token counts
    and timings: ``prompt_eval_count`` (input tokens), ``eval_count`` (output
    tokens), and ``total_duration`` / ``eval_duration`` (nanoseconds). The
    durations are converted to milliseconds here, and ``tokens_per_second`` is
    derived as ``eval_count / (eval_duration / 1e9)``. Any field is ``None``
    when the server did not report it (and ``tokens_per_second`` is ``None``
    whenever ``eval_duration`` is zero or missing, to avoid a divide error).

    These metrics are **Ollama-native only** and best-effort: the
    OpenAI-compatible surface does not return them, so the call result leaves
    them unpopulated there (task 143).
    """

    prompt_eval_count: Optional[int] = None
    eval_count: Optional[int] = None
    total_duration_ms: Optional[int] = None
    eval_duration_ms: Optional[int] = None
    tokens_per_second: Optional[float] = None


def extract_generation_metrics(body: dict[str, Any]) -> Optional[GenerationMetrics]:
    """Extract Ollama-native generation telemetry from a response ``body``.

    Pure and total: every field degrades to ``None`` for a missing or
    malformed value and the function never raises. Returns ``None`` when the
    body carries none of the metric fields at all (e.g. an OpenAI-compatible
    response, which never reports them), so callers get a clean "no metrics"
    signal rather than an all-``None`` holder. ``tokens_per_second`` is
    ``None`` whenever ``eval_duration`` is zero or missing, avoiding a divide
    error. The nanosecond ``total_duration`` / ``eval_duration`` are converted
    to milliseconds (task 143).
    """
    if not isinstance(body, dict):
        return None
    prompt_eval_count = _coerce_optional_int(body.get("prompt_eval_count"))
    eval_count = _coerce_optional_int(body.get("eval_count"))
    total_duration_ns = _coerce_optional_int(body.get("total_duration"))
    eval_duration_ns = _coerce_optional_int(body.get("eval_duration"))
    if (
        prompt_eval_count is None
        and eval_count is None
        and total_duration_ns is None
        and eval_duration_ns is None
    ):
        return None
    total_duration_ms = (
        round(total_duration_ns / 1e6) if total_duration_ns is not None else None
    )
    eval_duration_ms = (
        round(eval_duration_ns / 1e6) if eval_duration_ns is not None else None
    )
    # A zero or missing ``eval_duration`` (falsy) leaves tokens/sec ``None``
    # rather than dividing by zero; likewise a missing ``eval_count``.
    if eval_count is not None and eval_duration_ns:
        tokens_per_second: Optional[float] = round(
            eval_count / (eval_duration_ns / 1e9), 1
        )
    else:
        tokens_per_second = None
    return GenerationMetrics(
        prompt_eval_count=prompt_eval_count,
        eval_count=eval_count,
        total_duration_ms=total_duration_ms,
        eval_duration_ms=eval_duration_ms,
        tokens_per_second=tokens_per_second,
    )


@dataclass
class LLMCallResult:
    """Outcome of a local LLM call, including provenance for logging."""

    ok: bool
    provider: str
    model: str
    task: Optional[str] = None
    content: Optional[str] = None
    parsed: Optional[dict[str, Any]] = None
    schema_valid: Optional[bool] = None
    fallback_used: bool = False
    repaired: bool = False
    # Whether the model returned reasoning ("thinking") alongside its answer
    # (task 142). Set when an Ollama-native response carried a non-empty
    # structured ``message.thinking`` field, or when the content carried an
    # inline ``<think>`` block that was stripped before parsing. The reasoning
    # text itself is never copied into ``content`` or ``parsed`` — this flag is
    # only an observable signal that thinking occurred, so reasoning is not
    # persisted by default while remaining surfaceable later.
    thinking_returned: bool = False
    error: Optional[str] = None
    # Stable transport-failure classification (task 136). Set on a non-OK
    # result whose failure came from the HTTP boundary; ``None`` on success or
    # for non-transport failures (e.g. over-budget refusal, schema validation).
    error_kind: Optional[str] = None
    latency_ms: Optional[int] = None
    # Server-reported generation telemetry for a successful Ollama-native call
    # (tokens, durations, derived tokens/sec). ``None`` on failure and for the
    # OpenAI-compatible provider, which does not report these fields (task 143).
    generation_metrics: Optional[GenerationMetrics] = None
    context: Optional[dict[str, Any]] = None
    diagnostic_request_id: Optional[str] = None


def _log_call(result: LLMCallResult) -> None:
    if result.schema_valid is None:
        schema = "n/a"
    else:
        schema = "passed" if result.schema_valid else "failed"
    # The existing fields are kept verbatim; tokens/sec and the output-token
    # count are *appended* when the server reported them, so callers/tests that
    # match on the original prefix are unaffected (task 143).
    message = (
        "LLM provider: %s | Model: %s | Task: %s | "
        "Schema validation: %s | Fallback used: %s"
    )
    args: list[Any] = [
        result.provider,
        result.model,
        result.task or "n/a",
        schema,
        "yes" if result.fallback_used else "no",
    ]
    metrics = result.generation_metrics
    if metrics is not None:
        if metrics.tokens_per_second is not None:
            message += " | Tokens/sec: %s"
            args.append(metrics.tokens_per_second)
        if metrics.eval_count is not None:
            message += " | Output tokens: %s"
            args.append(metrics.eval_count)
    logger.info(message, *args)


# ---- HTTP layer (stdlib; monkeypatchable in tests) -------------------


def _post_json(
    url: str,
    payload: dict[str, Any],
    *,
    headers: Optional[dict[str, str]] = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """POST ``payload`` as JSON to ``url`` and return the parsed response.

    Kept as a module-level function so tests can monkeypatch the network
    boundary without a live server.
    """
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        body = resp.read().decode("utf-8")
    return json.loads(body)


def _get_json(
    url: str,
    *,
    headers: Optional[dict[str, str]] = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """GET ``url`` and return the parsed JSON response.

    The GET counterpart to :func:`_post_json`. Kept as a module-level
    function so tests can monkeypatch the network boundary (e.g. Ollama's
    ``/api/tags``) without a live server.
    """
    req = urllib.request.Request(url, method="GET")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        body = resp.read().decode("utf-8")
    return json.loads(body)


def _post_json_stream(
    url: str,
    payload: dict[str, Any],
    *,
    headers: Optional[dict[str, str]] = None,
    timeout: float = 60.0,
):
    """POST ``payload`` and yield each newline-delimited JSON object in turn.

    Ollama's ``/api/pull`` streams progress as newline-delimited JSON (one
    object per line), so this is the streaming counterpart to
    :func:`_post_json`: it parses and yields each line as it arrives rather
    than buffering the whole body. Kept as a module-level generator so tests
    can monkeypatch this network boundary and feed simulated progress lines
    without a live server. Blank lines are skipped.
    """
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        for raw_line in resp:
            line = raw_line.decode("utf-8").strip()
            if not line:
                continue
            yield json.loads(line)


def _post_json_stream_with_connect_event(
    url: str,
    payload: dict[str, Any],
    *,
    headers: Optional[dict[str, str]] = None,
    timeout: float = 60.0,
    idle_timeout: Optional[float] = None,
    on_connected=None,
):
    """POST JSON and yield NDJSON objects, notifying after headers arrive."""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        if on_connected is not None:
            on_connected()
        _set_response_read_timeout(resp, idle_timeout)
        try:
            for raw_line in resp:
                line = raw_line.decode("utf-8").strip()
                if not line:
                    continue
                yield json.loads(line)
        except TimeoutError as exc:
            if idle_timeout is not None and idle_timeout > 0:
                raise LocalLLMStreamStalledTimeout(
                    f"Ollama stream stalled for more than {idle_timeout:g}s"
                ) from exc
            raise


def _set_response_read_timeout(resp: Any, idle_timeout: Optional[float]) -> None:
    """Best-effort idle timeout for urllib streaming response reads."""
    if idle_timeout is None or idle_timeout <= 0:
        return
    socket_obj = getattr(resp, "fp", None)
    socket_obj = getattr(socket_obj, "raw", None)
    socket_obj = getattr(socket_obj, "_sock", None)
    settimeout = getattr(socket_obj, "settimeout", None)
    if callable(settimeout):
        settimeout(idle_timeout)


class LocalLLMStreamStalledTimeout(TimeoutError):
    """Raised when an Ollama stream stops producing chunks after starting."""


def _ollama_stream_idle_timeout_seconds(request_timeout: float) -> Optional[float]:
    raw = os.getenv(OLLAMA_STREAM_IDLE_TIMEOUT_ENV)
    if raw is None:
        configured = DEFAULT_OLLAMA_STREAM_IDLE_TIMEOUT_SECONDS
    else:
        try:
            configured = float(raw)
        except ValueError:
            configured = DEFAULT_OLLAMA_STREAM_IDLE_TIMEOUT_SECONDS
    if configured <= 0:
        return None
    if request_timeout <= 0:
        return configured
    return min(configured, request_timeout)


# ---- Endpoint error classification (task 135) ------------------------


# Stable machine ``kind`` values for :func:`classify_endpoint_error`. They let
# callers (task 136 diagnostics, the model-listing endpoint) distinguish *why*
# a local endpoint call failed instead of surfacing a raw transport error.
ENDPOINT_ERROR_UNAVAILABLE = "endpoint_unavailable"
ENDPOINT_ERROR_BAD_URL = "bad_url"
ENDPOINT_ERROR_UNEXPECTED = "unexpected"

# A *generation* timeout: the server was reached and accepted the request, but
# generation did not finish within the timeout (task 144). This is a different
# operational problem from a *connection* timeout — a slow model is not an
# unreachable server — so it gets its own stable kind. A connection timeout
# (connect/DNS never completed) deliberately keeps the existing
# ``endpoint_unavailable`` kind: it belongs with the other "could not reach the
# server" failures, and reusing it avoids a redundant connection-timeout kind.
#
# Attribution caveat: with the stdlib ``urllib`` client a single ``timeout=``
# bounds the whole request, so a perfectly clean split is impossible. The best
# available signal is *which exception type* surfaced — see ``LocalLLMClient.chat``.
ENDPOINT_ERROR_GENERATION_TIMEOUT = "generation_timeout"

# Connection-test diagnosis kinds (task 136). The transport kinds above are
# reused verbatim; these two extend the set for the operational test endpoint:
# ``model_not_installed`` is derived from the installed-model list (not a
# transport error), and ``none`` marks a successful test.
ERROR_KIND_MODEL_NOT_INSTALLED = "model_not_installed"
ERROR_KIND_NONE = "none"

# HTTP statuses that indicate the host is reachable but the path / API surface
# is wrong (e.g. hitting ``/api/tags`` on a non-Ollama server, or a base URL
# that does not expose the queried endpoint).
_BAD_URL_HTTP_STATUSES = frozenset({404, 405})


def classify_endpoint_error(exc: BaseException, *, base_url: str) -> tuple[str, str]:
    """Classify why a local endpoint call failed.

    Returns ``(kind, message)`` where ``kind`` is a stable machine value and
    ``message`` is a human-readable explanation that preserves the underlying
    detail. ``kind`` is one of:

    - :data:`ENDPOINT_ERROR_UNAVAILABLE` — the server could not be reached at
      all (connection refused, DNS failure, timeout — any ``URLError``).
    - :data:`ENDPOINT_ERROR_BAD_URL` — the host is reachable but returned an
      HTTP status that indicates the path or surface is wrong (404 / 405).
    - :data:`ENDPOINT_ERROR_UNEXPECTED` — anything else, with the underlying
      detail preserved.

    Note: ``HTTPError`` is a subclass of ``URLError``, so it must be checked
    first or every 404 would be misclassified as unavailable.
    """
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in _BAD_URL_HTTP_STATUSES:
            return (
                ENDPOINT_ERROR_BAD_URL,
                f"HTTP {exc.code} from {base_url}: {exc.reason}. The host is "
                "reachable but the URL or API surface looks wrong.",
            )
        return (
            ENDPOINT_ERROR_UNEXPECTED,
            f"HTTP {exc.code} from {base_url}: {exc.reason}",
        )
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, TimeoutError):
            detail = "timed out"
        else:
            detail = str(reason)
        return (
            ENDPOINT_ERROR_UNAVAILABLE,
            f"Could not reach a local LLM server at {base_url}: {detail}",
        )
    if isinstance(exc, TimeoutError):
        return (
            ENDPOINT_ERROR_UNAVAILABLE,
            f"Could not reach a local LLM server at {base_url}: timed out",
        )
    return (
        ENDPOINT_ERROR_UNEXPECTED,
        f"Unexpected error contacting {base_url}: {exc}",
    )


def _extract_content(body: dict[str, Any]) -> Optional[str]:
    # OpenAI-compatible shape: choices[0].message.content.
    choices = body.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str):
                return content
    # Ollama native /api/chat shape: top-level message.content (task 126).
    message = body.get("message")
    if isinstance(message, dict):
        content = message.get("content")
        if isinstance(content, str):
            return content
    return None


def _extract_thinking(body: dict[str, Any]) -> Optional[str]:
    """Return the structured reasoning ("thinking") text from a response.

    Ollama's native ``/api/chat`` returns reasoning in a separate
    ``message.thinking`` string — distinct from the inline ``<think>...</think>``
    text :func:`strip_thinking` handles. This is read *only* to detect that
    thinking was returned (it sets :attr:`LLMCallResult.thinking_returned`); the
    reasoning text is **never** folded into the surfaced content or the parsed
    JSON, so it is not persisted by default (task 142). Returns the thinking
    string when present and non-empty, else ``None``. The OpenAI-compatible
    ``choices[0].message.thinking`` shape is handled defensively too.
    """
    message = body.get("message")
    if isinstance(message, dict):
        thinking = message.get("thinking")
        if isinstance(thinking, str) and thinking.strip():
            return thinking
    choices = body.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0] if isinstance(choices[0], dict) else None
        message = first.get("message") if isinstance(first, dict) else None
        if isinstance(message, dict):
            thinking = message.get("thinking")
            if isinstance(thinking, str) and thinking.strip():
                return thinking
    return None


# ---- Server-context detection (task 127) -----------------------------


@dataclass(frozen=True)
class ServerContextResult:
    """Outcome of best-effort model-server context detection.

    ``server_reported_context_tokens`` is the running model's context length
    as reported by the server (or ``None`` when it could not be determined).
    ``context_verified`` is true only when the server actually reported a
    context length. ``note`` is a short human-readable explanation suitable
    for surfacing in the connection-test result or the preflight manifest.
    """

    server_reported_context_tokens: Optional[int]
    context_verified: bool
    note: str


def _ollama_show_url(base_url: str) -> str:
    """The native ``/api/show`` endpoint derived from ``base_url``.

    Mirrors :meth:`LocalLLMClient._ollama_native_chat_url`: Ollama's native
    metadata API lives at the server root, so a configured
    ``http://host:11434/v1`` resolves to ``http://host:11434/api/show``.
    """
    base = base_url.rstrip("/")
    if base.endswith("/v1"):
        base = base[: -len("/v1")]
    return f"{base}/api/show"


def _extract_ollama_context_length(body: dict[str, Any]) -> Optional[int]:
    """Find the running model's context length in an ``/api/show`` response.

    Ollama reports model metadata under ``model_info`` with an
    architecture-prefixed key, e.g. ``llama.context_length`` or
    ``qwen2.context_length``. We accept any key ending in ``context_length``
    (and a bare top-level ``context_length`` some servers surface) and coerce
    the first positive integer value.
    """
    candidates: list[Any] = []
    model_info = body.get("model_info")
    if isinstance(model_info, dict):
        for key, value in model_info.items():
            if isinstance(key, str) and key.endswith("context_length"):
                candidates.append(value)
    if "context_length" in body:
        candidates.append(body["context_length"])
    for value in candidates:
        try:
            ctx = int(value)
        except (TypeError, ValueError):
            continue
        if ctx > 0:
            return ctx
    return None


def detect_server_context(
    config: LocalLLMConfig, *, timeout: Optional[float] = None
) -> ServerContextResult:
    """Best-effort detection of the model server's running context length.

    Only the Ollama-native provider exposes its context window (via the
    native ``/api/show`` endpoint). For the OpenAI-compatible provider there
    is no portable way to read the server's context window, so detection
    reports ``context_verified = False`` with an explanatory note —
    JobApplicator cannot verify that the server's real context matches the
    configured budget. Any network or parse failure degrades the same way.

    This function never raises: callers can record the result without a
    try/except and the test/preflight paths stay robust against an
    unreachable or unusual server.
    """
    if config.provider != PROVIDER_OLLAMA:
        return ServerContextResult(
            server_reported_context_tokens=None,
            context_verified=False,
            note=(
                "An OpenAI-compatible endpoint does not expose its context "
                "window, so JobApplicator cannot verify that the server's "
                "real context matches the configured budget."
            ),
        )

    url = _ollama_show_url(config.base_url)
    headers: dict[str, str] = {}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"
    effective_timeout = (
        timeout if timeout is not None else config.effective_timeout_seconds
    )

    try:
        body = _post_json(
            url,
            {"model": config.model},
            headers=headers,
            timeout=effective_timeout,
        )
    except Exception as exc:  # noqa: BLE001 - detection must never raise
        return ServerContextResult(
            server_reported_context_tokens=None,
            context_verified=False,
            note=(
                "Could not read the Ollama server's context length from "
                f"{url}: {exc}"
            ),
        )

    if not isinstance(body, dict):
        return ServerContextResult(
            server_reported_context_tokens=None,
            context_verified=False,
            note=f"Ollama {url} returned a response that was not a JSON object.",
        )

    ctx = _extract_ollama_context_length(body)
    if ctx is None:
        return ServerContextResult(
            server_reported_context_tokens=None,
            context_verified=False,
            note=(
                "Ollama did not report a context length for model "
                f"{config.model!r}; cannot verify the configured budget."
            ),
        )

    num_ctx_note = (
        f" Requested num_ctx is {config.num_ctx}."
        if config.num_ctx is not None
        else ""
    )
    return ServerContextResult(
        server_reported_context_tokens=ctx,
        context_verified=True,
        note=(
            f"Ollama reports a context length of {ctx} tokens for model "
            f"{config.model}.{num_ctx_note}"
        ),
    )


# ---- Installed-model detection (task 135) ----------------------------


@dataclass
class ModelListResult:
    """Outcome of listing the models installed on a local endpoint.

    ``models`` is the list of installed model names (empty on any failure or
    on an unsupported surface). ``ok`` is true only when the listing actually
    succeeded. ``error`` / ``error_kind`` carry a human message and a stable
    machine ``kind`` (from :func:`classify_endpoint_error`, plus the
    ``unsupported`` kind for the OpenAI-compatible surface) when it did not.
    """

    ok: bool
    provider: str
    models: list[str] = field(default_factory=list)
    error: Optional[str] = None
    error_kind: Optional[str] = None


# The OpenAI-compatible surface has no portable installed-model endpoint, so
# ``list_models`` reports this stable kind rather than a transport error.
MODEL_LIST_UNSUPPORTED = "unsupported"


# ---- Explicit model pull (task 137) ----------------------------------
#
# Pulling a model is an explicit, operator-initiated action that complements
# the ``model_not_installed`` diagnosis (task 136): a user who discovers their
# configured model is not installed can install it on demand. It is *never*
# invoked automatically during resume tailoring, preflight, or app startup —
# the only caller is the dedicated pull endpoint.

# Stable advisory carried on every pull result/contract. The backend issues the
# pull to the server but cannot inspect the host's disk or VRAM, so it cannot
# promise the model will download successfully or run after it does.
PULL_DISK_VRAM_ADVISORY = (
    "The backend cannot verify whether this model will fit the host's available "
    "disk or VRAM. The pull may fail partway, fill the disk, or download a model "
    "the host cannot actually run."
)

# Pulling is Ollama-native only; the OpenAI-compatible surface has no portable
# model-pull endpoint, so :meth:`LocalLLMClient.pull_model` reports this stable
# kind rather than raising.
PULL_UNSUPPORTED = MODEL_LIST_UNSUPPORTED


def _coerce_optional_int(value: Any) -> Optional[int]:
    """Coerce a value to a non-negative int, or ``None`` when absent/invalid."""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@dataclass
class PullProgress:
    """One structured progress update from a streamed model pull.

    ``status`` is Ollama's progress string (e.g. ``"pulling manifest"``,
    ``"downloading"``, ``"success"``). ``completed`` / ``total`` are the
    downloaded and total byte counts when the server reports them (``None``
    otherwise). ``error`` carries a server-reported per-line pull error.
    """

    status: str
    completed: Optional[int] = None
    total: Optional[int] = None
    digest: Optional[str] = None
    error: Optional[str] = None


@dataclass
class ModelPullResult:
    """Outcome of an explicit model pull.

    ``ok`` is true only when the stream completed without a server-reported or
    transport error. ``updates`` collects every :class:`PullProgress` surfaced
    during the pull. ``error`` / ``error_kind`` carry a human message and a
    stable machine ``kind`` on failure (``unsupported`` for a non-Ollama
    provider, otherwise a :func:`classify_endpoint_error` kind). ``advisory``
    always restates that disk/VRAM fit cannot be verified.
    """

    ok: bool
    provider: str
    model: str
    updates: list[PullProgress] = field(default_factory=list)
    error: Optional[str] = None
    error_kind: Optional[str] = None
    advisory: str = PULL_DISK_VRAM_ADVISORY


def _pull_progress_from_line(line: dict[str, Any]) -> PullProgress:
    """Build a :class:`PullProgress` from one Ollama ``/api/pull`` JSON line."""
    status = line.get("status")
    if not isinstance(status, str):
        status = ""
    digest = line.get("digest")
    error = line.get("error")
    return PullProgress(
        status=status,
        completed=_coerce_optional_int(line.get("completed")),
        total=_coerce_optional_int(line.get("total")),
        digest=digest if isinstance(digest, str) else None,
        error=error if isinstance(error, str) else None,
    )


def _extract_ollama_model_names(body: dict[str, Any]) -> list[str]:
    """Pull installed model names from an Ollama ``/api/tags`` response.

    Ollama returns ``{"models": [{"name": "llama3.1:8b", ...}, ...]}``. Each
    entry's ``name`` (falling back to ``model``) is the installed model tag.
    Anything malformed is skipped rather than raising.
    """
    names: list[str] = []
    models = body.get("models")
    if isinstance(models, list):
        for entry in models:
            if isinstance(entry, dict):
                name = entry.get("name") or entry.get("model")
                if isinstance(name, str) and name:
                    names.append(name)
            elif isinstance(entry, str) and entry:
                names.append(entry)
    return names


# ---- Connection diagnosis (task 136) ---------------------------------


@dataclass
class ConnectionDiagnosis:
    """Diagnosed outcome of a local LLM connection test.

    Turns an opaque transport failure into an actionable one by distinguishing
    *why* a test failed via a stable :attr:`error_kind` and, for the
    Ollama-native provider, reporting the installed model list. ``error_kind``
    is :data:`ERROR_KIND_NONE` on success, and one of
    :data:`ENDPOINT_ERROR_UNAVAILABLE`, :data:`ENDPOINT_ERROR_GENERATION_TIMEOUT`,
    :data:`ENDPOINT_ERROR_BAD_URL`, :data:`ERROR_KIND_MODEL_NOT_INSTALLED`, or
    :data:`ENDPOINT_ERROR_UNEXPECTED` on failure. ``message`` is a human-readable
    line that reflects the kind so the UI can show a clear, distinct error for
    each class. A generation timeout (server reached but did not finish in time)
    is distinguished from a connection timeout (server unreachable, which keeps
    the ``endpoint_unavailable`` kind) (task 144).
    """

    ok: bool
    provider: str
    model: str
    error_kind: str
    message: str
    installed_models: list[str] = field(default_factory=list)
    latency_ms: Optional[int] = None
    error: Optional[str] = None


def _probe_failure_message(kind: str, detail: Optional[str]) -> str:
    """A clear, kind-aware message for a failed chat probe.

    The classified ``kind`` prefixes a short explanation; ``detail`` (the chat
    probe's own error string, which already names the attempted URL) is appended
    so the underlying cause is preserved.
    """
    detail = detail or "no additional detail"
    if kind == ENDPOINT_ERROR_UNAVAILABLE:
        return (
            "Endpoint unavailable — could not reach the local LLM server. "
            f"{detail}"
        )
    if kind == ENDPOINT_ERROR_GENERATION_TIMEOUT:
        return (
            "Generation timed out — the server was reached but did not finish "
            f"generating in time. The model may be slow or overloaded, or the "
            f"timeout may be too short. {detail}"
        )
    if kind == ENDPOINT_ERROR_BAD_URL:
        return (
            "Wrong provider URL — the host is reachable but the endpoint or API "
            f"surface looks wrong. {detail}"
        )
    return f"Connection test failed. {detail}"


# ---- Truncation detection helpers (task 163) -------------------------


def _is_truncated(request_id: Optional[str], reason: Optional[str]) -> bool:
    """Return True when the diagnostic record indicates the output was cut off.

    Checks (in order):
    1. ``done_reason == "length"`` from the Ollama response.
    2. ``eval_count >= num_predict`` (model hit the token cap).
    3. The validation error is "Unterminated string" (truncated JSON) AND
       eval_count is within 5% of num_predict.
    """
    if not request_id:
        return False
    record = diagnostics_store.get_request(request_id)
    if record is None:
        return False
    if record.done_reason == "length":
        return True
    num_predict = record.num_predict
    eval_count = record.eval_count
    if num_predict and eval_count and eval_count >= num_predict:
        return True
    if (
        reason
        and "Unterminated string" in reason
        and num_predict
        and eval_count
        and eval_count >= num_predict * 0.95
    ):
        return True
    return False


def _get_record_num_predict(request_id: Optional[str]) -> Optional[int]:
    """Return the num_predict value from the diagnostic record, or None."""
    if not request_id:
        return None
    record = diagnostics_store.get_request(request_id)
    return record.num_predict if record else None


def _store_content_preview(request_id: str, content: str) -> None:
    """Store first/last 500 chars of generated content for truncation diagnosis (task 163)."""
    head = content[:500]
    tail = content[-500:] if len(content) > 500 else None
    diagnostics_store.update_content_preview(request_id, head, tail)


class LocalLLMClient:
    """A tiny local chat client with two provider surfaces.

    The ``openai_compatible`` provider speaks ``POST {base_url}/chat/completions``
    (Ollama's ``/v1`` surface, vLLM, LM Studio, llama.cpp's server). The
    ``ollama`` provider speaks Ollama's native ``POST {base_url}/api/chat`` at
    the server root, optionally carrying ``options.num_ctx``. Routing is by
    provider, not by num_ctx (task 129). Errors are returned as a non-OK
    :class:`LLMCallResult` rather than raised, so callers can fall back to
    Claude Code cleanly.
    """

    def __init__(self, config: LocalLLMConfig):
        self.config = config

    @property
    def provider_id(self) -> str:
        return _local_provider_label(self.config)

    def _chat_url(self) -> str:
        return f"{self.config.base_url.rstrip('/')}/chat/completions"

    def _ollama_native_chat_url(self) -> str:
        """The native ``/api/chat`` endpoint derived from ``base_url``.

        Ollama's OpenAI-compatible surface lives under ``/v1``; its native
        chat API is ``/api/chat`` at the server root. Strip a trailing
        ``/v1`` so a configured ``http://host:11434/v1`` resolves to
        ``http://host:11434/api/chat``.
        """
        base = self.config.base_url.rstrip("/")
        if base.endswith("/v1"):
            base = base[: -len("/v1")]
        return f"{base}/api/chat"

    def _ollama_native_tags_url(self) -> str:
        """The native ``/api/tags`` endpoint derived from ``base_url``.

        Like :meth:`_ollama_native_chat_url`, the installed-model listing lives
        at the server root, so a configured ``http://host:11434/v1`` resolves
        to ``http://host:11434/api/tags`` (the ``/v1`` suffix is stripped).
        """
        base = self.config.base_url.rstrip("/")
        if base.endswith("/v1"):
            base = base[: -len("/v1")]
        return f"{base}/api/tags"

    def _ollama_native_pull_url(self) -> str:
        """The native ``/api/pull`` endpoint derived from ``base_url``.

        Like the other native helpers, the pull API lives at the server root,
        so a configured ``http://host:11434/v1`` resolves to
        ``http://host:11434/api/pull`` (the ``/v1`` suffix is stripped).
        """
        base = self.config.base_url.rstrip("/")
        if base.endswith("/v1"):
            base = base[: -len("/v1")]
        return f"{base}/api/pull"

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        response_format: Optional[dict[str, Any]] = None,
        timeout: Optional[float] = None,
        task: Optional[str] = None,
        run_id: Optional[str] = None,
        estimated_input_tokens: Optional[int] = None,
        num_predict_override: Optional[int] = None,
    ) -> LLMCallResult:
        """Send a chat-completions request and return the result."""
        prompt_text = "\n\n".join(
            f"{m.get('role', '')}: {m.get('content', '')}" for m in messages
        )
        budget_check = check_context_budget(prompt_text, self.config.context_budget)
        if budget_check.over_budget:
            return LLMCallResult(
                ok=False,
                provider=self.provider_id,
                model=self.config.model,
                task=task,
                error=(
                    "local LLM input over budget: estimated "
                    f"{budget_check.estimated_input_tokens} > "
                    f"{budget_check.max_input_tokens}; refusing to send prompt"
                ),
                context=budget_check.as_dict(),
            )

        # Routing is decided by the *provider*, not by num_ctx. The
        # Ollama-native provider always speaks its native ``/api/chat`` surface;
        # that endpoint exists at the server root regardless of whether a base
        # URL accidentally still carries a ``/v1`` suffix. Routing on num_ctx
        # (the previous behaviour) sent an Ollama server with no num_ctx
        # configured to ``/chat/completions``, which only exists under ``/v1``
        # on Ollama and 404s against a bare ``http://host:11434`` base URL.
        #
        # ``options.num_ctx`` is an optional add-on: Ollama only honours a
        # custom server context length on the native surface, so we attach it
        # when (and only when) it is configured. The OpenAI-compatible provider
        # speaks ``/chat/completions`` and never sends num_ctx — there is no
        # per-request way to set it there (tasks 126, 129).
        # Every structured (JSON) call reinforces a concise "JSON only, no
        # reasoning/prose/markdown" instruction as a leading system message,
        # regardless of provider or ``thinking_mode``. This is built once and
        # shared by both provider branches so the instruction is added exactly
        # once; free-text calls (no ``response_format``) are left untouched
        # (task 141).
        outbound_messages = messages
        if response_format is not None:
            outbound_messages = [
                {"role": "system", "content": _JSON_ONLY_SYSTEM_PROMPT},
                *messages,
            ]

        if self.config.provider == PROVIDER_OLLAMA:
            url = self._ollama_native_chat_url()
            # Priority: caller override (e.g. repair retry) → explicit global
            # override → per-step user budget (task 163). The per-step budget
            # always resolves to a non-null value so generation is always bounded.
            if num_predict_override is not None:
                num_predict = num_predict_override
            else:
                num_predict = self.config.max_output_tokens
                if num_predict is None:
                    num_predict = self.config.output_budget_for_task(task)
            payload: dict[str, Any] = {
                "model": self.config.model,
                "messages": outbound_messages,
                "stream": True,
            }
            # ``options`` collects the Ollama-native generation controls.
            # ``num_ctx`` (server context length), ``num_predict`` (the
            # output-token cap, task 140), and ``temperature`` (the deterministic
            # default for structured calls, task 141) all live here, so the block
            # is created once and shared — a cap set alongside num_ctx and a
            # structured-call temperature yield a single options block carrying
            # every applicable key.
            # IMPORTANT: ``think`` must NOT go here; it must be a top-level key
            # (sibling of ``model``/``messages``/``stream``). Putting it under
            # ``options`` has no effect and causes the model to spend the full
            # budget on thinking (task 153).
            options: dict[str, Any] = {}
            if self.config.num_ctx is not None:
                options["num_ctx"] = self.config.num_ctx
            if num_predict is not None:
                options["num_predict"] = num_predict
            if response_format is not None:
                # Structured calls request a deterministic temperature via the
                # Ollama-native ``options.temperature`` field (task 141).
                options["temperature"] = DEFAULT_JSON_TEMPERATURE
            if options:
                payload["options"] = options
            if response_format is not None:
                # Native /api/chat uses a top-level ``format`` field rather
                # than OpenAI's ``response_format``; ``"json"`` is the
                # supported structured-output value.
                payload["format"] = "json"
            # Reasoning mode: when ``off``, send top-level ``think: false`` to
            # ask Ollama not to emit reasoning. This is a top-level key — NOT
            # under ``options`` — and only applies to the Ollama-native surface.
            # ``reasoning_mode == "allowed"`` omits the flag so the model may
            # reason freely (task 153). Disabling reasoning is best-effort — a
            # reasoning-tuned model may ignore it — so the strip step in
            # ``chat_json`` remains the reliable backstop.
            if self.config.reasoning_mode == REASONING_MODE_OFF:
                payload["think"] = False
        else:
            url = self._chat_url()
            # Same budget priority for the OpenAI-compatible surface (task 163).
            if num_predict_override is not None:
                num_predict = num_predict_override
            else:
                num_predict = self.config.max_output_tokens
                if num_predict is None:
                    num_predict = self.config.output_budget_for_task(task)
            # The OpenAI-compatible surface has no portable native
            # disable-reasoning flag, so the JSON-only instruction is carried in
            # the shared ``outbound_messages`` system message above (for every
            # structured call, not just ``no_thinking``); a provider-specific
            # reasoning flag is *never* sent to this surface. Best-effort, again
            # backstopped by the strip step in ``chat_json`` (tasks 131, 141).
            payload = {
                "model": self.config.model,
                "messages": outbound_messages,
            }
            # The OpenAI-compatible surface caps output via the top-level
            # ``max_tokens`` field (the provider-native equivalent of Ollama's
            # ``num_predict``); sent only when a cap is configured (task 140).
            if num_predict is not None:
                payload["max_tokens"] = num_predict
            if response_format is not None:
                payload["response_format"] = response_format
                # Structured calls request a deterministic temperature via the
                # top-level ``temperature`` field — the OpenAI-compatible
                # equivalent of Ollama's ``options.temperature`` (task 141).
                payload["temperature"] = DEFAULT_JSON_TEMPERATURE

        headers: dict[str, str] = {}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"

        # An explicit per-call ``timeout`` wins; otherwise use the config's
        # provider-aware effective timeout (Ollama 180s by default, others
        # 60s). This resolved value is the per-call bound passed to the
        # outbound request below (task 130).
        effective_timeout = (
            timeout if timeout is not None else self.config.effective_timeout_seconds
        )

        start = time.monotonic()
        think_sent_flag = (
            self.config.provider == PROVIDER_OLLAMA
            and self.config.reasoning_mode == REASONING_MODE_OFF
            and response_format is not None
        )
        diagnostic = diagnostics_store.create_request(
            run_id=run_id,
            step=task,
            provider=self.provider_id,
            model=self.config.model,
            endpoint_url=url,
            configured_context_budget_tokens=budget_check.context_window_tokens,
            usable_input_budget_tokens=budget_check.max_input_tokens,
            estimated_input_tokens=(
                estimated_input_tokens or budget_check.estimated_input_tokens
            ),
            requested_num_ctx=(
                self.config.num_ctx if self.config.provider == PROVIDER_OLLAMA else None
            ),
            num_predict=num_predict,
            temperature=(
                DEFAULT_JSON_TEMPERATURE if response_format is not None else None
            ),
            stream=self.config.provider == PROVIDER_OLLAMA,
            think_sent=think_sent_flag,
        )
        try:
            if self.config.provider == PROVIDER_OLLAMA:
                body = self._chat_ollama_streaming(
                    url,
                    payload,
                    headers=headers,
                    timeout=effective_timeout,
                    diagnostic_request_id=diagnostic.request_id,
                )
            else:
                body = _post_json(
                    url, payload, headers=headers, timeout=effective_timeout
                )
        except urllib.error.HTTPError as exc:
            # Keep the existing human message but attach a classified kind so
            # the diagnostic test endpoint can tell a wrong URL/surface (404/405)
            # from an otherwise-unexpected HTTP status (task 136).
            kind, _ = classify_endpoint_error(exc, base_url=url)
            diagnostics_store.complete_request(
                diagnostic.request_id,
                status=STATUS_FAILED,
                error=f"HTTP {exc.code} from {url}: {exc.reason}",
                transport_status=TRANSPORT_STATUS_FAILED,
            )
            return LLMCallResult(
                ok=False,
                provider=self.provider_id,
                model=self.config.model,
                task=task,
                error=f"HTTP {exc.code} from {url}: {exc.reason}",
                error_kind=kind,
                diagnostic_request_id=diagnostic.request_id,
            )
        except urllib.error.URLError as exc:
            # ``urllib`` wraps a *connect-time* failure (connect/DNS never
            # completed, including a connect-time ``TimeoutError`` or
            # ``ConnectionRefusedError``) in a ``URLError`` raised from inside
            # ``urlopen`` before the request finishes. So a ``URLError`` whose
            # reason is a ``TimeoutError`` is a **connection timeout**: the
            # server could not be reached in time. It keeps the existing
            # ``endpoint_unavailable`` kind and the documented "timeout after Ns
            # contacting ..." string (which preflight's ``_is_timeout`` matches).
            reason = exc.reason
            if isinstance(reason, TimeoutError):
                msg = f"timeout after {effective_timeout}s contacting {url}"
            else:
                msg = f"connection error contacting {url}: {reason}"
            timeout_kind = TIMEOUT_CONNECT if isinstance(reason, TimeoutError) else None
            diagnostics_store.complete_request(
                diagnostic.request_id,
                status=STATUS_FAILED,
                error=msg,
                timeout_kind=timeout_kind,
                transport_status=TRANSPORT_STATUS_FAILED,
            )
            return LLMCallResult(
                ok=False,
                provider=self.provider_id,
                model=self.config.model,
                task=task,
                error=msg,
                error_kind=ENDPOINT_ERROR_UNAVAILABLE,
                diagnostic_request_id=diagnostic.request_id,
            )
        except LocalLLMStreamStalledTimeout:
            idle_timeout = _ollama_stream_idle_timeout_seconds(effective_timeout)
            idle_label = f"{idle_timeout:g}s" if idle_timeout is not None else f"{effective_timeout}s"
            error = (
                f"generation stalled after {idle_label}: reached "
                f"{url} but the stream stopped producing chunks"
            )
            diagnostics_store.complete_request(
                diagnostic.request_id,
                status=STATUS_FAILED,
                error=error,
                timeout_kind=TIMEOUT_STALLED,
                transport_status=TRANSPORT_STATUS_TIMEOUT,
            )
            return LLMCallResult(
                ok=False,
                provider=self.provider_id,
                model=self.config.model,
                task=task,
                error=error,
                error_kind=ENDPOINT_ERROR_GENERATION_TIMEOUT,
                diagnostic_request_id=diagnostic.request_id,
            )
        except TimeoutError:
            # A *bare* ``TimeoutError`` (not wrapped in ``URLError``) reaches
            # here from the read phase — ``urlopen``'s response-header read or
            # ``resp.read()`` in ``_post_json`` — which only runs *after* the
            # connection was established and the request was dispatched. The
            # connection is therefore known to have succeeded, so this is a
            # **generation timeout**: the reachable server simply did not finish
            # generating in time. We label it accordingly rather than as an
            # unreachable endpoint.
            #
            # Attribution limit: the single ``urllib`` ``timeout=`` bounds the
            # whole request, so we cannot tell a server that accepted the
            # connection but stalled *before* the first byte from one that
            # stalled *mid-generation* — both surface as a bare read-phase
            # ``TimeoutError`` and both count as a generation timeout here. We
            # only ever upgrade to the generation-timeout label when the
            # connection is known to have succeeded (this branch); the
            # connect-time case above stays ``endpoint_unavailable``.
            snapshot = diagnostics_store.snapshot()
            current = next(
                (
                    r
                    for r in snapshot["recent_requests"]
                    if r["request_id"] == diagnostic.request_id
                ),
                {},
            )
            timeout_kind = (
                TIMEOUT_GENERATION
                if current.get("time_to_first_chunk_ms") is not None
                else TIMEOUT_READ
            )
            error = (
                f"generation timed out after {effective_timeout}s: reached "
                f"{url} but it did not finish generating"
            )
            diagnostics_store.complete_request(
                diagnostic.request_id,
                status=STATUS_FAILED,
                error=error,
                timeout_kind=timeout_kind,
                transport_status=TRANSPORT_STATUS_TIMEOUT,
            )
            return LLMCallResult(
                ok=False,
                provider=self.provider_id,
                model=self.config.model,
                task=task,
                error=error,
                error_kind=ENDPOINT_ERROR_GENERATION_TIMEOUT,
                diagnostic_request_id=diagnostic.request_id,
            )
        except (json.JSONDecodeError, ValueError) as exc:
            diagnostics_store.complete_request(
                diagnostic.request_id,
                status=STATUS_FAILED,
                error=f"invalid response from {url}: {exc}",
                transport_status=TRANSPORT_STATUS_FAILED,
            )
            return LLMCallResult(
                ok=False,
                provider=self.provider_id,
                model=self.config.model,
                task=task,
                error=f"invalid response from {url}: {exc}",
                error_kind=ENDPOINT_ERROR_UNEXPECTED,
                diagnostic_request_id=diagnostic.request_id,
            )

        latency_ms = int((time.monotonic() - start) * 1000)
        content = _extract_content(body)
        if content is None:
            diagnostics_store.complete_request(
                diagnostic.request_id,
                status=STATUS_FAILED,
                error="response missing choices[0].message.content",
                transport_status=TRANSPORT_STATUS_COMPLETED,
                output_status="content_empty",
            )
            return LLMCallResult(
                ok=False,
                provider=self.provider_id,
                model=self.config.model,
                task=task,
                error="response missing choices[0].message.content",
                latency_ms=latency_ms,
                diagnostic_request_id=diagnostic.request_id,
            )
        model = body.get("model") or self.config.model
        # Record whether the model returned a structured ``message.thinking``
        # field. It is detected here but never copied into ``content`` (only
        # ``_extract_content`` feeds ``content``), so the reasoning text is not
        # persisted by default while the fact that it occurred stays observable
        # via ``thinking_returned`` (task 142).
        # Ollama's native ``/api/chat`` response carries server-reported
        # generation telemetry (token counts and timings); the OpenAI-compatible
        # surface does not, so metrics are extracted only for the Ollama-native
        # provider and left ``None`` otherwise (task 143).
        generation_metrics = (
            extract_generation_metrics(body)
            if self.config.provider == PROVIDER_OLLAMA
            else None
        )
        diagnostics_store.complete_request(
            diagnostic.request_id,
            status=STATUS_SUCCEEDED,
            transport_status=TRANSPORT_STATUS_COMPLETED,
            output_status=OUTPUT_STATUS_CONTENT_VALID,
        )
        return LLMCallResult(
            ok=True,
            provider=self.provider_id,
            model=model,
            task=task,
            content=content,
            thinking_returned=_extract_thinking(body) is not None,
            latency_ms=latency_ms,
            generation_metrics=generation_metrics,
            diagnostic_request_id=diagnostic.request_id,
        )

    def _chat_ollama_streaming(
        self,
        url: str,
        payload: dict[str, Any],
        *,
        headers: dict[str, str],
        timeout: float,
        diagnostic_request_id: str,
    ) -> dict[str, Any]:
        content_parts: list[str] = []
        final_body: dict[str, Any] = {}
        first_chunk_seen = False
        last_chunk_monotonic: Optional[float] = None
        idle_timeout = _ollama_stream_idle_timeout_seconds(timeout)
        thinking_detected = False
        thinking_started_emitted = False
        content_started_emitted = False

        if getattr(_post_json, "__module__", __name__) != __name__:
            diagnostics_store.add_event(diagnostic_request_id, None, None, "connected to Ollama")
            body = _post_json(url, payload, headers=headers, timeout=timeout)
            if isinstance(body, dict):
                message = body.get("message")
                thinking_chars = 0
                content_chars = 0
                if isinstance(message, dict):
                    thinking = message.get("thinking")
                    content = message.get("content")
                    thinking_chars = len(thinking) if isinstance(thinking, str) else 0
                    content_chars = len(content) if isinstance(content, str) else 0
                diagnostics_store.update_chunk(
                    diagnostic_request_id,
                    thinking_chars=thinking_chars,
                    content_chars=content_chars,
                )
                diagnostics_store.update_final_metrics(diagnostic_request_id, body)
            return body

        def connected() -> None:
            diagnostics_store.add_event(
                diagnostic_request_id,
                None,
                payload.get("task") if isinstance(payload.get("task"), str) else None,
                "connected to Ollama",
            )

        try:
            for line in _post_json_stream_with_connect_event(
                url,
                payload,
                headers=headers,
                timeout=timeout,
                idle_timeout=idle_timeout,
                on_connected=connected,
            ):
                now = time.monotonic()
                if (
                    first_chunk_seen
                    and idle_timeout is not None
                    and last_chunk_monotonic is not None
                    and now - last_chunk_monotonic > idle_timeout
                ):
                    raise LocalLLMStreamStalledTimeout(
                        f"Ollama stream stalled for more than {idle_timeout:g}s"
                    )
                if not isinstance(line, dict):
                    continue
                if not first_chunk_seen:
                    first_chunk_seen = True
                    diagnostics_store.add_event(
                        diagnostic_request_id, None, None, "first chunk received"
                    )
                final_body = line
                message = line.get("message")
                thinking = ""
                content = ""
                if isinstance(message, dict):
                    raw_thinking = message.get("thinking")
                    raw_content = message.get("content")
                    thinking = raw_thinking if isinstance(raw_thinking, str) else ""
                    content = raw_content if isinstance(raw_content, str) else ""
                if thinking:
                    thinking_detected = True
                    if not thinking_started_emitted:
                        thinking_started_emitted = True
                        diagnostics_store.add_event(
                            diagnostic_request_id, None, None, "thinking stream started"
                        )
                if content:
                    if not content_started_emitted:
                        content_started_emitted = True
                        diagnostics_store.add_event(
                            diagnostic_request_id, None, None, "content stream started"
                        )
                    content_parts.append(content)
                diagnostics_store.update_chunk(
                    diagnostic_request_id,
                    thinking_chars=len(thinking),
                    content_chars=len(content),
                )
                last_chunk_monotonic = now
                if line.get("done") is True:
                    diagnostics_store.update_final_metrics(diagnostic_request_id, line)
                    break
        except LocalLLMStreamStalledTimeout as exc:
            if first_chunk_seen:
                diagnostics_store.add_event(
                    diagnostic_request_id,
                    None,
                    None,
                    "stream stalled waiting for next chunk",
                    kind=STATUS_FAILED,
                )
                raise LocalLLMStreamStalledTimeout(str(exc) or "stream stalled") from exc
            raise TimeoutError(str(exc) or "stream read timed out") from exc

        if content_parts:
            final_body = dict(final_body)
            final_body["message"] = dict(final_body.get("message") or {})
            final_body["message"]["content"] = "".join(content_parts)
        if thinking_detected:
            final_body = dict(final_body)
            msg = dict(final_body.get("message") or {})
            if not msg.get("thinking"):
                msg["thinking"] = "1"  # sentinel: thinking was streamed; actual text is never stored
            final_body["message"] = msg
        return final_body

    def chat_json(
        self,
        messages: list[dict[str, str]],
        *,
        required_fields: list[str],
        task: Optional[str] = None,
        timeout: Optional[float] = None,
        run_id: Optional[str] = None,
        estimated_input_tokens: Optional[int] = None,
    ) -> LLMCallResult:
        """Chat and validate the reply as JSON with ``required_fields``.

        On a schema-validation failure the call is retried *once* with a
        repair prompt that uses a slightly larger output budget. The returned
        result records ``schema_valid`` and whether a repair (``repaired``) was
        used, and is logged. Truncated output (done_reason=length or eval_count
        >= num_predict) is classified as ``output_truncated`` with a clear
        fallback reason (task 163).
        """
        result = self.chat(
            messages,
            response_format={"type": "json_object"},
            timeout=timeout,
            task=task,
            run_id=run_id,
            estimated_input_tokens=estimated_input_tokens,
        )
        if not result.ok:
            result.schema_valid = False
            _log_call(result)
            return result

        # An inline ``<think>`` block in the content is reasoning too: flag it
        # so ``thinking_returned`` is meaningful for both the structured
        # ``message.thinking`` shape (set in ``chat``) and the inline shape. The
        # block is stripped below before parsing, so the flag stays set even
        # though the surfaced/parsed output never contains it (task 142).
        if result.content and _THINK_BLOCK_RE.search(result.content):
            result.thinking_returned = True

        # Strip any reasoning ("thinking") text from the content *before*
        # parsing, so a reasoning model that wraps valid JSON in a ``<think>``
        # block is recovered instead of discarded. Under ``hide_thinking`` the
        # stripped content also replaces ``result.content`` so the reasoning
        # never reaches persisted artifacts or logs downstream (task 131).
        cleaned = strip_thinking(result.content)
        if self.config.thinking_mode == THINKING_MODE_HIDE:
            result.content = cleaned

        # Store bounded content preview for the first call so operators can
        # inspect truncated JSON without seeing the full prompt (task 163).
        if result.diagnostic_request_id and cleaned:
            _store_content_preview(result.diagnostic_request_id, cleaned)

        # Thinking-only check (task 149): if the model returned reasoning but
        # no answer — empty content after stripping — that is a model-suitability
        # failure, not a generic schema error. Return now so the operator sees the
        # specific warning instead of a misleading "schema validation failed".
        if result.thinking_returned and not (cleaned or "").strip():
            result.schema_valid = False
            result.error = THINKING_WITHOUT_CONTENT_WARNING
            if result.diagnostic_request_id:
                diagnostics_store.record_suitability_warning(
                    result.diagnostic_request_id, THINKING_WITHOUT_CONTENT_WARNING
                )
                diagnostics_store.update_output_status(
                    result.diagnostic_request_id, OUTPUT_STATUS_THINKING_ONLY
                )
                diagnostics_store.update_status(
                    result.diagnostic_request_id,
                    STATUS_FALLBACK,
                    fallback_used=True,
                    fallback_reason="local output contained only thinking and no content; deterministic fallback used",
                )
            _log_call(result)
            return result

        data, reason = validate_json_payload(cleaned, required_fields)
        if reason is None:
            result.parsed = data
            result.schema_valid = True
            _log_call(result)
            return result

        # First call produced invalid JSON: update output status before repair.
        if result.diagnostic_request_id:
            # Check truncation on first-call failure (task 163).
            if _is_truncated(result.diagnostic_request_id, reason):
                diagnostics_store.update_output_status(
                    result.diagnostic_request_id, OUTPUT_STATUS_TRUNCATED
                )
            else:
                diagnostics_store.update_output_status(
                    result.diagnostic_request_id, OUTPUT_STATUS_CONTENT_SCHEMA_INVALID
                )

        # One repair attempt: feed the (cleaned) bad reply back with the reason,
        # using a larger output budget so a truncation-recovery has more room.
        repair_num_predict = self.config.repair_budget_for_task(task)
        repair_messages = [
            *messages,
            {"role": "assistant", "content": cleaned or ""},
            {"role": "user", "content": _repair_prompt(required_fields, reason)},
        ]
        retry = self.chat(
            repair_messages,
            response_format={"type": "json_object"},
            timeout=timeout,
            task=task,
            run_id=run_id,
            estimated_input_tokens=estimated_input_tokens,
            num_predict_override=repair_num_predict,
        )
        retry.repaired = True
        if not retry.ok:
            retry.schema_valid = False
            _log_call(retry)
            return retry
        if retry.content and _THINK_BLOCK_RE.search(retry.content):
            retry.thinking_returned = True
        cleaned_retry = strip_thinking(retry.content)
        if self.config.thinking_mode == THINKING_MODE_HIDE:
            retry.content = cleaned_retry

        # Store content preview for the repair call too (task 163).
        if retry.diagnostic_request_id and cleaned_retry:
            _store_content_preview(retry.diagnostic_request_id, cleaned_retry)

        # Same thinking-only suitability check for the repair result (task 149).
        if retry.thinking_returned and not (cleaned_retry or "").strip():
            retry.schema_valid = False
            retry.error = THINKING_WITHOUT_CONTENT_WARNING
            if retry.diagnostic_request_id:
                diagnostics_store.record_suitability_warning(
                    retry.diagnostic_request_id, THINKING_WITHOUT_CONTENT_WARNING
                )
                diagnostics_store.update_output_status(
                    retry.diagnostic_request_id, OUTPUT_STATUS_THINKING_ONLY
                )
                diagnostics_store.update_status(
                    retry.diagnostic_request_id,
                    STATUS_FALLBACK,
                    fallback_used=True,
                    fallback_reason="local output contained only thinking and no content; deterministic fallback used",
                )
            _log_call(retry)
            return retry
        data2, reason2 = validate_json_payload(cleaned_retry, required_fields)
        retry.parsed = data2
        retry.schema_valid = reason2 is None
        if reason2 is not None:
            # Determine the specific fallback reason (task 163).
            is_trunc = retry.diagnostic_request_id and _is_truncated(
                retry.diagnostic_request_id, reason2
            )
            if is_trunc:
                num_predict_used = _get_record_num_predict(retry.diagnostic_request_id)
                fallback_reason = (
                    f"local output truncated at num_predict={num_predict_used}; "
                    "deterministic fallback used"
                )
                retry.error = (
                    f"Local LLM output was truncated at num_predict={num_predict_used} "
                    "before valid JSON completed. Increase max output tokens or reduce "
                    "the requested output size."
                )
                if retry.diagnostic_request_id:
                    diagnostics_store.update_output_status(
                        retry.diagnostic_request_id, OUTPUT_STATUS_TRUNCATED
                    )
            elif "invalid JSON" in (reason2 or ""):
                fallback_reason = "local output was not valid JSON; deterministic fallback used"
                retry.error = f"schema validation failed after repair: {reason2}"
                if retry.diagnostic_request_id:
                    diagnostics_store.update_output_status(
                        retry.diagnostic_request_id, OUTPUT_STATUS_CONTENT_INVALID_JSON
                    )
            else:
                fallback_reason = "local output parsed as JSON but failed schema validation; deterministic fallback used"
                retry.error = f"schema validation failed after repair: {reason2}"
                if retry.diagnostic_request_id:
                    diagnostics_store.update_output_status(
                        retry.diagnostic_request_id, OUTPUT_STATUS_CONTENT_SCHEMA_INVALID
                    )
            if retry.diagnostic_request_id:
                diagnostics_store.update_status(
                    retry.diagnostic_request_id,
                    STATUS_FALLBACK,
                    fallback_used=True,
                    fallback_reason=fallback_reason,
                )
        elif retry.diagnostic_request_id:
            diagnostics_store.update_output_status(
                retry.diagnostic_request_id, OUTPUT_STATUS_CONTENT_VALID
            )
        _log_call(retry)
        return retry

    def test_connection(self) -> LLMCallResult:
        """Send a minimal prompt to verify the endpoint and model respond."""
        result = self.chat(
            [{"role": "user", "content": "Reply with the single word: pong"}],
            task="test_connection",
        )
        return result

    def list_models(self) -> ModelListResult:
        """List the models installed on the configured endpoint.

        Installed-model detection is **Ollama-native only**: the native
        ``/api/tags`` endpoint (derived from ``base_url`` by stripping a
        trailing ``/v1``) reports the installed model tags. For the
        OpenAI-compatible provider there is no portable model-listing
        endpoint, so this returns a non-OK result with ``error_kind`` of
        :data:`MODEL_LIST_UNSUPPORTED` rather than raising.

        Transport errors never raise either: they are classified via
        :func:`classify_endpoint_error` and returned as a non-OK result so
        callers (the diagnostics in task 136, the UI in task 138) can act on
        the ``error_kind`` without a try/except.
        """
        if self.config.provider != PROVIDER_OLLAMA:
            return ModelListResult(
                ok=False,
                provider=self.provider_id,
                error=(
                    "Listing installed models is only supported for the "
                    "Ollama-native provider; the OpenAI-compatible surface has "
                    "no portable model-listing endpoint."
                ),
                error_kind=MODEL_LIST_UNSUPPORTED,
            )

        url = self._ollama_native_tags_url()
        headers: dict[str, str] = {}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"

        try:
            body = _get_json(
                url,
                headers=headers,
                timeout=self.config.effective_timeout_seconds,
            )
        except Exception as exc:  # noqa: BLE001 - classified, never re-raised
            kind, message = classify_endpoint_error(exc, base_url=url)
            return ModelListResult(
                ok=False,
                provider=self.provider_id,
                error=message,
                error_kind=kind,
            )

        if not isinstance(body, dict):
            return ModelListResult(
                ok=False,
                provider=self.provider_id,
                error=f"Ollama {url} returned a response that was not a JSON object.",
                error_kind=ENDPOINT_ERROR_UNEXPECTED,
            )

        return ModelListResult(
            ok=True,
            provider=self.provider_id,
            models=_extract_ollama_model_names(body),
        )

    def iter_pull_model(self, name: str):
        """Yield :class:`PullProgress` for each line of a streamed model pull.

        The streaming primitive behind :meth:`pull_model` and the pull
        endpoint: it POSTs to Ollama's native ``/api/pull`` (derived from
        ``base_url`` by stripping a trailing ``/v1``) and yields one structured
        progress update per newline-delimited JSON line. Transport errors are
        **not** caught here — they propagate so the caller can classify them via
        :func:`classify_endpoint_error`. Assumes the Ollama-native provider and
        a non-empty ``name`` (the public :meth:`pull_model` and the endpoint
        guard both before calling this).
        """
        url = self._ollama_native_pull_url()
        headers: dict[str, str] = {}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        # ``stream`` is explicit so a future Ollama default change cannot turn
        # this into a single buffered response the NDJSON reader can't parse.
        payload = {"name": name, "stream": True}
        for line in _post_json_stream(
            url,
            payload,
            headers=headers,
            timeout=self.config.effective_timeout_seconds,
        ):
            if isinstance(line, dict):
                yield _pull_progress_from_line(line)

    def pull_model(
        self, name: str, *, on_progress=None
    ) -> ModelPullResult:
        """Pull ``name`` from the configured Ollama server (Ollama-native only).

        Streams the server's ``/api/pull`` progress, surfacing each update as a
        :class:`PullProgress` (and invoking ``on_progress`` with it when given),
        and returns a :class:`ModelPullResult` collecting every update. For the
        OpenAI-compatible provider it returns a clear unsupported result with
        ``error_kind`` :data:`PULL_UNSUPPORTED` rather than raising. Transport
        failures never raise either: they are classified via
        :func:`classify_endpoint_error` and returned as a non-OK result.

        This is an explicit, operator-initiated action only — it is never
        invoked automatically during tailoring, preflight, or startup. The
        backend cannot verify disk/VRAM fit (see :data:`PULL_DISK_VRAM_ADVISORY`,
        always carried on the result).
        """
        name = (name or "").strip()
        if self.config.provider != PROVIDER_OLLAMA:
            return ModelPullResult(
                ok=False,
                provider=self.provider_id,
                model=name,
                error=(
                    "Pulling a model is only supported for the Ollama-native "
                    "provider; the OpenAI-compatible surface has no model-pull "
                    "endpoint."
                ),
                error_kind=PULL_UNSUPPORTED,
            )
        if not name:
            return ModelPullResult(
                ok=False,
                provider=self.provider_id,
                model=name,
                error="a model name is required to pull",
                error_kind=ENDPOINT_ERROR_UNEXPECTED,
            )

        updates: list[PullProgress] = []
        error: Optional[str] = None
        error_kind: Optional[str] = None
        try:
            for progress in self.iter_pull_model(name):
                updates.append(progress)
                if on_progress is not None:
                    on_progress(progress)
                # A server-reported per-line error (e.g. an unknown model name)
                # is preserved as the failure reason; the stream may still emit
                # further lines, so keep the first error seen.
                if progress.error and error is None:
                    error = progress.error
                    error_kind = ENDPOINT_ERROR_UNEXPECTED
        except Exception as exc:  # noqa: BLE001 - classified, never re-raised
            kind, message = classify_endpoint_error(
                exc, base_url=self._ollama_native_pull_url()
            )
            return ModelPullResult(
                ok=False,
                provider=self.provider_id,
                model=name,
                updates=updates,
                error=message,
                error_kind=kind,
            )

        return ModelPullResult(
            ok=error is None,
            provider=self.provider_id,
            model=name,
            updates=updates,
            error=error,
            error_kind=error_kind,
        )

    def diagnose_connection(self) -> ConnectionDiagnosis:
        """Run the connection test and classify *why* it failed (task 136).

        For the **Ollama-native** provider this first lists installed models so
        the result can (a) report them and (b) detect a missing model *before*
        the chat probe surfaces a raw ``HTTP 404``. The three failure classes
        are therefore distinguishable:

        - **endpoint unavailable** — the server could not be reached at all
          (including a connection timeout — connect/DNS never completed);
        - **generation timeout** — the server was reached but did not finish
          generating in time (task 144);
        - **wrong provider URL** — reachable host but the path/surface is wrong;
        - **missing model** — server reachable, configured model not installed.

        For the **OpenAI-compatible** provider model listing is unsupported, so
        a missing model cannot be detected pre-probe; the chat probe runs and
        any transport failure (including a generation timeout) is still
        classified. Never raises.
        """
        installed_models: list[str] = []
        if self.config.provider == PROVIDER_OLLAMA:
            listing = self.list_models()
            if not listing.ok:
                # The /api/tags probe already failed: the server is unreachable
                # or the URL/surface is wrong. Surface that classified failure
                # directly rather than letting the chat probe produce a second,
                # rawer error.
                return ConnectionDiagnosis(
                    ok=False,
                    provider=self.provider_id,
                    model=self.config.model,
                    error_kind=listing.error_kind or ENDPOINT_ERROR_UNEXPECTED,
                    message=listing.error or "Could not list installed models.",
                    installed_models=[],
                    error=listing.error,
                )
            installed_models = listing.models
            if self.config.model not in installed_models:
                installed = (
                    ", ".join(installed_models) if installed_models else "(none)"
                )
                message = (
                    f'Model "{self.config.model}" is not installed on this '
                    f"Ollama server. Installed: {installed}."
                )
                return ConnectionDiagnosis(
                    ok=False,
                    provider=self.provider_id,
                    model=self.config.model,
                    error_kind=ERROR_KIND_MODEL_NOT_INSTALLED,
                    message=message,
                    installed_models=installed_models,
                    error=message,
                )

        result = self.test_connection()
        if result.ok:
            return ConnectionDiagnosis(
                ok=True,
                provider=result.provider,
                model=result.model,
                error_kind=ERROR_KIND_NONE,
                message="Connected — model responded.",
                installed_models=installed_models,
                latency_ms=result.latency_ms,
            )

        kind = result.error_kind or ENDPOINT_ERROR_UNEXPECTED
        return ConnectionDiagnosis(
            ok=False,
            provider=result.provider,
            model=result.model,
            error_kind=kind,
            message=_probe_failure_message(kind, result.error),
            installed_models=installed_models,
            latency_ms=result.latency_ms,
            error=result.error,
        )


# ---- JSON API probe (task 153) ---------------------------------------


_PROBE_MESSAGE_CONTENT = 'Return only this JSON: {"ok": true}'
_PROBE_NUM_PREDICT = 128


@dataclass
class JsonProbeResult:
    """Result of a raw JSON API probe against an Ollama-native endpoint.

    The probe sends a minimal ``{"ok": true}`` request and records transport
    status, whether thinking/content were present, and whether the content
    was valid JSON. The ``curl_command`` is a sanitized equivalent suitable
    for copying to a terminal — it never contains API keys, resume content,
    or authorization headers.
    """

    provider: str
    endpoint_host: str
    endpoint_path: str
    model: str
    stream: bool
    think_sent: bool
    num_ctx: Optional[int]
    num_predict: int
    temperature: int
    http_status: Optional[int]
    reached_server: bool
    completed: bool
    done_reason: Optional[str]
    total_duration_ms: Optional[int]
    thinking_present: bool
    content_present: bool
    content_length: int
    content_json_valid: bool
    parsed_content: Optional[dict[str, Any]]
    prompt_eval_count: Optional[int]
    eval_count: Optional[int]
    prompt_eval_duration_ms: Optional[int]
    eval_duration_ms: Optional[int]
    conclusion: str
    curl_command: str
    error: Optional[str] = None
    error_kind: Optional[str] = None


def _probe_curl_command(
    endpoint_url: str,
    model: str,
    *,
    think_sent: bool,
    num_ctx: Optional[int],
    num_predict: int,
    temperature: int,
) -> str:
    """Build a sanitized curl command for the probe request.

    Never includes API keys, authorization headers, resume content, or
    full prompt text — only the minimal safe probe payload.
    """
    options: dict[str, Any] = {"num_predict": num_predict, "temperature": temperature}
    if num_ctx is not None:
        options["num_ctx"] = num_ctx
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": _PROBE_MESSAGE_CONTENT}],
        "stream": False,
        "options": options,
    }
    if think_sent:
        payload["think"] = False
    import shlex
    body = json.dumps(payload)
    return (
        f"curl {shlex.quote(endpoint_url)}\\\n"
        f"  -H 'Content-Type: application/json'\\\n"
        f"  -d '{body}'"
    )


def run_json_probe(config: Optional[LocalLLMConfig] = None) -> JsonProbeResult:
    """Run a minimal JSON API probe against the configured Ollama endpoint.

    Sends a tiny safe request (``Return only this JSON: {"ok": true}``) using
    the current config's reasoning_mode and options. Returns a structured
    result covering transport status, thinking/content detection, JSON
    validity, and a sanitized curl command (task 153).

    Only supported for the Ollama-native provider. Never includes resume
    content, API keys, or authorization headers in the curl command.
    """
    cfg = config if config is not None else get_config()

    base = cfg.base_url.rstrip("/")
    if base.endswith("/v1"):
        base = base[: -len("/v1")]
    endpoint_url = f"{base}/api/chat"
    from .local_llm_diagnostics import split_endpoint
    endpoint_host, endpoint_path = split_endpoint(endpoint_url)

    think_sent = cfg.reasoning_mode == REASONING_MODE_OFF
    num_ctx = cfg.num_ctx
    num_predict = _PROBE_NUM_PREDICT
    temperature = DEFAULT_JSON_TEMPERATURE

    curl_cmd = _probe_curl_command(
        endpoint_url,
        cfg.model,
        think_sent=think_sent,
        num_ctx=num_ctx,
        num_predict=num_predict,
        temperature=temperature,
    )

    options: dict[str, Any] = {"num_predict": num_predict, "temperature": temperature}
    if num_ctx is not None:
        options["num_ctx"] = num_ctx
    payload: dict[str, Any] = {
        "model": cfg.model,
        "messages": [{"role": "user", "content": _PROBE_MESSAGE_CONTENT}],
        "stream": False,
        "options": options,
    }
    if think_sent:
        payload["think"] = False

    headers: dict[str, str] = {}
    if cfg.api_key:
        headers["Authorization"] = f"Bearer {cfg.api_key}"

    http_status: Optional[int] = None
    reached_server = False
    completed = False
    done_reason: Optional[str] = None
    total_duration_ms: Optional[int] = None
    thinking_present = False
    content_present = False
    content_length = 0
    content_json_valid = False
    parsed_content: Optional[dict[str, Any]] = None
    prompt_eval_count: Optional[int] = None
    eval_count: Optional[int] = None
    prompt_eval_duration_ms: Optional[int] = None
    eval_duration_ms: Optional[int] = None
    error: Optional[str] = None
    error_kind: Optional[str] = None

    start = time.monotonic()
    try:
        body = _post_json(
            endpoint_url,
            payload,
            headers=headers,
            timeout=float(cfg.effective_timeout_seconds),
        )
        reached_server = True
        elapsed_ms = int((time.monotonic() - start) * 1000)
        http_status = 200

        if isinstance(body, dict):
            completed = True
            done_reason = body.get("done_reason")
            total_ns = _coerce_optional_int(body.get("total_duration"))
            total_duration_ms = round(total_ns / 1e6) if total_ns else elapsed_ms
            prompt_eval_count = _coerce_optional_int(body.get("prompt_eval_count"))
            eval_count = _coerce_optional_int(body.get("eval_count"))
            peval_ns = _coerce_optional_int(body.get("prompt_eval_duration"))
            prompt_eval_duration_ms = round(peval_ns / 1e6) if peval_ns else None
            eval_ns = _coerce_optional_int(body.get("eval_duration"))
            eval_duration_ms = round(eval_ns / 1e6) if eval_ns else None

            message = body.get("message")
            if isinstance(message, dict):
                thinking = message.get("thinking")
                content = message.get("content")
                if isinstance(thinking, str) and thinking.strip():
                    thinking_present = True
                if isinstance(content, str) and content.strip():
                    content_present = True
                    content_length = len(content.strip())
                    try:
                        data = json.loads(content.strip())
                        if isinstance(data, dict):
                            content_json_valid = True
                            parsed_content = data
                    except (json.JSONDecodeError, ValueError):
                        pass

    except urllib.error.HTTPError as exc:
        reached_server = True
        http_status = exc.code
        kind, msg = classify_endpoint_error(exc, base_url=endpoint_url)
        error = msg
        error_kind = kind
    except (urllib.error.URLError, TimeoutError) as exc:
        kind, msg = classify_endpoint_error(exc, base_url=endpoint_url)
        error = msg
        error_kind = kind
    except Exception as exc:  # noqa: BLE001
        error = f"probe failed: {exc}"
        error_kind = ENDPOINT_ERROR_UNEXPECTED

    if error:
        conclusion = f"Probe failed: {error}"
    elif thinking_present and not content_present:
        conclusion = (
            "The model spent the full output budget on thinking and produced no content. "
            "Use Reasoning mode: off, which sends top-level think:false, "
            "or increase num_predict for reasoning mode."
        )
    elif content_present and content_json_valid:
        conclusion = (
            "This model can return valid JSON over the Ollama HTTP API"
            + (" with top-level think:false." if think_sent else " (reasoning mode: allowed).")
        )
    elif content_present and not content_json_valid:
        conclusion = "Content was returned but was not valid JSON."
    else:
        conclusion = "No content was returned. Check the model and endpoint."

    return JsonProbeResult(
        provider=_local_provider_label(cfg),
        endpoint_host=endpoint_host,
        endpoint_path=endpoint_path,
        model=cfg.model,
        stream=False,
        think_sent=think_sent,
        num_ctx=num_ctx,
        num_predict=num_predict,
        temperature=temperature,
        http_status=http_status,
        reached_server=reached_server,
        completed=completed,
        done_reason=done_reason,
        total_duration_ms=total_duration_ms,
        thinking_present=thinking_present,
        content_present=content_present,
        content_length=content_length,
        content_json_valid=content_json_valid,
        parsed_content=parsed_content,
        prompt_eval_count=prompt_eval_count,
        eval_count=eval_count,
        prompt_eval_duration_ms=prompt_eval_duration_ms,
        eval_duration_ms=eval_duration_ms,
        conclusion=conclusion,
        curl_command=curl_cmd,
        error=error,
        error_kind=error_kind,
    )
