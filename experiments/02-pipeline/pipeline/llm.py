"""One LLM call with structured output (JSON schema), for Claude (subscription) and OpenAI-compatible APIs."""

import json
import os
import tempfile
import time
from pathlib import Path

# Otherwise Claude Code loads auto memory, CLAUDE.md and an environment block into the context of the model under test.
# A note with the account's email address cannot be switched off.
ISOLATED_CWD = Path(tempfile.gettempdir()) / "evalkit-isolated"
ISOLATION_ENV = {
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    "CLAUDE_CODE_OVERRIDE_DATE": "2026-10-26",
}


async def _claude(cfg, system, prompt, schema):
    from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

    ISOLATED_CWD.mkdir(exist_ok=True)
    options = ClaudeAgentOptions(
        model=cfg["model"],
        system_prompt=system,
        tools=[],
        setting_sources=[],
        skills=[],
        strict_mcp_config=True,
        permission_mode="dontAsk",
        max_turns=3,
        effort=cfg.get("effort"),
        output_format={"type": "json_schema", "schema": schema},
        cwd=ISOLATED_CWD,
        env=ISOLATION_ENV,
    )
    result = None
    async for msg in query(prompt=prompt, options=options):
        if isinstance(msg, ResultMessage):
            result = msg
    if result is None or result.is_error or result.structured_output is None:
        raise RuntimeError(f"no structured output: {result and (result.errors or result.result)}")
    u = result.usage or {}
    tokens_in = u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
    return result.structured_output, {"input_tokens": tokens_in, "output_tokens": u.get("output_tokens", 0)}, result.total_cost_usd


async def _openai(cfg, system, prompt, schema):
    from openai import AsyncOpenAI

    api_key = os.environ.get(cfg["api_key_env"]) if cfg.get("api_key_env") else cfg.get("api_key", "none")
    if not api_key:
        raise RuntimeError(f"environment variable {cfg['api_key_env']} is not set")
    client = AsyncOpenAI(base_url=cfg["base_url"], api_key=api_key, timeout=cfg.get("timeout", 300))
    params = {k: cfg[k] for k in ("temperature", "top_p", "max_tokens") if k in cfg}
    resp = await client.chat.completions.create(
        model=cfg["model"],
        messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        response_format={"type": "json_schema", "json_schema": {"name": "ausgabe", "schema": schema, "strict": True}},
        extra_body=cfg.get("extra_body"),
        **params,
    )
    data = json.loads(resp.choices[0].message.content)
    usage = {"input_tokens": resp.usage.prompt_tokens or 0, "output_tokens": resp.usage.completion_tokens or 0} if resp.usage else {}
    cost = (resp.usage.model_extra or {}).get("cost") if resp.usage else None
    return data, usage, cost


async def complete_json(cfg, system, prompt, schema):
    """Returns {"data", "usage", "cost_usd", "duration_s"}."""
    start = time.monotonic()
    fn = {"claude_sdk": _claude, "openai_compat": _openai}[cfg["backend"]]
    data, usage, cost = await fn(cfg, system, prompt, schema)
    return {"data": data, "usage": usage, "cost_usd": cost, "duration_s": round(time.monotonic() - start, 2)}
