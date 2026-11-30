"""Two simulated devices for ``run_test(..., simulate=True)`` (since 0.10.0).

The LED of the simulated sender shines straight into the sensor of the
simulated receiver, inside this program: no device, no USB, no Brick
Daemon. It is meant for trying out the logic of a challenge quickly, the
way a team in Challenge 4 swaps its lowest layer for a file. It does NOT
tell you how your real devices behave; only measuring does that.

What it imitates, roughly:

- The sensor answers with four values, R, G, B and C, that do not match
  the RGB values sent: the colour filters overlap, there is some room
  light, and every reading is a little noisy.
- Gain and integration time scale the values as on the real sensor, and
  values above 65535 are cut off.
- A reading shows the light of the last full integration time before it,
  so right after a change the sensor still reports the old colour. A
  receiver that reads too early sees the previous symbol, as on the real
  device.
"""

from __future__ import annotations

import random
import threading
import time

from . import Reading, _GAINS, _INTEGRATION_TIMES, _Log

# How strongly each filter of the sensor reacts to red, green and blue light
# of the LED (rows: R, G, B, C channel). The filters overlap, as on the real
# sensor, so pure red also shows up a little in green and blue.
_RESPONSE = ((0.90, 0.20, 0.05),
             (0.15, 0.85, 0.20),
             (0.05, 0.25, 0.90),
             (0.80, 0.80, 0.80))
_SCALE = 30          # counts per LED step at gain 16x and 154 ms
_ROOM = (180, 200, 150, 450)   # room light at gain 16x and 154 ms
_NOISE = 0.02        # relative noise of a reading


class _Light:
    """What the simulated LED shows, with the time of every change."""

    def __init__(self):
        self._lock = threading.Lock()
        self._changes = [(0.0, (0, 0, 0))]

    def set(self, rgb):
        with self._lock:
            self._changes.append((time.time(), tuple(rgb)))
            if len(self._changes) > 2000:
                del self._changes[:1000]

    def at(self, moment):
        with self._lock:
            for t, rgb in reversed(self._changes):
                if t <= moment:
                    return rgb
            return self._changes[0][1]

    def now(self):
        with self._lock:
            return self._changes[-1][1]


class SimulatedLed:
    """Behaves like Led, but lights the simulated sensor."""

    def __init__(self, light, uid):
        self._light = light
        self._log = _Log(None)
        self.uid = uid
        self.changes = 0

    def set_color(self, r: int, g: int, b: int) -> None:
        self._light.set((r, g, b))
        self.changes += 1

    def off(self) -> None:
        self.set_color(0, 0, 0)

    @property
    def color(self):
        return self._light.now()


class SimulatedSensor:
    """Behaves like Sensor, but measures the simulated LED."""

    def __init__(self, light, uid):
        self._light = light
        self._log = _Log(None)
        self.uid = uid
        self._gain = 16
        self._integration_time = 154
        self._rng = random.Random()

    @property
    def integration_time(self):
        return self._integration_time

    @property
    def gain(self):
        return self._gain

    def set_integration_time(self, ms: float) -> None:
        if ms not in _INTEGRATION_TIMES:
            raise ValueError(f"There is no integration time of {ms} ms. "
                             f"Allowed: {sorted(_INTEGRATION_TIMES)}")
        self._integration_time = ms

    def set_gain(self, factor: int) -> None:
        if factor not in _GAINS:
            raise ValueError(f"There is no gain of {factor}x. "
                             f"Allowed: {sorted(_GAINS)}")
        self._gain = factor

    def set_light(self, on: bool) -> None:
        pass

    def read(self) -> Reading:
        it = self._integration_time / 1000
        # The newest finished reading began one to two integration times ago;
        # it shows the light in the middle of that time
        r, g, b = self._light.at(time.time() - 1.5 * it)
        factor = self._gain / 16 * self._integration_time / 154
        values = []
        for row, room in zip(_RESPONSE, _ROOM):
            light = (row[0] * r + row[1] * g + row[2] * b) * _SCALE + room
            light *= factor * (1 + self._rng.gauss(0, _NOISE))
            values.append(max(0, min(65535, round(light))))
        return Reading(*values)


class SimulatedDevice:
    """A simulated LifiDevice: an LED and a sensor, no hardware."""

    def __init__(self, light_out, light_in, name):
        self.master_uid = name
        self.led = SimulatedLed(light_out, f"{name}-led")
        self.sensor = SimulatedSensor(light_in, f"{name}-sensor")
        self._log = _Log(None)

    def close(self):
        pass


def devices():
    """A sending and a receiving device: the LED of the first shines into
    the sensor of the second."""
    light = _Light()
    other = _Light()
    return {"sender": SimulatedDevice(light, other, "simulated-sender"),
            "receiver": SimulatedDevice(other, light, "simulated-receiver")}
