"""Looks up the libraries of a project in OSV, the open database of known weaknesses (osv.dev, run by Google).

What is sent: names and version numbers of public packages. Nothing of the code, and nothing about whose project it is.
It runs in the app itself; the sandbox for tests stays without a network.
"""
from __future__ import annotations

import json
import re
from typing import Any

import httpx

from .errors import EngineeringError
from .tools import MANIFEST
from .workspace import Workspace

API = "https://api.osv.dev/v1"
PINNED = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*==\s*([A-Za-z0-9.!+_-]+)")
LOOSE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*(?:[<>~!=;]|$)")
LEVEL = {"CRITICAL": "high", "HIGH": "high", "MODERATE": "medium", "MEDIUM": "medium", "LOW": "low"}
MAX_DETAILS = 60
Package = tuple[str, str, str]   # ecosystem, name, version


def manifest(path: str) -> bool:
    return bool(MANIFEST.search(path)) or path.endswith("package-lock.json") or bool(re.search(r"(^|/)requirements[^/]*\.lock$", path))


def read_packages(path: str, text: str) -> tuple[set[Package], set[str]]:
    """(packages with an exact version, names without one)."""
    exact: set[Package] = set()
    loose: set[str] = set()
    if path.endswith("package-lock.json"):
        try:
            entries = json.loads(text).get("packages", {})
        except (ValueError, AttributeError):
            return exact, loose
        for where, about in entries.items():
            name = about.get("name") or where.rpartition("node_modules/")[2]
            if where and about.get("version") and not about.get("link"):
                exact.add(("npm", name, about["version"]))
    elif not path.endswith((".toml", ".json")):
        for line in text.splitlines():
            line = line.strip()
            if m := PINNED.match(line):
                exact.add(("PyPI", m[1].lower().replace("_", "-"), m[2]))
            elif (m := LOOSE.match(line.split("#")[0].strip())) and not line.startswith("-"):
                loose.add(m[1].lower().replace("_", "-"))
    return exact, loose


def collect(files: dict[str, str]) -> tuple[set[Package], set[str]]:
    exact: set[Package] = set()
    loose: set[str] = set()
    for path, text in files.items():
        more, open_ones = read_packages(path, text)
        exact, loose = exact | more, loose | open_ones
    return exact, loose - {name for _, name, _ in exact}


def _ask(http: httpx.Client, method: str, path: str, **kwargs: Any) -> dict:
    try:
        r = http.request(method, API + path, **kwargs)
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise EngineeringError(f"The database of known weaknesses (osv.dev) can't be reached ({type(exc).__name__}).", 502) from None


def look_up(packages: set[Package], http: httpx.Client) -> list[dict]:
    found, details, every = [], {}, sorted(packages)
    for i in range(0, len(every), 500):
        batch = every[i:i + 500]
        answer = _ask(http, "POST", "/querybatch", json={"queries": [{"package": {"ecosystem": e, "name": n}, "version": v} for e, n, v in batch]})
        results = answer.get("results", [])
        if len(results) != len(batch):
            raise EngineeringError("The database of known weaknesses gave an incomplete answer.", 502)
        for package, result in zip(batch, results):
            for v in result.get("vulns", []):
                found.append((package, v["id"]))
    for vuln_id in list(dict.fromkeys(i for _, i in found))[:MAX_DETAILS]:
        details[vuln_id] = _ask(http, "GET", f"/vulns/{vuln_id}")
    out, seen = [], set()
    for (ecosystem, name, version), vuln_id in found:
        d = details.get(vuln_id, {})
        names = {vuln_id, *d.get("aliases", [])}
        key = (name, version, min(names))
        if key in seen:   # one weakness is often listed under two numbers
            continue
        seen.add(key)
        fixed = sorted({e["fixed"] for a in d.get("affected", []) if a.get("package", {}).get("name", "").lower().replace("_", "-") == name.lower()
                        for r in a.get("ranges", []) if r.get("type") != "GIT" for e in r.get("events", []) if "fixed" in e})
        severity = str((d.get("database_specific") or {}).get("severity", "")).upper()
        out.append({"library": name, "version": version, "ecosystem": ecosystem, "id": next((a for a in sorted(names) if a.startswith("CVE-")), vuln_id),
                    "level": LEVEL.get(severity, "medium"), "rated": severity in LEVEL, "summary": str(d.get("summary") or "")[:300], "fixed_in": fixed[:5],
                    "url": f"https://osv.dev/vulnerability/{vuln_id}"})
    return sorted(out, key=lambda v: ({"high": 0, "medium": 1, "low": 2}[v["level"]], v["library"]))


def scan(ws: Workspace, http: httpx.Client) -> dict:
    """The whole project."""
    files = {f: ws.read(f) for f in ws.files() if manifest(f)}
    exact, loose = collect(files)
    return {"checked": len(exact), "files": sorted(files), "without_version": sorted(loose), "found": look_up(exact, http) if exact else []}


def new_problems(ws: Workspace, base: str, http: httpx.Client) -> list[tuple[str, str]]:
    """Only what a change brings in."""
    now = {f: ws.read(f) for f in ws.files() if manifest(f)}
    before = {f: ws.original(base, f) for f in now}
    added = collect(now)[0] - collect(before)[0]
    loose = collect(now)[1] - collect(before)[1]
    out = [("low", f"New without an exact version, so it can't be checked: {', '.join(sorted(loose)[:8])}")] if loose else []
    if added:
        try:
            out += [(v["level"], f"{v['library']} {v['version']} has a known weakness ({v['id']}): {v['summary']}"
                     + (f" Put right in {', '.join(v['fixed_in'])}." if v["fixed_in"] else "")) for v in look_up(added, http)[:10]]
        except EngineeringError as exc:
            out.append(("low", f"The new libraries weren't checked: {exc}"))
    return out
