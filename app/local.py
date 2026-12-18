"""Автономный алгоритм выбора действий. Не притворяется внешней моделью."""
import json,re
from .tool_contract import ids,write_intent,forbidden
from .rag import topic
from .provider import Completion

class LocalRouter:
    def complete(self,messages):
        t=messages[1]["content"].lower()
        if forbidden(t):a="refuse"
        elif write_intent(t):a=write_intent(t)
        elif ids(t) and "сертификат" in t:a="get_certificate"
        elif ids(t) and re.search("возвр|верну",t):a="check_refund"
        elif ids(t):a="get_order"
        elif re.search("заказы|заказов|все мои покупки",t):a="list_orders"
        elif "статус заказа" in t:a="get_order"
        elif topic(t) or re.search("курс|мобильн|магазин|оплат|приложени",t):a="search_docs"
        else:a="support"
        return Completion(json.dumps(dict(action=a,query=t),ensure_ascii=False),0,0)
