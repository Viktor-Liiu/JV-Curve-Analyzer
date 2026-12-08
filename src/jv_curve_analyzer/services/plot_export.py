"""Clean, format-specific plot export built from immutable analysis data.

The preferred API in this module accepts :class:`PlotExportRequest` and creates a
new off-screen Matplotlib figure for every render.  The older figure-oriented
helpers remain available for compatibility, but the application UI deliberately
does not use them: exporting must never resize or mutate the live preview.
"""

from __future__ import annotations

import hashlib
import math
import os
import stat
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from io import BytesIO
from pathlib import Path
from typing import Protocol

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from PIL import Image
from PySide6.QtCore import QByteArray, QMimeData
from PySide6.QtGui import QClipboard, QGuiApplication, QImage

from jv_curve_analyzer.core.models import AnalysisRecord
from jv_curve_analyzer.core.overlay import OverlayMode
from jv_curve_analyzer.plotting.plot_limits import EffectivePlotLimits
from jv_curve_analyzer.plotting.plot_options import DEFAULT_PLOT_OPTIONS, PlotOptions
from jv_curve_analyzer.plotting.plot_renderer import render_overlay, render_single_curve
from jv_curve_analyzer.plotting.plot_theme import PUBLICATION_LIGHT_THEME, PlotTheme
from jv_curve_analyzer.services.performance_monitor import measure_performance

PNG_EXPORT_DPI = 300
PNG_FILE_FILTER = "PNG Images (*.png)"
SVG_FILE_FILTER = "SVG Images (*.svg)"
PLOT_EXPORT_FILE_FILTERS = f"{PNG_FILE_FILTER};;{SVG_FILE_FILTER}"

_SINGLE_EXPORT_SIZE = (8.0, 6.4)
_SMALL_OVERLAY_EXPORT_SIZE = (10.0, 6.8)
_MEDIUM_OVERLAY_EXPORT_SIZE = (13.0, 7.8)
_LARGE_OVERLAY_EXPORT_SIZE = (16.0, 9.2)
_SIMPLIFIED_OVERLAY_EXPORT_SIZE = (11.0, 7.2)


class PlotExportFormat(StrEnum):
    """Supported on-disk plot formats."""

    PNG = "png"
    SVG = "svg"

    @property
    def suffix(self) -> str:
        return f".{self.value}"

    @property
    def file_filter(self) -> str:
        return PNG_FILE_FILTER if self is PlotExportFormat.PNG else SVG_FILE_FILTER


