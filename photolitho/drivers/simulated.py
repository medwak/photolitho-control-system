"""Simulated tool: virtual time, a wafer with random placement error, a lamp
with warm-up, hotplates with first-order thermal response."""

from __future__ import annotations

import math
import random
from typing import Dict, Optional, Tuple

from ..clock import SimClock
from ..errors import HardwareError
from .base import (
    AlignmentCamera,
    Developer,
    EnvSensor,
    FocusSensor,
    Handler,
    Hardware,
    Hotplate,
    SafetyInputs,
    Shutter,
    Spinner,
    Stage,
    UVSource,
    ZAxis,
)

STATIONS = ("cassette", "spinner", "soft_bake", "chill", "stage", "peb", "developer", "hard_bake")


class SimWafer:
    """Shared state: where the wafer sits relative to the mask."""

    def __init__(self, rng: random.Random, diameter_mm: float = 100.0) -> None:
        self.rng = rng
        self.diameter_mm = diameter_mm
        self.on_stage = False
        self.err_x = 0.0
        self.err_y = 0.0
        self.err_th = 0.0
        self.jit_x = 0.0
        self.jit_y = 0.0
        self.bow_um = 0.0

    def place_on_stage(self) -> None:
        self.on_stage = True
        self.err_x = self.rng.uniform(-150.0, 150.0)
        self.err_y = self.rng.uniform(-150.0, 150.0)
        self.err_th = self.rng.uniform(-800.0, 800.0)
        self.bow_um = self.rng.uniform(5.0, 20.0)

    def leave_stage(self) -> None:
        self.on_stage = False


class SimStage(Stage):
    def __init__(self, clock: SimClock, wafer: SimWafer, rng: random.Random,
                 speed_um_s: float = 50000.0, jitter_um: float = 0.08,
                 limit_um: float = 80000.0) -> None:
        self.clock, self.wafer, self.rng = clock, wafer, rng
        self.speed, self.jitter, self.limit = speed_um_s, jitter_um, limit_um
        self.x = self.y = 0.0
        self.homed = False

    def home(self) -> None:
        self.clock.sleep(5.0)
        self.x = self.y = 0.0
        self.homed = True

    def move_abs(self, x_um: float, y_um: float) -> None:
        if not self.homed:
            raise HardwareError("stage not homed")
        if abs(x_um) > self.limit or abs(y_um) > self.limit:
            raise HardwareError("stage target outside travel limits")
        dist = math.hypot(x_um - self.x, y_um - self.y)
        self.clock.sleep(dist / self.speed + 0.05)
        self.x, self.y = x_um, y_um
        self.wafer.jit_x = self.rng.gauss(0.0, self.jitter)
        self.wafer.jit_y = self.rng.gauss(0.0, self.jitter)

    def position(self) -> Tuple[float, float]:
        return self.x, self.y

    def apply_correction(self, dx_um: float, dy_um: float, dtheta_urad: float) -> None:
        self.clock.sleep(0.1)
        w = self.wafer
        w.err_x += dx_um * (1.0 + self.rng.gauss(0.0, 0.02))
        w.err_y += dy_um * (1.0 + self.rng.gauss(0.0, 0.02))
        w.err_th += dtheta_urad * (1.0 + self.rng.gauss(0.0, 0.02))

    def stop(self) -> None:
        pass


class SimZAxis(ZAxis):
    def __init__(self, clock: SimClock, low_um: float = -500.0, high_um: float = 500.0) -> None:
        self.clock, self.low, self.high, self.z = clock, low_um, high_um, 0.0
        self.homed = False

    def home(self) -> None:
        self.clock.sleep(2.0)
        self.z = 0.0
        self.homed = True

    def move_abs(self, z_um: float) -> None:
        if not self.homed:
            raise HardwareError("z axis not homed")
        if not (self.low <= z_um <= self.high):
            raise HardwareError(f"z target {z_um:.1f} um outside [{self.low}, {self.high}]")
        self.clock.sleep(abs(z_um - self.z) / 2000.0 + 0.02)
        self.z = z_um

    def position(self) -> float:
        return self.z


class SimFocusSensor(FocusSensor):
    def __init__(self, wafer: SimWafer, rng: random.Random, noise_um: float = 0.1) -> None:
        self.wafer, self.rng, self.noise = wafer, rng, noise_um

    def measure_height_um(self, x_um: float, y_um: float) -> float:
        radius = self.wafer.diameter_mm * 500.0
        r2 = (x_um * x_um + y_um * y_um) / (radius * radius)
        return self.wafer.bow_um * r2 + self.rng.gauss(0.0, self.noise)


class SimUV(UVSource):
    def __init__(self, clock: SimClock, rng: random.Random, max_irradiance: float = 25.0,
                 warmup_s: float = 60.0) -> None:
        self.clock, self.rng = clock, rng
        self.max_irr, self.warmup = max_irradiance, warmup_s
        self.enabled = False
        self.power = 100.0
        self._t_on = 0.0

    def enable(self) -> None:
        if not self.enabled:
            self.enabled = True
            self._t_on = self.clock.now()

    def disable(self) -> None:
        self.enabled = False

    def is_enabled(self) -> bool:
        return self.enabled

    def set_power_pct(self, pct: float) -> None:
        self.power = pct

    def lamp_ready(self) -> bool:
        return self.enabled and (self.clock.now() - self._t_on) >= self.warmup

    def irradiance_mw_cm2(self) -> float:
        if not self.lamp_ready():
            return 0.0
        drift = 1.0 - 0.00002 * (self.clock.now() - self._t_on)
        return self.max_irr * (self.power / 100.0) * drift * (1.0 + self.rng.gauss(0.0, 0.003))


