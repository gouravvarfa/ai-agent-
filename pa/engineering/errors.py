from __future__ import annotations


class EngineeringError(Exception):
    """str() can be shown to the user and to the AI."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Denied(EngineeringError):
    """Not allowed for this login, this project or this path."""

    def __init__(self, message: str):
        super().__init__(message, 403)


class Stopped(EngineeringError):
    """The user cancelled the task."""
