"""MLflow pyfunc: versioned agent wrapper. Local inference uses a fresh fixture DB per row."""

import json
import tempfile
from pathlib import Path
import mlflow.pyfunc
import pandas as pd


class AgentReleaseModel(mlflow.pyfunc.PythonModel):
    def load_context(self, context):
        self.root = Path(context.artifacts["bundle"])
        self.manifest = json.loads(
            (self.root / "manifest.json").read_text(encoding="utf-8")
        )

    def predict(self, context, model_input, params=None):
        from app.config import Settings
        from app.agent import Agent
        from app.provider import QwenClient
        from app.store import Shop

        s = Settings.from_env(
            self.manifest["profile"], root=self.root, honor_release=False
        )
        for name, value in self.manifest["version"]["generation"].items():
            if getattr(s, name) != value:
                raise ValueError(
                    "Generation configuration differs from registered release"
                )
        if (
            s.model != self.manifest["version"]["model"]
            or s.model_revision != self.manifest["version"]["model_revision"]
        ):
            raise ValueError("Model differs from registered release")
        output = []
        for text in model_input["text"]:
            with tempfile.TemporaryDirectory() as td:
                shop = Shop(Path(td) / "shop.sqlite", self.root / "shop" / "shop.sql")
                r = Agent(s, QwenClient(s), shop).ask(None, text)
                # Wrapper is inference-only: state disposable, confirmation is a service responsibility.
                output.append(
                    {
                        "code": r["code"],
                        "answer": r["answer"],
                        "version": self.manifest["profile"],
                    }
                )
        return pd.DataFrame(output)