class SimShutter(Shutter):
    close_latency_s = 0.005

    def __init__(self, clock: SimClock) -> None:
        self.clock = clock
        self._open = False

    def open(self) -> None:
        self.clock.sleep(0.005)
        self._open = True

    def close(self) -> None:
        self._open = False

    def is_open(self) -> bool:
        return self._open


class SimCamera(AlignmentCamera):
    def __init__(self, clock: SimClock, wafer: SimWafer, rng: random.Random,
                 mark_sep_um: float = 8000.0, noise_um: float = 0.02) -> None:
        self.clock, self.wafer, self.rng = clock, wafer, rng
        self.sep, self.noise = mark_sep_um, noise_um

    def capture_marks(self):
        w = self.wafer
        if not w.on_stage:
            raise HardwareError("no wafer on stage for alignment")
        self.clock.sleep(0.05)
        ex, ey = w.err_x + w.jit_x, w.err_y + w.jit_y
        half = w.err_th * 1e-6 * self.sep / 2.0
        g = self.rng.gauss
        left = (ex + g(0, self.noise), ey - half + g(0, self.noise))
        right = (ex + g(0, self.noise), ey + half + g(0, self.noise))
        return left, right


class SimHotplate(Hotplate):
    def __init__(self, clock: SimClock, tau_s: float = 20.0, ambient_c: float = 21.0,
                 dip_c: float = 3.0) -> None:
        self.clock, self.tau, self.ambient, self.dip = clock, tau_s, ambient_c, dip_c
        self._set: Optional[float] = None
        self._t = ambient_c
        self._last = clock.now()

    def _advance(self) -> None:
        now = self.clock.now()
        target = self.ambient if self._set is None else self._set
        self._t = target + (self._t - target) * math.exp(-(now - self._last) / self.tau)
        self._last = now

    def set_temp(self, temp_c: Optional[float]) -> None:
        self._advance()
        self._set = temp_c

    def temperature(self) -> float:
        self._advance()
        return self._t

    def wafer_placed(self) -> None:
        self._advance()
        if self._set is not None:
            self._t -= self.dip


class SimSpinner(Spinner):
    def __init__(self, clock: SimClock) -> None:
        self.clock = clock
        self._rpm = 0.0

    def dispense(self, ml: float, rpm: int) -> None:
        self.clock.sleep(2.0)

    def start(self, rpm: int, ramp_rpm_s: int) -> None:
        self._rpm = float(rpm)

    def rpm(self) -> float:
        return self._rpm

    def stop(self) -> None:
        self._rpm = 0.0


class SimDeveloper(Developer):
    def __init__(self, clock: SimClock) -> None:
        self.clock = clock
        self.spinning = False

    def dispense_developer(self) -> None:
        self.clock.sleep(3.0)

    def start_rinse(self) -> None:
        self.spinning = True

    def start_spin_dry(self, rpm: int) -> None:
        self.spinning = True

    def stop(self) -> None:
        self.spinning = False


class SimHandler(Handler):
    def __init__(self, clock: SimClock, wafer: SimWafer, hotplates: Dict[str, SimHotplate],
                 move_s: float = 3.0) -> None:
        self.clock, self.wafer, self.hotplates, self.move_s = clock, wafer, hotplates, move_s
        self._loc: Optional[str] = "cassette"
        self.vacuum_fault: Dict[str, bool] = {}

    def move_wafer(self, src: str, dst: str) -> None:
        if src not in STATIONS or dst not in STATIONS:
            raise HardwareError(f"unknown station in move {src} -> {dst}")
        if self._loc != src:
            raise HardwareError(f"wafer is at {self._loc}, not {src}")
        self.clock.sleep(self.move_s)
        if src == "stage":
            self.wafer.leave_stage()
        self._loc = dst
        if dst in self.hotplates:
            self.hotplates[dst].wafer_placed()
        if dst == "stage":
            self.wafer.place_on_stage()

    def wafer_station(self) -> Optional[str]:
        return self._loc

    def vacuum_ok(self, station: str) -> bool:
        return not self.vacuum_fault.get(station, False)


class SimEnv(EnvSensor):
    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.temp = 21.0
        self.rh = 45.0

    def temperature_c(self) -> float:
        return self.temp + self.rng.gauss(0.0, 0.05)

    def humidity_pct(self) -> float:
        return self.rh + self.rng.gauss(0.0, 0.3)


class SimSafety(SafetyInputs):
    """Flip these attributes in tests to inject faults."""

    def __init__(self) -> None:
        self.estop = False
        self.door_open = False
        self.exhaust_fault = False
        self.overtemp = False

    def estop_pressed(self) -> bool:
        return self.estop

    def door_closed(self) -> bool:
        return not self.door_open

    def exhaust_ok(self) -> bool:
        return not self.exhaust_fault

    def lamp_overtemp(self) -> bool:
        return self.overtemp


def build_simulated(seed: Optional[int] = None, mark_sep_mm: float = 8.0,
                    wafer_diameter_mm: float = 100.0) -> Hardware:
    rng = random.Random(seed)
    clock = SimClock()
    wafer = SimWafer(rng, wafer_diameter_mm)
    plates = {name: SimHotplate(clock) for name in ("soft_bake", "peb", "hard_bake")}
    return Hardware(
        clock=clock,
        stage=SimStage(clock, wafer, rng),
        z_axis=SimZAxis(clock),
        focus_sensor=SimFocusSensor(wafer, rng),
        uv=SimUV(clock, rng),
        shutter=SimShutter(clock),
        camera=SimCamera(clock, wafer, rng, mark_sep_um=mark_sep_mm * 1000.0),
        spinner=SimSpinner(clock),
        developer=SimDeveloper(clock),
        handler=SimHandler(clock, wafer, plates),
        hotplates=plates,
        env=SimEnv(rng),
        safety=SimSafety(),
    )
