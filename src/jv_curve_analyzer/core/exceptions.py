"""Structured core-engine exceptions."""

from __future__ import annotations

from pathlib import Path


class JVAnalyzerError(Exception):
    """Base class for expected analyzer failures."""


class CSVParseError(JVAnalyzerError):
    """A measurement CSV could not be parsed under the fixed profile."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        path: Path,
        warnings: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.path = path
        self.warnings = warnings


class ProcessingError(JVAnalyzerError):
    """Parsed data cannot be processed with the fixed profile."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
