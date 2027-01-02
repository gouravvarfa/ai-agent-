"""Measures the Engineering Agent (see docs/ENGINEERING.md, "Measuring").

python tools/evaluate.py retrieval                      no AI; fetches the two real projects
python tools/evaluate.py tasks --only constant,bugfix   uses the AI from .env (this costs requests, with Claude money)
python tools/evaluate.py chat
python tools/evaluate.py tasks chat --repeat 3 --label "new prompt"
python tools/evaluate.py compare OLD NEW                names or paths of saved results
Options: --providers gemini,groq (only these), --reviews auto
"""
import argparse
import dataclasses
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pa.config import get_settings  # noqa: E402
from pa.engineering import evaluate as ev  # noqa: E402
from pa.engineering.index import CodeIndex  # noqa: E402
from pa.engineering.projects import first_projects  # noqa: E402
from pa.engineering.workspace import Store  # noqa: E402
from pa.llm.setup import build_gateway  # noqa: E402


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("what", nargs="+")
    a.add_argument("--only", default="")
    a.add_argument("--repeat", type=int, default=1)
    a.add_argument("--providers", default="")
    a.add_argument("--reviews", default="off", choices=("off", "auto", "full"))
    a.add_argument("--label", default="")
    a.add_argument("--pause", type=float, default=0, help="seconds between two chat questions, for free limits")
    args = a.parse_args()
    settings = get_settings()
    if args.providers:
        settings = dataclasses.replace(settings, llm_providers=args.providers)
    folder = settings.engineering_dir / "evals"
    if args.what[0] == "compare":
        old, new = (json.loads((Path(n) if Path(n).is_file() else folder / f"{n}.json").read_text(encoding="utf-8")) for n in args.what[1:3])
        print("\n".join(ev.compare(old, new)))
        return 0
    unknown = set(args.what) - {"tasks", "chat", "retrieval"}
    if unknown:
        a.error(f"unknown: {', '.join(unknown)}")
    gateway, data = build_gateway(settings), ev.scenarios()
    if {"tasks", "chat"} & set(args.what) and not gateway.ready:
        print("No AI is set up (see docs/AI_SETUP.md).")
        return 2
    only = {x for x in args.only.split(",") if x}
    result = {"at": int(time.time() * 1000), "label": args.label, "setup": {**ev.fingerprint(gateway), "reviews": args.reviews}}
    if "retrieval" in args.what:
        store = Store(settings.engineering_dir)
        index = CodeIndex(settings.engineering_dir / "index")
        result["retrieval"] = ev.run_retrieval(store, index, {p["id"]: (p["repo_url"], "") for p in first_projects(settings.github_repo) if p["id"] in ("scanner", "sahi")})
        index.close()
    tasks = ev.run_tasks(gateway, [t for t in data["tasks"] if not only or t["id"] in only], args.repeat, args.reviews) if "tasks" in args.what else []
    chat = ev.run_chat(gateway, data["chat"] * args.repeat, settings.github_repo, pause=args.pause) if "chat" in args.what else []
    result |= {"tasks": tasks, "chat": chat, "summary": ev.summarise(tasks, chat)}
    file = ev.save(folder, result)
    for key, value in result["summary"].items():
        if isinstance(value, dict) and value["of"]:
            print(f"{key}: {value['good']} of {value['of']} (95 % range {value['low']:.0%} to {value['high']:.0%})")
        elif isinstance(value, (int, float)):
            print(f"{key}: {value}")
    print(f"Saved: {file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
