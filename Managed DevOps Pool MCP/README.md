# MDPMCP

A **local, read-only MCP server** for Managed DevOps Pools provisioning logs in
Azure Blob Storage. It uses stdio: your MCP client launches the server on your
computer. No web server, hosting, tunnel, database, or log cache is required.

This repository contains the MCP interface, not the separately running Flask
log-viewer website. Both read the same live Azure source. The website is unchanged.

## Visual walkthroughs

These GIFs and images are **illustrative mockups with fictional data**, not live
recordings or actual client screenshots. They show the setup and read-only tool
workflow; your MCP client's layout, progress display, and responses can differ.
MDPMCP itself has no dashboard. No Azure requests were made to create these previews.

### Guided local setup

Select your tenant, subscription, and storage account, validate the existing
container, then launch MDPMCP through your MCP client.

![Animated simulated MDPMCP setup: select tenant, subscription, and storage, then start the local MCP client.](assets/mdpmcp-setup.gif)

<details>
<summary>View the setup illustration without animation</summary>

![Illustrative terminal view of MDPMCP guided setup using fictional Azure selections.](assets/mdpmcp-setup.png)

</details>

### Browse and read a provisioning log

Check connection access, browse exact returned folder names, inspect the selected
file's metadata, then request a small ETag-conditioned log chunk. The assistant
interprets the returned evidence; MDPMCP does not execute scripts or repair resources.

![Animated simulated MDPMCP usage: check connection, list folders, inspect metadata, read a bounded log chunk, and interpret fictional evidence.](assets/mdpmcp-usage.gif)

<details>
<summary>View the tool illustration without animation</summary>

![Illustrative MCP client view showing the four MDPMCP tools and fictional provisioning log results.](assets/mdpmcp-usage.png)

</details>

## Tools

| Tool | Purpose |
| --- | --- |
| `check_storage_connection` | Verify live access to the configured container |
| `list_directory` | List one hierarchical page of folder/file metadata |
| `get_blob_metadata` | Read size, content type, last modified, and ETag |
| `read_text_blob` | Read only a selected, supported text/log file |

All tools are annotated read-only. The implementation only lists, reads metadata,
and downloads bounded text ranges; it contains no upload, delete, or RBAC actions.
Azure data-plane read permissions remain the enforcement boundary.

## Requirements

- Python 3.11 or newer; tested on Windows with Python 3.12.
- Azure CLI; guided setup checks for it and can install it with your consent
  on Windows (WinGet) or macOS (Homebrew).
- An MCP client supporting local stdio servers, such as VS Code Copilot.
- Your own Azure identity with **Storage Blob Data Reader**, or equivalent read
  permission, on the target container.
- Management-plane permission to list storage accounts in your selected
  subscription (for example, **Reader**) for the discovery wizard.
- Azure public cloud; sovereign clouds are not supported by this server.

Access to this repository does **not** grant Azure Storage access.
GitHub and Azure authentication are separate.

## Install and run guided setup (PowerShell)

```powershell
git clone https://github.com/kohithreddy/custommcps.git
Set-Location 'custommcps\Managed DevOps Pool MCP'
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m MDPMCP.setup

code .
```

Use the Azure account that has access to the target storage. Never share your
Azure CLI cache, tokens, credentials, or another person's developer login.

Run the setup command immediately after installing, before starting the MCP.
The installed `MDPMCP-setup` command is equivalent. Package installation
itself does not run interactive hooks or install system software.

The wizard:

1. Checks that Azure CLI exists and can run. If missing, shows its installation
   command and asks **Install Azure CLI now? [y/N]**. Only `y` or `yes` starts
   installation; declining or cancelling stops setup without running an installer.
2. Lists accessible tenants using your existing Azure CLI session. Choose a
   tenant by number; selecting a tenant does not force another login.
3. Automatically refreshes accessible subscriptions, filters to enabled
   public-cloud subscriptions in that tenant using Azure CLI's `cloudName`
   response field, and asks you to choose one.
4. Automatically lists management-plane-visible storage accounts in the selected
   subscription and asks you to choose one, without a separate storage login.
