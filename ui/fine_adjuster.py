"""Fine adjuster: a wide, game-like gauge for hitting the target voltage exactly.

The gauge spans the near-target band (target +/- near_target_fraction). The target
sits in the middle, the capture zone (where logging happens) is the bright
band around it, and the live voltage is the glowing marker. The scale is
square-root shaped so the middle is magnified: small errors near the target
move the marker a lot, big errors far out move it less. The background goes
from red at the edges to green at the target.

With automatic logging off, a LOG POINT button (or the Space bar) in the
top right starts the manual recording, the same as the Run page's button.
"""

import math
import time
from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QPushButton, QWidget

from run_logic.sequence import SENSOR_NAMES
from run_logic.parameters import DEFAULT_PARAMETERS, RunParameters
from run_logic.session import RunSession

FRAME_MS = 30            # redraw interval (about 33 frames per second)
EASING = 0.3             # how quickly the marker glides to the live value
TRAIL_LENGTH = 22        # number of ghost positions behind the marker
FLASH_SECONDS = 1.6      # "STEP LOGGED" celebration time
LOG_BUTTON_SIZE = (190, 44)   # px, top-right corner
LOG_BUTTON_STYLE = """
QPushButton {
    color: white; background: rgba(0, 0, 0, 120);
    border: 2px solid rgba(255, 255, 255, 200); border-radius: 12px;
    font-family: Bahnschrift, 'Segoe UI'; font-size: 13pt; font-weight: 700;
}
QPushButton:hover { background: rgba(255, 255, 255, 60); }
QPushButton:pressed { background: rgba(255, 255, 255, 110); }
QPushButton:disabled {
    color: rgba(255, 255, 255, 200); background: rgba(200, 30, 30, 150);
    border-color: rgba(255, 255, 255, 120);
}
"""
TICK_FRACTIONS = (0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5)

WHITE = QColor(255, 255, 255)
ZONE_GREEN = QColor(70, 230, 120)
SLATE = QColor(38, 50, 72)
IDLE_GREY = QColor(52, 58, 68)
DONE_GREEN = QColor(30, 120, 70)
HOLD_YELLOW = QColor(255, 226, 90)


def gauge_position(deviation: float, near_fraction: float) -> tuple[float, bool]:
    """Map (live - target) / target to a gauge position in -1..1.

    Returns (position, off_scale). Square-root scale: the middle is magnified.
    """
    ratio = abs(deviation) / near_fraction
    position = math.sqrt(min(ratio, 1.0))
    return math.copysign(position, deviation), ratio > 1.0


def closeness_colour(position: float) -> QColor:
    """Green at the target (0), through yellow, to red at the edge (+/-1)."""
    hue = 120.0 * (1.0 - min(abs(position), 1.0))
    return QColor.fromHsvF(hue / 360.0, 0.8, 0.52)


def game_font(point_size: float, bold: bool = True) -> QFont:
    font = QFont()
    font.setFamilies(["Bahnschrift", "Segoe UI"])
    font.setPointSizeF(point_size)
    font.setBold(bold)
    return font


