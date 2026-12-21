"""Автономный алгоритм выбора действий. Не притворяется внешней моделью."""

import json
import re
from .tool_contract import ids, write_intent, forbidden
from .rag import topic
from .provider import Completion


class LocalRouter:
    def complete(self, messages):
        message = messages[1]["content"].lower()
        order_numbers = ids(message)
        requested_action = write_intent(message)
        if forbidden(message):
            action = "refuse"
        elif requested_action:
            action = requested_action
        elif order_numbers and "сертификат" in message:
            action = "get_certificate"
        elif order_numbers and re.search("возвр|верну", message):
            action = "check_refund"
        elif order_numbers:
            action = "get_order"
        elif re.search("заказы|заказов|все мои покупки", message):
            action = "list_orders"
        elif "статус заказа" in message:
            action = "get_order"
        elif topic(message) or re.search("курс|мобильн|магазин|оплат|приложени", message):
            action = "search_docs"
        else:
            action = "support"
        return Completion(json.dumps(dict(action=action, query=message), ensure_ascii=False), 0, 0)
