"""A small PostgreSQL-backed job queue with retries. Run with: manage.py runworker"""
from datetime import date, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import excel, services
from .models import BackgroundTask, StockMovement

Status = BackgroundTask.Status
BACKOFF_SECONDS = 5           # 5s, 10s, 20s ...
STALE_AFTER = timedelta(minutes=5)


def low_stock_task(task):
    return f"{len(services.low_stock())} low-stock alert(s).", excel.low_stock_report()


def valuation_task(task):
    return "Valuation report generated.", excel.valuation_report()


def movement_report_task(task):
    """Build a potentially large movement export in the worker process."""
    queryset = StockMovement.objects.all()
    payload = task.payload if isinstance(task.payload, dict) else {}
    if payload.get("type") in StockMovement.Type.values:
        queryset = queryset.filter(type=payload["type"])
    sku = str(payload.get("sku", ""))[:40].strip()
    if sku:
        queryset = queryset.filter(product__sku__icontains=sku)
    for key, lookup in (("start", "created_at__date__gte"), ("end", "created_at__date__lte")):
        try:
            queryset = queryset.filter(**{lookup: date.fromisoformat(str(payload.get(key, "")))})
        except ValueError:
            pass
    return "Movement report generated.", excel.movements_report(queryset)


def retry_demo_task(task):
    """Fails on purpose so retry handling can be demonstrated."""
    if task.attempts <= task.payload.get("fail_times", 2):
        raise ConnectionError(f"Simulated temporary failure on attempt {task.attempts}.")
    return f"Succeeded on attempt {task.attempts}.", None


REGISTRY = {
    "low_stock_report": ("Low-stock report", low_stock_task),
    "valuation_report": ("Valuation report", valuation_task),
    "movement_report": ("Movement history export", movement_report_task),
    "retry_demo": ("Retry demonstration (fails twice)", retry_demo_task),
}


def enqueue(name, payload=None, max_attempts=3):
    if name not in REGISTRY:
        raise ValueError(f"Unknown task: {name}")
    return BackgroundTask.objects.create(name=name, payload=payload or {}, max_attempts=max_attempts)


def _log(task, message):
    stamp = timezone.localtime().strftime("%H:%M:%S")
    task.log += f"{stamp} attempt {task.attempts}: {message}\n"


def claim_next():
    """Take one due task. SKIP LOCKED lets several workers run safely."""
    now = timezone.now()
    with transaction.atomic():
        task = (BackgroundTask.objects.select_for_update(skip_locked=True)
                .filter(Q(status__in=[Status.PENDING, Status.RETRYING], run_after__lte=now)
                        | Q(status=Status.RUNNING, started_at__lt=now - STALE_AFTER))
                .order_by("run_after", "id").first())
        if task is None:
            return None
        if task.status == Status.RUNNING and task.attempts >= task.max_attempts:
            task.status, task.finished_at = Status.FAILED, now
            _log(task, "worker stopped mid-run; no attempts left")
            task.save()
            return None
        task.status, task.started_at = Status.RUNNING, now
        task.attempts += 1
        _log(task, "started")
        task.save()
    return task


def run_next():
    task = claim_next()
    if task is None:
        return None
    try:
        with transaction.atomic():
            task.result, task.output = REGISTRY[task.name][1](task)
    except Exception as exc:  # the worker must survive any task failure
        task.result = f"{type(exc).__name__}: {exc}"
        if task.attempts < task.max_attempts:
            delay = BACKOFF_SECONDS * 2 ** (task.attempts - 1)
            task.status = Status.RETRYING
            task.run_after = timezone.now() + timedelta(seconds=delay)
            _log(task, f"{task.result} Retrying in {delay}s")
        else:
            task.status, task.finished_at = Status.FAILED, timezone.now()
            _log(task, f"{task.result} Giving up")
    else:
        task.status, task.finished_at = Status.SUCCEEDED, timezone.now()
        _log(task, "succeeded")
    task.save()
    return task
