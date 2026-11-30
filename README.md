# Custom MCP Servers

A collection of custom Model Context Protocol (MCP) servers for AI agents and
assistants. Each server has its own source code, tool descriptions, installation
instructions, and client configuration.

## Server catalog

| Server | Purpose | Transport | Setup |
| --- | --- | --- | --- |
| [MDPMCP](MDPMCP/README.md) | Read-only access to Azure Managed DevOps Pools provisioning logs in Blob Storage | Local stdio | [Installation and guided setup](MDPMCP/README.md#install-and-run-guided-setup-powershell) |

## Repository layout

Each MCP server lives in its own folder. Open that folder as your workspace and
follow its README; dependencies, authentication requirements, supported tools,
and limits are specific to that server.

MDPMCP exposes `check_storage_connection`, `list_directory`, `get_blob_metadata`,
and `read_text_blob`. Users install and run it locally with their own Azure
identity. This repository shares source code, not a hosted MCP endpoint, Azure
credentials, or access to provisioning logs.

## Licensing

No license file is currently included. Public visibility does not grant an
open-source reuse license.
