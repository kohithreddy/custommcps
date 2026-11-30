"""Interactive installation-time onboarding, separate from the stdio MCP transport."""

import logging
import sys
from collections.abc import Callable
from functools import partial
from typing import TypeVar
from urllib.parse import urlsplit

from azure.core.exceptions import AzureError, ClientAuthenticationError, ResourceNotFoundError
from pydantic import BaseModel, Field, ValidationError

from .azure_cli import AuthenticationRequired, AzureCLI, SetupError, ensure_azure_cli
from .configuration import save_configuration
from .storage import BlobStore, Settings
from .terminal import Style, emit

CONTAINER = "mdpprovisioningscriptlogs"
TENANTS_URL = "https://management.azure.com/tenants?api-version=2022-12-01"
UUID_PATTERN = r"^[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$"
Result = TypeVar("Result")
AUTHENTICATION_GUIDANCE = (
    "Azure still requires interactive authentication or tenant-specific MFA. "
    "Sign in again for the selected tenant outside setup, then retry. "
    "Setup will not repeat device-login prompts. No new configuration was saved."
)


class AzureSession:
    def __init__(self, cli: AzureCLI):
        self.cli = cli
        self.sign_in_attempted = False

    def read(self, operation: Callable[[], Result], tenant_id: str | None = None) -> Result:
        try:
            return operation()
        except AuthenticationRequired:
            if self.sign_in_attempted:
                raise SetupError(AUTHENTICATION_GUIDANCE) from None
        emit("Azure requires authentication for this read. Complete one device sign-in to continue.", "warning")
        self.sign_in_attempted = True
        self.cli.login(tenant_id)
        try:
            return operation()
        except AuthenticationRequired:
            raise SetupError(AUTHENTICATION_GUIDANCE) from None


class Tenant(BaseModel):
    tenant_id: str = Field(alias="tenantId", pattern=UUID_PATTERN)
    display_name: str | None = Field(default=None, alias="displayName")
    default_domain: str | None = Field(default=None, alias="defaultDomain")


class TenantPage(BaseModel):
    value: list[Tenant]
    next_link: str | None = Field(default=None, alias="nextLink")


class Subscription(BaseModel):
    subscription_id: str = Field(alias="id", pattern=UUID_PATTERN)
    tenant_id: str = Field(alias="tenantId", pattern=UUID_PATTERN)
    name: str
    state: str
    cloud_name: str = Field(alias="cloudName")


class StorageAccount(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9]{3,24}$")
    resource_group: str = Field(alias="resourceGroup")


def select(
    label: str, options: list[tuple[str, str]], *, service: Style = "tenant", step: int = 1,
) -> str:
    if not options:
        raise SetupError(f"No {label.lower()} are available to this Azure identity. Check access and rerun setup.")
    print()
    emit(f"[{step}/3] Select {label} (enter q to cancel)", service)
    for index, (_, description) in enumerate(options, 1):
        description = "".join(character for character in description if character.isprintable())
        emit(f"  {index}. {description}", service)
    while True:
        answer = input("Selection: ").strip()
        if answer.casefold() == "q":
            raise SetupError("Setup was cancelled. No new configuration was saved.")
        try:
            index = int(answer)
        except ValueError:
            index = 0
        if 1 <= index <= len(options):
            description = "".join(character for character in options[index - 1][1] if character.isprintable())
            emit(f"Selected: {description}", "success")
            return options[index - 1][0]
        emit(f"Enter a number from 1 to {len(options)}, or q to cancel.", "warning")


def list_tenants(cli: AzureCLI) -> list[Tenant]:
    tenants: dict[str, Tenant] = {}
    visited: set[str] = set()
    url: str | None = TENANTS_URL
    while url:
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https" or parsed.netloc != "management.azure.com"
            or parsed.path != "/tenants" or parsed.fragment or url in visited
        ):
            raise SetupError("Azure returned an invalid tenant pagination link. Setup stopped.")
        visited.add(url)
        page = TenantPage.model_validate(cli.json(["rest", "--method", "get", "--url", url]))
        tenants.update((tenant.tenant_id, tenant) for tenant in page.value)
        url = page.next_link
    return list(tenants.values())