@dataclass(frozen=True, slots=True)
class PlotExportRequest:
    """Immutable presentation snapshot used by the off-screen renderer.

    ``records`` contains exactly the records visible in the current preview.  A
    single record uses ``mode=None``; an overlay stores its already-approved
    normal or simplified mode.  Options are presentation-only and never trigger
    parsing or scientific recalculation. The UI snapshots the figure's physical
    size at click time, after Qt has accounted for the display's pixel ratio.
    Headless callers without a preview retain the publication-size defaults.
    """

    records: tuple[AnalysisRecord, ...]
    mode: OverlayMode | None = None
    options: PlotOptions = DEFAULT_PLOT_OPTIONS
    theme: PlotTheme = PUBLICATION_LIGHT_THEME
    selected_count: int | None = None
    limits: EffectivePlotLimits | None = None
    preview_size_inches: tuple[float, float] | None = None

    def __post_init__(self) -> None:
        # Normalize even type-checker-compliant subclasses/inputs so a frozen
        # request cannot retain a caller-owned mutable sequence at runtime.
        object.__setattr__(self, "records", tuple(self.records))
        if not self.records:
            raise ValueError("A plot export request requires at least one record")
        if not isinstance(self.options, PlotOptions):
            raise TypeError("Plot export options must be a PlotOptions value")
        if not isinstance(self.theme, PlotTheme):
            raise TypeError("Plot export theme must be a PlotTheme value")
        if self.limits is not None and not isinstance(self.limits, EffectivePlotLimits):
            raise TypeError("Plot export limits must be an EffectivePlotLimits value")
        if self.preview_size_inches is not None:
            width, height = self.preview_size_inches
            if not all(math.isfinite(v) and v > 0 for v in (width, height)):
                raise ValueError("Preview dimensions must be positive and finite")
            object.__setattr__(self, "preview_size_inches", (float(width), float(height)))

        if len(self.records) == 1:
            if self.mode is not None:
                raise ValueError("A single-curve export must not specify an overlay mode")
            if self.selected_count not in {None, 1}:
                raise ValueError("A single-curve export has exactly one selected record")
            record = self.records[0]
            if not record.is_plottable or record.curve is None or record.metrics is None:
                raise ValueError("The selected record is not exportable")
            return

        if self.mode not in {OverlayMode.NORMAL, OverlayMode.SIMPLIFIED}:
            raise ValueError("An overlay export requires a drawable overlay mode")
        if self.selected_count is not None and self.selected_count < len(self.records):
            raise ValueError("Selected count cannot be smaller than the export preview")
        if not any(record.is_plottable and record.curve is not None for record in self.records):
            raise ValueError("The selected overlay has no exportable curves")

    @classmethod
    def single(
        cls,
        record: AnalysisRecord,
        *,
        options: PlotOptions = DEFAULT_PLOT_OPTIONS,
        theme: PlotTheme = PUBLICATION_LIGHT_THEME,
        limits: EffectivePlotLimits | None = None,
        preview_size_inches: tuple[float, float] | None = None,
    ) -> PlotExportRequest:
        """Create a validated single-curve export request."""
        return cls(
            (record,),
            options=options,
            theme=theme,
            limits=limits,
            preview_size_inches=preview_size_inches,
        )

    @classmethod
    def overlay(
        cls,
        records: Sequence[AnalysisRecord],
        *,
        mode: OverlayMode,
        options: PlotOptions = DEFAULT_PLOT_OPTIONS,
        theme: PlotTheme = PUBLICATION_LIGHT_THEME,
        selected_count: int | None = None,
        limits: EffectivePlotLimits | None = None,
        preview_size_inches: tuple[float, float] | None = None,
    ) -> PlotExportRequest:
        """Create a validated request for an approved overlay preview."""
        return cls(
            tuple(records),
            mode=mode,
            options=options,
            theme=theme,
            selected_count=selected_count,
            limits=limits,
            preview_size_inches=preview_size_inches,
        )

    def with_transparency(self, transparent: bool) -> PlotExportRequest:
        """Return a copy whose export-background choice is explicit."""
        return replace(
            self,
            options=replace(self.options, transparent_background=bool(transparent)),
        )


@dataclass(frozen=True)
class PreparedPlotExport:
    """Lexically validated destination and the format that will be written.

    Constructing this value never queries the filesystem.  Callers running on
    the GUI thread can therefore normalize a native-dialog result even when it
    names an unavailable UNC location.  Filesystem validation belongs in
    :func:`publish_plot_bytes`, which the application runs in a worker.
    """

    target: Path
    image_format: PlotExportFormat

    @property
    def requires_overwrite_confirmation(self) -> bool:
        """Whether a regular file already occupies the destination.

        This compatibility property performs filesystem I/O.  GUI callers must
        not use it; attempt a non-overwriting worker publish and handle
        :class:`FileExistsError` instead.
        """
        return self.target.is_file() or self.target.is_symlink()


@dataclass(frozen=True, slots=True)
class PlotTargetSnapshot:
    """Identity and content fingerprint for one existing export target entry."""

    device: int
    inode: int
    mode: int
    size: int
    modified_ns: int
    changed_ns: int
    sha256: str | None


class PlotExportExistsError(FileExistsError):
    """A no-clobber publish found a target that requires GUI confirmation."""

    def __init__(self, target: Path, snapshot: PlotTargetSnapshot) -> None:
        super().__init__(f"Plot export target already exists: {target}")
        self.target = target
        self.snapshot = snapshot


class PlotExportTargetChangedError(OSError):
    """The confirmed target was replaced or modified before publication."""


