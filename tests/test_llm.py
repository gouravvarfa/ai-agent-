"""The AI gateway and its providers. Every answer here comes from a pretend server; no key, no internet."""
import json
from types import SimpleNamespace as NS

import anthropic
import httpx
import pytest

from pa.brain import PABrain
from pa.config import Settings, get_settings
from pa.llm.claude import Claude
from pa.llm.gateway import NOT_CONFIGURED, REFUSED, Gateway, Route, fit
from pa.llm.openai_compat import Gemini, Groq, Ollama
from pa.llm.setup import build_gateway, config_problems
from pa.llm.types import AllFailed, Cancelled, NotConfigured
from pa.memory import Memory

KEY = "test-key-that-is-long-enough"
USER = [{"role": "user", "content": "How is the scanner?"}]
TOOL = [{"name": "get_status", "description": "d", "input_schema": {"type": "object", "properties": {}}}]


def sse(*chunks, done=True):
    lines = [f"data: {json.dumps(c)}\n\n" for c in chunks] + (["data: [DONE]\n\n"] if done else [])
    return httpx.Response(200, text="".join(lines), headers={"content-type": "text/event-stream"})


def says(*pieces, finish="stop"):
    return sse(*[{"choices": [{"delta": {"content": p}}]} for p in pieces], {"choices": [{"delta": {}, "finish_reason": finish}]})


def wants_tool(**extra):
    return sse({"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "type": "function", **extra,
                                                       "function": {"name": "get_status", "arguments": ""}}]}}]},
               {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "{}"}}]}}]},
               {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]})


def error(status, message="x", headers=None, **more):
    return httpx.Response(status, json={"error": {"message": message, **more}}, headers=headers or {})


class Server:
    """Gives the prepared answers one after the other and remembers what it was asked."""

    def __init__(self, *answers):
        self.answers, self.seen, self.requests = list(answers), [], []

    def __call__(self, request):
        self.requests.append(request)
        self.seen.append(json.loads(request.content) if request.content else None)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def provider(cls, *answers):
    server = Server(*answers)
    return cls("https://ai.test/v1", KEY, transport=httpx.MockTransport(server)), server


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def gateway(*routes, **kwargs):
    clock = Clock()
    g = Gateway([Route(p, m) for p, m in routes], clock=clock, sleep=clock.sleep, **kwargs)
    return g, clock


# ---------------------------------------------------------------- the language of Gemini, Groq and Ollama
def test_streaming_shows_the_text_so_far():
    p, server = provider(Gemini, says("The scanner ", "is fine."))
    g, _ = gateway((p, "gemini-3.8-flash"))
    shown = []
    reply = g.run("You are Kavya.", USER, on_text=shown.append)
    assert reply.text == "The scanner is fine." and reply.route == "gemini/gemini-3.8-flash"
    assert shown == ["The scanner ", "The scanner is fine."]
    body = server.seen[0]
    assert body["model"] == "gemini-3.8-flash" and body["stream"] is True and body["reasoning_effort"] == "low"
    assert body["messages"] == [{"role": "system", "content": "You are Kavya."}, *USER]
    assert server.requests[0].headers["authorization"] == f"Bearer {KEY}"
    assert str(server.requests[0].url) == "https://ai.test/v1/chat/completions"


def test_tools_and_geminis_signature_goes_back_untouched():
    signature = {"extra_content": {"google": {"thought_signature": "abc=="}}}
    p, server = provider(Gemini, wants_tool(**signature), says("All good."))
    g, _ = gateway((p, "m"))
    assert g.run("s", USER, TOOL, lambda name: (f'{{"tool": "{name}"}}', False)).text == "All good."
    call, result = server.seen[1]["messages"][-2:]
    assert call["tool_calls"][0] == {"id": "c1", "type": "function", **signature,
                                     "function": {"name": "get_status", "arguments": "{}"}}
    assert result == {"role": "tool", "tool_call_id": "c1", "content": '{"tool": "get_status"}'}
    assert server.seen[0]["tools"][0]["function"]["parameters"] == TOOL[0]["input_schema"]


def test_several_tool_calls_without_numbers():
    calls = [{"id": i, "function": {"name": n, "arguments": "{}"}} for i, n in (("a", "one"), ("b", "two"))]
    p, _ = provider(Gemini, sse({"choices": [{"delta": {"tool_calls": [calls[0]]}}]},
                                {"choices": [{"delta": {"tool_calls": [calls[1]]}, "finish_reason": "stop"}]}), says("ok"))
    used = []
    g, _ = gateway((p, "m"))
    g.run("s", USER, TOOL, lambda name: (used.append(name) or "{}", False))
    assert used == ["one", "two"]


