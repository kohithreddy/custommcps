"""Per-user, nonsecret onboarding selections shared by setup and the MCP server."""

import json
import os
import platform
import tempfile
from pathlib import Path

CONFIG_FIELDS = {"account", "container", "tenant_id", "subscription_id"}


def configuration_path() -> Path:
    if platform.system() == "Windows":
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return root / "MDPMCP" / "config.json"


def validate_configuration(value: object) -> dict[str, str]:
    if (
        not isinstance(value, dict)
        or set(value) != CONFIG_FIELDS
        or any(not isinstance(item, str) or not item for item in value.values())
    ):
        raise ValueError("Invalid MDPMCP configuration. Run python -m MDPMCP.setup again.")
    return value


def load_configuration() -> dict[str, str]:
    path = configuration_path()
    try:
        contents = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except UnicodeError:
        raise ValueError("Invalid MDPMCP configuration. Run python -m MDPMCP.setup again.") from None
    except OSError:
        raise ValueError("Cannot read MDPMCP configuration. Check its file permissions.") from None
    try:
        return validate_configuration(json.loads(contents))
    except json.JSONDecodeError:
        raise ValueError("Invalid MDPMCP configuration. Run python -m MDPMCP.setup again.") from None


def save_configuration(selection: dict[str, str]) -> Path:
    selection = validate_configuration(selection)
    path = configuration_path()
    temporary_path: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(selection, temporary, indent=2)
            temporary.write("\n")
            temporary.flush()
            os.fsync(temporary.fileno())
        temporary_path.replace(path)
    except OSError:
        raise ValueError("Cannot save MDPMCP configuration. Check its file permissions.") from None
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return path
