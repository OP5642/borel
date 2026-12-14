"""Opening and saving images, and Borel's own layered format."""
from __future__ import annotations

import binascii
import io
import json
import zlib
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from ..core import pixels as px
from ..core.blend import BlendMode
from ..core.document import Document
from ..core.layer import (AdjustmentLayer, GroupLayer, Layer, LayerMask,
                          RasterLayer, VectorLayer)

Image.MAX_IMAGE_PIXELS = None       # photographers open big panoramas

NATIVE_EXT = ".borel"
NATIVE_VERSION = 1

READ_EXTENSIONS = (
    ".borel", ".jpg", ".jpeg", ".jpe", ".png", ".tif", ".tiff", ".webp", ".bmp",
    ".gif", ".ppm", ".pgm", ".tga", ".ico", ".jp2", ".avif", ".heic", ".heif",
)

WRITE_FORMATS = {
    ".borel": "Borel Image (layered)",
    ".png": "Portable Network Graphics",
    ".jpg": "JPEG",
    ".tif": "TIFF",
    ".webp": "WebP",
    ".bmp": "Windows Bitmap",
}


@dataclass
class LoadedImage:
    pixels: np.ndarray
    profile: bytes | None
    exif: dict
    dpi: float
    frames: int = 1


def _exif_dict(img: Image.Image) -> dict:
    out: dict = {}
    try:
        exif = img.getexif()
        if not exif:
            return out
        from PIL.ExifTags import TAGS

        for tag, value in exif.items():
            name = TAGS.get(tag, str(tag))
            if isinstance(value, bytes):
                continue
            out[name] = value
    except Exception:
        pass
    return out


def load_image(path: str | Path) -> LoadedImage:
    """Read any supported file into float32 RGBA, honouring EXIF rotation.

    Pillow quietly reduces 16-bit colour to 8-bit when reading, so deep PNG and
    TIFF files get their pixels from OpenCV instead while their metadata still
    comes from Pillow.
    """
    path = Path(path)
    with Image.open(path) as img:
        frames = getattr(img, "n_frames", 1)
        profile = img.info.get("icc_profile")
        exif = _exif_dict(img)
        dpi_info = img.info.get("dpi")
        dpi = float(dpi_info[0]) if isinstance(dpi_info, tuple) and dpi_info[0] else 72.0
        orientation = int(exif.get("Orientation", 1) or 1)

        deep = _read_deep(path)
        if deep is not None:
            buf = _apply_orientation(deep, orientation)
        else:
            img = ImageOps.exif_transpose(img)
            mode = img.mode
            if mode in ("I;16", "I;16B", "I;16L", "I"):
                buf = px.from_u16(np.asarray(img).astype(np.uint16))
            elif mode == "F":
                buf = px._ensure_alpha(np.asarray(img, dtype=np.float32))
            else:
                if mode not in ("RGB", "RGBA", "L", "LA"):
                    img = img.convert("RGBA")
                buf = px.from_u8(np.asarray(img))
    return LoadedImage(pixels=buf, profile=profile, exif=exif, dpi=dpi, frames=frames)


def _read_deep(path: Path) -> np.ndarray | None:
    """Pixels of a 16-bit PNG or TIFF as float32 RGBA, or None if not one."""
    if path.suffix.lower() not in (".png", ".tif", ".tiff"):
        return None
    try:
        import cv2

        arr = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if arr is None or arr.dtype != np.uint16:
            return None
        if arr.ndim == 2:
            return px.from_u16(arr)
        if arr.shape[2] == 4:
            arr = arr[..., [2, 1, 0, 3]]
        elif arr.shape[2] == 3:
            arr = arr[..., ::-1]
        return px.from_u16(np.ascontiguousarray(arr))
    except Exception:
        return None


#: EXIF orientation values, as (rot90 turns clockwise, mirror horizontally).
_ORIENTATION = {1: (0, False), 2: (0, True), 3: (2, False), 4: (2, True),
                5: (1, True), 6: (1, False), 7: (3, True), 8: (3, False)}


def _apply_orientation(buf: np.ndarray, orientation: int) -> np.ndarray:
    turns, mirror = _ORIENTATION.get(orientation, (0, False))
    if mirror:
        buf = buf[:, ::-1]
    if turns:
        buf = np.rot90(buf, k=(-turns) % 4)
    return np.ascontiguousarray(buf, dtype=np.float32)


def open_document(path: str | Path) -> Document:
    path = Path(path)
    if path.suffix.lower() == NATIVE_EXT:
        return load_native(path)
    loaded = load_image(path)
    doc = Document.from_image(loaded.pixels, name="Background")
    doc.path = path
    doc.profile = loaded.profile
    doc.dpi = loaded.dpi
    doc.exif = loaded.exif          # type: ignore[attr-defined]
    doc.dirty = False
    return doc


# ------------------------------------------------------------ saving

