"""Поиск по неизменённым заголовкам магазина. Ответ всегда состоит из текста источника."""

import re
from app.store import result

# Порядок соответствует заголовкам выданных документов.
SECTIONS = {
    "rules.md": ["identity", "refund", "certificate", "restrictions"],
    "courses.md": [
        "structure",
        "python",
        "sql",
        "docker",
        "ml",
        "git",
        "statistics",
        "agents",
        "linux",
        "advanced",
        "llm",
    ],
}

HINTS = [
    ("restrictions", r"скидк|перен[ое]|передать|снизить цену|другого покупател"),
    ("certificate", r"сертификат|диплом"),
    ("identity", r"идентифи|покупателя узна|чужи|электронн.*почт|email"),
    ("refund", r"возвр|верну|деньг|поступ.*карт"),
    ("structure", r"запис|видеолекц|длится каждый|домашн|прогресс|доступ.*лекц|сколько недель"),
    ("advanced", r"продвинут|advanced"),
    ("llm", r"llm|ллм"),
    ("agents", r"агент"),
    ("statistics", r"статистик"),
    ("docker", r"docker|kubernetes|докер|кубер"),
    ("python", r"python|питон|пайтон|pandas"),
    ("sql", r"\bsql\b|postgres|оконн.*функц"),
    ("linux", r"linux|линукс"),
    ("git", r"\bgit\b|гит\b"),
    ("ml", r"машинн.*обуч|\bml\b"),
]


def topic(text):
    return next((k for k, p in HINTS if re.search(p, text.lower())), None)


class Corpus:
    def __init__(self, root):
        self.docs = {}
        for file, ids in SECTIONS.items():
            chunks = re.split(
                r"^## +", (root / "shop" / file).read_text(encoding="utf-8"), flags=re.M
            )[1:]
            for key, chunk in zip(ids, chunks, strict=True):
                self.docs[key] = (file, chunk.strip())

    @classmethod
    def load(cls, root):
        return cls(root)

    def search(self, query, original, prefer):
        k = topic(original) if prefer else topic(query)
        k = k or topic(query)
        if not k or re.search(
            r"мобильн|ios|ваканс|приложени|рассроч|промокод|телефон|адрес офиса|бесплатн.*пробн",
            original.lower(),
        ):
            return result(
                "doc_not_found", "В материалах нет ответа. Напишите на support@example.com"
            )
        source, chunk = self.docs[k]
        return result("doc_answer", chunk, source=source, citations=[k])
