from __future__ import annotations

from .config import EnvLimits
from .drivers.base import Hardware
from .errors import InterlockError, ProcessError


class InterlockMonitor:
    """Software view of the safety chain. The real protection must be hardwired
    (e-stop, door switches, lamp cutoff); this layer makes the controller react
    quickly and record why."""

    def __init__(self, hw: Hardware) -> None:
        self.hw = hw

    def check(self) -> None:
        s = self.hw.safety
        if s.estop_pressed():
            raise InterlockError("emergency stop pressed")
        if not s.exhaust_ok():
            raise InterlockError("exhaust / ventilation fault")
        if s.lamp_overtemp():
            raise InterlockError("lamp over-temperature")
        if self.hw.uv.is_enabled() and not s.door_closed():
            raise InterlockError("door open while UV source is enabled")
        station = self.hw.handler.wafer_station()
        if station in ("spinner", "stage", "developer") and not self.hw.handler.vacuum_ok(station):
            raise InterlockError(f"vacuum lost at {station}")

    def check_ready(self) -> None:
        """Stricter checks used before a job starts."""
        self.check()
        if not self.hw.safety.door_closed():
            raise InterlockError("door open")

    def check_environment(self, limits: EnvLimits) -> None:
        t = self.hw.env.temperature_c()
        rh = self.hw.env.humidity_pct()
        if not (limits.temp_c_min <= t <= limits.temp_c_max):
            raise ProcessError(f"room temperature {t:.1f} C outside {limits.temp_c_min}-{limits.temp_c_max} C")
        if not (limits.rh_min <= rh <= limits.rh_max):
            raise ProcessError(f"humidity {rh:.0f}% outside {limits.rh_min}-{limits.rh_max}%")
