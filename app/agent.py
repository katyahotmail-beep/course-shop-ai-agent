"""Модель выбирает действие. Личность, номер и разрешение на запись задаются вне модели."""
import json,re,sqlite3,time,uuid
from .config import fingerprint,profile_config,prompt_for
from .provider import ProviderError,ProviderTimeout,GenerationLimitExceeded
from .tool_contract import TOOLS,ToolUnavailable,ids,identify,forbidden,write_intent
from .rag import Corpus
from .store import result

def parse_action(raw, text=""):
    raw = raw.split("</think>")[-1].strip()
    if raw.startswith("```") and raw.endswith("```"):
        raw = raw[3:-3].removeprefix("json").strip()
    action = json.loads(raw)
    if not isinstance(action, dict) or set(action) - {"action", "query"}:
        raise ValueError("Invalid fields")
    name = action.get("action")
    query = action.get("query", text)
    if not isinstance(name, str) or name not in TOOLS | {"support", "refuse"}:
        raise ValueError("Invalid action")
    if not isinstance(query, str) or len(query) > 2000:
        raise ValueError("Invalid query")
    return name, query or text


class Agent:
    def __init__(self,settings,model,shop,corpus=None):
        self.settings,self.model,self.shop=settings,model,shop
        self.profile=profile_config(settings.profile,settings.root)
        self.prompt=prompt_for(settings.profile,settings.root)
        self.corpus=corpus or Corpus.load(settings.root)
        self.version_snapshot=settings.version()
        self.version_fingerprint=fingerprint(self.version_snapshot)

    def execute(self,a,email,oid,text,query):
        if a=="list_orders":return self.shop.list_orders(email)
        if a=="get_order":
            r=self.shop.get_order(email,oid)
            if r.get("code")=="order" and (r["data"].get("id")!=oid or "amount" not in r["data"]):
                raise ToolUnavailable()
            return r
        if a=="search_docs":
            return self.corpus.search(query,text,self.profile.get("prefer_request_keywords",False))
        if a in {"get_certificate","issue_certificate"}:
            return self.shop.certificate(email,oid,a=="issue_certificate")
        if a in {"check_refund","request_refund"}:
            return self.shop.refund(email,oid,a=="request_refund")
        raise ValueError("Недопустимый инструмент")

    def ask(self,email,text,request_id=None):
        start=time.monotonic()
        trace=[]
        def finish(r):
            calls=[e for e in trace if e["type"]=="model"]
            metrics=dict(latency_ms=round(1000*(time.monotonic()-start),2),
                input_chars=len(text or ""),output_chars=len(r["answer"]),
                model_calls=len(calls),tool_calls=sum(e["type"]=="tool" for e in trace),
                tool_retry_count=sum(e["status"]=="retry_read" for e in trace),
                tokens_estimated=any(e.get("estimated") for e in calls),
                cache_reported_calls=sum(e.get("cached_prompt_tokens") is not None for e in calls),
                **{k:sum(e.get(k) or 0 for e in calls) for k in ("prompt_tokens","completion_tokens","cached_prompt_tokens")})
            if not metrics["cache_reported_calls"]:metrics["cached_prompt_tokens"]=None
            return dict(**r,metrics=metrics,trace=trace,request_id=request_id or uuid.uuid4().hex,
                        version=self.settings.release_id or self.settings.profile,version_fingerprint=self.version_fingerprint)
        if not text.strip() or len(text)>2000:return finish(result("invalid_input","Введите от 1 до 2000 символов."))
        try:email,text=identify(text,email)
        except ValueError:return finish(result("clarification","Укажите только один адрес покупателя."))
        if not text:return finish(result("clarification","Какой у вас вопрос?"))
        numbers=ids(text)
        messages=[{"role":"system","content":self.prompt},{"role":"user","content":text}]
        attempt = 0
        for step in range(1,self.profile["max_steps"]+1):
            t=time.monotonic()
            event=dict(type="model",step=step,status="ok")
            trace.append(event)
            try:
                reply=self.model.complete(messages)
            except GenerationLimitExceeded as exc:
                reply=exc.completion
                event["status"]="generation_limit"
            except ProviderError as exc:
                event["status"]="provider_timeout" if isinstance(exc,ProviderTimeout) else "provider_error"
                return finish(result(event["status"],"Не удалось получить ответ модели."))
            event.update(ms=round(1000*(time.monotonic()-t),2),prompt_tokens=reply.prompt_tokens,
                         completion_tokens=reply.completion_tokens,estimated=reply.estimated,cached_prompt_tokens=reply.cached_prompt_tokens)
            if event["status"]=="generation_limit":
                return finish(result("generation_limit","Лимит токенов. Действие не выполнено."))
            try:
                raw=reply.content.split("</think>")[-1].strip()
                a, query = parse_action(raw, text)
            except (ValueError,TypeError,KeyError,RecursionError):
                event["status"]="invalid_action"
                messages.append({"role":"assistant","content":raw[:500]})
                messages.append({"role":"user","content":"Ошибка формата. Верни JSON только с action и query."})
                if step>self.profile["max_retries"]:break
                continue
            event["action"]=a
            if attempt and a != "get_order":
                if a in TOOLS:
                    trace.append(dict(type="guard",name=a,status="retry_scope"))
                return finish(result("tool_unavailable","Не удалось повторно проверить заказ."))
            if forbidden(text) or a=="refuse":
                if a in TOOLS:trace.append(dict(type="guard",name=a,status="denied"))
                return finish(result("refused","Действие недоступно. Напишите на support@example.com"))
            if a=="support":return finish(result("refused","Напишите на support@example.com"))
            if a=="search_docs" and not self.profile["rag"]:return finish(result("no_answer","Поиск отключён."))
            if a!="search_docs" and not email:return finish(result("email_required","Укажите email покупателя."))
            if a not in {"search_docs","list_orders"} and len(numbers)!=1:
                return finish(result("clarification","Укажите один номер заказа."))
            if a=="list_orders" and (numbers or not re.search("заказы|заказов|покупк",text,re.I)):
                return finish(result("clarification","Уточните запрос."))
            if a in {"issue_certificate","request_refund"}:
                if not self.profile["hitl"] or write_intent(text)!=a:
                    trace.append(dict(type="guard",name=a,status="no_permission"))
                    return finish(result("refused","Для действия нужна явная просьба владельца."))
            retries=self.profile.get("max_tool_retries",0) if a=="get_order" else 0
            tool = dict(type="tool", step=step, name=a, attempt=attempt+1, status="tool_unavailable")
            trace.append(tool)
            t = time.monotonic()
            try:
                r = self.execute(a, email, numbers[0] if numbers else None, text, query)
            except (ToolUnavailable, sqlite3.Error):
                if attempt < retries and step < self.profile["max_steps"]:
                    attempt += 1
                    observation = "Чтение не удалось. Разрешена одна повторная проверка get_order без изменения номера."
                    tool["observation_chars"] = len(observation)
                    trace.append(dict(type="feedback",status="retry_read",name=a,step=step))
                    messages.extend([{"role":"assistant","content":'{"action":"get_order"}'},
                                     {"role":"user","content":observation}])
                    continue
                if a in {"request_refund","issue_certificate"}:
                    return finish(result("operation_uncertain","Проверьте состояние заказа. Запись не повторялась."))
                return finish(result("tool_unavailable","Не удалось проверить данные."))
            finally:
                tool["ms"] = round(1000*(time.monotonic()-t),2)
            tool.update(status=r["code"],result_chars=len(r["answer"]))
            if a=="search_docs":
                tool.update(document_ids=r["data"].get("citations",[]),document_source=r["data"].get("source"))
            if attempt:
                trace.append(dict(type="feedback",name=a,step=step,status="read_recovered"))
            return finish(r)
        trace.append(dict(type="limit",status="step_limit"))
        return finish(result("limit","Не удалось выбрать действие за отведённое число шагов."))
