"""Application errors independent of HTTP, CLI and provider SDKs."""


class SyncError(RuntimeError):
    """Synchronization cannot safely continue without operator intervention."""


class ScrapeError(RuntimeError):
    """The source could not supply a complete, usable article inventory."""


class CrawlCursorExpired(ScrapeError):
    """Restart public pagination from the same lower bound, retaining inventory."""


class ProviderRequestError(SyncError):
    """A redacted provider failure; code contains the upstream HTTP status."""

    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


class RemoteNotFound(ProviderRequestError):
    """A resource may have expired; reconcile it before creating another."""
