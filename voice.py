"""Voz de Pixel.

- Voces naturales de Microsoft (edge-tts): necesitan internet; el texto de cada
  respuesta se envía a Microsoft para convertirlo en audio.
- Voz de Windows (SAPI, "Sabina"): sin internet; respaldo automático.
"""

from __future__ import annotations

import asyncio
import base64
import io
import subprocess
import threading
import time

import numpy as np
import sounddevice as sd

VOICES = [
    {"id": "es-MX-DaliaNeural", "name": "Dalia", "desc": "México · mujer"},
    {"id": "es-MX-JorgeNeural", "name": "Jorge", "desc": "México · hombre"},
    {"id": "es-US-PalomaNeural", "name": "Paloma", "desc": "EE. UU. · mujer"},
    {"id": "es-US-AlonsoNeural", "name": "Alonso", "desc": "EE. UU. · hombre"},
    {"id": "es-CO-SalomeNeural", "name": "Salomé", "desc": "Colombia · mujer"},
    {"id": "es-CO-GonzaloNeural", "name": "Gonzalo", "desc": "Colombia · hombre"},
    {"id": "es-AR-ElenaNeural", "name": "Elena", "desc": "Argentina · mujer"},
    {"id": "es-AR-TomasNeural", "name": "Tomás", "desc": "Argentina · hombre"},
    {"id": "es-ES-ElviraNeural", "name": "Elvira", "desc": "España · mujer"},
    {"id": "es-ES-AlvaroNeural", "name": "Álvaro", "desc": "España · hombre"},
    {"id": "sapi:Microsoft Sabina Desktop", "name": "Sabina", "desc": "Windows · sin internet"},
]
FALLBACK = "sapi:Microsoft Sabina Desktop"
SAMPLE_RATE = 24000


def _edge_audio(text: str, voice: str, pitch: int, rate: int) -> np.ndarray:
    """Sintetiza con edge-tts y decodifica el MP3 a PCM float32 mono."""
    import av
    import edge_tts

    async def synth() -> bytes:
        data = b""
        com = edge_tts.Communicate(text, voice, pitch=f"{pitch:+d}Hz", rate=f"{rate:+d}%")
        async for chunk in com.stream():
            if chunk["type"] == "audio":
                data += chunk["data"]
        return data

    mp3 = asyncio.run(synth())
    resampler = av.AudioResampler(format="flt", layout="mono", rate=SAMPLE_RATE)
    parts = []
    with av.open(io.BytesIO(mp3)) as container:
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                parts.append(out.to_ndarray().reshape(-1))
    return np.concatenate(parts) if parts else np.zeros(1, dtype=np.float32)


class Voice:
    """settings: dict con voice_id, pitch, rate. on_start/on_done: callbacks."""

    def __init__(self, settings: dict, on_start, on_done, activity):
        self.settings, self.on_start, self.on_done, self.activity = settings, on_start, on_done, activity
        self.gen = 0                  # cada say/stop invalida lo anterior
        self.speaking = False
        self.proc: subprocess.Popen | None = None
        self.thread: threading.Thread | None = None
        self.lock = threading.Lock()

    def say(self, text: str, voice_id: str | None = None) -> None:
        self.stop()
        with self.lock:
            self.gen += 1
            gen = self.gen
        self.thread = threading.Thread(target=self._speak, args=(text, voice_id or self.settings["voice_id"], gen),
                                       daemon=True)
        self.thread.start()

    def wait(self, timeout: float) -> None:
        """Espera a que termine la frase actual (si hay una)."""
        if self.thread:
            self.thread.join(timeout)

    def stop(self) -> None:
        with self.lock:
            self.gen += 1
            proc, self.proc = self.proc, None
        sd.stop()
        if proc and proc.poll() is None:
            proc.terminate()
        self._set_speaking(False)

    def _set_speaking(self, value: bool) -> None:
        with self.lock:
            if self.speaking == value:
                return
            self.speaking = value
        (self.on_start if value else self.on_done)()

    def _speak(self, text: str, voice_id: str, gen: int) -> None:
        if not voice_id.startswith("sapi:"):
            try:
                audio = _edge_audio(text, voice_id, int(self.settings["pitch"]), int(self.settings["rate"]))
            except Exception as exc:
                self.activity("!", "Voz natural no disponible", f"uso la voz de Windows ({exc})")
                voice_id = FALLBACK
            else:
                if gen != self.gen:
                    return
                self._set_speaking(True)
                sd.play(audio, SAMPLE_RATE)
                end = time.time() + len(audio) / SAMPLE_RATE + 0.3
                while gen == self.gen and time.time() < end:
                    time.sleep(0.05)
                if gen == self.gen:
                    self._set_speaking(False)
                return
        self._speak_sapi(text, voice_id.removeprefix("sapi:"), gen)

    def _speak_sapi(self, text: str, voice: str, gen: int) -> None:
        b64 = base64.b64encode(text.encode("utf-8")).decode()
        rate = max(-10, min(10, round(int(self.settings["rate"]) / 10)))
        script = (
            "Add-Type -AssemblyName System.Speech;"
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            f"try{{$s.SelectVoice('{voice}')}}catch{{}};$s.Rate={rate};"
            f"$s.Speak([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{b64}')))"
        )
        with self.lock:
            if gen != self.gen:
                return
            self.proc = proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                creationflags=subprocess.CREATE_NO_WINDOW)
        self._set_speaking(True)
        proc.wait()
        if gen == self.gen:
            self._set_speaking(False)
