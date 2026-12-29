"""Start the Agent Office on this computer:  .venv\\Scripts\\python run_office.py

Then open http://127.0.0.1:8000 in Chrome or Edge. Without APP_PIN in .env
only this computer can open it.
"""
from __future__ import annotations

import logging
import sys

import uvicorn


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    print("Agent Office chalu ho raha hai: http://127.0.0.1:8000  (band karne ke liye Ctrl+C)")
    uvicorn.run("pa.web:create_app", factory=True, host="127.0.0.1", port=8000, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
