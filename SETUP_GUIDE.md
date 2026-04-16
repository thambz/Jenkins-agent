# Jenkins GChat Agent

An AI-powered Jenkins CI/CD assistant that lives inside Google Chat. Ask questions in plain English — trigger builds, diagnose failures, auto-fix broken pipelines, and monitor job status without ever leaving your chat window.

---

## Why This Exists

Managing Jenkins in production means constantly switching between Jenkins UI, terminal, and your team's chat. When a pipeline breaks at 2 AM, someone has to open Jenkins, find the failed build, scroll through logs, understand the error, and fix it.

This bot eliminates that context-switching:

- **Ask in chat, get answers instantly** — "why did build 2517 fail in taas-playwright-runner?" returns the root cause and suggested fixes in seconds
- **No Jenkins UI needed** — trigger, stop, and monitor builds directly from Google Chat
- **AI-powered failure analysis** — the agent reads build logs, identifies the exact error, and explains the root cause with actionable fixes
- **Auto-fix broken pipelines** — for inline Jenkinsfiles (both scripted and declarative), the agent can patch the pipeline and re-trigger the build automatically
- **Team visibility** — everyone in the chat space sees build status updates and failure analysis, not just the person who triggered the build

---

## How It Helps Production Workloads

| Scenario | Without Bot | With Bot |
|---|---|---|
| Build fails at night | Open Jenkins UI, find build, read 500 lines of logs, figure out error | Type "why did it fail?" and get root cause + fix in 10 seconds |
| Trigger a deploy | Open Jenkins, find job, click Build, wait, check result | Type "trigger deploy-service" and done |
| Pipeline syntax error | Edit Jenkinsfile, commit, push, wait for build, repeat | Type "fix deploy-service" and bot patches and re-triggers |
| "Is the build still running?" | Open Jenkins UI and check | Type "status my-job" and get instant answer |
| New team member needs to run a job | Train them on Jenkins UI, credentials, parameters | They type "trigger my-job ENV=staging" in chat |

### Key Benefits for Production

- **Faster incident response** — failure analysis in seconds, not minutes
- **Reduced MTTR** — auto-fix patches the Jenkinsfile and re-triggers immediately
- **Audit trail** — every trigger, stop, and fix is logged in Google Chat with who did what
- **Access control** — restrict who can trigger/stop/fix via `GCHAT_ALLOWED_USERS`
- **Conversation memory** — bot remembers context within a thread (Redis-backed, 1 hour TTL)
- **No Jenkins credentials shared** — team members interact through chat, bot holds the Jenkins token

---

## Architecture

```
Google Chat User
       |
       |  @JenkinsBot why did build 45 fail?
       v
Google Chat Platform
       |
       |  HTTP POST (webhook)
       v
+----------------------------------+
|  EC2 Instance (port 3000)        |
|                                  |
|  FastAPI Webhook Server          |
|       |                          |
|       v                          |
|  AI Agent (Groq LLM)            |
|  +---------------------------+   |
|  | Tool-calling loop:        |   |
|  | 1. Parse user question    |   |
|  | 2. Call Jenkins tools     |   |
|  | 3. Analyze results        |   |
|  | 4. Reply in chat          |   |
|  +---------------------------+   |
|       |                          |
|       v                          |
|  Jenkins REST Client (httpx)     |
|       |                          |
|  Redis (conversation state)      |
+----------------------------------+
       |
       v
Jenkins Server (your CI/CD)
```

### Components

| Component | Purpose |
|---|---|
| `gchat_bot.py` | FastAPI webhook — receives Google Chat events, routes to agent |
| `agents/jenkins_agent.py` | AI agent with tool-calling loop (Groq LLM + OpenAI SDK) |
| `tools/jenkins_client.py` | Jenkins REST API client (trigger, stop, logs, config, patch) |
| `tools/state_manager.py` | Redis state (history, jobs, threads) |
| `config/settings.py` | Environment-based configuration (Pydantic) |

### Tech Stack

- **LLM**: Groq (`openai/gpt-oss-120b`) via OpenAI-compatible API — fast inference, free tier available
- **Framework**: FastAPI + Uvicorn
- **Jenkins**: REST API via httpx + api4jenkins
- **State**: Redis 7 (conversation history, job tracking, thread tracking)
- **Deployment**: Docker Compose on EC2

---

