"""Run parameters: the numbers that control capture, swaps and the displays.

They are edited on the Settings page (Run parameters) and saved under
settings["run_parameters"]. Every value is stored in its natural unit
(fractions, not percent). Missing or invalid saved values fall back to the
defaults below, which are the values the app was designed with.

The logging tolerance is set per target pressure ratio (tolerance_by_pr,
keyed by the PR written as text, e.g. "1.68"). A PR not in that table uses
FALLBACK_TOLERANCE_FRACTION.
"""

import math
from dataclasses import asdict, dataclass, field, fields
from typing import Any

FALLBACK_TOLERANCE_FRACTION = 0.001   # for a PR with no tolerance of its own

# Logging tolerance for each PR in the run sequence (fraction of the target).
DEFAULT_TOLERANCE_BY_PR = {
    "1.1": 0.0012,
    "1.2": 0.0011,
    "1.4": 0.0010,
    "1.6": 0.0009,
    "1.68": 0.00085,
    "1.8": 0.0008,
}
TOLERANCE_LIMITS_PERCENT = (0.001, 5.0)   # allowed range on the Settings page


def pr_key(pressure_ratio: float) -> str:
    """How a PR is written as a key: 1.1 -> "1.1", 1.68 -> "1.68"."""
    return f"{pressure_ratio:g}"


@dataclass(frozen=True)
class RunParameters:
    # Logging: the voltage must be within the step's PR tolerance of the target ...
    tolerance_by_pr: dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_TOLERANCE_BY_PR)
    )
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

    def tolerance_for(self, pressure_ratio: float) -> float:
        """Logging tolerance (fraction of the target voltage) for this PR."""
        return self.tolerance_by_pr.get(pr_key(pressure_ratio), FALLBACK_TOLERANCE_FRACTION)

    def to_settings(self) -> dict[str, Any]:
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
        if item.name == "tolerance_by_pr":
            values[item.name] = _tolerances_from_settings(saved.get(item.name))
            continue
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


def _tolerances_from_settings(saved: Any) -> dict[str, float]:
    """Saved per-PR tolerances; defaults for any missing or out of range."""
    if not isinstance(saved, dict):
        saved = {}
    lowest, highest = TOLERANCE_LIMITS_PERCENT
    tolerances = {}
    for key, default in DEFAULT_TOLERANCE_BY_PR.items():
        value = saved.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            value = default
        value = float(value)
        if not math.isfinite(value) or not (lowest <= value * 100 <= highest):
            value = default
        tolerances[key] = value
    return tolerances
