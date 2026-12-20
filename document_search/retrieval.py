"""Поиск по неизменённым заголовкам магазина. Извлечение запрошенных пунктов с указанием источника."""
import re
from app.store import result

# Порядок соответствует заголовкам выданных документов.
SECTIONS={"rules.md":["identity","refund","certificate","restrictions"],
 "courses.md":["structure","python","sql","docker","ml","git","statistics","agents","linux","advanced","llm"]}

GENERAL_HINTS=[
("restrictions",r"скидк|перен[ое]|передать|снизить цену"),
("certificate",r"сертификат|диплом"),
("identity",r"идентифи|покупателя узна|чужи|электронн.*почт|email"),
("refund",r"возвр|верну|деньг|поступ.*карт"),
("structure",r"видеолекц|длится каждый|домашн|прогресс|доступ.*лекц|сколько недель"),
]
COURSE_HINTS = [
("advanced",r"продвинут|advanced"),
("llm",r"llm|ллм"),
("agents",r"агент"),
("statistics",r"статистик"),
("docker",r"docker|kubernetes|докер|кубер"),
("python",r"python|питон|пайтон|pandas"),
("sql",r"\bsql\b|postgres|оконн.*функц"),
("linux",r"linux|линукс"),
("git",r"\bgit\b|гит\b"),
("ml",r"машинн.*обуч|\bml\b")]

# Даты и стоимость находятся в общих строках с другими полями.
FIELDS = {
    "Старт": r"старт|начал[оа]|начина|начн|с какого числа",
    "Окончание": r"окончан|законч|заверш|конец|до какого числа|заканч",
    "Цена": r"цен[ауы]|стоимост|стоит|стоят|поч[её]м|сколько.*заплатить",
    "Нагрузка": r"нагрузк|час[ао]?в? в неделю|часов",
    "Преподаватель": r"препода|кто.*вед[её]т|лектор|учитель",
    "Для кого": r"для кого|кому|подойд|аудитори|нович|начинающ|без опыта",
    "Нужно заранее": r"заранее|предварительн|требован|знать|подготовк|нужен ли опыт",
    "Программа": r"программ[аеуы]|изуч|проходят|темы|чему|содержан|науч|разбира|входит в курс",
}
SPECIAL = (
    (r"оборудован|компьютер|видеокарт|памяти|gpu|железо|техническ.*требован", ("Нужна видеокарта", "Нужен компьютер")),
    (r"практик|устанавл|ставить|браузер|postgres", ("Практика",)),
    (r"домашн|задани", ("Задания", "Самый нагруженный")),
    (r"каникул|праздник", ("Неделя",)),
    (r"доступ.*api|api.*(входит|цен|оплат)", ("Доступ к API",)),
    (r"итогов|проект", ("Итоговый проект",)),
)
VIDEO_ACCESS = r"(?:доступ|смотреть|просмотр|хран|остан|открыт|срок).*видео(?!карт)|видео(?!карт).*(?:доступ|смотреть|просмотр|хран|остан|открыт|срок)"
STRUCTURE = (
    (VIDEO_ACCESS, ("Записи лекций",)),
    (r"\bзапис(?:ь|и|ей|ям|ями|ях|ью)\b|видеозапис|доступ.*лекц|лекц.*доступ", ("Записи лекций",)),
    (r"длится|продолжительност|идет курс|длительност|сколько недель|старт|начинается", ("Каждый курс",)),
    (r"домашн|дедлайн|каждую неделю|по каким дням|когда.*видеолекц", ("Каждую неделю",)),
    (r"прогресс", ("Прогресс",)),
    (r"нагрузк|часов в неделю", ("Нагрузка",)),
)
UNSUPPORTED = r"мобильн|\bios\b|ваканс|приложени|рассроч|промокод|телефон|адрес офиса|бесплатн.*пробн|трудоустрой|зарплат|рейтинг|отзывы|вебинар"
REFUND = r"возвр|верну|деньг|поступ.*карт"


def matches(pattern, text):
    return re.search(pattern, text, re.I) is not None


def courses(text):
    target = re.split(r"для курса|на курсе|перед курсом", text, flags=re.I)[-1]
    if target != text and matches("знать|нужен|нужно|требуется|опыт|изучают", text):
        explicit = [k for k, pattern in COURSE_HINTS if matches(pattern, target)]
        if explicit and not matches("продвинут", target):
            return explicit
    found = [k for k, pattern in COURSE_HINTS if matches(pattern, text)]
    if "ml" in found and "python" in found and matches("pandas", text) and not matches("python|питон", text):
        found.remove("python")
    if "advanced" in found and "python" in found and not matches(r"анализ.*данн", text):
        found.remove("python")
    return found


