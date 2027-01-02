# Agent Office: the AI Agent Company's own office

A web app that shows all your AI agents sitting in one office, working live. You can talk to any agent directly, and hold a spoken meeting with your PA in the Meeting Room, like on Google Meet. No Telegram or other outside app is needed.

## Who is in the office

| Agent | What she does now |
|---|---|
| **Ananya** (PA) | Holds your meetings, keeps you posted on the team, and turns each meeting into tasks |
| **Kavya** (Watchman) | Checks the scanner every minute: server, Angel One live data, memory, scans and EOD data |
| **Neha** (Incident Manager) | Opens an incident when Kavya spots a problem, and closes it once it's fixed |
| **Riya** (Tester) | Opens the website every 10 minutes to check that it works and how fast it is |
| **Isha** (Developer) | Checks the "NSE EOD" workflow runs on GitHub every 30 minutes (succeeded or failed). She is also the Engineering Agent: she reads, changes and tests the code of your projects in her own copy |
| Devika (Chief AI Manager), Pooja (Support), Tara (Content), Simran (Sales), Meera (Accounts) | Their desks are ready and marked **"Joining soon"**. They come on duty one by one, once their work is built |

An agent that isn't working yet is never shown as working. What you see in the office is true.

**Safety:** the agents only look things up, except Isha, who can change code in her own copy of a project. Nothing of hers is committed, pushed or deployed before you approve it, and she never merges. No agent restarts the scanner, starts a scan or places an order. Decisions about money, legal matters and strategy belong to the CEO alone.

**Language:** the whole app is in English. You can type or speak in Hindi or Hinglish; the agents always answer in simple English, and the PA's voice speaks English.

## Running it on the laptop

```
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python run_office.py
```

Then open **http://127.0.0.1:8000** in the browser. If `.env` has no password, the app opens only on this computer.

### Two passwords, one login page

The password you type decides what opens: the office password opens `/office`, the chat password opens `/chat`. Make a hash for each with `.venv\Scripts\python tools\hash_password.py` and put them in `OFFICE_PASSWORD_HASH` and `CHAT_PASSWORD_HASH`. The two passwords must be different. Until `OFFICE_PASSWORD_HASH` is set, the old `APP_PIN` opens the office.

### The chat system (`/chat`)

Direct chats and groups with the same agents that work in the office: live messages, history, search, @mentions, unread counts and ticks. One tick means saved, two mean every agent in the chat has it, blue means read. The agents answer with the same knowledge they have in the office. In a group the agent whose field it is answers; `@name` asks someone directly. On the website the live connection goes straight to the Render server, whose address is also in the `connect-src` line of `vercel.json`: change it there if the server moves.

### The Engineering Agent (`/engineering`)

Ask Isha in the chat to find, explain, change or test something in a project. She works in the background, shows her progress under your message, and then you decide on the Engineering page. Large work shows its plan first, and colleagues for testing, code review, security and documentation look at the change. Projects, access, GitHub, the sandbox and deployments are explained in [docs/ENGINEERING.md](docs/ENGINEERING.md). On Render it is switched off unless `ENGINEERING_ENABLED=1`.

## Putting it on Render (trial)

1. The code must be in a **private** GitHub repo.
2. In Render, click **New → Blueprint** and pick the repo. Render reads `render.yaml` by itself.
3. Render asks for these values. Enter them only in Render, never in a chat or in the code:
   - `OFFICE_PASSWORD_HASH` and `CHAT_PASSWORD_HASH`: from `tools/hash_password.py` (or `APP_PIN` for the office only)
   - `GEMINI_API_KEY`: from https://aistudio.google.com/apikey (free); `GROQ_API_KEY`: from https://console.groq.com/keys (free, optional); `ANTHROPIC_API_KEY`: optional and paid
   - `SARVAM_API_KEY`: dashboard.sarvam.ai (for the PA's voice)
4. Once it's deployed, Render gives you a link (`https://agent-office-….onrender.com`). Open it on the iPad or phone and enter the PIN. In Safari, **Share → Add to Home Screen** makes it open like an app.

**⚠️ What to know about the free plan:**
- **The scanner's free hours:** one Render account gets 750 free hours a month across all its free services together. If the scanner is on the free plan in the same account, use a **separate Render account** for this trial. Otherwise, when the hours run out, Render can stop the scanner too.
- **It falls asleep:** after 15 minutes with nobody using it, the app sleeps. The next visit takes about a minute to open, and while it sleeps the agents don't check anything.
- **Its memory is wiped:** every restart or deploy wipes the meetings, tasks and activity. For lasting use you need a paid plan with a disk.

## Keys and settings

All the settings are listed in [.env.example](.env.example). On the laptop they go in `.env`; on Render, in the Environment settings.

- **The agents' AI:** Google Gemini (free) answers, and Groq (free) takes over when Gemini can't. Ollama on your own computer and Claude (paid) are optional. One key is enough. Everything about it is in [docs/AI_SETUP.md](docs/AI_SETUP.md).
- **Voice:** with a Sarvam key, the Meeting Room uses Sarvam's voice in English (`SARVAM_TTS_LANGUAGE=en-IN`), and the PA starts listening by herself as soon as you finish speaking (hands-free). You can speak Hindi or English. Without the key, the browser's own voice is used.
- **NSE holidays:** put the dates from the NSE website in `data/nse_holidays.txt`, so the Watchman treats those days as market holidays.

## Tests

```
.venv\Scripts\python -m pytest -q
```

The tests use stand-ins for Claude, Sarvam and the internet, so they cost nothing.

## Folders

| Path | What it is |
|---|---|
| `pa/web.py` | Web server: the routes for login, the office, chat and the Meeting Room |
| `pa/office.py` | All the agents, their status and their work (the checks) |
| `pa/meeting.py` | Meetings: brief, conversation, summary, tasks |
| `pa/brain.py` | Each agent's role and read-only tools |
| `pa/engineering/` | The Engineering Agent: projects, tasks, tools, sandbox, code search, colleagues, GitHub, approvals, deployments, monitoring |
| `evals/`, `tools/evaluate.py` | Measuring how good she is, with fixed tasks and hidden tests |
| `pa/scanner.py` | The scanner's read-only status |
| `pa/voice.py` | Sarvam: speaking and listening |
| `pa/auth.py` | PIN login, and the lock after wrong PINs |
| `pa/static/` | The app's UI (HTML, CSS, JS, icons). The office is drawn in SVG, with material textures, floor reflections, glow and a light colour grade |
| `render.yaml` | The Render setup |
| `_archive/telegram/` | The old Telegram bot (not sent to git) |
