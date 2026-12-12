"""The MCP server's settings come from environment variables."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from utmax.errors import InvalidOption
from utmax.mcp.config import DEFAULT_EXTENSION_PORT, Config, default_download_dir


def test_defaults() -> None:
    config = Config.from_env({})

    assert config == Config(extension_port=DEFAULT_EXTENSION_PORT)
    assert config.proxy is None
    assert config.download_dir == Path.home() / "Downloads" / "utmax"
    assert default_download_dir() == config.download_dir


def test_every_variable_is_read() -> None:
    config = Config.from_env(
        {"UTMAX_DOWNLOAD_DIR": "~/videos", "UTMAX_PROXY": "http://user:pass@proxy.test:8080"}
    )

    assert config.download_dir == Path.home() / "videos"
    assert config.proxy == "http://user:pass@proxy.test:8080"


def test_empty_variables_keep_the_defaults() -> None:
    config = Config.from_env(
        {
            "UTMAX_DOWNLOAD_DIR": "  ",
            "UTMAX_PROXY": "",
            "UTMAX_EXTENSION": "",
            "UTMAX_EXTENSION_PORT": " ",
        }
    )

    assert config == Config(extension_port=DEFAULT_EXTENSION_PORT)


def test_the_process_environment_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UTMAX_PROXY", "http://proxy.test:8080")

    assert Config.from_env().proxy == "http://proxy.test:8080"


def test_the_download_folder_is_expanded_and_absolute(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("UTMAX_TEST_FOLDER", str(tmp_path))
    monkeypatch.chdir(tmp_path)

    variable = Config.from_env({"UTMAX_DOWNLOAD_DIR": "$UTMAX_TEST_FOLDER/videos"})
    relative = Config.from_env({"UTMAX_DOWNLOAD_DIR": "downloads"})

    assert variable.download_dir == tmp_path / "videos"
    assert relative.download_dir == tmp_path / "downloads"
    assert relative.download_dir.is_absolute()


def test_the_proxy_password_stays_out_of_the_repr() -> None:
    config = Config(proxy="http://alice:s3cret@proxy.test:8080")

    assert "s3cret" not in repr(config)
    assert config == Config(proxy="http://alice:s3cret@proxy.test:8080")


def test_a_config_made_by_hand_has_no_bridge() -> None:
    assert DEFAULT_EXTENSION_PORT == 47813
    assert Config().extension_port is None


def test_the_bridge_is_on_by_default_from_the_environment() -> None:
    assert Config.from_env({}).extension_port == 47813


@pytest.mark.parametrize("value", ["1", "true", "YES", " on ", "True"])
def test_the_bridge_can_be_turned_on_explicitly(value: str) -> None:
    assert Config.from_env({"UTMAX_EXTENSION": value}).extension_port == 47813


@pytest.mark.parametrize("value", ["0", "off", "False", " no "])
def test_the_bridge_can_be_turned_off(value: str) -> None:
    assert Config.from_env({"UTMAX_EXTENSION": value}).extension_port is None


def test_the_bridge_port_can_be_changed() -> None:
    assert Config.from_env({"UTMAX_EXTENSION_PORT": "5000"}).extension_port == 5000
    assert Config.from_env({"UTMAX_EXTENSION_PORT": " 65535 "}).extension_port == 65535
    assert Config.from_env({"UTMAX_EXTENSION_PORT": "1"}).extension_port == 1


def test_off_wins_over_a_port() -> None:
    config = Config.from_env({"UTMAX_EXTENSION": "off", "UTMAX_EXTENSION_PORT": "5000"})

    assert config.extension_port is None


def test_an_unknown_switch_is_refused() -> None:
    with pytest.raises(InvalidOption) as caught:
        Config.from_env({"UTMAX_EXTENSION": "maybe"})

    assert "UTMAX_EXTENSION" in caught.value.suggestion


@pytest.mark.parametrize("value", ["0", "65536", "abc", "-1", "50.5"])
def test_a_bad_port_is_refused(value: str) -> None:
    with pytest.raises(InvalidOption) as caught:
        Config.from_env({"UTMAX_EXTENSION_PORT": value})

    assert "UTMAX_EXTENSION_PORT" in caught.value.suggestion


def test_settings_cannot_change() -> None:
    config = Config()

    with pytest.raises(dataclasses.FrozenInstanceError):
        config.proxy = "http://proxy.test:8080"  # type: ignore[misc]
    assert not hasattr(config, "__dict__")
