"""
gchat_bot.py — Google Chat Bot (EC2 + Service Account)

Google Chat  ──POST──▶  EC2:3000/gchat  ──▶  AI Agent  ──▶  Jenkins
                                ↓
                  Reply via Google Chat API (service account)
"""
from __future__ import annotations

import threading
from typing import Any, Dict

from google.oauth2 import service_account
from googleapiclient.discovery import build
from fastapi import FastAPI, Request

from agents.jenkins_agent import jenkins_agent
from config.settings import settings
from tools.state_manager import state_manager
from utils.logger import logger

app = FastAPI(title="Jenkins GChat Agent — EC2")


# ── Google Chat API client (service account) ─────────────────────────────────

SCOPES = ["https://www.googleapis.com/auth/chat.bot"]

def _get_chat_service():
    """Build Google Chat API client using service account credentials."""
    creds = service_account.Credentials.from_service_account_file(
        settings.gchat_service_account_file, scopes=SCOPES
    )
    return build("chat", "v1", credentials=creds)


# ── Response helpers ──────────────────────────────────────────────────────────

def _text(msg: str) -> Dict[str, Any]:
    """Plain text response — supports both legacy and Workspace Add-on format."""
    return {
        "hostAppDataAction": {
            "chatDataAction": {
                "createMessageAction": {
                    "message": {
                        "text": msg
                    }
                }
            }
        }
    }


def _text_legacy(msg: str) -> Dict[str, Any]:
    """Legacy format response (for curl testing)."""
    return {"text": msg}


def _send_async_reply(space_name: str, text: str, thread_name: str = None):
    """
    Send follow-up reply to Google Chat using the Chat API with service account.
    Replies in the SAME thread as the user's original message.
    """
    try:
        chat = _get_chat_service()
        body: Dict[str, Any] = {"text": text}
        kwargs: Dict[str, Any] = {"parent": space_name, "body": body}
        if thread_name:
            body["thread"] = {"name": thread_name}
            kwargs["messageReplyOption"] = "REPLY_MESSAGE_FALLBACK_TO_NEW_THREAD"
        chat.spaces().messages().create(**kwargs).execute()
        logger.info("Async reply sent", space=space_name, thread=thread_name)
    except Exception as exc:
        logger.error("Async reply failed", error=str(exc), thread=thread_name)


# ── Permission checks ─────────────────────────────────────────────────────────

def _is_allowed_space(space_name: str) -> bool:
    allowed = settings.get_allowed_spaces()
    if not allowed:
        return True
    space_id = space_name.split("/")[-1]
    return space_id in allowed or space_name in allowed


def _is_allowed_user(email: str) -> bool:
    allowed = settings.get_allowed_users()
    if not allowed:
        return True
    return email in allowed


# ── Command router ────────────────────────────────────────────────────────────

def _route(text: str, space_name: str, sender_email: str, sender_display: str) -> str:
    # Strip bot mention
    clean = text.strip()
    for prefix in [f"@{settings.gchat_bot_name}", "@JenkinsBot", "@jenkinsbot"]:
        clean = clean.replace(prefix, "").strip()

    parts = clean.split()
    if not parts:
        return _help_text()

    # Strip /jenkins or jenkins prefix
    if parts[0].lower() in ("/jenkins", "jenkins"):
        parts = parts[1:]

    if not parts:
        return _help_text()

    subcmd = parts[0].lower()

    # ── trigger ──────────────────────────────────────────────
    if subcmd == "trigger":
        if len(parts) < 2:
            return "Usage: `jenkins trigger <job_name> [key=value ...]`"
        job    = parts[1]
        params = {k: v for p in parts[2:] if "=" in p for k, v in [p.split("=", 1)]}
        prompt = f"Trigger Jenkins job '{job}'" + (f" with parameters {params}" if params else "")
        return jenkins_agent.run(prompt, space_name, sender_email)

    # ── stop ─────────────────────────────────────────────────
    elif subcmd == "stop":
        if not _is_allowed_user(sender_email):
            return f"🚫 {sender_display}, you are not authorised to stop builds."
        question = " ".join(parts)
        return jenkins_agent.run(question, space_name, sender_email)

    # ── status ───────────────────────────────────────────────
    elif subcmd == "status":
        question = " ".join(parts)
        return jenkins_agent.run(question, space_name, sender_email)

    # ── list ─────────────────────────────────────────────────
    elif subcmd == "list":
        return jenkins_agent.run("List all Jenkins jobs available.", space_name, sender_email)

    # ── why ──────────────────────────────────────────────────
    elif subcmd == "why":
        question = " ".join(parts)
        return jenkins_agent.run(question, space_name, sender_email)

    # ── fix ──────────────────────────────────────────────────
    elif subcmd == "fix":
        if len(parts) < 2:
            return "Usage: `jenkins fix <job_name>`"
        if not _is_allowed_user(sender_email):
            return f"🚫 {sender_display}, you are not authorised to apply fixes."
        prompt = (
            f"Fetch failure logs for Jenkins job '{parts[1]}', diagnose, "
            "write corrected Jenkinsfile, and apply the fix. User confirmed."
        )
        return jenkins_agent.run(prompt, space_name, sender_email)

    # ── ask ──────────────────────────────────────────────────
    elif subcmd == "ask":
        question = " ".join(parts[1:])
        if not question:
            return "Usage: `jenkins ask <your question>`"
        return jenkins_agent.run(question, space_name, sender_email)

    # ── reset ────────────────────────────────────────────────
    elif subcmd == "reset":
        state_manager.clear_history(space_name)
        return "🔄 Conversation history cleared."

    # ── help ─────────────────────────────────────────────────
    elif subcmd in ("help", "?"):
        return _help_text()

    # ── free-form ────────────────────────────────────────────
    else:
        return jenkins_agent.run(clean, space_name, sender_email)