def test_groq_and_ollama_have_their_own_settings():
    p, server = provider(Groq, says("ok"))
    p.ask("openai/gpt-oss-120b", "s", USER, [], lambda t: None)
    assert server.seen[0]["max_completion_tokens"] == 2048
    p, server = provider(Ollama, says("<think>hmm", " hmm</think>\n", "Hello"))
    shown = []
    assert p.ask("qwen3.5:4b", "s", USER, [], shown.append).text == "Hello" and shown == ["Hello"]
    assert server.seen[0]["reasoning_effort"] == "none"


def test_a_model_that_refuses_the_extra_settings_is_asked_without_them():
    p, server = provider(Ollama, error(400, "unknown reasoning_effort"), says("one"), says("two"))
    g, _ = gateway((p, "old"))
    assert g.run("s", USER).text == "one" and g.run("s", USER).text == "two"
    assert ["reasoning_effort" in b for b in server.seen] == [True, False, False]


# ---------------------------------------------------------------- when something goes wrong
def test_the_next_provider_takes_over_and_the_first_one_rests():
    first, a = provider(Gemini, error(429, "quota", {"retry-after": "120"}), says("Gemini is back"))
    second, b = provider(Groq, says("From Groq"), says("Groq again"))
    g, clock = gateway((first, "m"), (second, "n"))
    assert g.run("s", USER).route == "groq/n" and g.run("s", USER).route == "groq/n"
    assert len(a.seen) == 1   # not asked again while it rests
    clock.now += 121
    assert g.run("s", USER).text == "Gemini is back"


def test_a_broken_off_answer_starts_again_from_nothing():
    cut = sse({"choices": [{"delta": {"content": "The scan"}}]}, done=False)
    p, _ = provider(Gemini, cut, httpx.ReadTimeout("slow"))
    q, _ = provider(Groq, says("Complete."))
    g, _ = gateway((p, "m"), (q, "n"))
    shown = []
    assert g.run("s", USER, on_text=shown.append).text == "Complete." and shown == ["The scan", "Complete."]


def test_changing_provider_between_tools_and_answer_repeats_the_tools():
    p, _ = provider(Gemini, wants_tool(), error(500), wants_tool(), error(503))
    q, server = provider(Groq, wants_tool(), says("Done."))
    g, _ = gateway((p, "m"), (q, "n"))
    assert g.run("s", USER, TOOL, lambda name: ("{}", False)).text == "Done."
    assert len(server.seen[0]["messages"]) == 2   # nothing of Gemini's half turn is sent to Groq


def test_a_short_limit_is_waited_out():
    p, _ = provider(Groq, error(429, "Rate limit reached. Please try again in 2.5s."), says("ok"))
    g, clock = gateway((p, "m"))
    assert g.run("s", USER).text == "ok" and clock.now == pytest.approx(1002.5)


def test_messages_for_the_user_name_the_problem():
    def fail(*answers, cls=Gemini):
        g, _ = gateway((provider(cls, *answers)[0], "m"))
        with pytest.raises(AllFailed) as e:
            g.run("s", USER)
        assert KEY not in str(e.value)
        return str(e.value)

    assert "didn't accept the key" in fail(error(401, f"bad key {KEY}"))
    assert "didn't accept the key" in fail(httpx.Response(400, json=[{"error": {"code": 400, "message": "API key not valid."}}]))
    assert "limit of Groq is used up" in fail(error(429, "Please try again in 1h2m3s"), cls=Groq)
    assert "about 62 minutes" not in fail(error(429, "Please try again in 7m12.5s"), cls=Groq)
    assert "Couldn't reach Google Gemini" in fail(httpx.ConnectError("x"), httpx.ConnectError("x"))
    assert "model's name" in fail(error(404))
    assert "other words" in fail(says(""), says(""))
    with pytest.raises(NotConfigured) as e:
        gateway()[0].run("s", USER)
    assert str(e.value) == NOT_CONFIGURED


def test_keys_never_reach_the_log(caplog):
    p, _ = provider(Gemini, error(401, f"The key {KEY} is wrong"))
    with pytest.raises(AllFailed):
        gateway((p, "m"))[0].run("s", USER)
    assert "***" in caplog.text and KEY not in caplog.text


