# Installing Shoot!

This guide takes you from nothing to your first tethered photo. You type a few commands in a terminal, once.

## What you need

- A computer with **Fedora**. Shoot has been tried on Fedora 45 with KDE Plasma and Python 3.15. Other Linux systems may
  work in part or not at all: see [Other Linux systems](#other-linux-systems).
- An internet connection, about 500 MB of free disk space, and your password (for step 1 only).
- A Canon camera and a USB cable that carries data (some cables only charge).

## 1. Install the system packages

Open a terminal (on KDE: **Konsole**), copy this command, paste it and press Enter. It asks for your password.

```sh
sudo dnf install git gcc make pkgconf-pkg-config curl xz python3-devel python3-pyside6 python3-numpy \
                 libusb1-devel libtool-ltdl-devel libexif-devel perl-Image-ExifTool lensfun-devel
```

When asked to confirm, type `y`. Packages you already have are skipped.

## 2. Download Shoot

```sh
mkdir -p ~/Applications
cd ~/Applications
git clone https://github.com/studioartegallery-cmd/shoot.git
cd shoot
```

This puts Shoot in `~/Applications/shoot`. Another folder works too, but choose it now: the application menu will point
to it.

## 3. Run the installer

```sh
./install.sh
```

It takes a few minutes and does not ask for your password. It:

1. downloads and builds a newer libgphoto2 (the camera library) if yours is older than 2.5.34;
2. creates a private Python environment with the packages Shoot needs;
3. adds lens correction for the editor;
4. adds **Shoot!** to your application menu.

Everything goes into the Shoot folder, apart from the menu entry, its icons, the file type of the editor's `.sht` files
and Python's usual download cache. It has
worked when the last line reads:

```text
Done. Start Shoot! from the application menu, or with ./run.sh
```

## 4. Connect the camera

1. On the camera, set the lens switch (or the focus mode in the camera menu) to **AF**.
2. Turn **Continuous AF** (R5 Mark II) or **Preview AF** (R50) **off**.
3. Set the image quality to **RAW**.
4. Close any other program that may be holding the camera: a file manager showing it, darktable's import or tethering,
   EOS Utility.
5. Connect the USB cable and switch the camera on.

The README explains these settings: [Set up the camera](README.md#set-up-the-camera).

## 5. Start Shoot and take a test photo

Open **Shoot!** from the application menu (or run `./run.sh` in the Shoot folder). Then check:

- the camera's live picture appears in the middle of the window;
- **SHOOT** takes a photo, and it appears under **Last shot** on the right;
- the file is in `~/Pictures/Canon RAW`, in a folder with today's date.

**Your photos are saved on the computer, not on the memory card.**

## Updating

Close Shoot, then:

```sh
cd ~/Applications/shoot
git pull
./install.sh
```

The installer is safe to run again. Your settings are kept.

## If something goes wrong

| What you see | What to do |
|---|---|
| The installer stops and names something missing | Run the command of step 1 again, then `./install.sh` |
| Building libgphoto2 failed | The last lines of `.build/build.log` in the Shoot folder say why |
| "lens correction is left out" | Install `lensfun-devel`, then run `./install.sh` again |
| The camera is not found | Check that it is on, try another cable or port, and close the programs named in step 4 |
| "Shoot is already running" | Only one copy can use the camera: go to the window that is open |
| Shoot no longer starts after you moved its folder | In the new place, delete `.venv` and `.gphoto` and run `./install.sh` |
| The focus buttons seem to do nothing | Turn Continuous AF or Preview AF off on the camera |
| The sliders in the editor are slow | See below |

### Slow sliders in the editor

The editor is fastest on a graphics card with **OpenCL**. Without it, it uses the processor. Install the OpenCL driver
for your graphics chip, then start Shoot again:

| Graphics chip | Package |
|---|---|
| Intel | `sudo dnf install intel-compute-runtime` |
| AMD | `sudo dnf install rocm-opencl` |
| NVIDIA | the CUDA package of your NVIDIA driver, for example `xorg-x11-drv-nvidia-cuda` (from RPM Fusion) |

Only NVIDIA has been tried with Shoot. Which of these works also depends on the age of the chip.

## Removing Shoot

```sh
cd ~/Applications/shoot
./install_desktop.sh --remove
```

Then delete the Shoot folder. Your settings are in `~/.config/shoot` and the log in `~/.local/share/shoot`.

**Look in `~/.local/share/shoot/rescue` before deleting it:** photos that could not be saved to their own folder are
kept there.

## Other Linux systems

Shoot has not been tried on them. You need the equivalents of the packages in step 1: Git, a C compiler and make,
pkg-config, curl, xz, the development files of Python, libusb, libltdl, libexif and lensfun, and ExifTool. PySide6 and
NumPy are installed by the installer if your system has none. After that, steps 2 to 5 are the same.
