"""Run parameters: the numbers that control capture, swaps and the displays.

They are edited on the Settings page (Run parameters) and saved under
settings["run_parameters"]. Every value is stored in its natural unit
(fractions, not percent). Missing or invalid saved values fall back to the
defaults below, which are the values the app was designed with.
"""

import math
from dataclasses import asdict, dataclass, fields
from typing import Any


@dataclass(frozen=True)
class RunParameters:
    # Logging: the voltage must be within this fraction of the target ...
    capture_tolerance_fraction: float = 0.001
    # ... first for this long without recording (automatic logging only) ...
    settle_seconds: float = 1.0
    # ... then for this long while readings are recorded (also the manual time).
    hold_seconds: float = 3.0
    # A longer gap between live samples restarts a recording.
    max_sample_gap_seconds: float = 1.0
    # Voltage change on the newly connected sensor that shows a tube swap.
    swap_jump_v: float = 1.0
    # Within this fraction of the target the step box turns amber; it is also
    # the half-width of the Fine adjuster's gauge.
    near_target_fraction: float = 0.1
    # Mass flow meter output scale.
    mass_flow_slpm_per_v: float = 200.0

    def to_settings(self) -> dict[str, float]:
        return asdict(self)


DEFAULT_PARAMETERS = RunParameters()


@dataclass(frozen=True)
class ParameterField:
    """How one parameter is shown and edited on the Settings page."""

    key: str
    label: str
    unit: str
    scale: float        # shown value = stored value * scale (100 for percent)
    minimum: float      # shown units
    maximum: float      # shown units
    decimals: int
    step: float         # shown units
    help: str


PARAMETER_FIELDS = (
    ParameterField(
        "capture_tolerance_fraction", "Logging tolerance", "%", 100.0, 0.001, 5.0, 3, 0.01,
        "How close to the target voltage counts as on target.",
    ),
    ParameterField(
        "settle_seconds", "Settle time", "s", 1.0, 0.0, 30.0, 1, 0.5,
        "Automatic logging: time on target before recording starts.",
    ),
    ParameterField(
        "hold_seconds", "Recording time", "s", 1.0, 0.1, 60.0, 1, 0.5,
        "Time recorded for each point (automatic and Log point).",
    ),
    ParameterField(
        "max_sample_gap_seconds", "Data gap limit", "s", 1.0, 0.1, 10.0, 1, 0.1,
        "A longer gap in the live data restarts a recording.",
    ),
    ParameterField(
        "swap_jump_v", "Tube-swap detection", "V", 1.0, 0.05, 10.0, 2, 0.1,
        "Voltage change on the newly connected sensor that shows the tube was moved.",
    ),
    ParameterField(
        "near_target_fraction", "Near-target band", "%", 100.0, 0.1, 100.0, 1, 1.0,
        "Step box turns amber inside this band; also the Fine adjuster's range.",
    ),
    ParameterField(
        "mass_flow_slpm_per_v", "Mass flow meter scale", "SLPM/V", 1.0, 0.01, 100000.0, 2, 10.0,
        "Mass flow [SLPM] = flow meter voltage x this.",
    ),
)


def parameters_from_settings(settings: dict[str, Any]) -> RunParameters:
    """The saved run parameters, with defaults for anything missing or invalid."""
    saved = settings.get("run_parameters", {})
    if not isinstance(saved, dict):
        saved = {}
    limits = {field.key: field for field in PARAMETER_FIELDS}
    values = {}
    for item in fields(RunParameters):
        default = getattr(DEFAULT_PARAMETERS, item.name)
        value = saved.get(item.name, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            value = default
        value = float(value)
        limit = limits.get(item.name)
        if not math.isfinite(value) or (
            limit is not None
            and not (limit.minimum <= value * limit.scale <= limit.maximum)
        ):
            value = default
        values[item.name] = value
    return RunParameters(**values)
