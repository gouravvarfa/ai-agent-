"""Turns text into numbers that are close when the meaning is close, with a model on this computer (Ollama).

Optional. Nothing is ever sent to a company for this, and without it searching works by words and names alone.
"""
from __future__ import annotations

import logging
import time
from array import array
from math import sqrt

import httpx

log = logging.getLogger(__name__)
REST = 300   # seconds without another try after a failure: a search must not wait for a program that isn't running


class Ollama:
    def __init__(self, base_url: str, model: str, transport: httpx.BaseTransport | None = None):
        self.model = model
        self.http = httpx.Client(base_url=base_url.rstrip("/").removesuffix("/v1") + "/", transport=transport, timeout=httpx.Timeout(120, connect=2))
        self._rest_until, self.problem = 0.0, ""

    def vectors(self, texts: list[str], query: bool = False) -> list[array] | None:
        """One vector of length 1 for each text, or None when that isn't possible right now."""
        if time.monotonic() < self._rest_until:
            return None
        if "nomic" in self.model:   # this model was trained with these words in front
            texts = [("search_query: " if query else "search_document: ") + t for t in texts]
        try:
            response = self.http.post("api/embed", json={"model": self.model, "input": texts, "truncate": True})
            response.raise_for_status()
            found = response.json()["embeddings"]
            if len(found) != len(texts):
                raise ValueError("not one vector for each text")
            self.problem = ""
            return [_even(v) for v in found]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            self.problem = f"{self.model} didn't answer ({type(exc).__name__})"
            self._rest_until = time.monotonic() + REST
            log.warning("embeddings: %s; searching goes on with words and names", self.problem)
            return None


def _even(v: list[float]) -> array:
    size = sqrt(sum(x * x for x in v)) or 1.0
    return array("f", (x / size for x in v))