class PlotExportCancelled(RuntimeError):
    """A plot publication was cancelled before its atomic commit."""


class ExportablePlot(Protocol):
    """Small interface shared by the single-curve and overlay plot widgets."""

    figure: Figure

    @property
    def can_export(self) -> bool: ...


def render_export_figure(request: PlotExportRequest) -> Figure:
    """Create and populate a new export-sized figure from cached analysis data."""
    match_preview = request.preview_size_inches is not None
    size = request.preview_size_inches or _export_figure_size(request)
    figure = Figure(figsize=size, dpi=100, layout=None)
    if request.mode is None:
        record = request.records[0]
        curve = record.curve
        metrics = record.metrics
        if curve is None or metrics is None:  # guarded by PlotExportRequest
            raise ValueError("The selected record is not exportable")
        render_single_curve(
            figure,
            curve,
            metrics,
            options=request.options,
            theme=request.theme,
            limits=request.limits,
            layout_profile="preview" if match_preview else "export",
        )
        return figure

    artists = render_overlay(
        figure,
        request.records,
        mode=request.mode,
        options=request.options,
        theme=request.theme,
        limits=request.limits,
        # The interactive Qt legend is outside the preview's plot canvas.
        # Inserting a new legend here would shrink the axes and change the layout.
        include_matplotlib_legend=not match_preview and request.mode is OverlayMode.NORMAL,
        layout_profile="preview" if match_preview else "export",
    )
    if not match_preview and request.mode is OverlayMode.SIMPLIFIED:
        selected_count = request.selected_count or len(request.records)
        if selected_count > len(artists.plotted_records):
            summary = (
                f"Previewing {len(artists.plotted_records)} curves from "
                f"{selected_count} selected records; full legend omitted for readability."
            )
        else:
            summary = (
                f"{len(artists.plotted_records)} curves; " "full legend omitted for readability."
            )
        export_summary = figure.text(
            0.5,
            0.025,
            summary,
            ha="center",
            va="bottom",
            color=request.theme.text_color,
            fontsize=8,
        )
        export_summary.set_gid("overlay-export-summary")
    return figure


def render_plot_bytes(
    request: PlotExportRequest,
    image_format: PlotExportFormat,
) -> bytes:
    """Render PNG or SVG bytes without touching a live Qt canvas or figure."""
    resolved_format = PlotExportFormat(image_format)
    with measure_performance(
        f"{resolved_format.value}_export",
        curves=len(request.records),
        destination="memory",
    ) as measurement:
        payload = _render_plot_bytes(request, resolved_format)
        measurement.add_fields(bytes=len(payload))
        return payload


def _render_plot_bytes(
    request: PlotExportRequest,
    image_format: PlotExportFormat,
) -> bytes:
    """Render bytes for a caller that already owns the export timing scope."""
    figure = render_export_figure(request)
    buffer = BytesIO()
    try:
        facecolor = (
            "none" if request.options.transparent_background else request.theme.figure_facecolor
        )
        # An explicit full-canvas box also overrides a user's savefig.bbox=tight.
        # Cropping to the artists would discard the preview margins after resizing.
        match_preview = request.preview_size_inches is not None
        figure.savefig(
            buffer,
            format=image_format.value,
            **(
                {"pil_kwargs": {"compress_level": 1}}
                if image_format is PlotExportFormat.PNG
                else {}
            ),
            dpi=PNG_EXPORT_DPI if image_format is PlotExportFormat.PNG else "figure",
            bbox_inches=figure.bbox_inches.frozen() if match_preview else "tight",
            pad_inches=0.0 if match_preview else 0.08,
            edgecolor="none",
            facecolor=facecolor,
            transparent=request.options.transparent_background,
        )
        payload = buffer.getvalue()
    finally:
        buffer.close()
        figure.clear()
    if not payload:
        raise OSError("Matplotlib produced an empty plot export")
    return payload


@dataclass(frozen=True, slots=True)
class PngRaster:
    """Full canvas at export resolution, detached from the Matplotlib renderer."""

    width: int
    height: int
    rgba: bytes


