# Agent Office: the AI Agent Company's own office

A web app that shows all your AI agents sitting in one office, working live. You can talk to any agent directly, and hold a spoken meeting with your PA in the Meeting Room, like on Google Meet. No Telegram or other outside app is needed.

## Who is in the office

| Agent | What she does now |
|---|---|
| **Ananya** (PA) | Holds your meetings, keeps you posted on the team, and turns each meeting into tasks |
| **Kavya** (Watchman) | Checks the scanner every minute: server, Angel One live data, memory, scans and EOD data |
| **Neha** (Incident Manager) | Opens an incident when Kavya spots a problem, and closes it once it's fixed |
| **Riya** (Tester) | Opens the website every 10 minutes to check that it works and how fast it is |
| **Isha** (Developer) | Checks the "NSE EOD" workflow runs on GitHub every 30 minutes (succeeded or failed) |
| Devika (Chief AI Manager), Pooja (Support), Tara (Content), Simran (Sales), Meera (Accounts) | Their desks are ready and marked **"Joining soon"**. They come on duty one by one, once their work is built |

An agent that isn't working yet is never shown as working. What you see in the office is true.

**Safety:** every agent is read-only. None of them restarts, deploys or starts a scan. Decisions about money, legal matters and strategy belong to the CEO alone.

**Language:** the whole app is in English. You can type or speak in Hindi or Hinglish; the agents always answer in simple English, and the PA's voice speaks English.

## Running it on the laptop

```
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python run_office.py
```

Then open **http://127.0.0.1:8000** in the browser. If `.env` has no `APP_PIN`, the app opens only on this computer.

## Putting it on Render (trial)

1. The code must be in a **private** GitHub repo.
2. In Render, click **New → Blueprint** and pick the repo. Render reads `render.yaml` by itself.
3. Render asks for three values. Enter them only in Render, never in a chat or in the code:
   - `APP_PIN`: the app's PIN (at least 8 digits)
   - `ANTHROPIC_API_KEY`: console.anthropic.com → API Keys
   - `SARVAM_API_KEY`: dashboard.sarvam.ai (for the PA's voice)
4. Once it's deployed, Render gives you a link (`https://agent-office-….onrender.com`). Open it on the iPad or phone and enter the PIN. In Safari, **Share → Add to Home Screen** makes it open like an app.

**⚠️ What to know about the free plan:**
- **The scanner's free hours:** one Render account gets 750 free hours a month across all its free services together. If the scanner is on the free plan in the same account, use a **separate Render account** for this trial. Otherwise, when the hours run out, Render can stop the scanner too.
- **It falls asleep:** after 15 minutes with nobody using it, the app sleeps. The next visit takes about a minute to open, and while it sleeps the agents don't check anything.
- **Its memory is wiped:** every restart or deploy wipes the meetings, tasks and activity. For lasting use you need a paid plan with a disk.

## Keys and settings

All the settings are listed in [.env.example](.env.example). On the laptop they go in `.env`; on Render, in the Environment settings.

- **Claude:** on Render an API key is required. On the laptop you can put `ANTHROPIC_API_KEY` in `.env`, or sign in with `ant auth login` if the `ant` CLI is installed. One thing to watch: if Claude Code ever says its `/login` is expiring, run `/login` first. Otherwise it can switch to this sign-in without asking, and the bill goes to that Console account.
- **Model:** the default is Claude Opus 5.5 with `effort=low`, so answers come quickly. For cheaper and faster answers, set `CLAUDE_MODEL=claude-haiku-5-5`. If Claude declines to answer a question, the same question is retried on another model automatically (server-side fallback).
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
| `pa/brain.py` | Claude: each agent's role and read-only tools |
| `pa/scanner.py` | The scanner's read-only status |
| `pa/voice.py` | Sarvam: speaking and listening |
| `pa/auth.py` | PIN login, and the lock after wrong PINs |
| `pa/static/` | The app's UI (HTML, CSS, JS, icons). The office is drawn in SVG, with material textures, floor reflections, glow and a light colour grade |
| `render.yaml` | The Render setup |
| `_archive/telegram/` | The old Telegram bot (not sent to git) |