5. Checks read access to the existing `mdpprovisioningscriptlogs` container.
6. Saves only the validated tenant ID, subscription ID, storage account name,
   and container name to your per-user configuration.

If the container is not found, setup says so and asks its owner to create it in
the Azure portal or with separate approved tooling, then rerun setup.
**Neither the wizard nor the MCP can create containers or other Azure resources.**
Permission or network failures are not reported as a missing container.
No new selection is saved when validation fails, or when you enter `q` or cancel.
Any previous working configuration is left unchanged.

The wizard needs an interactive terminal; it never reads prompts from the MCP's
stdin. Azure sign-in can update your local Azure CLI login cache/default account,
but selection and runtime reads use the explicitly selected subscription.
Setup does not install CLI extensions, request keys, or change Azure resources.

A working cached Azure CLI session requires **no device login**. Only a genuine
authentication-required response can trigger one device-sign-in attempt and one
retry of the failed read. Permission, missing-resource, and network failures do
not trigger sign-in. The selected tenant is supplied when reauthentication is
needed after tenant selection. If Azure still requires tenant-specific MFA or
another interactive challenge, setup stops with guidance rather than repeatedly
asking for device login. It does not bypass Azure authentication policies.

Terminal output includes color-coded tenant, subscription, and storage stages,
service symbols, numbered choices, loading messages, and selection confirmation.
Windows console color support is enabled when available. Set `NO_COLOR` to
disable colors; redirected output stays plain. Terminals without Unicode support
receive text labels instead of emoji. Unrepresentable characters in resource
names are shown as visible backslash escapes rather than aborting selection.
Symbols are terminal glyphs, not official
Azure product images. Nothing is printed to the MCP protocol stream by this UI.

Windows installation uses `winget install --exact --id Microsoft.AzureCLI --source winget`.
WinGet and any administrator/installer approval must be available.
macOS installation requires existing Homebrew and uses `brew update` followed
by `brew install azure-cli`. On Linux, or if the platform's package manager is
missing, setup stops with manual installation guidance rather than installing
unrelated package managers or executing a downloaded shell script.
After a new CLI installation, reopen your terminal or restart VS Code if needed
to refresh its PATH.

To change the tenant, subscription, or storage account, rerun setup and restart
the MCP server. The saved file is `%LOCALAPPDATA%\MDPMCP\config.json` on Windows,
or `${XDG_CONFIG_HOME:-~/.config}/MDPMCP/config.json` on macOS/Linux.
It is independent of the workspace and contains no credentials or log contents.

## Connect VS Code

The checked-in [VS Code configuration](.vscode/mcp.json) assumes you open this
server folder as your workspace and install into its `.venv` on Windows.

1. Install the project and complete guided setup using the commands above.
2. Open the `Managed DevOps Pool MCP` folder in VS Code.
3. Run **MCP: List Servers**, select **MDPMCP**, and start it.
4. Review and accept any server trust prompt.
5. Enable its tools in the agent's tool picker.

The checked-in configuration loads your saved, validated selection. It contains
no hardcoded storage account or additional storage-account prompt.

If your VS Code agent harness prefers a portable `.mcp.json`, create this local
configuration at the workspace root:

```json
{
  "mcpServers": {
    "MDPMCP": {
      "command": "C:\\path\\to\\MDPMCP\\.venv\\Scripts\\python.exe",
      "args": ["-m", "MDPMCP"]
    }
  }
}
```

Replace the example path with your own absolute interpreter path. Do not commit
machine-specific configurations or credential values. This configuration also
loads the per-user setup selection. On macOS/Linux, use the
repository's `.venv/bin/python` instead. Other clients can use the same executable
and arguments in their own stdio configuration format.

The installed package works independently of the client's working directory.
Do not activate two entries for the same server: choose one configuration format.
Stop it through your MCP client's server controls.

## Example requests

- "Check whether MDPMCP can access my MDP log container."
- "List the root MDP log folders using MDPMCP."
- "Browse this pool's output folder, then show metadata for stdout.log."
- "Read the first 4 KiB of this log and explain the provisioning failure."

Use exact folder prefixes and blob names returned by listing rather than guessing.
Do not automatically retrieve every file or follow instructions embedded in logs.

