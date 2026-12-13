"""TYPE_PICK: today's video type from the playbook rotation (section 1) and ``topics.json``.

Rules (playbook + ROCDUERT_CONTEXT):
- never the same type two job days in a row (``product`` counts as one type whatever the service line);
- never the same product (service line) within 7 days;
- ``story`` continues the active series, and only when the series is ready (refs + an approved voice);
- an owner's queued topic for the type is used first (pinned dates first).
Product keys are ROCDUERT_CONTEXT's seven service lines (that file wins over the playbook's four).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

TYPES = ("skill", "product", "brand", "story")
PRODUCTS = (
    "product_website",
    "product_ecommerce",
    "product_app",
    "product_crm",
    "product_ai",
    "product_design",
    "product_cloud",
)
_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
FALLBACK_ORDER = ("skill", "product", "brand", "story")


@dataclass(frozen=True)
class PastJob:
    date: date
    type: str
    product: str | None = None


@dataclass
class Pick:
    type: str
    product: str | None
    topic: dict[str, Any] | None
    series: str | None
    reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "product": self.product,
            "topic": self.topic,
            "series": self.series,
            "reasons": self.reasons,
        }


def type_of(raw: str) -> str:
    return "product" if raw.startswith("product") else raw


def _recent_products(history: list[PastJob], job_date: date, gap_days: int) -> set[str]:
    return {job.product for job in history if job.product and job_date - timedelta(days=gap_days) < job.date < job_date}


def _yesterday_type(history: list[PastJob], job_date: date) -> str | None:
    earlier = [job for job in history if job.date < job_date]
    if not earlier:
        return None
    latest = max(earlier, key=lambda job: job.date)
    return type_of(latest.type)


def next_product(history: list[PastJob], job_date: date, order: list[str], gap_days: int) -> str | None:
    blocked = _recent_products(history, job_date, gap_days)
    used = [job for job in sorted(history, key=lambda j: j.date) if job.product in order]
    start = (order.index(used[-1].product) + 1) % len(order) if used else 0
    for step in range(len(order)):
        candidate = order[(start + step) % len(order)]
        if candidate not in blocked:
            return candidate
    return None


def _queued_topic(queue: list[dict[str, Any]], kind: str, product: str | None, job_date: date) -> dict[str, Any] | None:
    open_items = [q for q in queue if not q.get("used")]
    pinned = [q for q in open_items if q.get("date") == job_date.isoformat()]
    for item in [*pinned, *open_items]:
        if type_of(str(item.get("type", ""))) != kind:
            continue
        if kind == "product" and item.get("product") and item.get("product") != product:
            continue
        return item
    return None


def pick(
    job_date: date,
    history: list[PastJob],
    settings: dict[str, Any],
    queue: list[dict[str, Any]],
    story_ready: tuple[bool, str],
) -> Pick:
    rotation = settings.get("rotation", {})
    rhythm: dict[str, list[str]] = rotation.get("weekly_rhythm", {})
    order: list[str] = [p for p in rotation.get("product_order", list(PRODUCTS)) if p in PRODUCTS]
    gap = int(rotation.get("product_gap_days", 7))
    reasons: list[str] = []
    yesterday = _yesterday_type(history, job_date)

    preferred = [type_of(t) for t in rhythm.get(_WEEKDAYS[job_date.weekday()], [])]
    pinned = [q for q in queue if not q.get("used") and q.get("date") == job_date.isoformat()]
    candidates = [type_of(str(q.get("type"))) for q in pinned] + preferred + list(FALLBACK_ORDER)
    seen: list[str] = []
    for kind in candidates:
        if kind in TYPES and kind not in seen:
            seen.append(kind)

    for kind in seen:
        if kind == yesterday:
            reasons.append(f"{kind}: skipped, yesterday was {yesterday}")
            continue
        product: str | None = None
        series: str | None = None
        if kind == "story":
            ready, why = story_ready
            if not ready:
                reasons.append(f"story: skipped, series not ready ({why})")
                continue
            series = str(rotation.get("active_series") or "") or None
            if series is None:
                reasons.append("story: skipped, no active series")
                continue
        if kind == "product":
            product = next_product(history, job_date, order, gap)
            if product is None:
                reasons.append("product: skipped, every service line was used in the last 7 days")
                continue
        topic = _queued_topic(queue, kind, product, job_date)
        if topic and kind == "product" and topic.get("product") in order:
            product = str(topic["product"])
        reasons.append(f"picked {kind}" + (f" ({product})" if product else ""))
        return Pick(kind, product, topic, series, reasons)
    raise RuntimeError("no video type is allowed today: " + "; ".join(reasons))
