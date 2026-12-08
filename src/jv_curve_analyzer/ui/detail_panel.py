"""Right-side single-curve and overlay preview panel."""

from __future__ import annotations

from collections.abc import Sequence
from enum import StrEnum

from matplotlib.figure import Figure
from PySide6.QtCore import QByteArray, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from jv_curve_analyzer.core.models import AnalysisRecord
from jv_curve_analyzer.core.overlay import OverlayPlan, build_overlay_plan
from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.plotting.plot_limits import DEFAULT_PLOT_LIMITS, PlotLimits
from jv_curve_analyzer.plotting.plot_options import DEFAULT_PLOT_OPTIONS, PlotOptions
from jv_curve_analyzer.services.performance_monitor import (
    measure_performance,
    record_idle_event,
    trace_idle_callback,
)
from jv_curve_analyzer.services.plot_export import PlotExportRequest
from jv_curve_analyzer.ui.analysis_details_widget import AnalysisDetailsWidget
from jv_curve_analyzer.ui.axis_limits_controls import AxisLimitsControls
from jv_curve_analyzer.ui.overlay_details_widget import OverlayDetailsWidget
from jv_curve_analyzer.ui.overlay_plot import OverlayPlotWidget
from jv_curve_analyzer.ui.plot_controls import PlotControls
from jv_curve_analyzer.ui.single_curve_plot import SingleCurvePlotWidget

PLOT_MINIMUM_WIDTH = 460
PLOT_MINIMUM_HEIGHT = 320
VERY_COMPACT_PLOT_MINIMUM_HEIGHT = 220
VERY_COMPACT_EXPANDED_PLOT_MINIMUM_HEIGHT = 120
DETAILS_BODY_MINIMUM_HEIGHT = 150
DETAILS_BODY_PREFERRED_HEIGHT = 200
DETAILS_BODY_MAXIMUM_HEIGHT = 240
# Compatibility alias retained for callers that used the former constant.
DETAILS_MINIMUM_HEIGHT = DETAILS_BODY_MINIMUM_HEIGHT
DETAILS_HEADER_HEIGHT = 28
DETAILS_LAYOUT_SPACING = 2
COMPACT_ENTER_HEIGHT = 700
COMPACT_LEAVE_HEIGHT = 740
VERY_COMPACT_ENTER_HEIGHT = 580
VERY_COMPACT_LEAVE_HEIGHT = 620


class ResponsiveMode(StrEnum):
    NORMAL = "normal"
    COMPACT = "compact"
    VERY_COMPACT = "very_compact"


