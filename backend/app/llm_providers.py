"""LLM provider registry for the `auto` tailoring flow (ADR-009).

Each entry describes a CLI worker that can satisfy the run-directory
contract: read inputs from ``input/`` and write the required files in
``output/``. The backend dispatches based on the run's persisted
``llm_provider`` field; the registry encapsulates the per-provider CLI
shape (binary name, env-var override, non-interactive argv builder).

The Claude Code worker is launched isolated from the operator's global
Claude Code configuration unless ``JOBAPPLY_CLAUDE_ISOLATED`` turns that
off; see :func:`claude_isolation_args`.

Cross-provider invariants (ADR-002 worker boundary and ADR-004 evidence
constraints) are enforced at the contract layer, not here — this module
only knows how to launch each CLI in non-interactive mode.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable, Optional


# All initial providers deliver the prompt body on stdin: the worker pipes
# ``input/tailoring_prompt.md`` to the subprocess and closes the pipe. A
# future provider that needs a different delivery shape must declare it
# explicitly so the worker can dispatch on the value.
PROMPT_DELIVERY_STDIN = "stdin"

CLAUDE_CODE_PROVIDER_ID = "claude_code"
CODEX_PROVIDER_ID = "codex"
GEMINI_PROVIDER_ID = "gemini"

# Sentinel stamped into ``metadata.json`` for runs whose
# ``tailoring_method == word_handoff``. No backend CLI runs in that case,
# but the field is non-optional so the metadata stays self-describing.
WORD_HANDOFF_PROVIDER_ID = "claude_for_word"

DEFAULT_PROVIDER_ID = CLAUDE_CODE_PROVIDER_ID

CLAUDE_ISOLATED_ENV = "JOBAPPLY_CLAUDE_ISOLATED"
CLAUDE_MODEL_ENV = "JOBAPPLY_CLAUDE_MODEL"
CLAUDE_MCP_CONFIG_ENV = "JOBAPPLY_CLAUDE_MCP_CONFIG"

# Built-in tools an isolated Claude worker may call: reading inputs and
# writing the run's output files. Passed as one comma-joined token because
# ``--tools`` is variadic and would otherwise swallow the arguments after it.
CLAUDE_ISOLATED_TOOLS = ("Read", "Write", "Edit", "Glob", "Grep")

_FALSE_VALUES = frozenset({"0", "false", "no", "off"})


@dataclass(frozen=True)
class ClaudeIsolation:
    """Effective isolation settings for one Claude Code launch.

    ``model`` and ``mcp_config`` are ``None`` when unset, meaning the CLI
    default model and no MCP servers respectively.
    """

    enabled: bool
    model: Optional[str]
    mcp_config: Optional[str]


def claude_isolation_from_env() -> ClaudeIsolation:
    """Read the isolation settings from the environment.

    Isolation is on unless ``JOBAPPLY_CLAUDE_ISOLATED`` is one of
    ``0``/``false``/``no``/``off`` (case-insensitive). Blank model and MCP
    config values count as unset.
    """
    flag = os.environ.get(CLAUDE_ISOLATED_ENV, "").strip().lower()
    model = os.environ.get(CLAUDE_MODEL_ENV, "").strip()
    mcp_config = os.environ.get(CLAUDE_MCP_CONFIG_ENV, "").strip()
    return ClaudeIsolation(
        enabled=flag not in _FALSE_VALUES,
        model=model or None,
        mcp_config=mcp_config or None,
    )


def claude_isolation_args(isolation: ClaudeIsolation) -> list[str]:
    """Return the extra Claude Code flags for ``isolation``.

    Disabled isolation adds nothing. Enabled isolation loads no setting
    sources (user, project and local settings are all skipped, so the global
    permissions, hooks, plugins and MCP servers do not apply), accepts only
    MCP servers named by ``--mcp-config``, and limits the built-in tools to
    :data:`CLAUDE_ISOLATED_TOOLS`. ``--bare`` is not used: it reads only an
    API key, not the operator's Claude Code login.
    """
    if not isolation.enabled:
        return []
    args = [
        "--setting-sources",
        "",
        "--strict-mcp-config",
        "--tools",
        ",".join(CLAUDE_ISOLATED_TOOLS),
    ]
    if isolation.mcp_config:
        args += ["--mcp-config", isolation.mcp_config]
    if isolation.model:
        args += ["--model", isolation.model]
    return args


@dataclass(frozen=True)
class LLMProvider:
    """One CLI worker entry in the provider registry.

    ``build_argv`` produces the non-interactive command line given the
    resolved binary path and the permission-mode string. The prompt body
    itself is delivered via ``prompt_delivery`` (stdin in this iteration);
    it is not baked into the argv so large prompts don't hit ARG_MAX and
    don't leak into the process listing.
    """

    id: str
    display_name: str
    default_binary: str
    binary_env_var: str
    build_argv: Callable[[str, str], list[str]]
    prompt_delivery: str = PROMPT_DELIVERY_STDIN


def claude_code_argv(
    binary: str, permission_mode: str, isolation: ClaudeIsolation
) -> list[str]:
    """Claude Code's documented non-interactive form for ``isolation``.

    ``--print`` makes Claude read the prompt and exit instead of opening a
    REPL; ``--permission-mode`` controls how tool calls (Write/Edit) are
    auto-approved inside the run directory. The isolation flags come from
    :func:`claude_isolation_args`; with isolation off the argv is just the
    first four tokens.
    """
    return [
        binary,
        "--print",
        "--permission-mode",
        permission_mode,
        *claude_isolation_args(isolation),
    ]


def _claude_code_argv(binary: str, permission_mode: str) -> list[str]:
    """Registry entry point: Claude Code argv with isolation read from the env."""
    return claude_code_argv(binary, permission_mode, claude_isolation_from_env())


def _codex_argv(binary: str, permission_mode: str) -> list[str]:
    """Codex CLI's non-interactive form (``codex exec``).

    Codex's permission model is not directly equivalent to Claude's
    ``--permission-mode``; the worker still passes the value through the
    registry so per-provider shims can map it if/when needed.
    """
    return [binary, "exec"]


def _gemini_argv(binary: str, permission_mode: str) -> list[str]:
    """Gemini CLI's non-interactive form.

    ``--prompt-stdin`` is the documented switch for piping a prompt body
    via stdin and exiting without an interactive REPL.
    """
    return [binary, "--prompt-stdin"]


_PROVIDERS: dict[str, LLMProvider] = {
    CLAUDE_CODE_PROVIDER_ID: LLMProvider(
        id=CLAUDE_CODE_PROVIDER_ID,
        display_name="Claude Code",
        default_binary="claude",
        binary_env_var="JOBAPPLY_CLAUDE_BINARY",
        build_argv=_claude_code_argv,
    ),
    CODEX_PROVIDER_ID: LLMProvider(
        id=CODEX_PROVIDER_ID,
        display_name="Codex CLI",
        default_binary="codex",
        binary_env_var="JOBAPPLY_CODEX_BINARY",
        build_argv=_codex_argv,
    ),
    GEMINI_PROVIDER_ID: LLMProvider(
        id=GEMINI_PROVIDER_ID,
        display_name="Gemini CLI",
        default_binary="gemini",
        binary_env_var="JOBAPPLY_GEMINI_BINARY",
        build_argv=_gemini_argv,
    ),
}


def list_providers() -> list[LLMProvider]:
    """Return the registered providers in declaration order."""
    return list(_PROVIDERS.values())


def get_provider(provider_id: str) -> Optional[LLMProvider]:
    """Return the provider with the given id, or ``None``."""
    return _PROVIDERS.get(provider_id)


def is_known_provider(provider_id: str) -> bool:
    """True when ``provider_id`` corresponds to a registered provider.

    The word-handoff sentinel (``claude_for_word``) is intentionally
    excluded — it is a metadata-only label, not a runnable provider, and
    must never be selected through the run-creation API.
    """
    return provider_id in _PROVIDERS


def resolve_binary(provider: LLMProvider) -> str:
    """Return the binary path for ``provider``, honoring the env override."""
    return os.environ.get(provider.binary_env_var, provider.default_binary)


# The application-wide default provider lives in the ``app_settings``
# table; callers go through :func:`app.settings.get_default_llm_provider`
# (task 066). ``DEFAULT_PROVIDER_ID`` above is the fallback used by that
# helper on a fresh DB and by ``run_directory`` for metadata defaults.
