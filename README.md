# Photolithography machine control

Python controller for a wafer photolithography cell: spin coat, soft bake, alignment, step-and-repeat UV exposure, post-exposure bake, develop, hard bake. It runs against a simulated tool today and is built so real drivers can be dropped in.

## Run

```
python3 -m photolitho validate recipes/positive_resist_i_line.json
python3 -m photolitho run recipes/positive_resist_i_line.json --sim --seed 1 --report report.json
python3 -m unittest discover -s tests -v
```

Python 3.9+ and no third-party packages. Simulation uses virtual time, so a 14 minute process runs in milliseconds.

## Layout

| File | Role |
|---|---|
| `photolitho/controller.py` | Process sequence, dose control, safe state, abort |
| `photolitho/config.py` | Recipe dataclasses and validation (JSON in) |
| `photolitho/alignment.py` | Two-mark measure/correct loop (x, y, rotation) |
| `photolitho/exposure.py` | Field layout inside the wafer circle, dose maths |
| `photolitho/interlocks.py` | E-stop, door, exhaust, lamp over-temperature, vacuum, room limits |
| `photolitho/drivers/base.py` | Device interfaces you implement for real hardware |
| `photolitho/drivers/simulated.py` | Simulated tool used for tests and `--sim` |

## How it behaves

- **Dose control**: the shutter opens, the monitor diode is integrated, and the shutter closes when dose is reached, allowing for shutter closing latency. Each field must land within `dose_tolerance_pct` of target or the job faults.
- **Alignment**: measures two marks, corrects x, y and rotation, repeats until the residual is within `align_tolerance_um`, otherwise `AlignmentError`.
- **Focus**: wafer height is measured at each field centre and the Z axis follows it, plus `focus_offset_um`.
- **Bakes**: the plate is preheated and settled before the wafer arrives, then settled again after the temperature dip, then held. A deviation of more than twice the tolerance faults the job.
- **Safety**: every wait polls the interlocks and the abort flag. Any fault, abort or error ends in `safe_state()`: shutter closed, UV off, spinner and developer stopped, plates off. UV on with the door open is a fault.
- **Report**: `--report` writes a JSON log with alignment result, per-field dose and focus, and bake deviations.

## Connecting real hardware

Implement the classes in `photolitho/drivers/base.py` for your stage, Z axis, UV source, shutter, camera, hotplates, spinner, developer module, wafer handler, environment sensor and safety inputs. Then:

```python
from photolitho import Controller, Recipe
from photolitho.drivers import Hardware

hw = Hardware(clock=RealClock(), stage=MyStage(), ...)   # RealClock is in photolitho/clock.py
Controller(hw, Recipe.load("recipes/positive_resist_i_line.json")).run()
```

## Safety note

This software layer reacts quickly and logs why, but it is not a safety system. UV lamps, hot plates, solvents and high-speed spinners need a hardwired e-stop chain, door switches and lamp cutoff that work with the software off. The simulated values (lamp warm-up, thermal time constants, stage speed) are placeholders; calibrate dose, focus and alignment against your actual tool.