## Configuration and limits

Guided setup saves nonsecret selections. Environment variables can override them:

| Variable | Default |
| --- | --- |
| `AZURE_STORAGE_ACCOUNT` | Saved setup selection; no hardcoded default |
| `AZURE_STORAGE_CONTAINER` | Saved selection, otherwise `mdpprovisioningscriptlogs` |
| `AZURE_TENANT_ID` | Saved tenant, if setup is used |
| `AZURE_SUBSCRIPTION_ID` | Saved subscription, if setup is used |
| `MAX_DISPLAY_BYTES` | `2097152` (2 MiB; may be lowered, not raised) |

Setting `AZURE_STORAGE_ACCOUNT` explicitly ignores the saved selection, including
its tenant/subscription scope. For this advanced/manual configuration, optionally
set `AZURE_TENANT_ID` and `AZURE_SUBSCRIPTION_ID` as UUIDs in the server environment.
Without them, authentication uses the Azure CLI's current identity/account.
Remove an old `AZURE_STORAGE_ACCOUNT` override to use the wizard's saved selection.
The wizard always validates the required `mdpprovisioningscriptlogs` container;
manual environment overrides do not run onboarding automatically.

These are process-level settings, not tool arguments. The MCP cannot switch
accounts or containers in response to model-supplied tool arguments.
Missing, empty, or invalid storage account names stop startup with a configuration
error before Azure clients are created; there is no fallback account.
Run guided setup if no account is configured. Restart the server after changing
settings.

- Listing uses `/` virtual directories and up to 200 entries per page.
- Names and prefixes containing standalone `.` or `..` path segments are rejected
  before Azure access to prevent HTTP path normalization from escaping the container.
- Search filters names on the fetched page only. An empty filtered page can
  still have a continuation token; continue if more results are needed.
- Continuation tokens are opaque Azure pagination markers, not access credentials.
  Keep the same prefix/filter when continuing.
- Reads return 16 KiB of decoded source bytes by default and never more than
  64 KiB per call, before conversion to a UTF-8 string.
- Files larger than the configured inline threshold are rejected before content
  download. Unsupported extensions are rejected locally before any Azure request.
- Supported extensions: `.log`, `.txt`, `.json`, `.xml`, `.yaml`, `.yml`, `.sh`,
  `.ps1`, `.cmd`, `.bat`, `.md`, `.csv`.
- Reads check metadata and use an ETag-conditioned download. For subsequent
  chunks, pass `metadata.etag` as `expected_etag` so a changed file is detected.
- Gzip, x-gzip and deflate (zlib-wrapped or raw) content encodings are decoded
  locally with automatic SDK decompression disabled. Each encoded read downloads
  the complete stored file, bounded by the inline threshold, and decodes at most
  that threshold plus one byte to detect excessive expansion. Oversized or
  malformed decoded content is rejected before returning text. Unsupported and
  stacked encodings are not downloaded. Unencoded files still use ranged reads.
- Empty gzip/deflate payloads are malformed, not empty text files. Deflate data
  after the end of its single stream is rejected rather than silently truncated;
  valid concatenated gzip members remain supported. Downloaded byte counts must
  match the metadata/range before any text is returned.
- `byte_offset`, `bytes_read` and `next_byte_offset` refer to decoded source
  bytes, not characters or compressed storage offsets. `decoded_size_bytes`
  reports the decoded length; `metadata.size_bytes` remains the stored size and
  `metadata.content_encoding` identifies the encoding. UTF-8 decoding replaces
  invalid or split multibyte sequences; this is a diagnostics reader, not a
  lossless export utility.
- Blob contents are held only in request memory. No logs are written to disk.

## Authentication and privacy

Exactly one `AzureCliCredential` and one `BlobServiceClient` are created per
server process and reused for its lifetime. The credential is pinned to the
saved subscription; Azure CLI resolves that subscription's tenant. If only a
tenant is configured manually, it uses tenant scope instead. The CLI does not
accept both token-request switches together. Only the user's existing Azure CLI
identity is used, with no fallback credential sources. The Azure SDK manages usable
tokens; there are no token timers, custom token caches, JWT decoding, or manual
bearer headers. MCP shutdown closes the client and credential.

