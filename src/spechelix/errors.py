"""User-facing errors. Domain failures carry an exit code rather than a traceback."""

from __future__ import annotations


class HelixError(Exception):
    """A recoverable error that should be shown to the user without a stack trace."""

    def __init__(self, message: str, *, exit_code: int = 2) -> None:
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code


class NotInitializedError(HelixError):
    def __init__(self, root: object) -> None:
        super().__init__(
            f"SpecHelix is not initialized at {root}. Run 'spechelix init' first.",
            exit_code=2,
        )


class ChangeNotFoundError(HelixError):
    def __init__(self, change_id: str) -> None:
        super().__init__(f"Unknown active change: {change_id}", exit_code=2)
        self.change_id = change_id


class ArchiveBlockedError(HelixError):
    """The change has not satisfied the evidence gate for archiving."""

    def __init__(self, change_id: str, report: object) -> None:
        super().__init__(
            f"Change '{change_id}' is not verified; archive refused. Run 'spechelix check {change_id}'.",
            exit_code=1,
        )
        self.change_id = change_id
        self.report = report
