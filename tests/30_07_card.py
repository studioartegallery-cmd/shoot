# 1.0
"""Card calibration (spec 6.11, 12.3): the colour maths, then on copies of a card photo and a painting photo the whole
way through the editor: click the corners, apply, save, reopen, use on the painting, export.

    QT_QPA_PLATFORM=offscreen .venv/bin/python -I tests/30_07_card.py [folder for screenshots]

The photos: SHOOT_TEST_CARD and SHOOT_TEST_PAINTING (paths of RAW files; without them only the maths is checked)
and SHOOT_TEST_CORNERS (eight numbers: the card's corner patches as fractions of the picture)."""

import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from editor_common import check, finish, idle, pump, qt, temp_folder    # noqa: E402

import numpy as np                                                                        # noqa: E402
from PySide6.QtCore import QPointF, Qt                                                    # noqa: E402
from PySide6.QtTest import QTest                                                          # noqa: E402

from app.editor import card, colour, sidecar                                              # noqa: E402
from app.editor.ui.editor_view import EditorView                                          # noqa: E402
from app.settings import Settings                                                         # noqa: E402

CARD = Path(os.environ.get("SHOOT_TEST_CARD") or "card.CR3")
PAINTING = Path(os.environ.get("SHOOT_TEST_PAINTING") or "painting.CR3")
CORNERS = [float(v) for v in os.environ.get("SHOOT_TEST_CORNERS", "0.407 0.503 0.530 0.502 0.531 0.613 0.408 0.614")
           .split()]
TMP = temp_folder("30_07")
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else TMP / "screens"
SHOTS.mkdir(parents=True, exist_ok=True)

# ---- the maths (pairs from Sharma, Wu and Dalal's CIEDE2000 test data)
pairs = [((50, 2.6772, -79.7751), (50, 0, -82.7485), 2.0425), ((50, 2.5, 0), (73, 25, -18), 27.1492),
         ((60.2574, -34.0099, 36.2677), (60.4626, -34.1751, 39.4387), 1.2644),
         ((2.0776, 0.0795, -1.135), (0.9033, -0.0636, -0.5514), 0.9082)]
got = card.delta_e([p[0] for p in pairs], [p[1] for p in pairs])
check("colour difference matches the published values", np.allclose(got, [p[2] for p in pairs], atol=1e-4), str(got))
lab = np.array(card.CARDS["spydercheckr24"]["lab"])
check("L*a*b* to the working space and back", np.allclose(card.working_to_lab(card.lab_to_working(lab)), lab, atol=1e-6))

# a made-up camera photographs each card: the fit must find the way back
camera = np.array([[0.55, 0.3, 0.15], [0.1, 0.8, 0.1], [0.05, 0.25, 0.7]])
for name in card.CARDS:
    target = card.lab_to_working(card.CARDS[name]["lab"])
    values = np.linalg.solve(camera, target.T).T * 0.4 / np.array([0.5, 1.0, 0.7])
    r = card.fit(values, name, [1, 1, 1], np.eye(3))
    check(f"made-up camera, {name}: fit under 0.2", r["de"].mean() < 0.2 and r["de"].max() < 1, str(r["de"].max()))

square = [(100, 100), (600, 110), (590, 420), (105, 400)]
for label, clicks in (("clockwise", square), ("anticlockwise", square[::-1]), ("from another corner", square[2:] + square[:2])):
    t = card.turns(clicks)
    check(f"corners clicked {label} are read as a landscape card",
          len(t) == 2 and all(np.linalg.norm(c[1] - c[0]) > np.linalg.norm(c[2] - c[1]) for c in t))

# ---- through the editor
if not CARD.is_file() or not PAINTING.is_file():
    print(f"SKIP  the photos are not there: {CARD}, {PAINTING}")
    finish()
card_copy, painting = (Path(shutil.copy2(p, TMP / p.name)) for p in (CARD, PAINTING))
qt()
settings = Settings()
settings.path = TMP / "settings.json"
view = EditorView(settings)
view.resize(2000, 1200)
view.show()


def ready(path):
    view.open_file(path)
    pump(lambda: view.picture is not None and view.canvas.base is not None, timeout=60)
    idle(view)


