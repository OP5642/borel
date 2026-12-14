"""ICC colour management, built on Pillow's lcms2 binding.

Borel keeps one working space per document.  Files are converted into it on
open (using their embedded profile when present) and out of it on save.  The
canvas additionally applies a display transform when a monitor profile is
configured, so what you see matches what you print.
"""
from __future__ import annotations

import io
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms

from ..core import pixels as px

RENDERING_INTENTS = {
    "Perceptual": ImageCms.Intent.PERCEPTUAL,
    "Relative Colorimetric": ImageCms.Intent.RELATIVE_COLORIMETRIC,
    "Saturation": ImageCms.Intent.SATURATION,
    "Absolute Colorimetric": ImageCms.Intent.ABSOLUTE_COLORIMETRIC,
}

#: Working spaces offered in Preferences; built in code so Borel needs no
#: bundled profile files and stays installable anywhere.
WORKING_SPACES = ("sRGB", "Adobe RGB (1998)", "Display P3", "ProPhoto RGB")

_cache: dict[str, ImageCms.ImageCmsProfile] = {}


def get_profile(name: str) -> ImageCms.ImageCmsProfile:
    """Return a profile by friendly name, falling back to sRGB."""
    if name in _cache:
        return _cache[name]
    prof: ImageCms.ImageCmsProfile
    try:
        if name == "sRGB":
            # createProfile returns a bare CmsProfile; wrap it so every caller
            # gets the same type, with tobytes() available for embedding.
            prof = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
        elif name in ("Lab", "LAB"):
            prof = ImageCms.ImageCmsProfile(ImageCms.createProfile("LAB"))
        else:
            path = _find_system_profile(name)
            if path is not None:
                prof = ImageCms.getOpenProfile(str(path))
            else:
                prof = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
    except Exception:
        prof = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
    _cache[name] = prof
    return prof


_SYSTEM_PROFILE_DIRS = (
    "/usr/share/color/icc",
    "/usr/local/share/color/icc",
    os.path.expanduser("~/.local/share/color/icc"),
    os.path.expanduser("~/.color/icc"),
)

_ALIASES = {
    "Adobe RGB (1998)": ("AdobeRGB", "Adobe RGB", "compatibleWithAdobeRGB", "ClayRGB"),
    "Display P3": ("DisplayP3", "Display P3", "P3"),
    "ProPhoto RGB": ("ProPhoto", "Prophoto", "LargeRGB", "WideGamut"),
}


def _find_system_profile(name: str) -> Path | None:
    needles = [name.lower().replace(" ", "")]
    needles += [a.lower().replace(" ", "") for a in _ALIASES.get(name, ())]
    for d in _SYSTEM_PROFILE_DIRS:
        p = Path(d)
        if not p.is_dir():
            continue
        for f in p.rglob("*.ic[cm]"):
            stem = f.stem.lower().replace(" ", "").replace("-", "").replace("_", "")
            if any(n.replace("-", "").replace("_", "") in stem for n in needles):
                return f
    return None


def available_working_spaces() -> list[str]:
    """Working spaces usable right now (sRGB always; others need a profile)."""
    out = ["sRGB"]
    for name in WORKING_SPACES[1:]:
        if _find_system_profile(name) is not None:
            out.append(name)
    return out


@dataclass
class ColorSettings:
    working_space: str = "sRGB"
    #: Path to the monitor profile; empty means 'assume the display is sRGB'.
    monitor_profile: str = ""
    intent: str = "Relative Colorimetric"
    black_point_compensation: bool = True
    proof_profile: str = ""
    proofing: bool = False

    def intent_value(self) -> int:
        return RENDERING_INTENTS.get(self.intent, ImageCms.Intent.RELATIVE_COLORIMETRIC)


# --- conversions ---------------------------------------------------------

def _as_pil_rgb(buf: np.ndarray) -> Image.Image:
    return Image.fromarray(px.to_u8(buf[..., :3]), mode="RGB")


def convert_to_working(buf: np.ndarray, src_profile: bytes | None,
                       settings: ColorSettings) -> np.ndarray:
    """Convert imported RGBA into the working space, preserving alpha.

    With no embedded profile the data is taken to be in the working space
    already, which is what most cameras and screenshots mean by untagged.
    """
    if src_profile is None:
        return buf
    try:
        src = ImageCms.getOpenProfile(io.BytesIO(src_profile))
        dst = get_profile(settings.working_space)
        if _profile_desc(src) == _profile_desc(dst):
            return buf
        flags = (
            ImageCms.Flags.BLACKPOINTCOMPENSATION
            if settings.black_point_compensation
            else ImageCms.Flags.NONE
        )
        transform = ImageCms.buildTransform(
            src, dst, "RGB", "RGB", renderingIntent=settings.intent_value(), flags=flags
        )
        rgb = ImageCms.applyTransform(_as_pil_rgb(buf), transform)
        out = px.from_u8(np.asarray(rgb))
        out[..., 3] = buf[..., 3]
        return out
    except Exception:
        return buf


def profile_bytes_for(name: str) -> bytes | None:
    """ICC bytes to embed on export, or None for untagged sRGB."""
    if name == "sRGB":
        return None            # untagged sRGB is the web-safe default
    try:
        return get_profile(name).tobytes()
    except Exception:
        return None


def srgb_bytes() -> bytes | None:
    """The sRGB profile as bytes, for callers that want it tagged anyway."""
    try:
        return get_profile("sRGB").tobytes()
    except Exception:
        return None


def _profile_desc(profile) -> str:
    try:
        return ImageCms.getProfileDescription(profile).strip()
    except Exception:
        return ""


class DisplayTransform:
    """Caches a working-space -> monitor transform for the canvas."""

    def __init__(self, settings: ColorSettings):
        self.settings = settings
        self._transform = None
        self._key = None
        self._build()

    def _build(self) -> None:
        s = self.settings
        key = (s.working_space, s.monitor_profile, s.intent, s.black_point_compensation,
               s.proof_profile, s.proofing)
        if key == self._key:
            return
        self._key = key
        self._transform = None
        if not s.monitor_profile and not s.proofing:
            return
        try:
            src = get_profile(s.working_space)
            dst = (ImageCms.getOpenProfile(s.monitor_profile) if s.monitor_profile
                   else get_profile("sRGB"))
            flags = (ImageCms.Flags.BLACKPOINTCOMPENSATION
                     if s.black_point_compensation else ImageCms.Flags.NONE)
            if s.proofing and s.proof_profile:
                proof = ImageCms.getOpenProfile(s.proof_profile)
                self._transform = ImageCms.buildProofTransform(
                    src, dst, proof, "RGB", "RGB",
                    renderingIntent=s.intent_value(),
                    proofRenderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
                    flags=flags | ImageCms.Flags.SOFTPROOFING | ImageCms.Flags.GAMUTCHECK,
                )
            else:
                self._transform = ImageCms.buildTransform(
                    src, dst, "RGB", "RGB", renderingIntent=s.intent_value(), flags=flags
                )
        except Exception:
            self._transform = None

    def refresh(self) -> None:
        self._key = None
        self._build()

    @property
    def active(self) -> bool:
        self._build()
        return self._transform is not None

    def apply_u8(self, rgb_u8: np.ndarray) -> np.ndarray:
        """Transform an 8-bit RGB array in place-ish for display."""
        self._build()
        if self._transform is None:
            return rgb_u8
        try:
            img = Image.fromarray(np.ascontiguousarray(rgb_u8), mode="RGB")
            return np.asarray(ImageCms.applyTransform(img, self._transform))
        except Exception:
            return rgb_u8
