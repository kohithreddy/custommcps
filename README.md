# Custom MCP Servers

[![MDPMCP tests](https://github.com/kohithreddy/custommcps/actions/workflows/mdpmcp-tests.yml/badge.svg)](https://github.com/kohithreddy/custommcps/actions/workflows/mdpmcp-tests.yml)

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

## Automated checks

[MDPMCP tests](https://github.com/kohithreddy/custommcps/actions/workflows/mdpmcp-tests.yml)
runs Python 3.12 syntax checks and isolated unit tests on standard GitHub-hosted
Linux and Windows runners. It runs when the MCP source or workflow changes on
`main` or in a pull request targeting `main`, and can also be started manually.
Tests use mocks and a loopback-only fixture; no Azure sign-in or secrets are required.
The workflow uses no artifact uploads or dependency caches. Standard hosted-runner
compute is free while this repository is public.

## Licensing

No license file is currently included. Public visibility does not grant an
open-source reuse license.