def click(fx, fy):
    at = view.canvas.to_widget(fx * view.canvas.image_w, fy * view.canvas.image_h).toPoint()
    QTest.mouseClick(view.canvas, Qt.MouseButton.LeftButton, pos=at)
    pump(settle=0.05)


ready(card_copy)
view.tools.card_type.setCurrentIndex(view.tools.card_type.findData("colorchecker24"))
view.start_mode("card")
idle(view)
for i in range(4):
    click(CORNERS[2 * i], CORNERS[2 * i + 1])
pump(lambda: view.mode.result is not None or view.mode.error, timeout=60)
idle(view)
result = view.mode.result
check("the card is measured", result is not None, view.mode.error)
if result is None:
    finish()
print(f"      before: average {result['before'].mean():.2f}, largest {result['before'].max():.2f};  "
      f"after: average {result['de'].mean():.2f}, largest {result['de'].max():.2f};  "
      f"exposure {result['exposure']:+.2f} EV")
check("average colour difference under 2.3", result["de"].mean() < card.GOOD, str(result["de"].mean()))
check("no clipped patch, so Apply is offered", view.tools.card_apply.isEnabled())
pump(settle=0.2)
check("the report and Apply are on the screen", not view.tools.card_apply.visibleRegion().isEmpty())
view.grab().save(str(SHOTS / "card_calibrate.png"))

view.ask_card_name = lambda suggested: "test light"
check("Apply", view.apply_card())
idle(view)
profile = view.work["card"]
check("the profile is saved and used", profile and [p["name"] for p in view.saved_cards()] == ["test light"]
      and view.work["exposure"] == profile["exposure"] and view.mode is None)
view.grab().save(str(SHOTS / "card_applied.png"))
check("the history names it", view.history.steps[-1]["label"] == "Colour card: test light")
check("saved", view.save())
data = json.loads(view.sht_path.read_text())
check("a .sht with a card is format 2 and holds the whole profile",
      data["format_version"] == 2 and data["edits"]["card"]["matrix"] == profile["matrix"])
view.close_file()
ready(card_copy)
check("reopened with the profile", view.work["card"] == profile)

ready(painting)
check("a new photo starts without a card", view.work["card"] is None)
view.use_card(view.saved_cards()[0])
idle(view)
check("the painting takes the profile, same settings so same exposure",
      view.work["card"] == profile and view.work["exposure"] == profile["exposure"])
kelvin = view.as_shot()
check("White balance starts at the card's value", np.allclose(view.picture.wb.to_mul(*kelvin), profile["mul"], rtol=0.02),
      kelvin)
view.grab().save(str(SHOTS / "card_painting.png"))
dim = dict(profile, shot=dict(profile["shot"], shutter=profile["shot"]["shutter"] * 2))
check("half the light than the card shot: one EV more", card.exposure_for(dim, view.picture.raw.meta)
      == (round(profile["exposure"] + 1, 2), 1.0))
view.use_card(dict(profile, camera="Another camera"))
check("a profile of another camera is refused", view.work["card"] == profile)

# the graphics card and the processor must agree
from app.editor import accel, pipeline                                                    # noqa: E402

images = []
for kind in ("gpu", "cpu"):
    backend = accel.create(kind)
    from app.editor import decode, lens, tuning                                           # noqa: E402

    t = tuning.load()
    raw = decode.load(painting, t["demosaic"])
    picture = pipeline.Picture(raw, backend.prepare(raw), lens.LensDB(), t)
    images.append(pipeline.Renderer(backend, picture).render(view.work, z=0.1).astype(int))
diff = np.abs(images[0] - images[1])
check("graphics card and processor give the same picture", diff.mean() < 0.5 and np.percentile(diff, 99.9) <= 3,
      str((diff.mean(), diff.max())))
from PIL import Image                                                                     # noqa: E402

Image.fromarray(images[0][..., :3].astype(np.uint8)).save(SHOTS / "painting_with_card.png")

view.export_now()
pump(lambda: view.exporter is None, timeout=120)
files = sorted((TMP / "export").glob("*.jpg"))
check("export with the profile", bool(files), list(TMP.iterdir()))
view.use_card(None)
idle(view)
check("None goes back to the camera's colour", view.work["card"] is None and view.work["exposure"] == 0.0)
view.shutdown()
print(f"screenshots: {SHOTS}")
finish()
