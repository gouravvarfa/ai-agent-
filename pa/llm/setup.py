"""Builds the gateway from the settings. A provider without its key simply isn't there."""
from __future__ import annotations

import logging

from ..config import Settings
from .claude import Claude
from .gateway import Gateway, ProviderInfo, Route
from .openai_compat import Gemini, Groq, Ollama

log = logging.getLogger(__name__)
KNOWN = ("gemini", "groq", "ollama", "claude")


def names(text: str) -> list[str]:
    return list(dict.fromkeys(part.strip() for part in text.split(",") if part.strip()))


def config_problems(s: Settings) -> list[str]:
    """Mistakes in the AI settings, in words. Found without any network."""
    out = [f"LLM_PROVIDERS: '{n}' isn't known (use {', '.join(KNOWN)})" for n in names(s.llm_providers) if n not in KNOWN]
    for variable, models, key in (("GEMINI_MODELS", s.gemini_models, s.gemini_api_key),
                                  ("GROQ_MODELS", s.groq_models, s.groq_api_key)):
        if key and not names(models):
            out.append(f"{variable} is empty")
    for variable, key in (("GEMINI_API_KEY", s.gemini_api_key), ("GROQ_API_KEY", s.groq_api_key)):
        if key and (len(key) < 20 or any(c.isspace() for c in key)):
            out.append(f"{variable} doesn't look like a key")
    if s.groq_api_key and not s.groq_api_key.startswith("gsk_"):
        out.append("GROQ_API_KEY should start with 'gsk_'")
    if s.ollama_model and not s.ollama_base_url.startswith(("http://", "https://")):
        out.append("OLLAMA_BASE_URL should start with http://")
    from ..brain import ROLE_PROMPTS
    for part in filter(None, (p.strip() for p in s.llm_agent_routes.split(","))):
        agent, _, provider = (x.strip() for x in part.partition("="))
        if agent not in (*ROLE_PROMPTS, "reviewer", "security", "docs") or provider not in KNOWN:
            out.append(f"LLM_AGENT_ROUTES: '{part}' isn't right (example: developer=groq, pa=gemini)")
    return out


def build_gateway(s: Settings) -> Gateway:
    makers = {
        "gemini": (Gemini, "GEMINI_API_KEY", bool(s.gemini_api_key), names(s.gemini_models),
                   lambda: Gemini(s.gemini_base_url, s.gemini_api_key)),
        "groq": (Groq, "GROQ_API_KEY", bool(s.groq_api_key), names(s.groq_models),
                 lambda: Groq(s.groq_base_url, s.groq_api_key)),
        "ollama": (Ollama, "OLLAMA_MODEL", bool(s.ollama_model), names(s.ollama_model),
                   # quick to notice that it isn't running, patient while it loads a model
                   lambda: Ollama(s.ollama_base_url, s.ollama_api_key, connect=2, read=240)),
        "claude": (Claude, "ANTHROPIC_API_KEY", s.claude_enabled, [s.claude_model], lambda: Claude(s.claude_effort)),
    }
    routes, infos = [], []
    chosen = [n for n in names(s.llm_providers) if n in KNOWN]
    for name in chosen + [n for n in KNOWN if n not in chosen]:
        cls, variable, configured, models, make = makers[name]
        configured = configured and name in chosen
        infos.append(ProviderInfo(name, cls.label, variable, configured, tuple(models)))
        if configured:
            provider = make()
            routes += [Route(provider, model) for model in models]
    for problem in config_problems(s):
        log.warning("AI settings: %s", problem)
    pairs = (p.partition("=") for p in s.llm_agent_routes.split(",") if "=" in p)
    log.info("AI models in order: %s", ", ".join(r.name for r in routes) or "none (no key is set)")
    return Gateway(routes, infos, {a.strip(): p.strip() for a, _, p in pairs})