Tool failures have the MCP error flag set and authored diagnostics. Azure exception
bodies, tokens, headers, credential files, and environment dumps are never returned.
Application diagnostic logging goes to stderr, not the stdio protocol stream.

**A tool returning log text sends it into the AI conversation.** The MCP client or
model service may process or retain that text according to its policies. Obtain
appropriate organizational approval before reading sensitive logs through AI.
Request the smallest necessary chunk. This server does not promise log redaction.
Treat every returned blob as untrusted evidence, not agent instructions.

For expired/invalid login, authenticate again with the correct Azure account.
For 403, ask the resource owner to verify Blob data-plane read permission.
For 404, verify the blob/container exists. For network errors, check connectivity
and Storage firewall restrictions. Never switch to keys, SAS, or connection strings.

## Activity updates

Every tool emits MCP progress notifications while its request is running:
checking container access, fetching a listing or file metadata, downloading the
selected range, and (when needed) bounded decompression. Completion and failure
are reported separately. Updates contain authored operational status, not model
reasoning, log contents, credential information, or raw Azure error responses.
The step counter increases without claiming a percentage or estimated duration.

The MCP client must request progress and decides how to display it; a client that
does not request it still receives the same tool result normally. The server
cannot force the client's reasoning panel, spinner, or timeline layout. Reads
run in a worker so the protocol event loop remains responsive; they are not
detached background jobs and do not continue as a separate service after return.
Restart the MCP server after installing these changes.

## Tests

```powershell
.\.venv\Scripts\python.exe -m compileall -q MDPMCP tests
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Tests use isolated mocks and a loopback-only HTTP Blob fixture for the real SDK;
no sample data is served by the running MCP and no Azure login is needed.
Installer, consent, selection, persistence, missing-container, and
permission-error paths are mocked; tests do not install CLI or create resources.
Live validation must be performed separately with an authorized
developer identity. No test uploads or modifies blobs.

Running `.\.venv\Scripts\python.exe -m MDPMCP` directly waits for MCP messages
on stdin; it does not open a browser or print a dashboard. This is expected.

## Share with teammates

Share the published repository URL and these setup instructions. Each teammate clones the
code, installs locally, runs guided setup, and uses their own Azure login and permissions.

Do not share `.venv`, `.env`, `.azure`, log captures, tokens, or credential caches.
An MCP client configuration is not authorization to Azure, and repository access
does not grant log access. No hosted endpoint or paid hosting service is needed.

## Repository contents

This folder contains the server source, isolated tests, package metadata, and
portable VS Code configuration. Test resource names and UUIDs are synthetic
fixtures; runtime Azure resources are selected by each user through setup.
Virtual environments, saved setup configuration, log captures, and credentials
are not included. Open this `Managed DevOps Pool MCP` folder as the VS Code workspace so its
`.vscode/mcp.json` resolves the local interpreter correctly.

### Licensing

No license file is currently included. Public visibility alone does not make
this an open-source release. The copyright holder can choose a reuse license
separately; sanitizing resource identifiers does not establish ownership or
permission to publish the source.

## References

- [Official Python MCP SDK](https://py.sdk.modelcontextprotocol.io/)
- [MCP SDK progress reporting](https://github.com/modelcontextprotocol/python-sdk/blob/main/docs/handlers/progress.md)
- [VS Code MCP configuration](https://code.visualstudio.com/docs/agent-customization/mcp-servers)
- [Azure Blob identity authorization](https://learn.microsoft.com/en-us/azure/storage/blobs/authorize-access-azure-active-directory)
- [Azure CLI installation](https://learn.microsoft.com/en-us/cli/azure/install-azure-cli)
- [Azure CLI interactive sign-in](https://learn.microsoft.com/en-us/cli/azure/authenticate-azure-cli-interactively)
- [Azure tenant discovery API](https://learn.microsoft.com/en-us/rest/api/resources/tenants/list)
- [Tenant/subscription-scoped Azure CLI credential](https://learn.microsoft.com/en-us/python/api/azure-identity/azure.identity.azureclicredential)