def _help_text() -> str:
    return (
        "👋 *JenkinsBot Commands:*\n\n"
        "• `trigger <job> [key=value]` — Trigger a job\n"
        "• `stop <job> <build_number>` — Stop a build\n"
        "• `status <job> [build_number]` — Check status\n"
        "• `list` — List all jobs\n"
        "• `why <job> [build_number]` — 🔍 AI failure analysis\n"
        "• `fix <job>` — 🔧 Auto-fix + re-trigger\n"
        "• `ask <question>` — Free-form question\n"
        "• `reset` — Clear conversation history\n\n"
        "💡 *Tip:* DM me directly — no @mention needed in DMs!"
    )


# ── Main webhook endpoint ─────────────────────────────────────────────────────

@app.post("/gchat")
async def gchat_webhook(request: Request):
    """
    Google Chat POSTs every event here.
    Must reply within 30s — slow tasks use background thread + Chat API async reply.
    """
    try:
        body = await request.json()
    except Exception:
        return _text("❌ Invalid request body")

    # ── Parse payload (supports both legacy and Workspace Add-on format) ────
    chat_data      = body.get("chat", {})
    msg_payload    = chat_data.get("messagePayload", {})
    is_addon       = bool(msg_payload)  # True = new Workspace Add-on format

    # Pick the right response helper based on payload format
    respond = _text if is_addon else _text_legacy

    # New Workspace Add-on format: data is under body.chat.*
    if is_addon:
        event_type     = "MESSAGE"
        space          = msg_payload.get("space", {})
        sender         = chat_data.get("user", {})
        message        = msg_payload.get("message", {})
    else:
        # Legacy format: data is at top level
        event_type     = body.get("type", "")
        space          = body.get("space", {})
        sender         = body.get("user", {})
        message        = body.get("message", {})

    space_name     = space.get("name", "")
    thread_name    = message.get("thread", {}).get("name")
    sender_email   = sender.get("email", "unknown")
    sender_display = sender.get("displayName", "User")

    logger.info("GChat event", type=event_type, space=space_name, user=sender_email, thread=thread_name)

    # ── Bot added ────────────────────────────────────────────
    if event_type == "ADDED_TO_SPACE":
        return respond(
            f"👋 Hello! I'm *JenkinsBot* — your Jenkins AI agent.\n"
            f"Type `jenkins help` to see what I can do!"
        )

    # ── Bot removed ──────────────────────────────────────────
    if event_type == "REMOVED_FROM_SPACE":
        logger.info("Bot removed", space=space_name)
        return {}

    # ── Message received ──────────────────────────────────────
    # NOTE: Google Chat ONLY sends messages to this endpoint when the user
    # @mentions the bot or the bot is in a DM. So every message here is
    # meant for the bot — no need to filter by mention.
    if event_type == "MESSAGE":
        text = message.get("argumentText") or message.get("text") or ""

        if not _is_allowed_space(space_name):
            return respond("🚫 This space is not authorised to use JenkinsBot.")

        # Activate/refresh thread for 5 minutes (for follow-up without @mention)
        if thread_name:
            state_manager.activate_thread(thread_name, space_name, ttl=300)

        if not text.strip():
            return respond(_help_text())

        # Check if this is a fast command (no AI agent needed)
        clean_text = text.strip()
        for prefix in [f"@{settings.gchat_bot_name}", "@JenkinsBot", "@jenkinsbot"]:
            clean_text = clean_text.replace(prefix, "").strip()
        parts = clean_text.split()
        if parts and parts[0].lower() in ("/jenkins", "jenkins"):
            parts = parts[1:]
        subcmd = parts[0].lower() if parts else ""
        is_fast = subcmd in ("help", "?", "reset")

        if is_fast:
            # Fast commands → reply synchronously
            try:
                reply = _route(text, space_name, sender_email, sender_display)
                return respond(reply)
            except Exception as exc:
                logger.exception("Route error", error=str(exc))
                return respond(f"❌ Error: `{exc}`")

        # All other commands go through AI agent → always async (can take >30s)
        # Send both "Working on it" AND final reply via async API so both land
        # in the correct thread (sync webhook response doesn't respect thread
        # in Workspace Add-on format).
        def _bg():
            try:
                _send_async_reply(space_name, "⏳ Working on it… I'll reply in a moment.", thread_name)
                logger.info("BG agent start", text=text[:80], space=space_name)
                result = _route(text, space_name, sender_email, sender_display)
                logger.info("BG agent done", result_len=len(result))
                _send_async_reply(space_name, result, thread_name)
            except Exception as exc:
                logger.exception("BG error", error=str(exc))
                _send_async_reply(space_name, f"❌ Error: `{exc}`", thread_name)

        threading.Thread(target=_bg, daemon=True).start()
        # Return empty response — all replies go via async API in the thread
        if is_addon:
            return {}
        else:
            return {}

    return {}


# ── Health check ──────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    from tools.jenkins_client import jenkins_client
    try:
        jenkins_client.list_jobs()
        jenkins_ok = True
    except Exception:
        jenkins_ok = False
    return {
        "status": "ok",
        "redis": state_manager.ping(),
        "jenkins": jenkins_ok,
    }