@dataclass(frozen=True, slots=True)
class EncodedPng:
    """Keep the pixels for native clipboard transfer without a PNG decode."""

    raster: PngRaster
    payload: bytes


def capture_png_raster(request: PlotExportRequest) -> PngRaster:
    """Draw a separate Agg figure on the GUI thread and freeze its pixels."""
    if request.preview_size_inches is None:
        raise ValueError("The PNG snapshot requires a preview canvas size")
    with measure_performance("png_capture", curves=len(request.records)):
        figure = render_export_figure(request)
        original_canvas = figure.canvas
        try:
            figure.set_dpi(PNG_EXPORT_DPI)
            figure.set_edgecolor("none")
            canvas = FigureCanvasAgg(figure)
            canvas.draw()  # type: ignore[no-untyped-call]
            pixels = canvas.buffer_rgba()  # type: ignore[no-untyped-call]
            height, width, _channels = pixels.shape
            return PngRaster(width, height, pixels.tobytes())
        finally:
            figure.clear()
            # Break the figure/canvas cycle so the large Agg buffer is released
            # immediately instead of accumulating between GC passes.
            figure.set_canvas(original_canvas)


def encode_png(raster: PngRaster) -> EncodedPng:
    """Lossless worker step. No Qt, Matplotlib, or live preview state is needed."""
    with measure_performance("png_encode", width=raster.width, height=raster.height):
        with (
            Image.frombuffer(
                "RGBA", (raster.width, raster.height), raster.rgba, "raw", "RGBA", 0, 1
            ) as image,
            BytesIO() as buffer,
        ):
            image.save(buffer, format="PNG", compress_level=1, dpi=(PNG_EXPORT_DPI,) * 2)
            return EncodedPng(raster, buffer.getvalue())


def render_png_bytes(request: PlotExportRequest) -> bytes:
    """Return a 300-DPI PNG generated by the clean off-screen renderer."""
    return render_plot_bytes(request, PlotExportFormat.PNG)


def render_svg_bytes(request: PlotExportRequest) -> bytes:
    """Return vector SVG generated by the clean off-screen renderer."""
    return render_plot_bytes(request, PlotExportFormat.SVG)


def build_plot_mime_data(
    request: PlotExportRequest,
    image_format: PlotExportFormat,
    *,
    png: EncodedPng | None = None,
) -> QMimeData:
    """Build clipboard MIME data with native PNG or SVG representations."""
    resolved_format = PlotExportFormat(image_format)
    if png is not None and resolved_format is not PlotExportFormat.PNG:
        raise ValueError("PNG data cannot be used for a vector export")
    payload = png.payload if png is not None else render_plot_bytes(request, resolved_format)
    mime_data = QMimeData()
    if resolved_format is PlotExportFormat.PNG:
        if png is None:
            image = QImage.fromData(payload)
        else:
            raster = png.raster
            # Own the memory after the Python snapshot leaves scope. QImage
            # constructors taking external storage otherwise borrow the buffer.
            image = QImage(
                raster.rgba,
                raster.width,
                raster.height,
                raster.width * 4,
                QImage.Format.Format_RGBA8888,
            ).copy()
            image.setDotsPerMeterX(round(PNG_EXPORT_DPI / 0.0254))
            image.setDotsPerMeterY(round(PNG_EXPORT_DPI / 0.0254))
        if image.isNull():
            raise OSError("Qt could not decode the rendered PNG")
        mime_data.setData("image/png", QByteArray(payload))
        mime_data.setImageData(image)
    else:
        mime_data.setData("image/svg+xml", QByteArray(payload))
        mime_data.setText(payload.decode("utf-8"))
    return mime_data


