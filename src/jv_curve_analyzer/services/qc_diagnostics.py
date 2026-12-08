"""Pure aggregation of explainable warning reasons across analysis records."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus

__all__ = [
    "WarningReasonAggregation",
    "WarningReasonCount",
    "WarningReasonSource",
    "aggregate_warning_reasons",
]


class WarningReasonSource(StrEnum):
    """Structured source of an aggregated warning reason."""

    QC_ISSUE = "qc_issue"
    PARSE_WARNING = "parse_warning"
    ANALYSIS_WARNING = "analysis_warning"


@dataclass(frozen=True, slots=True)
class WarningReasonCount:
    """One unique reason and the number of records affected by it.

    ``affected_rows`` is populated only for structured parser warnings. The primary
    ``record_count`` is deliberately de-duplicated within each record, so a malformed record
    cannot inflate a dataset-level reason count by repeating the same warning.
    """

    source: WarningReasonSource
    code: str | None
    message: str
    record_count: int
    affected_rows: int = 0

    @property
    def count(self) -> int:
        """Return the affected-record count using a concise reporting name."""
        return self.record_count


@dataclass(frozen=True, slots=True)
class WarningReasonAggregation:
    """Immutable warning diagnostics for a complete set of analysis records."""

    total_records: int
    warning_records: int
    records_with_reasons: int
    reasons: tuple[WarningReasonCount, ...]

    @property
    def qc_issues(self) -> tuple[WarningReasonCount, ...]:
        return tuple(
            reason for reason in self.reasons if reason.source is WarningReasonSource.QC_ISSUE
        )

    @property
    def parse_warnings(self) -> tuple[WarningReasonCount, ...]:
        return tuple(
            reason for reason in self.reasons if reason.source is WarningReasonSource.PARSE_WARNING
        )

    @property
    def analysis_warnings(self) -> tuple[WarningReasonCount, ...]:
        return tuple(
            reason
            for reason in self.reasons
            if reason.source is WarningReasonSource.ANALYSIS_WARNING
        )


_ReasonKey = tuple[WarningReasonSource, str | None, str]
_SOURCE_ORDER = {
    WarningReasonSource.QC_ISSUE: 0,
    WarningReasonSource.PARSE_WARNING: 1,
    WarningReasonSource.ANALYSIS_WARNING: 2,
}


def aggregate_warning_reasons(
    records: Iterable[AnalysisRecord],
) -> WarningReasonAggregation:
    """Count unique QC, parser, and remaining analysis warnings by affected record.

    Structured QC and parser messages are removed from the unstructured ``record.warnings``
    category for the same record. This reflects how :mod:`jv_curve_analyzer.core.analysis`
    composes its display warnings and prevents one scientific cause from appearing twice.
    """
    rows = tuple(records)
    record_counts: dict[_ReasonKey, int] = {}
    affected_row_counts: dict[_ReasonKey, int] = {}
    records_with_reasons = 0

    for record in rows:
        per_record: dict[_ReasonKey, int] = {}
        structured_messages: set[str] = set()

        if record.qc_report is not None:
            for issue in record.qc_report.issues:
                message = issue.message.strip()
                code = issue.code.strip() or None
                if not message and code is None:
                    continue
                key = (WarningReasonSource.QC_ISSUE, code, message)
                per_record.setdefault(key, 0)
                if message:
                    structured_messages.add(message)

        for parse_warning in record.parse_warnings:
            message = parse_warning.message.strip()
            code = parse_warning.code.strip() or None
            if not message and code is None:
                continue
            key = (WarningReasonSource.PARSE_WARNING, code, message)
            affected_rows = max(0, parse_warning.affected_rows)
            per_record[key] = max(per_record.get(key, 0), affected_rows)
            if message:
                structured_messages.add(message)

        for analysis_warning in record.warnings:
            message = analysis_warning.strip()
            if not message or message in structured_messages:
                continue
            key = (WarningReasonSource.ANALYSIS_WARNING, None, message)
            per_record.setdefault(key, 0)

        if per_record:
            records_with_reasons += 1
        for key, affected_rows in per_record.items():
            record_counts[key] = record_counts.get(key, 0) + 1
            affected_row_counts[key] = affected_row_counts.get(key, 0) + affected_rows

    reasons = tuple(
        sorted(
            (
                WarningReasonCount(
                    source=source,
                    code=code,
                    message=message,
                    record_count=record_counts[(source, code, message)],
                    affected_rows=affected_row_counts[(source, code, message)],
                )
                for source, code, message in record_counts
            ),
            key=_reason_sort_key,
        )
    )
    return WarningReasonAggregation(
        total_records=len(rows),
        warning_records=sum(record.status is AnalysisStatus.WARNING for record in rows),
        records_with_reasons=records_with_reasons,
        reasons=reasons,
    )


def _reason_sort_key(reason: WarningReasonCount) -> tuple[int, int, str, str, str, str]:
    code = reason.code or ""
    return (
        _SOURCE_ORDER[reason.source],
        -reason.record_count,
        code.casefold(),
        reason.message.casefold(),
        code,
        reason.message,
    )
