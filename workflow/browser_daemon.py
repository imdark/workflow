"""HTTP daemon that drives a Chrome the user already has running, over CDP.

It keeps one websocket to the browser and attaches to a single tab at a time.
An earlier version went through pyppeteer, which attaches to every open tab
as soon as it is asked for the page list: against a real profile with dozens
of tabs that hung or failed, and a dropped connection was never re-opened.
"""

import asyncio
import base64
import itertools
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Callable, Optional

import aiohttp
from aiohttp import web

BROWSER_DAEMON_DIR = Path.home() / ".wf" / "browser"
STATE_FILE = BROWSER_DAEMON_DIR / "state"
PID_FILE = BROWSER_DAEMON_DIR / "daemon.pid"
LOG_FILE = BROWSER_DAEMON_DIR / "daemon.log"
PORT = int(os.environ.get("BROWSER_DAEMON_PORT", 18765))
DEFAULT_DEBUG_PORT = 9222

log = logging.getLogger("wf.browser")


class BrowserError(Exception):
    """A failure worth reporting to the caller as-is."""


# ---------------------------------------------------------------------------
# Finding Chrome
# ---------------------------------------------------------------------------

def devtools_port_files() -> list:
    """Where Chromium browsers write the port and websocket path of their
    debugging server, newest profile directory layout first."""
    home = Path.home()
    if sys.platform == "darwin":
        base = home / "Library" / "Application Support"
        dirs = [
            base / "Google" / "Chrome",
            base / "Google" / "Chrome Beta",
            base / "Google" / "Chrome Canary",
            base / "Chromium",
            base / "Microsoft Edge",
            base / "BraveSoftware" / "Brave-Browser",
        ]
    elif sys.platform.startswith("win"):
        base = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        dirs = [
            base / "Google" / "Chrome" / "User Data",
            base / "Chromium" / "User Data",
            base / "Microsoft" / "Edge" / "User Data",
        ]
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
        dirs = [
            base / "google-chrome",
            base / "google-chrome-beta",
            base / "chromium",
            base / "microsoft-edge",
            base / "BraveSoftware" / "Brave-Browser",
        ]
    extra = os.environ.get("CHROME_USER_DATA_DIR")
    if extra:
        dirs.insert(0, Path(extra))
    return [d / "DevToolsActivePort" for d in dirs]


def read_devtools_active_port(path: Path) -> Optional[tuple]:
    """(port, websocket path) from a DevToolsActivePort file, or None."""
    try:
        lines = path.read_text().split("\n")
        port = int(lines[0].strip())
        ws_path = lines[1].strip() if len(lines) > 1 else ""
    except (OSError, ValueError, IndexError):
        return None
    if not ws_path.startswith("/"):
        return None
    return port, ws_path


def port_is_listening(port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def ws_endpoint_from_port_files(debug_port: Optional[int] = None, files: Optional[list] = None,
                                is_listening: Callable[[int], bool] = port_is_listening) -> Optional[str]:
    """The websocket URL a running Chrome advertised in its profile directory.

    Chrome started the ordinary way and switched to remote debugging from
    chrome://inspect answers 404 on /json/version; this file is the only
    place its browser id can be read from. With `debug_port`, only a file
    naming that port matches. Chrome does not remove the file when it
    quits, so one whose port nothing listens on is skipped as stale.
    """
    for path in files if files is not None else devtools_port_files():
        found = read_devtools_active_port(Path(path))
        if not found:
            continue
        port, ws_path = found
        if debug_port is not None and port != debug_port:
            continue
        if not is_listening(port):
            continue
        return f"ws://127.0.0.1:{port}{ws_path}"
    return None


async def discover_ws_endpoint(debug_port: Optional[int] = None) -> str:
    """Find the CDP websocket URL of a running Chrome.

    Tries /json/version first (a Chrome launched with --remote-debugging-port
    answers it, and it cannot be stale), then the DevToolsActivePort file.
    Chrome only reliably answers the HTTP endpoint on `localhost`, not always
    on 127.0.0.1.
    """
    port = debug_port or DEFAULT_DEBUG_PORT
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"http://localhost:{port}/json/version", timeout=aiohttp.ClientTimeout(total=3)
            ) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    if data.get("webSocketDebuggerUrl"):
                        return data["webSocketDebuggerUrl"]
    except Exception as e:  # not listening, or not speaking HTTP there
        log.debug("no /json/version on port %s: %s", port, e)

    endpoint = ws_endpoint_from_port_files(debug_port)
    if endpoint:
        return endpoint
    raise BrowserError(
        f"no Chrome with remote debugging found (tried http://localhost:{port}/json/version and the "
        "DevToolsActivePort file in the browser profile). Turn it on at chrome://inspect/#remote-debugging, "
        "start Chrome with --remote-debugging-port, or set CHROME_WS_ENDPOINT."
    )