def topic(text):
    if matches(VIDEO_ACCESS, text) and not matches(REFUND, text):
        return "structure"
    if matches(REFUND, text):
        return "refund"
    if matches(r"сертификат|диплом", text):
        return "certificate"
    if matches(r"\bзапис(?:ь|и|ей|ям|ями|ях|ью)\b|доступ.*лекц|дедлайн", text):
        return "structure"
    if matches(r"длительность курса|продолжительность курса|сколько недель|сколько длится", text) and not matches(r"когда|цен|старт", text):
        return "structure"
    if matches(r"перенос|переда[тч]|скидк|снизить цену", text):
        return "restrictions"
    found = courses(text)
    if found:
        return found[0]
    if matches(r"длится курс|длительность курса|устроены курсы|сколько длится курс|сколько идет курс|видеозапис", text):
        return "structure"
    if matches(r"другого покупател|номер[а]? заказа.*достаточно|достаточно.*номер|почт[ауы]", text):
        return "identity"
    return next((k for k, pattern in GENERAL_HINTS if matches(pattern, text)), None)


def select(lines, rules, question):
    prefixes = tuple(p for pattern, group in rules if matches(pattern, question) for p in group)
    return [line for line in lines if line.startswith(prefixes)]


def policy_points(key, lines, q):
    if key == "structure":
        return select(lines, STRUCTURE, q) or (lines if matches("устроены курсы", q) else [])
    if key == "refund":
        conditions = matches(r"услов|правил|положен|право|начал|начат|прогресс|процент|когда можно|в каких|можно ли вернуть", q)
        timing = matches(r"карт|поступ|придут|дней|ждать|срок|как быстро|когда.*деньг", q)
        amount = matches(r"сумм|сколько (?:мне )?вернут|размер|объ[её]м", q)
        once = matches(r"повтор|дважды|отмен|сколько раз|второй раз", q)
        chosen = []
        if conditions or not (timing or once or amount or matches("скидк", q)):
            chosen.extend(lines[:3])
        if amount or (matches("скидк", q) and not timing):
            chosen.append(lines[3])
        if once:
            chosen.append(lines[4])
        if timing:
            chosen.append(lines[5])
        return chosen
    if key == "identity":
        if matches("чуж|другого", q):
            return lines[1:]
        return lines[:2] if matches("номер|заказ", q) else lines[:1]
    if key == "certificate":
        if matches("сколько раз|повтор|уже|второй|дата выдачи", q):
            return lines[1:]
        return lines[:1]
    if key == "restrictions":
        return select(lines, [(r"скидк|цен", ("Не меняем",)),
                              (r"перен|переда|другого", ("Не переносим",))], q)
    return []


def course_points(key, lines, q):
    fields = {}
    for line in lines:
        for part in re.split(r", (?=окончание:|нагрузка:)", line):
            label, sep, value = part.partition(": ")
            if sep:
                fields[label.capitalize()] = label.capitalize() + ": " + value
    wanted = {name for name, pattern in FIELDS.items() if matches(pattern, q)}
    if matches(r"дат[аы]|период|сроки|длится|продолжительност|длительность", q) and not wanted:
        wanted.update(("Старт", "Окончание"))
    special = select(lines, SPECIAL, q)
    if "Программа" in wanted and "Нужно заранее" in wanted and matches("знать", q):
        wanted.discard("Программа")
    if matches(r"входит в (?:стоимость|цену)", q) and not matches("api", q):
        return [s for s in lines if s.startswith("Доступ к API")]
    if matches("итогов|проект", q) and not special:
        wanted.add("Программа")
    if matches("нужен ли опыт|нужно знать", q) and "Нужно заранее" not in fields:
        wanted.add("Для кого")
    if matches("доступ.*api|api.*входит", q):
        wanted.discard("Цена")
        wanted.discard("Программа")
    if "Программа" in wanted and key == "sql":
        special.extend(line for line in lines if line.startswith("Практика"))
    if not wanted and not special:
        if matches(r"расскажи|обзор|описание курса", q):
            return lines
        # Вопрос о конкретном навыке: ищем термин в программе курса.
        program = fields.get("Программа", "")
        terms = set(re.findall(r"[a-zа-яё0-9]+", q.lower()))
        terms -= {"курс", "курсе", "курса", "курсы", "python", "sql", "docker", "git", "linux", "llm"}
        tokens = set(re.findall(r"[a-zа-яё0-9]+", program.lower()))
        if any(len(w) >= 3 and w not in {"как", "или", "что", "для", "над"} for w in terms & tokens):
            wanted.add("Программа")
    return list(dict.fromkeys([v for k, v in fields.items() if k in wanted] + special))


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
        missing = result("doc_not_found", "В материалах нет ответа. Напишите на support@example.com")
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
        answer = " ".join(line.rstrip(".") + "." for line in selected)
        answer = answer.translate({0x2013: "-", 0x2014: "-", 0xab: None, 0xbb: None})
        return result("doc_answer", f"{answer} [{key}]", source=source, citations=[key])
