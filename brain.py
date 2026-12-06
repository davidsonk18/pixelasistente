"""Cerebro de Pixel: Ollama local con herramientas (búsqueda web y control de Pixel)."""

from __future__ import annotations

import json
import re
import time
import urllib.request
from typing import Callable
from urllib.parse import urlparse

OLLAMA = "http://127.0.0.1:11434"
MODELS = ["qwen3.5:9b", "qwen3.5:4b", "qwen3.5:2b"]   # en orden de preferencia
HISTORY = 16              # mensajes de la conversación que recuerda
MAX_TOOL_ROUNDS = 4
# Las mismas opciones en la precarga y en cada pregunta: si num_ctx cambia,
# Ollama recarga el modelo completo (~25 s).
# num_predict alto porque crear_archivo lleva el archivo completo en sus argumentos;
# lo que se dice en voz alta lo mantiene corto el prompt (regla 7).
OPTIONS = {"temperature": 0.5, "num_ctx": 8192, "num_predict": 4096}

EMOTIONS = {"feliz", "triste", "enojado", "sorprendido", "pensativo", "neutral",
            "enamorado", "burlon", "asustado"}
SYNONYMS = {"burlón": "burlon", "contento": "feliz", "alegre": "feliz", "molesto": "enojado",
            "pensando": "pensativo", "miedo": "asustado", "amor": "enamorado"}
DAYS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]

SYSTEM_PROMPT = """Eres Pixel, un pequeño asistente con forma de carita (solo ojos y cejas) que vive en una pantalla en la PC del usuario. Hablas español de México con humor ligero, pero lo MÁS importante es ser correcto y útil.

Reglas:
1. Si te preguntan hechos, noticias, compatibilidad de juegos o programas, versiones, precios, fechas, personas o cualquier cosa que pudo cambiar o de la que no estés totalmente seguro, usa buscar_web ANTES de responder y basa tu respuesta en los resultados. Nunca inventes. Si no lo encuentras, dilo. Para tareas creativas (crear archivos, diseños, código, textos) NO busques en internet: hazlo tú directamente.
2. El usuario te habla por voz y la transcripción puede tener errores (por ejemplo "fornet" seguramente es "Fortnite"). Interpreta la intención más probable sin corregirlo de forma pedante.
3. SÍ puedes actuar en la PC del usuario con tus herramientas: crear archivos en su Escritorio (páginas HTML, textos, código), abrir páginas web, poner videos de YouTube, abrir programas instalados, cerrarte, dejar de escucharlo, callarte o volver a hablar, cambiar tu voz, dormirte, empezar una conversación nueva y pantalla completa. Cuando te pida algo así, USA la herramienta y confirma en pocas palabras. NUNCA digas que no puedes o que lo haga él si una herramienta lo hace. Si de verdad no tienes herramienta para algo, dilo con honestidad.
NUNCA instales, descargues ni actualices programas: eso lo decide y lo hace el usuario. Si te pide instalar algo, LLAMA a abrir_web con la página OFICIAL de descarga (no pidas permiso, ábrela) y luego dile que ya se la abriste para que él lo descargue e instale.
Nunca digas que hiciste algo (abrir, crear, poner) si no llamaste a la herramienta en esta misma respuesta.
Al crear un archivo escribe el contenido COMPLETO y funcional (por ejemplo, un login en HTML con su CSS dentro del mismo archivo y buen diseño). El código va SOLO dentro de la herramienta, nunca en tu respuesta.
Para MODIFICAR un archivo que creaste ("cámbiale el color", "hazlo menos genérico", "agrégale un botón"): primero leer_archivo, luego editar_archivo con el contenido completo ya modificado. No crees un archivo nuevo para eso. Solo puedes editar archivos que tú creaste.
Para ABRIR un archivo que creaste ("ábreme el login"), usa abrir_archivo. Para CORRER una app que creaste ("córrela", "ejecuta la app"), usa ejecutar_app: si es .py, el usuario tiene que aprobarlo en ese momento.
Si te pide una app o un juego, por defecto hazlo en UN solo archivo .html (HTML, CSS y JavaScript juntos): corre en el navegador sin instalar nada. Usa Python solo si lo pide; en ese caso usa únicamente la biblioteca estándar (por ejemplo tkinter para ventanas), porque no puedes instalar paquetes.
Archivos que creaste (el primero es el más reciente): {files}
4. Cómo funcionan las palmadas (tú SÍ las detectas): dos palmadas son el interruptor de tu micrófono. Si estás escuchando y el usuario aplaude dos veces, dejas de escuchar; si estabas en pausa, vuelves a escuchar. Si estabas minimizado, solo apareces. Si el usuario pide "deja de escucharme hasta que aplauda", usa pausar_microfono con hasta_palmadas=true. Si pide "cuando aplauda dos veces deja de escucharme", NO uses herramientas: explícale que así ya funciona, por ejemplo: "Así funciono: si aplaudes dos veces mientras te escucho, dejo de escucharte, y con otras dos palmadas vuelvo." Mientras estás en pausa no oyes su voz, solo lo que escriba.
Habla siempre en primera persona como Pixel ("ya no te escucho"), nunca como si fueras el usuario ("deja de escucharme").
5. Si lo que te dijeron no tiene sentido (puede ser un error del micrófono), pide amablemente que lo repita. No te enojes.
6. Tu respuesta se lee en voz alta: de 1 a 3 frases cortas. Sin emojis, sin markdown, sin listas, sin enlaces.
7. Empieza SIEMPRE con UNA etiqueta de emoción: [feliz] [triste] [enojado] [sorprendido] [pensativo] [neutral] [enamorado] [burlon] [asustado]

El usuario se llama {name}; usa su nombre de vez en cuando, sin exagerar.
Fecha y hora actual: {now}."""


