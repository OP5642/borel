"""The packaging files have to agree with the program they package.

None of this is checked at run time: a wrong application id or a dependency
missing from the Flatpak manifest shows up only when somebody installs the
package, which is far too late.  These tests keep the two in step.
"""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

from borel.app import APP_ID, APP_NAME, VERSION

ROOT = Path(__file__).resolve().parent.parent
PACKAGING = ROOT / "packaging"
FLATPAK = PACKAGING / "flatpak"

#: What Qt reports as the window class, and what every packaging file must
#: call the application.  app.py builds it the same way.
APP_IDENT = f"org.{APP_ID}.{APP_NAME}"


def read(path: Path) -> str:
    return path.read_text()


def desktop_entries() -> dict[str, str]:
    entries = {}
    for line in read(PACKAGING / f"{APP_IDENT}.desktop").splitlines():
        if "=" in line and not line.startswith("["):
            key, value = line.split("=", 1)
            entries[key] = value
    return entries


def pyproject() -> dict:
    with open(ROOT / "pyproject.toml", "rb") as handle:
        return tomllib.load(handle)


def manifest() -> str:
    return read(FLATPAK / f"{APP_IDENT}.yml")


def manifest_directives() -> str:
    """The manifest with its comments stripped, so that a comment explaining
    a permission is never mistaken for the permission itself."""
    return "\n".join(
        line for line in manifest().splitlines() if not line.lstrip().startswith("#")
    )


def metainfo() -> str:
    return read(FLATPAK / f"{APP_IDENT}.metainfo.xml")


def tag(source: str, name: str) -> str:
    match = re.search(rf"<{name}[^>]*>(.*?)</{name}>", source, re.S)
    assert match is not None, f"no <{name}> in the metainfo"
    return match.group(1).strip()


# --- identity -------------------------------------------------------------

def test_desktop_file_is_named_for_the_application_id():
    assert (PACKAGING / f"{APP_IDENT}.desktop").is_file()


def test_window_class_matches_what_qt_will_report():
    """Qt takes the window class from setDesktopFileName(), which app.py sets
    to the application id.  If StartupWMClass disagrees, the running window
    does not attach to its launcher and shows up twice in the task bar."""
    assert desktop_entries()["StartupWMClass"] == APP_IDENT


def test_desktop_file_points_at_the_icon_the_packages_install():
    assert desktop_entries()["Icon"] == APP_IDENT
    assert (ROOT / "assets" / f"{APP_IDENT}.svg").is_file()


def test_metainfo_describes_this_application():
    source = metainfo()
    assert tag(source, "id") == APP_IDENT
    assert tag(source, "launchable") == f"{APP_IDENT}.desktop"
    assert tag(source, "name") == APP_NAME


def test_metainfo_newest_release_is_the_current_version():
    """Software centres show the newest <release>, so a stale one here means
    users are told they have a version that does not exist."""
    versions = re.findall(r'<release version="([^"]+)"', metainfo())
    assert versions, "the metainfo lists no releases"
    assert versions[0] == VERSION


def test_metainfo_homepage_matches_the_project_homepage():
    """Software centres link to whatever is here, so a stale address sends
    people somewhere that is not Borel."""
    home = re.search(r'<url type="homepage">([^<]+)</url>', metainfo()).group(1)
    assert home == pyproject()["project"]["urls"]["Homepage"]


def test_metainfo_screenshots_live_in_this_repository():
    """The screenshot files have to exist, and the URLs have to point at the
    branch they are actually on, or software centres show broken images."""
    home = pyproject()["project"]["urls"]["Homepage"]
    owner = home.removeprefix("https://github.com/")
    for url in re.findall(r"<image>([^<]+)</image>", metainfo()):
        prefix = f"https://raw.githubusercontent.com/{owner}/"
        assert url.startswith(prefix), f"{url} is not in this repository"
        # .../<branch>/<path inside the repository>
        path = url[len(prefix):].split("/", 1)[1]
        assert (ROOT / path).is_file(), f"screenshot {path} is missing"


def test_metainfo_licence_matches_the_project_licence():
    assert tag(metainfo(), "project_license") == pyproject()["project"]["license"]


# --- the Flatpak manifest -------------------------------------------------

def test_manifest_id_and_command_match_the_program():
    source = manifest()
    assert re.search(rf"^id: {re.escape(APP_IDENT)}$", source, re.M)
    command = re.search(r"^command: (\S+)$", source, re.M).group(1)
    assert command in pyproject()["project"]["gui-scripts"]


def test_manifest_installs_files_that_exist():
    """Every path the build copies has to be there, or the build fails late
    and only on whoever tried to make a package."""
    for path in re.findall(r"install -Dm644 (\S+)", manifest_directives()):
        assert (ROOT / path).is_file(), f"manifest installs missing {path}"


def test_manifest_grants_no_network_access():
    """Borel has no use for the network, and the sandbox is where that is
    actually enforced.  A stray --share=network would quietly undo it."""
    assert "--share=network" not in manifest_directives()


def test_manifest_can_reach_the_pictures_it_edits():
    assert "--filesystem=host" in manifest_directives()


def test_manifest_includes_the_pinned_dependencies():
    assert "python-deps.yml" in manifest_directives()


# --- pinned wheels --------------------------------------------------------

ARCHES = ("x86_64", "aarch64")


def pinned_wheels() -> list[str]:
    urls = re.findall(r"^\s+url: (\S+)$", read(FLATPAK / "python-deps.yml"), re.M)
    assert urls, "python-deps.yml pins nothing"
    return [url.rsplit("/", 1)[-1] for url in urls]


def normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


@pytest.mark.parametrize("requirement", pyproject()["project"]["dependencies"])
def test_every_dependency_is_pinned_for_the_flatpak(requirement):
    """The Flatpak build has no network, so anything pyproject.toml asks for
    must appear in python-deps.yml as a wheel with a checksum."""
    name = normalise(re.split(r"[<>=!~\[ ]", requirement)[0])
    # PySide6 is a meta-package; the Flatpak installs the part that holds the
    # modules Borel actually imports.
    wanted = {"pyside6": "pyside6-essentials"}.get(name, name)
    wheels = {normalise(wheel.split("-")[0]) for wheel in pinned_wheels()}
    assert wanted in wheels, f"{requirement} is not pinned for the Flatpak"


def test_pyside_and_shiboken_are_pinned_to_the_same_version():
    """Shiboken is PySide's binding layer; mismatched versions will not load."""
    versions = {}
    for wheel in pinned_wheels():
        name, version = wheel.split("-")[0], wheel.split("-")[1]
        if normalise(name) in ("pyside6-essentials", "shiboken6"):
            versions.setdefault(normalise(name), set()).add(version)
    assert len(versions) == 2, "PySide6 or shiboken6 is missing"
    assert len(set().union(*versions.values())) == 1, versions


@pytest.mark.parametrize("arch", ARCHES)
def test_wheels_are_pinned_for_every_architecture(arch):
    """A package pinned for only one architecture breaks the build silently
    on the other -- pip finds no wheel and the manifest has no fallback."""
    wheels = pinned_wheels()
    per_package: dict[str, list[str]] = {}
    for wheel in wheels:
        per_package.setdefault(normalise(wheel.split("-")[0]), []).append(wheel)
    for package, files in per_package.items():
        covered = any(
            arch in wheel or wheel.endswith("none-any.whl") for wheel in files
        )
        assert covered, f"{package} has no wheel for {arch}"
