"""Optional, loopback-only PROXY v2 preface; HTTP remains entirely aiohttp's.

Deliberately support only canonical LOCAL/UNSPEC with no payload and PROXY
TCP/IPv4 or TCP/IPv6 with exactly the address block (no TLVs). Address bytes
are discarded: they never replace the transport peer or authorize a request.
"""

import asyncio
import ipaddress

from aiohttp import web

SIGNATURE = b"\r\n\r\n\x00\r\nQUIT\n"
HEADER_TIMEOUT = 5.0
MAX_PAYLOAD = 36


def is_loopback(address):
    try:
        return ipaddress.ip_address(address).is_loopback
    except (ValueError, TypeError):
        return False


class ProxyV2Protocol(asyncio.Protocol):
    """Keep the real transport so aiohttp's read/write flow control is intact."""

    def __init__(self, factory, pending, timeout=HEADER_TIMEOUT):
        self.factory = factory
        self.pending = pending
        self.timeout = timeout
        self.transport = None
        self.delegate = None
        self.timer = None
        self.buffer = bytearray()
        self.target = len(SIGNATURE)
        self.closed = False
        self.write_paused = False

    def connection_made(self, transport):
        self.transport = transport
        self.pending.add(self)
        self.timer = asyncio.get_running_loop().call_later(self.timeout, self.abort)

    def cancel_timer(self):
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None

    def abort(self):
        self.closed = True
        self.cancel_timer()
        self.buffer.clear()
        self.pending.discard(self)
        if self.transport is not None:
            self.transport.abort()

    def attach(self):
        self.cancel_timer()
        self.pending.discard(self)
        try:
            self.delegate = self.factory()
            self.delegate.connection_made(self.transport)
            if self.write_paused:
                self.delegate.pause_writing()
        except Exception:
            self.abort()
            raise

    def data_received(self, data):
        if self.closed:
            return
        if self.delegate is not None:
            self.delegate.data_received(data)
            return
        # Ordinary HTTP is selected immediately. Once a potential v2 signature
        # starts, mismatches fail closed rather than falling back to HTTP.
        if not self.buffer and data and data[0] != SIGNATURE[0]:
            self.attach()
            self.delegate.data_received(data)
            return
        offset = 0
        while offset < len(data):
            count = min(self.target - len(self.buffer), len(data) - offset)
            self.buffer.extend(data[offset : offset + count])
            offset += count
            if self.target == len(SIGNATURE):
                if self.buffer != SIGNATURE[: len(self.buffer)]:
                    self.abort()
                    return
                if len(self.buffer) < self.target:
                    return
                peer = self.transport.get_extra_info("peername")
                if not peer or not is_loopback(peer[0]):
                    self.abort()
                    return
                self.target = 16
            elif len(self.buffer) < self.target:
                return
            elif self.target == 16:
                command, family = self.buffer[12:14]
                length = int.from_bytes(self.buffer[14:16], "big")
                expected = {(0x20, 0x00): 0, (0x21, 0x11): 12, (0x21, 0x21): 36}.get(
                    (command, family)
                )
                if length > MAX_PAYLOAD or expected is None or length != expected:
                    self.abort()
                    return
                self.target = 16 + length
                if length:
                    continue
                self.buffer.clear()
                self.attach()
                if offset < len(data):
                    self.delegate.data_received(data[offset:])
                return
            else:
                self.buffer.clear()
                self.attach()
                if offset < len(data):
                    self.delegate.data_received(data[offset:])
                return

    def eof_received(self):
        if self.delegate is not None and not self.closed:
            return self.delegate.eof_received()
        self.abort()
        return False

    def connection_lost(self, exc):
        self.cancel_timer()
        self.pending.discard(self)
        self.buffer.clear()
        self.closed = True
        if self.delegate is not None:
            self.delegate.connection_lost(exc)
        self.transport = None

    def pause_writing(self):
        self.write_paused = True
        if self.delegate is not None:
            self.delegate.pause_writing()

    def resume_writing(self):
        self.write_paused = False
        if self.delegate is not None:
            self.delegate.resume_writing()


class ProxyV2Site(web.BaseSite):
    """A standard BaseSite with one create_server listener, no extra port.

    runner.server is aiohttp's public callable protocol factory. Only BaseSite's
    conventional _server slot is assigned; no HTTP parser internals are touched.
    Pending prefaces are not yet registered with aiohttp, so stop closes them.
    """

    def __init__(self, runner, host, port, *, header_timeout=HEADER_TIMEOUT):
        super().__init__(runner, backlog=128)
        if not is_loopback(host):
            raise ValueError(
                "PROXY v2 requires a literal loopback bind_host (127.0.0.1 or ::1)"
            )
        self.host = host
        self.port = port
        self.header_timeout = header_timeout
        self.pending = set()

    @property
    def name(self):
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host}:{self.port}"

    async def start(self):
        await super().start()
        factory = self._runner.server
        self._server = await asyncio.get_running_loop().create_server(
            lambda: ProxyV2Protocol(factory, self.pending, self.header_timeout),
            self.host,
            self.port,
            backlog=128,
        )
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self):
        await super().stop()
        if self._server is not None:
            await self._server.wait_closed()
        for protocol in tuple(self.pending):
            protocol.abort()
