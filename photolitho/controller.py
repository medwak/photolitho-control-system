from __future__ import annotations

import threading
from typing import List, Optional

from . import alignment
from .config import BakeParams, Recipe
from .drivers.base import Hardware
from .errors import AbortRequested, LithoError, ProcessError
from .exposure import Field, field_grid, nominal_exposure_time_s
from .interlocks import InterlockMonitor
from .joblog import JobLog

POLL_S = 0.5
EXPOSURE_STEP_S = 0.01


class Controller:
    """Runs one wafer through coat, bake, align, expose, develop.

    Every wait goes through `_wait`, which polls the interlocks and the abort
    flag, so a fault or an operator abort is acted on within POLL_S."""

    def __init__(self, hw: Hardware, recipe: Recipe, joblog: Optional[JobLog] = None) -> None:
        self.hw = hw
        self.recipe = recipe
        self.clock = hw.clock
        self.interlocks = InterlockMonitor(hw)
        self.log = joblog or JobLog(hw.clock)
        self._abort = threading.Event()
        self.state = "idle"

    # ------------------------------------------------------------------ control
    def request_abort(self) -> None:
        self._abort.set()

    def _checkpoint(self) -> None:
        if self._abort.is_set():
            raise AbortRequested("operator abort")
        self.interlocks.check()

    def _wait(self, seconds: float, step: float = POLL_S) -> None:
        end = self.clock.now() + seconds
        while True:
            self._checkpoint()
            remaining = end - self.clock.now()
            if remaining <= 1e-9:
                return
            self.clock.sleep(min(step, remaining))

    def _move(self, src: str, dst: str) -> None:
        self._checkpoint()
        self.hw.handler.move_wafer(src, dst)
        self.log.event("handler", f"wafer {src} -> {dst}")

    # ---------------------------------------------------------------------- job
    def run(self) -> JobLog:
        r = self.recipe
        self.log.data["recipe"] = r.name
        try:
            self.state = "preflight"
            self._preflight()
            self.state = "running"
            self._start_lamp()
            self._move("cassette", "spinner")
            self._coat()
            self._bake("soft_bake", r.soft_bake, source="spinner")
            self._move("chill", "stage")
            self._expose_wafer()
            if r.peb:
                self._bake("peb", r.peb, source="stage")
                self._move("chill", "developer")
            else:
                self._move("stage", "developer")
            self._develop()
            if r.hard_bake:
                self._bake("hard_bake", r.hard_bake, source="developer")
                self._move("chill", "cassette")
            else:
                self._move("developer", "cassette")
            self.state = "done"
            self.log.data["result"] = "ok"
            self.log.event("job", "complete")
        except AbortRequested as exc:
            self.state = "aborted"
            self.log.data["result"] = "aborted"
            self.log.event("job", f"aborted: {exc}")
            raise
        except LithoError as exc:
            self.state = "faulted"
            self.log.data["result"] = "fault"
            self.log.data["fault"] = f"{type(exc).__name__}: {exc}"
            self.log.event("job", f"FAULT {type(exc).__name__}: {exc}")
            raise
        finally:
            self.safe_state()
        return self.log

    def safe_state(self) -> None:
        """Best effort, never raises: light off first, then motion and heat."""
        hw = self.hw
        for action in (
            hw.shutter.close,
            hw.uv.disable,
            hw.spinner.stop,
            hw.developer.stop,
            hw.stage.stop,
            *[(lambda p=p: p.set_temp(None)) for p in hw.hotplates.values()],
        ):
            try:
                action()
            except Exception as exc:  # noqa: BLE001 - must keep going
                self.log.event("safe", f"safe-state action failed: {exc}")
        self.log.event("safe", "safe state applied")

    # ------------------------------------------------------------------ steps
    def _preflight(self) -> None:
        self.interlocks.check_ready()
        self.interlocks.check_environment(self.recipe.env)
        if self.hw.handler.wafer_station() != "cassette":
            raise ProcessError("no wafer waiting in the cassette station")
        self.hw.stage.home()
        self.hw.z_axis.home()
        self.log.event("preflight", "interlocks, environment and homing OK")

    def _start_lamp(self) -> None:
        e = self.recipe.exposure
        self.hw.uv.set_power_pct(e.uv_power_pct)
        self.hw.uv.enable()
        self.log.event("uv", "lamp on, warming up (shutter closed)")

    def _wait_lamp_ready(self) -> None:
        e = self.recipe.exposure
        deadline = self.clock.now() + e.uv_warmup_timeout_s
        while not self.hw.uv.lamp_ready():
            self._checkpoint()
            if self.clock.now() > deadline:
                raise ProcessError("UV lamp did not reach ready state in time")
            self.clock.sleep(POLL_S)

    def _coat(self) -> None:
        c = self.recipe.coat
        sp = self.hw.spinner
        sp.dispense(c.dispense_ml, c.dispense_rpm)
        self._checkpoint()
        sp.start(c.spin_rpm, c.ramp_rpm_s)
        ramp = c.spin_rpm / c.ramp_rpm_s
        self._wait(ramp)
        actual = sp.rpm()
        if abs(actual - c.spin_rpm) > 0.02 * c.spin_rpm:
            raise ProcessError(f"spinner at {actual:.0f} rpm, wanted {c.spin_rpm}")
        self._wait(max(0.0, c.spin_time_s - ramp))
        sp.stop()
        self.log.event("coat", f"coated at {c.spin_rpm} rpm for {c.spin_time_s:.0f} s")

    def _wait_stable(self, plate, target: float, tol: float, timeout: float, label: str) -> None:
        deadline = self.clock.now() + timeout
        while abs(plate.temperature() - target) > tol:
            self._checkpoint()
            if self.clock.now() > deadline:
                raise ProcessError(f"{label} did not settle at {target} C (now {plate.temperature():.1f} C)")
            self.clock.sleep(1.0)

    def _bake(self, name: str, b: BakeParams, source: str) -> None:
        plate = self.hw.hotplates[name]
        plate.set_temp(b.temp_c)
        self._wait_stable(plate, b.temp_c, b.tolerance_c, b.settle_timeout_s, f"{name} plate")
        self._move(source, name)
        self._wait_stable(plate, b.temp_c, b.tolerance_c, b.settle_timeout_s, f"{name} plate recovery")
        self.log.event(name, f"baking {b.time_s:.0f} s at {b.temp_c} C")
        end = self.clock.now() + b.time_s
        worst = 0.0
        while self.clock.now() < end:
            self._checkpoint()
            worst = max(worst, abs(plate.temperature() - b.temp_c))
            if worst > 2 * b.tolerance_c:
                raise ProcessError(f"{name} temperature deviated {worst:.1f} C during bake")
            self.clock.sleep(min(1.0, end - self.clock.now()))
        self.log.data.setdefault("bake_max_dev_c", {})[name] = round(worst, 2)
        plate.set_temp(None)
        self._move(name, "chill")
        self._wait(b.cooldown_s)

    # --------------------------------------------------------------- exposure
    def _expose_wafer(self) -> None:
        e = self.recipe.exposure
        hw = self.hw
        sep_um = e.mark_separation_mm * 1000.0
        self._wait_lamp_ready()
        irr = hw.uv.irradiance_mw_cm2()
        if irr < e.min_irradiance_mw_cm2:
            raise ProcessError(f"irradiance {irr:.2f} mW/cm2 below minimum {e.min_irradiance_mw_cm2}")
        self.log.event("expose", f"irradiance {irr:.2f} mW/cm2, nominal "
                       f"{nominal_exposure_time_s(e.dose_mj_cm2, irr):.2f} s per field")

        result = alignment.align(hw.stage, hw.camera, sep_um, e.align_tolerance_um,
                                 e.align_max_iter, self._checkpoint)
        self.log.data["alignment"] = vars(result)
        self.log.event("align", f"aligned in {result.iterations} corrections, "
                       f"residual {result.residual_um:.3f} um")

        fields = field_grid(e)
        self.log.data["fields"] = []
        self.log.event("expose", f"{len(fields)} fields")
        for f in fields:
            self._expose_field(f, sep_um)
        doses = [d["dose_mj_cm2"] for d in self.log.data["fields"]]
        self.log.data["dose_mean_mj_cm2"] = round(sum(doses) / len(doses), 3)
        self.log.data["dose_min_mj_cm2"] = round(min(doses), 3)
        self.log.data["dose_max_mj_cm2"] = round(max(doses), 3)
        hw.uv.disable()

    def _expose_field(self, f: Field, sep_um: float) -> None:
        e = self.recipe.exposure
        hw = self.hw
        self._checkpoint()
        hw.stage.move_abs(f.x_um, f.y_um)
        z = hw.focus_sensor.measure_height_um(f.x_um, f.y_um) + e.focus_offset_um
        hw.z_axis.move_abs(z)
        if e.die_by_die_align:
            alignment.align(hw.stage, hw.camera, sep_um, e.align_tolerance_um,
                            e.align_max_iter, self._checkpoint)
        dose = self._deliver_dose(e.dose_mj_cm2)
        err = (dose - e.dose_mj_cm2) / e.dose_mj_cm2 * 100.0
        if abs(err) > e.dose_tolerance_pct:
            raise ProcessError(f"field {f.index}: dose {dose:.2f} mJ/cm2 is {err:+.1f}% off target")
        self.log.data["fields"].append({
            "index": f.index, "x_um": f.x_um, "y_um": f.y_um,
            "z_um": round(z, 3), "dose_mj_cm2": round(dose, 3),
        })

    def _deliver_dose(self, target: float) -> float:
        """Integrate the monitor diode and close the shutter when the dose is
        reached, anticipating the shutter's closing latency."""
        hw = self.hw
        e = self.recipe.exposure
        irr0 = hw.uv.irradiance_mw_cm2()
        if irr0 < e.min_irradiance_mw_cm2:
            raise ProcessError(f"irradiance {irr0:.2f} mW/cm2 dropped below minimum")
        t_max = 3.0 * nominal_exposure_time_s(target, irr0)
        dose = 0.0
        elapsed = 0.0
        hw.shutter.open()
        try:
            while True:
                irr = hw.uv.irradiance_mw_cm2()
                if dose + irr * hw.shutter.close_latency_s >= target:
                    break
                dt = min(EXPOSURE_STEP_S, max(1e-4, (target - dose) / max(irr, 1e-6)))
                self.clock.sleep(dt)
                dose += irr * dt
                elapsed += dt
                self._checkpoint()
                if elapsed > t_max:
                    raise ProcessError("exposure took far longer than expected; lamp output failing")
        finally:
            hw.shutter.close()
        dose += irr * hw.shutter.close_latency_s
        return dose

    # ---------------------------------------------------------------- develop
    def _develop(self) -> None:
        d = self.recipe.develop
        dev = self.hw.developer
        dev.dispense_developer()
        self._wait(d.develop_time_s)
        dev.start_rinse()
        self._wait(d.rinse_s)
        dev.start_spin_dry(d.spin_dry_rpm)
        self._wait(d.spin_dry_s)
        dev.stop()
        self.log.event("develop", f"developed {d.develop_time_s:.0f} s, rinsed, dried")
