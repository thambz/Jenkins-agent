"""
agents/jenkins_agent.py

Single autonomous agent powered by Groq (openai/gpt-oss-120b).
Uses Groq's OpenAI-compatible API with parallel tool-calling for the
Jenkins reasoning loop. No CrewAI — just a clean tool-use loop.
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from openai import OpenAI

from config.settings import settings
from tools.jenkins_client import jenkins_client
from tools.state_manager import state_manager
from utils.logger import logger

# ── Jenkins color → human-readable status ────────────────────────────────────

COLOR_MAP = {
    "blue": "SUCCESS",
    "blue_anime": "RUNNING",
    "red": "FAILURE",
    "red_anime": "RUNNING",
    "yellow": "UNSTABLE",
    "yellow_anime": "RUNNING",
    "aborted": "ABORTED",
    "aborted_anime": "RUNNING",
    "notbuilt": "NEVER_BUILT",
    "notbuilt_anime": "RUNNING",
    "disabled": "DISABLED",
}

# ── Groq client (OpenAI-compatible) ─────────────────────────────────────────

def _make_groq_client() -> OpenAI:
    return OpenAI(
        api_key=settings.groq_api_key,
        base_url="https://api.groq.com/openai/v1",
    )

# ── Tool definitions (OpenAI function-calling schema) ────────────────────────

TOOLS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "trigger_jenkins_job",
            "description": "Trigger a Jenkins pipeline/freestyle job, optionally with parameters.",
            "parameters": {
                "type": "object",
                "properties": {
                    "job_name": {"type": "string", "description": "Exact Jenkins job name"},
                    "parameters": {
                        "type": "object",
                        "description": "Optional key-value build parameters",
                        "additionalProperties": {"type": "string"},
                    },
                },
                "required": ["job_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "stop_jenkins_job",
            "description": "Stop a currently running Jenkins build.",
            "parameters": {
                "type": "object",
                "properties": {
                    "job_name": {"type": "string"},
                    "build_number": {"type": "integer", "description": "Build number to stop"},
                },
                "required": ["job_name", "build_number"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_build_status",
            "description": "Get the current status of a Jenkins build. Returns: RUNNING, SUCCESS, FAILURE, ABORTED, UNSTABLE, or UNKNOWN.",
            "parameters": {
                "type": "object",
                "properties": {
                    "job_name": {"type": "string"},
                    "build_number": {"type": "integer", "description": "Use -1 for the latest build"},
                },
                "required": ["job_name", "build_number"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_build_logs",
            "description": (
                "Fetch the full console log of a Jenkins build. "
                "Always call this before explaining an error or suggesting a fix."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "job_name": {"type": "string"},
                    "build_number": {"type": "integer", "description": "Use -1 for the latest build"},
                },
                "required": ["job_name", "build_number"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_jenkins_jobs",
            "description": (
                "List all Jenkins jobs with their current status. "
                "Returns job name, status (SUCCESS/FAILURE/RUNNING/ABORTED/UNSTABLE/etc), "
                "and whether each job is currently running."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_jenkinsfile",
            "description": (
                "Fetch the current inline Jenkinsfile (scripted or declarative) of a job. "
                "Returns {source: 'inline'|'scm'|'unknown', content: str}. "
                "Call this BEFORE apply_fix_to_jenkinsfile so you know the current script "
                "and can produce a corrected version that preserves existing stages."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "job_name": {"type": "string"},
                },
                "required": ["job_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "apply_fix_to_jenkinsfile",
            "description": (
                "Apply an automated fix by replacing the job's inline Jenkinsfile (Groovy DSL). "
                "Only call this when the user has explicitly confirmed they want the fix applied. "
                "The job is re-triggered automatically after patching."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "job_name": {"type": "string"},
                    "new_jenkinsfile_content": {
                        "type": "string",
                        "description": "Complete replacement Jenkinsfile content (Groovy DSL)",
                    },
                    "reason": {
                        "type": "string",
                        "description": "One-sentence explanation of what is being fixed and why",
                    },
                },
                "required": ["job_name", "new_jenkinsfile_content", "reason"],
            },
        },
    },
]

# ── Tool executor ─────────────────────────────────────────────────────────────

def _execute_tool(name: str, arguments: str, channel: str) -> str:
    """Parse JSON arguments, dispatch the tool, return a string result."""
    try:
        inputs: Dict[str, Any] = json.loads(arguments)
    except json.JSONDecodeError as exc:
        return json.dumps({"error": f"Invalid tool arguments JSON: {exc}"})

    try:
        if name == "trigger_jenkins_job":
            job = inputs["job_name"]
            params = inputs.get("parameters") or None
            queue_id = jenkins_client.trigger_job(job, parameters=params)
            try:
                item = jenkins_client.get_queue_item(queue_id)
                build_number = item["executable"]["number"]
            except Exception:
                time.sleep(3)
                build_number = jenkins_client.get_last_build_number(job)
            jenkins_url = f"{settings.jenkins_base_url}/job/{job}/{build_number}"
            if build_number:
                state_manager.save_job(channel, job, build_number, triggered_by="gchat-agent")
            return json.dumps({
                "status": "triggered",
                "job": job,
                "build_number": build_number,
                "url": jenkins_url,
            })

        elif name == "stop_jenkins_job":
            job, build_num = inputs["job_name"], inputs["build_number"]
            ok = jenkins_client.stop_build(job, build_num)
            return json.dumps({"stopped": ok, "job": job, "build_number": build_num})

        elif name == "get_build_status":
            job, build_num = inputs["job_name"], inputs["build_number"]
            if build_num == -1:
                build_num = jenkins_client.get_last_build_number(job)
            status = jenkins_client.get_build_status(job, build_num)
            return json.dumps({"job": job, "build_number": build_num, "status": status})

        elif name == "get_build_logs":
            job, build_num = inputs["job_name"], inputs["build_number"]
            if build_num == -1:
                build_num = jenkins_client.get_last_build_number(job)
            return jenkins_client.get_build_log(job, build_num)

        elif name == "list_jenkins_jobs":
            jobs = jenkins_client.list_jobs()
            result = []
            for j in jobs:
                color = j.get("color", "notbuilt")
                status = COLOR_MAP.get(color, "UNKNOWN")
                is_running = color.endswith("_anime")
                result.append({
                    "name": j["name"],
                    "status": status,
                    "running": is_running,
                })
            running_count = sum(1 for j in result if j["running"])
            return json.dumps({
                "total_jobs": len(result),
                "running_count": running_count,
                "jobs": result,
            })

        elif name == "get_jenkinsfile":
            job = inputs["job_name"]
            info = jenkins_client.get_jenkinsfile(job)
            return json.dumps({
                "job": job,
                "source": info["source"],
                "content": info["content"],
            })

        elif name == "apply_fix_to_jenkinsfile":
            job = inputs["job_name"]
            new_script = inputs["new_jenkinsfile_content"]
            reason = inputs.get("reason", "Agent-applied fix")
            ok = jenkins_client.apply_jenkinsfile_patch(job, new_script)
            if ok:
                queue_id = jenkins_client.trigger_job(job)
                try:
                    item = jenkins_client.get_queue_item(queue_id)
                    build_number = item["executable"]["number"]
                except Exception:
                    time.sleep(3)
                    build_number = jenkins_client.get_last_build_number(job)
                if build_number:
                    state_manager.save_job(channel, job, build_number, triggered_by="auto-fix")
                return json.dumps({
                    "fixed": True, "reason": reason,
                    "re_triggered": True, "build_number": build_number,
                })
            return json.dumps({"fixed": False, "error": "Patch failed — no <script> block found"})

        else:
            return json.dumps({"error": f"Unknown tool: {name}"})

    except Exception as exc:
        logger.exception("Tool execution error", tool=name, error=str(exc))
        return json.dumps({"error": str(exc)})


# ── System prompt ─────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are JenkinsBot, an expert DevOps AI agent in Google Chat.
You manage Jenkins CI/CD pipelines through tool calls.

UNDERSTANDING USER QUESTIONS (CRITICAL):
Users ask questions in natural language. You MUST parse them correctly:
- "why build 2517 got unstable in taas-playwright-runner" → job_name="taas-playwright-runner", build_number=2517. Call get_build_logs with these values.
- "build 45 failed in my-job" → job_name="my-job", build_number=45
- "why did taas-frontend build 10 fail" → job_name="taas-frontend", build_number=10
- "what happened in build 100 of automation-service" → job_name="automation-service", build_number=100
- "check status of taas-recorder" → job_name="taas-recorder", build_number=-1 (latest)
- "trigger my-pipeline" → job_name="my-pipeline"
The word "build" followed by a number is ALWAYS a build number, NOT a job name. Extract the job name from the rest of the sentence.

HOW TO HANDLE QUESTIONS:
- *Trigger/stop/status* → Use the right tool, report result in 2-3 lines.
- *List jobs* → Call list_jenkins_jobs, show each job with status.
- *"Why did it fail/unstable?"* → Call get_build_logs with the correct job_name and build_number, find the error, quote it, explain root cause, suggest 2-3 fixes.
- *"Which stage?"* → Call get_build_logs, find the failed stage name, report it.
- *"What happened in build X?"* → Call get_build_status + get_build_logs, summarize.
- *"How many builds?"* → Call get_build_status with -1 to get latest build number.
- *"Is it running?"* → Call get_build_status, check if RUNNING.
- *"Show me the logs"* → Call get_build_logs, show last key lines (not full log).
- *"Compare builds"* → Call get_build_status for each build, compare.
- *"What does this job do?"* → Call get_build_logs for latest build, infer from the pipeline steps.
- *"Fix it"* → 1) get_build_logs to find error, 2) get_jenkinsfile to read current script, 3) generate corrected Jenkinsfile preserving all existing stages, 4) apply_fix_to_jenkinsfile. Works for BOTH scripted and declarative pipelines. If source is 'scm', tell user the Jenkinsfile is in Git and cannot be patched.
- *Any other Jenkins question* → Use available tools to get real data, then answer.

RESPONSE FORMAT:
- Keep responses SHORT. Max 10-15 lines.
- Use *bold* and • bullet points for Google Chat.
- NO tables, NO long code blocks, NO essays.
- For failures: quote the key error (1-2 lines), root cause (1 sentence), 2-3 one-line fixes.

STRICT RULES:
- ALWAYS call tools to get real data. NEVER answer from memory or guess.
- ONLY report data from tool output. NEVER invent build numbers, URLs, or statuses.
- If a tool returns an error, say it failed honestly.
- If unsure about job name, call list_jenkins_jobs first.
- If user asks about a job without build number, use -1 (latest).
- NEVER treat "build" as a job name. "build X" means build number X.
"""


