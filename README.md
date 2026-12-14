# Borel

A photo editor for Linux, free and open source, laid out the way Corel
PaintShop Pro is.

Borel is for working on photographs: correcting exposure and colour, retouching
blemishes, straightening horizons, building up an image in layers, adding text
and shapes, and running the same recipe over a folder of files. It is not a raw
converter and it is not a general illustration program — it is the part of
PaintShop Pro that photographers actually live in, rebuilt natively for Linux.

![The Borel workspace](docs/workspace.png)

Everything works in 32-bit floating point with ICC colour management, so a long
chain of adjustments does not band or posterise, and the colours you see are the
colours in the file.

---

## Contents

- [Running it](#running-it)
- [A quick tour](#a-quick-tour)
- [Editing a photograph](#editing-a-photograph)
- [Layers](#layers)
- [Selections](#selections)
- [Retouching](#retouching)
- [Text and shapes](#text-and-shapes)
- [Reshaping the picture](#reshaping-the-picture)
- [Doing a whole folder at once](#doing-a-whole-folder-at-once)
- [Saving and file formats](#saving-and-file-formats)
- [Colour management](#colour-management)
- [Keyboard](#keyboard)
- [Where Borel keeps things](#where-borel-keeps-things)
- [For developers](#for-developers)
- [Licence](#licence)

---

## Running it

### As a Flatpak

This is the way to install Borel if you simply want to use it. A Flatpak
carries Python, Qt and everything else inside it, so it runs the same on Mint,
Ubuntu, Fedora, Debian or Arch and needs nothing set up beforehand.

Borel is not on Flathub yet, so for now you build the package from a clone of
this repository. It takes a few minutes, and the build tools it downloads the
first time need about 3 GB:

```bash
flatpak install flathub org.flatpak.Builder
flatpak run org.flatpak.Builder --force-clean --user --install \
    build-dir packaging/flatpak/org.borel.Borel.yml
```

Then start it with `flatpak run org.borel.Borel`, or from your application
menu, where it now appears like any other program — and in the "Open With"
list for pictures, as the default for `.borel` files. Once Borel is published,
all of the above becomes `flatpak install flathub org.borel.Borel`, and on
Mint it will show up in the Software Manager, which installs and updates it
without the terminal.

The installed package is about 500 MB, most of which is Qt and the numerical
libraries.

The Flatpak is sandboxed. It is given access to your files, because a photo
editor has to be, but it is given **no network access at all** — Borel has no
use for it, and the sandbox is where that promise is enforced rather than
merely made.

Your settings live in `~/.var/app/org.borel.Borel/config/borel/` rather than
`~/.config/borel/` when Borel runs this way.

### From the source tree

Useful if you want to change Borel, or to run it alongside a Flatpak copy.
Borel needs **Python 3.11 or newer**; everything else it installs for itself.

```bash
git clone https://github.com/OP5642/borel.git
cd borel
./borel
```

The first run builds a private virtual environment inside the folder and
downloads what it needs, which takes a minute or two. After that `./borel`
starts immediately. Nothing is installed system-wide and nothing outside the
folder is touched.

To get a menu entry and a desktop icon, and to have Borel offered when you
open an image from your file manager:

```bash
packaging/install-desktop.sh
```

This has been developed on Arch and is tested to run the same way on Linux
Mint 22. On a distribution that ships an older Python, install a newer one
first; on Mint, `python3 --version` should already report 3.12.

### As an ordinary Python package

```bash
pip install .
borel
```

---

## A quick tour

The window follows PaintShop Pro's arrangement, so if you know that program you
already know where things are.

- **The menu bar** — File, Edit, View, Image, Adjust, Layers, Objects,
  Selections, Window, Help.
- **The Tool Options bar**, across the top, changes to match whichever tool is
  selected. Every setting for the current tool lives there.
- **The tool palette**, down the left edge. A tool with a small marker in its
  corner holds related tools: press and hold, or right-click, to see them.
- **The Learning Centre**, beside the tools, explains the selected tool in
  plain words. It is the fastest way to find out what something does.
- **The palettes** down the right edge: **Materials** (the foreground and
  background colours), **Overview** (where you are in a zoomed image),
  **Histogram** with clipping warnings, **History** of everything you have
  done, and **Layers**.
- **The status bar** describes whatever is under the cursor, and shows the
  image size, megapixels, layer count and zoom.

Palettes can be shown or hidden under **View ▸ Palettes**, and dragged into a
different arrangement. **View ▸ Theme** offers Dark, Darker and Light.

Hold **Space** to pan with any tool active, and use the mouse wheel to zoom.

---

## Editing a photograph

Open a file with **Ctrl+O**. Everything in the **Adjust** menu opens a dialog
with before-and-after panes side by side, which pan and zoom together so you can
judge a change properly. Dialogs remember what you used last time, and any
settings worth keeping can be saved as a named preset.

If you are not sure what you need, start with one of these:

- **Adjust ▸ Smart Photo Fix** looks at the picture and proposes a correction
  for exposure, contrast, colour cast and saturation in one dialog. Press
  **Auto** and adjust from there.
- **Adjust ▸ Effect Browser** renders *every* effect onto a thumbnail of your
  own photo and lays them out to compare. Pick by eye rather than by name, then
  **Modify** to fine-tune the one you chose.

![The Effect Browser](docs/effect-browser.png)

The adjustments, by what they are for:

| To fix | Use |
|---|---|
| Exposure, contrast, flat or muddy tone | Brightness/Contrast, Levels, Curves, Gamma Correction, Highlight/Midtone/Shadow, Histogram Stretch, Histogram Equalize |
| Shadows blocked up, or a subject against a bright sky | Fill Light/Clarity, Fill Flash, Backlighting, Local Tone Mapping |
| A colour cast, or the wrong light | White Balance, Automatic Color Balance, Color Balance, Red/Green/Blue, Channel Mixer |
| Colours too weak or too strong | Hue/Saturation/Lightness, Vibrancy, Fade Correction |
| Going monochrome | Black and White Film, Channel Mixer |
| Softness | Sharpen, Sharpen More, Unsharp Mask, High Pass Sharpen |
| Grain and speckle | Digital Noise Removal, One Step Noise Removal, Despeckle, Median Filter, Salt and Pepper Filter, Edge Preserving Smooth, Texture Preserving Smooth, JPEG Artifact Removal |
| Deliberate softness | Soft Focus, Soften, Depth of Field |
| Lens faults | Barrel Distortion Correction, Pincushion Distortion Correction, Fisheye Distortion Correction, Chromatic Aberration Removal, Vignetting Correction |
| Effects | Negative Image, Posterize, Threshold, Add Noise |

**Image ▸ Resize** and **Canvas Size** change the picture's dimensions;
**Rotate**, **Free Rotate**, **Mirror** and **Flip** are in the same menu.

For a crooked horizon, use the **Straighten** tool: drag the bar along something
that should be level and press **Enter**. For converging verticals, use
**Perspective Correction**: drag the four corners onto something that should be
rectangular and press **Enter**. **Crop** (**R**) offers composition guides
including thirds and a golden ratio.

Everything can be undone with **Ctrl+Z**, as far back as you like, and the
History palette lets you see what you did.

---

## Layers

The Layers palette holds four kinds of layer:

- **Raster layers** hold pixels, and are what brushes and adjustments work on.
- **Adjustment layers** apply a correction to everything beneath them without
  altering a single pixel. Change your mind later and nothing is lost. Add one
  from **Layers ▸ New Adjustment Layer**, and double-click it to edit.
- **Vector layers** hold text and shapes that stay editable.
- **Groups** keep related layers together.

Each layer has an opacity, one of sixteen blend modes, and can carry a **mask**:
a greyscale image saying where the layer shows through. Paint on a mask in black
to hide and white to reveal — it is the gentlest way to apply a change to part
of a picture. **Layers ▸ Mask ▸ From Selection** turns a selection into a mask.

Drag layers to reorder them, and use **Merge Down** or **Flatten** when you are
finished with them.

---

## Selections

Select with the rectangle, ellipse, freehand or smart-edge tools (**S**, **A**),
or with the **Magic Wand** (**W**) for areas of similar colour. Hold **Shift**
to add to a selection and **Alt** to subtract.

Once something is selected, every adjustment, brush and filter applies only
inside it. The **Selections** menu can feather the edge, expand or contract it,
invert it, or promote it to a layer of its own.

---

## Retouching

- **Clone Brush** (**C**) — **Shift**-click to set the source, then paint to
  copy from it. For removing an object by borrowing nearby texture.
- **Scratch Remover** (**X**) — drag a box along a scratch or wire and it fills
  from both sides.
- **Makeover** — blemish removal, and skin smoothing that keeps the edges sharp.
- **Red Eye Removal** — click an eye.
- **Lighten/Darken** (**L**) — dodge and burn by brushing.
- **Soften / Sharpen** (**O**) — brush either one exactly where it is needed.

---

## Text and shapes

Choose the **Text** tool (**T**), click on the picture, and type. The text stays
editable: come back to it any time with the Text tool, or double-click it with
the **Pick** tool. Font, size, bold, italic, underline, alignment, line spacing
and letter spacing all apply while you type. The foreground colour fills the
letters and the background colour outlines them, and you can have either or
both — an outline on its own gives you hollow letters.

The **Shape** tool (**G**) draws rectangles, rounded rectangles, ellipses,
triangles, polygons, stars and arrows. **Shift** keeps a shape regular, **Alt**
draws it from the centre, and the number of points and the depth of a star are
adjustable. The **Line** tool draws straight lines, or polylines if you click a
run of corners.

The **Pick** tool (**K**) moves, resizes and rotates any of them. Arrow keys
nudge by a pixel, **Shift** with an arrow by ten, and **Delete** removes. The
**Objects** menu reorders, aligns, duplicates and deletes.

Shapes stay crisp at any zoom. When you want to paint on them, **Layers ▸
Convert to Raster Layer** turns them into pixels.

---

## Reshaping the picture

Both distortion tools live under **V**.

The **Warp Brush** pushes the picture around as if it were still wet. **Push**
drags whatever is under the brush along with it, **Expand** and **Contract**
swell or pinch an area, the two **Twirl** modes spin it, and **Noise** roughens
it. **Iron out** is the way back: brush over anywhere you went too far and it
eases towards how it started, however many strokes ago you moved it. Several
gentle passes give more control than one hard one.

The **Mesh Warp** lays a grid of handles over the picture and reshapes it
smoothly as you drag them. **Shift** holds a handle to one axis, and Columns and
Rows set how fine the control is. A handle stops before it is dragged past its
neighbours, because the picture would fold over itself — to move further, drag
the handles around it too, or add more of them. You are looking at a quick
preview while you drag; press **Enter** for the full-quality version, or
**Esc** to drop it.

Neither tool resamples the picture over and over, so a long session of warping
does not soften it.

---

## Doing a whole folder at once

**File ▸ Batch Process** applies a recipe to any number of files. Build the
recipe from the same adjustments the menus offer, with the same settings; choose
where the results go, what to call them, and what format and quality to save
them in. Borel reports what it did and names anything it could not open.

---

## Saving and file formats

**Ctrl+S** saves, **Ctrl+Shift+S** saves under a new name.

| Format | Read | Write | Notes |
|---|---|---|---|
| `.borel` | yes | yes | Borel's own format: every layer, mask, adjustment layer and selection, losslessly |
| PNG | yes | yes | 8 or 16 bit, ICC profile embedded |
| TIFF | yes | yes | 8 or 16 bit, ICC profile embedded |
| JPEG | yes | yes | quality and progressive encoding are yours to set |
| WebP | yes | yes | lossless at quality 100 |
| BMP | yes | yes | |

Keep work in progress as `.borel` — it is the only format that keeps your
layers. Export a copy as JPEG, PNG or TIFF when you are finished. Saving is
atomic: a file is written beside the target and renamed into place, so an
interrupted save cannot destroy the previous version.

16-bit PNG and TIFF are genuinely 16-bit, on the way in as well as out.

---

## Colour management

Borel reads the ICC profile embedded in a file, converts the image into a
working space, and tags what it writes. Under **Edit ▸ Preferences** you can
choose the working space, point Borel at your monitor's profile so the canvas is
displayed correctly, and turn on soft proofing to see how a picture will look in
another space.

If only sRGB is offered as a working space, no other profiles are installed on
your system. On Arch, `pacman -S icc-profiles` adds the usual ones; on Mint,
`apt install icc-profiles`.

---

## Keyboard

| | |
|---|---|
| `Space` (hold) | Pan, with any tool active |
| Mouse wheel | Zoom |
| `Ctrl` `+` / `-` | Zoom in / out |
| `Ctrl+Shift+A` | Fit to window |
| `Ctrl+Z` / `Ctrl+Y` | Undo / redo |
| `Ctrl+O` / `Ctrl+S` | Open / save |
| `Ctrl+A` / `Ctrl+D` | Select all / none |
| `Enter` / `Esc` | Apply / cancel the active tool |
| `Shift+E` | Effect Browser |

Tools:

| | | | |
|---|---|---|---|
| `H` Pan | `Z` Zoom | `D` Dropper | `M` Move |
| `S` Rectangle and ellipse selection | `A` Freehand selection | `W` Magic wand | `R` Crop |
| `P` Paint brush and airbrush | `E` Eraser | `F` Flood fill | `C` Clone brush |
| `X` Scratch remover | `L` Lighten/darken | `O` Soften/sharpen | `T` Text |
| `G` Shape and line | `K` Pick | `V` Warp brush and mesh warp | |

Where two tools share a key, pressing it again moves to the next one.

With an object selected:

| | |
|---|---|
| Arrow keys | Nudge by one pixel, ten with `Shift` |
| `Ctrl+Shift+Up` / `Down` | Bring to front / send to back |
| `Ctrl+Alt+V` | New vector layer |

---

## Where Borel keeps things

Borel follows the usual Linux conventions and keeps nothing anywhere else:

- `~/.config/borel/` — preferences and saved presets
- `~/.local/share/borel/` — application data
- `~/.cache/borel/` — thumbnails and other things safe to delete

Installed as a Flatpak, those three sit under `~/.var/app/org.borel.Borel/`
instead, as `config/borel/`, `data/borel/` and `cache/borel/`.

---

## For developers

```
src/borel/core/      image buffers, layers, compositing, selections, vectors, undo
src/borel/ops/       adjustments, filters, geometry, colour maths, brushes, warping
src/borel/color/     ICC profile handling and display transforms
src/borel/fileio/    opening and saving, including the layered .borel format
src/borel/ui/        the workspace: canvas, palettes, dialogs, tools, theme
src/borel/scripting/ batch recipes
packaging/           desktop entry, MIME type, and the Flatpak manifest
tests/               the test suite
```

Run the tests with:

```bash
.venv/bin/python -m pytest tests/ -q
```

Two ideas shape the code.

**Adjustments declare themselves.** Each one registers a function along with the
parameters it takes, and the menu entry, the dialog, the adjustment-layer
properties, the batch step and the Effect Browser tile are all generated from
that one declaration. Adding an adjustment means registering one function; there
is no second place to update.

**Images are float32 RGBA with straight alpha**, stored gamma-encoded in the
working space, which is what makes Curves, Levels and the histogram behave the
way a photographer expects. Operations that are only correct in linear light —
resizing, blurring, exposure — convert explicitly and convert back. The contract
is written down in `src/borel/core/pixels.py`, and it is the first thing to read.

**Packaging.** `packaging/flatpak/org.borel.Borel.yml` is the whole Flatpak
build. A Flatpak build has no network access, so every dependency is listed in
`python-deps.yml` as an exact wheel with a checksum; `pin-wheels.py` beside it
regenerates that list from PyPI when a dependency should move. `tests/
test_packaging.py` checks that the packaging files and the program still agree
with each other — the application id, the version shown in software centres,
the window class, and that nothing in `pyproject.toml` is missing from the
Flatpak.

All icons and artwork are original to this project.

---

## Licence

GNU General Public License v3.0 or later. See `LICENSE`.
