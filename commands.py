"""Comandos que Pixel debe obedecer SIEMPRE, sin depender del modelo de lenguaje.

Un modelo de 9B a veces contesta "ya no te escucho" sin usar la herramienta
(imita sus respuestas anteriores). Estos comandos se reconocen con reglas fijas
antes de llamar al modelo; todo lo demás sigue yendo al modelo.
"""

from __future__ import annotations

import random
import re
import unicodedata
from dataclasses import dataclass


@dataclass
class Command:
    action: str        # pause | resume | voice_off | voice_on | explain_claps | close
    replies: tuple     # variantes de respuesta; {name} = nombre del usuario
    emotion: str = "neutral"

    def reply(self, name: str) -> str:
        return random.choice(self.replies).format(name=name)


EXPLAIN = Command("explain_claps", (
    "Así funciono, {name}: si aplaudes dos veces mientras te escucho, dejo de escucharte, y con otras dos palmadas vuelvo.",
    "¡Ya funciona así, {name}! Dos palmadas y dejo de escucharte; otras dos y regreso.",
), "feliz")
PAUSE = Command("pause", (
    "Listo, {name}, ya no te escucho. Aplaude dos veces cuando quieras que vuelva.",
    "Va, me tapo los oídos. Dos palmadas y regreso, {name}.",
))
RESUME = Command("resume", ("¡Ya puedo escucharte, {name}!", "¡Aquí estoy otra vez, {name}! Te escucho."), "feliz")
VOICE_OFF = Command("voice_off", ("Va, me quedo calladito. Te respondo por escrito.",))
VOICE_ON = Command("voice_on", ("¡Ya puedo hablar otra vez, {name}!",), "feliz")
CLOSE = Command("close", (
    "¡Adiós, {name}! Aplaude dos veces cuando me necesites.",
    "¡Nos vemos, {name}! Con dos palmadas regreso.",
), "feliz")

# Despedida: solo si la frase ES la despedida ("adiós", "ya, adiós Pixel"),
# no si la menciona ("¿cómo se dice adiós en inglés?").
_BYE = r"(adios|bye|nos vemos|hasta luego|hasta manana|chao|chau|me voy)"
_CLOSE = (rf"^(ok |bueno |ya |va |gracias )*{_BYE}( {_BYE})*( pixel)?$"
          r"|\bcierrate\b|\bapagate\b|\bcierra (el programa|la app|la aplicacion|pixel|la ventana)\b"
          r"|\b(ya )?te puedes (ir|cerrar)\b")

_NEGATED = r"\bno (dejes|te pongas|pauses|te calles|hables menos)\b"
RULES = [
    (lambda t: re.search(_CLOSE, t), CLOSE),
    # "cuando aplauda, deja de escucharme": pide una regla, no pausar ahora
    (lambda t: "palmad" in t and re.search(r"\bcuando\b|\bsi (yo )?(te )?(doy|de|aplaudo)\b", t)
               and "hasta que" not in t, EXPLAIN),
    # Whisper a veces se come el "de": "dejes escucharme". Con "para" no se permite
    # porque "para escuchar música" no es un comando.
    (lambda t: re.search(r"\bdej(a|as|e|es|en) (de )?(escuchar|oir)\w*|\b(para|pares|pare) de (escuchar|oir)\w*"
                         r"|\bno me (escuches|oigas|sigas escuchando)\b|\bponte en pausa\b|\bpausate\b"
                         r"|\b(pausa|apaga|desactiva)\w* (el|tu) (micro\w*|mic|oido)|\btapate los oidos\b", t), PAUSE),
    (lambda t: re.search(r"\bvuelve a escuchar\w*|\bescuchame (de nuevo|otra vez)\b"
                         r"|\b(reactiva|enciende|prende|activa)\w* (el|tu) (micro\w*|mic|oido)", t), RESUME),
    (lambda t: re.search(r"\bcallate\b|\b(ya no|no) hables\b|\bdeja de hablar\b|\bsilencia(te)?\b"
                         r"|\b(apaga|quita)\w* (la|tu) voz\b", t), VOICE_OFF),
    (lambda t: re.search(r"\b(vuelve a hablar|habla (otra vez|de nuevo)|(activa|prende|enciende)\w* (la|tu) voz)\b", t),
     VOICE_ON),
]


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")   # sin acentos
    return " ".join(re.sub(r"[^\w\s]", " ", text).split())


def yes_no(text: str) -> bool | None:
    """Respuesta a una pregunta de permiso: True (sí), False (no) o None (no se entendió)."""
    t = normalize(text)
    if re.match(r"^(no|nel|cancela\w*|mejor no|detente|para|espera)\b", t):
        return False
    if re.match(r"^(si|sip|simon|dale|claro|ok|okay|va|adelante|hazlo|ejecuta\w*|correlo|corre\w*|por supuesto)\b", t):
        return True
    return None


def detect(text: str) -> Command | None:
    t = normalize(text)
    if re.search(_NEGATED, t):
        return None
    for match, command in RULES:
        if match(t):
            return command
    return None