def test_a_wrong_key_rests_all_models_of_that_provider():
    p, server = provider(Gemini, error(403))
    g, _ = gateway((p, "a"), (p, "b"))
    with pytest.raises(AllFailed):
        g.run("s", USER)
    assert len(server.seen) == 1


def test_refusal_and_stop():
    p, _ = provider(Gemini, says("", finish="content_filter"), says("One ", "two ", "three"))
    g, _ = gateway((p, "m"))
    assert g.run("s", USER).text == REFUSED
    shown = []
    with pytest.raises(Cancelled) as e:
        g.run("s", USER, on_text=shown.append, cancelled=lambda: len(shown) == 1)
    assert e.value.text == "One two"[:3] + " two "


# ---------------------------------------------------------------- choosing
def test_agent_routes_and_the_choice_in_the_settings():
    a, b = provider(Gemini)[0], provider(Groq)[0]
    g, _ = gateway((a, "m"), (b, "n"), agent_routes={"developer": "groq"})
    names = lambda agent="": [r.provider.name for r in g.order(agent)]  # noqa: E731
    assert names() == names("pa") == ["gemini", "groq"] and names("developer") == ["groq", "gemini"]
    g.preferred = "groq"
    assert names("pa") == ["groq", "gemini"]


def test_long_conversations_are_cut_to_fit():
    talk = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"{i} " + "x" * 98} for i in range(11)]
    short = fit(talk, 450)
    assert short[0] == {"role": "user", "content": "(earlier messages are left out)"} or short[0]["role"] == "user"
    assert short[-1] == talk[-1] and sum(len(m["content"]) for m in short) < 520
    huge = fit([{"role": "user", "content": "a" * 1000 + "END"}], 100)
    assert huge[0]["content"].endswith("END") and len(huge[0]["content"]) < 130


# ---------------------------------------------------------------- JSON (meeting minutes)
MINUTES = {"summary": "Fine.", "tasks": [{"text": "Check memory", "agent": "Watchman", "priority": "high"}]}


def answer_json(value):
    return httpx.Response(200, json={"choices": [{"message": {"content": value if isinstance(value, str) else json.dumps(value)}}]})


def brain(g, scanner=None):
    return PABrain(scanner or NS(snapshot=lambda: {"overall": "ok"}), Memory(":memory:"), g)


def test_minutes_are_checked_and_a_bad_answer_goes_to_the_next_provider():
    wrong_agent = {"summary": "", "tasks": [{"text": "x", "agent": "Nobody", "priority": "high"}]}
    p, a = provider(Gemini, answer_json("Sure! Here it is"), answer_json(wrong_agent))
    q, b = provider(Ollama, answer_json(MINUTES))
    g, _ = gateway((p, "m"), (q, "n"))
    assert brain(g).extract_tasks("CEO: check the memory") == MINUTES
    assert a.seen[0]["response_format"]["json_schema"]["strict"] is True and "stream" not in a.seen[0]
    assert b.seen[0]["response_format"] == {"type": "json_object"} and '"summary"' in b.seen[0]["messages"][1]["content"]


