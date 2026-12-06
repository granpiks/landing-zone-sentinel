"""The agent loop: plain Messages API with client-executed tools.

No Agent SDK and no tool runner: the loop is twenty lines that an infra
reviewer can read end to end."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from .prompts import SYSTEM_PROMPT
from .tools import ALL_TOOLS, Toolbox

log = logging.getLogger(__name__)

FOUNDRY_TOKEN_SCOPE = "https://ai.azure.com/.default"
MAX_TOKENS = 16_000


@dataclass
class AgentResult:
    stop_reason: str
    turns: int
    final_text: str
    usage: dict = field(default_factory=dict)


def build_client(base_url: str, credential, max_retries: int = 6):
    """AnthropicFoundry client authenticated with Entra ID (no API key).

    The SDK retries rate limits (429) and server errors itself, with backoff.
    The pay-as-you-go quota is small (see variables.tf), so allow more retries
    than the SDK default of 2 before the run fails."""
    from anthropic import AnthropicFoundry
    from azure.identity import get_bearer_token_provider

    return AnthropicFoundry(
        azure_ad_token_provider=get_bearer_token_provider(credential, FOUNDRY_TOKEN_SCOPE),
        base_url=base_url,
        max_retries=max_retries,
    )


def _block_type(block) -> str:
    return block.get("type") if isinstance(block, dict) else getattr(block, "type", "")


def _attr(block, name: str):
    return block.get(name) if isinstance(block, dict) else getattr(block, name)


def run_agent(
    client,
    model: str,
    effort: str,
    toolbox: Toolbox,
    user_message: str,
    max_turns: int = 20,
) -> AgentResult:
    messages: list[dict] = [{"role": "user", "content": user_message}]
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}

    for turn in range(1, max_turns + 1):
        response = client.messages.create(
            model=model,
            max_tokens=MAX_TOKENS,
            system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
            tools=ALL_TOOLS,
            messages=messages,
            thinking={"type": "adaptive"},
            output_config={"effort": effort},
        )
        for key in usage:
            usage[key] += getattr(response.usage, key, 0) or 0

        # Keep the full content (thinking and tool_use blocks included).
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            text = "\n".join(
                _attr(block, "text") for block in response.content if _block_type(block) == "text"
            ).strip()
            if response.stop_reason == "refusal":
                log.error("Claude declined the request: %s", getattr(response, "stop_details", None))
            elif response.stop_reason == "max_tokens":
                log.error("Response hit max_tokens on turn %d", turn)
            return AgentResult(response.stop_reason, turn, text, usage)

        # Run every tool call of this turn, then send all results together.
        results = []
        for block in response.content:
            if _block_type(block) != "tool_use":
                continue
            name, tool_input = _attr(block, "name"), _attr(block, "input") or {}
            outcome = toolbox.execute(name, tool_input)
            log.info("turn=%d tool=%s error=%s", turn, name, outcome.is_error)
            result = {"type": "tool_result", "tool_use_id": _attr(block, "id"), "content": outcome.content}
            if outcome.is_error:
                result["is_error"] = True
            results.append(result)
        messages.append({"role": "user", "content": results})

    log.error("Agent stopped after %d turns without finishing", max_turns)
    return AgentResult("max_turns", max_turns, "", usage)
