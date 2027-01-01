"""A local proxy that puts the API key into a task run's requests, so the run
itself holds only a placeholder (`agent.credential_proxy: true`).

Each run has its own, inside its job_exec process, and it ends with the run.
Two ways in, both needing the run's token:

  - HTTPS_PROXY. A CONNECT to api.anthropic.com is answered with a
    certificate made for this run (NODE_EXTRA_CA_CERTS), so the request can be
    read and the placeholder in x-api-key replaced. Any other host is
    tunnelled untouched: gh, git, curl and Python don't know that certificate.
  - ANTHROPIC_BASE_URL, when the run already had one (the capture proxy is
    plain HTTP on this machine, which HTTPS_PROXY doesn't cover): the request
    gets the key and goes on to that address.

Only the placeholder is replaced. A request with a key of its own, or with
none, goes on as it came.

What this does not do: the run is the same macOS user as the runner, so it
can still ask the Keychain itself, and it can ignore HTTPS_PROXY. It keeps the
key out of the run's environment and files, not out of reach of a run that
goes looking for it. NotesGraph's cloud runner has the same proxy
(tools/agent-runner/src/credential-proxy.ts), with a separate user on Linux.
"""

import asyncio
import base64
import datetime
import hmac
import os
import secrets
import socket
import ssl
import tempfile
import threading
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from workflow.deploy.api_key import ENV_VAR

API_HOST = "api.anthropic.com"
API_PORT = 443
# What the run holds instead of the key. NotesGraph's runner uses the same.
PLACEHOLDER = "credential-proxy-placeholder"
CA_FILE = "proxy-ca.pem"
# The proxy's address, and the base URL the run would have had without it:
# how a process in the run knows which of its variables end with the run.
MARK = "WF_CREDENTIAL_PROXY"
MARK_BASE_URL = "WF_CREDENTIAL_PROXY_BASE_URL"

_PROXY_NAMES = ("HTTPS_PROXY", "https_proxy")
_LOOPBACK = "localhost,127.0.0.1,::1"
_HEAD_LIMIT = 256 * 1024
_START_SECONDS = 15
# About this hop, not the request.
_HOP = {b"connection", b"keep-alive", b"proxy-connection", b"proxy-authorization"}


class ProxyError(Exception):
    """The proxy can't be used for this run."""


def enabled(config: dict) -> bool:
    return (config.get("agent") or {}).get("credential_proxy") is True


def outside(env: dict) -> dict:
    """`env` for a process that outlives the run it is started from: without
    the variables that stop working when the run's proxy does."""
    env = dict(env)
    proxy = env.pop(MARK, None)
    base_url = env.pop(MARK_BASE_URL, None)
    if not proxy:
        return env
    for name in _PROXY_NAMES:
        if env.get(name) == proxy:
            del env[name]
    if env.get(ENV_VAR) == PLACEHOLDER:
        del env[ENV_VAR]
    env.pop("NODE_EXTRA_CA_CERTS", None)
    if base_url:
        env["ANTHROPIC_BASE_URL"] = base_url
    return env


def upstream_context() -> ssl.SSLContext:
    context = ssl.create_default_context()
    try:
        # Some Python builds on a Mac come without root certificates.
        import certifi
        context.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    return context


def _certificate(host: str) -> tuple:
    """(context that presents it, PEM) of a new self-signed certificate for
    `host` alone. Its private key is never kept on disk."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "wf agent credential proxy")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=90))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(
            digital_signature=True, key_cert_sign=True, crl_sign=False,
            content_commitment=False, key_encipherment=False, data_encipherment=False,
            key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256()))
    pem = cert.public_bytes(serialization.Encoding.PEM)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.set_alpn_protocols(["http/1.1"])
    # load_cert_chain only reads files.
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "cert.pem"
        path.touch(0o600)
        path.write_bytes(pem + key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption()))
        context.load_cert_chain(path)
    return context, pem


def _with_key(head: bytes, key: str, target: Optional[bytes] = None,
              host: Optional[str] = None) -> bytes:
    """A request's head with the key where the placeholder was. It asks for
    one answer per connection, so what follows the head can be passed on
    without reading where the body ends."""
    first, *headers = head[:-4].split(b"\r\n")
    if target is not None:
        method, _, version = first.split(b" ", 2)
        first = b" ".join((method, target, version))
    out = [first]
    for header in headers:
        name, _, value = header.partition(b":")
        name = name.strip().lower()
        if name in _HOP or (name == b"host" and host):
            continue
        if name == b"x-api-key" and value.strip() == PLACEHOLDER.encode():
            header = b"x-api-key: " + key.encode()
        out.append(header)
    if host:
        out.append(b"Host: " + host.encode())
    out.append(b"Connection: close")
    return b"\r\n".join(out) + b"\r\n\r\n"


async def _pump(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                break
            writer.write(data)
            await writer.drain()
        if writer.can_write_eof():
            writer.write_eof()
    except OSError:
        # One side went: the other is let go too.
        writer.close()


async def _exchange(reader, writer, upstream_reader, upstream_writer) -> None:
    """Pass one request's body up and its answer back, until either side is done."""
    async def send_body() -> bool:
        """Whether it was the run that went, and not the API that stopped
        reading: an API that refuses early has still sent its answer."""
        while True:
            data = await reader.read(65536)
            if not data:
                return True
            try:
                upstream_writer.write(data)
                await upstream_writer.drain()
            except OSError:
                return False

    up = asyncio.ensure_future(send_body())
    down = asyncio.ensure_future(_pump(upstream_reader, writer))
    try:
        await asyncio.wait({up, down}, return_when=asyncio.FIRST_COMPLETED)
        if not down.done() and not up.exception() and not up.result():
            await down
    finally:
        up.cancel()
        down.cancel()
        await asyncio.gather(up, down, return_exceptions=True)
        upstream_writer.close()


