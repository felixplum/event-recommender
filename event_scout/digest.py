from event_scout.models import StoredEvent


def shorten(value: str, limit: int) -> str:
    normalized = " ".join(value.split())
    if len(normalized) <= limit:
        return normalized
    return normalized[: limit - 1].rstrip() + "…"


def event_block(stored: StoredEvent) -> str:
    event = stored.event
    lines = [
        f"• {shorten(event.title, 200)}",
        f"  {event.starts_at.strftime('%a, %d %b %Y %H:%M %Z')}",
    ]
    if event.category:
        lines.append(f"  Category: {shorten(event.category, 100)}")
    lines.append(f"  {shorten(event.url, 500)}")
    if stored.assessment_reason:
        lines.append(f"  Why: {shorten(stored.assessment_reason, 300)}")
    return "\n".join(lines)


def build_digest_chunks(
    events: list[StoredEvent],
    limit: int = 4_000,
) -> list[tuple[str, list[StoredEvent]]]:
    if not events:
        return []
    groups: list[list[StoredEvent]] = []
    current: list[StoredEvent] = []
    current_length = 0
    for stored in events:
        block_length = len(event_block(stored)) + 2
        if current and current_length + block_length > limit - 200:
            groups.append(current)
            current = []
            current_length = 0
        current.append(stored)
        current_length += block_length
    if current:
        groups.append(current)
    total = len(events)
    chunks = []
    for index, group in enumerate(groups, start=1):
        heading = f"Event Scout: {total} new matching events"
        if len(groups) > 1:
            heading += f" (part {index}/{len(groups)})"
        text = heading + "\n\n" + "\n\n".join(event_block(stored) for stored in group)
        chunks.append((text, group))
    return chunks


def build_failure_alert(run_date: str, failures: list[str]) -> str:
    lines = [f"Event Scout failures for {run_date}", ""]
    lines.extend(f"• {shorten(failure, 1_000)}" for failure in failures)
    text = "\n".join(lines)
    return text if len(text) <= 3_900 else text[:3_899].rstrip() + "…"
