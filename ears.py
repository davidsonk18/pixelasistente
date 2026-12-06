"""Oído de Pixel: micrófono -> detector de voz por energía -> faster-whisper."""

from __future__ import annotations

import glob
import logging
import os
import queue
import re
import sys
import threading
import time
from collections import deque

import numpy as np
import sounddevice as sd

# DLLs de CUDA instaladas con pip (nvidia-cublas-cu12, nvidia-cudnn-cu12)
for _d in glob.glob(os.path.join(sys.prefix, "Lib", "site-packages", "nvidia", "*", "bin")):
    os.add_dll_directory(_d)
    os.environ["PATH"] = _d + os.pathsep + os.environ["PATH"]

# (modelo, dispositivo, tipo de cómputo, hilos) en orden de preferencia
WHISPER_OPTIONS = [("large-v3-turbo", "cuda", "int8_float16", 0), ("small", "cpu", "int8", 6)]
HOTWORDS = "Pixel Fortnite Linux Windows Steam Epic Games Minecraft YouTube Discord"

RATE, BLOCK = 16000, 480   # bloques de 30 ms
MIN_START = 0.012          # RMS mínimo para considerar que hablas
NOISE_RATIO = 3.0          # veces por encima del ruido de fondo
START_BLOCKS = 4           # 120 ms de voz seguidos para empezar (ignora golpes y palmadas)
END_SILENCE = 0.8          # segundos de silencio para terminar la frase
PRE_ROLL = 0.3             # audio guardado antes de detectar voz
MIN_SPEECH, MAX_SPEECH = 0.5, 15.0
HALLUCINATIONS = ("subtítulos", "subtitulos", "amara", "suscrib", "gracias por ver")

log = logging.getLogger("pixel.ears")


def load_whisper(activity):
    from faster_whisper import WhisperModel  # import pesado: fuera del arranque
    for name, device, compute, threads in WHISPER_OPTIONS:
        opts = dict(device=device, compute_type=compute, cpu_threads=threads)
        try:
            try:  # sin internet si ya está descargado
                model = WhisperModel(name, local_files_only=True, **opts)
            except Exception:
                activity("↓", f"Descargando oído {name}", "solo la primera vez")
                model = WhisperModel(name, **opts)
            # una transcripción de prueba confirma que CUDA funciona de verdad
            list(model.transcribe(np.zeros(RATE, dtype=np.float32), language="es")[0])
            return model, f"{name} · {'GPU' if device == 'cuda' else 'CPU'}"
        except Exception as exc:
            log.warning("whisper %s/%s no disponible: %s", name, device, exc)
    raise RuntimeError("no se pudo cargar ningún modelo de whisper")


class Ears:
    """app debe tener: emit, set_flag, activity, can_listen, heard."""

    def __init__(self, app):
        self.app = app
        self.model = None
        self.jobs: queue.Queue = queue.Queue()
        threading.Thread(target=self._listen, daemon=True).start()
        threading.Thread(target=self._transcriber, daemon=True).start()

    def _transcriber(self) -> None:
        self.app.emit("mic_status", text="CARGANDO OÍDO…")
        try:
            self.model, label = load_whisper(self.app.activity)
        except Exception as exc:
            self.app.activity("!", "No pude cargar el oído", str(exc))
            self.app.emit("mic_status", text="OÍDO NO DISPONIBLE")
            return
        self.app.set_info("ear", label)
        self.app.activity("◉", f"Oído listo: {label}")
        self.app.emit("mic_status", text=None)
        while True:
            audio = self.jobs.get()
            self.app.set_flag("transcribing", True)
            t = time.time()
            try:
                text = self._transcribe(audio)
            except Exception as exc:
                self.app.activity("!", "Error al transcribir", str(exc))
                text = ""
            self.app.set_flag("transcribing", False)
            if text:
                self.app.heard(text, f"{len(audio) / RATE:.1f} s de audio, transcrito en {time.time() - t:.1f} s")

    def _transcribe(self, audio: np.ndarray) -> str:
        segments, _ = self.model.transcribe(
            audio, language="es", beam_size=3, vad_filter=True, hotwords=HOTWORDS,
            without_timestamps=True, condition_on_previous_text=False)
        parts = [s.text for s in segments if s.no_speech_prob < 0.6 and s.avg_logprob > -1.0]
        text = " ".join(" ".join(parts).split())
        low = text.lower()
        if len(re.sub(r"\W", "", low)) < 2 or any(h in low for h in HALLUCINATIONS):
            return ""
        return text

    def _listen(self) -> None:
        pre = deque(maxlen=int(PRE_ROLL * RATE / BLOCK))
        while True:
            try:
                with sd.InputStream(samplerate=RATE, blocksize=BLOCK, channels=1, dtype="float32") as st:
                    name = sd.query_devices(kind="input")["name"]
                    self.app.set_info("mic", name)
                    self.app.emit("mic_status", text=None if self.model else "CARGANDO OÍDO…")
                    self._loop(st, pre)
            except Exception as exc:  # audífonos apagados, micrófono desconectado…
                log.warning("micrófono no disponible: %s", exc)
                self.app.set_info("mic", "no disponible")
                self.app.emit("mic_status", text="SIN MICRÓFONO · REINTENTANDO…")
                time.sleep(5)

    def _loop(self, stream, pre: deque) -> None:
        floor, loud, quiet, speech, n = 0.004, 0, 0.0, None, 0
        while True:
            block = stream.read(BLOCK)[0][:, 0].copy()
            rms = float(np.sqrt(np.mean(block ** 2)))
            start_thr = max(MIN_START, floor * NOISE_RATIO)
            n += 1
            if n % 3 == 0:
                self.app.emit("level", value=round(min(1.0, rms / (start_thr * 4)), 3))
            if not (self.model and self.app.can_listen()):
                if speech is not None:
                    self.app.set_flag("hearing", False)
                speech, loud = None, 0
                pre.clear()
                continue
            if speech is None:
                pre.append(block)
                if rms > start_thr:
                    loud += 1
                    if loud >= START_BLOCKS:
                        speech, quiet = list(pre), 0.0
                        self.app.set_flag("hearing", True)
                else:
                    loud = 0
                    floor = 0.97 * floor + 0.03 * rms
                continue
            speech.append(block)
            quiet = quiet + BLOCK / RATE if rms < start_thr * 0.6 else 0.0
            length = len(speech) * BLOCK / RATE
            if quiet >= END_SILENCE or length >= MAX_SPEECH:
                self.app.set_flag("hearing", False)
                if length - quiet >= MIN_SPEECH:
                    self.jobs.put(np.concatenate(speech))
                speech, loud = None, 0
                pre.clear()
