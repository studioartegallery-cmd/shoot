# Shoot!

<p>
  <img src="assets/logo-560.png" alt="Shoot!" width="256">
  <img src="assets/shoot-256.png" alt="Shoot! icon" width="256">
</p>

Tethered shooting for Canon cameras on Linux: see the camera's live picture on your computer, set the exposure, focus,
take the photo, and have it saved on the computer and opened in your editor. The camera is connected by USB.

**I made Shoot for my own two cameras and have tried it only on those. Use it at your own risk. There is no warranty and
no promise of support.**

## What it has been tried on

| Camera | Lens |
|---|---|
| Canon EOS R5 Mark II | RF35mm F1.8 MACRO IS STM |
| Canon EOS R50 | RF24-105mm F4-7.1 IS STM |

Computer: Fedora 45 with KDE Plasma, Python 3.15. Other cameras, lenses and Linux systems may work in part or not at
all.

## Lenses make a difference

Some of what Shoot can do depends on the lens, and on how autofocus is switched on or off for it.

- **Lens with an AF / MF switch** (for example the RF35mm F1.8 Macro): set the switch to **AF**. With the switch on
  **MF**, autofocus does not work from Shoot; the app says "Lens switch on MF" and shoots without focusing. On this lens
  the focus buttons still move the focus.
- **Lens without a switch** (for example the RF24-105mm F4-7.1): AF or MF is chosen in the **camera's menu**. Set it to
  **AF**.

The focus distance shown in manual focus is in metres only for the RF35mm F1.8 Macro, which it was measured with. With
other lenses it is a plain number.

## Set up the camera

| Setting | Set it to |
|---|---|
| Lens switch, or focus mode in the camera menu | AF (also when you focus by hand from Shoot) |
| **Continuous AF** (R5 Mark II) or **Preview AF** (R50) | **Off**, otherwise the focus buttons seem to do nothing |
| Image quality | RAW (for RAW + JPEG, see Settings in the app) |
| Camera menu on the camera's screen | Closed while shooting, otherwise the live picture pauses |

Also close other programs that may be holding the camera (a file manager showing it, darktable's camera import or
tethering, EOS Utility).

**Your photos go to the computer, not to the memory card.** While connected, Shoot sets the camera to keep each photo in
its own memory only until the computer has saved it. This also applies to photos taken with the camera's shutter button.

## Install (Fedora)

1. Install what has to come from the system:

   ```sh
   sudo dnf install gcc make pkgconf-pkg-config curl xz python3-devel python3-pyside6 python3-numpy \
                    libusb1-devel libtool-ltdl-devel libexif-devel
   ```

2. Download this project, open a terminal in its folder and run:

   ```sh
   ./install.sh
   ```

   It needs an internet connection and takes a few minutes. Shoot needs libgphoto2 2.5.34 or newer; if your system's is
   older, the installer downloads it and builds it inside the project folder. Nothing outside that folder changes,
   apart from Python's usual download cache and the entry in your application menu.

3. Start **Shoot!** from the application menu, or with `./run.sh`.

If you move the folder, delete `.venv` and `.gphoto` and run `./install.sh` again. To remove Shoot, run
`./install_desktop.sh --remove` and delete the folder; settings are in `~/.config/shoot`, the log in
`~/.local/share/shoot`.

## Using it

### Keys

| Key | Action |
|---|---|
| Ctrl + Space | Shoot |
| F | Autofocus once |
| M | Switch between AM and MF |
| Left / Right | Focus near / far, small step |
| Ctrl + Left / Right | Medium step |
| Ctrl + Shift + Left / Right | Large step |
| Esc | Remove the focus box |
| Ctrl + , | Settings |

### AM and MF

The only difference between them is what **SHOOT** does.

- **AM** (assisted manual): the camera focuses first, and no photo is taken unless it has focused. This also changes a
  focus you set by hand.
- **MF**: the photo is taken with the focus as it is, sharp or not.

**F** (autofocus once) works in both. In MF, press F whenever you want the camera to focus for you; the shot then keeps
that focus. (With a lens switched to MF there is no autofocus at all: see "Lenses make a difference".)

### On the live picture

- **Click:** put the autofocus point there.
- **Mouse wheel:** zoom, from the whole picture up to 200 %. Drag to move around.
- **Ctrl + drag:** draw a focus box. The bar next to it rises as the picture inside gets sharper.

### Saving and editing

Photos are saved in `~/Pictures/Canon RAW`, in a folder for each day. In Settings you can change the folder, the file
names and the editor. Shoot does not install any editor: you install the one you want, and the list in Settings shows
those it finds.

| Editor | In Shoot's list | Tried with Shoot |
|---|---|---|
| darktable | Yes | Yes |
| GIMP | Yes | Yes |
| ART (the system-wide Flatpak) | Yes | Yes |
| RawTherapee | Yes | No |
| digiKam | Yes | No |

For any other editor, or one installed another way, choose "Custom command".

- GIMP cannot read RAW files by itself: it may start darktable or RawTherapee to do it.
- The ART Flatpak can only read files inside your home folder.
- Bringing darktable's window to the front works on KDE only.

## Known limits

- An exposure compensation (and possibly a Kelvin value) changed on the camera itself may not show in the app.
- Pressing RESET right after a shot can leave that photo unsaved.
- **The camera disconnects when its auto power-off timer runs out.** Shoot is then waiting for it: half-press the
  shutter button, and the camera normally wakes and reconnects by itself. To avoid this, turn the timer off in the
  camera's menu. If you leave the camera on through long sessions, a longer timer instead of none still saves battery.
- If the camera drops off USB and does not come back, switch it off and on.

## Another camera

You are welcome to adapt Shoot to your own camera. Values that differ between Canon models are in `app/cameras.lib`; the
camera commands themselves are in `app/camera.py` and are written for Canon. Other brands need programming. A camera not
listed in `cameras.lib` has the features that depend on it switched off.

## Questions and problems

Use **Issues** on this GitHub page. Please say which camera, lens and Linux system you have, and what you saw. Issues
are public, so check what you attach: the log contains folder paths and camera details.

## License

The code is under the MIT license. The name "Shoot!" and the logo are not: see [LICENSE](LICENSE).
