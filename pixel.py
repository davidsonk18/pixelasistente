"""Pixel: carita animada (solo ojos y cejas) con la que platicas por voz o texto.

- Cara e interfaz: ui/index.html dentro de una ventana pywebview (WebView2).
- Oído: ears.py (micrófono + faster-whisper).
- Cerebro: brain.py (Ollama local + búsqueda web + herramientas de control).
- Voz: voice.py (voces naturales de Microsoft o la de Windows sin internet).
- Comandos fijos (pausar, reanudar, callar): commands.py, sin pasar por el modelo.
- Conversaciones: store.py, en la carpeta conversaciones/.

Solo corre una instancia: si se abre otra (p. ej. por las dos palmadas), le
avisa a la existente por UDP local para que despierte y se cierra.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import json
import logging
import socket
import threading
import time
from collections import deque
from pathlib import Path

import webview

import commands
import hands
from brain import Brain
from ears import Ears
from store import Store
from voice import FALLBACK as FALLBACK_VOICE, VOICES, Voice

HERE = Path(__file__).resolve().parent
SETTINGS = HERE / "settings.json"
IPC_PORT = 47321
VOICE_SAMPLE = "¡Hola! Soy Pixel. ¿Así te gusta cómo hablo?"

log = logging.getLogger("pixel")


class Settings(dict):
    DEFAULTS = {"mic": True, "voice": True, "top": False, "sidebar": True, "activity": True,
                "voice_id": FALLBACK_VOICE, "pitch": 0, "rate": 0, "name": "David"}

    def __init__(self):
        super().__init__(self.DEFAULTS)
        try:
            self.update(json.loads(SETTINGS.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass

    def set(self, key: str, value) -> None:
        self[key] = value
        SETTINGS.write_text(json.dumps(self), encoding="utf-8")


class Api:
    """Lo que la página puede llamar (window.pywebview.api.*)."""

    def __init__(self, app: "App"):
        self._app = app

    def ready(self):
        return self._app.on_ready()

    def send_text(self, text: str):
        self._app.ask(text, "texto")

    def set_option(self, name: str, value):
        self._app.set_option(name, value)

    def voices(self):
        return VOICES

    def answer_confirm(self, value: bool):
        self._app.answer_confirm(bool(value))

    def view_pending_code(self):
        if self._app.confirm_path:
            hands.open_file(self._app.confirm_path)   # .py se abre en el Bloc de notas, no se ejecuta

    def preview_voice(self, voice_id: str):
        self._app.voice.say(VOICE_SAMPLE, voice_id)

    def list_conversations(self):
        return self._app.store.list()

    def open_conversation(self, cid: str):
        return self._app.open_conversation(cid)

    def new_conversation(self):
        return self._app.new_conversation()

    def delete_conversation(self, cid: str):
        return self._app.delete_conversation(cid)

    def pointer(self):
        pt = ctypes.wintypes.POINT()
        ctypes.windll.user32.GetPhysicalCursorPos(ctypes.byref(pt))
        return [pt.x, pt.y]

    def fullscreen(self):
        self._app.window.toggle_fullscreen()

    def minimize(self):
        self._app.window.minimize()

    def close(self):
        self._app.voice.stop()
        self._app.window.destroy()


class App:
    def __init__(self, ipc: socket.socket):
        self.settings = Settings()
        self.flags = {"hearing": False, "transcribing": False, "thinking": False, "speaking": False}
        self.info = {"brain": "cargando…", "ear": "cargando…", "mic": "…"}
        self.paused_until_clap = False
        self.mute_until = 0.0
        self.last_interaction = time.time()
        self.last_heard = 0.0   # cuándo se transcribió tu última frase
        self.ready = False
        self.log: deque = deque(maxlen=300)
        self.store = Store(HERE / "conversaciones")
        self.conv = Store.new()
        self.pending_new = False
        self.pending_close = False
        self.confirm_event: threading.Event | None = None   # hay una pregunta de permiso abierta
        self.confirm_answer = False
        self.confirm_path: Path | None = None
        self.window = webview.create_window(
            "Pixel", url=str(HERE / "ui" / "index.html"), js_api=Api(self),
            width=1180, height=720, min_size=(460, 360), frameless=True,
            background_color="#020507", on_top=self.settings["top"])
        self.brain = Brain(self.activity, {
            "pausar_microfono": self._tool_pause_mic,
            "cambiar_voz": self._tool_voice,
            "dormir": self._tool_sleep,
            "nueva_conversacion": self._tool_new_conversation,
            "pantalla_completa": self._tool_fullscreen,
            "elegir_voz": self._tool_pick_voice,
            "crear_archivo": self._tool_create_file,
            "leer_archivo": self._tool_read_file,
            "editar_archivo": self._tool_edit_file,
            "abrir_archivo": self._tool_open_file,
            "ejecutar_app": self._tool_run_app,
            "abrir_web": self._tool_open_url,
            "poner_video_youtube": self._tool_youtube,
            "abrir_programa": self._tool_open_program,
            "cerrar_pixel": self._tool_close,
        }, on_search=lambda q: self.emit("searching", query=q))
        self.voice = Voice(self.settings, lambda: self.set_flag("speaking", True),
                           self._done_speaking, self.activity)
        self.ears = Ears(self)
        threading.Thread(target=self._warm_up, daemon=True).start()
        threading.Thread(target=self._ipc_loop, args=(ipc,), daemon=True).start()

    # ---------- puente con la página ----------
    def emit(self, type_: str, **data) -> None:
        if not self.ready:
            return
        try:
            self.window.evaluate_js(f"window.pixel && pixel.on({json.dumps({'type': type_, **data})})")
        except Exception:
            pass  # la ventana se está cerrando

    def on_ready(self) -> dict:
        self.ready = True
        return {"settings": dict(self.settings), "paused": self.paused_until_clap,
                "info": self.info, "activity": list(self.log), "conversation": self.conv}

    def activity(self, icon: str, text: str, detail: str = "") -> None:
        item = {"time": time.strftime("%H:%M:%S"), "icon": icon, "text": text, "detail": detail}
        self.log.append(item)
        log.info("%s %s %s", icon, text, detail.replace("\n", " | "))
        self.emit("activity", item=item)

    def set_info(self, key: str, value: str) -> None:
        self.info[key] = value
        self.emit("info", info=self.info)

    def set_flag(self, name: str, value: bool) -> None:
        self.flags[name] = value
        self.emit(name, value=value)

    def set_option(self, name: str, value) -> None:
        if name not in Settings.DEFAULTS:
            return
        if name == "voice_id":
            if value not in {v["id"] for v in VOICES}:
                return
            self.activity("♪", "Voz cambiada", next(v["name"] for v in VOICES if v["id"] == value))
        elif name in ("pitch", "rate"):
            value = max(-50, min(50, int(value)))
        elif name == "name":
            value = str(value).strip()[:30] or Settings.DEFAULTS["name"]
        else:
            value = bool(value)
        self.settings.set(name, value)
        if name == "top":
            self.window.on_top = bool(value)
        if name == "voice" and not value:
            self.voice.stop()
        if name == "mic":
            self.paused_until_clap = False
            self.activity("◉", "Micrófono encendido" if value else "Micrófono apagado")
        self._push_state()

    def _push_state(self) -> None:
        self.emit("state", settings=dict(self.settings), paused=self.paused_until_clap)

    def can_listen(self) -> bool:
        f = self.flags
        busy = f["speaking"] or f["transcribing"] or (f["thinking"] and not self.confirm_event)
        return (self.settings["mic"] and not self.paused_until_clap and time.time() > self.mute_until
                and not busy)

    # ---------- conversaciones ----------
    def open_conversation(self, cid: str) -> dict:
        self.conv = self.store.load(cid)
        self.activity("☰", "Conversación abierta", self.conv["title"])
        return self.conv

    def new_conversation(self) -> dict:
        self.conv = Store.new()
        self.emit("conversation", conversation=self.conv)
        self.emit("conversations", items=self.store.list())
        return self.conv

    def delete_conversation(self, cid: str) -> list:
        self.store.delete(cid)
        if self.conv["id"] == cid:
            self.new_conversation()
        return self.store.list()

    # ---------- conversación ----------
    def heard(self, text: str, detail: str) -> None:
        self.last_heard = time.time()
        self.activity("◉", "Te escuché", f"«{text}»  ({detail})")
        self.ask(text, "voz")

    def ask(self, text: str, source: str) -> None:
        text = text.strip()
        if not text:
            return
        if self.confirm_event:   # está esperando un "sí" o "no"
            answer = commands.yes_no(text)
            if answer is None:
                self.activity("?", "Espero un sí o un no", f"«{text}»")
            else:
                self.answer_confirm(answer)
            return
        if self.flags["thinking"]:
            self.activity("…", "Sigo pensando la respuesta anterior", f"ignoré: «{text}»")
            return
        self.last_interaction = time.time()
        if source == "texto":
            self.activity("✎", "Me escribiste", f"«{text}»")
        self.voice.stop()
        conv = self.conv
        msg = self.store.append(conv, "user", text)
        self.emit("message", conv_id=conv["id"], message=msg)
        self.emit("conversations", items=self.store.list())
        command = commands.detect(text)
        if command:   # se obedece siempre, sin preguntarle al modelo
            self.activity("⚙", "Comando reconocido", command.action)
            self._run_command(command.action)
            self.say_line(command.reply(self.settings["name"]), command.emotion)
            if self.pending_close:
                self.close_after_goodbye()
            return
        self.set_flag("thinking", True)
        threading.Thread(target=self._answer, args=(conv,), daemon=True).start()

    def _run_command(self, action: str) -> None:
        if action == "pause":
            self._tool_pause_mic(True)
        elif action == "resume":
            self.paused_until_clap = False
            if not self.settings["mic"]:
                self.set_option("mic", True)
            self.activity("◉", "Te escucho de nuevo")
            self._push_state()
        elif action in ("voice_off", "voice_on"):
            self._tool_voice(action == "voice_on")
        elif action == "close":
            self.pending_close = True

    def _answer(self, conv: dict) -> None:
        history = [{"role": m["role"], "text": m["text"]} for m in conv["messages"]]
        try:
            emotion, text = self.brain.reply(history, self.settings["name"],
                                             [p.name for p in hands.own_files()])
        except Exception as exc:
            self.activity("!", "Error del cerebro", str(exc))
            emotion, text = "triste", "Ups, no me pude conectar a mi cerebro. ¿Está abierto Ollama?"
        self.set_flag("thinking", False)
        self.say_line(text, emotion, conv)
        if self.pending_new:
            self.pending_new = False
            self.new_conversation()
        if self.pending_close:
            self.close_after_goodbye()

    def close_after_goodbye(self) -> None:
        """Espera a que termine de despedirse, se duerme y cierra la ventana."""
        self.paused_until_clap = True   # que no escuche mientras se despide
        self.activity("⏻", "Cerrando Pixel", "dos palmadas para volver a abrirme")

        def run():
            self.voice.wait(15)
            self.emit("sleep")
            time.sleep(1.5)
            self.window.destroy()
        threading.Thread(target=run, daemon=True).start()

    def say_line(self, text: str, emotion: str = "neutral", conv: dict | None = None) -> None:
        """Pixel dice algo: lo guarda en la conversación, lo muestra y lo lee en voz alta."""
        conv = conv or self.conv
        msg = self.store.append(conv, "assistant", text, emotion)
        self.emit("message", conv_id=conv["id"], message=msg)
        self.emit("conversations", items=self.store.list())
        self.emit("reply", emotion=emotion)
        if self.settings["voice"] and text:
            self.voice.say(text)

    def _done_speaking(self) -> None:
        self.mute_until = time.time() + 0.4  # no escucharse a sí mismo
        self.set_flag("speaking", False)

    def _warm_up(self) -> None:
        self.brain.warm_up()
        if self.brain.model:
            self.set_info("brain", f"{self.brain.model} · Ollama")

    # ---------- herramientas que el cerebro puede usar ----------
    def _tool_pause_mic(self, hasta_palmadas: bool = True) -> str:
        if hasta_palmadas:
            self.paused_until_clap = True
            self.activity("⚙", "Micrófono en pausa", "vuelvo a escuchar con dos palmadas")
        else:
            self.settings.set("mic", False)
            self.activity("⚙", "Micrófono apagado", "se reactiva con el botón o la tecla M")
        self._push_state()
        if hasta_palmadas:
            return ("Hecho: ya NO escuchas al usuario. Confírmalo en primera persona, por ejemplo: "
                    "'Listo, ya no te escucho. Cuando quieras que vuelva, aplaude dos veces.'")
        return ("Hecho: micrófono apagado. Confírmalo en primera persona, por ejemplo: "
                "'Listo, apagué mi micrófono. Actívalo con el botón cuando quieras.'")

    def _tool_voice(self, activada: bool = True) -> str:
        self.settings.set("voice", bool(activada))
        self.activity("⚙", "Voz activada" if activada else "Voz silenciada")
        self._push_state()
        if activada:
            return "Hecho: voz activada. Confírmalo, por ejemplo: '¡Ya puedo hablar otra vez!'"
        return "Hecho: voz silenciada. Confírmalo, por ejemplo: 'Va, me quedo calladito; te respondo por escrito.'"

    def _tool_sleep(self) -> str:
        self.activity("⚙", "Me voy a dormir", "despierto si me hablas, escribes o aplaudes")
        threading.Timer(3.0, lambda: self.emit("sleep")).start()  # después de despedirse
        return "Hecho: te dormirás en unos segundos. Despídete, por ejemplo: 'Buenas noches, despiértame cuando me necesites.'"

    def _tool_new_conversation(self) -> str:
        self.pending_new = True
        self.activity("⚙", "Empezaré una conversación nueva")
        return "Hecho: al terminar esta respuesta empieza una conversación nueva. Confírmalo en pocas palabras."

    def _tool_pick_voice(self, nombre: str = "") -> str:
        key = nombre.strip().lower()
        for v in VOICES:
            if key and (key in v["name"].lower() or v["name"].lower() in key):
                self.set_option("voice_id", v["id"])
                return (f"Hecho: ahora hablas con la voz de {v['name']} ({v['desc']}). "
                        f"Confírmalo, por ejemplo: '¿Qué tal suena mi nueva voz?'")
        names = ", ".join(f"{v['name']} ({v['desc']})" for v in VOICES)
        return f"No encontré esa voz. Dile cuáles hay: {names}."

    def _tool_create_file(self, nombre: str = "", contenido: str = "", abrir: bool = True) -> str:
        result = hands.create_file(str(nombre), str(contenido), bool(abrir))
        self.activity("✎", "Crear archivo", result)
        return result + " Confírmalo en una frase, sin repetir el código."

    def _tool_read_file(self, nombre: str = "") -> str:
        result = hands.read_own_file(str(nombre))
        ok = result.startswith("Contenido")
        self.activity("☰", "Leyendo archivo" if ok else "No pude leer el archivo",
                      str(nombre) if ok else result)
        if ok:
            self.activity("✎", "Escribiendo la versión nueva", "puede tardar un minuto")
        return result

    def _tool_edit_file(self, nombre: str = "", contenido: str = "", abrir: bool = True) -> str:
        result = hands.edit_own_file(str(nombre), str(contenido), bool(abrir))
        self.activity("✎", "Editar archivo", result)
        return result + " Confírmalo en una frase, sin repetir el código."

    def _tool_open_file(self, nombre: str = "") -> str:
        path = hands.own_path(str(nombre))
        if not path:
            return hands._not_own(str(nombre))
        hands.open_file(path)
        self.activity("↗", "Abrir archivo", path.name)
        return f"Abierto '{path.name}'" + (" en el navegador." if path.suffix.lower() in hands.OPEN_IN_BROWSER
                                           else " en el Bloc de notas.")

    def _tool_run_app(self, nombre: str = "") -> str:
        path = hands.own_path(str(nombre))
        if not path:
            return hands._not_own(str(nombre))
        ext = path.suffix.lower()
        if ext in hands.OPEN_IN_BROWSER:   # las apps web corren en el navegador, aisladas
            hands.open_file(path)
            self.activity("▶", "App web abierta", path.name)
            return f"'{path.name}' abierta en el navegador."
        if ext != ".py":
            return f"'{path.name}' no es una app que se pueda ejecutar (solo .html o .py)."
        if not self.confirm(f"¿Ejecuto {path.name}?", path, hands.risks(path)):
            self.activity("✕", "No ejecuté la app", path.name)
            return "El usuario NO dio permiso: la app no se ejecutó. Confírmale que no la corriste."
        self.activity("▶", "Ejecutando app", path.name)
        result = hands.run_python_app(path)
        self.activity("▶" if "falló" not in result else "!", "App", result.splitlines()[0])
        return result

    def confirm(self, question: str, path: Path, warnings: list[str]) -> bool:
        """Pregunta al usuario (ventana + voz) y espera su respuesta hasta 60 s."""
        self.confirm_answer, self.confirm_path = False, path
        self.confirm_event = event = threading.Event()
        self.activity("?", "Te pido permiso", question)
        self.emit("confirm", title=question, warnings=warnings)
        self.emit("reply", emotion="curioso")
        if self.settings["voice"]:
            self.voice.say(question + (" Ojo: " + ", ".join(warnings) + "." if warnings else "")
                           + " Dime sí o no.")
        event.wait(60)
        self.confirm_event = None
        self.emit("confirm_close")
        return self.confirm_answer

    def answer_confirm(self, value: bool) -> None:
        if self.confirm_event:
            self.confirm_answer = value
            self.activity("✓" if value else "✕", "Me diste permiso" if value else "Me dijiste que no")
            self.confirm_event.set()

    def _tool_open_url(self, url: str = "") -> str:
        result = hands.open_url(str(url))
        self.activity("↗", "Abrir página", result)
        return result

    def _tool_youtube(self, busqueda: str = "") -> str:
        self.activity("▶", "Buscando en YouTube", str(busqueda))
        result = hands.play_youtube(str(busqueda))
        self.activity("▶", "YouTube", result)
        return result

    def _tool_open_program(self, nombre: str = "") -> str:
        result = hands.open_program(str(nombre))
        self.activity("↗", "Abrir programa", result)
        return result

    def _tool_close(self) -> str:
        self.pending_close = True
        return "Hecho: te cerrarás al terminar de hablar. Despídete en una frase corta."

    def _tool_fullscreen(self, activar: bool = True) -> str:
        self.emit("fullscreen", value=bool(activar))
        self.activity("⚙", "Pantalla completa" if activar else "Modo ventana")
        return "Hecho. Confírmalo en pocas palabras."

    # ---------- dos palmadas (las detecta clap_launcher.py y avisa por UDP) ----------
    def _ipc_loop(self, ipc: socket.socket) -> None:
        while True:
            msg, _ = ipc.recvfrom(64)
            if msg == b"wake":
                self._on_claps()

    def _on_claps(self) -> None:
        """Dos palmadas = interruptor del micrófono.
        En pausa o con el micrófono apagado -> vuelve a escuchar.
        Minimizado -> solo aparece. Escuchando -> pausa hasta otras dos palmadas."""
        name = self.settings["name"]
        hwnd = ctypes.windll.user32.FindWindowW(None, "Pixel")
        minimized = bool(hwnd and ctypes.windll.user32.IsIconic(hwnd))
        listening = not (self.paused_until_clap or not self.settings["mic"] or minimized)
        f = self.flags
        if listening and (f["hearing"] or f["transcribing"] or f["thinking"]
                          or time.time() - self.last_heard < 3):
            # Pausar justo cuando le acabas de hablar o mientras trabaja no tiene sentido:
            # casi seguro fue un ruido (chasquido de boca, golpe en la mesa) y no palmadas.
            self.activity("👏", "Ignoré unas palmadas", "me estabas hablando o yo estaba trabajando; "
                          "para pausarme ahora usa el botón del micrófono")
            return
        try:
            self.window.restore()
            self.window.show()
            self.window.on_top = True
            self.window.on_top = self.settings["top"]
        except Exception:
            pass
        self.emit("wake")
        if self.paused_until_clap or not self.settings["mic"]:
            self.activity("👏", "Dos palmadas: te escucho de nuevo")
            self._run_command("resume")
            self.say_line(f"¡Ya puedo escucharte, {name}!", "feliz")
        elif minimized:
            self.activity("👏", "Dos palmadas: ¡aquí estoy!")
            self.say_line(f"¡Aquí estoy, {name}!", "feliz")
        else:
            self.activity("👏", "Dos palmadas: dejo de escucharte", "otras dos palmadas para reactivarme")
            self._tool_pause_mic(True)
            self.say_line(f"Va, {name}, ya no te escucho. Dos palmadas y regreso.")
        self.last_interaction = time.time()


def main() -> None:
    logging.basicConfig(filename=str(HERE / "pixel.log"), level=logging.INFO,
                        format="%(asctime)s %(name)s %(message)s", encoding="utf-8")
    for noisy in ("httpx", "faster_whisper", "primp", "ddgs"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    ipc = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        ipc.bind(("127.0.0.1", IPC_PORT))
    except OSError:  # ya hay un Pixel abierto: despiértalo y sal
        ipc.sendto(b"wake", ("127.0.0.1", IPC_PORT))
        return
    App(ipc)
    webview.start()


if __name__ == "__main__":
    main()
