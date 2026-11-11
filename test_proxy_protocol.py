"""Real TCP adapter regressions plus the complete existing HTTP contract suite."""

import asyncio
import importlib
import socket
import struct
import unittest
from unittest.mock import Mock, patch

from test_http import AUTH, BASE, HTTP_AVAILABLE, multipart
from test_http import HttpTests as _HttpTests


def header(command=0x21, family=0x11, payload=None):
    if payload is None:
        if family == 0x11:
            payload = (
                socket.inet_pton(socket.AF_INET, "203.0.113.9")
                + socket.inet_pton(socket.AF_INET, "127.0.0.1")
                + struct.pack("!HH", 12345, 59178)
            )
        elif family == 0x21:
            payload = (
                socket.inet_pton(socket.AF_INET6, "2001:db8::9")
                + socket.inet_pton(socket.AF_INET6, "::1")
                + struct.pack("!HH", 12345, 59178)
            )
        else:
            payload = b""
    return (
        b"\r\n\r\n\x00\r\nQUIT\n"
        + bytes((command, family))
        + struct.pack("!H", len(payload))
        + payload
    )


@unittest.skipUnless(HTTP_AVAILABLE, "Install aiohttp")
class ProxyHttpTests(_HttpTests):
    """Inherited tests now hit the enabled site: clients use ordinary HTTP;
    inherited raw socket tests use v2, including keepalive, Expect and uploads.
    """

    async def asyncSetUp(self):
        await super().asyncSetUp()
        from aiohttp import ClientSession, web

        self.proxy = importlib.import_module(
            "astrbot_plugin_astrahomework.proxy_protocol"
        )
        # Close the original TestServer. Every inherited request below instead
        # uses the production BaseSite adapter with identical parser settings.
        await self.client.close()
        self.runner = web.AppRunner(
            self.service.create_app(self.api),
            keepalive_timeout=30,
            shutdown_timeout=1,
            max_line_size=8190,
            max_field_size=8190,
            max_headers=64,
            auto_decompress=False,
            handler_cancellation=True,
        )
        await self.runner.setup()
        self.site = self.proxy.ProxyV2Site(
            self.runner, "127.0.0.1", 0, header_timeout=0.2
        )
        await self.site.start()
        self.addAsyncCleanup(self.runner.cleanup)
        self.client = ClientSession(base_url=f"http://127.0.0.1:{self.site.port}")

    async def connect(self, preface=True):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.site.port)
        self.writers.append(writer)
        if preface:
            writer.write(header())
            await writer.drain()
        return reader, writer

    async def closed(self, payload):
        reader, writer = await self.connect(preface=False)
        writer.write(payload)
        await writer.drain()
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")

    async def test_fragmented_preface_then_http_in_same_write(self):
        value = header()
        reader, writer = await self.connect(preface=False)
        for fragment in (value[:1], value[1:7], value[7:13], value[13:17]):
            writer.write(fragment)
            await writer.drain()
            await asyncio.sleep(0.005)
        writer.write(value[17:] + self.request("GET", f"{BASE}/health", AUTH))
        await writer.drain()
        self.assertEqual((await self.response(reader))[0], 200)
        self.assertFalse(self.site.pending)

    async def test_local_ipv4_ipv6_and_same_packet_auth_unchanged(self):
        for value in (header(0x20, 0x00), header(), header(family=0x21)):
            with self.subTest(preface=value):
                reader, writer = await self.connect(preface=False)
                writer.write(value + self.request("GET", f"{BASE}/health"))
                await writer.drain()
                self.assertEqual((await self.response(reader))[0], 401)
                for auth, expected in (
                    ({"Authorization": "Bearer wrong"}, 401),
                    (AUTH, 200),
                ):
                    writer.write(self.request("GET", f"{BASE}/health", auth))
                    await writer.drain()
                    self.assertEqual((await self.response(reader))[0], expected)

    async def test_prefaced_large_file_backpressure_and_expect_upload(self):
        # A slow-reading real socket exercises transport write backpressure and
        # FileResponse/sendfile through the wrapper, not just mocked callbacks.
        payload = self.pdf_bytes * 2048
        self.state.file_path("files/board.pdf").write_bytes(payload)
        reader, writer = await self.connect()
        writer.write(self.request("GET", "/share/full-key/pdf"))
        await writer.drain()
        await asyncio.sleep(0.05)
        code, _, data = await self.response(reader)
        self.assertEqual(code, 200)
        self.assertEqual(data, payload)
        body, content_type = multipart()
        writer.write(
            self.request(
                "POST",
                f"{BASE}/upload",
                {
                    **AUTH,
                    "Content-Type": content_type,
                    "Content-Length": str(len(body)),
                    "Expect": "100-continue",
                },
            )
        )
        await writer.drain()
        self.assertEqual((await self.response(reader))[0], 100)
        writer.write(body)
        await writer.drain()
        self.assertEqual((await self.response(reader))[0], 202)

    async def test_direct_http_same_port(self):
        reader, writer = await self.connect(preface=False)
        writer.write(self.request("GET", f"{BASE}/health", AUTH))
        await writer.drain()
        self.assertEqual((await self.response(reader))[0], 200)

    async def test_unsupported_or_malformed_closed_before_http(self):
        invalid = [
            header(command=0x11),
            header(command=0x22),
            header(family=0x12),
            header(family=0x31),
            header(family=0),
            header(payload=b"short"),
            header(payload=b"x" * 13),
            header(payload=b"x" * 37),
            header(0x20, 0x11),
            header(0x20, 0, b"x"),
            header(family=0x21, payload=b"x" * 35),
            b"\r\n\r\n\x00\r\nFAIL\n",
            b"\rX",
            # Reject the oversized declared length without waiting for payload.
            header()[:14] + b"\xff\xff",
        ]
        for value in invalid:
            with self.subTest(preface=value):
                await self.closed(value + self.request("GET", f"{BASE}/health", AUTH))
        self.validate.assert_not_called()

    async def test_truncated_silent_and_partial_timeout(self):
        for value in (b"", header()[:1], header()[:15], header()[:-1]):
            with self.subTest(preface=value):
                await self.closed(value)
        self.assertFalse(self.site.pending)

    async def test_incomplete_eof_and_shutdown_pending(self):
        reader, writer = await self.connect(preface=False)
        writer.write(header()[:20])
        await writer.drain()
        writer.write_eof()
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
        reader, writer = await self.connect(preface=False)
        writer.write(header()[:1])
        await writer.drain()
        await asyncio.sleep(0.01)
        self.assertTrue(self.site.pending)
        protocols = tuple(self.site.pending)
        await self.runner.cleanup()
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
        self.assertFalse(self.site.pending)
        self.assertTrue(all(p.timer is None for p in protocols))

    async def test_actual_ipv6_loopback_listener(self):
        site = self.proxy.ProxyV2Site(self.runner, "::1", 0)
        try:
            await site.start()
        except OSError as exc:
            await site.stop()
            self.skipTest(f"IPv6 loopback unavailable: {exc}")
        reader, writer = await asyncio.open_connection("::1", site.port)
        self.writers.append(writer)
        writer.write(header(family=0x21) + self.request("GET", f"{BASE}/health", AUTH))
        await writer.drain()
        self.assertEqual((await self.response(reader))[0], 200)

    async def test_nonlocal_peer_rejected_and_flow_control_lifecycle(self):
        pending, factory = set(), Mock()
        protocol = self.proxy.ProxyV2Protocol(factory, pending)
        transport = Mock()
        transport.get_extra_info.return_value = ("192.0.2.7", 45678)
        protocol.connection_made(transport)
        protocol.data_received(header() + b"GET / HTTP/1.1\r\n\r\n")
        transport.abort.assert_called_once()
        factory.assert_not_called()
        self.assertFalse(pending)
        self.assertIsNone(protocol.timer)
        protocol.connection_lost(None)
        # Same real transport handed to aiohttp, callbacks and pause state intact.
        protocol = self.proxy.ProxyV2Protocol(factory, pending)
        transport.get_extra_info.return_value = ("127.0.0.1", 45678)
        protocol.connection_made(transport)
        protocol.pause_writing()
        protocol.data_received(header() + b"HTTP bytes")
        factory.return_value.connection_made.assert_called_once_with(transport)
        factory.return_value.pause_writing.assert_called_once()
        factory.return_value.data_received.assert_called_once_with(b"HTTP bytes")
        protocol.resume_writing()
        factory.return_value.resume_writing.assert_called_once()
        self.assertEqual(
            protocol.eof_received(), factory.return_value.eof_received.return_value
        )
        protocol.connection_lost(None)
        factory.return_value.connection_lost.assert_called_once_with(None)
        self.assertFalse(pending)
        self.assertIsNone(protocol.timer)

    async def test_preface_memory_bound_large_coalesced_data(self):
        factory, pending = Mock(), set()
        protocol = self.proxy.ProxyV2Protocol(factory, pending)
        transport = Mock()
        transport.get_extra_info.return_value = ("127.0.0.1", 1)
        protocol.connection_made(transport)
        payload = b"x" * (1024 * 1024)
        protocol.data_received(header() + payload)
        self.assertEqual(len(protocol.buffer), 0)
        factory.return_value.data_received.assert_called_once_with(payload)
        protocol.connection_lost(None)

    async def test_configuration_and_production_service_selection(self):
        for value, host in (
            ("v1", "127.0.0.1"),
            (True, "127.0.0.1"),
            ("v2", "0.0.0.0"),
            ("v2", "localhost"),
        ):
            self.api.config.update(proxy_protocol_version=value, bind_host=host)
            with self.assertRaises(ValueError):
                await self.api.start()
            self.assertIsNone(self.api.http.runner)
        # Reserve/select a production port atomically using create_server's port
        # zero only in the site constructor; service config still validates ports.
        for enabled in (False, True):
            self.api.config.update(bind_host="127.0.0.1", port=59178)
            self.api.config.pop("proxy_protocol_version", None)
            if enabled:
                self.api.config["proxy_protocol_version"] = "v2"
            site_class = self.proxy.ProxyV2Site if enabled else self.service.web.TCPSite
            original = site_class.__init__

            def ephemeral(site, runner, host, port, **kwargs):
                original(site, runner, host, 0, **kwargs)

            with patch.object(site_class, "__init__", ephemeral):
                await self.api.start()
            self.assertIsInstance(self.api.http.site, site_class)
            await self.api.start()  # idempotent
            await self.api.stop()
            self.assertIsNone(self.api.http.runner)


# Do not rediscover the imported base suite in this module.
del _HttpTests

if __name__ == "__main__":
    unittest.main()
