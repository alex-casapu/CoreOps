"""
Subagent Delegation — subordinate agent with READ_ONLY tool access.

ADR-019: SubagentRunner uses a max-5-iteration ReAct loop. The LLM outputs
tool calls as JSON blocks (```json {"tool": "...", "params": {...}}```).
Only READ_ONLY tools are permitted; WRITE_* tools raise SubagentToolError.
spawn_subagent cannot be called recursively (depth guard via is_subagent flag).
"""

from __future__ import annotations

import json
import re
from typing import Any

import structlog

from caro.action_gate.models import RiskLevel
from caro.orchestrator.injection_guard import sanitize_tool_result

logger = structlog.get_logger(__name__)

_TOOL_CALL_RE = re.compile(r"```json\s*(\{.*?\})\s*```", re.DOTALL)

_MAX_ITERATIONS = 5

_SUBAGENT_SYSTEM_PROMPT = """\
You are a subordinate analysis agent. Your role is to gather and analyse data, then report findings.

Constraints:
- You can ONLY read data. You CANNOT send emails, create events, or modify anything.
- To call a tool, output a JSON block in this exact format:
  ```json
  {"tool": "<tool_name>", "params": {"key": "value"}}
  ```
- Output only ONE tool call per turn. When you have enough data, write your final analysis \
without a tool call block.
- Maximum 5 tool calls. If you reach the limit, summarise what you have found so far.
- Be concise. Return actionable insights, not raw data dumps.
"""


class SubagentToolError(Exception):
    """Raised when the subagent attempts a non-READ_ONLY tool."""


class SubagentRunner:
    """
    Subordinate ReAct agent restricted to READ_ONLY tools.

    The parent orchestrator spawns this when a complex multi-step
    analysis is required. Results are injected into tool_results
    and used by generate_response like any other tool output.
    """

    def __init__(
        self,
        *,
        runner: Any,
        privacy_router: Any,
        db: Any,
        user_id: Any,
        tenant_id: Any,
    ) -> None:
        self._runner = runner
        self._pr = privacy_router
        self._db = db
        self._user_id = user_id
        self._tenant_id = tenant_id

    async def run(
        self,
        task: str,
        parent_memory_context: str | None = None,
    ) -> str:
        """
        Execute the sub-task. Returns analysis text suitable for injecting
        into the parent's generate_response context.
        """
        from caro.privacy_router.client import ModelTier
        from caro.tool_runner.runner import UserContext

        user_ctx = UserContext(user_id=self._user_id, tenant_id=self._tenant_id)

        system_content = _SUBAGENT_SYSTEM_PROMPT
        if parent_memory_context:
            system_content += f"\n\nContext about the user:\n{parent_memory_context}"

        messages: list[dict[str, str]] = [
            {"role": "system", "content": system_content},
            {"role": "user", "content": task},
        ]

        last_response = ""
        for iteration in range(_MAX_ITERATIONS):
            tokens: list[str] = []
            async for token in self._pr.chat(
                messages=messages,
                tier=ModelTier.PREMIUM,
                tenant_id=self._tenant_id,
            ):
                tokens.append(token)

            response = "".join(tokens).strip()
            last_response = response

            match = _TOOL_CALL_RE.search(response)
            if match is None:
                # No tool call — final answer
                logger.debug("subagent.finished", iterations=iteration + 1)
                return response

            # Parse and execute tool call
            try:
                call = json.loads(match.group(1))
                tool_name = str(call.get("tool", ""))
                params = call.get("params", {})
            except (json.JSONDecodeError, KeyError):
                logger.warning("subagent.malformed_tool_call", raw=match.group(1)[:200])
                return response  # give up on bad JSON

            if not tool_name:
                return response

            # Enforce READ_ONLY gate
            registered = {t: self._runner._tools.get(t) for t in self._runner.registered_tools()}
            tool_obj = registered.get(tool_name)
            if tool_obj is not None and tool_obj.risk_level != RiskLevel.READ_ONLY:
                logger.warning("subagent.write_tool_blocked", tool=tool_name)
                tool_result_text = (
                    f"[BLOCKED] Tool '{tool_name}' requires write permissions. "
                    "Subagents cannot execute write operations."
                )
            else:
                try:
                    raw = await self._runner.execute(
                        tool_name,
                        params=params if isinstance(params, dict) else {},
                        user_context=user_ctx,
                        db=self._db,
                    )
                    tool_result_text = json.dumps(raw) if not isinstance(raw, str) else raw
                    tool_result_text = sanitize_tool_result(tool_result_text, tool_name=tool_name)
                except Exception as e:
                    tool_result_text = f"[ERROR] {e}"
                    logger.warning("subagent.tool_error", tool=tool_name, error=str(e))

            # Append to conversation and loop
            messages.append({"role": "assistant", "content": response})
            messages.append({"role": "user", "content": f"Tool result:\n{tool_result_text}"})

        logger.warning("subagent.max_iterations_reached", task=task[:100])
        return last_response
