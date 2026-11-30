"""Azure CLI discovery and bounded subprocess execution; no resource writes."""

import json
import os
import platform
import shutil
import subprocess
from pathlib import Path

from .terminal import emit


class SetupError(Exception):
    """An authored setup diagnostic without Azure response bodies or credentials."""


class AuthenticationRequired(SetupError):
    """A read requires interactive authentication, not a resource permission change."""


def find_azure_cli() -> str | None:
    executable = shutil.which("az")
    if executable:
        return executable
    candidates: list[Path] = []
    if platform.system() == "Windows":
        for variable in ("ProgramFiles", "ProgramFiles(x86)"):
            root = os.environ.get(variable)
            if root:
                candidates.append(Path(root) / "Microsoft SDKs" / "Azure" / "CLI2" / "wbin" / "az.cmd")
    elif platform.system() == "Darwin":
        candidates = [Path("/opt/homebrew/bin/az"), Path("/usr/local/bin/az")]
    return next((str(path) for path in candidates if path.is_file()), None)


def prepare_cli_path() -> str | None:
    executable = find_azure_cli()
    if executable and not shutil.which("az"):
        os.environ["PATH"] = str(Path(executable).parent) + os.pathsep + os.environ.get("PATH", "")
    return executable


def run_process(
    command: list[str], *, interactive: bool = False, timeout: int = 120,
    environment: dict[str, str] | None = None,
) -> str:
    try:
        result = subprocess.run(
            command, shell=False, check=False, text=True, encoding="utf-8",
            errors="replace", capture_output=not interactive, timeout=timeout,
            env=environment,
        )
    except subprocess.TimeoutExpired:
        raise SetupError("The command timed out. Check connectivity and rerun setup.") from None
    except OSError:
        raise SetupError("The command could not start. Check installation and executable permissions.") from None
    if result.returncode:
        diagnostic = (result.stderr or "").casefold()
        authentication_markers = (
            "please run 'az login'", 'please run "az login"', "please run az login",
            "authenticate interactively", "to re-authenticate, please run",
            "interactive authentication is needed", "can't find token from msal cache",
        )
        if not interactive and any(marker in diagnostic for marker in authentication_markers):
            raise AuthenticationRequired("Azure CLI requires a new sign-in for this read.") from None
        raise SetupError(
            f"The command failed (exit code {result.returncode}). "
            "Check your installation, sign-in, permissions, and network access, then rerun setup."
        )
    return result.stdout or ""


class AzureCLI:
    def __init__(self, executable: str):
        self.command = [executable]
        if platform.system() == "Windows" and Path(executable).suffix.lower() in {".cmd", ".bat"}:
            # Launch the bundled interpreter, not cmd.exe, so response-derived arguments
            # (including pagination URLs) cannot be interpreted as shell commands.
            candidates = [
                Path(executable).parent.parent / "python.exe",
                Path(executable).parent / "python.exe",
            ]
            python = next((path for path in candidates if path.is_file()), None)
            if python is None:
                raise SetupError("Cannot locate Azure CLI's Python interpreter. Repair the Azure CLI installation.")
            self.command = [str(python), "-IBm", "azure.cli"]

    def json(self, arguments: list[str]) -> object:
        output = run_process(self.command + arguments + ["--output", "json", "--only-show-errors"])
        try:
            return json.loads(output)
        except json.JSONDecodeError:
            raise SetupError("Azure CLI returned an invalid response. Update or repair Azure CLI and rerun setup.") from None

    def login(self, tenant_id: str | None = None) -> None:
        arguments = ["login", "--use-device-code", "--allow-no-subscriptions", "--output", "none"]
        if tenant_id:
            arguments += ["--tenant", tenant_id]
        environment = dict(
            os.environ, AZURE_CORE_LOGIN_EXPERIENCE_V2="off",
            AZURE_CORE_ENABLE_BROKER_ON_WINDOWS="false",
        )
        run_process(self.command + arguments, interactive=True, timeout=600, environment=environment)


def ensure_azure_cli() -> AzureCLI:
    executable = prepare_cli_path()
    if not executable:
        system = platform.system()
        if system == "Windows":
            installer = shutil.which("winget")
            if not installer:
                raise SetupError(
                    "Azure CLI and WinGet were not found. Install Azure CLI using Microsoft's "
                    "Windows installer, reopen the terminal, and rerun setup."
                )
            commands = [[installer, "install", "--exact", "--id", "Microsoft.AzureCLI", "--source", "winget"]]
        elif system == "Darwin":
            installer = shutil.which("brew")
            if not installer:
                raise SetupError("Azure CLI and Homebrew were not found. Install them and rerun setup.")
            commands = [[installer, "update"], [installer, "install", "azure-cli"]]
        else:
            raise SetupError(
                "Azure CLI was not found. Automatic installation supports Windows (WinGet) "
                "and macOS (Homebrew). Install Azure CLI using Microsoft's instructions "
                "for your Linux distribution, then rerun setup."
            )
        emit("Azure CLI is not installed. Setup proposes these local installation commands:", "warning")
        for command in commands:
            print("  " + " ".join(command))
        emit("Installation changes your computer and may request administrator permission.", "warning")
        consent = input("Install Azure CLI now? [y/N]: ").strip().casefold()
        if consent not in {"y", "yes"}:
            raise SetupError("Installation was declined. No installer was run; setup cannot continue without Azure CLI.")
        for command in commands:
            run_process(command, interactive=True, timeout=1200)
        executable = prepare_cli_path()
        if not executable:
            raise SetupError("Azure CLI is still unavailable. Reopen the terminal and rerun setup.")
    cli = AzureCLI(executable)
    version = cli.json(["version"])
    if not isinstance(version, dict) or not isinstance(version.get("azure-cli"), str):
        raise SetupError("Azure CLI could not be verified. Repair its installation and rerun setup.")
    emit("Azure CLI is available.", "success")
    return cli
