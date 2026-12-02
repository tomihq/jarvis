"""Local HTTP + WebSocket server for the Jarvis UI."""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path

from features.ui.events import bus

STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765

_MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


class UiServer:
    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        *,
        profile_id: str | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.profile_id = profile_id
        self._startup_stage = ""
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server = None
        self._clients: set = set()
        self._clients_lock = threading.Lock()
        self._unsubscribe = None
        self._ready = threading.Event()
        # Product readiness (main loop past init) — not the same as
        # the HTTP/WS listener being up. Clients poll /api/ready.
        self._core_ready = False
        self._core_ready_lock = threading.Lock()

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def core_ready(self) -> bool:
        with self._core_ready_lock:
            return self._core_ready

    def mark_ready(self) -> None:
        """Signal that Jarvis finished startup and can serve clients."""
        with self._core_ready_lock:
            self._core_ready = True

    def mark_starting(self, stage: str) -> None:
        with self._core_ready_lock:
            self._startup_stage = stage

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return

        self._unsubscribe = bus.subscribe(self._on_bus_event)
        self._thread = threading.Thread(
            target=self._run_thread,
            name="jarvis-ui-server",
            daemon=True,
        )
        self._thread.start()
        if not self._ready.wait(timeout=5.0):
            print("[ui] WebSocket server failed to start in time.")

    def stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

        loop = self._loop
        if loop is not None and loop.is_running():
            fut = asyncio.run_coroutine_threadsafe(self._shutdown(), loop)
            try:
                fut.result(timeout=3.0)
            except Exception:
                pass
            loop.call_soon_threadsafe(loop.stop)

        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None

    def _on_bus_event(self, event: dict) -> None:
        loop = self._loop
        if loop is None or not loop.is_running():
            return
        asyncio.run_coroutine_threadsafe(
            self._broadcast(event),
            loop,
        )

    def _run_thread(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._serve())
            self._ready.set()
            loop.run_forever()
        except Exception as exc:
            print(f"[ui] Server error: {exc}")
            self._ready.set()
        finally:
            try:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(
                        asyncio.gather(*pending, return_exceptions=True)
                    )
            except Exception:
                pass
            loop.close()
            if self._loop is loop:
                self._loop = None

    async def _serve(self) -> None:
        from websockets.asyncio.server import serve

        self._server = await serve(
            self._ws_handler,
            self.host,
            self.port,
            process_request=self._process_request,
        )
        print(f"[ui] Interface at {self.url}")

    async def _shutdown(self) -> None:
        with self._clients_lock:
            clients = list(self._clients)
            self._clients.clear()

        for ws in clients:
            try:
                await ws.close()
            except Exception:
                pass

        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _process_request(self, connection, request):
        path = request.path.split("?", 1)[0]
        if path == "/ws":
            return None

        if path == "/api/ready":
            with self._core_ready_lock:
                ready = self._core_ready
                payload = {"ready": ready}
                if self.profile_id is not None:
                    payload["profile"] = self.profile_id
                if not ready and self._startup_stage:
                    payload["stage"] = self._startup_stage
            code, label = (200, "OK") if ready else (503, "Service Unavailable")
            return await self._json_response(code, label, payload)

        if path == "/api/weather":
            return await self._weather_response(connection)

        if path == "/api/spotify/now":
            return await self._spotify_now_response(connection)

        if path in (
            "/api/spotify/previous",
            "/api/spotify/next",
            "/api/spotify/pause",
            "/api/spotify/resume",
        ):
            action = path.rsplit("/", 1)[-1]
            return await self._spotify_action_response(connection, action)

        if path == "/":
            path = "/index.html"

        file_path = (STATIC_DIR / path.lstrip("/")).resolve()
        if not str(file_path).startswith(str(STATIC_DIR.resolve())):
            return connection.respond(403, "Forbidden\n")

        if not file_path.is_file():
            return connection.respond(404, "Not Found\n")

        body = file_path.read_bytes()
        content_type = _MIME.get(file_path.suffix, "application/octet-stream")

        from websockets.http11 import Response
        from websockets.datastructures import Headers

        return Response(
            200,
            "OK",
            Headers(
                [
                    ("Content-Type", content_type),
                    ("Content-Length", str(len(body))),
                    ("Cache-Control", "no-cache"),
                ]
            ),
            body,
        )

    async def _json_response(self, status: int, reason: str, payload: dict):
        from websockets.http11 import Response
        from websockets.datastructures import Headers

        body = json.dumps(payload).encode("utf-8")
        return Response(
            status,
            reason,
            Headers(
                [
                    ("Content-Type", "application/json; charset=utf-8"),
                    ("Content-Length", str(len(body))),
                    ("Cache-Control", "no-cache"),
                ]
            ),
            body,
        )

    async def _weather_response(self, connection):
        """Same Open-Meteo path as the chat weather tool."""
        from config import DEFAULT_HOME_CITY, DEFAULT_HOME_COUNTRY
        from tools.weather import get_weather

        loop = asyncio.get_running_loop()
        try:
            data = await loop.run_in_executor(
                None,
                lambda: get_weather(DEFAULT_HOME_CITY, DEFAULT_HOME_COUNTRY),
            )
            payload = {
                "location": data.get("location"),
                "temperature_c": data.get("temperature_c"),
                "feels_like_c": data.get("feels_like_c"),
                "humidity_pct": data.get("humidity_pct"),
                "conditions": data.get("conditions"),
                "source": "Open-Meteo",
            }
            return await self._json_response(200, "OK", payload)
        except Exception as exc:
            return await self._json_response(
                502,
                "Bad Gateway",
                {"error": str(exc) or "Weather unavailable"},
            )

    async def _spotify_now_response(self, connection):
        from tools.spotify import get_now_playing, publish_playback

        loop = asyncio.get_running_loop()
        try:
            data = await loop.run_in_executor(None, get_now_playing)
            if not data.get("error"):
                await loop.run_in_executor(None, lambda: publish_playback(data))
            status = 200 if not data.get("error") else 502
            reason = "OK" if status == 200 else "Bad Gateway"
            return await self._json_response(status, reason, data)
        except Exception as exc:
            return await self._json_response(
                502,
                "Bad Gateway",
                {"error": str(exc) or "Spotify unavailable"},
            )

    async def _spotify_action_response(self, connection, action: str):
        from tools import spotify as spotify_tools

        actions = {
            "previous": spotify_tools.previous_track,
            "next": spotify_tools.next_track,
            "pause": spotify_tools.pause,
            "resume": spotify_tools.resume,
        }
        fn = actions.get(action)
        if fn is None:
            return await self._json_response(
                404, "Not Found", {"error": f"Unknown action: {action}"}
            )

        loop = asyncio.get_running_loop()
        try:
            data = await loop.run_in_executor(None, fn)
            return await self._json_response(200, "OK", data)
        except Exception as exc:
            return await self._json_response(
                502,
                "Bad Gateway",
                {"error": str(exc) or "Spotify action failed"},
            )

    async def _ws_handler(self, websocket) -> None:
        path = getattr(websocket, "request", None)
        request_path = getattr(path, "path", "/ws") if path else "/ws"
        if request_path.split("?", 1)[0] not in ("/ws", "/"):
            await websocket.close(1008, "Expected /ws")
            return

        with self._clients_lock:
            self._clients.add(websocket)

        try:
            for event in bus.snapshot():
                await websocket.send(json.dumps(event))

            async for raw in websocket:
                await self._handle_inbound(websocket, raw)
        except Exception:
            pass
        finally:
            with self._clients_lock:
                self._clients.discard(websocket)

    async def _handle_inbound(self, websocket, raw) -> None:
        """HUD → host: set_mode / cycle_mode / user_text."""
        try:
            data = json.loads(raw) if isinstance(raw, (str, bytes)) else None
        except (TypeError, json.JSONDecodeError):
            return
        if not isinstance(data, dict):
            return

        msg_type = str(data.get("type") or "")
        from features.session.input_channel import channel
        from features.ui.events import bus

        if msg_type == "cycle_mode":
            mode = channel.cycle_mode()
            snap = channel.snapshot()
            bus.set_input(snap)
            await websocket.send(
                json.dumps({"type": "input_ack", "ok": True, **snap})
            )
            print(f"[ui] input mode → {mode}")
            return

        if msg_type == "set_mode":
            try:
                mode = channel.set_mode(str(data.get("mode") or ""))
            except ValueError as exc:
                await websocket.send(
                    json.dumps(
                        {"type": "input_ack", "ok": False, "error": str(exc)}
                    )
                )
                return
            snap = channel.snapshot()
            bus.set_input(snap)
            await websocket.send(
                json.dumps({"type": "input_ack", "ok": True, **snap})
            )
            print(f"[ui] input mode → {mode}")
            return

        if msg_type == "stop":
            from state.turn_gate import turn_gate

            stopped = turn_gate.request_stop()
            if stopped:
                bus.set_state("cancelling")
            await websocket.send(
                json.dumps({"type": "stop_ack", "ok": stopped})
            )
            return

        if msg_type == "user_text":
            from state.turn_gate import turn_gate

            raw = str(data.get("text") or "")
            phase = turn_gate.phase
            if phase in {"thinking", "speaking"} and raw.strip():
                turn_gate.request_stop()
                turn_gate.queue_send(raw)
                bus.set_state("cancelling")
                await websocket.send(
                    json.dumps(
                        {"type": "user_text_ack", "ok": True, "queued": True}
                    )
                )
                return
            if phase == "cancelling":
                queued = turn_gate.queue_send(raw) if raw.strip() else False
                await websocket.send(
                    json.dumps(
                        {
                            "type": "user_text_ack",
                            "ok": queued,
                            "queued": queued,
                        }
                    )
                )
                return
            if not raw.strip():
                await websocket.send(
                    json.dumps(
                        {"type": "user_text_ack", "ok": False, "error": "empty"}
                    )
                )
                return
            result = channel.submit_text(raw)
            await websocket.send(
                json.dumps({"type": "user_text_ack", **result})
            )
            if result.get("ok"):
                preview = str(data.get("text") or "")[:48]
                print(f"[ui] text queued: {preview!r}")
                if bus.session_active:
                    bus.activity(
                        "Got it — working on your message…",
                        source="text",
                    )
                else:
                    bus.activity(
                        "Got it — opening session from text "
                        "(no wake word needed)…",
                        source="text",
                    )
            return

    async def _broadcast(self, event: dict) -> None:
        payload = json.dumps(event)
        with self._clients_lock:
            clients = list(self._clients)

        stale = []
        for ws in clients:
            try:
                await ws.send(payload)
            except Exception:
                stale.append(ws)

        if stale:
            with self._clients_lock:
                for ws in stale:
                    self._clients.discard(ws)
