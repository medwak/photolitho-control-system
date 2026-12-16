from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from .drivers.base import AlignmentCamera, Stage
from .errors import AlignmentError


@dataclass
class AlignResult:
    iterations: int
    dx_um: float
    dy_um: float
    dtheta_urad: float
    residual_um: float


def measure(camera: AlignmentCamera, sep_um: float):
    """Two-mark measurement: mean offset gives x/y error, mark height
    difference over the mark separation gives rotation."""
    (x1, y1), (x2, y2) = camera.capture_marks()
    dx = (x1 + x2) / 2.0
    dy = (y1 + y2) / 2.0
    dtheta_urad = (y2 - y1) / sep_um * 1e6
    return dx, dy, dtheta_urad


def residual_um(dx: float, dy: float, dtheta_urad: float, sep_um: float) -> float:
    """Worst-case misalignment at the marks, in um."""
    return max(abs(dx), abs(dy), abs(dtheta_urad) * 1e-6 * sep_um / 2.0)


def align(stage: Stage, camera: AlignmentCamera, sep_um: float, tol_um: float,
          max_iter: int, checkpoint: Optional[Callable[[], None]] = None) -> AlignResult:
    """Measure, correct, repeat until the residual is within tolerance."""
    last = 0.0
    for it in range(max_iter + 1):
        dx, dy, dth = measure(camera, sep_um)
        last = residual_um(dx, dy, dth, sep_um)
        if last <= tol_um:
            return AlignResult(it, dx, dy, dth, last)
        if it == max_iter:
            break
        stage.apply_correction(-dx, -dy, -dth)
        if checkpoint:
            checkpoint()
    raise AlignmentError(
        f"alignment did not converge in {max_iter} corrections "
        f"(residual {last:.3f} um, tolerance {tol_um} um)"
    )
