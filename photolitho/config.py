from __future__ import annotations

import json
from dataclasses import dataclass, field, fields, is_dataclass
from typing import Optional

from .errors import ConfigError


@dataclass
class CoatParams:
    dispense_ml: float = 2.0
    dispense_rpm: int = 500
    spin_rpm: int = 4000
    ramp_rpm_s: int = 2000
    spin_time_s: float = 30.0


@dataclass
class BakeParams:
    temp_c: float = 115.0
    time_s: float = 60.0
    tolerance_c: float = 1.0
    settle_timeout_s: float = 900.0
    cooldown_s: float = 30.0


@dataclass
class ExposureParams:
    dose_mj_cm2: float = 120.0
    wavelength_nm: int = 365
    uv_power_pct: float = 100.0
    min_irradiance_mw_cm2: float = 5.0
    dose_tolerance_pct: float = 3.0
    focus_offset_um: float = 0.0
    field_w_mm: float = 10.0
    field_h_mm: float = 10.0
    wafer_diameter_mm: float = 100.0
    edge_exclusion_mm: float = 3.0
    mark_separation_mm: float = 8.0
    align_tolerance_um: float = 0.25
    align_max_iter: int = 6
    align_abort_um: float = 2.0
    die_by_die_align: bool = False
    uv_warmup_timeout_s: float = 300.0


@dataclass
class DevelopParams:
    develop_time_s: float = 60.0
    rinse_s: float = 30.0
    spin_dry_rpm: int = 3000
    spin_dry_s: float = 20.0


@dataclass
class EnvLimits:
    temp_c_min: float = 20.0
    temp_c_max: float = 24.0
    rh_min: float = 30.0
    rh_max: float = 60.0


@dataclass
class Recipe:
    name: str = "default"
    coat: CoatParams = field(default_factory=CoatParams)
    soft_bake: BakeParams = field(default_factory=BakeParams)
    exposure: ExposureParams = field(default_factory=ExposureParams)
    peb: Optional[BakeParams] = None
    develop: DevelopParams = field(default_factory=DevelopParams)
    hard_bake: Optional[BakeParams] = None
    env: EnvLimits = field(default_factory=EnvLimits)

    @classmethod
    def from_dict(cls, data: dict) -> "Recipe":
        try:
            recipe = _build(cls, data)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"bad recipe: {exc}") from exc
        recipe.validate()
        return recipe

    @classmethod
    def load(cls, path: str) -> "Recipe":
        with open(path, "r", encoding="utf-8") as fh:
            return cls.from_dict(json.load(fh))

    def validate(self) -> None:
        c, e = self.coat, self.exposure

        def need(ok: bool, msg: str) -> None:
            if not ok:
                raise ConfigError(msg)

        need(100 <= c.spin_rpm <= 8000, "coat.spin_rpm must be 100..8000")
        need(c.ramp_rpm_s > 0, "coat.ramp_rpm_s must be > 0")
        need(c.spin_time_s > 0, "coat.spin_time_s must be > 0")
        need(0 < c.dispense_ml <= 10, "coat.dispense_ml must be in (0, 10]")
        for label, bake in (("soft_bake", self.soft_bake), ("peb", self.peb), ("hard_bake", self.hard_bake)):
            if bake is None:
                continue
            need(30 <= bake.temp_c <= 250, f"{label}.temp_c must be 30..250")
            need(bake.time_s > 0, f"{label}.time_s must be > 0")
            need(bake.tolerance_c > 0, f"{label}.tolerance_c must be > 0")
        need(e.dose_mj_cm2 > 0, "exposure.dose_mj_cm2 must be > 0")
        need(0 < e.uv_power_pct <= 100, "exposure.uv_power_pct must be in (0, 100]")
        need(e.field_w_mm > 0 and e.field_h_mm > 0, "exposure field size must be > 0")
        need(e.wafer_diameter_mm > 0, "exposure.wafer_diameter_mm must be > 0")
        need(0 <= e.edge_exclusion_mm < e.wafer_diameter_mm / 2, "exposure.edge_exclusion_mm out of range")
        need(e.mark_separation_mm > 0, "exposure.mark_separation_mm must be > 0")
        need(e.align_tolerance_um > 0, "exposure.align_tolerance_um must be > 0")
        need(e.align_max_iter >= 1, "exposure.align_max_iter must be >= 1")
        need(self.develop.develop_time_s > 0, "develop.develop_time_s must be > 0")


def _build(cls, data):
    if data is None:
        return None
    if not isinstance(data, dict):
        raise TypeError(f"expected an object for {cls.__name__}, got {type(data).__name__}")
    known = {f.name: f for f in fields(cls)}
    unknown = set(data) - set(known)
    if unknown:
        raise TypeError(f"unknown keys for {cls.__name__}: {sorted(unknown)}")
    kwargs = {}
    for name, value in data.items():
        target = _resolve_type(known[name].type)
        if target is not None and is_dataclass(target):
            kwargs[name] = _build(target, value)
        else:
            kwargs[name] = value
    return cls(**kwargs)


_TYPES = {
    "CoatParams": CoatParams,
    "BakeParams": BakeParams,
    "Optional[BakeParams]": BakeParams,
    "ExposureParams": ExposureParams,
    "DevelopParams": DevelopParams,
    "EnvLimits": EnvLimits,
}


def _resolve_type(annotation):
    if isinstance(annotation, str):
        return _TYPES.get(annotation)
    return annotation if is_dataclass(annotation) else None
