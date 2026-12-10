import json
import threading
import uuid

from .container import Container
from .errors import AppError
from .gateway import CallContext
from .models import LeadEdit, LeadIn, LeadOut, LeadResult
from .telemetry import log_event, new_request_id, request_id_var
from .validation import reply_problems

FINAL = ("awaiting_confirmation", "confirmed", "failed", "cancelled")


def to_out(row: dict) -> LeadOut:
    return LeadOut(id=row["id"], status=row["status"], stage=row["stage"], channel=row["channel"], text=row["text"],
                   created_at=row["created_at"], updated_at=row["updated_at"],
                   result=LeadResult.model_validate(row["result"]) if row["result"] else None,
                   error=row["error"])


class Service:
    def __init__(self, container: Container) -> None:
        self.c = container
        interrupted = self.c.storage.fail_unfinished({
            "kind": "internal", "message": "Обробку перервано перезапуском сервера. Надішліть повідомлення ще раз.",
            "retryable": True, "request_id": "-"})
        if interrupted:
            log_event("jobs_interrupted", "WARNING", calls=interrupted)

    def create(self, owner: str, payload: LeadIn, idem_key: str | None) -> tuple[str, bool]:
        if idem_key:
            existing = self.c.storage.find_by_idem(owner, idem_key)
            if existing:
                return existing, False
        lead_id = uuid.uuid4().hex[:12]
        self.c.storage.create_lead(lead_id, owner, payload.channel, payload.text, idem_key)
        abort = threading.Event()
        self.c.cancels[lead_id] = abort
        request_id = request_id_var.get()
        self.c.executor.submit(self._job, lead_id, owner, payload, abort, request_id)
        return lead_id, True

    def _job(self, lead_id: str, owner: str, payload: LeadIn, abort: threading.Event, request_id: str) -> None:
        token = request_id_var.set(request_id)
        try:
            if not self.c.storage.update(lead_id, expect_status=("queued",), status="running", stage="extract"):
                return
            ctx = CallContext.new(owner, self.c.settings.llm_total_deadline_s, abort, lead_id=lead_id)

            def on_stage(name: str) -> None:
                self.c.storage.update(lead_id, expect_status=("running",), stage=name)

            result = self.c.pipeline.run(payload, ctx, on_stage)
            self.c.storage.update(lead_id, expect_status=("running",), status="awaiting_confirmation", stage="done",
                                  result_json=result.model_dump_json())
            log_event("lead_done", lead_id=lead_id, status="awaiting_confirmation", calls=ctx.calls)
        except AppError as exc:
            status = "cancelled" if exc.kind == "cancelled" else "failed"
            self.c.storage.update(lead_id, expect_status=("queued", "running"), status=status, stage=status,
                                  error_json=json.dumps(exc.body(request_id)["error"], ensure_ascii=False))
            log_event("lead_failed", "WARNING", lead_id=lead_id, kind=exc.kind, status=status)
        except Exception as exc:
            error = AppError("internal")
            self.c.storage.update(lead_id, expect_status=("queued", "running"), status="failed", stage="failed",
                                  error_json=json.dumps(error.body(request_id)["error"], ensure_ascii=False))
            log_event("lead_failed", "ERROR", lead_id=lead_id, kind="internal", reason=type(exc).__name__)
        finally:
            self.c.cancels.pop(lead_id, None)
            request_id_var.reset(token)

    def get(self, lead_id: str, owner: str):
        row = self.c.storage.get_lead(lead_id, owner)
        if row is None:
            raise AppError("not_found")
        return row

    def view(self, lead_id: str, owner: str) -> LeadOut:
        return to_out(self.get(lead_id, owner))

    def list(self, owner: str) -> list[LeadOut]:
        return [to_out(r) for r in self.c.storage.list_leads(owner)]

    def cancel(self, lead_id: str, owner: str) -> LeadOut:
        row = self.get(lead_id, owner)
        if row["status"] in ("queued", "running"):
            event = self.c.cancels.get(lead_id)
            if event:
                event.set()
            self.c.storage.update(lead_id, expect_status=("queued", "running"), status="cancelled", stage="cancelled",
                                  error_json=json.dumps(AppError("cancelled").body(request_id_var.get())["error"],
                                                        ensure_ascii=False))
        elif row["status"] != "cancelled":
            raise AppError("conflict")
        return self.view(lead_id, owner)

    def _result(self, row: dict) -> LeadResult:
        if row["status"] not in ("awaiting_confirmation",) or not row["result"]:
            raise AppError("conflict")
        return LeadResult.model_validate(row["result"])

    def edit(self, lead_id: str, owner: str, body: LeadEdit) -> LeadOut:
        row = self.get(lead_id, owner)
        result = self._result(row)
        text = body.edited_text.strip()
        problems = reply_problems(text, result.facts)
        if problems:
            raise AppError("validation", fields=[{"field": "edited_text", "message": p} for p in problems])
        result.reply.edited_text = text
        result.reply.edited = True
        self.c.storage.update(lead_id, expect_status=("awaiting_confirmation",), result_json=result.model_dump_json())
        return self.view(lead_id, owner)

    def regenerate(self, lead_id: str, owner: str) -> LeadOut:
        row = self.get(lead_id, owner)
        result = self._result(row)
        ctx = CallContext.new(owner, self.c.settings.llm_total_deadline_s, bypass_cache=True, lead_id=lead_id)
        text, kind, _, _ = self.c.pipeline.make_reply(result.facts, row["text"], ctx)
        result.reply.variants.append(text)
        result.reply.model_text = text
        result.signals.reply_provider_kind = kind
        self.c.storage.update(lead_id, expect_status=("awaiting_confirmation",), result_json=result.model_dump_json())
        return self.view(lead_id, owner)

    def confirm(self, lead_id: str, owner: str) -> LeadOut:
        row = self.get(lead_id, owner)
        if row["status"] == "confirmed":
            return to_out(row)
        result = self._result(row)
        result.reply.final_text = result.reply.edited_text or result.reply.model_text
        changed = self.c.storage.update(lead_id, expect_status=("awaiting_confirmation",), status="confirmed",
                                        stage="confirmed", result_json=result.model_dump_json())
        if not changed:
            raise AppError("conflict")
        log_event("lead_confirmed", lead_id=lead_id, status="confirmed")
        return self.view(lead_id, owner)