## What the Bot Can Do

| Command | What It Does |
|---|---|
| `trigger <job> [KEY=VALUE ...]` | Trigger a Jenkins job with optional parameters |
| `stop <job> <build_number>` | Stop a running build |
| `status <job> [build_number]` | Check build status |
| `list` | List all Jenkins jobs with current status |
| `why <job> [build_number]` | AI failure analysis — root cause + fixes |
| `fix <job>` | Auto-fix Jenkinsfile + re-trigger build |
| `ask <any question>` | Free-form Jenkins question |
| `reset` | Clear conversation history |

You can also ask natural language questions without commands:
- "why did build 2517 get unstable in taas-playwright-runner?"
- "what happened in the last build of my-service?"
- "is taas-frontend running?"
- "show me the logs for build 10 of automation-service"

---

## Setup

### Prerequisites

- An EC2 instance (or any server with a public IP)
- Docker and Docker Compose installed
- A Jenkins server with API access
- A Google Workspace account (for Google Chat)
- A Groq API key (free at console.groq.com)

---

### Step 1 — Create Google Cloud Project

1. Go to console.cloud.google.com
2. Sign in with your Google account
3. Click **Select a project** (top bar) > **New Project**
4. Name: `jenkins-gchat-bot` > **Create**

---

### Step 2 — Enable Google Chat API

1. Go to **APIs & Services** > **Library**
2. Search for `Google Chat API`
3. Click it > **Enable**

---

### Step 3 — Create Service Account

1. Go to **IAM & Admin** > **Service Accounts**
2. Click **+ CREATE SERVICE ACCOUNT**
3. Name: `jenkinsbot`, ID: `jenkinsbot`
4. Click **CREATE AND CONTINUE** > skip remaining steps > **DONE**

**Download the JSON key:**

1. Click on the created service account
2. Go to **Keys** tab
3. **ADD KEY** > **Create new key** > **JSON** > **Create**
4. Save the downloaded file as `service-account.json`

---

### Step 4 — Configure Google Chat App

1. Go to **APIs & Services** > **Google Chat API** > **Configuration**
2. Fill in:
   - **App name**: `JenkinsBot`
   - **Avatar URL**: any image URL
   - **Description**: `Jenkins CI/CD assistant`
   - **Functionality**: check both
     - Receive 1:1 messages
     - Join spaces and group conversations
   - **Connection settings**:
     - Select **HTTP endpoint URL**
     - URL: `http://<YOUR_EC2_PUBLIC_IP>:3000/gchat` (must https)
   - **Visibility**: your domain or specific people
3. Click **Save**

---

### Step 5 — Get Jenkins API Token

1. Log in to Jenkins
2. Click your username (top right) > **Configure**
3. Under **API Token**, click **Add new Token**
4. Give it a name > **Generate**
5. Copy the token — you'll need it for `.env`

---

### Step 6 — Get Groq API Key

1. Go to console.groq.com
2. Sign up / log in
3. Go to **API Keys** > **Create API Key**
4. Copy the key

---

### Step 7 — Deploy to EC2

