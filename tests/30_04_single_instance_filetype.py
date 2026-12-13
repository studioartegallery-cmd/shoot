# 1.1
"""One running copy, and the .sht file type: the real program is started (invisibly, without a camera) with a home folder of
its own, so nothing of the user's settings or file associations is touched.

    .venv/bin/python -I tests/30_04_single_instance_filetype.py
"""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from editor_common import R5, R50, ROOT, check, finish, raw_copy, temp_folder       # noqa: E402

TMP = temp_folder("30_04")
HOME = TMP / "home"
PYTHON = str(ROOT / ".venv" / "bin" / "python")


def environment():
    real = Path.home()
    (HOME / ".local" / "share" / "shoot").mkdir(parents=True)
    (HOME / ".local" / "share" / "shoot" / "lensfun").symlink_to(real / ".local" / "share" / "shoot" / "lensfun")
    env = dict(os.environ, HOME=str(HOME), XDG_DATA_HOME=str(HOME / ".local" / "share"),
               XDG_CONFIG_HOME=str(HOME / ".config"), XDG_CACHE_HOME=str(HOME / ".cache"),
               XDG_CURRENT_DESKTOP="X-Generic", QT_QPA_PLATFORM="offscreen", SHOOT_INSTANCE=f"shoot-test-{os.getpid()}",
               LD_LIBRARY_PATH=str(real / "opt" / "gphoto" / "lib"))
    env.pop("XDG_ACTIVATION_TOKEN", None)
    return env


def log_text():
    path = HOME / ".local" / "share" / "shoot" / "shoot.log"
    return path.read_text(errors="replace") if path.exists() else ""


def wait_for(text, seconds=30.0, count=1):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if log_text().count(text) >= count:
            return True
        time.sleep(0.1)
    return False


def copies(marker):
    """Process ids of programs started by this test (their command line names a file in the test's folder)."""
    out = subprocess.run(["pgrep", "-f", f"app\\.main.*{marker}"], capture_output=True, text=True).stdout
    return [int(p) for p in out.split()]


def main():
    env = environment()
    photos = TMP / "photos"
    a, b = raw_copy(photos, R5, "a.CR3"), raw_copy(photos, R50, "b.CR3")

    print("\n== one running copy")
    first = subprocess.Popen([PYTHON, "-m", "app.main", str(a)], cwd=ROOT, env=env, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    try:
        check("started with a file: straight into the editor", wait_for("editor: a.CR3 ready"), log_text()[-800:])
        check("... and the camera is not started", "Shoot started" in log_text() and "shoot.camera" not in log_text())
        t0 = time.monotonic()
        second = subprocess.run([str(ROOT / "run.sh"), "b.CR3"], cwd=photos, env=env, capture_output=True, text=True,
                                timeout=60)
        check(f"a second start (run.sh, relative name) ends at once ({time.monotonic() - t0:.1f} s)",
              second.returncode == 0, f"{second.returncode} {second.stderr}")
        check("... and the running copy opens the file", wait_for("editor: b.CR3 ready"), log_text()[-800:])
        third = subprocess.run([PYTHON, "-m", "app.main"], cwd=ROOT, env=env, capture_output=True, timeout=60)
        check("a start without a file also hands over and ends", third.returncode == 0 and first.poll() is None
              and "handed over (no file)" in log_text())
    finally:
        first.send_signal(signal.SIGTERM)
        try:
            code = first.wait(30)
        except subprocess.TimeoutExpired:
            first.kill()
            code = "killed"
    check("closing the first copy ends it normally", code == 0, str(code))

    print("\n== the file type, installed into the test's own home folder")
    install = subprocess.run([str(ROOT / "install_desktop.sh")], env=env, capture_output=True, text=True, timeout=120)
    check("install_desktop.sh runs", install.returncode == 0, install.stderr)
    subprocess.run(["update-mime-database", str(HOME / ".local" / "share" / "mime")], env=env, check=True)
    sht = photos / "a.sht"
    sht.write_text("{}")

    def query(*args):
        return subprocess.run(["xdg-mime", "query", *args], env=env, capture_output=True, text=True).stdout.strip()

    check("*.sht is a \"Shoot edit\" file", "application/x-shoot-edit" in subprocess.run(
        ["gio", "info", "-a", "standard::content-type", str(sht)], env=env, capture_output=True, text=True).stdout)
    check("Shoot is its program", query("default", "application/x-shoot-edit") == "shoot.desktop",
          query("default", "application/x-shoot-edit"))
    entry = (HOME / ".local" / "share" / "applications" / "shoot.desktop").read_text()
    check("CR3: in \"Open with\", not made the default", "image/x-canon-cr3" in entry
          and query("default", "image/x-canon-cr3") != "shoot.desktop", query("default", "image/x-canon-cr3"))
    check("an icon for .sht files is installed", (HOME / ".local" / "share" / "icons" / "hicolor" / "128x128" /
          "mimetypes" / "application-x-shoot-edit.png").exists())
    sht.unlink()
    a_sht = photos / "double.sht"
    raw_copy(photos, R5, "double.CR3")
    from app.editor import params, sidecar
    base = params.defaults()
    base["exposure"] = 0.4
    from app.editor.history import History
    sidecar.write(a_sht, sidecar.document(sidecar.raw_record(photos / "double.CR3", a_sht), base,
                                          History(base).to_json(), None))
    before = log_text().count("editor: double.CR3 ready")
    if subprocess.run(["pgrep", "-f", "--", "-m app\\.main"], capture_output=True).returncode == 0:
        print("SKIP  opening the .sht by double click: a copy of Shoot is open (close it to run this check)")
    else:
        subprocess.run(["gio", "open", str(a_sht)], env=env, timeout=60, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        opened = wait_for("editor: double.CR3 ready", count=before + 1)
        check("opening the .sht like a double click starts Shoot with its RAW", opened, log_text()[-600:])
    for pid in copies("double\\.sht"):
        os.kill(pid, signal.SIGTERM)
    end = time.monotonic() + 20
    while copies("double\\.sht") and time.monotonic() < end:
        time.sleep(0.2)
    check("... and it closes", not copies("double\\.sht"))
    removed = subprocess.run([str(ROOT / "install_desktop.sh"), "--remove"], env=env, capture_output=True, timeout=120)
    check("--remove takes the entry and the file type away", removed.returncode == 0
          and not (HOME / ".local" / "share" / "applications" / "shoot.desktop").exists()
          and not (HOME / ".local" / "share" / "mime" / "packages" / "shoot-edit-type.xml").exists()
          and "x-shoot-edit=shoot" not in (HOME / ".config" / "mimeapps.list").read_text())


if __name__ == "__main__":
    main()
    finish()
