"""Backend: OpenAI-compatible chat API (OpenRouter, Ollama, vLLM, LM Studio, ...).

The tool loop runs here: ask the model -> execute tool calls -> return results -> repeat.
"""

import json
import os

from openai import AsyncOpenAI

from ..tools import TOOL_SPECS, to_json

OPENAI_TOOLS = [
    {"type": "function", "function": {"name": s["name"], "description": s["description"], "parameters": s["parameters"]}}
    for s in TOOL_SPECS
]


def _reasoning(message):
    # OpenRouter returns "reasoning", Ollama/vLLM sometimes "reasoning_content"
    extra = message.model_extra or {}
    return extra.get("reasoning") or extra.get("reasoning_content")


async def run(cfg, system_prompt, user_message, env, trace):
    api_key = os.environ.get(cfg["api_key_env"]) if cfg.get("api_key_env") else cfg.get("api_key", "none")
    if not api_key:
        raise RuntimeError(f"environment variable {cfg['api_key_env']} is not set")
    client = AsyncOpenAI(base_url=cfg["base_url"], api_key=api_key, timeout=cfg.get("timeout", 300))

    params = {k: cfg[k] for k in ("temperature", "top_p", "max_tokens") if k in cfg}
    messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_message}]
    cost = 0.0

    for _ in range(cfg.get("max_turns", 20)):
        resp = await client.chat.completions.create(
            model=cfg["model"], messages=messages, tools=OPENAI_TOOLS, extra_body=cfg.get("extra_body"), **params
        )
        trace.step += 1
        if resp.usage:
            trace.usage["input_tokens"] += resp.usage.prompt_tokens or 0
            trace.usage["output_tokens"] += resp.usage.completion_tokens or 0
            cost += (resp.usage.model_extra or {}).get("cost") or 0.0

        msg = resp.choices[0].message
        if reasoning := _reasoning(msg):
            trace.add("thinking", text=reasoning)
        if msg.content:
            trace.add("text", text=msg.content)

        messages.append(
            {
                "role": "assistant",
                "content": msg.content or "",
                **({"tool_calls": [tc.model_dump() for tc in msg.tool_calls]} if msg.tool_calls else {}),
            }
        )
        if not msg.tool_calls:
            break

        for tc in msg.tool_calls:
            raw = tc.function.arguments or "{}"
            try:
                args = json.loads(raw)
            except json.JSONDecodeError:
                # Broken JSON counts as an invalid tool call and is reported back to the model (message stays German: the model sees it)
                trace.add("tool_call", id=tc.id, name=tc.function.name, args=None, raw=raw)
                result, ok = {"error": f"Argumente sind kein gültiges JSON: {raw[:200]}"}, False
                env.actions.append({"tool": tc.function.name, "args": None, "raw": raw, "result": result, "ok": False})
            else:
                trace.add("tool_call", id=tc.id, name=tc.function.name, args=args)
                result, ok = env.call(tc.function.name, args)
            trace.add("tool_result", id=tc.id, ok=ok, result=to_json(result))
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": to_json(result)})
    else:
        trace.error = "max_turns reached"

    trace.cost_usd = cost or None
