"""The Chrome extension's data files agree with the design and with the server."""

from __future__ import annotations

import importlib.util
import json
import re
import struct
import zlib
from html.parser import HTMLParser
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from utmax.core.languages import english_name
from utmax.mcp.jobs import _LANGUAGE_CODE

ROOT = Path(__file__).resolve().parent.parent
EXTENSION = ROOT / "extension"
SCRIPT = ROOT / "scripts" / "extension_icons.py"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
SIZES = (16, 32, 48, 128)
YOUTUBE = "https://www.youtube.com/*"

# The design's section 5.7: English first, then these 60.
LANGUAGE_CODES = {
    "en", "af", "sq", "ar", "hy", "az", "bn", "bg", "my", "ca", "zh-Hans", "zh-Hant", "hr",
    "cs", "da", "nl", "et", "fil", "fi", "fr", "ka", "de", "el", "gu", "he", "hi", "hu", "id",
    "it", "ja", "kn", "kk", "ko", "lv", "lt", "mk", "ms", "ml", "mr", "ne", "no", "fa", "pl",
    "pt", "pa", "ro", "ru", "sr", "sk", "sl", "es", "sw", "sv", "ta", "te", "th", "tr", "uk",
    "ur", "uz", "vi",
}  # fmt: skip


def _json(name: str) -> Any:
    return json.loads((EXTENSION / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def icons() -> ModuleType:
    spec = importlib.util.spec_from_file_location("extension_icons", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_languages_are_english_and_sixty_more() -> None:
    languages = _json("languages.json")
    assert len(languages) == 61
    assert languages[0] == {"code": "en", "name": "English", "native": "English"}
    names = [language["name"] for language in languages[1:]]
    assert names == sorted(names, key=str.casefold)
    codes = [language["code"] for language in languages]
    assert len(set(codes)) == len(codes)
    assert set(codes) == LANGUAGE_CODES
    for language in languages:
        assert set(language) == {"code", "name", "native"}
        # The server refuses a job whose language does not match its pattern.
        assert _LANGUAGE_CODE.fullmatch(language["code"])
        assert english_name(language["code"]) == language["name"]
        assert language["native"].strip()
    native = {language["code"]: language["native"] for language in languages}
    assert native["tr"] == "Türkçe"
    assert native["de"] == "Deutsch"
    assert native["ja"] == "日本語"
    assert native["ar"] == "العربية"
    assert native["zh-Hans"] == "简体中文"
    assert native["zh-Hant"] == "繁體中文"


def test_the_manifest_asks_for_no_more_than_the_design() -> None:
    manifest = _json("manifest.json")
    assert manifest["manifest_version"] == 3
    assert manifest["name"] == "utmax"
    assert manifest["version"] == "0.3.0"
    assert re.fullmatch(r"\d+\.\d+\.\d+", manifest["version"])
    assert isinstance(manifest["description"], str)
    assert manifest["description"].strip()
    assert manifest["permissions"] == ["activeTab", "alarms", "storage"]
    assert manifest["host_permissions"] == ["http://127.0.0.1/*"]
    assert manifest["action"] == {
        "default_title": "utmax",
        "default_popup": "popup.html",
        "default_icon": {str(size): f"icons/off-{size}.png" for size in SIZES},
    }
    assert manifest["icons"] == {str(size): f"icons/on-{size}.png" for size in SIZES}
    assert manifest["background"] == {"service_worker": "background.js", "type": "module"}
    # The design's section 5.8: the content script needs no entry in permissions; Chrome asks
    # for youtube.com through the content script's match.
    assert manifest["content_scripts"] == [
        {
            "matches": [YOUTUBE],
            "js": ["content.js"],
            "css": ["content.css"],
            "run_at": "document_idle",
        }
    ]
    [resources] = manifest["web_accessible_resources"]
    assert set(resources) == {"resources", "matches"}
    assert resources["matches"] == [YOUTUBE]
    assert all(name.startswith("lib/") for name in resources["resources"])


def test_the_package_file_makes_the_scripts_modules() -> None:
    assert _json("package.json") == {"private": True, "type": "module"}


def test_the_extension_and_the_server_agree() -> None:
    from utmax.mcp.config import DEFAULT_EXTENSION_PORT

    bridge = (EXTENSION / "lib" / "bridge.js").read_text(encoding="utf-8")
    choices = (EXTENSION / "lib" / "choices.js").read_text(encoding="utf-8")
    assert re.findall(r"\bDEFAULT_PORT = (\d+)", bridge) == [str(DEFAULT_EXTENSION_PORT)]
    assert re.findall(r"\bPROTOCOL = (\d+)", bridge) == ["1"]
    assert re.findall(r"\bport: (\d+)", choices) == [str(DEFAULT_EXTENSION_PORT)]


class _Page(HTMLParser):
    """The parts of popup.html the tests look at."""

    def __init__(self) -> None:
        super().__init__()
        self.ids: set[str] = set()
        self.links: list[str] = []
        self.radios: dict[str, set[str]] = {}
        self.scripts: list[dict[str, str | None]] = []
        self.inline: list[str] = []
        self._in_script = False

    def handle_data(self, data: str) -> None:
        if self._in_script and data.strip():
            self.inline.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._in_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if values.get("id"):
            self.ids.add(str(values["id"]))
        for name in ("src", "href"):
            if values.get(name):
                self.links.append(str(values[name]))
        if tag == "input" and values.get("type") == "radio":
            self.radios.setdefault(str(values.get("name")), set()).add(str(values.get("value")))
        if tag == "script":
            self.scripts.append(values)
            self._in_script = True


def _page() -> _Page:
    page = _Page()
    page.feed((EXTENSION / "popup.html").read_text(encoding="utf-8"))
    page.close()
    return page


def test_every_file_the_extension_names_exists() -> None:
    manifest = _json("manifest.json")
    named = [
        *_page().links,
        manifest["action"]["default_popup"],
        manifest["background"]["service_worker"],
        *(name for script in manifest["content_scripts"] for name in script["js"]),
        *(name for script in manifest["content_scripts"] for name in script["css"]),
        *(name for entry in manifest["web_accessible_resources"] for name in entry["resources"]),
    ]
    assert "popup.css" in named
    assert "popup.js" in named
    assert "content.js" in named
    assert "content.css" in named
    for name in named:
        assert "://" not in name
        assert (EXTENSION / name).is_file(), name


def test_the_panel_has_the_controls_of_the_design() -> None:
    page = _page()
    ids = {
        "bulb", "title", "notice", "language", "download", "subtitles-only", "jobs",
        "translation", "port", "show-on-video", "overlay", "saved", "saved-list",
    }  # fmt: skip
    assert ids <= page.ids
    assert page.radios["format"] == {"mp4", "mp3"}
    assert page.radios["subtitles"] == {"none", "original", "translated"}
    assert page.scripts
    for script in page.scripts:
        assert script.get("src")
        assert script.get("type") == "module"
    assert page.inline == []
    html = (EXTENSION / "popup.html").read_text(encoding="utf-8")
    assert re.search(r"\son\w+\s*=", html, re.IGNORECASE) is None
    for name in ("popup.html", "popup.css"):
        text = (EXTENSION / name).read_text(encoding="utf-8")
        assert re.search(r"https?://", text) is None, name


def test_a_row_of_the_panel_cannot_grow_wider_than_the_panel() -> None:
    css = (EXTENSION / "popup.css").read_text(encoding="utf-8")
    row = re.search(r"^\.row \{(.*?)^\}", css, re.MULTILINE | re.DOTALL)
    assert row is not None
    columns = re.search(r"grid-template-columns:\s*([^;]+);", row.group(1))
    assert columns is not None
    # A bare 1fr is at least as wide as its content, so the longest name in the language list
    # made the panel wider than its window.
    assert columns.group(1) == "72px minmax(0, 1fr)"


@pytest.mark.parametrize("lit", [True, False])
@pytest.mark.parametrize("size", SIZES)
def test_the_icons_are_what_the_script_draws(icons: ModuleType, lit: bool, size: int) -> None:
    name = f"{'on' if lit else 'off'}-{size}.png"
    data = (EXTENSION / "icons" / name).read_bytes()
    assert data.startswith(PNG_SIGNATURE)
    assert data[12:16] == b"IHDR"
    assert struct.unpack(">II", data[16:24]) == (size, size)
    (length,) = struct.unpack(">I", data[33:37])
    assert data[37:41] == b"IDAT"
    assert len(zlib.decompress(data[41 : 41 + length])) == size * (size * 4 + 1)
    assert data == icons.render(lit, size)
    assert icons.render(lit, size) != icons.render(not lit, size)


_IMPORT = re.compile(r"""^import\s.*?\sfrom\s+"(\./[^"]+)";""", re.MULTILINE | re.DOTALL)
_LOAD = re.compile(r"""load\("([a-z]+)"\)""")


def _module_imports(name: str) -> set[str]:
    """The modules that the module `name` (a path in the extension) imports, as paths."""
    text = (EXTENSION / name).read_text(encoding="utf-8")
    folder = Path(name).parent
    return {(folder / found).as_posix().removeprefix("./") for found in _IMPORT.findall(text)}


def test_the_content_script_loads_only_web_accessible_modules() -> None:
    content = (EXTENSION / "content.js").read_text(encoding="utf-8")
    assert "import(chrome.runtime.getURL(`lib/${name}.js`))" in content
    wanted = {f"lib/{name}.js" for name in _LOAD.findall(content)}
    assert "lib/overlay.js" in wanted
    # Every module the content script loads, and every module those import, must be
    # web-accessible to youtube.com, or import() fails there.
    seen: set[str] = set()
    while wanted:
        name = wanted.pop()
        seen.add(name)
        wanted |= _module_imports(name) - seen
    [resources] = _json("manifest.json")["web_accessible_resources"]
    assert set(resources["resources"]) == seen


def test_the_content_scripts_css_touches_only_its_own_element() -> None:
    css = (EXTENSION / "content.css").read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    selectors = re.findall(r"([^{}]+)\{", css)
    assert selectors
    for group in selectors:
        for selector in group.split(","):
            assert selector.strip().startswith("#utmax-subtitles"), selector


def test_the_content_script_sets_no_html() -> None:
    content = (EXTENSION / "content.js").read_text(encoding="utf-8")
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert sink not in content, sink