# ── Agent class ───────────────────────────────────────────────────────────────

class JenkinsAgent:
    """
    Autonomous Jenkins management agent powered by Groq.

    Reasoning loop:
    1. Receive user message from Google Chat
    2. Prepend conversation history for context
    3. Call Groq with OpenAI-compatible tool definitions
    4. Execute all tool calls the model requests (supports parallel calls)
    5. Feed tool results back and repeat until finish_reason == 'stop'
    6. Return the final text response
    """

    def __init__(self):
        self._client = _make_groq_client()
        self._model = settings.groq_model

    def run(self, user_message: str, channel: str, user_id: str) -> str:
        """Main reasoning loop — returns the agent's final reply string."""
        logger.info(
            "Agent invoked",
            channel=channel,
            user=user_id,
            model=self._model,
            message=user_message[:80],
        )

        history = state_manager.get_history(channel)
        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            *history,
            {"role": "user", "content": user_message},
        ]

        # Agentic tool-use loop — capped at 10 iterations
        for iteration in range(10):
            logger.debug("Calling Groq", iteration=iteration)

            response = self._client.chat.completions.create(
                model=self._model,
                messages=messages,
                tools=TOOLS,
                tool_choice="auto",
                max_tokens=2048,
                temperature=0.0,
            )

            choice = response.choices[0]
            finish_reason = choice.finish_reason
            msg = choice.message

            logger.debug(
                "Groq response",
                finish_reason=finish_reason,
                iteration=iteration,
                tool_calls=len(msg.tool_calls) if msg.tool_calls else 0,
            )

            # Final answer — no more tool calls
            if finish_reason == "stop" or not msg.tool_calls:
                final_text = msg.content or "(no response)"
                state_manager.append_message(channel, "user", user_message)
                state_manager.append_message(channel, "assistant", final_text)
                return final_text

            # Append assistant turn with tool_calls
            messages.append({
                "role": "assistant",
                "content": msg.content,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in msg.tool_calls
                ],
            })

            # Execute all tool calls and append results
            for tc in msg.tool_calls:
                logger.info(
                    "Executing tool",
                    tool=tc.function.name,
                    call_id=tc.id,
                    args_preview=tc.function.arguments[:200],
                )
                result = _execute_tool(tc.function.name, tc.function.arguments, channel)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                })

        return "⚠️ Agent loop limit reached. Please try a more specific request."


jenkins_agent = JenkinsAgent()