async def _refuse(writer, status: str, reason: str, extra: str = "") -> None:
    body = f"credential proxy: {reason}\n"
    writer.write((f"HTTP/1.1 {status}\r\n{extra}Content-Type: text/plain\r\n"
                  f"Content-Length: {len(body.encode())}\r\nConnection: close\r\n\r\n{body}").encode())
    await writer.drain()


class CredentialProxy:
    def __init__(self, key: str):
        self._key = key
        self._token = secrets.token_hex(24)
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._tasks: set = set()
        self._ca_path: Optional[Path] = None
        self._base_url: Optional[str] = None
        self._tls: Optional[ssl.SSLContext] = None
        self._upstream_tls: Optional[ssl.SSLContext] = None
        self.port = 0

    def start(self, job_dir: Path, env: dict) -> dict:
        """Start it for a run whose agent would have had `env`. Returns what
        that environment needs on top. Raises ProxyError when it can't."""
        if any(env.get(name) for name in _PROXY_NAMES):
            raise ProxyError("this machine already goes through an HTTPS_PROXY")
        try:
            self._tls, pem = _certificate(API_HOST)
            self._upstream_tls = upstream_context()
            own = env.get("NODE_EXTRA_CA_CERTS")
            if own:
                try:
                    pem = Path(own).read_bytes().rstrip() + b"\n" + pem
                except OSError:
                    pass  # Node ignores one it can't read, too.
            self._ca_path = Path(job_dir) / CA_FILE
            self._ca_path.write_bytes(pem)
            self._serve()
        except ProxyError:
            raise
        except Exception as e:
            raise ProxyError(f"{type(e).__name__}: {e}") from e

        url = f"http://run:{self._token}@127.0.0.1:{self.port}"
        added = {
            ENV_VAR: PLACEHOLDER,
            **{name: url for name in _PROXY_NAMES},
            "NO_PROXY": _LOOPBACK, "no_proxy": _LOOPBACK,
            "NODE_EXTRA_CA_CERTS": str(self._ca_path),
            MARK: url,
        }
        base_url = env.get("ANTHROPIC_BASE_URL") or ""
        if base_url and urlsplit(base_url).hostname != API_HOST:
            self._base_url = base_url
            added["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{self.port}/{self._token}"
            added[MARK_BASE_URL] = base_url
        return added

    def _serve(self) -> None:
        loop = self._loop = asyncio.new_event_loop()
        ready = threading.Event()
        failed: list = []

        async def listen() -> asyncio.AbstractServer:
            server = await asyncio.start_server(
                self._accept, "127.0.0.1", 0, limit=_HEAD_LIMIT)
            self.port = server.sockets[0].getsockname()[1]
            return server

        def work() -> None:
            asyncio.set_event_loop(loop)
            server = None
            try:
                server = loop.run_until_complete(listen())
                ready.set()
                loop.run_forever()
            except Exception as e:
                failed.append(e)
                ready.set()
            finally:
                if server:
                    server.close()
                for task in self._tasks:
                    task.cancel()
                loop.run_until_complete(asyncio.gather(*self._tasks, return_exceptions=True))
                loop.close()

        self._thread = threading.Thread(target=work, name="credential-proxy", daemon=True)
        self._thread.start()
        if not ready.wait(_START_SECONDS):
            raise ProxyError("it did not start in time")
        if failed:
            raise failed[0]

    def close(self) -> None:
        """Stop it. The run's token and placeholder are worth nothing after."""
        thread, self._thread = self._thread, None
        if thread:
            try:
                self._loop.call_soon_threadsafe(self._loop.stop)
            except RuntimeError:
                pass  # Already closed.
            thread.join(5)
        if self._ca_path:
            self._ca_path.unlink(missing_ok=True)
        self._key = ""

    # Everything below runs on the proxy's own thread.

    async def _accept(self, reader, writer) -> None:
        task = asyncio.current_task()
        self._tasks.add(task)
        try:
            await self._client(reader, writer)
        except (OSError, EOFError, asyncio.LimitOverrunError, ValueError):
            pass  # A connection cut short, or not HTTP: closed below.
        except asyncio.CancelledError:
            pass  # The run is over.
        finally:
            self._tasks.discard(task)
            writer.close()

    def _knows(self, token: str) -> bool:
        return hmac.compare_digest(token.encode(), self._token.encode())

    def _signed_in(self, head: bytes) -> bool:
        for header in head.split(b"\r\n")[1:]:
            name, _, value = header.partition(b":")
            if name.strip().lower() == b"proxy-authorization":
                scheme, _, encoded = value.strip().partition(b" ")
                if scheme.lower() != b"basic":
                    return False
                user = base64.b64decode(encoded).decode("utf-8", "replace")
                return self._knows(user.partition(":")[2])
        return False

    async def _client(self, reader, writer) -> None:
        head = await reader.readuntil(b"\r\n\r\n")
        method, target, _ = head.split(b"\r\n", 1)[0].decode("latin-1").split(" ", 2)
        if method != "CONNECT":
            await self._to_base_url(head, target, reader, writer)
            return
        if not self._signed_in(head):
            await _refuse(writer, "407 Proxy Authentication Required", "sign in with the run's token",
                          'Proxy-Authenticate: Basic realm="wf-agent"\r\n')
            return
        host, _, port = target.rpartition(":")
        host = host.strip("[]").lower().rstrip(".")
        if host == API_HOST and int(port) == API_PORT:
            await self._intercept(reader, writer)
        else:
            await self._tunnel(host, int(port), reader, writer)

    async def _tunnel(self, host: str, port: int, reader, writer) -> None:
        try:
            upstream_reader, upstream_writer = await asyncio.open_connection(host, port)
        except OSError:
            await _refuse(writer, "502 Bad Gateway", f"{host} could not be reached")
            return
        try:
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await asyncio.gather(_pump(reader, upstream_writer), _pump(upstream_reader, writer))
        finally:
            upstream_writer.close()

    async def _intercept(self, reader, writer) -> None:
        """End the run's TLS here. asyncio can only do that on a socket of
        its own before Python 3.11, so the bytes pass through a socket pair."""
        loop = asyncio.get_running_loop()
        near, far = socket.socketpair()
        near_reader, near_writer = await asyncio.open_connection(sock=near)
        writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        pumps = asyncio.gather(_pump(reader, near_writer), _pump(near_reader, writer))
        plain_writer = None
        try:
            plain_reader = asyncio.StreamReader(limit=_HEAD_LIMIT)
            protocol = asyncio.StreamReaderProtocol(plain_reader)
            transport, _ = await loop.connect_accepted_socket(
                lambda: protocol, far, ssl=self._tls)
            plain_writer = asyncio.StreamWriter(transport, protocol, plain_reader, loop)
            head = await plain_reader.readuntil(b"\r\n\r\n")
            await self._send(_with_key(head, self._key), API_HOST, API_PORT, self._upstream_tls,
                             plain_reader, plain_writer)
            plain_writer.close()
            # What the TLS side still has to say goes out before the socket does.
            await pumps
        finally:
            pumps.cancel()
            await asyncio.gather(pumps, return_exceptions=True)
            if plain_writer:
                plain_writer.close()
            else:
                far.close()
            near_writer.close()

    async def _to_base_url(self, head: bytes, target: str, reader, writer) -> None:
        token, _, path = target.lstrip("/").partition("/")
        if not self._base_url or not self._knows(token):
            await _refuse(writer, "403 Forbidden", "not an address of this run")
            return
        base = urlsplit(self._base_url)
        secure = base.scheme == "https"
        await self._send(
            _with_key(head, self._key, f"{base.path.rstrip('/')}/{path}".encode("latin-1"), base.netloc.rpartition("@")[2]),
            base.hostname, base.port or (443 if secure else 80),
            self._upstream_tls if secure else None, reader, writer)

    async def _send(self, head: bytes, host: str, port: int, tls, reader, writer) -> None:
        try:
            upstream_reader, upstream_writer = await asyncio.open_connection(
                host, port, ssl=tls, **({"server_hostname": host} if tls else {}))
        except OSError as e:
            await _refuse(writer, "502 Bad Gateway", f"{host} could not be reached ({type(e).__name__})")
            return
        upstream_writer.write(head)
        await _exchange(reader, writer, upstream_reader, upstream_writer)
