import json
from dataclasses import dataclass
from typing import Callable

from .errors import AppError
from .gateway import CallContext, Gateway
from .models import Extraction, LeadIn, LeadResult, ReplyOut, Signals
from .prompts import Template, facts_json, load_template, render
from .providers.base import Request
from .replies import plain_reply
from .rules import build_facts
from .schemas import schema_for
from .search import Searcher
from .telemetry import log_event
from .validation import (Invalid, extraction_content_problems, extraction_rule_problems, parse_extraction,
                         parse_reply, reply_problems)
from .models import ReplyDraft


@dataclass
class Pipeline:
    gateway: Gateway
    searcher: Searcher
    catalog: object
    extract_template: Template
    reply_template: Template

    @classmethod
    def build(cls, gateway: Gateway, searcher: Searcher, catalog) -> "Pipeline":
        return cls(gateway, searcher, catalog, load_template("extract"), load_template("reply"))

    def _request(self, template: Template, stage: str, prompt: str, schema_model, payload: dict) -> Request:
        return Request(messages=[{"role": "user", "content": prompt}], max_tokens=template.max_tokens,
                       temperature=template.temperature, stage=stage, schema_name=template.schema,
                       json_schema=schema_for(schema_model), template=template.label, metadata={"payload": payload})

    def _structured(self, request: Request, ctx: CallContext, parse: Callable, validate: Callable,
                    checks: list[str], check_names: tuple[str, ...]):
        retried = False
        result = self.gateway.call(request, ctx)
        for attempt in (1, 2):
            problems: list[str] = []
            try:
                parsed = parse(result.text)
                problems = validate(parsed)
            except Invalid as exc:
                problems = exc.problems
                parsed = None
            if not problems:
                checks.extend(check_names)
                return parsed, result, retried
            log_event("validation_failed", "WARNING", stage=request.stage, template=request.template,
                      attempt=attempt, problems=problems[:4])
            if attempt == 2:
                raise AppError("invalid_output", detail="; ".join(problems[:3]))
            retried = True
            retry_messages = request.messages + [
                {"role": "assistant", "content": result.text[:600]},
                {"role": "user", "content": "Попередня відповідь не пройшла перевірку: " + "; ".join(problems[:4]) +
                 ". Виправ і поверни лише JSON за схемою."}]
            retry_request = Request(**{**request.__dict__, "messages": retry_messages})
            result = self.gateway.call(retry_request, ctx)
        raise AppError("invalid_output")

    def make_reply(self, facts: dict, client_text: str, ctx: CallContext) -> tuple[str, str, bool, list[str]]:
        prompt = render(self.reply_template, facts_json=facts_json(facts), client_text=client_text)
        request = self._request(self.reply_template, "reply", prompt, ReplyDraft,
                                {"facts": facts, "text": client_text})
        checks: list[str] = []
        try:
            draft, result, retried = self._structured(
                request, ctx, parse_reply,
                lambda d: reply_problems(d.text, facts, d.used_sku),
                checks, ("reply_schema", "reply_content"))
            return draft.text.strip(), result.provider_kind, retried, checks
        except AppError as exc:
            if exc.kind in ("cancelled",):
                raise
            log_event("reply_degraded", "WARNING", stage="reply", kind=exc.kind, provider_kind="degraded")
            return plain_reply(facts), "degraded", False, ["reply_degraded"]

    def run(self, lead: LeadIn, ctx: CallContext, on_stage: Callable[[str], None]) -> LeadResult:
        checks: list[str] = []
        on_stage("extract")
        prompt = render(self.extract_template, channel=lead.channel, client_text=lead.text)
        request = self._request(self.extract_template, "extract", prompt, Extraction, {"text": lead.text})
        extraction, result, retried = self._structured(
            request, ctx, parse_extraction,
            lambda e: extraction_rule_problems(e) + extraction_content_problems(e, lead.text),
            checks, ("extraction_schema", "extraction_rules", "extraction_content"))
        extract_kind = result.provider_kind

        if ctx.abort.is_set():
            raise AppError("cancelled")
        on_stage("search")
        hits, mode = [], "none"
        if extraction.category in ("interior_door", "entrance_door", "fittings"):
            hits, mode = self.searcher.search(extraction.query_text, ctx)
        from .rules import pick_candidates
        candidates = pick_candidates(extraction, hits)
        log_event("search_done", stage="search", search_mode=mode, candidates=len(candidates))

        on_stage("rules")
        facts, pricing, step, questions = build_facts(extraction, candidates, self.catalog)

        if ctx.abort.is_set():
            raise AppError("cancelled")
        on_stage("reply")
        text, reply_kind, reply_retried, reply_checks = self.make_reply(facts, lead.text, ctx)
        checks.extend(reply_checks)
        on_stage("check")
        return LeadResult(
            extraction=extraction, candidates=candidates, pricing=pricing, next_step=step, questions=questions,
            facts=json.loads(json.dumps(facts, ensure_ascii=False)),
            reply=ReplyOut(model_text=text, variants=[text]),
            signals=Signals(search_mode=mode, extract_provider_kind=extract_kind, reply_provider_kind=reply_kind,
                            checks=checks, retried=retried or reply_retried,
                            extract_template=self.extract_template.label, reply_template=self.reply_template.label))