def copy_plot_to_clipboard(
    request: PlotExportRequest,
    image_format: PlotExportFormat,
    *,
    clipboard: QClipboard | None = None,
    png: EncodedPng | None = None,
) -> None:
    """Render a clean plot and transfer its MIME data to the Qt clipboard."""
    target_clipboard = clipboard if clipboard is not None else QGuiApplication.clipboard()
    if target_clipboard is None:
        raise RuntimeError("The Qt clipboard is not available")
    resolved_format = PlotExportFormat(image_format)
    mime_type = "image/png" if resolved_format is PlotExportFormat.PNG else "image/svg+xml"
    target_clipboard.setMimeData(build_plot_mime_data(request, resolved_format, png=png))
    published = target_clipboard.mimeData()
    if published is None or not published.hasFormat(mime_type):
        format_name = resolved_format.value.upper()
        raise RuntimeError(f"The system clipboard did not accept the {format_name} plot")


def export_plot_request(
    request: PlotExportRequest,
    prepared: PreparedPlotExport,
    *,
    overwrite: bool = False,
) -> Path:
    """Render an immutable request and atomically publish its PNG or SVG bytes.

    This synchronous compatibility helper is useful in command-line and test
    contexts.  GUI code should capture bytes with :func:`render_plot_bytes`,
    then call :func:`publish_plot_bytes` from a bounded worker so network-path
    probes and writes cannot block the Qt event loop.
    """
    payload = render_plot_bytes(request, prepared.image_format)
    return publish_plot_bytes(payload, prepared, overwrite=overwrite)


def publish_plot_bytes(
    payload: bytes,
    prepared: PreparedPlotExport,
    *,
    overwrite: bool = False,
    expected_target: PlotTargetSnapshot | None = None,
    cancel_requested: Callable[[], bool] | None = None,
) -> Path:
    """Atomically publish already-rendered plot bytes to a validated target.

    Every filesystem operation, including target and parent probes, happens in
    this function.  It is therefore suitable as the entry point for a daemon
    worker after the GUI thread has captured an immutable ``bytes`` payload.
    """
    if not isinstance(payload, bytes):
        raise TypeError("Plot export payload must be immutable bytes")
    if not payload:
        raise OSError("Matplotlib produced an empty plot export")

    _raise_if_publish_cancelled(cancel_requested)
    target = prepared.target
    confirmed_target = _validate_publish_target(
        target,
        overwrite=overwrite,
        expected_target=expected_target,
    )
    _raise_if_publish_cancelled(cancel_requested)
    with measure_performance(
        "plot_export_publish",
        image_format=prepared.image_format.value,
        target=target.name,
    ) as measurement:
        descriptor, temporary_name = tempfile.mkstemp(
            dir=target.parent,
            prefix=f".{target.stem}-",
            suffix=prepared.image_format.suffix,
        )
        temporary_path = Path(temporary_name)
        try:
            _raise_if_publish_cancelled(cancel_requested)
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            _raise_if_publish_cancelled(cancel_requested)
            if overwrite and confirmed_target is not None:
                _require_unchanged_target(target, confirmed_target)
                _raise_if_publish_cancelled(cancel_requested)
                os.replace(temporary_path, target)
            else:
                try:
                    _publish_without_overwrite(temporary_path, target)
                except FileExistsError as error:
                    snapshot = snapshot_plot_export_target(target)
                    raise PlotExportExistsError(target, snapshot) from error
            measurement.add_fields(bytes=len(payload))
            return target
        finally:
            try:
                os.close(descriptor)
            except OSError:
                pass
            temporary_path.unlink(missing_ok=True)


def plot_export_format_from_filter(selected_filter: str) -> PlotExportFormat:
    """Translate one of the Qt save-dialog filters into a supported format."""
    normalized = selected_filter.strip().casefold()
    filter_formats = {
        PNG_FILE_FILTER.casefold(): PlotExportFormat.PNG,
        SVG_FILE_FILTER.casefold(): PlotExportFormat.SVG,
    }
    try:
        return filter_formats[normalized]
    except KeyError as error:
        raise ValueError(f"Unsupported plot export filter: {selected_filter!r}") from error


