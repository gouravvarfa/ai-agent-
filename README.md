# Agent Office: AI Agent Company ka apna office

Ek web app jisme aapke saare AI agents ek office mein baithe dikhte hain, live kaam karte hue. Aap kisi bhi agent se seedha baat kar sakte ho, aur Meeting Room (Google Meet jaisa) mein PA se bolkar meeting kar sakte ho. Telegram ya koi bahar ka app nahi chahiye.

## Office mein kaun hai

| Agent | Abhi kya karta hai |
|---|---|
| **PA** | Aapse meeting aur baat karta hai, team ki khabar deta hai, meeting ke baad tasks banata hai |
| **Watchman** | Har minute scanner check karta hai: server, Angel One live data, memory, scans, EOD data |
| **Incident Manager** | Watchman problem pakde to incident kholta hai, theek hone par band karta hai |
| **Tester** | Har 10 minute website khol kar dekhta hai ki chal rahi hai aur kitni tez hai |
| **Developer** | Har 30 minute GitHub par "NSE EOD" workflow runs dekhta hai (success/fail) |
| Chief AI Manager, Support, Content, Sales, Accounts | Desk taiyaar hai, **"Jald duty par"**. Inka kaam banne par ye ek-ek karke duty par aayenge |

Jo agent abhi kaam nahi karta, wo kabhi kaam karta hua nahi dikhaya jata. Office mein jo dikhta hai, wo sach hai.

**Suraksha:** saare agents sirf padhte hain. Koi restart, deploy ya scan start nahi karta. Paisa, legal aur strategy ke faisle sirf CEO ke hain.

## Laptop par chalana

```
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python run_office.py
```

Phir browser mein **http://127.0.0.1:8000** kholo. Agar `.env` mein `APP_PIN` nahi hai, to app sirf isi computer par khulega.

## Render par daalna (trial)

1. Code GitHub ke **private** repo mein hona chahiye.
2. Render mein **New → Blueprint** dabao, ye repo chuno. Render khud `render.yaml` padh lega.
3. Render teen values poochega. Ye sirf Render mein daalni hain, chat ya code mein nahi:
   - `APP_PIN`: app ka PIN (kam se kam 8 number)
   - `ANTHROPIC_API_KEY`: console.anthropic.com → API Keys
   - `SARVAM_API_KEY`: dashboard.sarvam.ai (Hindi awaaz ke liye)
4. Deploy hone par Render ek link dega (`https://agent-office-….onrender.com`). Use iPad ya phone par kholo, PIN daalo. Safari mein **Share → Add to Home Screen** karne par ye app ki tarah khulega.

**⚠️ Free plan ki baatein:**
- **Scanner ke free ghante:** Render ke ek account mein saari free services ko milakar mahine ke 750 ghante milte hain. Agar scanner bhi isi account mein free plan par hai, to trial ke liye **alag Render account** use karo. Warna ghante khatam hone par Render scanner ko bhi band kar sakta hai.
- **So jaata hai:** 15 minute tak koi use na kare to app so jata hai. Agli baar khulne mein lagbhag 1 minute lagta hai, aur soye hue app mein agents check nahi karte.
- **Memory mit jaati hai:** har restart ya deploy par meetings, tasks aur activity mit jaate hain. Pakke kaam ke liye paid plan aur disk chahiye.

## Keys aur settings

Saari settings [.env.example](.env.example) mein hain. Laptop par unhe `.env` mein daalo, Render par Environment settings mein.

- **Claude:** Render par API key zaroori hai. Laptop par `.env` mein `ANTHROPIC_API_KEY` daal sakte ho, ya `ant` CLI install ho to `ant auth login` se sign-in kar sakte ho. Ek baat dhyan rakhna: agar Claude Code kabhi bole ki uska `/login` khatam ho raha hai, to pehle `/login` kar lena. Nahi to wo bina pooche is sign-in par chal sakta hai aur uska bill console account par aayega.
- **Model:** default Claude Opus 5.5 hai, `effort=low` ke saath taaki jawab jaldi aaye. Sasta aur tez chahiye to `CLAUDE_MODEL=claude-haiku-5-5` kar do. Jab Claude kisi sawal ka jawab dene se mana kare, to wahi sawal apne-aap doosre model par chala jata hai (server-side fallback).
- **Awaaz:** Sarvam key ho to Meeting Room mein Sarvam ki Hindi awaaz chalti hai, aur PA aapka bolna khatam hote hi khud sun leta hai (hands-free). Key na ho to browser ki apni awaaz chalti hai.
- **NSE chhuttiyan:** `data/nse_holidays.txt` mein NSE ki site se taarikhen daalo, taaki Watchman chhutti wale din market band maane.

## Tests

```
.venv\Scripts\python -m pytest -q
```

Tests mein Claude, Sarvam aur internet sab nakli hote hain, isliye inka koi kharcha nahi.

## Folder

| Path | Kya hai |
|---|---|
| `pa/web.py` | Web server: login, office, chat, Meeting Room ke routes |
| `pa/office.py` | Saare agents, unki halat aur unke kaam (checks) |
| `pa/meeting.py` | Meeting: brief, baat-cheet, summary, tasks |
| `pa/brain.py` | Claude: har agent ka role aur read-only tools |
| `pa/scanner.py` | Scanner ka read-only status |
| `pa/voice.py` | Sarvam: bolna aur sunna |
| `pa/auth.py` | PIN login, galat PIN par lock |
| `pa/static/` | App ka UI (HTML, CSS, JS, icons) |
| `render.yaml` | Render ka setup |
| `_archive/telegram/` | Purana Telegram bot (git mein nahi jaata) |
