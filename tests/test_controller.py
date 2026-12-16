import os
import unittest

from photolitho import (
    AbortRequested, AlignmentError, ConfigError, Controller, InterlockError,
    ProcessError, Recipe,
)
from photolitho.alignment import residual_um
from photolitho.drivers.simulated import build_simulated
from photolitho.exposure import field_grid

RECIPE = os.path.join(os.path.dirname(__file__), "..", "recipes", "positive_resist_i_line.json")


def make(seed=1, mutate=None):
    recipe = Recipe.load(RECIPE)
    if mutate:
        mutate(recipe)
    e = recipe.exposure
    hw = build_simulated(seed, e.mark_separation_mm, e.wafer_diameter_mm)
    return hw, Controller(hw, recipe)


class HappyPath(unittest.TestCase):
    def test_full_job_completes_and_wafer_returns(self):
        hw, ctl = make()
        ctl.run()
        self.assertEqual(ctl.state, "done")
        self.assertEqual(hw.handler.wafer_station(), "cassette")
        self.assertFalse(hw.uv.is_enabled())
        self.assertFalse(hw.shutter.is_open())

    def test_dose_within_tolerance_for_every_field(self):
        _, ctl = make()
        ctl.run()
        target = ctl.recipe.exposure.dose_mj_cm2
        tol = ctl.recipe.exposure.dose_tolerance_pct
        fields = ctl.log.data["fields"]
        self.assertGreater(len(fields), 0)
        for f in fields:
            self.assertLessEqual(abs(f["dose_mj_cm2"] - target) / target * 100, tol)

    def test_alignment_meets_tolerance(self):
        _, ctl = make()
        ctl.run()
        self.assertLessEqual(ctl.log.data["alignment"]["residual_um"],
                             ctl.recipe.exposure.align_tolerance_um)

    def test_many_seeds(self):
        for seed in range(15):
            _, ctl = make(seed)
            ctl.run()
            self.assertEqual(ctl.log.data["result"], "ok", seed)

    def test_optional_steps_can_be_skipped(self):
        def mutate(r):
            r.peb = None
            r.hard_bake = None
        hw, ctl = make(mutate=mutate)
        ctl.run()
        self.assertEqual(hw.handler.wafer_station(), "cassette")


class Faults(unittest.TestCase):
    def assert_safe(self, hw):
        self.assertFalse(hw.uv.is_enabled())
        self.assertFalse(hw.shutter.is_open())
        self.assertEqual(hw.spinner.rpm(), 0.0)

    def test_estop_during_job(self):
        hw, ctl = make()
        orig = hw.spinner.start

        def start_then_estop(rpm, ramp):
            orig(rpm, ramp)
            hw.safety.estop = True
        hw.spinner.start = start_then_estop
        with self.assertRaises(InterlockError):
            ctl.run()
        self.assertEqual(ctl.state, "faulted")
        self.assert_safe(hw)

    def test_door_open_with_lamp_on(self):
        hw, ctl = make()
        orig = hw.handler.move_wafer

        def move(src, dst):
            orig(src, dst)
            if dst == "stage":
                hw.safety.door_open = True
        hw.handler.move_wafer = move
        with self.assertRaises(InterlockError):
            ctl.run()
        self.assert_safe(hw)

    def test_door_open_before_start_refuses_to_run(self):
        hw, ctl = make()
        hw.safety.door_open = True
        with self.assertRaises(InterlockError):
            ctl.run()
        self.assertEqual(hw.handler.wafer_station(), "cassette")

    def test_exhaust_fault(self):
        hw, ctl = make()
        hw.safety.exhaust_fault = True
        with self.assertRaises(InterlockError):
            ctl.run()

    def test_room_out_of_spec(self):
        hw, ctl = make()
        hw.env.rh = 80.0
        with self.assertRaises(ProcessError):
            ctl.run()

    def test_vacuum_loss_on_stage(self):
        hw, ctl = make()
        hw.handler.vacuum_fault["stage"] = True
        with self.assertRaises(InterlockError):
            ctl.run()
        self.assert_safe(hw)

    def test_dim_lamp_is_rejected(self):
        hw, ctl = make(mutate=lambda r: setattr(r.exposure, "min_irradiance_mw_cm2", 40.0))
        with self.assertRaises(ProcessError):
            ctl.run()
        self.assert_safe(hw)

    def test_alignment_failure(self):
        hw, ctl = make(mutate=lambda r: setattr(r.exposure, "align_tolerance_um", 1e-6))
        with self.assertRaises(AlignmentError):
            ctl.run()
        self.assert_safe(hw)

    def test_abort(self):
        hw, ctl = make()
        orig = hw.spinner.start

        def start_then_abort(rpm, ramp):
            orig(rpm, ramp)
            ctl.request_abort()
        hw.spinner.start = start_then_abort
        with self.assertRaises(AbortRequested):
            ctl.run()
        self.assertEqual(ctl.state, "aborted")
        self.assert_safe(hw)

    def test_hotplate_that_never_settles(self):
        def mutate(r):
            r.soft_bake.settle_timeout_s = 1.0
        hw, ctl = make(mutate=mutate)
        with self.assertRaises(ProcessError):
            ctl.run()
        for plate in hw.hotplates.values():
            plate.set_temp(None)


class Units(unittest.TestCase):
    def test_field_grid_inside_wafer(self):
        r = Recipe.load(RECIPE)
        limit = (r.exposure.wafer_diameter_mm / 2 - r.exposure.edge_exclusion_mm) * 1000
        for f in field_grid(r.exposure):
            for sx in (-1, 1):
                for sy in (-1, 1):
                    x = f.x_um + sx * r.exposure.field_w_mm * 500
                    y = f.y_um + sy * r.exposure.field_h_mm * 500
                    self.assertLessEqual((x * x + y * y) ** 0.5, limit + 1e-6)

    def test_residual(self):
        self.assertAlmostEqual(residual_um(0.1, -0.3, 0.0, 8000), 0.3)
        self.assertAlmostEqual(residual_um(0, 0, 100.0, 8000), 0.4)

    def test_bad_recipes(self):
        for bad in ({"coat": {"spin_rpm": 99999}}, {"bogus": 1}, {"coat": {"nope": 1}},
                    {"exposure": {"dose_mj_cm2": -5}}, {"soft_bake": 5}):
            with self.assertRaises(ConfigError, msg=str(bad)):
                Recipe.from_dict(bad)


if __name__ == "__main__":
    unittest.main()