def validate_container(settings: Settings) -> None:
    store = BlobStore(settings)
    try:
        store.check_connection()
    except AzureError as error:
        status = getattr(error, "status_code", None)
        if isinstance(error, ResourceNotFoundError) or status == 404:
            raise SetupError(
                f"No blob container named '{CONTAINER}' was found in storage account "
                f"'{settings.account}'. Ask the storage account owner to create it using "
                "the Azure portal or separate approved tooling, then rerun setup. "
                "This MCP cannot create containers. No new configuration was saved."
            ) from None
        if status == 403:
            raise SetupError(
                "Access to the container was denied. Verify Storage Blob Data Reader permission "
                "and storage firewall access, then rerun setup. This does not mean the container is missing."
            ) from None
        if isinstance(error, ClientAuthenticationError) or status == 401:
            raise AuthenticationRequired("Azure sign-in is unavailable or invalid for the selected container.") from None
        raise SetupError(
            "Container validation failed. Check network access and Azure service availability, then rerun setup."
        ) from None
    finally:
        store.close()


def run_setup() -> None:
    logging.getLogger("azure").setLevel(logging.CRITICAL)
    emit("MDPMCP | Guided Azure setup", "info")
    emit("Tenant > Subscription > Storage account | Read-only Azure access", "info")
    cli = ensure_azure_cli()
    cloud = cli.json(["cloud", "show"])
    if not isinstance(cloud, dict) or cloud.get("name") != "AzureCloud":
        raise SetupError("This MCP supports Azure public cloud only. Select AzureCloud in Azure CLI and rerun setup.")
    session = AzureSession(cli)
    emit("Loading accessible tenants using your existing Azure CLI session...", "tenant")
    tenants = session.read(partial(list_tenants, cli))
    tenant_id = select("tenants", [
        (tenant.tenant_id, f"{tenant.display_name or tenant.default_domain or 'Tenant'} ({tenant.tenant_id})")
        for tenant in tenants
    ])
    emit("Refreshing accessible subscriptions and filtering to the selected tenant...", "subscription")
    raw_subscriptions = session.read(
        partial(cli.json, ["account", "list", "--all", "--refresh"]), tenant_id,
    )
    if not isinstance(raw_subscriptions, list):
        raise SetupError("Azure CLI returned an invalid subscription list. Setup stopped.")
    subscriptions = [Subscription.model_validate(item) for item in raw_subscriptions]
    subscription_id = select("subscriptions in the selected tenant", [
        (subscription.subscription_id, f"{subscription.name} ({subscription.subscription_id})")
        for subscription in subscriptions
        if subscription.tenant_id.casefold() == tenant_id.casefold() and subscription.state == "Enabled"
        and subscription.subscription_id.casefold() != tenant_id.casefold()
        and subscription.cloud_name == "AzureCloud"
    ], service="subscription", step=2)
    emit("Loading accessible storage accounts in the selected subscription...", "storage")
    raw_accounts = session.read(
        partial(cli.json, ["storage", "account", "list", "--subscription", subscription_id]), tenant_id,
    )
    if not isinstance(raw_accounts, list):
        raise SetupError("Azure CLI returned an invalid storage account list. Setup stopped.")
    accounts = [StorageAccount.model_validate(item) for item in raw_accounts]
    account = select("storage accounts in the selected subscription", [
        (item.name, f"{item.name} (resource group: {item.resource_group})") for item in accounts
    ], service="storage", step=3)
    settings = Settings(
        account=account, container=CONTAINER, tenant_id=tenant_id, subscription_id=subscription_id,
    )
    emit(f"Checking read access to the existing '{CONTAINER}' container...", "storage")
    session.read(partial(validate_container, settings), tenant_id)
    path = save_configuration({
        "account": account, "container": CONTAINER,
        "tenant_id": tenant_id, "subscription_id": subscription_id,
    })
    emit(f"Setup complete. Nonsecret selections saved to {path}.", "success")
    emit("Restart your MCP client or local log viewer to use this selection.", "info")


def main() -> None:
    if not sys.stdin.isatty():
        print("Setup needs an interactive terminal. Run python -m MDPMCP.setup there.", file=sys.stderr)
        raise SystemExit(1)
    try:
        run_setup()
    except (EOFError, KeyboardInterrupt):
        emit("Setup cancelled. No new configuration was saved.", "warning", stream=sys.stderr)
        raise SystemExit(1) from None
    except ValidationError:
        emit("Azure returned an invalid selection response. No new configuration was saved.", "error", stream=sys.stderr)
        raise SystemExit(1) from None
    except (SetupError, ValueError) as error:
        emit(f"Setup stopped: {error}", "error", stream=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
