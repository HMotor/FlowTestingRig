"""Run results: the table, tab-separated text for Excel, and CSV files.

CSV layout (also what Past runs reads back):

    Blade ID,<id>
    p_a [mbar],<value>
    Started,<YYYY-MM-DD HH:MM:SS>
    <blank line>
    Step,Target PR,p_a [mbar],Absolute Pressure Sensor Voltage [V],...
    1,1.1,1013.25,,2.4551,...
"""

import csv
import math
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from run_logic.sequence import ABSOLUTE, DIFFERENTIAL
from run_logic.session import RunSession

COLUMNS = (
    "Step",
    "Target PR",
    "p_a [mbar]",
    "Absolute Pressure Sensor Voltage [V]",
    "Differential Pressure Sensor Voltage [V]",
    "T1 [°C]",
    "T2 [°C]",
    "Mass flow [SLPM]",
)
STARTED_FORMAT = "%Y-%m-%d %H:%M:%S"
NOT_CONNECTED = "-"   # a logged step whose T1, T2 or mass flow had no reading


@dataclass(frozen=True)
class ResultRow:
    step: int
    pressure_ratio: float
    absolute_voltage_v: float | None      # only for absolute-sensor steps
    differential_voltage_v: float | None  # only for differential-sensor steps
    temperature_1_c: float | None
    temperature_2_c: float | None
    mass_flow_slpm: float | None

    @property
    def logged(self) -> bool:
        """A logged step always has the active sensor's voltage."""
        return self.absolute_voltage_v is not None or self.differential_voltage_v is not None


@dataclass(frozen=True)
class RunResult:
    blade_id: str
    ambient_pressure_mbar: float
    started_at: datetime
    rows: list[ResultRow]


def result_from_session(session: RunSession) -> RunResult:
    rows = []
    for index, step in enumerate(session.steps):
        point = session.points[index]
        if point is None:
            rows.append(
                ResultRow(step.number, step.pressure_ratio, None, None, None, None, None)
            )
            continue
        absolute_v = None
        differential_v = None
        if step.sensor == ABSOLUTE:
            absolute_v = point.absolute_voltage_v
        elif step.sensor == DIFFERENTIAL:
            differential_v = point.differential_voltage_v
        rows.append(
            ResultRow(
                step=step.number,
                pressure_ratio=step.pressure_ratio,
                absolute_voltage_v=absolute_v,
                differential_voltage_v=differential_v,
                temperature_1_c=point.temperature_1_c,
                temperature_2_c=point.temperature_2_c,
                mass_flow_slpm=point.mass_flow_slpm,
            )
        )
    return RunResult(
        session.blade_id, session.ambient_pressure_mbar, session.started_at, rows
    )


def _format(value: float | None, decimals: int, missing: str = "") -> str:
    if value is None or not math.isfinite(value):
        return missing
    return f"{value:.{decimals}f}"


def table_cells(result: RunResult) -> list[list[str]]:
    """The results table as text, one list per row, in COLUMNS order.

    Steps not logged are left blank. On a logged step, a T1, T2 or mass flow
    with no reading (not connected) is shown as NOT_CONNECTED.
    """
    table = []
    for row in result.rows:
        missing = NOT_CONNECTED if row.logged else ""
        table.append(
            [
                str(row.step),
                f"{row.pressure_ratio:g}",
                f"{result.ambient_pressure_mbar:g}",
                _format(row.absolute_voltage_v, 3),
                _format(row.differential_voltage_v, 3),
                _format(row.temperature_1_c, 2, missing),
                _format(row.temperature_2_c, 2, missing),
                _format(row.mass_flow_slpm, 1, missing),
            ]
        )
    return table


def header_cells(result: RunResult) -> list[list[str]]:
    return [
        ["Blade ID", result.blade_id],
        ["p_a [mbar]", f"{result.ambient_pressure_mbar:g}"],
        ["Started", result.started_at.strftime(STARTED_FORMAT)],
    ]


