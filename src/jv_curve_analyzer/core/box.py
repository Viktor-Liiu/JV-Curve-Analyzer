"""Independent box-plot projects over immutable desktop analysis records.

Editing, statistics and serialization perform no filesystem I/O. Opening a project
re-analyzes local measurements and must run outside the GUI thread.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import stat
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus

METRICS = ("voc", "jsc", "ff", "pce")
WHISKERS = ("iqr", "minmax", "p5", "p10", "sd", "se")
_FORMAT = "jv-curve-analyzer.box"
_CHANGED = "Source or pixel area changed. Review the new values before including this file."
RAW_HEADERS = (
    "Group",
    "File name",
    "Source path",
    "Pixel area (cm²)",
    "Status",
    "Included",
    "Reviewed",
    "Voc (V)",
    "Jsc (mA/cm²)",
    "FF",
    "FF unit",
    "PCE (%)",
    "Notice",
    "Warnings",
    "Errors",
    "Source SHA-256",
)
STATS_HEADERS = (
    "Group",
    "Metric",
    "Unit",
    "N",
    "Mean",
    "Median",
    "Q1",
    "Q3",
    "IQR",
    "Minimum",
    "Maximum",
    "SD",
    "SE",
    "Whisker",
    "Whisker low",
    "Whisker high",
    "Outlier count",
)


@dataclass(frozen=True, slots=True)
class Stats:
    n: int
    mean: float
    median: float
    q1: float
    q3: float
    minimum: float
    maximum: float
    low: float
    high: float
    sd: float | None
    se: float | None
    outliers: tuple[float, ...]

    @property
    def iqr(self) -> float:
        return self.q3 - self.q1


def _percentile(ordered: list[float], proportion: float) -> float:
    position = proportion * (len(ordered) - 1)
    index = math.floor(position)
    fraction = position - index
    if fraction == 0 or ordered[index] == ordered[index + 1]:
        return ordered[index]
    return ordered[index] * (1 - fraction) + ordered[index + 1] * fraction


def summarize(values: Sequence[float], whisker: str = "iqr") -> Stats | None:
    """Linear quantiles and sample dispersion over every finite observation."""
    if whisker not in WHISKERS:
        raise ValueError("Unknown whisker method")
    ordered = sorted(float(value) for value in values if math.isfinite(value))
    n = len(ordered)
    if not n:
        return None
    q1, median, q3 = (_percentile(ordered, p) for p in (0.25, 0.5, 0.75))
    mean = statistics.mean(ordered)
    sd = statistics.stdev(ordered) if n > 1 else None
    se = sd / math.sqrt(n) if sd is not None else None
    minimum, maximum = ordered[0], ordered[-1]
    if whisker == "iqr":
        reach = 1.5 * (q3 - q1)
        low = next(x for x in ordered if x >= q1 - reach)
        high = next(x for x in reversed(ordered) if x <= q3 + reach)
    elif whisker in ("p5", "p10"):
        tail = 0.05 if whisker == "p5" else 0.10
        low, high = _percentile(ordered, tail), _percentile(ordered, 1 - tail)
    elif whisker in ("sd", "se"):
        spread = (sd if whisker == "sd" else se) or 0.0
        low, high = mean - spread, mean + spread
    else:
        low, high = minimum, maximum
    outliers = tuple(x for x in ordered if x < low or x > high)
    return Stats(n, mean, median, q1, q3, minimum, maximum, low, high, sd, se, outliers)


@dataclass(frozen=True, slots=True)
class Group:
    name: str
    color: str


@dataclass(slots=True)
class Sample:
    record: AnalysisRecord
    group: str | None
    included: bool
    reviewed: bool = False
    notice: str = ""
    # Keep the accepted identity through save/reopen even when a file disappears.
    accepted_sha256: str = ""
    accepted_area: float = 0.0

    def value(self, metric: str, ff_percent: bool) -> float | None:
        raw = {
            "voc": self.record.voc_v,
            "jsc": self.record.jsc_ma_cm2,
            "ff": self.record.ff,
            "pce": self.record.pce_percent,
        }[metric]
        if raw is None:
            return None
        value = float(raw) * (100 if metric == "ff" and ff_percent else 1)
        return value if math.isfinite(value) else None

    @property
    def usable(self) -> bool:
        return (
            self.included
            and not self.notice
            and (self.record.status != AnalysisStatus.INVALID or self.reviewed)
        )


def _path(path: Path) -> Path:
    """Normalize lexically. Never resolve or stat an untrusted path on the GUI thread."""
    # Reject impossible Windows names before passing them to Qt and natural sorting.
    # Include the server and share portions of UNC paths in the component checks.
    text = str(path)
    if (
        not path.is_absolute()
        or path.suffix.lower() != ".csv"
        or re.search(r'[\x00-\x1f<>"|\ud800-\udfff]', text)
        or any(len(part) > 255 for part in re.split(r"[\\/]", text))
    ):
        raise ValueError("Each source must have an absolute CSV file path")
    return Path(os.path.normpath(path))


def _area(value: object) -> float:
    if not isinstance(value, int | float) or isinstance(value, bool):
        raise ValueError("Expected a numeric pixel area")
    try:
        result = float(value)
    except OverflowError as error:
        raise ValueError("Invalid pixel area") from error
    if not math.isfinite(result) or result <= 0:
        raise ValueError("Pixel area must be positive and finite")
    return result


def _safe_read(path: Path, area: float) -> AnalysisRecord:
    """Never follow a project-supplied UNC, mapped drive, device, junction or symlink."""
    if str(path).startswith(("\\\\", "//")):
        raise ValueError("Network sources require explicit re-import.")
    if os.name == "nt":
        import ctypes

        if not re.fullmatch(r"[A-Za-z]:", path.drive) or any(
            os.path.isreserved(part) for part in path.parts[1:]
        ):
            raise ValueError("Unsafe source path.")
        if ctypes.WinDLL("kernel32").GetDriveTypeW(path.anchor) not in (2, 3, 5, 6):
            raise ValueError("Network or unavailable drive. Re-import this file manually.")
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Linked sources require explicit re-import.")
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Source is not a regular file.")
    return analyze_file(path, pixel_area_cm2=area)


def _restore(sample: Sample) -> None:
    path, area = sample.record.absolute_path, sample.record.pixel_area_cm2
    try:
        sample.record = _safe_read(path, area)
    except OSError:
        sample.notice = "Source missing or unavailable. Re-import the original CSV."
    except ValueError as error:
        sample.notice = str(error)
    else:
        if not sample.record.source_sha256:
            sample.notice = "Source could not be verified. Check the file and re-import it."
        elif sample.accepted_sha256 != sample.record.source_sha256 or sample.accepted_area != area:
            sample.notice = _CHANGED
    if sample.notice:
        sample.included = sample.reviewed = False
    elif sample.record.status == AnalysisStatus.INVALID and not sample.reviewed:
        sample.included = False


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Expected a text field in the box plot project")
    return value


def _flag(value: object) -> bool:
    if not isinstance(value, bool):
        raise ValueError("Expected a true/false setting")
    return value


def _options(settings: dict[str, Any]) -> tuple[str, bool]:
    method = _text(settings.get("whisker", "iqr"))
    if method not in WHISKERS:
        raise ValueError("Unknown whisker method")
    return method, _flag(settings.get("ff_percent", True))


def _cell(value: str) -> str:
    """Neutralize spreadsheet formulas in labels and user-controlled paths."""
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


class BoxProject:
    """Ordered groups referencing one sample per canonical, case-insensitive path."""

    def __init__(self) -> None:
        self.groups: list[Group] = []
        self.items: dict[Path, Sample] = {}
        self._keys: dict[str, Path] = {}

    def _paths(self, paths: Sequence[Path]) -> list[Path]:
        try:
            return list(dict.fromkeys(self._keys[str(_path(p)).casefold()] for p in paths))
        except KeyError as error:
            raise ValueError("File does not belong to this project") from error

    def add(self, records: Sequence[AnalysisRecord]) -> None:
        for record in records:
            path = _path(record.absolute_path)
            area = _area(record.pixel_area_cm2)
            key = str(path).casefold()
            path = self._keys.setdefault(key, path)
            if record.absolute_path != path:
                record = replace(record, absolute_path=path)
            sample = self.items.get(path)
            if sample is None:
                self.items[path] = Sample(
                    record,
                    None,
                    record.status != AnalysisStatus.INVALID,
                    accepted_sha256=record.source_sha256,
                    accepted_area=area,
                )
                continue
            sample.record = record
            if sample.accepted_sha256 != record.source_sha256 or sample.accepted_area != area:
                sample.included = sample.reviewed = False
                sample.notice = _CHANGED
            else:
                sample.notice = ""
                if record.status == AnalysisStatus.INVALID and not sample.reviewed:
                    sample.included = False

    def _group_index(self, name: str) -> int:
        for index, group in enumerate(self.groups):
            if group.name == name:
                return index
        raise ValueError("Unknown group")

    def _group(self, name: str, color: str, old: str | None = None) -> Group:
        name = _text(name).strip()
        if not name or not name.isprintable():
            raise ValueError("Enter a non-empty, single-line group name")
        if any(g.name != old and g.name.casefold() == name.casefold() for g in self.groups):
            raise ValueError("Group names must be unique")
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", _text(color)):
            raise ValueError("Use a #RRGGBB group color")
        return Group(name, color)

    def create_group(self, name: str, color: str) -> None:
        self.groups.append(self._group(name, color))

    def edit_group(self, old: str, name: str, color: str) -> None:
        index = self._group_index(old)
        group = self._group(name, color, old)
        self.groups[index] = group
        for sample in self.items.values():
            if sample.group == old:
                sample.group = group.name

    def remove_group(self, name: str) -> None:
        self.groups.pop(self._group_index(name))
        for sample in self.items.values():
            if sample.group == name:
                sample.group = None

    def move_group(self, name: str, index: int) -> None:
        group = self.groups.pop(self._group_index(name))
        self.groups.insert(max(0, index), group)

    def assign(self, paths: Sequence[Path], name: str | None) -> None:
        if name is not None:
            self._group_index(name)
        for path in self._paths(paths):
            self.items[path].group = name

    def set_included(self, paths: Sequence[Path], included: bool) -> None:
        """Explicit inclusion is the only override of an invalid or changed observation."""
        samples = [self.items[p] for p in self._paths(paths)]
        if included and any(
            not any(sample.value(key, False) is not None for key in METRICS) for sample in samples
        ):
            raise ValueError("Re-import missing files or files without finite metrics first")
        for sample in samples:
            if included and (sample.record.status == AnalysisStatus.INVALID or sample.notice):
                sample.reviewed = True
                sample.notice = ""
                sample.accepted_sha256 = sample.record.source_sha256
                sample.accepted_area = sample.record.pixel_area_cm2
            sample.included = included

    def remove(self, paths: Sequence[Path]) -> None:
        for path in self._paths(paths):
            del self.items[path]
            del self._keys[str(path).casefold()]

    def values(self, group: str, metric: str, ff_percent: bool) -> list[tuple[Path, float]]:
        if metric not in METRICS:
            raise ValueError("Unknown metric")
        return [
            (path, value)
            for path, sample in self.items.items()
            if sample.group == group
            and sample.usable
            and (value := sample.value(metric, ff_percent)) is not None
        ]

    def csv_bytes(self, settings: dict[str, Any], *, raw: bool) -> bytes:
        """Export all source rows or each group's complete per-metric summary."""
        method, percent = _options(settings)
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(RAW_HEADERS if raw else STATS_HEADERS)
        ff_unit = "%" if percent else "fraction"
        if raw:
            for path, sample in self.items.items():
                record = sample.record
                writer.writerow(
                    (
                        _cell(sample.group or ""),
                        _cell(path.name),
                        _cell(str(path)),
                        record.pixel_area_cm2,
                        record.status.value,
                        sample.usable,
                        sample.reviewed,
                        sample.value("voc", percent),
                        sample.value("jsc", percent),
                        sample.value("ff", percent),
                        ff_unit,
                        sample.value("pce", percent),
                        _cell(sample.notice),
                        _cell("; ".join(record.warnings)),
                        _cell("; ".join(record.errors)),
                        record.source_sha256,
                    )
                )
        else:
            for group in self.groups:
                for metric, label, unit in zip(
                    METRICS,
                    ("Voc", "Jsc", "FF", "PCE"),
                    ("V", "mA/cm²", ff_unit, "%"),
                    strict=True,
                ):
                    values = [v for _, v in self.values(group.name, metric, percent)]
                    stats = summarize(values, method)
                    row: list[object] = [_cell(group.name), label, unit, len(values)]
                    if stats is None:
                        row.extend([None] * 9 + [method, None, None, None])
                    else:
                        row.extend(
                            (
                                stats.mean,
                                stats.median,
                                stats.q1,
                                stats.q3,
                                stats.iqr,
                                stats.minimum,
                                stats.maximum,
                                stats.sd,
                                stats.se,
                                method,
                                stats.low,
                                stats.high,
                                len(stats.outliers),
                            )
                        )
                    writer.writerow(row)
        return output.getvalue().encode("utf-8-sig")

    def to_json(self, settings: dict[str, Any]) -> str:
        """Save editable references, never embedded source arrays or trusted metric values."""
        _options(settings)
        return json.dumps(
            {
                "format": _FORMAT,
                "version": 1,
                "settings": settings,
                "groups": [{"name": g.name, "color": g.color} for g in self.groups],
                "items": [
                    {
                        "path": str(path),
                        "area": sample.record.pixel_area_cm2,
                        "sha256": sample.accepted_sha256,
                        "accepted_area": sample.accepted_area,
                        "included": sample.included,
                        "reviewed": sample.reviewed,
                        "group": sample.group,
                    }
                    for path, sample in self.items.items()
                ],
            },
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )

    @classmethod
    def from_json(cls, text: str) -> tuple[BoxProject, dict[str, Any]]:
        """Validate all metadata before opening any local source. Run on a worker."""
        try:
            document = json.loads(text)
            if (
                not isinstance(document, dict)
                or document.get("format") != _FORMAT
                or type(document.get("version")) is not int
                or document["version"] != 1
                or not isinstance(document["groups"], list)
                or not isinstance(document["items"], list)
                or not isinstance(document["settings"], dict)
            ):
                raise ValueError("Unsupported box plot project")
            settings = document["settings"]
            json.dumps(settings, allow_nan=False)
            _options(settings)
            project = cls()
            for group in document["groups"]:
                project.create_group(group["name"], group["color"])
            names = {g.name for g in project.groups}
            for item in document["items"]:
                path = _path(Path(_text(item["path"])))
                key = str(path).casefold()
                group_name = item["group"]
                digest = _text(item["sha256"])
                if (
                    key in project._keys
                    or (group_name is not None and group_name not in names)
                    or (digest and not re.fullmatch(r"[a-f0-9]{64}", digest))
                ):
                    raise ValueError("Duplicate source, invalid group or invalid source hash")
                area = _area(item["area"])
                record = AnalysisRecord(
                    path, Path(path.name), path.name, area, AnalysisStatus.INVALID
                )
                project._keys[key] = path
                project.items[path] = Sample(
                    record,
                    group_name,
                    _flag(item["included"]),
                    _flag(item["reviewed"]),
                    accepted_sha256=digest,
                    accepted_area=_area(item["accepted_area"]),
                )
        except (KeyError, TypeError, RecursionError) as error:
            raise ValueError("Malformed box plot project") from error
        for sample in project.items.values():
            _restore(sample)
        return project, settings
