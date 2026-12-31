"""Upload counters and results that do not depend on an HTTP framework."""

from dataclasses import dataclass


@dataclass
class UploadCounts:
    successful: int = 0
    failed: int = 0
    skipped: int = 0
    changed: int = 0
    added: int = 0
    updated: int = 0


@dataclass(frozen=True)
class UploadSummary:
    vector_store_id: str
    successful: int
    failed: int
    skipped: int
    changed_unsupported: int
    completed: bool
    added: int = 0
    updated: int = 0
    discovery_pending: bool = False

    @classmethod
    def from_counts(cls, store_id: str, counts: UploadCounts) -> "UploadSummary":
        return cls(
            vector_store_id=store_id, successful=counts.successful,
            failed=counts.failed, skipped=counts.skipped,
            changed_unsupported=counts.changed,
            completed=not (counts.failed or counts.changed),
            added=counts.added, updated=counts.updated,
        )