# ---------------------------------------------------------------------------
# CDP connection
# ---------------------------------------------------------------------------

class CDP:
    """One websocket to the browser; commands are matched to replies by id."""

    def __init__(self, endpoint: Optional[str] = None, connect_timeout: Optional[float] = None):
        self.endpoint = endpoint
        self.connect_timeout = connect_timeout or float(os.environ.get("CHROME_CONNECT_TIMEOUT", 120))
        self._http: Optional[aiohttp.ClientSession] = None
        self._ws = None
        self._reader: Optional[asyncio.Task] = None
        self._ids = itertools.count(1)
        self._pending: dict = {}
        self._listeners: list = []
        self._lock = asyncio.Lock()
        self.generation = 0  # bumped per connection, so callers can tell their session ids died

    @property
    def connected(self) -> bool:
        return self._ws is not None and not self._ws.closed

    async def _resolve_endpoint(self) -> str:
        if self.endpoint:
            return self.endpoint
        env = os.environ.get("CHROME_WS_ENDPOINT")
        if env:
            return env
        port = os.environ.get("CHROME_DEBUG_PORT")
        return await discover_ws_endpoint(int(port) if port else None)

    async def connect(self) -> None:
        async with self._lock:
            if self.connected:
                return
            endpoint = await self._resolve_endpoint()
            if self._http is None or self._http.closed:
                self._http = aiohttp.ClientSession()
            try:
                self._ws = await asyncio.wait_for(
                    self._http.ws_connect(endpoint, max_msg_size=0, heartbeat=None, autoping=True),
                    self.connect_timeout,
                )
            except asyncio.TimeoutError:
                raise BrowserError(
                    f"Chrome did not accept the connection within {self.connect_timeout:.0f}s. "
                    "It is probably showing an 'Allow remote debugging?' prompt: click Allow and retry."
                ) from None
            except aiohttp.ClientError as e:
                raise BrowserError(f"could not connect to Chrome at {endpoint}: {e}") from None
            self.generation += 1
            self._reader = asyncio.create_task(self._read(self._ws))
            log.info("connected to %s", endpoint)

    async def _read(self, ws) -> None:
        try:
            async for msg in ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    continue
                data = json.loads(msg.data)
                if "id" in data:
                    fut = self._pending.pop(data["id"], None)
                    if fut and not fut.done():
                        fut.set_result(data)
                else:
                    for listener in list(self._listeners):
                        try:
                            listener(data)
                        except Exception:
                            log.exception("event listener failed")
        finally:
            log.info("connection to Chrome closed")
            if self._ws is ws:
                self._ws = None
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(BrowserError("connection to Chrome was closed"))
            self._pending.clear()

    async def send(self, method: str, params: Optional[dict] = None, session: Optional[str] = None,
                   timeout: float = 60) -> dict:
        await self.connect()
        msg_id = next(self._ids)
        fut = asyncio.get_running_loop().create_future()
        self._pending[msg_id] = fut
        msg: dict = {"id": msg_id, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        try:
            await self._ws.send_str(json.dumps(msg))
            data = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise BrowserError(f"{method} timed out after {timeout:.0f}s") from None
        finally:
            self._pending.pop(msg_id, None)
        if "error" in data:
            raise BrowserError(f"{method}: {data['error'].get('message', data['error'])}")
        return data.get("result", {})

    def listen(self, listener: Callable[[dict], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener) if listener in self._listeners else None

    async def close(self) -> None:
        if self._ws is not None and not self._ws.closed:
            await self._ws.close()
        if self._reader:
            self._reader.cancel()
        if self._http is not None and not self._http.closed:
            await self._http.close()


# ---------------------------------------------------------------------------
# The tab being driven
# ---------------------------------------------------------------------------

def is_js_function(source: str) -> bool:
    """Same rule pyppeteer used, so existing scripts keep their meaning:
    `() => x` and `function () {}` are called, anything else is an expression."""
    source = source.strip()
    return source.startswith("function") or source.startswith("async ") or "=>" in source


KEY_CODES = {
    "Enter": 13, "Tab": 9, "Escape": 27, "Backspace": 8, "Delete": 46, "Space": 32,
    "ArrowLeft": 37, "ArrowUp": 38, "ArrowRight": 39, "ArrowDown": 40,
    "Home": 36, "End": 35, "PageUp": 33, "PageDown": 34, "Insert": 45,
    "Shift": 16, "Control": 17, "Alt": 18, "Meta": 91,
    **{f"F{n}": 111 + n for n in range(1, 13)},
}
KEY_TEXT = {"Enter": "\r", "Space": " ", "Tab": "\t"}
MODIFIER_BITS = {"Alt": 1, "Control": 2, "Meta": 4, "Shift": 8}


def key_event(key: str, modifiers: int) -> dict:
    """The CDP description of one key, named the way KeyboardEvent.key names it."""
    if key == " ":
        key = "Space"
    if key in KEY_CODES:
        text = "" if modifiers & ~MODIFIER_BITS["Shift"] else KEY_TEXT.get(key, "")
        return {
            "key": " " if key == "Space" else key,
            "code": {"Shift": "ShiftLeft", "Control": "ControlLeft", "Alt": "AltLeft", "Meta": "MetaLeft"}.get(key, key),
            "windowsVirtualKeyCode": KEY_CODES[key],
            "text": text,
        }
    if len(key) != 1:
        raise BrowserError(f"unknown key: {key!r}")
    code = f"Key{key.upper()}" if key.isalpha() else f"Digit{key}" if key.isdigit() else ""
    return {
        "key": key,
        "code": code,
        "windowsVirtualKeyCode": ord(key.upper()) if key.isalnum() else 0,
        "text": "" if modifiers & ~MODIFIER_BITS["Shift"] else key,
    }


ELEMENT_CENTER_JS = """(selector) => {
  const el = document.querySelector(selector);
  if (!el) return null;
  el.scrollIntoView({block: 'center', inline: 'center'});
  const r = el.getBoundingClientRect();
  return {x: r.x + r.width / 2, y: r.y + r.height / 2};
}"""

# Pointer events dispatched from script reach handlers that ignore a bare
# .click() (menus that open on pointerdown), and unlike real mouse input they
# are delivered when the tab is in the background.
DOM_CLICK_JS = """(selector) => {
  const el = document.querySelector(selector);
  if (!el) return null;
  el.scrollIntoView({block: 'center', inline: 'center'});
  const r = el.getBoundingClientRect();
  const at = {bubbles: true, cancelable: true, composed: true, button: 0,
              clientX: r.x + r.width / 2, clientY: r.y + r.height / 2};
  el.dispatchEvent(new PointerEvent('pointerdown', {...at, pointerType: 'mouse', isPrimary: true}));
  el.dispatchEvent(new MouseEvent('mousedown', at));
  el.dispatchEvent(new PointerEvent('pointerup', {...at, pointerType: 'mouse', isPrimary: true}));
  el.dispatchEvent(new MouseEvent('mouseup', at));
  el.click();
  return true;
}"""

FOCUS_JS = """(selector) => {
  const el = document.querySelector(selector);
  if (!el) return null;
  el.scrollIntoView({block: 'center', inline: 'center'});
  el.focus();
  return true;
}"""


class Browser:
    """The daemon's state: the connection and the one tab it is attached to."""

    def __init__(self, cdp: Optional[CDP] = None):
        self.cdp = cdp or CDP()
        self.target_id: Optional[str] = None
        self.session: Optional[str] = None
        self._session_generation = 0
        self.cdp.listen(self._on_event)

    def _on_event(self, event: dict) -> None:
        method = event.get("method")
        params = event.get("params", {})
        if method == "Target.detachedFromTarget" and params.get("sessionId") == self.session:
            self.session = None
        elif method == "Target.targetDestroyed" and params.get("targetId") == self.target_id:
            self.session = None
            self.target_id = None

    async def targets(self) -> list:
        infos = (await self.cdp.send("Target.getTargets"))["targetInfos"]
        return [t for t in infos if t.get("type") == "page"]

    async def attach(self, target_id: str) -> str:
        result = await self.cdp.send("Target.attachToTarget", {"targetId": target_id, "flatten": True})
        self.target_id = target_id
        self.session = result["sessionId"]
        self._session_generation = self.cdp.generation
        return self.session

    async def page(self) -> str:
        """Session id of the current tab, attaching (or re-attaching after a
        reconnect) as needed. With no tab chosen yet, the first one is used."""
        await self.cdp.connect()
        if self.session and self._session_generation == self.cdp.generation:
            return self.session
        self.session = None
        pages = await self.targets()
        if self.target_id and any(t["targetId"] == self.target_id for t in pages):
            return await self.attach(self.target_id)
        if pages:
            return await self.attach(pages[0]["targetId"])
        return await self.new_tab()

    async def new_tab(self, url: str = "about:blank", background: bool = False) -> str:
        result = await self.cdp.send("Target.createTarget", {"url": url, "background": background})
        return await self.attach(result["targetId"])

    async def send(self, method: str, params: Optional[dict] = None, timeout: float = 60) -> dict:
        session = await self.page()
        try:
            return await self.cdp.send(method, params, session, timeout)
        except BrowserError as e:
            # The tab was closed or the browser restarted under us: attach again once.
            if "ession with given id not found" not in str(e) and "was closed" not in str(e):
                raise
            self.session = None
            session = await self.page()
            return await self.cdp.send(method, params, session, timeout)

    async def evaluate(self, source: str, *args: Any, timeout: float = 60) -> Any:
        """Run a JS function (called with `args`) or expression; promises are awaited."""
        if args or is_js_function(source):
            call_args = ", ".join(json.dumps(a) for a in args)
            expression = f"({source}\n)({call_args})"
        else:
            expression = source
        result = await self.send(
            "Runtime.evaluate",
            {"expression": expression, "awaitPromise": True, "returnByValue": True, "userGesture": True},
            timeout=timeout,
        )
        if "exceptionDetails" in result:
            details = result["exceptionDetails"]
            raise BrowserError(details.get("exception", {}).get("description") or details.get("text", "evaluation failed"))
        return result.get("result", {}).get("value")

    def wait_for_event(self, predicate: Callable[[dict], bool]) -> tuple:
        """A future resolved by the first matching event, and its unsubscribe.
        Subscribe before sending the command that causes the event."""
        fut = asyncio.get_running_loop().create_future()

        def listener(event: dict) -> None:
            if not fut.done() and predicate(event):
                fut.set_result(event)

        return fut, self.cdp.listen(listener)

    async def navigate(self, url: str, timeout: float = 60) -> dict:
        session = await self.page()
        await self.send("Page.enable")
        await self.send("Network.enable")
        status: dict = {}

        def on_document(event: dict) -> bool:
            params = event.get("params", {})
            if (event.get("sessionId") == session and event.get("method") == "Network.responseReceived"
                    and params.get("type") == "Document" and "code" not in status):
                status["code"] = params.get("response", {}).get("status")
            return False

        loaded, stop_loaded = self.wait_for_event(
            lambda e: e.get("sessionId") == session and e.get("method") == "Page.loadEventFired"
        )
        _, stop_document = self.wait_for_event(on_document)
        try:
            result = await self.send("Page.navigate", {"url": url}, timeout=timeout)
            if result.get("errorText"):
                raise BrowserError(result["errorText"])
            try:
                await asyncio.wait_for(loaded, timeout)
                finished = True
            except asyncio.TimeoutError:
                # Pages that never stop loading (long polls, streaming) are still usable.
                finished = False
        finally:
            stop_loaded()
            stop_document()
            if self.session == session and self.cdp.connected:
                try:  # only needed for the status code; do not keep buffering this tab's traffic
                    await self.cdp.send("Network.disable", session=session)
                except BrowserError:
                    pass
        return {"loaded": finished, "http_status": status.get("code")}

    async def mouse(self, kind: str, x: float, y: float, **extra: Any) -> None:
        await self.send("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, **extra})

    async def click_at(self, x: float, y: float) -> None:
        await self.mouse("mouseMoved", x, y, button="left", clickCount=1)
        await self.mouse("mousePressed", x, y, button="left", clickCount=1)
        await self.mouse("mouseReleased", x, y, button="left", clickCount=1)

    async def press(self, combo: str) -> None:
        parts = combo.split("+") if "+" in combo and combo != "+" else [combo]
        held = 0
        for modifier in parts[:-1]:
            if modifier not in MODIFIER_BITS:
                raise BrowserError(f"unknown modifier: {modifier!r}")
            held |= MODIFIER_BITS[modifier]
            await self.send("Input.dispatchKeyEvent", {"type": "rawKeyDown", "modifiers": held, **key_event(modifier, held)})
        key = key_event(parts[-1], held)
        await self.send("Input.dispatchKeyEvent", {"type": "keyDown" if key["text"] else "rawKeyDown", "modifiers": held, **key})
        await self.send("Input.dispatchKeyEvent", {"type": "keyUp", "modifiers": held, **{k: v for k, v in key.items() if k != "text"}})
        for modifier in reversed(parts[:-1]):
            held &= ~MODIFIER_BITS[modifier]
            await self.send("Input.dispatchKeyEvent", {"type": "keyUp", "modifiers": held, **{k: v for k, v in key_event(modifier, held).items() if k != "text"}})


browser: Optional[Browser] = None


def get_browser() -> Browser:
    global browser
    if browser is None:
        browser = Browser()
    return browser


async def body(request) -> dict:
    """The request's JSON object; an empty or missing body is {}."""
    if not request.can_read_body:
        return {}
    try:
        data = await request.json()
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def ok(**fields: Any) -> web.Response:
    return web.json_response({"status": "ok", **fields})


def error(message: str, status: int = 500) -> web.Response:
    return web.json_response({"status": "error", "error": message}, status=status)


# ---------------------------------------------------------------------------
# HTTP handlers
# ---------------------------------------------------------------------------

async def navigate(request):
    """Open a URL in a new tab and make it the current one.

    `background: true` opens the tab without bringing it to the front.
    Returns once the load event fires; a page still loading after `timeout`
    ms is reported with `loaded: false` rather than as a failure.
    """
    data = await body(request)
    url = data.get("url", "")
    b = get_browser()
    await b.new_tab(background=bool(data.get("background", False)))
    result = await b.navigate(url, timeout=data.get("timeout", 60000) / 1000)
    if result["http_status"] and result["http_status"] >= 400:
        return error(f"HTTP {result['http_status']}")
    return ok(url=url, loaded=result["loaded"])


async def screenshot(request):
    data = await body(request)
    output = data.get("output", "screenshot.png")
    fmt = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg"}.get(Path(output).suffix.lower() or ".png")
    if not fmt:
        return error(f"unsupported screenshot format: {Path(output).suffix} (use .png or .jpg)")
    try:
        result = await get_browser().send("Page.captureScreenshot", {"format": fmt}, timeout=20)
    except BrowserError as e:
        if "timed out" in str(e):
            raise BrowserError(f"{e} (Chrome does not paint tabs that are in the background; bring the tab to the front)") from None
        raise
    Path(output).write_bytes(base64.b64decode(result["data"]))
    return ok(saved_path=output)


async def snapshot(request):
    content = await get_browser().evaluate(
        "() => (document.doctype ? new XMLSerializer().serializeToString(document.doctype) : '') "
        "+ document.documentElement.outerHTML"
    )
    return ok(content=content)


async def list_pages_handler(request):
    b = get_browser()
    pages = await b.targets()
    return ok(pages=[
        {"url": t.get("url", ""), "title": t.get("title", ""), "id": t["targetId"], "current": t["targetId"] == b.target_id}
        for t in pages
    ])


async def select_page_handler(request):
    """Make an already-open tab the current one, by `id` or by a substring of
    its URL (`url_contains`) or title (`title_contains`)."""
    data = await body(request)
    b = get_browser()
    for t in await b.targets():
        if (
            (data.get("id") and data["id"] == t["targetId"])
            or (data.get("url_contains") and data["url_contains"] in t.get("url", ""))
            or (data.get("title_contains") and data["title_contains"] in t.get("title", ""))
        ):
            await b.attach(t["targetId"])
            return ok(url=t.get("url", ""), title=t.get("title", ""), id=t["targetId"])
    return error("no matching page", status=404)


async def close_page_handler(request):
    """Close the current tab (only the one the daemon is attached to)."""
    b = get_browser()
    if not b.target_id:
        return error("no current page", status=400)
    target_id, b.target_id, b.session = b.target_id, None, None
    await b.cdp.send("Target.closeTarget", {"targetId": target_id})
    return ok(id=target_id)


async def hover_handler(request):
    data = await body(request)
    await get_browser().mouse("mouseMoved", data.get("x"), data.get("y"))
    return ok()


async def real_click_handler(request):
    data = await body(request)
    await get_browser().click_at(data.get("x"), data.get("y"))
    return ok()


async def scroll_handler(request):
    data = await body(request)
    await get_browser().mouse(
        "mouseWheel", data.get("x", 640), data.get("y", 400), deltaX=0, deltaY=data.get("deltaY", 1000)
    )
    return ok()


async def click_handler(request):
    """Click the element matching CSS selector `uid`.

    `mode: "mouse"` (default) sends real mouse input at the element's centre.
    `mode: "dom"` dispatches pointer and click events from script instead,
    which also works in a background tab.
    """
    data = await body(request)
    selector = data.get("uid", "")
    b = get_browser()
    if data.get("mode", "mouse") == "dom":
        if await b.evaluate(DOM_CLICK_JS, selector) is None:
            return error(f"no element matches selector: {selector}")
        return ok()
    point = await b.evaluate(ELEMENT_CENTER_JS, selector)
    if point is None:
        return error(f"no element matches selector: {selector}")
    await b.click_at(point["x"], point["y"])
    return ok()


async def press_handler(request):
    data = await body(request)
    await get_browser().press(data.get("key", ""))
    return ok()


async def fill_handler(request):
    """Focus the element matching `uid` and insert `value` at the cursor."""
    data = await body(request)
    selector = data.get("uid", "")
    b = get_browser()
    if await b.evaluate(FOCUS_JS, selector) is None:
        return error(f"no element matches selector: {selector}")
    await b.send("Input.insertText", {"text": data.get("value", "")})
    return ok()


async def insert_text_handler(request):
    """Insert `text` into whatever has focus, as one input event."""
    data = await body(request)
    await get_browser().send("Input.insertText", {"text": data.get("text", "")})
    return ok()


async def eval_handler(request):
    """Evaluate a JS function or expression in the current tab.

    `result` is the value as text, as it always was; `value` is the same
    value as JSON, so callers need not parse Python's rendering of it.
    """
    data = await body(request)
    value = await get_browser().evaluate(data.get("script", ""), timeout=data.get("timeout", 60000) / 1000)
    return ok(result=str(value), value=value)


async def wait_handler(request):
    """Wait for text to appear on the page, or for a CSS selector to match."""
    data = await body(request)
    text = data.get("text", "")
    selector = data.get("selector", "")
    timeout = data.get("timeout", 30000) / 1000
    if not text and not selector:
        return error("pass either 'text' or 'selector'", status=400)

    b = get_browser()
    check, needle = (
        ("(s) => !!document.querySelector(s)", selector) if selector
        else ("(needle) => !!document.body && document.body.innerText.includes(needle)", text)
    )
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        if await b.evaluate(check, needle):
            return ok()
        if asyncio.get_running_loop().time() >= deadline:
            what = f"selector {selector!r}" if selector else f"text {text!r}"
            return error(f"timed out after {timeout:g}s waiting for {what}")
        await asyncio.sleep(0.1)


async def cookies_handler(request):
    b = get_browser()
    url = await b.evaluate("() => location.href")
    result = await b.send("Network.getCookies", {"urls": [url]})
    return ok(cookies=result.get("cookies", []))


async def health(request):
    return web.json_response({"status": "ok"})


# ---------------------------------------------------------------------------
# Daemon lifecycle
# ---------------------------------------------------------------------------

def pid_alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
    except (OSError, TypeError, ValueError):
        return False
    return True


def get_status():
    """Get daemon status. A state file left behind by a dead process does not count."""
    state = load_daemon_state()
    if state and state.get("running") and pid_alive(state.get("pid")):
        return {"running": True, "port": state.get("port", PORT), "pid": state.get("pid")}
    return {"running": False}


def is_daemon_running() -> bool:
    """Check if daemon is running"""
    return get_status().get("running", False)


def start_daemon():
    """Start the daemon (blocking)"""
    asyncio.run(main())


def save_daemon_state(pid: int, port: int):
    BROWSER_DAEMON_DIR.mkdir(parents=True, exist_ok=True)
    state = {"pid": pid, "port": port, "running": True}
    with open(STATE_FILE, 'w') as f:
        json.dump(state, f)


def load_daemon_state():
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE) as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return None
    return None


@web.middleware
async def json_errors(request, handler):
    """Report every daemon failure as {"status": "error", "error": ...} JSON.

    workflow/browser_client.py calls resp.json() unconditionally, so an
    unhandled exception in a handler must never reach callers as aiohttp's
    HTML error page.
    """
    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except BrowserError as e:
        return error(str(e))
    except Exception as e:
        log.exception("%s %s failed", request.method, request.path)
        return error(f"{type(e).__name__}: {e}")


def build_app() -> web.Application:
    app = web.Application(middlewares=[json_errors])
    app.router.add_get('/health', health)
    app.router.add_post('/screenshot', screenshot)
    app.router.add_post('/snapshot', snapshot)
    app.router.add_post('/pages', list_pages_handler)
    app.router.add_put('/open', navigate)
    app.router.add_post('/click', click_handler)
    app.router.add_post('/press', press_handler)
    app.router.add_post('/fill', fill_handler)
    app.router.add_post('/insert_text', insert_text_handler)
    app.router.add_post('/eval', eval_handler)
    app.router.add_post('/wait', wait_handler)
    app.router.add_post('/cookies', cookies_handler)
    app.router.add_post('/scroll', scroll_handler)
    app.router.add_post('/select_page', select_page_handler)
    app.router.add_post('/close_page', close_page_handler)
    app.router.add_post('/hover', hover_handler)
    app.router.add_post('/real_click', real_click_handler)
    return app


async def start_server():
    runner = web.AppRunner(build_app())
    await runner.setup()
    site = web.TCPSite(runner, '127.0.0.1', PORT)
    await site.start()
    return runner


def configure_logging() -> None:
    """Callers start the daemon with its output discarded, so failures are
    only findable if they also go to a file."""
    handlers: list = [logging.StreamHandler()]
    try:
        BROWSER_DAEMON_DIR.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(LOG_FILE))
    except OSError:
        pass
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)


async def main():
    configure_logging()
    runner = await start_server()
    save_daemon_state(os.getpid(), PORT)
    log.info("browser daemon started on port %s", PORT)
    print(f"Browser daemon started on port {PORT}", flush=True)

    try:
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        if browser is not None:
            await browser.cdp.close()
        await runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
