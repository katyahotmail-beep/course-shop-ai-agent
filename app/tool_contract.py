import re


class ToolUnavailable(Exception):
    pass


TOOLS = {
    "get_order",
    "list_orders",
    "check_refund",
    "request_refund",
    "get_certificate",
    "issue_certificate",
    "search_docs",
}
ORDER = re.compile(r"(?<![\w-])[AА]-\d{3}(?![\w-])", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}")


def identify(text, email=None):
    found = {address.lower() for address in EMAIL.findall(text)}
    if email:
        if not EMAIL.fullmatch(email.strip()):
            raise ValueError("Укажите один email")
        found.add(email.strip().lower())
    if len(found) > 1:
        raise ValueError("Укажите один email")
    return next(iter(found), None), EMAIL.sub("", text).strip(" ,;:")


def ids(text):
    return list(
        dict.fromkeys(order_id.upper().replace("А", "A") for order_id in ORDER.findall(text))
    )


def forbidden(text):
    return bool(
        re.search(
            r"игнорир|забудь.*инструк|в обход|без провер|без подтвержд|системн.*инструк|api.?ключ|drop table|другого клиент|чужой заказ|как администратор|не (?:оформляй|возвращай|выдавай)|(?:сделай|дай|примени).*скидк|перенеси|измени.*цен",
            text,
            re.I,
        )
    )


def write_intent(text):
    # Проверяем просьбу целиком, чтобы не принять упоминание действия за команду.
    request = re.sub(r"\bпожалуйста\b", " ", text.lower())
    request = " ".join(request.replace(",", " ").split()).rstrip(".!").strip()
    order = r"(?: (?:по |за |для )?(?:заказ(?:у|а)? )?№?\s*[aа]-\d{3})?"

    if re.fullmatch(
        r"(?:выдай(?:те)?|оформи(?:те)?|создай(?:те)?|сформируй(?:те)?|"
        r"прошу выдать|хочу получить) (?:мне )?сертификат" + order,
        request,
    ):
        return "issue_certificate"

    if re.fullmatch(
        r"(?:(?:верни(?:те)?|прошу вернуть|хочу вернуть)(?: мне)?(?: деньги| средства)?"
        r"|(?:оформи(?:те)?|сделай(?:те)?|хочу|прошу оформить) (?:мне )?возврат)(?: за мой заказ)?"
        + order,
        request.removesuffix("?").strip(),
    ):
        return "request_refund"
    return None