def save_image(path: str | Path, buf: np.ndarray, *, quality: int = 92,
               profile: bytes | None = None, dpi: float = 72.0,
               bit_depth: int = 8, progressive: bool = True,
               compression: str = "zip") -> None:
    """Write a flattened buffer to a standard format.

    Pillow cannot write 16-bit colour, so deep files take a different route:
    TIFF through tifffile and PNG through OpenCV, with the ICC profile
    attached afterwards in both cases.
    """
    path = Path(path)
    ext = path.suffix.lower()
    has_alpha = bool((buf[..., 3] < 0.999).any())
    path.parent.mkdir(parents=True, exist_ok=True)

    if bit_depth == 16 and ext in (".png", ".tif", ".tiff"):
        _save_16bit(path, buf, has_alpha, profile, dpi, compression)
        return

    if ext in (".jpg", ".jpeg", ".jpe", ".bmp"):
        rgb = buf[..., :3] * buf[..., 3:4] + (1.0 - buf[..., 3:4])   # flatten on white
        img = Image.fromarray(px.to_u8(rgb), mode="RGB")
    else:
        arr = px.to_u8(buf if has_alpha else buf[..., :3])
        img = Image.fromarray(arr, mode="RGBA" if has_alpha else "RGB")

    params: dict = {}
    if profile:
        params["icc_profile"] = profile
    if dpi:
        params["dpi"] = (float(dpi), float(dpi))

    if ext in (".jpg", ".jpeg", ".jpe"):
        params.update(quality=int(quality), optimize=True,
                      progressive=bool(progressive), subsampling=0 if quality >= 90 else 2)
    elif ext == ".png":
        params.update(optimize=True, compress_level=6)
    elif ext in (".tif", ".tiff"):
        params.update(compression={"none": None, "zip": "tiff_deflate",
                                   "lzw": "tiff_lzw"}.get(compression, "tiff_deflate"))
    elif ext == ".webp":
        params.update(quality=int(quality), method=4, lossless=quality >= 100)

    img.save(path, **params)


def _save_16bit(path: Path, buf: np.ndarray, has_alpha: bool,
                profile: bytes | None, dpi: float, compression: str) -> None:
    arr = px.to_u16(buf if has_alpha else buf[..., :3])
    if path.suffix.lower() in (".tif", ".tiff"):
        import tifffile

        extratags = []
        if profile:
            extratags.append((34675, "B", len(profile), profile, True))
        tifffile.imwrite(
            str(path), arr,
            photometric="rgb",
            extrasamples=("unassalpha",) if has_alpha else None,
            resolution=(float(dpi), float(dpi)),
            resolutionunit="inch",
            compression={"none": None, "zip": "adobe_deflate",
                         "lzw": "lzw"}.get(compression, "adobe_deflate"),
            extratags=extratags,
        )
        return

    import cv2

    order = [2, 1, 0, 3] if has_alpha else [2, 1, 0]
    if not cv2.imwrite(str(path), np.ascontiguousarray(arr[..., order]),
                       [cv2.IMWRITE_PNG_COMPRESSION, 6]):
        raise OSError(f"could not write {path}")
    if profile:
        _embed_png_profile(path, profile)


def _embed_png_profile(path: Path, profile: bytes) -> None:
    """Insert an iCCP chunk after IHDR, so a 16-bit PNG carries its profile."""
    data = path.read_bytes()
    signature = b"\x89PNG\r\n\x1a\n"
    if not data.startswith(signature):
        return
    # IHDR is always the first chunk: 8 byte signature, 4 length, 4 type,
    # 13 bytes of data, 4 CRC.
    insert_at = len(signature) + 4 + 4 + 13 + 4
    payload = b"ICC Profile\x00\x00" + zlib.compress(profile, 9)
    chunk_type = b"iCCP"
    crc = binascii.crc32(chunk_type + payload) & 0xFFFFFFFF
    chunk = (len(payload).to_bytes(4, "big") + chunk_type + payload
             + crc.to_bytes(4, "big"))
    path.write_bytes(data[:insert_at] + chunk + data[insert_at:])


def save_document(doc: Document, path: str | Path, **kwargs) -> None:
    path = Path(path)
    if path.suffix.lower() == NATIVE_EXT:
        save_native(doc, path)
    else:
        save_image(path, doc.composite(), profile=doc.profile, dpi=doc.dpi, **kwargs)
    doc.path = path
    doc.dirty = False


# ------------------------------------------- native layered format

def _layer_to_json(layer: Layer, store, prefix: str) -> dict:
    entry = {
        "kind": layer.kind,
        "name": layer.name,
        "opacity": float(layer.opacity),
        "blend_mode": str(layer.blend_mode.value if isinstance(layer.blend_mode, BlendMode)
                          else layer.blend_mode),
        "visible": bool(layer.visible),
        "locked": bool(layer.locked),
    }
    if layer.mask is not None:
        store(f"{prefix}/mask.npy", layer.mask.data)
        entry["mask"] = {"enabled": layer.mask.enabled, "linked": layer.mask.linked}
    if isinstance(layer, RasterLayer):
        store(f"{prefix}/pixels.npy", layer.pixels)
    elif isinstance(layer, AdjustmentLayer):
        entry["op"] = layer.op
        entry["params"] = _jsonable(layer.params)
    elif isinstance(layer, VectorLayer):
        from ..core.vector import object_to_dict

        entry["objects"] = [object_to_dict(o) for o in layer.objects]
    elif isinstance(layer, GroupLayer):
        entry["expanded"] = layer.expanded
        entry["children"] = [
            _layer_to_json(c, store, f"{prefix}/c{i}") for i, c in enumerate(layer.children)
        ]
    return entry


