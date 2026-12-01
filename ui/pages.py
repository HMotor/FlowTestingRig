"""Explanations page: the equations the app uses, rendered as rich text."""

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QScrollArea, QVBoxLayout, QWidget

from run_logic.sequence import (
    AMBIENT_PRESSURE_MAX_MBAR,
    AMBIENT_PRESSURE_MIN_MBAR,
    RUN_SEQUENCE,
    SENSOR_NAMES,
)
from run_logic.session import (
    CAPTURE_HOLD_SECONDS,
    CAPTURE_SETTLE_SECONDS,
    CAPTURE_TOLERANCE_FRACTION,
    SENSOR_SWAP_JUMP_V,
)

# ----- symbols (HTML) -----------------------------------------------------
P0 = "<i>p</i><sub>0</sub>"
PA = "<i>p</i><sub>a</sub>"
PR = "<i>PR</i>"
V = "<i>V</i>"
V_TARGET = "<i>V</i><sub>target</sub>"
V_FLOW = "<i>V</i><sub>flow</sub>"
Q = "<i>Q</i>"
M_D = "<i>m</i><sub>d</sub>"
C_D = "<i>c</i><sub>d</sub>"
M_A = "<i>m</i><sub>a</sub>"
C_A = "<i>c</i><sub>a</sub>"
MINUS = "&nbsp;&minus;&nbsp;"
PLUS = "&nbsp;+&nbsp;"
EQUALS = "&nbsp;&nbsp;=&nbsp;&nbsp;"
TIMES = "&nbsp;&times;&nbsp;"
DOT = "&#8202;&middot;&#8202;"
SUM = "&Sigma;<sub><i>i</i></sub>&#8202;"
V_I = "<i>V</i><sub><i>i</i></sub>"
P_I = "<i>p</i><sub><i>i</i></sub>"
V_MEAN = '<span style="text-decoration: overline;"><i>V</i></span>'
P_MEAN = '<span style="text-decoration: overline;"><i>p</i></span>'


def unit(text: str) -> str:
    """A unit written after an equation, e.g. [mbar]."""
    return f'&nbsp;&nbsp;&nbsp;&nbsp;<span style="font-size: 13pt;">[{text}]</span>'


@dataclass(frozen=True)
class Frac:
    """A stacked fraction: numerator over denominator."""

    numerator: str
    denominator: str


def equation_html(terms: tuple, colour: str) -> str:
    """One equation as a single-row table; Frac terms are stacked fractions."""
    cells = []
    for term in terms:
        if isinstance(term, Frac):
            content = (
                '<table cellspacing="0" cellpadding="2">'
                f'<tr><td align="center" style="border-bottom: 1.5px solid {colour};">'
                f"&nbsp;{term.numerator}&nbsp;</td></tr>"
                f'<tr><td align="center">{term.denominator}</td></tr></table>'
            )
        else:
            content = term
        cells.append(f'<td valign="middle">{content}</td>')
    return f'<table cellspacing="0" cellpadding="0"><tr>{"".join(cells)}</tr></table>'


def _sequence_text() -> str:
    parts = []
    for number, (pressure_ratio, sensor) in enumerate(RUN_SEQUENCE, start=1):
        parts.append(f"{number}. PR {pressure_ratio:g} ({SENSOR_NAMES[sensor].lower()})")
    return ",&nbsp;&nbsp; ".join(parts)


