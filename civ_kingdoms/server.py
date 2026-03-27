"""Unciv multiplayer file server with WebSocket chat for AI messages."""
from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path

from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import PlainTextResponse, HTMLResponse
from loguru import logger
import uvicorn

from .config import Config


UUID_PATTERN = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)

app = FastAPI(title="civ-kingdoms Unciv Server")

# Will be set by run()
_files_dir: Path = Path("./game_files")
_on_game_upload: callable = None


# --- WebSocket Chat Manager ---

class ChatManager:
    """Manages WebSocket connections and broadcasts chat messages."""

    def __init__(self):
        # game_id -> set of connected websockets
        self.subscribers: dict[str, set[WebSocket]] = {}

    async def subscribe(self, ws: WebSocket, game_ids: list[str]) -> list[str]:
        joined = []
        for gid in game_ids:
            if gid not in self.subscribers:
                self.subscribers[gid] = set()
            self.subscribers[gid].add(ws)
            joined.append(gid)
        return joined

    def unsubscribe(self, ws: WebSocket, game_ids: list[str] = None):
        if game_ids:
            for gid in game_ids:
                if gid in self.subscribers:
                    self.subscribers[gid].discard(ws)
        else:
            # Remove from all
            for subs in self.subscribers.values():
                subs.discard(ws)

    async def broadcast(self, game_id: str, civ_name: str, message: str):
        """Send a chat message to all subscribers of a game."""
        payload = json.dumps({
            "type": "chat",
            "civName": civ_name,
            "message": message,
            "gameId": game_id,
        })
        subs = self.subscribers.get(game_id, set())
        dead = []
        for ws in subs:
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            subs.discard(ws)
        if subs:
            logger.info(f"CHAT [{civ_name}] -> {len(subs)} clients: {message[:80]}")


chat_manager = ChatManager()


def get_chat_manager() -> ChatManager:
    return chat_manager


def create_app(files_dir: str, on_upload: callable = None) -> FastAPI:
    global _files_dir, _on_game_upload
    _files_dir = Path(files_dir)
    _files_dir.mkdir(parents=True, exist_ok=True)
    _on_game_upload = on_upload
    return app


# --- Dashboard ---

@app.get("/")
@app.get("/dashboard")
async def dashboard():
    html_path = Path(__file__).parent / "dashboard.html"
    return HTMLResponse(html_path.read_text())


# --- Unciv Protocol ---

@app.get("/isalive")
async def is_alive():
    return {"authVersion": 1, "chatVersion": 1}


@app.get("/auth")
async def auth_get():
    """Auth check — always succeeds."""
    return Response(status_code=200)


@app.put("/auth")
async def auth_set(request: Request):
    """Accept any password set — always succeeds."""
    return Response(status_code=200)


# --- WebSocket Chat ---

@app.websocket("/chat")
async def chat_websocket(ws: WebSocket):
    """Handle Unciv's WebSocket chat protocol.

    Unciv sends Basic Auth on connect and uses Ktor JSON serialization
    with "type" as the class discriminator field.
    """
    # Accept any connection (ignore auth — we don't need it)
    await ws.accept()
    logger.info("Chat WebSocket connected")

    try:
        while True:
            raw = await ws.receive()

            # Handle both text and binary frames
            if "text" in raw:
                data = raw["text"]
            elif "bytes" in raw and raw["bytes"]:
                data = raw["bytes"].decode("utf-8")
            else:
                continue

            try:
                msg = json.loads(data)
            except json.JSONDecodeError:
                logger.debug(f"Chat: non-JSON frame: {data[:100]}")
                continue

            msg_type = msg.get("type", "")
            logger.info(f"Chat msg: {msg_type} -> {json.dumps(msg)[:200]}")

            if msg_type == "join":
                game_ids = msg.get("gameIds", [])
                joined = await chat_manager.subscribe(ws, game_ids)
                await ws.send_text(json.dumps({
                    "type": "joinSuccess",
                    "gameIds": joined,
                }))
                logger.info(f"Chat client joined games: {joined}")

            elif msg_type == "leave":
                game_ids = msg.get("gameIds", [])
                chat_manager.unsubscribe(ws, game_ids)

            elif msg_type == "chat":
                game_id = msg.get("gameId", "")
                civ_name = msg.get("civName", "Unknown")
                message = msg.get("message", "")
                if game_id and message:
                    await chat_manager.broadcast(game_id, civ_name, message)

    except WebSocketDisconnect:
        logger.info("Chat WebSocket disconnected")
    except Exception as e:
        logger.info(f"Chat WebSocket closed: {e}")
    finally:
        chat_manager.unsubscribe(ws)


# --- File Storage ---

@app.get("/files/{filename:path}")
async def get_file(filename: str, request: Request):
    filepath = _files_dir / filename
    if not filepath.exists():
        return Response(status_code=404)
    content = filepath.read_bytes()
    logger.debug(f"GET /files/{filename} ({len(content)} bytes)")
    return Response(content=content, media_type="text/plain")


@app.put("/files/{filename:path}")
async def put_file(filename: str, request: Request):
    body = await request.body()
    if len(body) > 5 * 1024 * 1024:
        return Response(status_code=400)

    filepath = _files_dir / filename
    filepath.parent.mkdir(parents=True, exist_ok=True)
    filepath.write_bytes(body)

    logger.info(f"PUT /files/{filename} ({len(body)} bytes)")

    if _on_game_upload and not filename.endswith(("_Preview", "_Lock")):
        game_id = extract_game_id(filename)
        if game_id:
            try:
                _on_game_upload(game_id, str(filepath))
            except Exception as e:
                logger.error(f"Upload callback error: {e}")

    return Response(status_code=201)


@app.delete("/files/{filename:path}")
async def delete_file(filename: str):
    filepath = _files_dir / filename
    if filepath.exists():
        filepath.unlink()
        return Response(status_code=200)
    return Response(status_code=404)


def extract_game_id(filename: str) -> str | None:
    match = UUID_PATTERN.search(filename)
    return match.group(0) if match else None


def run(config: Config | None = None):
    if config is None:
        config = Config()
    create_app(config.game_files_dir)
    uvicorn.run(app, host=config.server_host, port=config.server_port)
