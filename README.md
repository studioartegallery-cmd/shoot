# Shoot!

<img src="assets/logo-560.png" alt="Shoot!" width="160">

**Tethered shooting for Canon cameras on Linux, made for photographing artwork.**

The camera is connected by USB. You see its live picture on your computer, set the exposure and the focus there, and
take the photo. It is saved on the computer and opened in your editor, or in Shoot's own.

Shoot is part of [StudioArte](https://studioarte.art), a free platform for promoting artists. I made it, like
[ColorBench](https://github.com/studioartegallery-cmd/Colorbench-Qt) and
[Image Resizer](https://github.com/studioartegallery-cmd/Image-Resizer), because I need to photograph my own artwork.

![Shoot's window: five boxes on an artwork show how evenly it is lit](assets/manual/light-sensor.jpg)

- **Light sensor:** five boxes on the live picture show, in stops, how even your light is while you move the lamps.
- **Focus meter:** a bar that rises as the detail you chose gets sharper.
- **Editor:** straighten the artwork, correct the colour with a colour card, and export at the size you need.

[Install it](INSTALL.md) or read the [user manual](MANUAL.md).

## Do you have another Canon?

I made Shoot for my own two cameras, an EOS R5 Mark II and an EOS R50, and have tried it only on those, on Fedora 45.
If you try it with another Canon or another Linux, please open an issue and tell me how it went, also if it did not
work.

Use Shoot at your own risk. There is no warranty, and I cannot promise support. While the camera is connected, your
photos are saved on the computer and not on the memory card.

## What it has been tried on

| Camera | Lens |
|---|---|
| Canon EOS R5 Mark II | RF35mm F1.8 MACRO IS STM |
| Canon EOS R50 | RF24-105mm F4-7.1 IS STM |

Computer: Fedora 45 with KDE Plasma, Python 3.15. Other cameras, lenses and Linux systems may work in part or not at
all.

On Ubuntu, Debian, Arch and openSUSE, Shoot has been installed and tested automatically on a clean system, but **not
yet with a camera or on a real desktop**: see the [installation guide](INSTALL.md#what-you-need).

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

## Install

The commands below are for **Fedora**. The [installation guide](INSTALL.md) has them for Ubuntu, Linux Mint, Debian,
Arch and openSUSE too, goes through each step and says what to do when something goes wrong.

1. Install what has to come from the system:

   ```sh
   sudo dnf install git gcc make pkgconf-pkg-config curl xz python3-devel python3-pyside6 python3-numpy \
                    libusb1-devel libtool-ltdl-devel libexif-devel perl-Image-ExifTool lensfun-devel
   ```

2. Download Shoot and run its installer:

   ```sh
   mkdir -p ~/Applications && cd ~/Applications
   git clone https://github.com/studioartegallery-cmd/shoot.git
   cd shoot
   ./install.sh
   ```

   It needs an internet connection and takes a few minutes. It also builds the part that corrects lenses (lensfunpy);
   without `lensfun-devel` Shoot installs anyway, with no lens correction. Shoot needs libgphoto2 2.5.34 or newer; if your system's is
   older, the installer downloads it and builds it inside the project folder. Nothing outside that folder changes,
   apart from Python's usual download cache and the entry in your application menu.

3. Start **Shoot!** from the application menu, or with `./run.sh`.

The editor is fastest with a graphics card that offers OpenCL; without one it uses the processor, and the sliders react
noticeably more slowly. It has been tried on an NVIDIA card.

To update a copy you already have, run `git pull` and then `./install.sh` again.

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

Photos are saved in the **Default Folder**, `~/Pictures/Canon RAW`, in a folder for each day. In Settings you can change
that folder, the file names and the editor.

For a job of its own, choose a **Session folder** at the bottom of the left sidebar: the photos, their edit files and
the exports from Shoot's editor then all go straight into it. Shoot remembers it and names it in a small window when it
starts. **Default** goes back to the Default Folder.

Besides its own editor, Shoot can hand each photo to another one. It does not install any: you install the one you want,
and the list in Settings shows those it finds.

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

## Light sensor

For even light on a flat, pale surface: a painting on a white ground, a print with a white border, a sheet of paper.
Press **Light sensor** under the last shot. Five small boxes appear on the live picture. Drag each one onto something
white; double-click the middle box (5) to switch it off when there is nothing white under it.

- Each box shows how much more or less light it gets than the average, in **stops**, while you move your lamps.
- **Brightest to darkest** turns green at 0.15 stop or less: even enough.
- A box that reads **too bright** or **too dark** does not count. Change the aperture or the shutter speed.
- It needs **continuous light** (flash is not in the live picture), a picture that is zoomed out, and Auto Lighting
  Optimizer **off** in the camera.
- A lens darkens the corners a little. Boxes equally far from the middle of the picture are affected alike.

**Box size**, under the readings, makes the boxes smaller or larger (1 to 10, 5 is usual), for when one takes in
something that is not white.

**Calibrate.** The live picture is bent by the camera's tone curve. The curve for the R5 Mark II with the picture style
Standard is built in. For another camera or picture style the sensor says its readings are approximate until you
calibrate it: put the boxes on something white, set the camera to **M** with a fixed ISO, press **Calibrate** and leave
everything still. Shoot takes six shots, which it does not keep, puts your shutter speed back and remembers the result
for that camera and picture style. Calibration has been tried on the R5 Mark II only.

**In the editor** the same five boxes read a photo from its RAW data, which is the more exact check: open **Light
sensor** in the right sidebar and press **Show boxes**.

What a stop is, and how to work with them, is in [Stops and exposure](EXPOSURE.md).

## Shoot's editor

Press **Edit** under the last shot, or use **File > Open** (Ctrl + O) for any RAW, JPEG, PNG, WebP, TIFF or `.sht` file. The
photo itself is never changed: the edits are kept beside it in a small `.sht` file, and **Export** writes a new picture.

- **Geometry:** lens correction, rotate, perspective (with guides to straighten an artwork), crop, size in mm, cm,
  inches or pixels, and a frame around the picture.
- **Tone:** white balance, exposure, blacks, contrast, clarity, structure, and the exposure of red, green and blue.
- **RGB levels:** black, grey and white points, for all colours together or for each, with pickers and auto levels.
- **Colour equalizer:** the hue, saturation and brightness of eight colours, each on its own.
- **Colour card:** photograph a ColorChecker 24 or a SpyderCheckr 24 under your lights, press **Calibrate** and click
  its four corner patches. Save the result under a name and pick it for every photo taken in the same light. So far
  only the ColorChecker has been tried with a real card.
- **Histogram:** drag it sideways to change the picture.
- **Light sensor:** how evenly the light fell on a RAW photo, see [Light sensor](#light-sensor).
- **Export:** JPEG, or PNG or TIFF (8 or 16 bit), sRGB or Adobe RGB, with extra copies for Instagram if you like.
- **Metadata:** what the file says about the photo, in the left sidebar.
- **Film strip and compare:** put a second photo beside the one you are editing, see [below](#film-strip-and-compare).

Each tool is a box that opens and closes with a click on its title. The boxes on the right are all closed when you
open the editor.

New edits of a RAW photo start with lens correction and a white frame on; both can be turned off, and Settings holds
these starting values. In a session folder exports go next to the photo, otherwise into an `export` folder beside it.

In **perspective**, press **Place guides** and drag the guides onto the edges of the artwork. With the two guides of a corner
in place, click near the corner: a magnified frame opens, and the arrow keys move the picture one pixel at a time
(Shift: 10, Ctrl: 20). Enter keeps it, Esc takes it back.

### Film strip and compare

Under the picture is a strip of the photos in the same folder as the one you are editing; exported pictures are
left out. The thumbnails are the camera's previews, so they do not show your edits, and a dot marks the photos that
have a `.sht` file. **Double-click** a photo to edit it.

**Click** another photo to compare. It appears on the right with its own edits, and the settings of both stand
under them, what differs in bold. The tools change only the left one. Close the comparison with **✕** or Esc.

Both zoom together, and dragging the left photo moves both. If a detail is not in the same place on the two, zoom
in and drag the **right** photo until it matches: from then on they move together like that. Double-click the right
photo to undo it. If the camera was moved or turned between the two shots, they match only near the spot you lined
up. Before / after is off while comparing.

### Keys in the editor

| Key in the editor | Action |
|---|---|
| Ctrl + O | Open |
| Ctrl + S | Save the edits |
| Ctrl + Shift + S | Save the edits under another name |
| Ctrl + E | Export |
| Ctrl + Z / Ctrl + Shift + Z | Undo / redo |
| B | Before / after |
| Esc | Close the comparison |
| Mouse wheel | Zoom |
| Ctrl + Q | Back to the camera |

## Known limits

- An exposure compensation (and possibly a Kelvin value) changed on the camera itself may not show in the app.
- Pressing RESET right after a shot can leave that photo unsaved.
- **The camera disconnects when its auto power-off timer runs out.** Shoot is then waiting for it: half-press the
  shutter button, and the camera normally wakes and reconnects by itself. To avoid this, turn the timer off in the
  camera's menu. If you leave the camera on through long sessions, a longer timer instead of none still saves battery.
- If the camera drops off USB and does not come back, switch it off and on.
- A camera left on may not fall asleep while the cable is in. If you close Shoot with the camera still connected, a
  desktop message reminds you to switch it off.

## Another camera

You are welcome to adapt Shoot to your own camera. Values that differ between Canon models are in `app/cameras.lib`; the
camera commands themselves are in `app/camera.py` and are written for Canon. Other brands need programming. A camera not
listed in `cameras.lib` has the features that depend on it switched off.

## Questions and problems

Use **Issues** on this GitHub page. Please say which camera, lens and Linux system you have, and what you saw. Issues
are public, so check what you attach: the log contains folder paths and camera details.

## Credits

Shoot! concept and creation by Enrico Malatesta.  
Code assistant: Claude Code, made by Anthropic.  
Co-authored by Claude Sonnet 5.5.

Shoot is built on libgphoto2 and python-gphoto2 (the camera), LibRaw through rawpy (RAW files), lensfun (lens
correction), OpenCV and PySide6. The colour equalizer and RGB levels are modelled on darktable's tools of the same kind
and were written anew. Thank you to the people behind all of them.

## License

The code is under the [MIT license](LICENSE). The name "Shoot!"™ and the logo are not: © 2026 Enrico Malatesta, all
rights reserved. See [Name and logo](NAME-AND-LOGO.md).
