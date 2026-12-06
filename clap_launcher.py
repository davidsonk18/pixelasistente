"""Abre a Pixel (pixel.py) al detectar dos palmadas seguidas en el micrófono.

Uso:
    pythonw clap_launcher.py          # escucha en segundo plano (inicio de Windows)
    python  clap_launcher.py --test   # muestra niveles y palmadas detectadas, no abre nada

Una palmada es un pico de volumen corto (< ~90 ms) muy por encima del ruido
de fondo y precedido de silencio. Dos palmadas separadas entre MIN_GAP y
MAX_GAP segundos abren a Pixel; si ya está abierto, pixel.py las usa como
interruptor del micrófono.

La voz también tiene golpes cortos ("p", "t", "k") que parecen palmadas; por eso
la primera palmada debe venir después de un silencio y cualquier sonido largo
(voz) entre las dos palmadas las cancela.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 44100
BLOCK = 1024                 # ~23 ms por bloque
ABS_THRESHOLD = 0.08         # RMS mínimo de una palmada (0..1)
AMBIENT_RATIO = 6.0          # cuántas veces más fuerte que el ruido de fondo
MAX_CLAP_BLOCKS = 4          # una palmada dura como máximo ~90 ms
QUIET_BEFORE = 8             # bloques de silencio (~185 ms) antes de la 1.ª palmada
MIN_GAP, MAX_GAP = 0.15, 0.8  # segundos entre la 1.ª y la 2.ª palmada
COOLDOWN = 3.0               # segundos sin volver a disparar
RETRY_SECONDS = 10           # reintento si el micrófono no está disponible

HERE = Path(__file__).resolve().parent
FACE = HERE / "pixel.py"
PYTHONW = Path(sys.executable).with_name("pythonw.exe")

log = logging.getLogger("clap")


class ClapDetector:
    def __init__(self, on_double_clap, test: bool = False):
        self.on_double_clap = on_double_clap
        self.test = test
        self.ambient = 0.01
        self.loud_blocks = 0
        self.quiet_blocks = 0          # bloques tranquilos seguidos antes del pico actual
        self.quiet_before_peak = 0
        self.last_clap = float("-inf")
        self.last_fire = float("-inf")

    def threshold(self) -> float:
        return max(ABS_THRESHOLD, self.ambient * AMBIENT_RATIO)

    def feed(self, block: np.ndarray, now: float) -> None:
        rms = float(np.sqrt(np.mean(block.astype(np.float64) ** 2)))
        if rms > self.threshold():
            if self.loud_blocks == 0:
                self.quiet_before_peak = self.quiet_blocks
            self.loud_blocks += 1
            self.quiet_blocks = 0
            if self.loud_blocks > MAX_CLAP_BLOCKS:
                self.last_clap = float("-inf")   # sonido largo (voz): cancela la 1.ª palmada
            return
        # Bloque tranquilo: si veníamos de un pico corto, fue una palmada.
        if 0 < self.loud_blocks <= MAX_CLAP_BLOCKS:
            self._clap(now)
        self.loud_blocks = 0
        self.quiet_blocks += 1
        self.ambient = 0.95 * self.ambient + 0.05 * rms
        if self.test:
            bar = "#" * min(60, int(rms / self.threshold() * 30))
            print(f"\rnivel {rms:.3f} umbral {self.threshold():.3f} {bar:<60}", end="")

    def _clap(self, now: float) -> None:
        gap = now - self.last_clap
        if self.test:
            print(f"\n  palmada (separación {gap:.2f}s, silencio previo {self.quiet_before_peak} bloques)")
        if MIN_GAP <= gap <= MAX_GAP and now - self.last_fire > COOLDOWN:
            self.last_fire = now
            self.last_clap = float("-inf")
            self.on_double_clap()
        elif self.quiet_before_peak >= QUIET_BEFORE:
            self.last_clap = now           # candidata a 1.ª palmada
        else:
            self.last_clap = float("-inf")  # pico en medio de otro sonido: no cuenta


def open_face() -> None:
    log.info("doble palmada: abriendo Pixel")
    subprocess.Popen([str(PYTHONW), str(FACE)], cwd=str(HERE))


def listen(detector: ClapDetector) -> None:
    while True:
        try:
            with sd.InputStream(samplerate=SAMPLE_RATE, blocksize=BLOCK,
                                channels=1, dtype="float32") as stream:
                log.info("escuchando en %s", sd.query_devices(kind="input")["name"])
                while True:
                    data, _ = stream.read(BLOCK)
                    detector.feed(data[:, 0], time.monotonic())
        except Exception as exc:  # micrófono desconectado, audífonos apagados, etc.
            log.warning("micrófono no disponible (%s); reintento en %ss", exc, RETRY_SECONDS)
            time.sleep(RETRY_SECONDS)


def main() -> None:
    test = "--test" in sys.argv
    logging.basicConfig(
        filename=None if test else str(HERE / "clap.log"),
        level=logging.INFO,
        format="%(asctime)s %(message)s",
        encoding="utf-8",
    )
    if test:
        print("Modo prueba: aplaude dos veces. Ctrl+C para salir.")
        action = lambda: print("\n  >>> DOBLE PALMADA: aquí se abriría Pixel <<<")
    else:
        action = open_face
    listen(ClapDetector(action, test=test))


if __name__ == "__main__":
    main()
