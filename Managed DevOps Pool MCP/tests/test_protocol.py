import asyncio
import os
import unittest
from unittest.mock import MagicMock, patch

from azure.core.exceptions import (
    ClientAuthenticationError, HttpResponseError, ResourceNotFoundError,
    ServiceRequestError,
)
from mcp import Client

from MDPMCP import server
from MDPMCP.storage import BlobMetadata, BlobStore, ConnectionResult, DirectoryResult, ReadError, TextResult


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        environment_patch = patch.dict(os.environ, {"AZURE_STORAGE_ACCOUNT": "mylogs123"})
        environment_patch.start()
        self.addCleanup(environment_patch.stop)
        configuration_patch = patch("MDPMCP.storage.load_configuration", return_value={})
        configuration_patch.start()
        self.addCleanup(configuration_patch.stop)
        self.store = MagicMock(spec=BlobStore)
        self.store.check_connection.return_value = ConnectionResult(
            storage_account="mylogs123", container="mdpprovisioningscriptlogs",
            checked_at="2026-10-14T00:00:00+00:00",
        )
        self.store.list_directory.return_value = DirectoryResult(
            storage_account="mylogs123", container="mdpprovisioningscriptlogs",
            prefix="", folders=[], files=[], entries_scanned=0,
            continuation_token=None, refreshed_at="2026-10-14T00:00:00+00:00",
        )
        self.store.get_metadata.return_value = BlobMetadata(
            name="stdout.log", size_bytes=8, content_type="text/plain",
            last_modified=None, etag='"test"',
        )

    async def test_discovery_schema_lifecycle_and_structured_results(self):
        with patch.object(server, "BlobStore", return_value=self.store) as factory:
            async with Client(server.mcp) as client:
                tools = (await client.list_tools()).tools
                self.assertEqual({tool.name for tool in tools}, {
                    "check_storage_connection", "list_directory",
                    "get_blob_metadata", "read_text_blob",
                })
                for tool in tools:
                    self.assertTrue(tool.annotations.read_only_hint)
                    self.assertFalse(tool.annotations.destructive_hint)
                    self.assertNotIn("ctx", tool.input_schema["properties"])
                result = await client.call_tool("check_storage_connection", {})
                self.assertFalse(result.is_error)
                self.assertEqual(result.structured_content["status"], "connected")
                result = await client.call_tool("list_directory", {})
                self.assertEqual(result.structured_content["files"], [])
                result = await client.call_tool("get_blob_metadata", {"name": "stdout.log"})
                self.assertEqual(result.structured_content["size_bytes"], 8)
                factory.assert_called_once()
                self.assertEqual(factory.call_args.args[0].account, "mylogs123")
            self.store.close.assert_called_once()

    async def test_missing_account_fails_before_creating_azure_clients(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(server, "BlobStore") as factory:
            with self.assertRaisesRegex(ValueError, "AZURE_STORAGE_ACCOUNT is required"):
                async with server.lifespan(server.mcp):
                    self.fail("A storage account must be configured before startup.")
            factory.assert_not_called()

    async def test_text_result_exposes_decoded_offsets_and_stored_metadata(self):
        self.store.read_text.return_value = TextResult(
            metadata=BlobMetadata(
                name="stdout.log", size_bytes=32, content_type="text/plain",
                last_modified=None, etag='"test"', content_encoding="gzip",
            ),
            text="chunk", byte_offset=100, bytes_read=5, next_byte_offset=105,
            decoded_size_bytes=200,
        )
        with patch.object(server, "BlobStore", return_value=self.store):
            async with Client(server.mcp) as client:
                result = await client.call_tool(
                    "read_text_blob", {"name": "stdout.log", "byte_offset": 100, "max_bytes": 5},
                )
                self.assertFalse(result.is_error)
                self.assertEqual(result.structured_content["next_byte_offset"], 105)
                self.assertEqual(result.structured_content["decoded_size_bytes"], 200)
                self.assertIn("Decoded", result.structured_content["offset_basis"])
                self.assertEqual(result.structured_content["metadata"]["size_bytes"], 32)
                self.assertEqual(result.structured_content["metadata"]["content_encoding"], "gzip")

    async def test_saved_setup_is_loaded_and_scoped_without_environment_overrides(self):
        selection = {
            "account": "mylogs123", "container": "mdpprovisioningscriptlogs",
            "tenant_id": "11111111-1111-1111-1111-111111111111",
            "subscription_id": "22222222-2222-2222-2222-222222222222",
        }
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("MDPMCP.storage.load_configuration", return_value=selection),
            patch.object(server, "BlobStore", return_value=self.store) as factory,
        ):
            async with Client(server.mcp) as client:
                result = await client.call_tool("check_storage_connection", {})
                self.assertFalse(result.is_error)
                self.assertEqual(result.structured_content["storage_account"], selection["account"])
                settings = factory.call_args.args[0]
                self.assertEqual(settings.tenant_id, selection["tenant_id"])
                self.assertEqual(settings.subscription_id, selection["subscription_id"])
        self.store.close.assert_called_once()

    async def test_invalid_parameters_do_not_reach_storage(self):
        with patch.object(server, "BlobStore", return_value=self.store):
            async with Client(server.mcp) as client:
                for arguments in [
                    {"name": "stdout.log", "max_bytes": 65537},
                    {"name": "stdout.log", "byte_offset": -1},
                    {"name": ""},
                ]:
                    result = await client.call_tool("read_text_blob", arguments)
                    self.assertTrue(result.is_error)
                result = await client.call_tool("list_directory", {"page_size": 201})
                self.assertTrue(result.is_error)
        self.store.read_text.assert_not_called()
        self.store.list_directory.assert_not_called()

    async def test_progress_is_streamed_from_worker_before_the_result(self):
        updates = []
        completed = asyncio.Event()

        async def collect(progress, total, message):
            updates.append((progress, total, message))
            if message == "Read complete.":
                completed.set()

        def read(name, offset, maximum, etag, *, progress):
            progress("Fetching metadata.")
            self.assertIn("Fetching metadata.", [update[2] for update in updates])
            progress("Downloading the requested byte range.")
            return TextResult(
                metadata=self.store.get_metadata.return_value, text="log text",
                byte_offset=0, bytes_read=8, next_byte_offset=None, decoded_size_bytes=8,
            )

        self.store.read_text.side_effect = read
        with patch.object(server, "BlobStore", return_value=self.store):
            async with Client(server.mcp) as client:
                result = await client.call_tool(
                    "read_text_blob", {"name": "stdout.log"}, progress_callback=collect,
                )
                await asyncio.wait_for(completed.wait(), timeout=2)
        self.assertFalse(result.is_error)
        self.assertEqual([update[0] for update in updates], [1, 2, 3, 4])
        self.assertTrue(all(update[1] is None for update in updates))
        self.assertNotIn("log text", " ".join(update[2] for update in updates))

    async def test_all_metadata_tools_report_start_and_completion(self):
        with patch.object(server, "BlobStore", return_value=self.store):
            async with Client(server.mcp) as client:
                for name, arguments in (
                    ("check_storage_connection", {}), ("list_directory", {}),
                    ("get_blob_metadata", {"name": "stdout.log"}),
                ):
                    updates = []
                    completed = asyncio.Event()

                    async def collect(progress, total, message):
                        updates.append((progress, total, message))
                        if message == "Read complete.":
                            completed.set()

                    result = await client.call_tool(name, arguments, progress_callback=collect)
                    await asyncio.wait_for(completed.wait(), timeout=2)
                    self.assertFalse(result.is_error)
                    self.assertEqual([update[0] for update in updates], [1, 2])
                    self.assertEqual(updates[-1][2], "Read complete.")

    async def test_failed_progress_never_reports_success_or_exception_details(self):
        for error in (ReadError("This file is too large."), ServiceRequestError("secret-marker")):
            with self.subTest(error=type(error).__name__):
                updates = []
                completed = asyncio.Event()

                async def collect(progress, total, message):
                    updates.append(message)
                    if "failed" in message:
                        completed.set()

                self.store.check_connection.side_effect = error
                with patch.object(server, "BlobStore", return_value=self.store):
                    async with Client(server.mcp) as client:
                        result = await client.call_tool(
                            "check_storage_connection", {}, progress_callback=collect,
                        )
                        await asyncio.wait_for(completed.wait(), timeout=2)
                self.assertTrue(result.is_error)
                self.assertNotIn("Read complete.", updates)
                self.assertNotIn("secret-marker", " ".join(updates))

    async def test_azure_errors_are_flagged_and_sanitized(self):
        forbidden = HttpResponseError("secret-marker")
        forbidden.status_code = 403
        changed = HttpResponseError("secret-marker")
        changed.status_code = 412
        cases = [
            (ClientAuthenticationError("secret-marker"), "az login"),
            (forbidden, "Storage Blob Data Reader"),
            (ResourceNotFoundError("secret-marker"), "not found"),
            (ServiceRequestError("secret-marker"), "unreachable"),
            (changed, "changed"),
        ]
        with patch.object(server, "BlobStore", return_value=self.store):
            async with Client(server.mcp) as client:
                for error, expected in cases:
                    with self.subTest(error=type(error).__name__):
                        self.store.check_connection.side_effect = error
                        result = await client.call_tool("check_storage_connection", {})
                        self.assertTrue(result.is_error)
                        text = " ".join(block.text for block in result.content if block.type == "text")
                        self.assertIn(expected, text)
                        self.assertNotIn("secret-marker", text)
                        self.assertIsNone(result.structured_content)


if __name__ == "__main__":
    unittest.main()
