# The agents' AI: setup

The agents (Ananya, Kavya, Neha, Isha, Riya) answer in the office, in meetings and in the chat through one gateway. It asks the providers below in this order and moves on by itself when one can't answer.

| Provider | Models | Cost | Switched on by |
|---|---|---|---|
| **Google Gemini** (first) | `gemini-3.8-flash`, then `gemini-3.5-flash-lite` | free tier | `GEMINI_API_KEY` |
| **Groq** (takes over) | `openai/gpt-oss-120b`, then `openai/gpt-oss-20b` | free plan | `GROQ_API_KEY` |
| **Ollama** (optional) | whatever you install, e.g. `qwen3.5:4b` | free, runs on your computer | `OLLAMA_MODEL` |
| **Claude** (optional) | `claude-opus-5-5` | **paid** | `ANTHROPIC_API_KEY` |

One key is enough. A provider without a key is simply skipped. If `ANTHROPIC_API_KEY` is set, Claude is asked last, and those answers cost money; leave it empty to be sure that nothing does.

## Steps

1. Get a Gemini key: <https://aistudio.google.com/apikey> (a Google account is enough).
2. Recommended: get a Groq key too: <https://console.groq.com/keys>.
3. Put them into `.env` in the project folder (copy `.env.example` if there is none). Never into a chat, the code or git.

   ```
   GEMINI_API_KEY=your key
   GROQ_API_KEY=your key
   ```

4. Check them:

   ```
   .venv\Scripts\python tools\check_ai.py
   .venv\Scripts\python tools\check_ai.py --live
   ```

   The first command costs nothing. `--live` sends one small question to every model.
5. Start the app: `.venv\Scripts\python run_office.py`, then open <http://127.0.0.1:8000>.

**On Render:** the same names under *Environment*. Save, and Render restarts the app.

In the chat, *Settings → The agents' AI* shows how each provider is doing, checks the connection, and lets you choose which one is asked first. Keys are never shown there or sent to the browser.

## Good to know

- **Limits.** The free plans have limits per minute and per day, and the providers change them. Groq's page listed 10 requests a minute and 100 a day per model in December 2026. Google shows yours at <https://aistudio.google.com/rate-limit>. One answer usually takes one or two requests, because an agent first looks something up. When a limit is reached, the next model takes over; if none is left, the chat says so and offers *Try again*.
- **Privacy.** On Gemini's free tier, Google may use what is written to improve its products. Don't write secrets or customers' data there. To avoid Gemini, set `LLM_PROVIDERS=groq,ollama`. With Ollama nothing leaves your computer.
- **Long conversations.** An agent reads the recent messages in full. Older ones are turned into short notes, which uses one extra request about every 20 messages.
- **What the agents can do.** They only look things up (scanner, team, tasks, last meeting), and they don't answer each other. Only Isha can do more: see [ENGINEERING.md](ENGINEERING.md). Her tasks send parts of your projects' code to these providers and need many more requests than a chat answer.

## Ollama on the laptop

1. Install it from <https://ollama.com/download>.
2. `ollama pull qwen3.5:4b` (about 3.5 GB; with 12 GB of memory, don't choose a much bigger one).
3. Give it more room than its default of 4,000 tokens: `setx OLLAMA_CONTEXT_LENGTH 8192`, then quit Ollama and start it again.
4. In `.env`: `OLLAMA_MODEL=qwen3.5:4b`.

Without a graphics card the first answer can take a minute or more. It works only when the app runs on this computer, not on Render.

## Other settings

| Variable | Meaning |
|---|---|
| `LLM_PROVIDERS` | which providers, in which order: `gemini,groq,ollama,claude` |
| `LLM_AGENT_ROUTES` | a different first choice for an agent: `developer=groq, pa=gemini` (ids: `pa`, `watchman`, `incident`, `developer`, `tester`; for the developer's colleagues also `reviewer`, `security`, `docs`) |
| `GEMINI_MODELS`, `GROQ_MODELS` | model names, best first, with commas |

## When something doesn't work

| The app or the check says | What to do |
|---|---|
| "isn't set up yet" | No key was found. Is the file named `.env`, not `.env.txt`? Restart the app after a change. |
| "didn't accept the key" | Copy the key again, without spaces. |
| "limit … is used up" | Wait, or add a second provider. |
| "doesn't have the chosen model" | The provider has renamed it: put a current name into `GEMINI_MODELS` or `GROQ_MODELS`. |
| "Couldn't reach …" | Internet, firewall, or (Ollama) it isn't running. |

## For developers

- `pa/llm/types.py`: what a provider must be able to do. `openai_compat.py`: Gemini, Groq, Ollama. `claude.py`: Claude. `gateway.py`: order, retries, resting, health. `setup.py`: builds it from the settings.
- A new provider with an OpenAI-style API is a small subclass in `openai_compat.py` and one line in `setup.py`.
- Role prompts and tools: `pa/brain.py`. Who answers in a group and what an agent sees: `pa/chat/context.py`. Working in the background, drafts, notes: `pa/chat/responder.py`.
- The tests use pretend servers only: `.venv\Scripts\python -m pytest -q`.
