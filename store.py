"""Conversaciones guardadas: un archivo JSON por conversación en conversaciones/."""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
from pathlib import Path


class Store:
    def __init__(self, folder: Path):
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()

    @staticmethod
    def new() -> dict:
        """Conversación vacía; no se guarda hasta su primer mensaje."""
        now = time.time()
        cid = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
        return {"id": cid, "title": "", "created": now, "updated": now, "messages": []}

    def _path(self, cid: str) -> Path:
        if not cid or any(c in cid for c in "/\\.:"):
            raise ValueError("id inválido")
        return self.folder / f"{cid}.json"

    def list(self) -> list[dict]:
        out = []
        with self.lock:
            for p in self.folder.glob("*.json"):
                try:
                    c = json.loads(p.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                out.append({"id": c["id"], "title": c["title"] or "Sin título",
                            "updated": c["updated"], "count": len(c["messages"])})
        return sorted(out, key=lambda c: c["updated"], reverse=True)

    def load(self, cid: str) -> dict:
        with self.lock:
            return json.loads(self._path(cid).read_text(encoding="utf-8"))

    def append(self, conv: dict, role: str, text: str, emotion: str | None = None) -> dict:
        msg = {"role": role, "text": text, "emotion": emotion, "time": time.time()}
        with self.lock:
            conv["messages"].append(msg)
            conv["updated"] = msg["time"]
            if not conv["title"] and role == "user":
                conv["title"] = text if len(text) <= 48 else text[:47].rstrip() + "…"
            path = self._path(conv["id"])
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(conv, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, path)  # escritura atómica: no se corrompe si se cierra a medias
        return msg

    def delete(self, cid: str) -> None:
        with self.lock:
            self._path(cid).unlink(missing_ok=True)
