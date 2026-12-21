"""Поиск по неизменённым заголовкам магазина. Извлечение запрошенных пунктов с указанием источника."""

import re
from decimal import Decimal
from .store import result
from .policy import POLICY, certificate_rule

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

COURSE_HINTS = [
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

# Даты и стоимость находятся в общих строках с другими полями.
FIELDS = {
    "Старт": r"старт|начал[оа]|начина(?!ющ)|начн|с какого (?:числа|дня)|перв(?:ый урок|ое занятие|ая лекция)",
    "Окончание": r"окончан|законч|заверш|конец|до какого числа|заканч|финиш|последн(?:ий урок|ее занятие)",
    "Цена": r"\bцен[ауы]|стоимост|\bстоит|\bстоят|поч[её]м|сколько.*(?:заплатить|платить|денег)|обойд[её]тся|ценник|какая плата",
    "Нагрузка": r"нагрузк|час[ао]?в? в неделю|часов|сколько времени.*(?:недел|еженедел)|времени.*уделять",
    "Преподаватель": r"препода|кто.*вед[её]т|лектор|учитель|кто.*(?:читает|обучает|проводит|препод|будет вести)|имя педагога",
    "Для кого": r"для кого|кому|подойд|аудитори|нович|начинающ|без опыта|рассчитан|подходит",
    "Нужно заранее": r"заранее|предварительн|требован|знать|подготовк|нужен ли опыт|необходим.*опыт|уметь|входн.*знани",
    "Программа": r"программ[аеуы]|изуч|проходят|темы|чему|содержан|науч|разбира|входит в курс|разбер[её]м|рассматрива|охватыва|будем проходить",
}
SPECIAL = (
    (
        r"оборудован|компьютер|видеокарт|памяти|gpu|железо|техническ.*требован|оперативк|озу",
        ("Нужна видеокарта", "Нужен компьютер"),
    ),
    (r"практик|устанавл|ставить|браузер|postgres|установк|установить|тренирова", ("Практика",)),
    (r"домашн|задани", ("Задания", "Самый нагруженный")),
    (r"каникул|праздник|новогодн|перерыв", ("Неделя",)),
    (r"доступ.*api|api.*(входит|цен|оплат|платить)|платить.*api", ("Доступ к API",)),
    (r"итогов|проект", ("Итоговый проект",)),
)
RECORDINGS = r"\bзапис(?:ь|и|ей|ям|ями|ях|ью)\b|видеозапис"
VIDEO = r"\b(?:видео(?!карт)|лекци\w*)"
ACCESS = (
    r"доступ|(?:пере|про|по)?смотр|пересматрива|просматрива|хран|остан|открыт|вернуться к|"
    r"срок|сохраня|сохранит|после (?:курса|обучения|окончания|завершения)"
)
VIDEO_ACCESS = rf"{RECORDINGS}|(?:{ACCESS}).*(?:{VIDEO})|(?:{VIDEO}).*(?:{ACCESS})"
LECTURE_DAYS = r"(?:по каким дням|в какие дни|в какой день|когда).*лекц|лекци\w*.*(?:по каким дням|в какие дни)"
SCHEDULE = rf"домашн|дедлайн|каждую неделю|срок сдачи|сдавать задания|\bдз\b|{LECTURE_DAYS}"
DURATION = r"длится|продолжительност|ид[её]т курс|длительност|сколько недель|сколько времени занимает курс|как долго (?:нужно )?(?:учиться|проходить курс)"
STRUCTURE = (
    (VIDEO_ACCESS, ("Записи лекций",)),
    (rf"{DURATION}|старт|начинается", ("Каждый курс",)),
    (SCHEDULE, ("Каждую неделю",)),
    (r"прогресс", ("Прогресс",)),
    (r"нагрузк|часов в неделю", ("Нагрузка",)),
)
UNSUPPORTED = (
    r"мобильн|\bios\b|ваканс|приложени|рассроч|промокод|телефон|адрес офиса|бесплатн.*пробн|"
    r"трудоустрой|зарплат|рейтинг|отзывы|вебинар|скача|офлайн|без интернета|продл(?:ить|ени).*доступ|"
    r"субтитр|скорость воспроизв|в формате pdf|доставк.*сертификат|бумажн.*сертификат|"
    r"сертификат.*(?:отдельно|бумажн|доставк)|отдельно.*сертификат|сколько стоит сертификат"
)
REFUND = r"возврат|возвраща(?!ться|юсь|емся)|верну(?!ться|сь)|верн[её]т(?!ся)|деньги|поступ.*карт|средств.*карт|зачисл.*карт"
TRANSFER = r"перено[сш]|перен[её]с|переда[тч]|переоформ|переписать|отдать курс"
PRICE_CHANGE = r"скидк|снизить цену|изменить (?:стоимость|цену)|пересчитать цену"
IDENTITY = (
    r"идентифи|покупателя узна|чужи|email|другого покупател|номер[а]? заказа.*достаточно|достаточно.*номер|почт[ауы]|"
    r"найти.*заказ|заказ.*(?:по одному номеру|без (?:адреса|email))|что.*назвать.*заказ"
)


def matches(pattern, text):
    return re.search(pattern, text, re.I) is not None


def courses(text):
    target = re.split(r"для курса|на курсе|перед курсом", text, flags=re.I)[-1]
    if target != text and matches("знать|нужен|нужно|требуется|опыт|изучают", text):
        explicit = [k for k, pattern in COURSE_HINTS if matches(pattern, target)]
        if explicit and not matches("продвинут", target):
            return explicit
    found = [k for k, pattern in COURSE_HINTS if matches(pattern, text)]
    if (
        "ml" in found
        and "python" in found
        and matches("pandas", text)
        and not matches("python|питон", text)
    ):
        found.remove("python")
    if "advanced" in found and "python" in found and not matches(r"анализ.*данн", text):
        found.remove("python")
    return found


def topic(text):
    if matches(REFUND, text):
        return "refund"
    if matches(r"сертификат|диплом", text):
        return "certificate"
    if matches(VIDEO_ACCESS, text) or matches(r"дедлайн|\bдз\b|сдавать задания", text):
        return "structure"
    if matches(LECTURE_DAYS, text) and not matches(
        r"каникул|праздник|перерыв|новогодн|перв|последн|кто", text
    ):
        return "structure"
    if matches(DURATION, text) and not matches(r"когда|цен|старт", text):
        return "structure"
    if matches(TRANSFER, text) or matches(PRICE_CHANGE, text):
        return "restrictions"
    found = courses(text)
    if found:
        return found[0]
    if matches(SCHEDULE, text) or matches(r"устроены курсы|видеолекц|прогресс", text):
        return "structure"
    if matches(IDENTITY, text):
        return "identity"
    return None


def select(lines, rules, question):
    prefixes = tuple(p for pattern, group in rules if matches(pattern, question) for p in group)
    return [line for line in lines if line.startswith(prefixes)]


def policy_points(key, lines, question):
    if key == "structure":
        if matches(VIDEO_ACCESS, question) and not matches(
            r"сколько длится (?:каждый )?курс|сколько недель длится курс|дедлайн|домашн", question
        ):
            return select(lines, STRUCTURE[:1], question)
        return select(lines, STRUCTURE, question) or (
            lines if matches("устроены курсы", question) else []
        )
    if key == "refund":
        conditions = matches(
            r"услов|правил|положен|право|начал|начат|прогресс|процент|когда можно|в каких|можно ли вернуть",
            question,
        )
        timing = matches(
            r"карт|поступ|придут|дней|ждать|срок|как быстро|когда.*деньг|через сколько|зачисл|в течение|долго|сколько времени",
            question,
        )
        amount = matches(
            r"сумм|(?<!через )сколько (?:мне )?верн(?:ут|[её]те)|размер|объ[её]м", question
        )
        once = matches(r"повтор|дважды|отмен|сколько раз|второй раз", question)
        chosen = []
        if conditions or not (timing or once or amount or matches("скидк", question)):
            chosen.extend(lines[:3])
        if amount or (matches("скидк", question) and not timing):
            chosen.append(lines[3])
        if once:
            chosen.append(lines[4])
        if timing:
            chosen.append(lines[5])
        return chosen
    if key == "identity":
        if matches("чуж|другого", question):
            return lines[1:]
        return lines[:2] if matches("номер|заказ", question) else lines[:1]
    if key == "certificate":
        if matches(
            r"сколько раз|повтор|дубликат|второй|ещ[её] один|дата выдачи|уже (?:выдан|получ)|дважды|два сертификата|сколько сертификат",
            question,
        ):
            return lines[1:]
        return lines[:1]
    if key == "restrictions":
        return select(
            lines, [(PRICE_CHANGE, ("Не меняем",)), (TRANSFER, ("Не переносим",))], question
        )
    return []


def course_points(key, lines, question):
    fields = {}
    for line in lines:
        for part in re.split(r", (?=окончание:|нагрузка:)", line):
            label, sep, value = part.partition(": ")
            if sep:
                fields[label.capitalize()] = label.capitalize() + ": " + value
    wanted = {name for name, pattern in FIELDS.items() if matches(pattern, question)}
    if (
        matches(r"дат[аы]|период|сроки|длится|продолжительност|длительность", question)
        and not wanted
    ):
        wanted.update(("Старт", "Окончание"))
    if len(wanted) > 1 and not matches("кому|подойд|подходит|рассчитан|для кого", question):
        wanted.discard("Для кого")
    special = select(lines, SPECIAL, question)
    if "Программа" in wanted and "Нужно заранее" in wanted and matches("знать", question):
        wanted.discard("Программа")
    if matches(r"входит в (?:стоимость|цену)", question) and not matches("api", question):
        return [s for s in lines if s.startswith("Доступ к API")]
    if matches("итогов|проект", question) and not special:
        wanted.add("Программа")
    if "Нужно заранее" in wanted and "Нужно заранее" not in fields and not special:
        wanted.add("Для кого")
    if any(line.startswith("Доступ к API") for line in special):
        wanted.discard("Цена")
        wanted.discard("Программа")
    if "Программа" in wanted and key == "sql":
        special.extend(line for line in lines if line.startswith("Практика"))
    if not wanted and not special:
        if matches(r"расскажи|обзор|описание курса", question):
            return lines
        # Вопрос о конкретном навыке: ищем термин в программе курса.
        program = fields.get("Программа", "")
        terms = set(re.findall(r"[a-zа-яё0-9]+", question.lower()))
        terms -= {
            "курс",
            "курсе",
            "курса",
            "курсы",
            "python",
            "sql",
            "docker",
            "git",
            "linux",
            "llm",
        }
        tokens = set(re.findall(r"[a-zа-яё0-9]+", program.lower()))
        if any(
            len(w) >= 3 and w not in {"как", "или", "что", "для", "над"} for w in terms & tokens
        ):
            wanted.add("Программа")
    return list(dict.fromkeys([v for k, v in fields.items() if k in wanted] + special))


def certificate_answer(line, question):
    """Поясняем общее правило. Указанный в чате процент не подтверждает заказ."""
    threshold = POLICY["certificate_min"]
    if not (matches(r"оплачен", line) and matches(rf"\b{threshold}%", line)):
        return line.rstrip(".") + "."
    rule = certificate_rule()
    amounts = re.findall(
        r"(?<![\d.,-])(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:%|процент\w*)", question, re.I
    )
    if len(amounts) != 1 or matches(
        r"скидк|(?:оплат|заплат)\w*\s+(?:на )?\d|остал|не прош|не прой|не заверш|меньше|больше|более|менее|"
        r"от \d|до \d|\d\s*[-+]|балл|оценк|экзамен|тест|задани|лекци|стоимост|цены|оплат[ыау]",
        question,
    ):
        return rule
    if not matches(
        r"прош[её]л|прошл[аи]|пройден|осво|прогресс|заверш|законч|прохожд|% курса|достаточно ли|хватит ли",
        question,
    ):
        return rule
    value = Decimal(amounts[0].replace(",", "."))
    if value > 100:
        return rule
    if value < threshold:
        return (
            f"При прогрессе {amounts[0]}% сертификат пока не выдаётся. "
            f"Нужно пройти не менее {threshold}% курса. Курс должен быть оплачен."
        )
    return f"При прогрессе {amounts[0]}% сертификат можно получить, если курс оплачен."


class Corpus:
    def __init__(self, root):
        self.docs = {}
        for file, ids in SECTIONS.items():
            text = (root / "shop" / file).read_text(encoding="utf-8")
            chunks = re.split(r"^## +", text, flags=re.M)[1:]
            for key, chunk in zip(ids, chunks, strict=True):
                self.docs[key] = (file, chunk.strip())

    @classmethod
    def load(cls, root):
        return cls(root)

    def search(self, query, original, prefer):
        key = (topic(original) if prefer else topic(query)) or topic(query)
        missing = result(
            "doc_not_found", "В материалах нет ответа. Напишите на support@example.com"
        )
        if not key or matches(UNSUPPORTED, original) or not topic(original):
            return missing
        if matches(REFUND, original) and matches(r"сертификат|диплом", original):
            return result("clarification", "Уточните, вас интересует возврат или сертификат?")
        if key in SECTIONS["courses.md"][1:] and len(courses(original)) > 1:
            return result("clarification", "Уточните один курс для поиска.")
        source, chunk = self.docs[key]
        lines = [s[2:].strip() for s in chunk.splitlines() if s.startswith("- ")]
        if source == "rules.md" or key == "structure":
            selected = policy_points(key, lines, original)
        else:
            selected = course_points(key, lines, original)
        if not selected:
            return missing
        if key == "certificate" and selected == lines[:1]:
            answer = certificate_answer(selected[0], original)
        else:
            answer = " ".join(line.rstrip(".") + "." for line in selected)
        return result("doc_answer", answer, source=source, citations=[key])
