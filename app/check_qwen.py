import sys
from .config import Settings
from .provider import GenerationLimitExceeded, QwenClient, ProviderError
from .agent import parse_action


def main():
    settings = Settings.from_env(honor_release=False)
    try:
        completion = QwenClient(settings).complete(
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
            settings.model,
            "parsed action:",
            parse_action(completion.content)[0],
            "tokens:",
            completion.prompt_tokens + completion.completion_tokens,
            "estimated:",
            completion.estimated,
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