def to_tsv(result: RunResult) -> str:
    """Tab-separated text that pastes straight into Excel cells."""
    lines = []
    for cells in header_cells(result):
        lines.append("\t".join(cells))
    lines.append("")
    lines.append("\t".join(COLUMNS))
    for cells in table_cells(result):
        lines.append("\t".join(cells))
    return "\r\n".join(lines) + "\r\n"


def run_filename(blade_id: str, started_at: datetime) -> str:
    """<BladeID>_<date>_<time>.csv, with characters Windows forbids replaced."""
    safe_id = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", blade_id.strip()).strip(" .")
    if not safe_id:
        safe_id = "run"
    return f"{safe_id}_{started_at.strftime('%Y-%m-%d_%H-%M-%S')}.csv"


def save_csv(result: RunResult, folder: Path) -> Path:
    """Write (or overwrite) the run's CSV in folder and return its path."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / run_filename(result.blade_id, result.started_at)
    temporary = path.with_name(path.name + ".tmp")
    # utf-8-sig so Excel shows "°C" correctly when it opens the file.
    with temporary.open("w", newline="", encoding="utf-8-sig") as csv_file:
        writer = csv.writer(csv_file)
        for cells in header_cells(result):
            writer.writerow(cells)
        writer.writerow([])
        writer.writerow(COLUMNS)
        for cells in table_cells(result):
            writer.writerow(cells)
    temporary.replace(path)
    return path


def _optional_float(text: str) -> float | None:
    text = text.strip()
    if not text or text == NOT_CONNECTED:
        return None
    return float(text)


def load_csv(path: Path) -> RunResult:
    """Read a run CSV written by save_csv."""
    with path.open("r", newline="", encoding="utf-8-sig") as csv_file:
        all_rows = list(csv.reader(csv_file))

    metadata: dict[str, str] = {}
    table_rows: list[list[str]] = []
    header: list[str] = []
    in_table = False
    for cells in all_rows:
        if not cells or not any(cell.strip() for cell in cells):
            continue
        if not in_table:
            if cells[0].strip() == COLUMNS[0]:
                in_table = True
                for cell in cells:
                    header.append(cell.strip())
            elif len(cells) >= 2:
                metadata[cells[0].strip()] = cells[1].strip()
            continue
        table_rows.append(cells)

    try:
        blade_id = metadata["Blade ID"]
        ambient = float(metadata["p_a [mbar]"])
        started_at = datetime.strptime(metadata["Started"], STARTED_FORMAT)
    except (KeyError, ValueError) as error:
        raise ValueError(f"{path.name} is not a run file: {error}") from error

    # Columns are found by name, so files saved before the p_a column was
    # added still open.
    needed = [name for name in COLUMNS if name != "p_a [mbar]"]
    column: dict[str, int] = {}
    for name in needed:
        if name not in header:
            raise ValueError(f"{path.name}: missing the '{name}' column.")
        column[name] = header.index(name)

    rows = []
    for cells in table_rows:
        if len(cells) < len(header):
            raise ValueError(f"{path.name}: a results row has too few columns.")
        rows.append(
            ResultRow(
                step=int(cells[column["Step"]]),
                pressure_ratio=float(cells[column["Target PR"]]),
                absolute_voltage_v=_optional_float(
                    cells[column["Absolute Pressure Sensor Voltage [V]"]]
                ),
                differential_voltage_v=_optional_float(
                    cells[column["Differential Pressure Sensor Voltage [V]"]]
                ),
                temperature_1_c=_optional_float(cells[column["T1 [°C]"]]),
                temperature_2_c=_optional_float(cells[column["T2 [°C]"]]),
                mass_flow_slpm=_optional_float(cells[column["Mass flow [SLPM]"]]),
            )
        )
    return RunResult(blade_id, ambient, started_at, rows)


def list_run_files(folder: Path) -> list[Path]:
    """Run CSVs in folder, newest first."""
    if not folder.is_dir():
        return []
    files = []
    for path in folder.glob("*.csv"):
        if path.is_file():
            files.append(path)
    files.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return files
