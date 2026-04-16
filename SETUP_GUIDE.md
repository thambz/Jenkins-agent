# Jenkins GChat Bot — Setup Guide

## Architecture

```
GChat user  →  Google Chat API  →  POST EC2:3000/gchat  →  CrewAI  →  Jenkins
                                          ↓
                                Reply via Chat API (service account)
```

---

## Step 1 — Create Google Cloud Project (FREE, no credit card)

1. Go to https://console.cloud.google.com
2. Sign in with your Google account (Gmail works)
3. Click **Select a project** (top bar) → **New Project**
4. Name: `jenkins-gchat-bot` → **Create**

---

## Step 2 — Enable Google Chat API

1. Go to **APIs & Services** → **Library**
2. Search for `Google Chat API`
3. Click it → **Enable**

---

## Step 3 — Create Service Account

1. Go to **IAM & Admin** → **Service Accounts**
2. Click **+ CREATE SERVICE ACCOUNT**
3. Fill in:
   - Name: `jenkinsbot`
   - ID: `jenkinsbot` (auto-filled)
4. Click **CREATE AND CONTINUE**
5. Skip "Grant access" → Click **CONTINUE**
6. Skip "Grant users access" → Click **DONE**

### Download the JSON key:

1. Click on the service account you just created (`jenkinsbot@...`)
2. Go to **Keys** tab
3. Click **ADD KEY** → **Create new key**
4. Select **JSON** → **Create**
5. A `*.json` file downloads — **this is your `service-account.json`**
6. Copy it to your EC2 project directory:
   ```bash
   scp your-downloaded-file.json ec2-user@EC2_IP:~/jenkins-gchat-ec2/service-account.json
   ```

---

## Step 4 — Configure Google Chat App

1. Go to **APIs & Services** → **Google Chat API** → **Configuration**
2. Fill in:
   - **App name**: `JenkinsBot`
   - **Avatar URL**: (any image URL)
   - **Description**: `Jenkins CI/CD bot`
   - **Functionality**: tick both:
     - ✅ Receive 1:1 messages
     - ✅ Join spaces and group conversations
   - **Connection settings**:
     - Select **HTTP endpoint URL**
     - URL: `http://YOUR_EC2_PUBLIC_IP:3000/gchat`
   - **Visibility**:
     - Select your domain or make it available to specific people
3. Click **Save**

---

## Step 5 — Configure EC2

### Open port 3000:
In your EC2 **Security Group**, add inbound rule:
- Type: Custom TCP
- Port: 3000
- Source: 0.0.0.0/0

### Set up `.env`:
```bash
cp .env.example .env
```
Edit `.env` and fill in:
- `JENKINS_URL`, `JENKINS_USER`, `JENKINS_API_TOKEN`
- `GCHAT_SERVICE_ACCOUNT_FILE=service-account.json`
- `GROQ_API_KEY`

### Place `service-account.json` in project root:
```
jenkins-gchat-ec2/
├── service-account.json   ← here
├── .env
├── docker-compose.yml
├── ...
```

---

## Step 6 — Deploy

```bash
docker compose up -d --build
```

### Verify:
```bash
curl http://localhost:3000/health
```

---

## Step 7 — Test in Google Chat

1. Open Google Chat
2. Click **+ → Find apps** → Search `JenkinsBot`
3. Send: `jenkins list`
4. Bot should reply with your Jenkins jobs!

---

## Troubleshooting

| Issue | Fix |
|---|---|
| Bot doesn't respond | Check EC2 port 3000 is open, `docker logs jenkins-gchat-agent` |
| `403 Forbidden` | Service account not set up correctly |
| `service-account.json not found` | Check file path in `.env` matches actual location |
| Async replies missing | Check service account has Chat API enabled |

---

## Security Notes

- **NEVER commit** `service-account.json` or `.env` to git
- Add both to `.gitignore`
- For HTTPS: use nginx reverse proxy + Let's Encrypt on EC2
