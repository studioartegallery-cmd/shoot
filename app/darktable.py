# 1.1
"""Talking to a darktable that is already running, and bringing its window to the front (KDE). No Qt.

Starting a second darktable only flashes its splash screen: the copy hands the photo to the running one and quits, and
the running window stays where it was. Instead the photo is given to the running darktable over D-Bus (the same call
the second copy would make), and KWin is asked to raise the window, with a three-line KWin script (an application may
not raise another one's window itself under Wayland). Without KWin the raise does nothing.

Rev 1.1: darktable's own "Open" call showed another photo at times (in darkroom it keeps the photo it
has, from lighttable it can take the one under the mouse). With Lua (on in a normal darktable) the photo is now named
exactly: in lighttable it is selected and scrolled to, otherwise it is shown in darkroom. Without Lua, "Open" as before.
"""

import logging
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path

log = logging.getLogger("shoot.darktable")

SERVICE = "org.darktable.service"
BUSCTL = ["busctl", "--user", "--auto-start=no"]
SCRIPT_NAME = "shoot-raise-darktable"
SCRIPT = """for (const w of workspace.windowList()) {
    if (w.normalWindow && String(w.resourceClass).toLowerCase().includes("darktable")) {
        w.minimized = false;
        workspace.activeWindow = w;
    }
}
"""


def is_darktable(argv):
    """The editor is plain darktable. With options (another library, say) it is started as the user wrote it."""
    return bool(argv) and len(argv) == 1 and Path(argv[0]).name == "darktable"


def _call(*args):
    return subprocess.run(BUSCTL + list(args), capture_output=True, text=True, timeout=2.0, check=True).stdout


def is_running():
    try:
        _call("status", SERVICE)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


SHOW = """local dt = require "darktable"
local image = dt.database.import(PATH)
if dt.gui.current_view() == dt.gui.views.lighttable then
    local listed = false
    for _, other in ipairs(dt.collection) do
        if other == image then listed = true break end
    end
    if not listed then          -- show its folder
        local rule = dt.gui.libs.collect.new_rule()
        rule.mode = "DT_LIB_COLLECT_MODE_AND"
        rule.item = "DT_COLLECTION_PROP_FILMROLL"
        rule.data = image.path
        dt.gui.libs.collect.filter({rule})
    end
    dt.gui.selection({image})
    dt.gui.views.lighttable.set_image_visible(image)
elseif dt.gui.current_view() == dt.gui.views.darkroom then
    dt.gui.views.darkroom.display_image(image)
else                            -- map, print ...: darktable changes the view a moment after it is asked
    dt.gui.selection({image})
    dt.gui.current_view(dt.gui.views.darkroom)
    dt.control.dispatch(function()
        dt.control.sleep(700)
        dt.gui.views.darkroom.display_image(image)
    end)
end
return "shown"
"""


def lua_text(text):
    """A text as a Lua string."""
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def has_lua():
    try:
        return _call("get-property", SERVICE, "/darktable", SERVICE + ".Remote", "LuaEnabled").split() == ["b", "true"]
    except (OSError, subprocess.SubprocessError):
        return False


def open_argv(path, lua=None):
    """The command that shows a photo in the running darktable."""
    if lua is None:
        lua = has_lua()
    method, text = ("Lua", SHOW.replace("PATH", lua_text(path))) if lua else ("Open", str(path))
    return BUSCTL + ["call", SERVICE, "/darktable", SERVICE + ".Remote", method, "s", text]


def raise_window():
    """Bring darktable's window to the front. Does not wait."""
    threading.Thread(target=_raise, daemon=True).start()


def _raise():
    try:
        script = Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / f"{SCRIPT_NAME}.js"
        script.write_text(SCRIPT)
        kwin = ("call", "org.kde.KWin")
        scripting = ("/Scripting", "org.kde.kwin.Scripting")
        number = _call(*kwin, *scripting, "loadScript", "ss", str(script), SCRIPT_NAME).split()[-1]
        try:
            _call(*kwin, f"/Scripting/Script{number}", "org.kde.kwin.Script", "run")
            time.sleep(0.5)                 # KWin reads the file after "run" has answered
        finally:
            _call(*kwin, *scripting, "unloadScript", "s", SCRIPT_NAME)
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as e:
        log.warning("could not raise darktable's window: %s", e)