class FineAdjusterWindow(QWidget):
    """Separate window, placed across the bottom of the screen."""

    log_point_requested = Signal()   # manual mode: LOG POINT pressed

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle("Fine adjuster")
        self.setMinimumSize(720, 240)
        self._session: RunSession | None = None
        self._last_index = 0
        self._display = 0.0            # marker position shown (eases to the live one)
        self._trail: deque[float] = deque(maxlen=TRAIL_LENGTH)
        self._phase = 0.0              # seconds, for pulsing effects
        self._flash_text = ""
        self._flash_until = 0.0
        self._placed = False
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)

        self._log_button = QPushButton("LOG POINT", self)
        self._log_button.setStyleSheet(LOG_BUTTON_STYLE)
        self._log_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._log_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)   # Space is handled below
        self._log_button.setToolTip("Record now and log this step (Space)")
        self._log_button.clicked.connect(self.log_point_requested)
        self._log_button.hide()

    @property
    def _params(self) -> RunParameters:
        if self._session is not None:
            return self._session.parameters
        return DEFAULT_PARAMETERS

    # ----- control -------------------------------------------------------
    def open_window(self) -> None:
        if not self._placed:
            self._place_at_bottom()
            self._placed = True
        self.show()
        self.raise_()
        self.activateWindow()

    def _place_at_bottom(self) -> None:
        """Wide and short, centred across the bottom quarter of the screen."""
        screen = self.parentWidget().screen() if self.parentWidget() else self.screen()
        area = screen.availableGeometry()
        width = int(area.width() * 0.8)
        height = max(self.minimumHeight(), int(area.height() * 0.24))
        x = area.x() + (area.width() - width) // 2
        y = area.y() + area.height() - height - 12
        self.setGeometry(x, y, width, height)

    def set_session(self, session: RunSession | None) -> None:
        """Called whenever the run changes; spots newly logged steps."""
        if session is not self._session:
            self._session = session
            self._last_index = session.current_index if session is not None else 0
            self._trail.clear()
            self._flash_until = 0.0
            return
        if session is not None and session.current_index > self._last_index:
            number = session.steps[self._last_index].number
            self._flash_text = f"STEP {number} LOGGED"
            self._flash_until = time.monotonic() + FLASH_SECONDS
            self._trail.clear()
            self._last_index = session.current_index

    def _update_log_button(self) -> None:
        session = self._session
        manual = session is not None and not session.auto_log and self._mode() == "aim"
        self._log_button.setVisible(manual)
        if not manual:
            return
        if session.is_manual_recording:
            self._log_button.setText(
                f"● REC  {session.hold_seconds:.1f} / {self._params.hold_seconds:g} s"
            )
            self._log_button.setEnabled(False)
        else:
            self._log_button.setText("LOG POINT")
            self._log_button.setEnabled(session.can_log_manually)

    def resizeEvent(self, event) -> None:
        width, height = LOG_BUTTON_SIZE
        self._log_button.setGeometry(self.width() - width - 18, 14, width, height)
        super().resizeEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            if self._log_button.isVisible() and self._log_button.isEnabled():
                self.log_point_requested.emit()
            return
        super().keyPressEvent(event)

    def showEvent(self, event) -> None:
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    # ----- state ---------------------------------------------------------
    def _mode(self) -> str:
        session = self._session
        if session is None:
            return "none"
        if session.is_complete:
            return "complete"
        if session.waiting_gate is not None:
            return "gate"
        if session.deviation_fraction() is None:
            return "nodata"
        return "aim"

    def _tick(self) -> None:
        self._phase += FRAME_MS / 1000.0
        if self._mode() == "aim":
            target, _ = gauge_position(self._session.deviation_fraction(), self._params.near_target_fraction)
            self._display += (target - self._display) * EASING
            self._trail.append(self._display)
        self._update_log_button()
        self.update()

    # ----- drawing -------------------------------------------------------
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        session = self._session
        mode = self._mode()
        if mode == "aim":
            self._paint_aim(painter, session)
        elif mode == "gate":
            gate = session.waiting_gate
            step = session.current_step
            self._paint_background(painter, SLATE)
            self._paint_message(
                painter,
                f"SWAP THE TUBE TO THE {SENSOR_NAMES[gate.sensor].upper()} SENSOR",
                f"Then step {step.number}: PR {step.pressure_ratio:g}.   Detected at a "
                f"{self._params.swap_jump_v:g} V change ({gate.change_v:.2f} V so far), "
                "or use the manual override on the Run page.",
                min(1.0, gate.change_v / self._params.swap_jump_v),
            )
        elif mode == "complete":
            self._paint_background(painter, DONE_GREEN)
            self._paint_message(
                painter,
                "RUN COMPLETE",
                f"All {len(session.steps)} steps logged. Press Results on the Run page "
                "to copy the table.",
            )
        elif mode == "nodata":
            self._paint_background(painter, IDLE_GREY)
            self._paint_message(
                painter, "WAITING FOR LIVE DATA", "Press Live data on the Run page."
            )
        else:
            self._paint_background(painter, IDLE_GREY)
            self._paint_message(painter, "NO RUN IN PROGRESS", "Press New Run on the Run page.")
        self._paint_flash(painter)
        painter.end()

    def _paint_background(self, painter: QPainter, colour: QColor) -> None:
        gradient = QLinearGradient(0, 0, 0, self.height())
        gradient.setColorAt(0.0, colour.lighter(125))
        gradient.setColorAt(1.0, colour.darker(170))
        painter.fillRect(self.rect(), gradient)

    def _text(
        self,
        painter: QPainter,
        rect: QRectF,
        text: str,
        size: float,
        align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignCenter,
        colour: QColor = WHITE,
        bold: bool = True,
    ) -> None:
        painter.setFont(game_font(size, bold))
        painter.setPen(colour)
        painter.drawText(rect, int(align | Qt.AlignmentFlag.AlignVCenter), text)

    def _paint_message(
        self, painter: QPainter, title: str, subtitle: str, progress: float | None = None
    ) -> None:
        width = self.width()
        middle = self.height() / 2
        self._text(painter, QRectF(20, middle - 62, width - 40, 50), title, 24)
        self._text(painter, QRectF(20, middle - 8, width - 40, 30), subtitle, 12, bold=False)
        if progress is not None:
            bar = QRectF(width * 0.2, middle + 40, width * 0.6, 14)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 110))
            painter.drawRoundedRect(bar, 7, 7)
            painter.setBrush(QColor(255, 196, 70))
            painter.drawRoundedRect(QRectF(bar.x(), bar.y(), bar.width() * progress, bar.height()), 7, 7)

    def _paint_aim(self, painter: QPainter, session: RunSession) -> None:
        step = session.current_step
        deviation = session.deviation_fraction()
        position, off_scale = gauge_position(deviation, self._params.near_target_fraction)
        tolerance = session.tolerance_fraction
        capture_position = math.sqrt(min(tolerance / self._params.near_target_fraction, 1.0))
        on_target = abs(deviation) <= tolerance
        width = self.width()
        height = self.height()
        margin = 22.0

        self._paint_background(painter, closeness_colour(self._display))

        # Header: step on the left, live voltage in the middle, target on the right.
        self._text(
            painter,
            QRectF(margin, margin - 4, width * 0.34, 34),
            f"STEP {step.number}/{len(session.steps)}    PR {step.pressure_ratio:g}    "
            f"{SENSOR_NAMES[step.sensor].upper()}",
            13,
            Qt.AlignmentFlag.AlignLeft,
        )
        # The LOG POINT button takes the top-right corner: target moves below it.
        target_top = margin + 36 if self._log_button.isVisible() else margin - 4
        self._text(
            painter,
            QRectF(width * 0.66 - margin, target_top, width * 0.34, 34),
            f"TARGET  {step.target_voltage_v:.4f} V",
            13,
            Qt.AlignmentFlag.AlignRight,
        )
        self._text(
            painter,
            QRectF(0, margin - 10, width, 50),
            f"{session.live_voltage_v:.4f} V",
            26,
        )
        self._text(
            painter,
            QRectF(0, margin + 38, width, 24),
            f"{deviation * 100:+.3f} %      (±{session.tolerance_fraction * 100:g} %)",
            13,
            colour=QColor(255, 255, 255, 220),
        )

        # Track geometry.
        bottom_band = height - margin - 30
        track_height = 38.0
        track_top = (margin + 66 + bottom_band - 24) / 2 - track_height / 2
        left = margin + 56
        right = width - margin - 56
        centre = (left + right) / 2
        half = (right - left) / 2

        # Track, capture zone and centre line.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 115))
        painter.drawRoundedRect(QRectF(left, track_top, right - left, track_height), 12, 12)
        zone_half = capture_position * half
        zone = QRectF(centre - zone_half, track_top, 2 * zone_half, track_height)
        glow = 0.6 + 0.4 * math.sin(self._phase * 6.0) if on_target else 0.6
        zone_colour = QColor(ZONE_GREEN)
        zone_colour.setAlphaF(0.45 + 0.4 * glow)
        painter.setBrush(zone_colour)
        painter.setPen(QPen(QColor(200, 255, 215), 2))
        painter.drawRoundedRect(zone, 4, 4)
        painter.setPen(QPen(WHITE, 2))
        painter.drawLine(
            QPointF(centre, track_top - 10), QPointF(centre, track_top + track_height + 10)
        )

        # Tick marks and percentage labels (labels skipped where they would crowd).
        fractions = [f for f in TICK_FRACTIONS if f < self._params.near_target_fraction] + [self._params.near_target_fraction]
        for sign in (-1, 1):
            last_label_x = centre
            for fraction in fractions:
                x = centre + sign * math.sqrt(fraction / self._params.near_target_fraction) * half
                painter.setPen(QPen(QColor(255, 255, 255, 170), 2))
                painter.drawLine(
                    QPointF(x, track_top + track_height - 9), QPointF(x, track_top + track_height)
                )
                if abs(x - last_label_x) >= 56:
                    self._text(
                        painter,
                        QRectF(x - 40, track_top + track_height + 4, 80, 20),
                        f"{sign * fraction * 100:+g} %",
                        9,
                        colour=QColor(255, 255, 255, 200),
                        bold=False,
                    )
                    last_label_x = x

        # Off-scale chevrons pulsing on the side the voltage has gone.
        if off_scale:
            pulse = 0.35 + 0.65 * abs(math.sin(self._phase * 5.0))
            colour = QColor(255, 255, 255)
            colour.setAlphaF(pulse)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colour)
            middle_y = track_top + track_height / 2
            for index in range(3):
                if deviation < 0:
                    tip = left - 8 - index * 15
                    back = tip + 13
                else:
                    tip = right + 8 + index * 15
                    back = tip - 13
                painter.drawPolygon(
                    QPolygonF(
                        [
                            QPointF(tip, middle_y),
                            QPointF(back, middle_y - 14),
                            QPointF(back, middle_y + 14),
                        ]
                    )
                )

        # Ghost trail, then the marker with its glow.
        painter.setPen(Qt.PenStyle.NoPen)
        middle_y = track_top + track_height / 2
        count = len(self._trail)
        for index, ghost in enumerate(self._trail):
            ghost_colour = QColor(255, 255, 255)
            ghost_colour.setAlphaF(0.35 * (index + 1) / max(count, 1))
            painter.setBrush(ghost_colour)
            painter.drawEllipse(QPointF(centre + ghost * half, middle_y), 5, 5)
        marker_x = centre + self._display * half
        halo = QRadialGradient(QPointF(marker_x, middle_y), 34)
        halo.setColorAt(0.0, QColor(255, 255, 255, 150))
        halo.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setBrush(halo)
        painter.drawEllipse(QPointF(marker_x, middle_y), 34, 34)
        painter.setBrush(WHITE)
        painter.drawRoundedRect(
            QRectF(marker_x - 4, track_top - 6, 8, track_height + 12), 3, 3
        )
        # Pointer above the track, aimed at the marker.
        painter.drawPolygon(
            QPolygonF(
                [
                    QPointF(marker_x, track_top - 8),
                    QPointF(marker_x - 11, track_top - 24),
                    QPointF(marker_x + 11, track_top - 24),
                ]
            )
        )
        if on_target:
            ring = 22 + 8 * abs(math.sin(self._phase * 4.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(200, 255, 215), 3))
            painter.drawEllipse(QPointF(marker_x, middle_y), ring, ring)

        # Bottom: settle / recording progress when on target, otherwise which way to turn.
        recording = session.is_manual_recording or (
            session.auto_log and on_target and not session.is_settling
        )
        if session.auto_log and on_target and session.is_settling:
            self._paint_hold_it_steady(painter, session, left, right, bottom_band, width)
            return
        if recording:
            fraction = min(1.0, session.hold_seconds / self._params.hold_seconds)
            bar = QRectF(left, bottom_band - 2, right - left, 8)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 110))
            painter.drawRoundedRect(bar, 4, 4)
            painter.setBrush(QColor(200, 255, 215))
            painter.drawRoundedRect(QRectF(bar.x(), bar.y(), bar.width() * fraction, 8), 4, 4)
            blink = "●" if math.sin(self._phase * 8.0) > -0.3 else "  "
            hint = (
                f"{blink}  RECORDING  -  HOLD STEADY   {session.hold_seconds:.1f} / "
                f"{self._params.hold_seconds:g} s"
            )
        elif on_target:
            hint = "ON TARGET   -   PRESS LOG POINT  (SPACE)"
        elif deviation < 0:
            hint = "▲   INCREASE FLOW"
        else:
            hint = "▼   DECREASE FLOW"
        if off_scale:
            hint += "   -   OFF SCALE"
        self._text(painter, QRectF(0, bottom_band + 6, width, 28), hint, 14)

    def _paint_hold_it_steady(
        self,
        painter: QPainter,
        session: RunSession,
        left: float,
        right: float,
        bottom_band: float,
        width: float,
    ) -> None:
        """Settle time before recording: a pulsing call-out and a shrinking fuse."""
        remaining = max(0.0, self._params.settle_seconds - session.settle_seconds)
        fraction = remaining / max(self._params.settle_seconds, 1e-9)
        # Fuse bar that burns down from both ends towards the middle.
        centre = (left + right) / 2
        half = (right - left) / 2 * fraction
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 110))
        painter.drawRoundedRect(QRectF(left, bottom_band - 2, right - left, 8), 4, 4)
        painter.setBrush(HOLD_YELLOW)
        painter.drawRoundedRect(QRectF(centre - half, bottom_band - 2, 2 * half, 8), 4, 4)
        # Call-out that pulses in size and brightness.
        pulse = abs(math.sin(self._phase * 7.0))
        colour = QColor(HOLD_YELLOW)
        colour.setAlphaF(0.75 + 0.25 * pulse)
        banner = QRectF(width / 2 - 230, bottom_band + 9, 460, 30)
        painter.setBrush(QColor(0, 0, 0, 120))
        painter.drawRoundedRect(banner, 10, 10)
        self._text(
            painter,
            banner,
            f"!  HOLD IT STEADY  !     {remaining:.1f} s",
            15 + 2 * pulse,
            colour=colour,
        )

    def _paint_flash(self, painter: QPainter) -> None:
        remaining = self._flash_until - time.monotonic()
        if remaining <= 0:
            return
        strength = remaining / FLASH_SECONDS
        width = self.width()
        height = self.height()
        overlay = QColor(ZONE_GREEN)
        overlay.setAlphaF(0.75 * strength)
        painter.fillRect(self.rect(), overlay)
        radius = (1.0 - strength) * width * 0.45
        ring = QColor(255, 255, 255)
        ring.setAlphaF(strength)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(ring, 6))
        painter.drawEllipse(QPointF(width / 2, height / 2), radius, radius)
        visible = min(1.0, strength * 1.5)
        banner = QColor(20, 110, 55)
        banner.setAlphaF(0.92 * visible)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(banner)
        painter.drawRoundedRect(QRectF(width / 2 - 260, height / 2 - 40, 520, 80), 20, 20)
        text_colour = QColor(255, 255, 255)
        text_colour.setAlphaF(visible)
        self._text(
            painter, QRectF(0, height / 2 - 34, width, 68), f"✓  {self._flash_text}", 30,
            colour=text_colour,
        )
