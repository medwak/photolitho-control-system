from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List

from .config import ExposureParams


@dataclass(frozen=True)
class Field:
    index: int
    row: int
    col: int
    x_um: float
    y_um: float


def field_grid(p: ExposureParams) -> List[Field]:
    """Step-and-repeat layout: every field whose four corners fall inside the
    usable wafer circle, ordered in a serpentine to keep stage travel short."""
    radius = (p.wafer_diameter_mm / 2.0 - p.edge_exclusion_mm) * 1000.0
    w, h = p.field_w_mm * 1000.0, p.field_h_mm * 1000.0
    nx, ny = int(radius // w) + 1, int(radius // h) + 1
    fields: List[Field] = []
    row_count = 0
    for row in range(-ny, ny + 1):
        cols = [
            c for c in range(-nx, nx + 1)
            if all(
                math.hypot(c * w + sx * w / 2.0, row * h + sy * h / 2.0) <= radius
                for sx in (-1, 1) for sy in (-1, 1)
            )
        ]
        if not cols:
            continue
        if row_count % 2 == 1:
            cols.reverse()
        row_count += 1
        for c in cols:
            fields.append(Field(len(fields), row, c, c * w, row * h))
    return fields


def nominal_exposure_time_s(dose_mj_cm2: float, irradiance_mw_cm2: float) -> float:
    """mJ/cm^2 divided by mW/cm^2 gives seconds."""
    return dose_mj_cm2 / irradiance_mw_cm2
