# 1.1
"""The light sensor in the editor: the same five boxes as on the live view (app/lightsensor.py), here on the photo and
read from its RAW data. The readings are of the light as recorded: lens correction, rotation, perspective and crop
apply, exposure and tone edits do not. The boxes are drawn over the canvas and dragged there; a double-click switches
the middle one off or on. They are not an edit of the photo: where they are is remembered for all photos, in
editor_light_sensor.json beside the settings, with their size."""

import json
import logging

from PySide6.QtCore import QRectF, Qt

from app import lightsensor
from app.ui import sensor_view

log = logging.getLogger("shoot.editor")

ADVICE = {"bright": "clipped in the RAW: take the shot again with less exposure",
          "dark": "too dark: take the shot again with more exposure"}


class SensorOverlay:
    """What the canvas draws and drags. changed(): a box moved or was switched; released(): to be remembered."""

    def __init__(self, path, changed, released):
        boxes, middle, size = None, True, lightsensor.SIZE_DEFAULT
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            boxes, middle = data.get("boxes"), data.get("middle") is not False
            size = data.get("size", size)
        except (OSError, ValueError, AttributeError):
            pass                                    # the first time: the first places
        self.path = path
        self.sensor = lightsensor.LightSensor(boxes, middle_on=middle, size=size)
        self.changed, self.released = changed, released
        self.drag = None

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = {"boxes": self.sensor.positions, "middle": self.sensor.middle_on, "size": self.sensor.size}
            self.path.write_text(json.dumps(data), encoding="utf-8")
        except OSError as e:
            log.warning("the sensor's boxes could not be remembered: %s", e)

    # ---- the canvas

    @staticmethod
    def _fraction(canvas, pos):
        ix, iy = canvas.to_image(pos)
        return ix / canvas.image_w, iy / canvas.image_h

    def _at(self, canvas, pos):
        u, v = self._fraction(canvas, pos)
        return self.sensor.hit(u, v, canvas.image_w / canvas.image_h), u, v

    def press(self, canvas, pos):
        i, u, v = self._at(canvas, pos)
        if i is None:
            return False                            # the canvas pans
        bu, bv = self.sensor.positions[i]
        self.drag = (i, bu - u, bv - v)
        return True

    def move(self, canvas, pos):
        if self.drag is None:
            return
        i, du, dv = self.drag
        u, v = self._fraction(canvas, pos)
        before = list(self.sensor.positions[i])
        self.sensor.move(i, u + du, v + dv, canvas.image_w / canvas.image_h)
        if self.sensor.positions[i] != before:
            self.changed()
        canvas.update()

    def release(self, canvas, pos):
        if self.drag is not None:
            self.move(canvas, pos)
            self.drag = None
            self.released()

    def double(self, canvas, pos):
        """True when the double-click was on the middle box, which it switches."""
        i = self._at(canvas, pos)[0]
        if i != lightsensor.MIDDLE:
            return False
        self.sensor.toggle_middle()
        self.sensor.refresh()
        self.changed()
        self.released()
        canvas.update()
        return True

    def paint(self, painter, canvas):
        def to_widget(u, v):
            at = canvas.to_widget(u * canvas.image_w, v * canvas.image_h)
            return at.x(), at.y()

        sensor_view.paint(painter, QRectF(canvas.rect()), self.sensor, canvas.image_w / canvas.image_h, to_widget)

    def over(self, canvas, pos):
        if self._at(canvas, pos)[0] is None:
            return False
        canvas.setCursor(Qt.CursorShape.SizeAllCursor)
        return True