# Each section: title, then a list of ("text", html) or ("equation", terms).
SECTIONS = (
    (
        "Symbols",
        [
            (
                "text",
                f"{PA} &nbsp;atmospheric pressure [mbar], entered in the New Run dialog "
                f"at the start of every run ({AMBIENT_PRESSURE_MIN_MBAR:g} to "
                f"{AMBIENT_PRESSURE_MAX_MBAR:g} mbar).<br>"
                f"{P0} &nbsp;pressure in the box [mbar].<br>"
                f"{PR} &nbsp;pressure ratio of the box to atmosphere.<br>"
                f"{V} &nbsp;voltage from the pressure sensor connected to the box [V].<br>"
                f"{M_D}, {C_D} &nbsp;and&nbsp; {M_A}, {C_A} &nbsp;slope [mbar/V] and "
                "intercept [mbar] of the differential and absolute sensor calibrations "
                "(Settings, Pressure calibration).",
            ),
        ],
    ),
    (
        "Pressure ratio",
        [
            ("equation", (PR, EQUALS, Frac(P0, PA))),
            (
                "text",
                "Run sequence:&nbsp;&nbsp; " + _sequence_text() + ". The tube is swapped "
                "between sensors before step 5 and before step 7.",
            ),
        ],
    ),
    (
        "Differential pressure sensor",
        [
            (
                "text",
                f"Reads the box pressure above atmosphere, {P0} &minus; {PA}, "
                f"and outputs a voltage {V}({P0} &minus; {PA}) [V].",
            ),
            ("equation", (f"({P0}{MINUS}{PA})", EQUALS, f"{M_D}{DOT}{V}{PLUS}{C_D}", unit("mbar"))),
            ("equation", (P0, EQUALS, f"{PA}{PLUS}({P0}{MINUS}{PA})", unit("mbar"))),
            (
                "equation",
                (PR, EQUALS, Frac(P0, PA), EQUALS, f"1{PLUS}", Frac(f"{M_D}{DOT}{V}{PLUS}{C_D}", PA)),
            ),
            ("text", "Target voltage for a step, from the calibration turned around:"),
            (
                "equation",
                (V_TARGET, EQUALS, Frac(f"{PA}{DOT}({PR}{MINUS}1){MINUS}{C_D}", M_D), unit("V")),
            ),
        ],
    ),
    (
        "Absolute pressure sensor",
        [
            ("text", f"Reads the box pressure {P0} itself and outputs a voltage {V}({P0}) [V]."),
            ("equation", (P0, EQUALS, f"{M_A}{DOT}{V}{PLUS}{C_A}", unit("mbar"))),
            ("equation", (PR, EQUALS, Frac(P0, PA), EQUALS, Frac(f"{M_A}{DOT}{V}{PLUS}{C_A}", PA))),
            ("text", "Target voltage for a step:"),
            ("equation", (V_TARGET, EQUALS, Frac(f"{PA}{DOT}{PR}{MINUS}{C_A}", M_A), unit("V"))),
        ],
    ),
    (
        "Worked example",
        [
            (
                "text",
                f"With {PA} = 1013.25 mbar and a target of {PR} = 1.4 on the "
                "differential sensor:",
            ),
            ("equation", (f"{P0}{MINUS}{PA}", EQUALS, f"1013.25{TIMES}(1.4{MINUS}1)", EQUALS, "405.30", unit("mbar"))),
            ("equation", (P0, EQUALS, f"1013.25{PLUS}405.30", EQUALS, "1418.55", unit("mbar"))),
            (
                "text",
                f"The target voltage is then (405.30 &minus; {C_D}) / {M_D} with the "
                "calibration in Settings.",
            ),
        ],
    ),
    (
        "Pressure sensor calibration",
        [
            (
                "text",
                f"Each sensor's slope <i>m</i> and intercept <i>c</i> are the least-squares "
                f"straight line through its calibration points ({V_I}, {P_I}):",
            ),
            (
                "equation",
                (
                    "<i>m</i>",
                    EQUALS,
                    Frac(
                        f"{SUM}({V_I}{MINUS}{V_MEAN})({P_I}{MINUS}{P_MEAN})",
                        f"{SUM}({V_I}{MINUS}{V_MEAN})<sup>2</sup>",
                    ),
                    "&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;<i>c</i>",
                    EQUALS,
                    f"{P_MEAN}{MINUS}<i>m</i>{DOT}{V_MEAN}",
                ),
            ),
            (
                "equation",
                (
                    "<i>R</i><sup>2</sup>",
                    EQUALS,
                    f"1{MINUS}",
                    Frac(
                        f"{SUM}({P_I}{MINUS}<i>m</i>{DOT}{V_I}{MINUS}<i>c</i>)<sup>2</sup>",
                        f"{SUM}({P_I}{MINUS}{P_MEAN})<sup>2</sup>",
                    ),
                ),
            ),
        ],
    ),
    (
        "Mass flow",
        [
            ("equation", (Q, EQUALS, f"{V_FLOW}{TIMES}200", unit("SLPM"))),
            ("text", f"{V_FLOW} is the flow meter's analogue output voltage [V]."),
        ],
    ),
    (
        "Logging a test point",
        [
            ("equation", (f"|{V}{MINUS}{V_TARGET}|", "&nbsp;&nbsp;&le;&nbsp;&nbsp;",
                          f"{CAPTURE_TOLERANCE_FRACTION:g}{DOT}{V_TARGET}")),
            (
                "text",
                f"Once this holds (within {CAPTURE_TOLERANCE_FRACTION * 100:g} % of the "
                f"target), it must keep holding for {CAPTURE_SETTLE_SECONDS:g} s before "
                f"recording starts, then for a further {CAPTURE_HOLD_SECONDS:g} s while "
                "readings are recorded. Leaving the band at any point starts again. From "
                "the recorded window, the reading closest to the target is logged with "
                "its T1, T2 and mass flow.",
            ),
            (
                "text",
                "With Log automatically unticked, nothing is logged on its own: press "
                f"Log point (or LOG POINT / Space in the Fine adjuster) to record "
                f"{CAPTURE_HOLD_SECONDS:g} s straight away, with no settle time and no "
                "tolerance check. The reading closest to the target is logged as above.",
            ),
            (
                "text",
                f"After a tube swap, the next step waits until the newly connected "
                f"sensor's voltage has changed by {SENSOR_SWAP_JUMP_V:g} V, or the manual "
                "override is pressed.",
            ),
        ],
    ),
)