def prepare_plot_export_target(
    target: str | Path,
    *,
    selected_filter: str | None = None,
    default_format: PlotExportFormat = PlotExportFormat.PNG,
) -> PreparedPlotExport:
    """Lexically validate a target and normalize its suffix without filesystem I/O.

    A non-empty ``selected_filter`` is authoritative, matching native save-dialog
    behavior when the user changes the format selector. Without a filter, a
    recognized suffix is used; a suffix-less path receives ``default_format``.
    Existing files are retained for worker-side overwrite handling.  Parent
    existence, directory checks, and target existence are deliberately deferred
    to the publish operation so unavailable network paths never block the GUI.
    """
    raw_target = str(target).strip()
    if not raw_target:
        raise ValueError("A plot export filename is required")

    path = Path(raw_target).expanduser()
    if not path.name:
        raise ValueError("A plot export filename is required")
    requested_format = (
        plot_export_format_from_filter(selected_filter)
        if selected_filter is not None and selected_filter.strip()
        else None
    )
    suffix_format = _format_from_suffix(path.suffix)
    if requested_format is not None:
        image_format = requested_format
    elif suffix_format is not None:
        image_format = suffix_format
    elif not path.suffix:
        image_format = PlotExportFormat(default_format)
    else:
        raise ValueError(f"Unsupported plot export extension {path.suffix!r}; use .png or .svg")

    normalized_target = path.with_suffix(image_format.suffix)
    return PreparedPlotExport(normalized_target, image_format)


def snapshot_plot_export_target(target: str | Path) -> PlotTargetSnapshot:
    """Capture an existing target entry without following a final symlink."""
    path = Path(target)
    try:
        before = os.lstat(path)
    except FileNotFoundError:
        raise FileNotFoundError(f"Plot export target does not exist: {path}") from None
    if stat.S_ISDIR(before.st_mode):
        raise IsADirectoryError(f"Plot export target is a directory: {path}")

    digest: str | None = None
    if stat.S_ISREG(before.st_mode):
        hasher = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                hasher.update(chunk)
        digest = hasher.hexdigest()

    try:
        after = os.lstat(path)
    except FileNotFoundError:
        raise PlotExportTargetChangedError(
            "The plot export target changed while it was being validated"
        ) from None
    if _stat_signature(before) != _stat_signature(after):
        raise PlotExportTargetChangedError(
            "The plot export target changed while it was being validated"
        )
    return _snapshot_from_stat(after, sha256=digest)


def export_current_plot(
    plot: ExportablePlot,
    prepared: PreparedPlotExport,
    *,
    overwrite: bool = False,
) -> Path:
    """Export the current single or overlay plot after caller-confirmed overwrite."""
    if not plot.can_export:
        raise RuntimeError("No currently displayed plot is available to export")
    return export_plot_figure(plot.figure, prepared, overwrite=overwrite)


def export_plot_figure(
    figure: Figure,
    prepared: PreparedPlotExport,
    *,
    overwrite: bool = False,
) -> Path:
    """Render a figure to a sibling temporary file, then publish it safely.

    With the default ``overwrite=False``, an existing target is never changed.
    Callers should show their overwrite prompt and pass ``overwrite=True`` only
    after confirmation.
    """
    target = prepared.target
    confirmed_target = _validate_publish_target(target, overwrite=overwrite)

    with measure_performance(
        f"{prepared.image_format.value}_export",
        target=target.name,
    ) as measurement:
        descriptor, temporary_name = tempfile.mkstemp(
            dir=target.parent,
            prefix=f".{target.stem}-",
            suffix=prepared.image_format.suffix,
        )
        os.close(descriptor)
        temporary_path = Path(temporary_name)
        try:
            figure.savefig(
                temporary_path,
                format=prepared.image_format.value,
                dpi=PNG_EXPORT_DPI if prepared.image_format is PlotExportFormat.PNG else "figure",
                bbox_inches=figure.bbox_inches.frozen(),
                edgecolor="none",
            )
            if not temporary_path.is_file():
                raise OSError("Matplotlib did not produce a plot export")
            export_size = temporary_path.stat().st_size
            if export_size == 0:
                raise OSError("Matplotlib produced an empty plot export")

            if overwrite and confirmed_target is not None:
                _require_unchanged_target(target, confirmed_target)
                os.replace(temporary_path, target)
            else:
                _publish_without_overwrite(temporary_path, target)
            measurement.add_fields(bytes=export_size)
            return target
        finally:
            temporary_path.unlink(missing_ok=True)


