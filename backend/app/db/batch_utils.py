from __future__ import annotations

from typing import Any, Callable, Iterable, List, Sequence, TypeVar

from sqlalchemy.orm import Session

# Safe default well below SQLite's historical 999 and modern 32,766 variable limits.
DEFAULT_SQLITE_BATCH_SIZE = 500

T = TypeVar("T")


def chunked(items: Sequence[T] | Iterable[T], batch_size: int = DEFAULT_SQLITE_BATCH_SIZE) -> Iterable[List[T]]:
    """Yield lists of at most `batch_size` items from an iterable."""
    size = max(1, int(batch_size))
    buf: List[T] = []
    for item in items:
        buf.append(item)
        if len(buf) >= size:
            yield buf
            buf = []
    if buf:
        yield buf


def deduplicate_preserving_order(items: Iterable[T]) -> List[T]:
    """Return unique items while preserving first-seen order."""
    seen: set[T] = set()
    out: List[T] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def fetch_in_batches(
    db: Session,
    entities: Any,
    column: Any,
    values: Iterable[Any],
    batch_size: int = DEFAULT_SQLITE_BATCH_SIZE,
    extra_filters: Sequence[Any] | None = None,
) -> List[Any]:
    """
    Execute `SELECT ... WHERE column IN (...)` in safe batches so SQLite's
    SQLITE_MAX_VARIABLE_NUMBER limit is never exceeded.
    """
    unique_vals = deduplicate_preserving_order(v for v in values if v is not None)
    if not unique_vals:
        return []

    results: List[Any] = []
    entity_arg = entities if isinstance(entities, (tuple, list)) else (entities,)
    filters = list(extra_filters) if extra_filters else []

    for batch in chunked(unique_vals, batch_size=batch_size):
        query = db.query(*entity_arg).filter(column.in_(batch))
        for f in filters:
            query = query.filter(f)
        results.extend(query.all())
    return results


def update_in_batches(
    db: Session,
    model: Any,
    column: Any,
    values: Iterable[Any],
    update_values: dict[str, Any],
    batch_size: int = DEFAULT_SQLITE_BATCH_SIZE,
    extra_filters: Sequence[Any] | None = None,
) -> int:
    """
    Execute `UPDATE ... WHERE column IN (...)` in safe batches.
    Returns total affected row count.
    """
    unique_vals = deduplicate_preserving_order(v for v in values if v is not None)
    if not unique_vals:
        return 0

    total_updated = 0
    filters = list(extra_filters) if extra_filters else []

    for batch in chunked(unique_vals, batch_size=batch_size):
        query = db.query(model).filter(column.in_(batch))
        for f in filters:
            query = query.filter(f)
        total_updated += int(query.update(update_values, synchronize_session=False) or 0)
    return total_updated


def bulk_insert_in_batches(
    db: Session,
    mapper: Any,
    mappings: Sequence[dict[str, Any]],
    batch_size: int = DEFAULT_SQLITE_BATCH_SIZE,
    commit_each_batch: bool = False,
) -> int:
    """Bulk-insert dictionary mappings in bounded batches."""
    if not mappings:
        return 0
    inserted = 0
    for batch in chunked(mappings, batch_size=batch_size):
        db.bulk_insert_mappings(mapper, batch)
        inserted += len(batch)
        if commit_each_batch:
            db.commit()
    return inserted


def bulk_update_in_batches(
    db: Session,
    mapper: Any,
    mappings: Sequence[dict[str, Any]],
    batch_size: int = DEFAULT_SQLITE_BATCH_SIZE,
    commit_each_batch: bool = False,
) -> int:
    """Bulk-update dictionary mappings (each dict must contain PK `id`) in bounded batches."""
    if not mappings:
        return 0
    updated = 0
    for batch in chunked(mappings, batch_size=batch_size):
        db.bulk_update_mappings(mapper, batch)
        updated += len(batch)
        if commit_each_batch:
            db.commit()
    return updated
