from dataclasses import replace
from .config import Settings, ROOT
from .main import create_app
from .local import LocalRouter


def create_demo_app():
    settings = Settings.from_env("candidate-verified", honor_release=False)
    return create_app(
        replace(
            settings,
            model="offline-router",
            model_revision="1",
            api_key="",
            db=ROOT / "runtime/demo/shop.sqlite",
            trace_file=ROOT / "runtime/demo/log.jsonl",
        ),
        LocalRouter(),
    )