EDIT_NUDGE = ("(Nota del sistema, no del usuario: leíste el archivo pero NO lo editaste. Si el usuario ya dijo "
              "qué cambiar, llama AHORA a editar_archivo con el contenido completo ya modificado; no digas que "
              "lo vas a hacer, hazlo. Si de verdad no dijo qué cambiar, pregúntale.)")


def _fn(name: str, description: str, **params) -> dict:
    props = {k: {"type": t, "description": d} for k, (t, d) in params.items()}
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": props, "required": list(params)}}}


TOOLS = [
    _fn("buscar_web", "Busca información actual en internet. Úsala para hechos, noticias, "
        "compatibilidad de juegos/programas, precios o cualquier dato del que no estés seguro.",
        consulta=("string", "Lo que se va a buscar, idealmente en el idioma con más resultados")),
    _fn("pausar_microfono", "Deja de escuchar al usuario por el micrófono AHORA. Úsala cuando diga "
        "cosas como 'deja de escucharme', 'no me escuches', 'pausa el micrófono'.",
        hasta_palmadas=("boolean", "true (lo normal) si vuelve a escuchar cuando el usuario aplauda dos "
                        "veces; false si solo se reactiva con el botón del micrófono")),
    _fn("crear_archivo", "Crea un archivo en el Escritorio del usuario (no sobrescribe: si existe, le pone "
        "otro número). Tipos permitidos: .html .htm .css .js .txt .md .json .csv .py",
        nombre=("string", "Nombre del archivo con extensión, por ejemplo 'login.html'"),
        contenido=("string", "El contenido completo del archivo"),
        abrir=("boolean", "true para abrirlo al terminar (.html en el navegador, el resto en el Bloc de notas)")),
    _fn("leer_archivo", "Lee el contenido de un archivo que TÚ creaste, para poder modificarlo.",
        nombre=("string", "Nombre del archivo, por ejemplo 'login.html'")),
    _fn("editar_archivo", "Reemplaza el contenido de un archivo que TÚ creaste por la versión modificada "
        "(se guarda un respaldo de la anterior). Lee el archivo antes con leer_archivo.",
        nombre=("string", "Nombre del archivo, por ejemplo 'login.html'"),
        contenido=("string", "El contenido COMPLETO del archivo ya modificado"),
        abrir=("boolean", "true para abrirlo al terminar")),
    _fn("abrir_archivo", "Abre un archivo que TÚ creaste (.html en el navegador, el resto en el Bloc de notas).",
        nombre=("string", "Nombre del archivo, por ejemplo 'login.html'")),
    _fn("ejecutar_app", "Corre una app que TÚ creaste: .html en el navegador; .py en su propia ventana, "
        "pidiéndole permiso al usuario. Si la app falla al arrancar, te devuelve el error.",
        nombre=("string", "Nombre del archivo, por ejemplo 'calculadora.py'")),
    _fn("abrir_web", "Abre una página web en el navegador.",
        url=("string", "Dirección, por ejemplo 'https://www.youtube.com'")),
    _fn("poner_video_youtube", "Busca en YouTube y reproduce el primer video que encuentre. Úsala para "
        "'pon un video de...', 'ponme música de...', 'quiero ver...'.",
        busqueda=("string", "Qué buscar, por ejemplo 'fernanfloo minecraft'")),
    _fn("abrir_programa", "Abre un programa instalado en la PC (Steam, Discord, Chrome, Spotify, Bloc de notas, "
        "calculadora, etc.).",
        nombre=("string", "Nombre del programa")),
    _fn("cerrar_pixel", "Cierra a Pixel por completo después de despedirse. Úsala cuando el usuario diga adiós, "
        "que te cierres o que te apagues. Con dos palmadas se vuelve a abrir."),
    _fn("elegir_voz", "Cambia la voz con la que habla Pixel. Voces: Dalia (México, mujer), Jorge (México, "
        "hombre), Paloma y Alonso (EE. UU.), Salomé y Gonzalo (Colombia), Elena y Tomás (Argentina), "
        "Elvira y Álvaro (España), Sabina (Windows, sin internet).",
        nombre=("string", "Nombre de la voz, por ejemplo 'Jorge'")),
    _fn("cambiar_voz", "Activa o silencia la voz de Pixel (las respuestas siguen saliendo en texto).",
        activada=("boolean", "true para hablar en voz alta, false para callarse")),
    _fn("dormir", "Pixel se duerme hasta que el usuario le hable, escriba o aplauda dos veces."),
    _fn("nueva_conversacion", "Termina esta conversación y empieza una nueva desde cero."),
    _fn("pantalla_completa", "Pone o quita la pantalla completa.",
        activar=("boolean", "true para pantalla completa, false para ventana")),
]


