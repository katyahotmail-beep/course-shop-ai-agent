import json
import tempfile
from pathlib import Path
import mlflow.pyfunc
import pandas as pd


class AgentReleaseModel(mlflow.pyfunc.PythonModel):
    def load_context(self, context):
        self.root = Path(context.artifacts["bundle"])
        self.manifest = json.loads((self.root / "manifest.json").read_text(encoding="utf-8"))

    def predict(self, context, model_input, params=None):
        from app.config import Settings
        from app.agent import Agent
        from app.provider import QwenClient
        from app.store import Shop

        settings = Settings.from_env(self.manifest["profile"], root=self.root, honor_release=False)
        for name, value in self.manifest["version"]["generation"].items():
            if getattr(settings, name) != value:
                raise ValueError("Generation configuration differs from registered release")
        if (
            settings.model != self.manifest["version"]["model"]
            or settings.model_revision != self.manifest["version"]["model_revision"]
        ):
            raise ValueError("Model differs from registered release")
        output = []
        for text in model_input["text"]:
            with tempfile.TemporaryDirectory() as temporary_directory:
                shop = Shop(
                    Path(temporary_directory) / "shop.sqlite", self.root / "shop" / "shop.sql"
                )
                response = Agent(settings, QwenClient(settings), shop).ask(None, text)
                output.append(
                    {
                        "code": response["code"],
                        "answer": response["answer"],
                        "version": self.manifest["profile"],
                    }
                )
        return pd.DataFrame(output)
