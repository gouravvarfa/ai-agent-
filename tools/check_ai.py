"""Is the agents' AI set up right?

    python tools/check_ai.py           looks at the settings and asks each provider for its models (free)
    python tools/check_ai.py --live    also sends one tiny question to every model, with a tool
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from pa.config import get_settings  # noqa: E402
from pa.llm.gateway import Gateway, Route  # noqa: E402
from pa.llm.setup import build_gateway, config_problems  # noqa: E402
from pa.llm.types import LLMError  # noqa: E402

RESULT = {'ok': 'works', 'key': 'the key was refused', 'limit': 'limit used up', 'down': 'not reachable',
          'model': 'the provider does not list this model'}
TOOL = [{'name': 'get_code_word', 'description': 'Returns the code word.',
         'input_schema': {'type': 'object', 'properties': {}, 'additionalProperties': False}}]


def live(route):
    """The whole way: streaming, a tool call, its result, the answer."""
    used, pieces = [], []
    reply = Gateway([Route(route.provider, route.model)]).run(
        'Answer in one short sentence.', [{'role': 'user', 'content': 'Use the tool and tell me the code word.'}],
        TOOL, lambda name: (used.append(name) or 'mango', False), pieces.append)
    if not used:
        return 'answers, but did not use the tool'
    return 'works: streaming and tools' if 'mango' in reply.text.lower() else 'odd answer: ' + reply.text[:80]


def main():
    settings = get_settings()
    problems = config_problems(settings)
    for p in problems:
        print('! ' + p)
    gateway = build_gateway(settings)
    status = gateway.check() if gateway.ready else gateway.status()
    bad = bool(problems)
    for p in status['providers']:
        if not p['configured']:
            print('- %s: not set up (%s)' % (p['label'], p['variable']))
        for m in p['models']:
            bad = bad or m['checked'] != 'ok'
            print('%s %s, %s: %s' % ('+' if m['checked'] == 'ok' else '!', p['label'], m['model'], RESULT[m['checked']]))
    if not gateway.ready:
        raise SystemExit('\n' + status['message'])
    if '--live' in sys.argv:
        print()
        for route in gateway.routes:
            try:
                said = live(route)
            except LLMError as exc:
                said, bad = 'FAILED. ' + str(exc), True
            print('%s: %s' % (route.name, said))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
