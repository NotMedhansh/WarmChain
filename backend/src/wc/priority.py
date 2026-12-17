"""Need priority = how urgent the shelter says it is + how cold its area will get.

score = urgency * 10                      (urgency 1..5, set by the shelter)
      + max(0, 15 - min_temp_c) * 2       (every degree below 15 C adds 2)
      + 25 if min_temp_c <= 4             (cold-wave bonus)

The 4 C threshold follows the India Meteorological Department's plains
criterion (a cold wave is declared when the actual minimum is <= 4 C).
The weights are my own choice, picked so that a cold wave in one area can
outrank a routine high-urgency need elsewhere. They are not from any standard.
"""

COLD_WAVE_C = 4.0
COMFORT_C = 15.0


def effective_temp(zone):
    """A simulated override (demo cold wave) wins over the forecast."""
    if not zone:
        return COMFORT_C
    if zone.get("override_min_c") is not None:
        return float(zone["override_min_c"])
    return float(zone.get("forecast_min_c", COMFORT_C))


def is_cold_wave(zone):
    return effective_temp(zone) <= COLD_WAVE_C


def score(need, zone):
    t = effective_temp(zone)
    s = int(need.get("urgency", 1)) * 10 + max(0.0, COMFORT_C - t) * 2
    if t <= COLD_WAVE_C:
        s += 25
    return round(s, 1)
