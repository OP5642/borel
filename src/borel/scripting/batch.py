"""Batch processing: run a list of steps over many files.

A recipe is a plain list of steps, each an adjustment name plus parameters, so
it can be saved as JSON, shared, and replayed from the command line.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

import numpy as np

from ..app import config_dir
from ..core.document import Document
from ..fileio import images as fileio
from ..ops import geometry as geom
from ..ops import registry


@dataclass
class Step:
    op: str
    params: dict = field(default_factory=dict)

    @property
    def label(self) -> str:
        spec = registry.get(self.op)
        if spec is not None:
            return spec.label
        return {"resize_long_edge": "Resize (long edge)",
                "resize_exact": "Resize",
                "rotate": "Rotate"}.get(self.op, self.op)

    def apply(self, buf: np.ndarray) -> np.ndarray:
        if self.op == "resize_long_edge":
            target = int(self.params.get("size", 2048))
            h, w = buf.shape[:2]
            longest = max(h, w)
            if longest <= 0:
                return buf
            scale = target / longest
            if self.params.get("only_shrink", True) and scale >= 1.0:
                return buf
            return geom.resize(buf, max(1, int(round(w * scale))),
                               max(1, int(round(h * scale))))
        if self.op == "resize_exact":
            return geom.resize(buf, int(self.params.get("width", 1920)),
                               int(self.params.get("height", 1080)))
        if self.op == "rotate":
            return geom.rotate(buf, float(self.params.get("angle", 0.0)))
        return registry.apply(self.op, buf, **self.params)


@dataclass
class Recipe:
    name: str = "Untitled"
    steps: list[Step] = field(default_factory=list)

    def apply(self, buf: np.ndarray) -> np.ndarray:
        for step in self.steps:
            buf = step.apply(buf)
        return buf

    def to_json(self) -> str:
        return json.dumps({"name": self.name,
                           "steps": [{"op": s.op, "params": s.params} for s in self.steps]},
                          indent=1)

    @classmethod
    def from_json(cls, text: str) -> "Recipe":
        data = json.loads(text)
        return cls(name=data.get("name", "Untitled"),
                   steps=[Step(s["op"], s.get("params", {})) for s in data.get("steps", [])])


def scripts_dir() -> Path:
    path = config_dir() / "scripts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def saved_recipes() -> list[str]:
    return sorted(p.stem for p in scripts_dir().glob("*.json"))


def load_recipe(name: str) -> Recipe | None:
    path = scripts_dir() / f"{name}.json"
    if not path.is_file():
        return None
    try:
        return Recipe.from_json(path.read_text())
    except Exception:
        return None


def save_recipe(recipe: Recipe) -> None:
    (scripts_dir() / f"{recipe.name}.json").write_text(recipe.to_json())


@dataclass
class BatchOptions:
    output_dir: Path | None = None
    #: "keep" writes alongside the source; otherwise the chosen format.
    output_format: str = "keep"
    quality: int = 92
    name_prefix: str = ""
    name_suffix: str = ""
    overwrite: bool = False


@dataclass
class BatchResult:
    path: Path
    ok: bool
    message: str = ""


def output_path(source: Path, options: BatchOptions) -> Path:
    stem = f"{options.name_prefix}{source.stem}{options.name_suffix}"
    suffix = source.suffix if options.output_format == "keep" else options.output_format
    folder = options.output_dir or source.parent
    return folder / f"{stem}{suffix}"


def run_batch(files: Iterable[Path], recipe: Recipe, options: BatchOptions,
              progress: Callable[[int, int, Path], bool] | None = None
              ) -> list[BatchResult]:
    """Process each file, returning one result per file.

    `progress` is called before each file and may return False to stop, which
    is how the dialog's Cancel button works.
    """
    files = list(files)
    results: list[BatchResult] = []
    for index, source in enumerate(files):
        if progress is not None and not progress(index, len(files), source):
            break
        target = output_path(source, options)
        try:
            if target.exists() and not options.overwrite and target != source:
                results.append(BatchResult(source, False, "output already exists"))
                continue
            loaded = fileio.load_image(source)
            buf = recipe.apply(loaded.pixels)
            target.parent.mkdir(parents=True, exist_ok=True)
            fileio.save_image(target, buf, quality=options.quality,
                              profile=loaded.profile, dpi=loaded.dpi)
            results.append(BatchResult(target, True))
        except Exception as exc:
            results.append(BatchResult(source, False, str(exc)))
    return results
