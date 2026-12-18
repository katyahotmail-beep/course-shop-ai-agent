"""Real preflight for configured OpenAI-compatible local Qwen."""

import sys
from .config import Settings
from .provider import GenerationLimitExceeded, QwenClient, ProviderError
from .agent import parse_action


def main():
    s = Settings.from_env(honor_release=False)
    try:
        c = QwenClient(s).complete(
            [
                {
                    "role": "system",
                    "content": 'Return only JSON {"action":"get_order"}.',
                },
                {"role": "user", "content": "Output the requested JSON."},
            ]
        )
        print(
            "Model:",
            s.model,
            "parsed action:",
            parse_action(c.content)[0],
            "tokens:",
            c.prompt_tokens + c.completion_tokens,
            "estimated:",
            c.estimated,
        )
    except GenerationLimitExceeded:
        print("generation_limit: проверьте QWEN_MAX_TOKENS", file=sys.stderr)
        return 1
    except (ProviderError, ValueError):
        print(
            "Preflight failed: verify that Qwen is running, its exact served model ID, /v1 URL and JSON output.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
