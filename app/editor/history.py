# 1.0
"""The history of one photo (spec 4.3): a list of steps, each with the complete edits after it, and the position in the
list. No Qt.

  - step 0 is "Original";
  - several changes in a row to the same tool merge into one step that holds the last value;
  - going back greys the later steps; a new change from there removes them."""

import copy

from app.editor import params

ORIGINAL = "original"


class History:
    def __init__(self, original):
        self.steps = [{"tool": ORIGINAL, "label": "Original", "edits": copy.deepcopy(original)}]
        self.index = 0

    @property
    def edits(self):
        """The edits at the current position (a copy)."""
        return copy.deepcopy(self.steps[self.index]["edits"])

    def add(self, tool, label, edits, merge=True):
        """Record a change. Returns False when nothing changed."""
        current = self.steps[self.index]
        if edits == current["edits"]:
            return False
        at_end = self.index == len(self.steps) - 1
        del self.steps[self.index + 1:]
        step = {"tool": tool, "label": label, "edits": copy.deepcopy(edits)}
        if merge and at_end and self.index > 0 and current["tool"] == tool:
            self.steps[self.index] = step
        else:
            self.steps.append(step)
            self.index += 1
        return True

    def go(self, index):
        if 0 <= index < len(self.steps) and index != self.index:
            self.index = index
            return True
        return False

    def undo(self):
        return self.go(self.index - 1)

    def redo(self):
        return self.go(self.index + 1)

    def can_undo(self):
        return self.index > 0

    def can_redo(self):
        return self.index < len(self.steps) - 1

    def to_json(self):
        return {"index": self.index, "steps": copy.deepcopy(self.steps)}

    @classmethod
    def from_json(cls, data, current, base):
        """The history of a .sht file. A damaged one is replaced by "Original" plus one step with the current edits."""
        try:
            steps = [{"tool": str(s["tool"]), "label": str(s["label"]), "edits": params.clean(s["edits"], base)}
                     for s in data["steps"]]
            index = int(data["index"])
            if not steps or steps[0]["tool"] != ORIGINAL or not 0 <= index < len(steps):
                raise ValueError("unusable history")
        except (KeyError, TypeError, ValueError):
            h = cls(base)
            h.add("loaded", "Loaded edits", current)
            return h
        h = cls(steps[0]["edits"])
        h.steps, h.index = steps, index
        if h.steps[h.index]["edits"] != current:          # "edits" wins over the history when they disagree
            h.add("loaded", "Loaded edits", current)
        return h
