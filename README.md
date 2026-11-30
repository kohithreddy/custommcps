# Custom MCP Servers

A collection of custom Model Context Protocol (MCP) servers for AI agents and
assistants. Each server has its own source code, tool descriptions, installation
instructions, and client configuration.

## Server catalog

| Server | Purpose | Transport | Setup |
| --- | --- | --- | --- |
| [MDPMCP](Managed%20DevOps%20Pool%20MCP/README.md) | Read-only access to Azure Managed DevOps Pools provisioning logs in Blob Storage | Local stdio | [Installation and guided setup](Managed%20DevOps%20Pool%20MCP/README.md#install-and-run-guided-setup-powershell) |

## MDPMCP preview

Simulated walkthrough with fictional data, not a live recording or actual client
screenshot. [See both setup and tool-usage GIFs and still images](Managed%20DevOps%20Pool%20MCP/README.md#visual-walkthroughs).

![Simulated MDPMCP workflow: check access, browse folders, inspect metadata, and read a bounded provisioning log chunk.](Managed%20DevOps%20Pool%20MCP/assets/mdpmcp-usage.gif)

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
