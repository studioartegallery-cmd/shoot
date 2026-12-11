# 1.1
"""Focus distance on the live image (10 December 2026), without the camera: reading the position from libgphoto2's data
log (a real message of the R5 Mark II), and the text made from it.

    .venv/bin/python tests/20_01_focus_distance.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.camera import parse_focal_length, parse_focus_position
from app.focusdistance import CALIBRATION, distance_label

LENS = "RF35mm F1.8 MACRO IS STM"
REAL = ("get_viewfinder_image header: (hexdump of 20 bytes)\n"
        "0000  14 00 00 00 20 00 00 00-00 57 ff ff ff ff 00 00  .... ....W......\n"
        "0010  00 0c 91 f0            -                         ....")

FOCAL = 'get_viewfinder_image header: (hexdump of 12 bytes)\n0000  0c 00 00 00 21 00 00 00-23 00 00 00              ....!...#...    \n'     # the R50 at 35 mm

results = []


def check(name, got, want):
    results.append(got == want)
    print(("ok  " if got == want else "FAIL"), name, "" if got == want else f"(got {got!r}, want {want!r})")


check("position from a real message", parse_focus_position(REAL), 87)
check("focal length from a real R50 message", parse_focal_length(FOCAL), 35)
check("another 12-byte block is not a focal length", parse_focal_length(FOCAL.replace("00 21 00", "00 04 00")), None)
check("another block type is ignored", parse_focus_position(REAL.replace("00 20 00 00 00", "00 1f 00 00 00")), None)
check("another message is ignored", parse_focus_position("get_viewfinder_image header: len=20 type=32"), None)
check("measured point", distance_label(LENS, 87), "0.72–0.83 m (87)")
check("near end", distance_label(LENS, 1), "0.17 m (1)")
check("far end", distance_label(LENS, 100), "∞ (100)")
check("unknown lens: the number only", distance_label("Other lens", 40), "focus 40")
check("no position: no text", distance_label(LENS, None), "")
labels = [distance_label(LENS, p) for p in range(101)]
check("every position has a text", all(labels), True)
rows = CALIBRATION[LENS]
check("table is in order", [r[0] for r in rows], sorted(r[0] for r in rows))

print(f"{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