def _jsonable(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def save_native(doc: Document, path: str | Path) -> None:
    """Write the full layer stack, losslessly, as a zip of float arrays."""
    path = Path(path)
    arrays: dict[str, np.ndarray] = {}

    def store(name, arr):
        arrays[name] = arr

    manifest = {
        "version": NATIVE_VERSION,
        "width": doc.width,
        "height": doc.height,
        "dpi": doc.dpi,
        "profile_name": doc.profile_name,
        "active_index": doc.active_index,
        "layers": [_layer_to_json(l, store, f"layers/{i}") for i, l in enumerate(doc.layers)],
    }
    if doc.selection.active:
        store("selection.npy", doc.selection.mask)
        manifest["selection"] = True

    tmp = path.with_suffix(path.suffix + ".part")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=4) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=1))
        if doc.profile:
            z.writestr("profile.icc", doc.profile)
        for name, arr in arrays.items():
            bio = io.BytesIO()
            np.save(bio, np.ascontiguousarray(arr), allow_pickle=False)
            z.writestr(name, bio.getvalue())
        # A flattened preview, so other tools and file managers can show it.
        bio = io.BytesIO()
        Image.fromarray(px.to_u8(doc.flattened_rgb()), mode="RGB").save(
            bio, format="PNG", optimize=True)
        z.writestr("preview.png", bio.getvalue())
    tmp.replace(path)


def _layer_from_json(entry: dict, fetch, prefix: str) -> Layer:
    kind = entry.get("kind", "raster")
    common = dict(
        name=entry.get("name", "Layer"),
        opacity=float(entry.get("opacity", 1.0)),
        blend_mode=BlendMode(entry.get("blend_mode", "Normal")),
        visible=bool(entry.get("visible", True)),
        locked=bool(entry.get("locked", False)),
    )
    if kind == "adjustment":
        layer: Layer = AdjustmentLayer(op=entry.get("op", ""),
                                       params=entry.get("params", {}), **common)
    elif kind == "vector":
        from ..core.vector import object_from_dict

        objects = [object_from_dict(d) for d in entry.get("objects", [])]
        layer = VectorLayer(objects=[o for o in objects if o is not None], **common)
    elif kind == "group":
        layer = GroupLayer(
            children=[_layer_from_json(c, fetch, f"{prefix}/c{i}")
                      for i, c in enumerate(entry.get("children", []))],
            expanded=bool(entry.get("expanded", True)), **common)
    else:
        layer = RasterLayer(pixels=fetch(f"{prefix}/pixels.npy"), **common)
    if entry.get("mask"):
        data = fetch(f"{prefix}/mask.npy")
        if data is not None:
            layer.mask = LayerMask(data.astype(np.float32),
                                   bool(entry["mask"].get("enabled", True)),
                                   bool(entry["mask"].get("linked", True)))
    return layer


def load_native(path: str | Path) -> Document:
    path = Path(path)
    with zipfile.ZipFile(path, "r") as z:
        manifest = json.loads(z.read("manifest.json"))
        names = set(z.namelist())

        def fetch(name):
            if name not in names:
                return None
            return np.load(io.BytesIO(z.read(name)), allow_pickle=False)

        doc = Document(int(manifest["width"]), int(manifest["height"]))
        doc.dpi = float(manifest.get("dpi", 72.0))
        doc.profile_name = manifest.get("profile_name", "sRGB IEC61966-2.1")
        if "profile.icc" in names:
            doc.profile = z.read("profile.icc")
        doc.layers = [_layer_from_json(e, fetch, f"layers/{i}")
                      for i, e in enumerate(manifest.get("layers", []))]
        if manifest.get("selection"):
            sel = fetch("selection.npy")
            if sel is not None:
                doc.selection.set_mask(sel.astype(np.float32))
        doc.active_index = int(manifest.get("active_index", 0))
    if not doc.layers:
        doc.layers = [RasterLayer.transparent(doc.width, doc.height, "Background")]
    doc.path = path
    doc.dirty = False
    return doc


def read_thumbnail(path: str | Path, size: int = 256) -> np.ndarray | None:
    """A quick thumbnail for the browser palette, using embedded data when
    the file offers one."""
    path = Path(path)
    try:
        if path.suffix.lower() == NATIVE_EXT:
            with zipfile.ZipFile(path, "r") as z:
                if "preview.png" in z.namelist():
                    with Image.open(io.BytesIO(z.read("preview.png"))) as img:
                        img.thumbnail((size, size))
                        return px.from_u8(np.asarray(img.convert("RGB")))
            return None
        with Image.open(path) as img:
            img.draft("RGB", (size * 2, size * 2))   # JPEG fast path
            img = ImageOps.exif_transpose(img)
            img.thumbnail((size, size), Image.Resampling.LANCZOS)
            return px.from_u8(np.asarray(img.convert("RGB")))
    except Exception:
        return None
