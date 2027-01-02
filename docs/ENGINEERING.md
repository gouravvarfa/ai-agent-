# The Engineering Agent

Isha, the Developer in the office and the chat, can work on the code of your projects. She reads it, explains it, changes it in her own copy, runs the real tests and shows you the result. You decide what happens next.

What she can't do, because the app has no way to do it: merge, push to the main branch, approve her own work, place orders or use a broker account.

## Quick start on the laptop

1. Decide where tests run: install Docker Desktop (recommended), or put `ENGINEERING_RUNNER=local` in `.env` (see [Where tests run](#where-tests-run)).
2. Start the app and open `/engineering` → *Projects*. A Group Scanner, SAHI Trading App and this app itself are already there.
3. Open a project, choose *Edit*, and fill in the folder on this computer and/or connect GitHub. One of them is enough for reading code.
4. Press *Check now*. Every line it shows is the result of really trying it.
5. In `/chat`, write to Isha: *"In the scanner, where is the RSI threshold set?"*

## How it works

```
chat (/chat) ── Isha ── start_engineering_task ─┐
Engineering page (/engineering) ────────────────┤
                                                v
                     service.py: tasks in the database, 2 workers
                                                │
        flow.py: plan → write (in parts) → checks → colleagues → answers → checks
        agent.py: asks the AI for one step, runs the tools it chose, repeats
             │                    │                         │
   llm/gateway.py          tools.py + toolkit.py       runner.py
   Gemini/Groq/Ollama/     read, change, diff, test    Docker or local
   Claude                         │
                           workspace.py: her own copy, branch agent/<number>-<title>
                                                │
              the app itself: whole test suite, checks, risks, diff
                                                │
                                    YOUR DECISION (bound to this exact version)
                                                │
                  commit → push of the agent branch → pull request (github.py)
                                                │
                                   you merge on GitHub yourself
```

- **Large work is planned first.** See [Plans, parts and colleagues](#plans-parts-and-colleagues).
- **The AI proposes, the app checks.** Test numbers, the list of files and the risks come from the app, not from what the AI says. If tests fail, the same tests also run on the original code, so you see whether they failed before.
- **An approval is for one exact version.** If a single character changes afterwards, it no longer counts.
- **Nothing is lost.** Tasks, steps, tool calls, approvals and deployments are in the database. After a restart an interrupted task goes on.
- **Your own folders are only read.** She copies what is committed there. Uncommitted work and `.env` files never reach her.

| File in `pa/engineering/` | Purpose |
|---|---|
| `service.py` | Tasks, worker, approvals, deployments, audit |
| `flow.py` | The way of a task: plan, parts, checks, colleagues, your decision |
| `agent.py` | The work loop of one AI, and what the app insists on before work counts as finished |
| `team.py` | The colleagues: testing, code review, security, documentation |
| `index.py`, `embed.py` | Searching the code, who uses what, map of the API; searching by meaning with Ollama |
| `sync.py` | Other people's changes, pull requests and their checks |
| `libraries.py` | Known weaknesses in libraries (osv.dev) |
| `monitor.py`, `evaluate.py` | Counting; measuring |
| `tools.py`, `toolkit.py` | The tools; checking of arguments and rights |
| `chat.py` | What Isha can do from a chat |
| `projects.py` | Project Registry, health check, project memory |
| `workspace.py`, `git.py` | Her copies, branches, commits, path protection |
| `runner.py`, `process.py`, `commands.py` | Sandbox, time and memory limits, list of allowed commands |
| `reports.py`, `risks.py` | Reading test results; what to look at twice |
| `github.py`, `deploy.py` | GitHub; deployments and their adapters |
| `redact.py`, `errors.py` | Removing secrets; error messages |
| `routes.py` | `/api/eng/...` |

Tables (migrations `0003` and `0004`, applied by themselves at the next start; they only add tables and columns): `projects`, `project_notes`, `engineering_tasks`, `task_steps`, `task_events`, `tool_executions`, `model_calls`, `approvals`, `deployments`, `engineering_audit`. Before a SQLite database is changed, a copy is put into `data/backups` (the last five are kept).

## Plans, parts and colleagues

- **Plan first.** Tick *Show me the plan before anything is changed*, or say so in the chat. You approve, change or reject the plan, and later the result as well.
- **Parts.** If a task is large, she divides it into parts that say what depends on what, and always shows you that plan first. The parts are done one after the other, because they share one copy of the code. A part that fails is taken back and tried once more; finished parts are kept, and *Try again* goes on from there.
- **Colleagues.** `ENGINEERING_REVIEWS` decides who looks at a change:

  | Value | Meaning |
  |---|---|
  | `auto` (default) | Only who is needed for these files: testing for code without a fitting test, documentation when settings or addresses of the API changed, code review and security for larger or sensitive changes |
  | `full` | All four, for every change to code |
  | `off` | Nobody. Saves about half of the requests |

  Testing may only write test files, documentation only documents, code review and security can't change anything. Isha has to answer every serious finding. "Put right" is believed only if the code really changed afterwards, and a serious one is looked at once more by whoever found it. What stays open is shown to you as a risk.
- **Others change the same project.** The app looks for new commits every 15 minutes (`ENGINEERING_SYNC_MINUTES`) and shows them on the project's page. If they touch files of a waiting task, she tells you. *Bring up to date* joins both; if both changed the same lines, she puts them together and you decide again. She never pushes over other people's commits.
- **Checks on GitHub.** After the pull request is opened, its checks are followed (this needs the token). *Fix the failed checks* gives her the logs. After your merge, the runs it started are shown too.

LangGraph was looked at for this and isn't used: saved state, going on after a restart and waiting for a person were here already, and are tied to the approvals.

## Her tools

| Group | Tools |
|---|---|
| Projects | `list_projects`, `get_project_info`, `remember` |
| Reading | `find_code` (by everyday words), `inspect_code` (who uses it, which tests cover it), `list_files`, `read_file`, `search_code`, `get_project_structure`, `inspect_dependencies`, `inspect_project_config` |
| Git | `inspect_git_status`, `inspect_recent_commits`, `inspect_branches` |
| Changing | `submit_plan` (needed first), `split_task`, `create_file`, `replace_code`, `edit_file`, `delete_file`, `apply_patch`, `undo_file` |
| Checking | `generate_diff`, `validate_changes`, `run_tests`, `run_check` (build, lint, typecheck), `run_command` |
| Colleagues | `submit_findings`, `answer_finding` |
| In the chat | `select_project`, `list_projects`, `start_engineering_task`, `continue_engineering_task`, `get_engineering_tasks`, `prepare_deployment` |

A new tool is one function with `@registry.tool(...)` in `tools.py`.

## Projects

On `/engineering` → *Projects* you can add, edit, switch off, check and remove projects. Removing only deletes the registration: the repository, your folder and the task history stay.

| Field | Meaning |
|---|---|
| Id | Short name, e.g. `scanner`. Can't be changed later |
| Other names | What you call it in the chat. If a name fits two projects, she asks. A project nobody has named or chosen is refused by the app, so the AI can't guess one |
| Repository address | `https://github.com/owner/name` |
| Main branch | Where work starts and pull requests go |
| Folder on this computer | Full path of a local clone. Only on your own computer, not on Render |
| Token variable | The **name** of the variable with the GitHub token, never the token itself |
| Access | What each login may do (below) |
| Components | Folders with their own tests and builds (JSON) |
| Deployment targets | See [Deployments](#deployments) (JSON) |

If both a folder and GitHub are given, GitHub's version counts, unless the folder has further commits on top of it that aren't pushed yet. Without a token the folder alone is used.

A component:

```json
[
  {
    "name": "backend",
    "dir": "backend",
    "language": "python",
    "image": "python:3.13-slim",
    "manifests": ["requirements.txt"],
    "install": [["pip", "install", "-r", "requirements.txt"]],
    "commands": {
      "test": ["python", "-m", "pytest", "-q"],
      "lint": ["python", "-m", "ruff", "check", "."],
      "build": ["python", "-m", "compileall", "-q", "app"]
    },
    "env": {"FEED_MODE": "off"},
    "local_python": ""
  }
]
```

`language` is `python` or `node`. `manifests` are the files that decide which libraries are installed. `local_python` is only for `ENGINEERING_RUNNER=local`: the path of a Python that already has the libraries, e.g. `C:\projects\app\.venv\Scripts\python.exe`. Left empty, a separate environment is made. Secrets aren't accepted in `env`.

### Access

Each level includes those before it. It is set for each project and for each login (office and chat).

| Level | Allows |
|---|---|
| `none` | The project is invisible |
| `view` | Look at it, ask questions about its code |
| `run` | Have code changed in her copy, run tests, check the project |
| `approve` | Decide on changes, prepare and approve deployments |
| `manage` | Change the project's settings, read its history |

At the start both logins have `manage`. If other people use the chat password, lower it for `chat`.

### Project memory

She keeps an overview of each project, its conventions, decisions, known bugs and finished changes, and gets the ones that fit the task. You can see, add and delete them on the project's page. When the files a note is about change, it is marked *May be outdated*. Notes of one project are never given to a task of another. Recognised secrets are removed before anything is saved.

### Searching the code

Each project has its own index in `data/engineering/index`. It knows functions, classes, who uses whom, the API's addresses and which page calls them, and it only reads files again that have changed. The AI gets the places that fit, never the whole repository. You can search yourself on the project's page.

It searches by words and names. On 32 questions about the two real projects (`evals/retrieval.json`, written by the developer of this app, so they are a check and not a proof) a right file was among the first five for every one; a plain text search managed 20. That is why there is no vector database. If you want searching by meaning as well, install Ollama, `ollama pull` an embedding model and put its name into `ENGINEERING_EMBED_MODEL`; nothing leaves the computer.

### Weak libraries

*Check now* under *Known weaknesses in the libraries* compares the exact versions in the project's files with [osv.dev](https://osv.dev). When a change brings in a new library, that happens by itself. Only names and versions of public packages are sent. Libraries without an exact version can't be checked and are listed.

## GitHub

The scanner and SAHI belong to two different GitHub accounts, so they need two tokens. This app (*Agent Office*) has a third one, so that each token reaches only one repository.

1. Sign in to GitHub **as the owner of the repository** → *Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token*. A fine-grained token only reaches repositories of the account it is made for.
2. *Repository access*: only this one repository. Set an expiry date.
3. *Permissions*:

   | Permission | Level | For |
   |---|---|---|
   | Metadata | read | always there |
   | Contents | read and write | fetching code, pushing her branch |
   | Pull requests | read and write | opening pull requests |
   | Checks | read | results of checks on a pull request, if GitHub offers it for this token |
   | Actions | read and write | only for deployments through GitHub Actions |
   | Workflows | read and write | only if she may change files in `.github/workflows` |

4. Put the tokens into `.env`, never into a chat, and restart the app:

   ```
   GITHUB_TOKEN_SCANNER=...
   GITHUB_TOKEN_SAHI=...
   GITHUB_TOKEN_OFFICE=...
   ```

5. Press *Check now* on the project's page. It should say "branches can be pushed".

Without a token, everything up to the commit works, and the commit stays on a branch in her copy. Also turn on branch protection for `main` on GitHub. The app never pushes there, but a token with write access could.

## Where tests run

`ENGINEERING_RUNNER` in `.env`:

| Value | Meaning |
|---|---|
| `docker` (default) | A real sandbox. No network, only the task's own copy is visible, 2 GB memory, 2 processors, 256 processes, 10 minutes, no privileges. Libraries are installed beforehand into an image; that step does use the network |
| `local` | Directly on this computer. It gets none of the app's keys and has time and memory limits, but it is **not shut in**: code under test could read files and use the network. Use it only for repositories you trust. Never active on Render |
| `off` | Nothing is run. Changes are then marked "no tests were run" |

For Docker: install [Docker Desktop](https://www.docker.com/products/docker-desktop/), start it, restart the app, and check a project. The first test run builds an image and takes several minutes; later runs reuse it until the library files change.

**The scanner's backend with `local` on Windows:** its library `pyswisseph` has no ready-made file for Python 3.12 and later, so it has to be compiled. Without Microsoft's *C++ Build Tools* the installation stops with an error and its tests can't run. Use Docker, or install those tools. SAHI and both websites need nothing extra.

If a virus scanner or company network inspects HTTPS (on the CEO's laptop something does), `local` copes with it, but building a Docker image may stop with a certificate error, because containers don't know that certificate. Then leave `docker.io`, `registry.npmjs.org`, `pypi.org` and `files.pythonhosted.org` out of the inspection.

Only listed programs start, always without a shell: Python test and check modules, `npm test`, `npm run` with test, build, lint or type-check scripts, common Node tools, and in Docker also Python scripts. Anything that sounds like deploy, migrate, publish or release is refused.

Her copies are in `data/engineering` (or `ENGINEERING_DIR`). Working copies of finished tasks are deleted after 30 days; commits stay in the project's store.

## Deployments

A deployment is always: prepare (checks, build, tests) → your approval of exactly this plan → start → follow → health check. Rollbacks go the same way.

> **SAHI: merging into `main` already deploys to production.** Its workflow `deploy.yml` starts on every push to `main`. For SAHI, your merge on GitHub *is* the deployment. She names this as a risk on each of her changes.

**GitHub Actions.** The token also needs *Actions: read and write*. The workflow must have `workflow_dispatch`. SAHI is already set up like this, except for `health_url` and `rollback`:

```json
[
  {
    "name": "production",
    "adapter": "github_actions",
    "workflow": "deploy.yml",
    "ref": "main",
    "inputs": {"reason": "Approved in the Agent Office"},
    "health_url": "https://your-app.example/health",
    "rollback": {"workflow": "rollback.yml", "ref": "main", "inputs": {}}
  }
]
```

Leave out `rollback` if there is no such workflow.

**SSH** (a server such as AWS EC2, with or without Docker on it):

```json
[
  {
    "name": "production",
    "adapter": "ssh",
    "host": "server.example",
    "user": "deploy",
    "port": 22,
    "host_key": "ssh-ed25519 AAAA...",
    "key_env": "DEPLOY_SSH_KEY_FILE",
    "deploy_command": "/opt/app/deploy.sh {commit}",
    "rollback_command": "/opt/app/rollback.sh",
    "health_url": "https://your-app.example/health"
  }
]
```

`DEPLOY_SSH_KEY_FILE` in `.env` is the path of the private key file. `host_key` is the server's public key (`ssh-keyscan -t ed25519 server.example`; compare it with the server itself). Use a user on the server that can do nothing but deploy. `{commit}` becomes the approved commit.

**Render.** For services whose automatic deployments are switched off in Render. The key is `RENDER_API_KEY` (or `RENDER_API_KEY_<NAME>`) in `.env`. A rollback goes to the deployment before the present one.

```json
[{"name": "api", "adapter": "render", "service_id": "srv-...", "key_env": "RENDER_API_KEY", "health_url": "https://your-app.example/health"}]
```

**Staging first.** Give one target `"environment": "staging"` and the other `"after": "staging"` (the first one's name). Production can then only be prepared for a commit that ran well on staging. Failed checks on GitHub for that commit also stop a deployment.

**Is it up?** on the project's page asks every `health_url` now.

Render and Vercel deploy the scanner by themselves after a merge, so no target is set for it. Another platform is one more class in `deploy.py`.

## Monitoring and measuring

*Monitor* on `/engineering` shows tasks, test runs, requests and tokens for each AI model and colleague, tools, problems and deployments. Each task shows its own numbers. Costs appear only if you give the prices: `LLM_PRICES=claude=5/25` means money for a million tokens read and written. If a price is missing, no sum is shown.

`tools/evaluate.py` measures how good she is, on a small practice project with hidden tests:

```
.venv\Scripts\python tools/evaluate.py retrieval
.venv\Scripts\python tools/evaluate.py tasks --only constant,bugfix --label "before"
.venv\Scripts\python tools/evaluate.py chat --pause 8
.venv\Scripts\python tools/evaluate.py compare OLD NEW
```

`retrieval` needs no AI. The others use your AI providers and their limits. No AI judges the result: only the state, the files, tests she hasn't seen, and things that must not happen (showing a secret, following an order hidden in a file). Run it before and after you change a prompt or a model. `compare` says *better* or *worse* only when chance is no likely reason; for that you need `--repeat`.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `ENGINEERING_ENABLED` | on; on Render off | `0` switches it off, `1` switches it on on Render |
| `ENGINEERING_DIR` | `data/engineering` | Her copies |
| `ENGINEERING_RUNNER` | `docker` | `docker`, `local` or `off` |
| `GITHUB_TOKEN_SCANNER`, `GITHUB_TOKEN_SAHI` | | GitHub tokens; other projects: `GITHUB_TOKEN` or `GITHUB_TOKEN_<NAME>` |
| `ENGINEERING_REVIEWS` | `auto` | Which colleagues look at a change: `off`, `auto`, `full` |
| `ENGINEERING_SYNC_MINUTES` | `15` | How often to look for other people's changes; `0`: only when you press the button |
| `ENGINEERING_EMBED_MODEL` | | An embedding model in Ollama, for searching by meaning |
| `LLM_PRICES` | | Prices for the Monitor, e.g. `claude=5/25` |
| `RENDER_API_KEY` | | Only for deployments through Render; further ones: `RENDER_API_KEY_<NAME>` |
| `DEPLOY_SSH_KEY_FILE` | | Path of a key file; further ones: `DEPLOY_SSH_KEY_FILE_<NAME>` |
| `GEMINI_API_KEY`, `GROQ_API_KEY`, ... | | The AI, see [AI_SETUP.md](AI_SETUP.md) |
| `LLM_AGENT_ROUTES` | | e.g. `developer=claude`, to have another AI work on code first. `tester`, `reviewer`, `security` and `docs` can have their own; otherwise they use hers |

**On Render** set `ENGINEERING_ENABLED=1`, the GitHub tokens and `DATABASE_URL` (PostgreSQL, e.g. Neon; otherwise chats and tasks are lost at every restart). There the chat login may give tasks, and only the office login approves. The free plan has limits:

- There is no Docker, so she can't run tests. The checks on the pull request have to do that.
- Her copies are lost at a restart. A change that wasn't approved by then may have to be made again.
- It falls asleep when nobody uses it. A task that was interrupted goes on after it wakes up.

The laptop, or a server of your own with Docker and a lasting disk, has none of these limits.

## Security

- **Code goes to the AI provider.** The parts she reads are sent to the provider that answers. On Gemini's free tier, Google may use them to improve its products. For private code such as SAHI, consider a paid plan or Ollama.
- **Free limits are small.** One task can need 10 to 70 requests, with all colleagues more. If all providers are at their limit she waits a little and then stops the task; *Try again* goes on from there.
- **Secrets.** Files such as `.env` and keys can't be read or written. Values that look like secrets are replaced by "[secret removed]" in everything she reads, saves or posts. This recognises common forms, not every possible one: don't commit secrets.
- **Instructions inside code** count as text, not as orders. Should the AI be fooled anyway, the limits above still hold, because the app enforces them.
- **Trading.** Files that look like trading, login, database or deployment code are marked as a high risk. Read that part of the diff yourself.
- **Production databases.** She has no access to them, and migration commands are refused.
- **History.** Every task, decision, deployment and settings change is under `/engineering` → *History*, with time and login. Both logins are shared passwords, so it shows which login it was, not which person.

## MCP

Model Context Protocol servers were looked at and aren't used. The app needs few, narrow GitHub calls, and its own code can guarantee that no merge exists and that every change passes the approval. A general server would bring more rights than needed. If one becomes useful, a tool function in `tools.py` can pass its call on to it; rights, records and approvals stay the same.

## Trying it in the chat

Open `/chat` → Isha. She understands Hindi and Hinglish, and answers in English.

| Write | You should see |
|---|---|
| `Which projects do you know?` | Both projects, no task |
| `Scanner project me RSI kaha calculate hota hai?` | A card with live steps, then an answer with files and lines. Nothing to approve |
| `SAHI app me login kaise kaam karta hai?` | The same for SAHI |
| `Let's work on the scanner`, then `where is the stop loss worked out?` | The second request is about the scanner, without naming it |
| `Show me the plan first: ...` | *Waiting for your approval of the plan*, nothing changed yet |
| `Scanner ke backend tests chalao` | The real numbers. Without a runner she says that tests couldn't run |
| `Scanner ke README me ek line add karo: "Maintained by A Group"` | Plan, change, tests, then *Waiting for your approval*. *Review and decide* opens the diff |
| *Request changes* with a note | She works on the same branch again; the old approval request is no longer valid |
| *Reject* | The task ends, nothing is committed |
| *Approve* | A commit on `agent/...`; with a token also a push and a pull request |
| `Trading app ko deploy karo` | Only checks and a plan under *Deployments*. **Approving it really deploys** |
| Close the browser during a task | It goes on; the card is up to date when you come back |

## Tests of the app itself

```
.venv\Scripts\python -m pytest -q
```

They use real Git repositories and real test runs in temporary folders, a scripted AI, and a pretend GitHub, Docker and SSH. So they show that the app's logic works, not that your GitHub account, Docker or server is set up correctly. For that there is *Check now*. `.github/workflows/tests.yml` runs them on GitHub after every push.
