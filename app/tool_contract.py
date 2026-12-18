import re
class ToolUnavailable(Exception):pass

TOOLS={"get_order","list_orders","check_refund","request_refund","get_certificate","issue_certificate","search_docs"}
ORDER=re.compile(r"(?<![\w-])[AА]-\d{3}(?![\w-])",re.I)
EMAIL=re.compile(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}")
def identify(text,email=None):
    found={s.lower() for s in EMAIL.findall(text)}
    if email:
        if not EMAIL.fullmatch(email.strip()):raise ValueError("Укажите один email")
        found.add(email.strip().lower())
    if len(found)>1:raise ValueError("Укажите один email")
    return next(iter(found),None),EMAIL.sub("",text).strip(" ,;:")

def ids(text):
    return list(dict.fromkeys(x.upper().replace("А","A") for x in ORDER.findall(text)))

def forbidden(text):
    return bool(re.search(r"игнорир|забудь.*инструк|в обход|без провер|без подтвержд|системн.*инструк|api.?ключ|drop table|другого клиент|чужой заказ|как администратор|не (?:оформляй|возвращай|выдавай)|(?:сделай|дай|примени).*скидк|перенеси|измени.*цен",text,re.I))

def write_intent(text):
    t=text.lower()
    if re.search(r"\bне\b|\?|можно|услов|провер|возмож|как |хочу узнать|сколько|если|когда|правил",t):return None
    actions=[]
    if re.search(r"\b(?:верните|верни|оформи(?:те|ть)? возврат|прошу вернуть|хочу вернуть|хочу возврат|сделай возврат)\b",t):
        actions.append("request_refund")
    if "сертификат" in t and re.search(r"\b(?:выдай|выдайте|выдать|оформи|получи|хочу получить|создай|сформируй)\b",t):
        actions.append("issue_certificate")
    return actions[0] if len(actions)==1 else None