class DetailPanel(QWidget):
    """Switch the saved vertical split between single and multi-record modes."""

    plot_options_changed = Signal(object)
    plot_limits_changed = Signal(object)
    copy_png_requested = Signal()
    save_png_requested = Signal()
    copy_svg_requested = Signal()
    save_svg_requested = Signal()
    details_preference_changed = Signal(object)
    responsive_mode_changed = Signal(str)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        options: PlotOptions = DEFAULT_PLOT_OPTIONS,
        plot_limits: PlotLimits = DEFAULT_PLOT_LIMITS,
        last_manual_limits: PlotLimits | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("detail_panel")
        self._current_records: tuple[AnalysisRecord, ...] = ()
        self._responsive_mode = ResponsiveMode.NORMAL
        self._details_user_preference: bool | None = None
        self._details_expanded = True
        self._splitter_restore_pending_validation = False
        self._pending_splitter_state: QByteArray | bytes | bytearray | memoryview[int] | None = None
        self._splitter_validation_queued = False
        self._default_splitter_sizes_pending = False
        self._last_expanded_body_height = DETAILS_BODY_PREFERRED_HEIGHT

        self.splitter = QSplitter(Qt.Orientation.Vertical, self)
        self.splitter.setObjectName("detail_splitter")
        self.splitter.setChildrenCollapsible(False)
        self._default_splitter_handle_width = self.splitter.handleWidth()

        self.plot_page = QWidget(self.splitter)
        self.plot_page.setObjectName("detail_plot_page")
        self.plot_stack = QStackedWidget(self.plot_page)
        self.plot_stack.setObjectName("detail_plot_stack")
        self.plot_stack.setMinimumSize(PLOT_MINIMUM_WIDTH, PLOT_MINIMUM_HEIGHT)
        self.plot_widget = SingleCurvePlotWidget(
            self.plot_stack,
            options=options,
            plot_limits=plot_limits,
        )
        self.overlay_plot_widget = OverlayPlotWidget(
            self.plot_stack,
            options=options,
            plot_limits=plot_limits,
        )
        self.plot_widget.setMinimumSize(PLOT_MINIMUM_WIDTH, PLOT_MINIMUM_HEIGHT)
        self.overlay_plot_widget.setMinimumSize(PLOT_MINIMUM_WIDTH, PLOT_MINIMUM_HEIGHT)
        self.plot_stack.addWidget(self.plot_widget)
        self.plot_stack.addWidget(self.overlay_plot_widget)
        self.plot_controls = PlotControls(options, self.plot_page)
        self.axis_limits_controls = AxisLimitsControls(
            plot_limits,
            self.plot_page,
            last_manual_limits=last_manual_limits,
        )
        self.plot_controls.add_limits_tab(self.axis_limits_controls)
        plot_page_layout = QVBoxLayout(self.plot_page)
        plot_page_layout.setContentsMargins(0, 0, 0, 0)
        plot_page_layout.setSpacing(4)
        plot_page_layout.addWidget(self.plot_stack, 1)
        plot_page_layout.addWidget(self.plot_controls)

        self.details_container = QWidget(self.splitter)
        self.details_container.setObjectName("detail_content_container")
        self.details_container.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        self.details_toggle = QToolButton(self.details_container)
        self.details_toggle.setObjectName("details_toggle")
        self.details_toggle.setText(tr("Details"))
        self.details_toggle.setCheckable(True)
        self.details_toggle.setChecked(True)
        self.details_toggle.setArrowType(Qt.ArrowType.DownArrow)
        self.details_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.details_toggle.setAccessibleName(tr("Show or hide analysis details"))
        self.details_toggle.setToolTip(tr("Collapse the analysis details panel"))
        self.details_toggle.clicked.connect(self._details_toggle_clicked)
        self.details_mode_label = QLabel(self.details_container)
        self.details_mode_label.setObjectName("details_responsive_mode")
        self.details_mode_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.details_mode_label.setStyleSheet("color: palette(mid);")

        details_header = QWidget(self.details_container)
        details_header.setObjectName("details_header")
        details_header.setFixedHeight(DETAILS_HEADER_HEIGHT)
        details_header_layout = QHBoxLayout(details_header)
        details_header_layout.setContentsMargins(0, 0, 2, 0)
        details_header_layout.setSpacing(4)
        details_header_layout.addWidget(self.details_toggle)
        details_header_layout.addStretch(1)
        details_header_layout.addWidget(self.details_mode_label)

        self.details_stack = QStackedWidget(self.details_container)
        self.details_stack.setObjectName("detail_content_stack")
        # QStackedWidget otherwise reports the largest hidden page's size hint.
        # Its tabbed/table pages can contract to the explicit minimum and must
        # not make the lower pane steal height from the plot while hidden.
        self.details_stack.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Ignored,
        )
        self.details_stack.setMinimumHeight(DETAILS_BODY_MINIMUM_HEIGHT)
        self.details_widget = AnalysisDetailsWidget()
        self.details_scroll = _scroll_page(self.details_widget, "analysis_details_scroll")
        self.overlay_details_widget = OverlayDetailsWidget()
        self.overlay_details_scroll = _scroll_page(
            self.overlay_details_widget,
            "overlay_details_scroll",
        )
        self.details_stack.addWidget(self.details_scroll)
        self.details_stack.addWidget(self.overlay_details_scroll)

        details_layout = QVBoxLayout(self.details_container)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.setSpacing(DETAILS_LAYOUT_SPACING)
        details_layout.addWidget(details_header)
        details_layout.addWidget(self.details_stack, 1)

        self.splitter.addWidget(self.plot_page)
        self.splitter.addWidget(self.details_container)
        self.splitter.setCollapsible(0, False)
        self.splitter.setCollapsible(1, False)
        self.splitter.setStretchFactor(0, 4)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([640, 160])
        self.splitter.splitterMoved.connect(self._splitter_moved)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(self.splitter, 1)
        self.plot_controls.options_changed.connect(self._controls_options_changed)
        self.axis_limits_controls.limits_changed.connect(self._controls_limits_changed)
        self.plot_controls.copy_png_requested.connect(self.copy_png_requested.emit)
        self.plot_controls.save_png_requested.connect(self.save_png_requested.emit)
        self.plot_controls.copy_svg_requested.connect(self.copy_svg_requested.emit)
        self.plot_controls.save_svg_requested.connect(self.save_svg_requested.emit)
        self._set_details_expanded(True)
        self._update_responsive_mode_label()
        self.show_empty()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._update_responsive_mode(event.size().height())
        if self._default_splitter_sizes_pending:
            self.set_default_splitter_sizes()
        if self._splitter_restore_pending_validation:
            self._queue_splitter_validation()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        if self._default_splitter_sizes_pending:
            self.set_default_splitter_sizes()
        if self._splitter_restore_pending_validation:
            self._queue_splitter_validation()

    @property
    def current_records(self) -> tuple[AnalysisRecord, ...]:
        return self._current_records

    @property
    def responsive_mode(self) -> ResponsiveMode:
        return self._responsive_mode

    @property
    def details_expanded(self) -> bool:
        return self._details_expanded

    @property
    def details_user_preference(self) -> bool | None:
        return self._details_user_preference

    @property
    def last_expanded_body_height(self) -> int:
        """Return the validated body height retained across a collapse."""
        return self._last_expanded_body_height

    def set_last_expanded_body_height(self, height: int | None) -> None:
        """Restore a practical persisted body height or the safe default."""
        self._last_expanded_body_height = _validated_expanded_body_height(height)

    def set_details_preference(self, expanded: bool | None) -> None:
        """Restore an explicit preference without treating it as a user click."""
        if expanded is not None and not isinstance(expanded, bool):
            raise TypeError("Details preference must be a bool or None")
        self._details_user_preference = expanded
        self._apply_responsive_details_policy()

    def restore_splitter_state_safely(self, state: object) -> bool:
        """Queue a non-pathological splitter restore until layout geometry exists."""
        if not isinstance(state, (QByteArray, bytes, bytearray, memoryview)):
            return False
        if not self.isVisible():
            self._pending_splitter_state = state
            self._splitter_restore_pending_validation = True
            return True
        if not self.splitter.restoreState(state):
            return False
        return self._validate_restored_splitter_sizes()

    @trace_idle_callback("details_splitter_restore")
    def _validate_restored_splitter_sizes(self) -> bool:
        self._splitter_restore_pending_validation = False
        self._splitter_validation_queued = False
        pending_state = self._pending_splitter_state
        self._pending_splitter_state = None
        if pending_state is not None and not self.splitter.restoreState(pending_state):
            self.set_default_splitter_sizes()
            return False
        if self.splitter.orientation() != Qt.Orientation.Vertical:
            self._restore_splitter_invariants()
            self.set_default_splitter_sizes()
            return False
        self._restore_splitter_invariants()
        sizes = self.splitter.sizes()
        minimum_plot_section = self._minimum_plot_section_height()
        minimum_details_section = (
            DETAILS_HEADER_HEIGHT
            if not self._details_expanded
            else _details_section_height(DETAILS_BODY_MINIMUM_HEIGHT)
        )
        maximum_details_section = (
            DETAILS_HEADER_HEIGHT
            if not self._details_expanded
            else _details_section_height(DETAILS_BODY_MAXIMUM_HEIGHT)
        )
        if (
            len(sizes) != 2
            or sizes[0] < minimum_plot_section
            or sizes[1] < minimum_details_section
            or sizes[1] > maximum_details_section
            or sizes[0] <= sizes[1]
        ):
            self.set_default_splitter_sizes()
            return False
        if self._details_expanded:
            self._remember_current_expanded_height()
        return True

    def set_default_splitter_sizes(self) -> None:
        """Apply a plot-first layout with a protected practical Details body."""
        self._restore_splitter_invariants()
        if not self.isVisible():
            self._default_splitter_sizes_pending = True
            return
        self._default_splitter_sizes_pending = False
        available = self._available_splitter_section_height()
        if not self._details_expanded:
            details_size = DETAILS_HEADER_HEIGHT
        else:
            desired = _details_section_height(self._last_expanded_body_height)
            practical_minimum = _details_section_height(DETAILS_BODY_MINIMUM_HEIGHT)
            practical_maximum = _details_section_height(DETAILS_BODY_MAXIMUM_HEIGHT)
            plot_budget = max(1, available - self._minimum_plot_section_height())
            details_size = min(practical_maximum, desired, plot_budget)
            details_size = max(practical_minimum, details_size)
        self.splitter.setSizes([max(1, available - details_size), details_size])

    def _restore_splitter_invariants(self) -> None:
        """Reassert invariants that an opaque foreign QSplitter state can alter."""
        self.splitter.setOrientation(Qt.Orientation.Vertical)
        self.splitter.setHandleWidth(self._default_splitter_handle_width)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setCollapsible(0, False)
        self.splitter.setCollapsible(1, False)

    @property
    def can_export(self) -> bool:
        if self.plot_stack.currentWidget() is self.overlay_plot_widget:
            return self.overlay_plot_widget.can_export
        return self.plot_widget.can_export

    @property
    def current_figure(self) -> Figure | None:
        """Return the live figure for legacy inspection, never for application export."""
        if self.plot_stack.currentWidget() is self.overlay_plot_widget:
            return self.overlay_plot_widget.figure if self.overlay_plot_widget.can_export else None
        return self.plot_widget.figure if self.plot_widget.can_export else None

    @property
    def current_export_request(self) -> PlotExportRequest | None:
        """Freeze the visible canvas size and content before any save dialog opens."""
        if self.plot_stack.currentWidget() is self.overlay_plot_widget:
            widget = self.overlay_plot_widget
            if not widget.can_export or not widget.plotted_records:
                return None
            return PlotExportRequest.overlay(
                widget.plotted_records,
                mode=widget.mode,
                options=widget.options,
                theme=widget.theme,
                selected_count=len(self._current_records),
                limits=widget.effective_limits,
                preview_size_inches=(widget.figure.get_figwidth(), widget.figure.get_figheight()),
            )

        record = self.plot_widget.current_record
        if not self.plot_widget.can_export or record is None:
            return None
        return PlotExportRequest.single(
            record,
            options=self.plot_widget.options,
            theme=self.plot_widget.theme,
            limits=self.plot_widget.effective_limits,
            preview_size_inches=(
                self.plot_widget.figure.get_figwidth(),
                self.plot_widget.figure.get_figheight(),
            ),
        )

    def set_plot_options(self, options: PlotOptions) -> None:
        """Restore visual preferences without emitting a persistence request."""
        self.plot_controls.set_options(options)
        self._apply_plot_options(options)

    def set_plot_limits(self, plot_limits: PlotLimits) -> None:
        """Restore display-only limits without emitting a persistence request."""
        self.axis_limits_controls.set_plot_limits(plot_limits)
        self._apply_plot_limits(plot_limits)

    def set_export_enabled(self, enabled: bool) -> None:
        """Enable explicit copy/save actions when the displayed data is authoritative."""
        self.plot_controls.set_export_enabled(enabled and self.can_export)

    def show_empty(self, message: str = "Select one or more analyzed files to preview.") -> None:
        self._current_records = ()
        self.plot_stack.setCurrentWidget(self.plot_widget)
        self.plot_widget.show_empty(message)
        self.overlay_plot_widget.clear()
        self.details_widget.show_empty()
        self.overlay_details_widget.clear()
        self.details_stack.setCurrentWidget(self.details_scroll)
        self.plot_controls.set_overlay_mode(False)
        self.plot_controls.set_export_enabled(False)

    def show_records(self, records: Sequence[AnalysisRecord]) -> OverlayPlan | None:
        """Render a small selection, returning a plan if confirmation is required."""
        selected = tuple(records)
        if not selected:
            self.show_empty()
            return None
        if len(selected) == 1:
            self._show_single(selected[0])
            return None

        plan = build_overlay_plan(selected)
        if plan.confirmation_required:
            return plan
        self.show_overlay_plan(plan)
        return plan

    def show_overlay_plan(self, plan: OverlayPlan) -> None:
        """Render an already approved overlay plan without changing its selection scope."""
        if plan.confirmation_required:
            raise ValueError("A large overlay plan must be approved before it is rendered")
        self._current_records = plan.selected_records
        self.details_widget.show_empty()
        self.overlay_details_widget.set_plan(plan)
        self.details_stack.setCurrentWidget(self.overlay_details_scroll)

        if len(plan.plottable_records) == 1:
            self.overlay_plot_widget.clear()
            self.plot_widget.set_record(plan.plottable_records[0])
            self.plot_stack.setCurrentWidget(self.plot_widget)
            self.plot_controls.set_overlay_mode(False)
            self._sync_axis_limit_values()
            return

        self.plot_widget.clear()
        self.overlay_plot_widget.set_records(
            plan.selected_records,
            preview_records=plan.preview_records,
            mode=plan.render_mode,
        )
        self.plot_stack.setCurrentWidget(self.overlay_plot_widget)
        self.plot_controls.set_overlay_mode(True)
        self._sync_axis_limit_values()

    def _show_single(self, record: AnalysisRecord) -> None:
        self._current_records = (record,)
        self.overlay_plot_widget.clear()
        self.overlay_details_widget.clear()
        self.plot_widget.set_record(record)
        self.details_widget.set_record(record)
        self.plot_stack.setCurrentWidget(self.plot_widget)
        self.details_stack.setCurrentWidget(self.details_scroll)
        self.plot_controls.set_overlay_mode(False)
        self._sync_axis_limit_values()

    def _controls_options_changed(self, options_object: object) -> None:
        if not isinstance(options_object, PlotOptions):
            return
        self._apply_plot_options(options_object)
        self.plot_options_changed.emit(options_object)

    def _controls_limits_changed(self, limits_object: object) -> None:
        if not isinstance(limits_object, PlotLimits):
            return
        self._apply_plot_limits(limits_object)
        self.plot_limits_changed.emit(limits_object)

    def _apply_plot_options(self, options: PlotOptions) -> None:
        """Rerender only the visible cached plot and prime the hidden renderer."""
        if self.plot_stack.currentWidget() is self.overlay_plot_widget:
            self.overlay_plot_widget.set_options(options)
            self.plot_widget.options = options
        else:
            self.plot_widget.set_options(options)
            self.overlay_plot_widget.options = options
        self._sync_axis_limit_values()

    def _apply_plot_limits(self, plot_limits: PlotLimits) -> None:
        """Rerender only the visible cached plot while priming the hidden renderer."""
        with measure_performance(
            "axis_limit_update",
            mode="automatic" if plot_limits.auto else "manual",
        ):
            if self.plot_stack.currentWidget() is self.overlay_plot_widget:
                self.overlay_plot_widget.set_plot_limits(plot_limits)
                self.plot_widget.plot_limits = plot_limits
            else:
                self.plot_widget.set_plot_limits(plot_limits)
                self.overlay_plot_widget.plot_limits = plot_limits
            self._sync_axis_limit_values()

    def _sync_axis_limit_values(self) -> None:
        if self.plot_stack.currentWidget() is self.overlay_plot_widget:
            effective = self.overlay_plot_widget.effective_limits
        else:
            effective = self.plot_widget.effective_limits
        self.axis_limits_controls.update_effective_limits(effective)

    def _details_toggle_clicked(self, expanded: bool) -> None:
        self._details_user_preference = bool(expanded)
        self._apply_responsive_details_policy()
        record_idle_event("details_toggle", expanded=self._details_user_preference)
        self.details_preference_changed.emit(self._details_user_preference)

    def _update_responsive_mode(self, available_height: int) -> None:
        previous = self._responsive_mode
        if previous is ResponsiveMode.NORMAL:
            if available_height < VERY_COMPACT_ENTER_HEIGHT:
                resolved = ResponsiveMode.VERY_COMPACT
            elif available_height < COMPACT_ENTER_HEIGHT:
                resolved = ResponsiveMode.COMPACT
            else:
                resolved = ResponsiveMode.NORMAL
        elif previous is ResponsiveMode.COMPACT:
            if available_height < VERY_COMPACT_ENTER_HEIGHT:
                resolved = ResponsiveMode.VERY_COMPACT
            elif available_height > COMPACT_LEAVE_HEIGHT:
                resolved = ResponsiveMode.NORMAL
            else:
                resolved = ResponsiveMode.COMPACT
        else:
            if available_height > COMPACT_LEAVE_HEIGHT:
                resolved = ResponsiveMode.NORMAL
            elif available_height > VERY_COMPACT_LEAVE_HEIGHT:
                resolved = ResponsiveMode.COMPACT
            else:
                resolved = ResponsiveMode.VERY_COMPACT

        if resolved is previous:
            return
        self._responsive_mode = resolved
        plot_minimum = (
            VERY_COMPACT_PLOT_MINIMUM_HEIGHT
            if resolved is ResponsiveMode.VERY_COMPACT
            else PLOT_MINIMUM_HEIGHT
        )
        self.plot_stack.setMinimumHeight(plot_minimum)
        self.plot_widget.setMinimumHeight(plot_minimum)
        self.overlay_plot_widget.setMinimumHeight(plot_minimum)
        self._apply_responsive_details_policy()
        self._update_responsive_mode_label()
        self.responsive_mode_changed.emit(resolved.value)

    def _apply_responsive_details_policy(self) -> None:
        expanded = self._details_user_preference is True or (
            self._details_user_preference is None and self._responsive_mode is ResponsiveMode.NORMAL
        )
        self._set_details_expanded(expanded)

    def _set_details_expanded(self, expanded: bool) -> None:
        changed = self._details_expanded != bool(expanded)
        if changed and self._details_expanded:
            self._remember_current_expanded_height()
        self._details_expanded = bool(expanded)
        with QSignalBlocker(self.details_toggle):
            self.details_toggle.setChecked(self._details_expanded)
        self.details_toggle.setArrowType(
            Qt.ArrowType.DownArrow if self._details_expanded else Qt.ArrowType.RightArrow
        )
        self.details_toggle.setToolTip(
            tr("Collapse the analysis details panel")
            if self._details_expanded
            else tr("Expand the analysis details panel")
        )

        if self._details_expanded:
            self.details_container.setMaximumHeight(
                _details_section_height(DETAILS_BODY_MAXIMUM_HEIGHT)
            )
            self.details_container.setMinimumHeight(
                _details_section_height(DETAILS_BODY_MINIMUM_HEIGHT)
            )
            self.details_stack.show()
            self._update_plot_minimum()
            if changed or self.details_stack.height() < DETAILS_BODY_MINIMUM_HEIGHT:
                self.set_default_splitter_sizes()
        else:
            self.details_stack.hide()
            self.details_container.setMinimumHeight(DETAILS_HEADER_HEIGHT)
            self.details_container.setMaximumHeight(DETAILS_HEADER_HEIGHT)
            self._update_plot_minimum()
            sizes = self.splitter.sizes()
            available = max(sum(sizes), self.splitter.height(), DETAILS_HEADER_HEIGHT + 1)
            self.splitter.setSizes(
                [max(1, available - DETAILS_HEADER_HEIGHT), DETAILS_HEADER_HEIGHT]
            )

    def _update_plot_minimum(self) -> None:
        plot_minimum = (
            VERY_COMPACT_EXPANDED_PLOT_MINIMUM_HEIGHT
            if self._responsive_mode is ResponsiveMode.VERY_COMPACT and self._details_expanded
            else (
                VERY_COMPACT_PLOT_MINIMUM_HEIGHT
                if self._responsive_mode is ResponsiveMode.VERY_COMPACT
                else PLOT_MINIMUM_HEIGHT
            )
        )
        self.plot_stack.setMinimumHeight(plot_minimum)
        self.plot_widget.setMinimumHeight(plot_minimum)
        self.overlay_plot_widget.setMinimumHeight(plot_minimum)

    def _splitter_moved(self, _position: int, _index: int) -> None:
        """Retain drag geometry in memory; persistence remains debounced upstream."""
        if self._details_expanded:
            self._remember_current_expanded_height()

    def _remember_current_expanded_height(self) -> None:
        sizes = self.splitter.sizes()
        if len(sizes) != 2:
            return
        body_height = sizes[1] - DETAILS_HEADER_HEIGHT - DETAILS_LAYOUT_SPACING
        if DETAILS_BODY_MINIMUM_HEIGHT <= body_height <= DETAILS_BODY_MAXIMUM_HEIGHT:
            self._last_expanded_body_height = body_height

    def _minimum_plot_section_height(self) -> int:
        layout = self.plot_page.layout()
        spacing = layout.spacing() if layout is not None else 0
        return self.plot_stack.minimumHeight() + self.plot_controls.sizeHint().height() + spacing

    def _available_splitter_section_height(self) -> int:
        sizes = self.splitter.sizes()
        available = sum(sizes)
        if available > 0:
            return available
        return max(1, self.splitter.height() - self.splitter.handleWidth())

    def _queue_splitter_validation(self) -> None:
        if self._splitter_validation_queued:
            return
        self._splitter_validation_queued = True
        QTimer.singleShot(0, self, self._validate_restored_splitter_sizes)

    def _update_responsive_mode_label(self) -> None:
        if self._responsive_mode is ResponsiveMode.NORMAL:
            text = ""
        elif self._responsive_mode is ResponsiveMode.COMPACT:
            text = tr("Compact layout")
        else:
            text = tr("Very compact layout")
        self.details_mode_label.setText(text)


def _scroll_page(widget: QWidget, object_name: str) -> QScrollArea:
    page = QScrollArea()
    page.setObjectName(object_name)
    page.setWidgetResizable(True)
    page.setFrameShape(QFrame.Shape.NoFrame)
    page.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    page.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    page.setWidget(widget)
    return page


def _validated_expanded_body_height(height: int | None) -> int:
    if isinstance(height, bool) or not isinstance(height, int):
        return DETAILS_BODY_PREFERRED_HEIGHT
    if not DETAILS_BODY_MINIMUM_HEIGHT <= height <= DETAILS_BODY_MAXIMUM_HEIGHT:
        return DETAILS_BODY_PREFERRED_HEIGHT
    return height


def _details_section_height(body_height: int) -> int:
    return DETAILS_HEADER_HEIGHT + DETAILS_LAYOUT_SPACING + body_height
