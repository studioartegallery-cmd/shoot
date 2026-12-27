# Shoot! user manual

Shoot! takes photos with a Canon camera connected to a Linux computer by USB, and has its own editor for them. This
manual covers using it. For installing it, see the [installation guide](INSTALL.md). For what a stop is and how to
work with stops, see [Stops and exposure](EXPOSURE.md).

Shoot has been used only with the Canon EOS R5 Mark II and EOS R50. What has been tried is listed in the
[README](README.md#what-it-has-been-tried-on).

## Contents

1. [Before you start](#1-before-you-start)
2. [Your first photo](#2-your-first-photo)
3. [The shooting window](#3-the-shooting-window)
4. [Exposure and camera settings](#4-exposure-and-camera-settings)
5. [Focusing](#5-focusing)
6. [Taking photos](#6-taking-photos)
7. [Where your photos go](#7-where-your-photos-go)
8. [Histogram and last shot](#8-histogram-and-last-shot)
9. [Light sensor](#9-light-sensor)
10. [The editor](#10-the-editor)
11. [Check: rotation, lens and light](#11-check-rotation-lens-and-light)
12. [Geometry: perspective, crop, size, frame](#12-geometry-perspective-crop-size-frame)
13. [Colour and tone](#13-colour-and-tone)
14. [Saving and exporting](#14-saving-and-exporting)
15. [Comparing two photos](#15-comparing-two-photos)
16. [Settings](#16-settings)
17. [When something goes wrong](#17-when-something-goes-wrong)
18. [All keys and mouse actions](#18-all-keys-and-mouse-actions)

---

## 1. Before you start

Set the camera up once:

| On the camera | Set it to | Why |
|---|---|---|
| Lens switch, or focus mode in the camera menu | **AF** | Also when you focus by hand from Shoot |
| **Continuous AF** (R5 Mark II) or **Preview AF** (R50) | **Off** | Otherwise the focus buttons seem to do nothing |
| Image quality | **RAW** | For RAW + JPEG, see [Settings](#16-settings) |
| Camera menu on the camera's screen | Closed | An open menu pauses the live picture |

Close any other program that may be holding the camera: a file manager showing it, darktable's import or tethering,
EOS Utility. Then connect the USB cable and switch the camera on.

> **Your photos go to the computer, not to the memory card.** While connected, Shoot has the camera keep each photo in
> its own memory only until the computer has saved it. This also applies to photos taken with the camera's shutter
> button.

## 2. Your first photo

1. Start **Shoot!** from the application menu, or run `./run.sh` in the Shoot folder.
2. A small window says which folder the photos will go to. Press **OK**, or **Change…** to choose another one.
3. Wait for the live picture. The status line at the bottom left reads **Connected**.
4. Set **Shutter**, **Aperture** and **ISO** under the picture.
5. Click on the picture where it should be sharp.
6. Press **SHOOT** (or Ctrl + Space).

The photo appears under **Last shot** on the right.

![The notice at the start, naming the folder](assets/manual/session-notice.jpg)

## 3. The shooting window

![The shooting window](assets/manual/shooting-window.jpg)

| Where | What is there |
|---|---|
| Top | **File** menu: **Open…** and **Open recent**, which open a photo in the editor |
| Left | The camera's settings and information (read only), the **Session folder**, and the **gear** for Settings |
| Middle | The live picture, the **focus meter** bar under it, and the controls |
| Right | **Histogram**, **Last shot**, the **Light sensor** and the number of shots |
| Bottom | Status line: connection, messages, last file, warnings, battery, frames per second |

### The left sidebar

**Camera** shows the shooting mode, exposure, white balance, focus settings, metering, drive mode, image quality,
battery, shots remaining, lens and focal length. **Metadata** shows artist, copyright, owner name, serial number and
firmware as set in the camera. You change values with the controls under the picture, or on the camera.

A value in orange needs attention: the image quality is not RAW, the battery is under 20 %, or the lens switch is on
MF. Grey values mean the camera is not connected.

## 4. Exposure and camera settings

The row of lists under the live picture:

| List | What it sets | When it is greyed out |
|---|---|---|
| **Mode** | M, Av, Tv, P, Fv | |
| **Shutter** | Shutter speed. `1/125` is a fraction of a second, `1.3"` is seconds | In a mode where the camera chooses it (Av, P) |
| **Aperture** | f-number | In a mode where the camera chooses it (Tv, P), or with no lens |
| **ISO** | ISO or Auto | |
| **Exp. comp.** | Exposure compensation | In M, unless ISO is Auto |
| **White balance** | Auto, AWB White, Daylight, Shadow, Cloudy, Tungsten, Fluorescent, Flash, Color Temperature | |
| **Kelvin** | Colour temperature. Shown only with **Color Temperature**: pick one, or type a number and press Enter | |
| **AF operation** | One Shot, AI Servo, AI Focus | With the lens switch on MF |

If the camera refuses a value or takes another one, the status line says so and the list shows what the camera really
has. Bulb and the scene modes are not offered.

## 5. Focusing

### AM and MF

The button next to the focus steps shows **AM** or **MF** (key **M**). The only difference is what **SHOOT** does:

| | What SHOOT does |
|---|---|
| **AM** (assisted manual) | The camera focuses first. No photo is taken unless it has focused. A focus you set by hand is changed |
| **MF** | The photo is taken with the focus as it is, sharp or not |

**F** (the button or the key) focuses once, in both. In MF, press F whenever you want the camera to focus for you.

### The AF point

**Show grid** (under the picture) lays two horizontal and two vertical lines over the live picture, to help you set the
camera square to the artwork. Drag a line to where an edge should be; double-click one to put all four back. The lines
stay where they are on the screen when you zoom.

**Click on the live picture** to put the autofocus point there. **AFp** shows or hides the marker. While it is hidden,
clicks do nothing, so you cannot move the point by accident.

### Focus by hand

Six buttons move the focus: **L M S** towards near, **S M L** towards far (large, medium, small step).

| Step | Near | Far |
|---|---|---|
| Small | Left | Right |
| Medium | Ctrl + Left | Ctrl + Right |
| Large | Ctrl + Shift + Left | Ctrl + Shift + Right |

The camera takes about three steps a second; extra presses are ignored.

In manual focus the focus distance is written in the bottom right corner of the picture. It is in metres only for the
RF35mm F1.8 Macro, which it was measured with; for other lenses it is a plain number.

### Zoom

| To | Do this |
|---|---|
| Zoom in and out | Mouse wheel over the picture, up to 200 % |
| See 100 % | **1:1** |
| See the whole picture | **Fit** |
| Move around when zoomed | Drag the picture |

### The focus meter

1. Hold **Ctrl** and drag on the picture to draw a box around a detail with fine edges.
2. Move the focus. The bar under the picture grows as the detail gets sharper. The thin mark stays at the highest
   value reached.
3. Go back and forth until the bar reaches the mark again.

| Handle of the box | What dragging it does |
|---|---|
| Top left | Moves the box |
| Middle of the right side | Makes it wider or narrower |
| Middle of the bottom | Makes it taller or shorter |

**Esc** removes the box. A click elsewhere on the picture removes it too and moves the AF point.

The bar compares a detail with itself. Its length means nothing between two different boxes or subjects.

### Lenses

| Lens | What to do |
|---|---|
| With an AF / MF switch | Leave it on **AF**. On **MF** autofocus does not work: Shoot says "Lens switch on MF" and shoots without focusing. On the RF35mm Macro the focus buttons still work |
| Without a switch | Choose **AF** in the camera's menu |

## 6. Taking photos

Press **SHOOT**, **Ctrl + Space**, or the camera's own shutter button. All three save the photo to the computer. The
status line says **Saved** and the file name.

SHOOT is greyed out while live view is on if **Camera HDMI** is ticked in [Settings](#16-settings), and while a shot or autofocus is running.

| Button | What it does |
|---|---|
| **Live view: on / off** | Switches the live picture. Off saves the camera's battery |
| **RESET** | Connects to the camera again from the start. Use it if the camera stops answering |

> Pressing **RESET** right after a shot can leave that photo unsaved. Wait for **Saved** first.

When you close Shoot with the camera connected, a desktop message reminds you to switch the camera off. You can turn
this off in Settings.

## 7. Where your photos go

| | Folder |
|---|---|
| No session folder | `~/Pictures/Canon RAW`, in a folder for each day, such as `2026-12-15` |
| With a session folder | Straight into it, together with their edit files and exports |

Use a **session folder** to keep one job together. Press **Change…** at the bottom of the left sidebar and choose a
folder. **Default** goes back. Shoot remembers it and names it each time it starts. If the folder is on a drive that
is not plugged in, photos go to the default folder until it is back.

Files are named like `20261215_143012_0007.CR3`: date, time and a counter. You can change the pattern in
[Settings](#16-settings).

If the folder cannot be written, the photo is saved in `~/.local/share/shoot/rescue` and the status line says so.

## 8. Histogram and last shot

### Histogram

| Button | Shows |
|---|---|
| **Live** / **Last shot** | The live picture, or the camera's preview of the last photo |
| **Lin** / **Log** | Linear or logarithmic height. Log makes small amounts visible |
| **Brightness** / **RGB** / **R G B** | Brightness, the three colours on top of each other, or three separate bands |

**Highlights clipped** and **Shadows clipped** give the share of pixels that are burnt out or solid black. They turn
orange from 0.5 % and 2 %. The histogram shows the camera's rendering, not the RAW data.

### Last shot

The thumbnail, file name, time, shutter speed, aperture and ISO of the last photo.

| Button | What it does |
|---|---|
| **Open** (or a click on the thumbnail) | Opens the photo in the other editor chosen in Settings |
| **Edit** | Opens it in Shoot's own editor |
| **Light sensor** | See the next section |
| **Show folder** | Opens the folder in your file manager |

## 9. Light sensor

The light sensor helps you place your lamps so that a flat, pale surface is lit evenly: a painting on a white ground,
a print with a white border, a sheet of paper.

![The light sensor on the live picture](assets/manual/light-sensor.jpg)

It needs **continuous light** (flash is not in the live picture), the picture zoomed out, and **Auto Lighting
Optimizer off** in the camera.

1. Press **Light sensor**. Five small boxes appear.
2. Drag each one onto something white.
3. Double-click box **5** to switch it off if there is nothing white under it. Double-click again to switch it on.
4. Move your lamps and watch the numbers.

**Box size**, under the readings, makes the five boxes smaller or larger, from 1 to 10. 5 is the usual size, 1 is a
fifth as wide and 10 twice as wide. Make them smaller when a box takes in something that is not white. The boxes stay
where you put them; a double-click on the slider goes back to 5. Very small boxes see little of the live picture, so
their numbers move a bit more.

| Reading | Meaning |
|---|---|
| A number such as `+0.13` or `−0.10` | How much more or less light this box gets than the average, in stops |
| **Brightest to darkest** | The difference between the best and worst lit box. **Green** at 0.15 stop or less: even enough |
| **too bright** / **too dark** | That box does not count. Change the aperture or the shutter speed |

A lens darkens the corners a little. Boxes equally far from the middle of the picture are affected alike.

### Calibrate

The camera bends the tones of the live picture. The correction for the R5 Mark II with picture style **Standard** is
built in. For another camera or picture style Shoot says the readings are approximate until you calibrate:

1. Put all the boxes on something white.
2. Set the camera to **M** with a fixed ISO.
3. Press **Calibrate**, and leave camera, lights and white as they are.

Shoot takes six shots, which it does not keep, puts your shutter speed back and remembers the result for that camera
and picture style. Calibration has been tried on the R5 Mark II only.

For a more exact check, use the light sensor in the [editor](#11-check-rotation-lens-and-light), which reads the RAW data.

## 10. The editor

Press **Edit** under the last shot, or use **File > Open** (Ctrl + O). The editor opens RAW, JPEG, PNG, WebP, TIFF and
`.sht` files. **Your photo is never changed**: the edits are kept beside it in a small `.sht` file, and **Export**
writes a new picture.

While the editor is open, live view is off. Photos taken with the camera's button are still saved.
**File > Quit editor** (Ctrl + Q) goes back to the camera.

![The editor](assets/manual/editor.jpg)

| Where | What is there |
|---|---|
| Left | **Navigator**, **History**, **Metadata**, **Export** |
| Middle | The photo, and under it the film strip |
| Right | The tools, the **Histogram** and **Reset all** |
| Bottom | File name and whether it is saved, size, zoom, **Fit**, **Before / after** |

Each box opens and closes with a click on its title. Every time you open the editor, the boxes on the right are all
closed; those on the left stay as you left them.

### Looking at the photo

| To | Do this |
|---|---|
| Zoom | Mouse wheel, up to 200 % |
| Move around | Drag the photo, or the rectangle in the Navigator |
| See the whole photo | **Fit** |
| See it before and after | **Before / after** (key **B**), then drag the dividing line |

### History, undo and reset

**History** lists your changes. Click a step to go back to it; the later steps turn grey. A new change from there
removes them. Ctrl + Z undoes, Ctrl + Shift + Z redoes. **Reset all** returns the photo to how a new one starts.
The history is saved in the `.sht` file.

### Sliders

Drag the slider, or type a value and press Enter. **Double-click** the slider or its name to set it back.

## 11. Check: rotation, lens and light

The tools on the right are in the order one usually works: **Check**, **Geometry**, then **Tone**. It is only an order:
use any tool at any time, and leave out what you do not need.

### Rotate

**Rotate left** and **Rotate right** turn the photo by 90°.

### Lens correction

Corrects distortion, vignetting (dark corners) and colour fringes, for the lens named in the box. **Change…** picks
another profile. The two **amount** sliders make the correction weaker or stronger. A lens with no profile has one
slider, **Manual distortion**.

### Light sensor (RAW only)

The same five boxes as in the shooting window, read from the RAW data. Open **Light sensor** and press
**Show boxes**. Keep lens correction with **Vignetting** on, or the corners read darker than the light is.
**Box size** works as in the shooting window; each of the two sensors remembers its own.

Check the light **before cropping**, while the white margin or border is still in the picture. The boxes cannot
go onto the frame.

## 12. Geometry: perspective, crop, size, frame

Rulers along the top and the left of the picture are there with every tool. They measure the size set under Scale.

While **Perspective**, **Crop** or calibrating a colour card is open, the other tools wait. **OK** (Enter) keeps the
change, **Cancel** (Esc) throws it away.

### Perspective

Makes an artwork that was photographed slightly askew a true rectangle again.

![Perspective with its guides](assets/manual/perspective.jpg)

1. Open **Perspective**.
2. Press **Place guides**: four guides appear, 10 % from the edges. Drag them to where the edges of the artwork should
   be. Moving a guide does not change the picture. Drag a guide into a ruler to remove it.
3. Click near a corner of the artwork. The corner jumps to the circle where the guides cross, and a magnified frame
   opens.
4. Move the picture with the arrow keys until the corner sits exactly on the lines (one pixel; Shift: 10, Ctrl: 20),
   or click the spot in the frame that belongs there. **Enter** keeps the corner, **Esc** takes it back.
5. Do the same for the other corners, then press **OK**.

| Option | What it does |
|---|---|
| **Crop to guides** | Cuts the photo at the guides |
| **Reset perspective** | Forgets the corners |

Perspective always opens without guides; the correction made before stays.

If a corner is pushed outside the picture, turn the mouse wheel to step back, then click on it. **Parts without
picture** in the status line means some places are empty; an export fills them with the frame colour.

### Crop

![The crop tool](assets/manual/crop.jpg)

Drag a corner or side to resize, drag inside to move, drag outside to draw a new rectangle. **Ratio** offers Free,
Original, 1:1, 4:5, 3:2, 2:3, and 16:9. **Reset crop** takes the whole photo
again.

### Scale

Sets the size of the exported picture, in the unit chosen in Settings.

| Control | What it does |
|---|---|
| **Width**, **Height** | The size you want |
| Chain button | Keeps the proportions. Unlinked, the picture is stretched |
| **Resolution** | Pixels per inch or per centimetre |
| **Resample** | On: the pixels change. Off: only the printed size and resolution change |
| **Reset scale** | Back to the photo's own size |

### Frame

A border around the picture. Switch it **On**, set its **Width** and **Colour**.

**Inside the Scale size** decides how the border counts:

| | With a 20 mm frame and a size of 380 mm wide |
|---|---|
| Ticked | The whole is 380 mm wide and the picture shrinks to 340 mm. The rulers start at the frame's edge |
| Unticked | The picture is 380 mm wide and the frame is added around it: 420 mm in all |

It is ticked for new photos. Untick it for a picture that needs its full size, such as a canvas.

## 13. Colour and tone

### Colour card (RAW only)

A profile made from a photo of a colour card gives true colour to every photo taken in the same light. Shoot knows the
**ColorChecker 24** and the **SpyderCheckr 24**; only the ColorChecker has been tried with a real card.

1. Photograph the card under your lights, evenly lit and without glare.
2. Open that photo, open **Colour card**, choose the card type and press **Calibrate…**.
3. Click the centres of the four corner patches, going round the card. You can drag the points; Backspace removes the
   last one.
4. Read the report, press **Apply** and give the profile a name.
5. For every other photo from that session, pick the profile from the list.

| On the card | Meaning |
|---|---|
| One line across a patch | A visible colour difference |
| Two lines | A large difference |
| A filled patch | Too bright: take the card photo again with less exposure |

A profile works only for photos from the same camera. If shutter, aperture or ISO differ from the card photo, Shoot
corrects the exposure and tells you.

### White balance

| Control | What it does |
|---|---|
| **As shot** | The camera's white balance |
| **Picker** | Click something neutral grey or white, or drag a rectangle over it |
| **Temperature**, **Tint** | Set it by hand |

### Exposure and tone

**Exposure** (±3 EV), **Blacks**, **Contrast**, **Clarity**, **Structure**, and the exposure of **Red**, **Green** and
**Blue** separately.

### RGB levels

Sets which tone becomes black, which white, and where the middle grey lies.

![RGB levels](assets/manual/rgb-levels.jpg)

Under the handles is the histogram of the picture. Drag the **black**, **grey** and **white** handles. Moving black or
white takes grey along. A click alone moves nothing.

| Control | What it does |
|---|---|
| **On**, **Reset** | Switches the tool off and on; puts all points back |
| **RGB, linked channels** | One set of points for all three colours |
| **RGB, independent channels** | A set each for **R**, **G** and **B**; choose with the three buttons |
| **Black**, **Grey**, **White** (pick from the picture) | Press one, then click the picture or drag a rectangle over it. Right-click or Esc cancels |
| **Auto** | Black and white at the darkest and lightest values of the picture, grey in the middle |
| **Auto region** | The same, measured in a rectangle you drag |
| **Preserve colours** (linked only) | How the colours are kept while the tones change. **Luminance** is the usual choice; **None** changes each colour on its own |

On the graph, the wheel moves the nearest handle in small steps (Ctrl finer, Shift coarser), a double-click resets the
points shown, and you can drag its lower edge to make it taller.

### Colour equalizer

Changes the **hue**, **saturation** or **brightness** of one colour and leaves the others: red, orange, yellow, green,
cyan, blue, lavender and magenta.

![The colour equalizer](assets/manual/colour-equalizer.jpg)

Choose **Hue**, **Saturation** or **Brightness**, then drag a colour's point up or down. The wheel moves it in small
steps (Ctrl finer, Shift coarser, Alt changes tab), and a double-click resets the curve shown. **Sliders** (or middle
click, or Ctrl + click on the graph) shows one slider for each colour. The hue graph reaches 45° each way; the sliders
go further.

| Control | What it does |
|---|---|
| **On**, **Reset** | Switches the tool off and on; puts every setting back |
| **Presets…** | Ready-made looks to start from |
| **Adjust on picture** | Point at a colour on the photo and turn the wheel. Alt + wheel changes tab, hold **A** to zoom with the wheel, Esc ends |
| **Node placement** | Moves all eight colours round the colour wheel, up to 23° either way |
| **Pick node placement** | Click a colour on the photo and the nearest point moves onto it. While you point, a dashed line on the graph and a label show which point is nearest and how far off it is. Grey spots have no colour to place a point on |

Under **Options**:

| Option | What it does |
|---|---|
| **White level**, **Pick white level** | Brightness changes fade out above this level |
| **Hue curve** | Below 1, each colour keeps more to itself; above 1, a change reaches further into its neighbours |
| **Use guided filter** | Smooths the changes while keeping edges, so noise does not give blotches |
| **Hue analysis radius**, **Effect radius** | How far the filter looks, to read a colour and to apply the change |
| **Saturation threshold**, **Contrast** | How grey a colour may be before saturation and brightness leave it alone, and how sharp that limit is |
| **Show weighting** | Shows which parts saturation and brightness can change: blue hardly, red fully |
| **Show changes** | Shows what the chosen tab changes: red raised, blue lowered |

Both tools are modelled on darktable's tools of the same kind, written anew. The same numbers do not give the same
picture as in darktable, and there are no masks or blend modes.

### Histogram

You can drag the editor's histogram sideways.

| View | Drag | Changes |
|---|---|---|
| Brightness or RGB | The left fifth | Blacks |
| Brightness or RGB | The rest | Exposure |
| R G B | One of the three bands | That colour |

The wheel moves in small steps, a double click sets zero, Ctrl drags finely.

## 14. Saving and exporting

### Saving the edits

**File > Save** (Ctrl + S) writes the `.sht` file next to the photo. Open the photo or the `.sht` file later and your
edits are there. An edit file that uses **RGB levels** or the **Colour equalizer** cannot be read by an older copy of
Shoot. **Save As…** (Ctrl + Shift + S) makes a second version of the same photo under another name. Shoot
asks before it closes a photo with unsaved changes. If you moved the photo away from its `.sht`, Shoot asks where it
is.

### Exporting

Open **Export** on the left, choose, and press **Export** (Ctrl + E). Exporting also saves the edits.

| Choice | Options |
|---|---|
| **Format** | JPEG, PNG 8 bit, PNG 16 bit, TIFF 8 bit, TIFF 16 bit |
| **JPEG quality** | 1 to 100 |
| **Colour space** | sRGB (for screens and most uses) or Adobe RGB (1998) |
| **Instagram copies** | Extra copies in 9:16 and 1:1. The picture fits inside, never cropped. With TIFF they are JPEG |
| **Folder** | By default an `export` folder next to the photo; in a session folder, next to the photo itself |

If a file is already there, you can **Overwrite** it or **Keep both**. The date, camera, lens, exposure, artist and
copyright are copied into the exported picture. Your choices become the start for the next photo.

**TIFF** is the usual choice for printing and archiving: nothing is lost, and print labs and editing programs read it.
The files are not compressed, so they are large (about 300 MB in 16 bit from a 45 megapixel photo, half that in 8 bit).
Shoot also opens TIFF files, 8 or 16 bit.

## 15. Comparing two photos

The strip under the picture shows the photos in the same folder. A dot marks the ones with saved edits.

| To | Do this |
|---|---|
| Edit another photo | **Double-click** its thumbnail |
| Compare | **Click** its thumbnail |
| End the comparison | **✕** or Esc |

![Two photos side by side](assets/manual/compare.jpg)

Both appear with their own edits and their settings underneath; what differs is in bold. The tools change only the
left one. Both zoom and move together. If a detail is not in the same place on the two, zoom in and drag the **right**
photo until it matches: they then move together like that. Double-click the right photo to undo this.

## 16. Settings

Press the **gear** (Ctrl + ,), or in the editor **File > Settings…**.

![The settings window](assets/manual/settings.jpg)

### Shooting

| Setting | Meaning | At first |
|---|---|---|
| **Default Folder** | Where photos go without a session folder | `~/Pictures/Canon RAW` |
| **File name pattern** | `{date}`, `{time}`, `{year}`, `{month}`, `{day}`, `{counter}`. `{counter}` is required | `{date}_{time}_{counter}` |
| **Also save the camera's JPEG** | With the camera on RAW + JPEG, keep both | On |
| **Editor**, **Command** | The other editor: one of those found, **None**, or your own command | darktable |
| **Open every photo in the editor** | Hand each new photo to that editor | On |
| **Start live view when the camera connects** | From the next start | On |
| **Frame rate** | 30 or 15 frames per second | 30 |
| **Remind me to switch off the camera** | A desktop message when Shoot closes | On |
| **Camera HDMI** | Tick it when you use an HDMI monitor: SHOOT is off while live view is on | Off |
| **AF method** | How the camera focuses. Live and LiveSpotAF follow the AF point best | The camera's |
| **Set the camera clock** | Sets it from the computer, at once | |

Shoot does not install other editors. If you do not use one, choose **None** or untick **Open every photo**.

#### A monitor on the camera's HDMI port

If a monitor is connected to the camera through its HDMI port, tick **Camera HDMI**. Shoot cannot detect the monitor by
itself, so this is how you tell it.

With the monitor connected and the box not ticked, you can press SHOOT while live view is on. The camera then starts
shooting and does not stop: it gets stuck, because there is a conflict between the live view over USB and the picture on
the HDMI screen.

With the box ticked, SHOOT is greyed out while live view is on. To take a photo, switch live view off and then shoot. You
can still watch live view on the large screen while you prepare the shot; only the shooting waits until it is off.

### Editor

| Setting | Meaning | At first |
|---|---|---|
| **Length**, **Resolution** | Units | mm, pixels per inch |
| **Default resolution** | Used for sizes | 300 ppi |
| **Lens correction on**, **Frame on**, **Frame width** | How a new RAW photo starts | On, on, 20 mm white |
| **Format**, **JPEG quality**, **Colour space**, **Folder** | Export choices | JPEG, 95, sRGB, `export` |
| **Instagram copies**, sizes, **Background** | The extra copies | Off, 1080 × 1920 and 1080 × 1080 |

## 17. When something goes wrong

![The panel shown when there is no camera](assets/manual/camera-not-found.jpg)

| What you see | What to do |
|---|---|
| **Camera not found** | Switch the camera on, check the cable, press **Retry**. The cable must carry data |
| **The camera is in use by another program** | Close the file manager, darktable's import or EOS Utility, then **Retry** |
| The camera disconnected while idle | Its auto power-off timer ran out. Half-press the shutter button; it normally reconnects by itself. Or set a longer timer |
| The camera dropped off USB and does not come back | Switch it off and on |
| **Live view paused** | Close the menu on the camera's screen; the picture goes on by itself |
| The focus buttons do nothing | Turn **Continuous AF** or **Preview AF** off |
| "No photo taken: autofocus failed" | Put the AF point on a detail with contrast, or press **M** and shoot in MF |
| A change made on the camera does not show in Shoot | Exposure compensation (and possibly Kelvin) set on the camera may not show |
| The sliders in the editor are slow | See [slow sliders](INSTALL.md#slow-sliders-in-the-editor) |
| "Shoot is already running" | Only one copy can use the camera: go to the open window |

The log is in `~/.local/share/shoot` and the settings in `~/.config/shoot`. To report a problem, use **Issues** on
Shoot's GitHub page and say which camera, lens and Linux you have. Check what you attach: the log contains folder
paths and camera details.

## 18. All keys and mouse actions

### Shooting window

| Key or action | Result |
|---|---|
| Ctrl + Space | Shoot |
| F | Autofocus once |
| M | Switch between AM and MF |
| Left / Right | Focus near / far, small step |
| Ctrl + Left / Right | Medium step |
| Ctrl + Shift + Left / Right | Large step |
| Esc | Remove the focus box |
| Ctrl + , | Settings |
| Ctrl + O | Open a photo in the editor |
| Click on the picture | Move the AF point |
| Mouse wheel | Zoom |
| Drag | Move around when zoomed |
| Ctrl + drag | Draw a focus box |
| Double-click light sensor box 5 | Switch it off or on |

### Editor

| Key or action | Result |
|---|---|
| Ctrl + O | Open |
| Ctrl + S | Save the edits |
| Ctrl + Shift + S | Save under another name |
| Ctrl + E | Export |
| Ctrl + Z / Ctrl + Shift + Z | Undo / redo |
| B | Before / after |
| Wheel on the RGB levels or colour equalizer graph | Small steps; Ctrl finer, Shift coarser |
| Alt + wheel (colour equalizer) | Next or previous tab |
| Hold A (**Adjust on picture**) | The wheel zooms |
| Esc (a picker, **Adjust on picture**) | End it |
| Enter / Esc | Keep / cancel the open tool |
| Arrow keys (perspective) | Move by 1 pixel; Shift: 10, Ctrl: 20 |
| Backspace (colour card) | Remove the last point |
| Esc | Close the comparison |
| Ctrl + Q | Back to the camera |
| Mouse wheel | Zoom; over the film strip, move along it |