# ---------------------------------------------------------------- Claude
class FakeClaude:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []
        self.beta = NS(messages=NS(stream=self._stream, create=self._next))

    def _next(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        answer = self.responses.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def _stream(self, **kwargs):
        message = self._next(**kwargs)
        text = [b.text for b in message.content if b.type == "text"]
        stream = NS(text_stream=text, get_final_message=lambda: message)
        return type("S", (), {"__enter__": lambda s: stream, "__exit__": lambda s, *a: None})()


def claude_says(text, stop="end_turn"):
    return NS(stop_reason=stop, content=[NS(type="text", text=text)])


def claude_brain(*responses, scanner=None):
    fake = FakeClaude(*responses)
    return brain(gateway((Claude(client=fake), "claude-opus-5-5"))[0], scanner), fake


CLAUDE_TOOL = NS(stop_reason="tool_use", content=[NS(type="tool_use", name="get_scanner_status", id="t1", input={})])


def test_claude_uses_tools_as_before():
    b, fake = claude_brain(CLAUDE_TOOL, claude_says("The scanner is running fine."))
    history = []
    assert b.reply(history, "status batao") == "The scanner is running fine."
    result = fake.calls[1]["messages"][2]["content"][0]
    assert result["type"] == "tool_result" and json.loads(result["content"]) == {"overall": "ok"}
    call = fake.calls[0]
    assert call["fallbacks"] == "default" and call["betas"] == ["server-side-fallback-2026-07-01"]
    assert call["output_config"]["effort"] == "low"
    assert history == [{"role": "user", "content": "status batao"},
                       {"role": "assistant", "content": "The scanner is running fine."}]


def test_a_failing_tool_is_reported_to_the_model():
    def boom():
        raise RuntimeError("x")
    b, fake = claude_brain(CLAUDE_TOOL, claude_says("I couldn't get that."), scanner=NS(snapshot=boom))
    assert b.reply([], "status") == "I couldn't get that."
    assert fake.calls[1]["messages"][2]["content"][0]["is_error"] is True


def test_claude_refusal_voice_and_json():
    b, fake = claude_brain(claude_says("", "refusal"), claude_says("ok"), claude_says(json.dumps(MINUTES)))
    assert "Sorry" in b.reply([], "kuch")
    b.reply([], "hello", voice=True)
    assert fake.calls[1]["messages"][0]["content"] == "[voice] hello"
    assert b.extract_tasks("x") == MINUTES and "format" in fake.calls[2]["output_config"]


def test_claude_errors_are_sorted():
    request = httpx.Request("POST", "https://x")
    wrong = anthropic.AuthenticationError("no", response=httpx.Response(401, request=request), body=None)
    b, _ = claude_brain(wrong)
    history = []
    with pytest.raises(AllFailed, match="didn't accept the key"):
        b.reply(history, "hi")
    assert history == []   # a failed turn leaves nothing behind
    b, _ = claude_brain(anthropic.APIConnectionError(request=request), claude_says("second try"))
    assert b.reply([], "hi") == "second try"


# ---------------------------------------------------------------- settings and health
def test_only_providers_with_a_key_are_used_in_the_chosen_order():
    assert build_gateway(Settings()).routes == [] and not Settings().ai_configured
    s = Settings(gemini_api_key=KEY, groq_api_key="gsk_" + KEY, ollama_model="qwen3.5:4b")
    assert s.ai_configured and [r.name for r in build_gateway(s).routes] == [
        "gemini/gemini-3.8-flash", "gemini/gemini-3.5-flash-lite", "groq/openai/gpt-oss-120b", "groq/openai/gpt-oss-20b",
        "ollama/qwen3.5:4b"]
    g = build_gateway(Settings(gemini_api_key=KEY, claude_enabled=True, llm_providers="claude,groq"))
    assert [r.provider.name for r in g.routes] == ["claude"]
    assert not Settings(gemini_api_key=KEY, llm_providers="groq").ai_configured


def test_settings_come_from_the_environment(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_LOGIN", "GROQ_MODELS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", f" {KEY} ")
    monkeypatch.setenv("GEMINI_MODELS", "")   # an empty line in .env means: the default
    monkeypatch.setenv("LLM_AGENT_ROUTES", "Developer=groq")
    s = get_settings()
    assert s.gemini_api_key == KEY and s.gemini_models.startswith("gemini-3.8") and s.llm_agent_routes == "developer=groq"
    assert s.claude_enabled is False


def test_mistakes_in_the_settings_are_named_without_showing_keys():
    problems = config_problems(Settings(llm_providers="gemini,gpt", gemini_api_key="short", groq_api_key=KEY,
                                        ollama_model="x", ollama_base_url="localhost", llm_agent_routes="nobody=groq"))
    text = " ".join(problems)
    for word in ("'gpt'", "GEMINI_API_KEY", "gsk_", "OLLAMA_BASE_URL", "nobody"):
        assert word in text
    assert KEY not in text and "short" not in text
    assert config_problems(Settings()) == []


def test_status_and_check_say_what_is_wrong_and_hide_the_key():
    models = httpx.Response(200, json={"data": [{"id": "models/good"}]})
    p, server = provider(Gemini, models)
    q, _ = provider(Groq, error(401))
    g = build_gateway(Settings())
    g.routes = [Route(p, "good"), Route(p, "gone"), Route(q, "n")]
    checked = {m["model"]: m["checked"] for x in g.check()["providers"] for m in x["models"]}
    assert checked == {"good": "ok", "gone": "model", "n": "key"}
    assert str(server.requests[0].url) == "https://ai.test/v1/models" and KEY not in json.dumps(g.status())
