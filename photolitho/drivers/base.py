"""Device interfaces. The controller only talks to these; swap the
simulated implementations for real drivers without touching process logic."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

Offset = Tuple[float, float]


class Stage(ABC):
    """XY wafer stage with fine rotation (theta) for alignment."""

    @abstractmethod
    def home(self) -> None: ...

    @abstractmethod
    def move_abs(self, x_um: float, y_um: float) -> None:
        """Blocking move; returns when settled."""

    @abstractmethod
    def position(self) -> Tuple[float, float]: ...

    @abstractmethod
    def apply_correction(self, dx_um: float, dy_um: float, dtheta_urad: float) -> None:
        """Shift/rotate the wafer relative to the mask by the given amounts."""

    @abstractmethod
    def stop(self) -> None: ...


class ZAxis(ABC):
    """Focus / gap axis."""

    @abstractmethod
    def home(self) -> None: ...

    @abstractmethod
    def move_abs(self, z_um: float) -> None: ...

    @abstractmethod
    def position(self) -> float: ...


class FocusSensor(ABC):
    @abstractmethod
    def measure_height_um(self, x_um: float, y_um: float) -> float:
        """Wafer surface height at a stage position."""


class UVSource(ABC):
    @abstractmethod
    def enable(self) -> None: ...

    @abstractmethod
    def disable(self) -> None: ...

    @abstractmethod
    def is_enabled(self) -> bool: ...

    @abstractmethod
    def set_power_pct(self, pct: float) -> None: ...

    @abstractmethod
    def lamp_ready(self) -> bool: ...

    @abstractmethod
    def irradiance_mw_cm2(self) -> float:
        """Monitor-diode reading at the wafer plane."""


class Shutter(ABC):
    close_latency_s: float = 0.0

    @abstractmethod
    def open(self) -> None: ...

    @abstractmethod
    def close(self) -> None: ...

    @abstractmethod
    def is_open(self) -> bool: ...


class AlignmentCamera(ABC):
    @abstractmethod
    def capture_marks(self) -> Tuple[Offset, Offset]:
        """Offsets (um) of the left and right alignment marks from their targets."""


class Hotplate(ABC):
    @abstractmethod
    def set_temp(self, temp_c: Optional[float]) -> None:
        """None turns the plate off."""

    @abstractmethod
    def temperature(self) -> float: ...


class Spinner(ABC):
    @abstractmethod
    def dispense(self, ml: float, rpm: int) -> None: ...

    @abstractmethod
    def start(self, rpm: int, ramp_rpm_s: int) -> None: ...

    @abstractmethod
    def rpm(self) -> float: ...

    @abstractmethod
    def stop(self) -> None: ...


class Developer(ABC):
    @abstractmethod
    def dispense_developer(self) -> None: ...

    @abstractmethod
    def start_rinse(self) -> None: ...

    @abstractmethod
    def start_spin_dry(self, rpm: int) -> None: ...

    @abstractmethod
    def stop(self) -> None: ...


class Handler(ABC):
    """Wafer transfer robot between named stations."""

    @abstractmethod
    def move_wafer(self, src: str, dst: str) -> None: ...

    @abstractmethod
    def wafer_station(self) -> Optional[str]: ...

    @abstractmethod
    def vacuum_ok(self, station: str) -> bool: ...


class EnvSensor(ABC):
    @abstractmethod
    def temperature_c(self) -> float: ...

    @abstractmethod
    def humidity_pct(self) -> float: ...


class SafetyInputs(ABC):
    """Read-only view of the hardwired safety chain. Software never overrides it."""

    @abstractmethod
    def estop_pressed(self) -> bool: ...

    @abstractmethod
    def door_closed(self) -> bool: ...

    @abstractmethod
    def exhaust_ok(self) -> bool: ...

    @abstractmethod
    def lamp_overtemp(self) -> bool: ...


@dataclass
class Hardware:
    clock: object
    stage: Stage
    z_axis: ZAxis
    focus_sensor: FocusSensor
    uv: UVSource
    shutter: Shutter
    camera: AlignmentCamera
    spinner: Spinner
    developer: Developer
    handler: Handler
    hotplates: Dict[str, Hotplate]
    env: EnvSensor
    safety: SafetyInputs
