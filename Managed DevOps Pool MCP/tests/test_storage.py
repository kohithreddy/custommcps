import gzip
import json
import os
import unittest
import zlib
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from azure.core import MatchConditions
from azure.storage.blob import BlobPrefix, BlobProperties, ContentSettings

from MDPMCP.storage import INLINE_LIMIT, BlobStore, ReadError, Settings


class StorageTests(unittest.TestCase):
    def setUp(self):
        credential_patch = patch("MDPMCP.storage.AzureCliCredential")
        service_patch = patch("MDPMCP.storage.BlobServiceClient")
        configuration_patch = patch("MDPMCP.storage.load_configuration", return_value={})
        cli_patch = patch("MDPMCP.storage.prepare_cli_path")
        self.credential_factory = credential_patch.start()
        self.service_factory = service_patch.start()
        self.configuration = configuration_patch.start()
        cli_patch.start()
        self.addCleanup(credential_patch.stop)
        self.addCleanup(service_patch.stop)
        self.addCleanup(configuration_patch.stop)
        self.addCleanup(cli_patch.stop)
        self.store = BlobStore(Settings("testlogs123", "mdpprovisioningscriptlogs"))
        self.addCleanup(self.store.close)
        self.blob = self.store.container.get_blob_client.return_value
        self.properties = BlobProperties()
        self.properties.name = "folder/stdout.log"
        self.properties.size = 8
        self.properties.etag = '"original"'
        self.properties.last_modified = datetime.now(timezone.utc)
        self.properties.content_settings = ContentSettings(content_type="text/plain")
        self.blob.get_blob_properties.return_value = self.properties

    def test_clients_created_once_and_reused(self):
        self.store.check_connection()
        self.store.get_metadata("folder/stdout.log")
        self.credential_factory.assert_called_once()
        self.service_factory.assert_called_once()
        self.credential_factory.assert_called_once_with(
            tenant_id="", subscription=None, process_timeout=15,
        )
        self.assertIs(self.service_factory.call_args.kwargs["credential"], self.store.credential)
        self.store.close()
        self.store.service.close.assert_called_once()
        self.store.credential.close.assert_called_once()

    def test_directory_pagination_filter_and_no_downloads(self):
        folder = MagicMock(spec=BlobPrefix)
        folder.name = "pool/Output/"
        pages = MagicMock()
        pages.__next__.return_value = iter([folder, self.properties])
        pages.continuation_token = "next-page"
        self.store.container.walk_blobs.return_value.by_page.return_value = pages
        result = self.store.list_directory("pool", "previous-page", 2, "OUTPUT")
        self.assertEqual(result.entries_scanned, 2)
        self.assertEqual(result.folders[0].prefix, "pool/Output/")
        self.assertEqual(result.files, [])
        self.assertEqual(result.continuation_token, "next-page")
        self.store.container.walk_blobs.assert_called_once_with(
            name_starts_with="pool/", delimiter="/", results_per_page=2,
        )
        self.store.container.walk_blobs.return_value.by_page.assert_called_once_with(
            continuation_token="previous-page",
        )
        self.store.container.get_blob_client.assert_not_called()

    def test_range_read_is_bounded_and_etag_conditioned(self):
        self.blob.download_blob.return_value.readall.return_value = b"line"
        result = self.store.read_text("folder/stdout.log", 0, 4, None)
        self.assertEqual(result.text, "line")
        self.assertEqual(result.bytes_read, 4)
        self.assertEqual(result.next_byte_offset, 4)
        self.blob.download_blob.assert_called_once_with(
            offset=0, length=4, etag='"original"',
            match_condition=MatchConditions.IfNotModified, decompress=False,
        )
        self.assertEqual(result.decoded_size_bytes, 8)

    def test_dot_segments_are_rejected_before_azure_access(self):
        for name in (
            ".", "..", "../private/secrets.txt", "/../private/secrets.txt",
            "pool/../../private/secrets.txt", "pool/./stdout.log",
            "pool//../stdout.log", "pool/.", "pool/..",
        ):
            with self.subTest(name=name):
                with self.assertRaisesRegex(ReadError, "dot segments"):
                    self.store.get_metadata(name)
                with self.assertRaisesRegex(ReadError, "dot segments"):
                    self.store.read_text(name, 0, 64, None)
                with self.assertRaisesRegex(ReadError, "dot segments"):
                    self.store.list_directory(name, None, 10, "")
        self.store.container.get_blob_client.assert_not_called()
        self.store.container.walk_blobs.assert_not_called()

    def test_repeated_directory_cursor_is_rejected(self):
        pages = MagicMock()
        pages.__next__.return_value = iter([])
        pages.continuation_token = "same"
        self.store.container.walk_blobs.return_value.by_page.return_value = pages
        with self.assertRaisesRegex(ReadError, "repeated continuation token"):
            self.store.list_directory("", "same", 10, "")

    def encoded_blob(self, payload, encoding):
        self.properties.size = len(payload)
        self.properties.content_settings.content_encoding = encoding
        self.blob.download_blob.return_value.readall.return_value = payload

    def test_compressed_reads_use_decoded_offsets_and_bounded_chunks(self):
        source = b"0123456789" * 100
        for encoding, compressor in (
            ("gzip", gzip.compress), ("x-gzip", gzip.compress),
            ("deflate", zlib.compress),
            ("deflate", lambda data: zlib.compress(data, wbits=-zlib.MAX_WBITS)),
        ):
            with self.subTest(encoding=encoding, compressor=compressor):
                self.blob.download_blob.reset_mock()
                payload = compressor(source)
                self.encoded_blob(payload, encoding)
                result = self.store.read_text("folder/stdout.log", 900, 64, '"original"')
                self.assertEqual(result.text, source[900:964].decode())
                self.assertEqual(result.bytes_read, 64)
                self.assertEqual(result.next_byte_offset, 964)
                self.assertEqual(result.decoded_size_bytes, len(source))
                self.assertEqual(result.metadata.size_bytes, len(payload))
                self.assertEqual(result.metadata.content_encoding, encoding)
                self.blob.download_blob.assert_called_once_with(
                    offset=0, length=len(payload), etag='"original"',
                    match_condition=MatchConditions.IfNotModified, decompress=False,
                )
                end = self.store.read_text("folder/stdout.log", 990, 64, None)
                self.assertEqual(end.text, source[990:].decode())
                self.assertIsNone(end.next_byte_offset)
                self.assertEqual(self.store.read_text("folder/stdout.log", 1000, 64, None).text, "")
                with self.assertRaisesRegex(ReadError, "exceeds"):
                    self.store.read_text("folder/stdout.log", 1001, 64, None)

    def test_expansion_is_bounded_even_for_a_large_requested_chunk(self):
        self.store.settings = Settings("testlogs123", "mdpprovisioningscriptlogs", max_display_bytes=1024)
        for encoding, compressor in (("gzip", gzip.compress), ("deflate", zlib.compress)):
            for size in (1024, 1025, 100_000):
                with self.subTest(encoding=encoding, size=size):
                    self.encoded_blob(compressor(b"x" * size), encoding)
                    if size > 1024:
                        with self.assertRaisesRegex(ReadError, "after decompression"):
                            self.store.read_text("folder/stdout.log", 0, 65536, None)
                    else:
                        self.assertEqual(
                            self.store.read_text("folder/stdout.log", 0, 65536, None).bytes_read, 1024,
                        )

    def test_malformed_encoded_reads_are_authored(self):
        for encoding, payload in (
            ("gzip", b""), ("x-gzip", b""),
            ("gzip", b"secret-marker"), ("gzip", gzip.compress(b"text")[:-4]),
            ("deflate", b"secret-marker"), ("deflate", zlib.compress(b"text")[:-2]),
            ("deflate", zlib.compress(b"text") + b"secret-marker"),
            ("deflate", zlib.compress(b"first") + zlib.compress(b"second")),
            ("deflate", zlib.compress(b"text", wbits=-zlib.MAX_WBITS) + b"secret-marker"),
        ):
            with self.subTest(encoding=encoding, payload=payload):
                self.encoded_blob(payload, encoding)
                with self.assertRaisesRegex(ReadError, "invalid or incomplete") as error:
                    self.store.read_text("folder/stdout.log", 0, 64, None)
                self.assertNotIn("secret-marker", str(error.exception))

    def test_unsupported_encodings_and_stale_compressed_etags_never_download(self):
        for encoding in ("br", "gzip, deflate"):
            with self.subTest(encoding=encoding):
                self.encoded_blob(b"test", encoding)
                with self.assertRaisesRegex(ReadError, "encoding"):
                    self.store.read_text("folder/stdout.log", 0, 64, None)
                self.blob.download_blob.assert_not_called()
        self.encoded_blob(gzip.compress(b"text"), "gzip")
        with self.assertRaisesRegex(ReadError, "changed"):
            self.store.read_text("folder/stdout.log", 0, 64, '"outdated"')
        self.blob.download_blob.assert_not_called()

    def test_empty_decoded_file_and_concatenated_gzip(self):
        self.encoded_blob(gzip.compress(b""), "gzip")
        result = self.store.read_text("folder/stdout.log", 0, 64, None)
        self.assertEqual(result.decoded_size_bytes, 0)
        self.assertIsNone(result.next_byte_offset)
        self.encoded_blob(gzip.compress(b"first") + gzip.compress(b"second"), "gzip")
        result = self.store.read_text("folder/stdout.log", 4, 64, None)
        self.assertEqual(result.text, "tsecond")
        self.assertEqual(result.decoded_size_bytes, 11)

    def test_empty_or_excessive_range_response_is_rejected(self):
        for payload in (b"", b"x", b"too long"):
            with self.subTest(payload=payload):
                self.blob.download_blob.return_value.readall.return_value = payload
                with self.assertRaisesRegex(ReadError, "invalid byte range"):
                    self.store.read_text("folder/stdout.log", 0, 4, None)

    def test_encoded_download_must_match_stored_size(self):
        self.encoded_blob(zlib.compress(b"text"), "deflate")
        self.properties.size += 1
        with self.assertRaisesRegex(ReadError, "invalid byte range"):
            self.store.read_text("folder/stdout.log", 0, 64, None)

    def test_progress_reports_only_actual_read_stages(self):
        for encoding in (None, "gzip"):
            with self.subTest(encoding=encoding):
                payload = gzip.compress(b"log text") if encoding else b"log text"
                self.encoded_blob(payload, encoding)
                updates = []
                result = self.store.read_text(
                    "folder/stdout.log", 0, 64, None, progress=updates.append,
                )
                self.assertEqual(result.text, "log text")
                self.assertIn("Fetching metadata", updates[0])
                self.assertIn("Downloading", updates[1])
                self.assertEqual(len(updates), 3 if encoding else 2)
                if encoding:
                    self.assertIn("Decompressing", updates[2])
                self.assertNotIn("log text", " ".join(updates))
        updates = []
        self.properties.size = INLINE_LIMIT + 1
        with self.assertRaises(ReadError):
            self.store.read_text("folder/stdout.log", 0, 64, None, progress=updates.append)
        self.assertEqual(len(updates), 1)

    def test_exact_inline_limit_is_allowed(self):
        self.properties.size = INLINE_LIMIT
        self.blob.download_blob.return_value.readall.return_value = b"x"
        result = self.store.read_text("folder/stdout.log", 0, 1, None)
        self.assertEqual(result.bytes_read, 1)
        self.blob.download_blob.assert_called_once()

    def test_oversized_and_unsupported_never_download(self):
        for name, size in [("folder/stdout.log", INLINE_LIMIT + 1), ("folder/page.html", 8)]:
            with self.subTest(name=name):
                self.properties.size = size
                with self.assertRaises(ReadError):
                    self.store.read_text(name, 0, 4, None)
                self.blob.download_blob.assert_not_called()

    def test_unsupported_read_avoids_metadata_requests(self):
        with self.assertRaisesRegex(ReadError, "No Azure request was made"):
            self.store.read_text("folder/page.html", 0, 64, None)
        self.store.container.get_blob_client.assert_not_called()

    def test_stale_etag_is_rejected(self):
        with self.assertRaisesRegex(ReadError, "changed"):
            self.store.read_text("folder/stdout.log", 4, 4, '"outdated"')
        self.blob.download_blob.assert_not_called()

    def test_empty_and_end_offset_do_not_download(self):
        result = self.store.read_text("folder/stdout.log", 8, 4, None)
        self.assertEqual(result.text, "")
        self.assertIsNone(result.next_byte_offset)
        self.properties.size = 0
        result = self.store.read_text("folder/stdout.log", 0, 4, None)
        self.assertEqual(result.bytes_read, 0)
        self.blob.download_blob.assert_not_called()

    def test_invalid_read_arguments_fail(self):
        for offset, maximum in [(-1, 4), (0, 0), (0, 65537), (9, 4)]:
            with self.subTest(offset=offset, maximum=maximum):
                with self.assertRaises(ReadError):
                    self.store.read_text("folder/stdout.log", offset, maximum, None)
        self.blob.download_blob.assert_not_called()

    def test_control_characters_rejected_before_azure(self):
        with self.assertRaises(ReadError):
            self.store.get_metadata("folder/\x00.log")
        self.store.container.get_blob_client.assert_not_called()

    def test_validated_environment_settings(self):
        with patch.dict(os.environ, {
            "AZURE_STORAGE_ACCOUNT": "testlogs123",
            "AZURE_STORAGE_CONTAINER": "mdpprovisioningscriptlogs",
            "MAX_DISPLAY_BYTES": "1024",
        }, clear=True):
            self.assertEqual(Settings.from_environment().max_display_bytes, 1024)
            for value in ["0", "2097153", "not-an-integer"]:
                os.environ["MAX_DISPLAY_BYTES"] = value
                with self.subTest(value=value), self.assertRaises(ValueError):
                    Settings.from_environment()
            os.environ["MAX_DISPLAY_BYTES"] = "1024"
            os.environ["AZURE_STORAGE_ACCOUNT"] = "https://arbitrary-host"
            with self.assertRaises(ValueError):
                Settings.from_environment()

    def test_storage_account_is_required(self):
        for value in [None, "", "   "]:
            with self.subTest(value=value), patch.dict(os.environ, {}, clear=True):
                if value is not None:
                    os.environ["AZURE_STORAGE_ACCOUNT"] = value
                with self.assertRaisesRegex(ValueError, "AZURE_STORAGE_ACCOUNT is required"):
                    Settings.from_environment()

    def test_selected_account_and_default_limits(self):
        with patch.dict(os.environ, {"AZURE_STORAGE_ACCOUNT": "mylogs123"}, clear=True):
            settings = Settings.from_environment()
        self.assertEqual(settings.account, "mylogs123")
        self.assertEqual(settings.container, "mdpprovisioningscriptlogs")
        self.assertEqual(settings.max_display_bytes, INLINE_LIMIT)
        store = BlobStore(settings)
        self.addCleanup(store.close)
        self.assertEqual(
            self.service_factory.call_args.args[0],
            "https://mylogs123.blob.core.windows.net",
        )

    def test_invalid_storage_account_names(self):
        for value in ["ab", "a" * 25, "MyLogs", "my-logs", " mylogs ", "https://mylogs"]:
            with self.subTest(value=value), patch.dict(
                os.environ, {"AZURE_STORAGE_ACCOUNT": value}, clear=True,
            ):
                with self.assertRaisesRegex(ValueError, "valid Azure account name"):
                    Settings.from_environment()

    def test_vscode_uses_saved_setup_instead_of_a_hardcoded_account(self):
        config_path = Path(__file__).resolve().parents[1] / ".vscode" / "mcp.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        self.assertNotIn("inputs", config)
        self.assertNotIn("env", config["servers"]["MDPMCP"])
        self.assertEqual(config["servers"]["MDPMCP"]["args"], ["-m", "MDPMCP"])

    def test_saved_selection_scopes_credentials(self):
        self.configuration.return_value = {
            "account": "mylogs123", "container": "mdpprovisioningscriptlogs",
            "tenant_id": "11111111-1111-1111-1111-111111111111",
            "subscription_id": "22222222-2222-2222-2222-222222222222",
        }
        with patch.dict(os.environ, {}, clear=True):
            settings = Settings.from_environment()
        self.assertEqual(settings.account, "mylogs123")
        store = BlobStore(settings)
        self.addCleanup(store.close)
        self.credential_factory.assert_called_with(
            tenant_id="", subscription=settings.subscription_id,
            process_timeout=15,
        )

    def test_tenant_only_configuration_uses_tenant_scope(self):
        settings = Settings(
            "mylogs123", "mdpprovisioningscriptlogs",
            tenant_id="11111111-1111-1111-1111-111111111111",
        )
        store = BlobStore(settings)
        self.addCleanup(store.close)
        self.credential_factory.assert_called_with(
            tenant_id=settings.tenant_id, subscription=None, process_timeout=15,
        )

    def test_explicit_account_ignores_saved_account_and_scope(self):
        with patch.dict(os.environ, {"AZURE_STORAGE_ACCOUNT": "manual123"}, clear=True):
            settings = Settings.from_environment()
        self.configuration.assert_not_called()
        self.assertEqual(settings.account, "manual123")
        self.assertIsNone(settings.tenant_id)
        self.assertIsNone(settings.subscription_id)

    def test_invalid_tenant_or_subscription_is_rejected(self):
        for variable in ["AZURE_TENANT_ID", "AZURE_SUBSCRIPTION_ID"]:
            with self.subTest(variable=variable), patch.dict(os.environ, {
                "AZURE_STORAGE_ACCOUNT": "mylogs123", variable: "not-a-uuid",
            }, clear=True):
                with self.assertRaisesRegex(ValueError, variable):
                    Settings.from_environment()

    def test_reader_can_supply_its_own_bounded_limit_without_changing_mcp_default(self):
        with patch.dict(os.environ, {
            "AZURE_STORAGE_ACCOUNT": "mylogs123", "MAX_DISPLAY_BYTES": str(INLINE_LIMIT + 1),
        }, clear=True):
            with self.assertRaisesRegex(ValueError, "MAX_DISPLAY_BYTES"):
                Settings.from_environment()
            self.assertEqual(
                Settings.from_environment(max_display_bytes=INLINE_LIMIT).max_display_bytes,
                INLINE_LIMIT,
            )
            with self.assertRaisesRegex(ValueError, "MAX_DISPLAY_BYTES"):
                Settings.from_environment(max_display_bytes=INLINE_LIMIT + 1)


if __name__ == "__main__":
    unittest.main()
