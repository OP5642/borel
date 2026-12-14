# Borel

A free and open source photo editor for Linux, laid out for people who are used
to a traditional docked-palette workflow.

Borel is built around photographic editing rather than illustration: the Adjust
menu, layers with masks, selections, retouching and batch processing are the
focus. Raw development is deliberately out of scope for now — open your raw
files in a dedicated converter and bring the result here.

## What is in it

**Image engine**
- 32-bit floating point RGBA throughout, so a long chain of adjustments does not
  band or posterise.
- ICC colour management: files are converted into a working space on open,
  tagged on save, and the canvas applies a monitor profile when you set one.
- Resampling, blurring and exposure happen in linear light, which is the only
  place that maths is physically correct.
- A layered native format (`.borel`) that round-trips layers, masks, adjustment
  layers and selections losslessly.

**Adjust menu** — Brightness/Contrast, Levels, Curves, Gamma, Highlight/Midtone/
Shadow, Histogram Stretch and Equalize, Fill Light/Clarity, Local Tone Mapping,
Fill Flash, Backlighting, White Balance, Automatic Colour Balance, Colour
Balance, Red/Green/Blue, Channel Mixer, Hue/Saturation/Lightness, Vibrancy,
Black and White Film, Fade Correction, Negative, Posterize, Threshold, Smart
Photo Fix, the sharpening family, the softness family including Soft Focus,
Depth of Field, the noise family including Digital Noise Removal and JPEG
Artifact Removal, and lens corrections for barrel, pincushion, fisheye,
chromatic aberration and vignetting.

**Layers** — raster, vector, adjustment and group layers, sixteen blend modes,
per-layer masks, opacity, drag to reorder, merge down and flatten.

**Text and vector shapes** — text you type straight onto the canvas and can come
back and re-edit, with a font list, size, bold/italic/underline, alignment, line
and letter spacing, and a separate fill and outline. Rectangles, rounded
rectangles, ellipses, triangles, polygons, stars, arrows, lines and polylines,
each with fill, stroke width, dash pattern, joins and caps. Objects stay
editable: the Pick tool moves, resizes and rotates them, the Objects menu
reorders and aligns them, and Convert to Raster Layer turns them into pixels
when you want to paint on them.

**Tools** — pan, zoom, dropper, move, rectangle/ellipse/freehand/smart-edge
selection, magic wand, crop with composition guides, straighten, perspective
correction, paint brush, airbrush, eraser, flood fill, clone, scratch remover,
lighten/darken, soften/sharpen, makeover, red-eye removal, text, shape, line,
pick, warp brush and mesh warp.

**Distortion** — a warp brush that pushes, expands, contracts, twirls and
roughens the picture under the cursor, with an Iron out mode that eases an area
back towards how it started however many strokes ago it was moved. A mesh warp
lays a grid of handles over the image and reshapes it smoothly as you drag them,
previewing as you go and resampling once at full quality when you apply. Both
work through a displacement field and sample the original pixels once, so a long
session does not soften the image the way repeated resampling would.

**Elsewhere** — before/after preview dialogs with presets, a histogram with
clipping warnings, an overview palette, full undo history, and Batch Process for
applying a saved recipe to a folder of images.

## Running it

From a checkout:

```sh
./borel
```

The first run creates a virtualenv inside the checkout and installs the
dependencies into it; nothing touches your system Python. After that it starts
straight away.

To add Borel to your application menu and register the `.borel` file type:

```sh
./packaging/install-desktop.sh
```

### Installing as a package

```sh
pipx install .
```

This works on any distribution with Python 3.11 or newer — it is tested on Arch
and on Linux Mint 22. A Flatpak manifest is planned so that Borel can be
installed from a software centre.

## Keyboard

| | |
|---|---|
| Space (hold) | Pan, with any tool active |
| Mouse wheel | Zoom |
| `Ctrl` `+` / `-` | Zoom in / out |
| `Ctrl+Shift+A` | Fit to window |
| `Ctrl+Z` / `Ctrl+Y` | Undo / redo |
| `Ctrl+A` / `Ctrl+D` | Select all / none |
| `Enter` / `Esc` | Apply / cancel the active tool |
| `T` / `G` / `K` | Text / shape / pick tool |
| `W` | Warp brush / mesh warp |
| `Ctrl+Alt+V` | New vector layer |
| `Ctrl+Shift+Up` / `Down` | Bring an object to the front / send it to the back |
| Arrow keys | Nudge the selected object, ten pixels with `Shift` |

## Project layout

```
src/borel/core/      image buffers, layers, compositing, selections, undo
src/borel/ops/       adjustments, filters, geometry, colour maths, the brush engine
src/borel/color/     ICC profile handling and display transforms
src/borel/fileio/    opening and saving, including the layered .borel format
src/borel/ui/        the workspace: canvas, palettes, dialogs, tools, theme
src/borel/scripting/ batch recipes
```

Adjustments declare their own parameters, and the menus, dialogs, adjustment
layer properties and batch steps are all generated from those declarations.
Adding an adjustment means registering one function.

## Licence

GPL-3.0-or-later. All icons and artwork are original to this project.
