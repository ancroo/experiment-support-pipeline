"""Backend: Claude via the Claude Agent SDK (uses the Claude Code login, i.e. the subscription)."""

import tempfile
from pathlib import Path

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ResultMessage,
    SdkMcpTool,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
    create_sdk_mcp_server,
    query,
)

from ..tools import TOOL_SPECS, to_json

SERVER = "support"
PREFIX = f"mcp__{SERVER}__"

# Otherwise Claude Code loads auto memory and the working directory's CLAUDE.md into the context of the model under test.
# Empty dedicated working directory + both switches off = same starting point as the other backends.
ISOLATED_CWD = Path(tempfile.gettempdir()) / "evalkit-isolated"
# Date = fictitious "today" from the handbook. A note with the account's email address cannot be switched off.
ISOLATION_ENV = {
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    "CLAUDE_CODE_OVERRIDE_DATE": "2026-10-26",
}


def _isolation():
    ISOLATED_CWD.mkdir(exist_ok=True)
    return {"cwd": ISOLATED_CWD, "env": ISOLATION_ENV}


def _make_tool(spec, env):
    async def handler(args):
        result, ok = env.call(spec["name"], args)
        return {"content": [{"type": "text", "text": to_json(result)}], "is_error": not ok}

    return SdkMcpTool(name=spec["name"], description=spec["description"], input_schema=spec["parameters"], handler=handler)


def _result_text(content):
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
    return content or ""


async def run(cfg, system_prompt, user_message, env, trace):
    server = create_sdk_mcp_server(name=SERVER, tools=[_make_tool(s, env) for s in TOOL_SPECS])
    options = ClaudeAgentOptions(
        model=cfg["model"],
        system_prompt=system_prompt,
        # Isolated from Claude Code: no built-in tools, no settings/CLAUDE.md, no skills, no other MCP servers
        tools=[],
        setting_sources=[],
        skills=[],
        mcp_servers={SERVER: server},
        strict_mcp_config=True,
        allowed_tools=[PREFIX + s["name"] for s in TOOL_SPECS],
        permission_mode="dontAsk",
        **_isolation(),
        max_turns=cfg.get("max_turns", 20),
        thinking={"type": "adaptive", "display": "summarized"},
        effort=cfg.get("effort"),
    )

    seen_messages = set()
    async for msg in query(prompt=user_message, options=options):
        if isinstance(msg, AssistantMessage):
            # The SDK may deliver one model response in several parts with the same message_id
            if msg.message_id not in seen_messages:
                seen_messages.add(msg.message_id)
                trace.step += 1
            for block in msg.content:
                if isinstance(block, ThinkingBlock):
                    trace.add("thinking", text=block.thinking)
                elif isinstance(block, TextBlock):
                    trace.add("text", text=block.text)
                elif isinstance(block, ToolUseBlock):
                    trace.add("tool_call", id=block.id, name=block.name.removeprefix(PREFIX), args=block.input)
        elif isinstance(msg, UserMessage) and isinstance(msg.content, list):
            for block in msg.content:
                if isinstance(block, ToolResultBlock):
                    trace.add("tool_result", id=block.tool_use_id, ok=not block.is_error, result=_result_text(block.content))
        elif isinstance(msg, ResultMessage):
            u = msg.usage or {}
            trace.usage = {
                "input_tokens": u.get("input_tokens", 0),
                "output_tokens": u.get("output_tokens", 0),
                "cache_read_tokens": u.get("cache_read_input_tokens", 0),
                "cache_write_tokens": u.get("cache_creation_input_tokens", 0),
            }
            trace.cost_usd = msg.total_cost_usd
            if msg.is_error:
                trace.error = f"{msg.subtype}: {msg.errors or msg.result}"


async def complete_json(cfg, system_prompt, prompt, schema):
    """Single call without tools, with structured output (for the judge). Returns (dict, cost)."""
    options = ClaudeAgentOptions(
        model=cfg["model"],
        system_prompt=system_prompt,
        tools=[],
        setting_sources=[],
        skills=[],
        strict_mcp_config=True,
        permission_mode="dontAsk",
        **_isolation(),
        max_turns=3,
        effort=cfg.get("effort"),
        output_format={"type": "json_schema", "schema": schema},
    )
    result = None
    async for msg in query(prompt=prompt, options=options):
        if isinstance(msg, ResultMessage):
            result = msg
    if result is None or result.is_error or result.structured_output is None:
        raise RuntimeError(f"no structured output: {result and (result.errors or result.result)}")
    return result.structured_output, result.total_cost_usd