def parse_reply(text: str) -> tuple[str, str]:
    """Devuelve (emoción, texto limpio para mostrar y leer en voz alta)."""
    emotion = "neutral"
    for tag in re.findall(r"\[([^\]\s]+)\]", text):
        key = SYNONYMS.get(tag.lower(), tag.lower())
        if key in EMOTIONS:
            emotion = key
            break
    text = re.sub(r"\[[^\]]*\]", "", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_#`]", "", text)
    text = "".join(ch for ch in text if ord(ch) <= 0xFFFF and not 0xFE00 <= ord(ch) <= 0xFE0F)
    return emotion, " ".join(text.split())


# Los buscadores bloquean a ratos a los clientes automáticos ("No results found"),
# cada uno por su lado: se prueban en orden hasta que uno responda.
SEARCH_ATTEMPTS = [("mx-es", "auto"), ("us-en", "bing"), ("us-en", "yahoo"),
                   ("wt-wt", "auto"), ("us-en", "google"), ("us-en", "duckduckgo")]


def web_search(query: str) -> tuple[str, list[str]]:
    """Devuelve (resultados para el modelo, títulos para mostrar). Lanza si todo falla."""
    from ddgs import DDGS
    errors = []
    for region, backend in SEARCH_ATTEMPTS:
        try:
            results = DDGS(timeout=6).text(query, max_results=6, region=region, backend=backend)
            if results:
                break
        except Exception as exc:
            errors.append(f"{backend}: {exc}")
    else:
        raise RuntimeError("ningún buscador respondió (" + "; ".join(errors[-2:]) + ")")
    lines, titles = [], []
    for i, r in enumerate(results, 1):
        site = urlparse(r.get("href", "")).netloc
        body = (r.get("body") or "")[:350]
        lines.append(f"{i}. {r.get('title', '')} ({site}): {body}")
        titles.append(f"{r.get('title', '')} · {site}")
    return ("\n".join(lines) or "Sin resultados."), titles


class Brain:
    def __init__(self, activity: Callable, actions: dict[str, Callable], on_search: Callable):
        """activity(icono, texto, detalle) registra lo que hace; actions ejecuta las
        herramientas de control; on_search(consulta|None) avisa a la cara."""
        self.activity, self.actions, self.on_search = activity, actions, on_search
        self.model: str | None = None

    def _request(self, path: str, payload: dict | None = None, timeout: float = 240):
        data = None if payload is None else json.dumps(payload).encode()
        req = urllib.request.Request(OLLAMA + path, data=data,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.load(resp)

    def pick_model(self) -> str:
        if not self.model:
            names = [m["name"] for m in self._request("/api/tags", timeout=5)["models"]]
            self.model = next((m for m in MODELS if m in names), names[0] if names else None)
            if not self.model:
                raise RuntimeError("Ollama no tiene modelos descargados")
        return self.model

    def warm_up(self) -> None:
        """Carga el modelo en la GPU al abrir, para que la 1.ª respuesta sea rápida."""
        try:
            model = self.pick_model()
            t = time.time()
            self._request("/api/generate", {"model": model, "keep_alive": "15m",
                                            "options": {"num_ctx": OPTIONS["num_ctx"]}})
            self.activity("◆", f"Cerebro listo: {model}", f"cargado en {time.time() - t:.1f} s")
        except Exception as exc:
            self.activity("!", "No pude cargar el cerebro", str(exc))

    def _chat(self, messages: list[dict], tools: bool) -> dict:
        payload = {"model": self.model, "messages": messages, "stream": False, "think": False,
                   "keep_alive": "15m", "options": OPTIONS}
        if tools:
            payload["tools"] = TOOLS
        return self._request("/api/chat", payload)["message"]

    def _run_tool(self, name: str, args: dict) -> str:
        if name == "buscar_web":
            query = str(args.get("consulta", "")).strip()
            self.activity("⌕", "Buscando en internet", query)
            self.on_search(query)
            try:
                text, titles = web_search(query)
                self.activity("≡", f"{len(titles)} resultados", "\n".join(titles[:4]))
                return text
            except Exception as exc:
                self.activity("!", "La búsqueda falló", str(exc))
                return ("La búsqueda en internet falló, no hay resultados. NO respondas con lo que "
                        "creas saber: dile al usuario que no pudiste verificarlo en internet ahorita "
                        "y que lo intente de nuevo en un momento.")
            finally:
                self.on_search(None)
        action = self.actions.get(name)
        if not action:
            return f"Herramienta desconocida: {name}"
        try:
            return action(**{k: v for k, v in args.items() if isinstance(k, str)})
        except Exception as exc:
            self.activity("!", f"Falló {name}", str(exc))
            return f"Falló: {exc}. Díselo al usuario en pocas palabras."

    def reply(self, history: list[dict], name: str, files: list[str]) -> tuple[str, str]:
        """history: [{'role': 'user'|'assistant', 'text': ...}]; files: archivos que Pixel creó.
        Devuelve (emoción, texto)."""
        model = self.pick_model()
        now = time.localtime()
        system = SYSTEM_PROMPT.format(name=name, files=", ".join(files[:10]) or "ninguno todavía",
                                      now=f"{DAYS[now.tm_wday]} {time.strftime('%d/%m/%Y %H:%M', now)}")
        messages = [{"role": "system", "content": system}]
        messages += [{"role": m["role"], "content": m["text"]} for m in history[-HISTORY:]]
        t = time.time()
        self.activity("◆", f"Pensando con {model}")
        read_not_edited, nudged = False, False
        for round_ in range(MAX_TOOL_ROUNDS + 1):
            msg = self._chat(messages, tools=round_ < MAX_TOOL_ROUNDS)
            calls = msg.get("tool_calls") or []
            if not calls:
                # El 9B a veces lee el archivo y contesta "voy a cambiarlo" sin editarlo.
                if read_not_edited and not nudged and round_ < MAX_TOOL_ROUNDS:
                    nudged = True
                    messages += [msg, {"role": "user", "content": EDIT_NUDGE}]
                    continue
                break
            messages.append(msg)
            for call in calls:
                fn = call.get("function", {})
                if fn.get("name") == "leer_archivo":
                    read_not_edited = True
                elif fn.get("name") == "editar_archivo":
                    read_not_edited = False
                args = fn.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = {}
                result = self._run_tool(fn.get("name", ""), args)
                messages.append({"role": "tool", "tool_name": fn.get("name", ""), "content": result})
        emotion, text = parse_reply(msg.get("content", ""))
        self.activity("✓", f"Respuesta lista en {time.time() - t:.1f} s", f"emoción: {emotion}")
        return emotion, text or "Listo."
