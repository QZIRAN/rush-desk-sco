"""Original, deterministic external weather station replay for evaluation."""
from decisions import WAREHOUSE

# Harrisburg, PA. Warehouse coordinates are from the contest's locations table.
# Each row is replay clock, observation time UTC, outdoor relative humidity %.
FRONT = [
    ("12:30", "12:27", 58),
    ("12:45", "12:42", 71),
    ("13:00", "12:58", 81),
    ("13:05", "13:04", 86),
    ("13:08", "13:04", 86),
    ("13:12", "12:31", 55),
    ("13:15", "13:14", 70),
    ("13:25", "13:22", 65),
    ("13:40", "13:39", 62),
    ("14:00", "13:58", 79),
    ("14:15", "14:12", 77),
    ("14:30", "14:28", 61),
]


def reading(step):
    clock, observed, rh = FRONT[step]
    stamp = "2026-12-11T{}:00Z"
    return dict(location=WAREHOUSE, station="Harrisburg replay", latitude=40.264070,
                longitude=-76.795410, clock=stamp.format(clock), observed=stamp.format(observed),
                rh=rh, last=step == len(FRONT) - 1)