**Open port 3000** in your EC2 Security Group:
- Type: Custom TCP
- Port: 3000
- Source: `0.0.0.0/0` (or restrict to Google's IP ranges)

**Clone and configure:**

```bash
git clone <your-repo-url>
cd jenkins-gchat-ec2
```

**Copy your service account key:**

```bash
scp service-account.json ec2-user@<EC2_IP>:~/jenkins-gchat-ec2/service-account.json
```

**Create `.env`:**

```bash
cp .env.example .env
```

Edit `.env` with your values:

```env
# Jenkins
JENKINS_URL=https://your-jenkins.example.com/
JENKINS_USER=your-jenkins-username
JENKINS_API_TOKEN=your-jenkins-api-token
JENKINS_CRUMB_ENABLED=true

# Google Chat
GCHAT_BOT_NAME=JenkinsBot
GCHAT_SERVICE_ACCOUNT_FILE=service-account.json
GCHAT_ALLOWED_SPACES=           # empty = all spaces allowed
GCHAT_ALLOWED_USERS=            # empty = everyone can use all commands

# Groq
GROQ_API_KEY=gsk_your_groq_api_key
GROQ_MODEL=openai/gpt-oss-120b

# Redis
REDIS_URL=redis://redis:6379/0
REDIS_TTL_SECONDS=3600

# App
APP_HOST=0.0.0.0
APP_PORT=3000
LOG_LEVEL=INFO
ENVIRONMENT=production

# Security
MAX_LOG_LINES=500
JOB_TIMEOUT_SECONDS=3600
```

**Start the bot:**

```bash
docker compose up -d --build
```

**Verify health:**

```bash
curl http://localhost:3000/health
```

Expected response:
```json
{"status": "ok", "redis": true, "jenkins": true}
```

---

### Step 8 — Test in Google Chat

1. Open Google Chat
2. Click **+** > **Find apps** > search `JenkinsBot`
3. Send: `list`
4. Bot should reply with your Jenkins jobs and their statuses

---

## Configuration Reference

| Environment Variable | Required | Default | Description |
|---|---|---|---|
| `JENKINS_URL` | Yes | — | Jenkins server URL (with trailing `/`) |
| `JENKINS_USER` | Yes | — | Jenkins username |
| `JENKINS_API_TOKEN` | Yes | — | Jenkins API token |
| `JENKINS_CRUMB_ENABLED` | No | `true` | Enable CSRF crumb for Jenkins requests |
| `GCHAT_BOT_NAME` | No | `JenkinsBot` | Bot display name |
| `GCHAT_SERVICE_ACCOUNT_FILE` | No | `service-account.json` | Path to Google service account key |
| `GCHAT_ALLOWED_SPACES` | No | (empty) | Comma-separated space IDs (empty = all) |
| `GCHAT_ALLOWED_USERS` | No | (empty) | Comma-separated emails for stop/fix (empty = all) |
| `GROQ_API_KEY` | Yes | — | Groq API key |
| `GROQ_MODEL` | No | `openai/gpt-oss-120b` | Groq model ID |
| `REDIS_URL` | No | `redis://redis:6379/0` | Redis connection URL |
| `REDIS_TTL_SECONDS` | No | `3600` | TTL for conversation history |
| `MAX_LOG_LINES` | No | `500` | Max Jenkins log lines returned |
| `JOB_TIMEOUT_SECONDS` | No | `3600` | Timeout for waiting on builds |

---

## Troubleshooting

| Issue | Fix |
|---|---|
| Bot doesn't respond | Check EC2 port 3000 is open. Run `docker logs jenkins-gchat-agent` |
| `403 Forbidden` from Jenkins | Verify `JENKINS_USER` and `JENKINS_API_TOKEN` are correct |
| `service-account.json not found` | Ensure the file is in the project root and path matches `.env` |
| Async replies not appearing | Check service account has Google Chat API enabled |
| Bot says "Jenkins could not be reached" | Verify `JENKINS_URL` is reachable from EC2. Check `docker logs` |
| Bot replies outside the thread | All replies go via async Chat API in-thread — check logs for thread_name |
| `redis.ConnectionError` | Ensure Redis container is running: `docker compose ps` |

**View logs:**
```bash
docker compose logs -f jenkins-gchat-agent
```

---

## Security Notes

- **Never commit** `service-account.json` or `.env` to git
- Both should be in `.gitignore`
- For HTTPS: use an nginx reverse proxy with Let's Encrypt on EC2
- Restrict `GCHAT_ALLOWED_USERS` to limit who can trigger/stop/fix builds
- Restrict `GCHAT_ALLOWED_SPACES` to limit which chat spaces can use the bot
- Jenkins API token has the same permissions as the Jenkins user — use a dedicated bot account with minimal permissions

---

## Project Structure

```
jenkins-gchat-ec2/
├── main.py                    # Entrypoint — starts FastAPI server
├── gchat_bot.py               # Google Chat webhook + routing
├── agents/
│   └── jenkins_agent.py       # AI agent (Groq LLM + tool-calling loop)
├── tools/
│   ├── jenkins_client.py      # Jenkins REST API client
│   └── state_manager.py       # Redis state (history, jobs, threads)
├── config/
│   └── settings.py            # Pydantic settings from .env
├── utils/
│   └── logger.py              # Structured logging (structlog)
├── Dockerfile                 # Python 3.11 slim container
├── docker-compose.yml         # App + Redis
├── requirements.txt           # Python dependencies
├── service-account.json       # Google service account key (DO NOT COMMIT)
└── .env                       # Environment config (DO NOT COMMIT)
```