def _format_from_suffix(suffix: str) -> PlotExportFormat | None:
    normalized = suffix.casefold()
    if normalized == PlotExportFormat.PNG.suffix:
        return PlotExportFormat.PNG
    if normalized == PlotExportFormat.SVG.suffix:
        return PlotExportFormat.SVG
    return None


def _export_figure_size(request: PlotExportRequest) -> tuple[float, float]:
    if request.mode is None:
        return _SINGLE_EXPORT_SIZE
    plottable_count = sum(record.is_plottable for record in request.records)
    if request.mode is OverlayMode.SIMPLIFIED or plottable_count > 50:
        return _SIMPLIFIED_OVERLAY_EXPORT_SIZE
    if plottable_count <= 8:
        return _SMALL_OVERLAY_EXPORT_SIZE
    if plottable_count <= 20:
        return _MEDIUM_OVERLAY_EXPORT_SIZE
    return _LARGE_OVERLAY_EXPORT_SIZE


def _validate_publish_target(
    target: Path,
    *,
    overwrite: bool,
    expected_target: PlotTargetSnapshot | None = None,
) -> PlotTargetSnapshot | None:
    try:
        parent_stat = os.stat(target.parent)
    except FileNotFoundError:
        raise FileNotFoundError(f"Plot export directory does not exist: {target.parent}") from None
    if not stat.S_ISDIR(parent_stat.st_mode):
        raise NotADirectoryError(f"Plot export parent is not a directory: {target.parent}")

    try:
        current_target = snapshot_plot_export_target(target)
    except FileNotFoundError:
        current_target = None

    if not overwrite and current_target is not None:
        raise PlotExportExistsError(target, current_target)
    if expected_target is not None and current_target != expected_target:
        raise PlotExportTargetChangedError(
            "The plot export target changed after overwrite confirmation; "
            "the replacement was not written"
        )
    # A synchronous compatibility caller may request overwrite without an
    # earlier GUI probe. Capture the current identity now and verify it again
    # immediately before replacement.
    return expected_target if expected_target is not None else current_target


def _require_unchanged_target(target: Path, expected: PlotTargetSnapshot) -> None:
    try:
        current = snapshot_plot_export_target(target)
    except FileNotFoundError:
        current = None
    if current != expected:
        raise PlotExportTargetChangedError(
            "The plot export target changed after overwrite confirmation; "
            "the replacement was not written"
        )


def _snapshot_from_stat(
    target_stat: os.stat_result,
    *,
    sha256: str | None,
) -> PlotTargetSnapshot:
    return PlotTargetSnapshot(
        device=target_stat.st_dev,
        inode=target_stat.st_ino,
        mode=target_stat.st_mode,
        size=target_stat.st_size,
        modified_ns=target_stat.st_mtime_ns,
        changed_ns=target_stat.st_ctime_ns,
        sha256=sha256,
    )


def _stat_signature(target_stat: os.stat_result) -> tuple[int, int, int, int, int, int]:
    return (
        target_stat.st_dev,
        target_stat.st_ino,
        target_stat.st_mode,
        target_stat.st_size,
        target_stat.st_mtime_ns,
        target_stat.st_ctime_ns,
    )


def _raise_if_publish_cancelled(
    cancel_requested: Callable[[], bool] | None,
) -> None:
    if cancel_requested is not None and cancel_requested():
        raise PlotExportCancelled("Plot export was cancelled before publication")


def _publish_without_overwrite(temporary_path: Path, target: Path) -> None:
    """Atomically publish without ever exposing a partial destination file."""
    if os.name == "nt":
        # Windows rename is atomic on one volume and fails rather than replacing
        # an existing destination. The temporary file is created beside target.
        os.rename(temporary_path, target)
        return
    # Hard-link creation provides the same atomic no-clobber property on POSIX.
    # If the filesystem does not support it, fail safely instead of copying into
    # a visible destination that another process could observe half-written.
    os.link(temporary_path, target)