class ExplanationsPage(QWidget):
    """The equations behind the Run page, grouped by topic."""

    def __init__(self) -> None:
        super().__init__()
        self._equations: list[tuple[QLabel, tuple]] = []

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 10, 6, 10)
        scroll = QScrollArea()
        scroll.setObjectName("explanationsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setObjectName("explanationsViewport")
        outer_layout.addWidget(scroll)
        body = QWidget()
        body.setObjectName("explanationsBody")
        scroll.setWidget(body)

        layout = QVBoxLayout(body)
        layout.setContentsMargins(30, 16, 24, 20)
        layout.setSpacing(18)
        title = QLabel("Explanations")
        title.setObjectName("pageTitle")
        subtitle = QLabel("How sensor voltages become pressure ratios and logged test points.")
        subtitle.setObjectName("placeholderText")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        for section_title, items in SECTIONS:
            card = QFrame()
            card.setObjectName("settingsCard")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(22, 18, 22, 20)
            card_layout.setSpacing(12)
            heading = QLabel(section_title)
            heading.setObjectName("sectionTitle")
            card_layout.addWidget(heading)
            for kind, content in items:
                label = QLabel()
                label.setTextFormat(Qt.TextFormat.RichText)
                if kind == "equation":
                    label.setObjectName("equation")
                    self._equations.append((label, content))
                    card_layout.addWidget(label, 0, Qt.AlignmentFlag.AlignLeft)
                else:
                    label.setObjectName("explanationText")
                    label.setWordWrap(True)
                    label.setText(content)
                    card_layout.addWidget(label)
            layout.addWidget(card)
        layout.addStretch(1)
        self.set_dark_mode(False)

    def set_dark_mode(self, enabled: bool) -> None:
        """Redraw the fraction bars in the theme's text colour."""
        colour = "#edf2f7" if enabled else "#182331"
        for label, terms in self._equations:
            label.setText(equation_html(terms, colour))
