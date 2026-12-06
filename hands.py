"""Manos de Pixel: lo que puede hacer en la PC cuando el usuario se lo pide.

Límites a propósito (el modelo puede equivocarse o malinterpretar la voz):
- Archivos: los crea en el Escritorio, solo tipos de texto, sin sobrescribir.
  Solo puede leer y editar los que él mismo creó (lista en archivos_creados.json),
  y antes de cada edición guarda la versión anterior en respaldos/. Nunca borra.
  .html se abre en el navegador y el resto en el Bloc de notas. Solo ejecuta
  apps .py que él creó, y solo si el usuario lo aprueba en ese momento
  (pixel.py pide permiso con una ventana y avisa si el código hace cosas raras).
- Web: solo direcciones http/https.
- Programas: solo accesos directos del menú Inicio (lo que ya tienes instalado),
  sin argumentos.
- Instalar: NUNCA sin el usuario. No abre enlaces directos a instaladores o
  descargables ni instaladores del menú Inicio; a lo más abre la página de
  descarga y el usuario decide si descarga e instala.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import unicodedata
import urllib.parse
import urllib.request
import webbrowser
import winreg
from pathlib import Path

WRITABLE = {".html", ".htm", ".css", ".js", ".txt", ".md", ".json", ".csv", ".py"}
OPEN_IN_BROWSER = {".html", ".htm"}
MAX_FILE_CHARS = 200_000
MAX_EDIT_CHARS = 12_000      # para editar, el archivo entero debe caber en el contexto del modelo
HERE = Path(__file__).resolve().parent
REGISTRY = HERE / "archivos_creados.json"
BACKUPS = HERE / "respaldos"
START_MENUS = [Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
               Path(os.environ["APPDATA"]) / r"Microsoft\Windows\Start Menu\Programs"]
DOWNLOADS = {".exe", ".msi", ".msix", ".msixbundle", ".appx", ".appxbundle", ".bat", ".cmd", ".ps1",
             ".vbs", ".js", ".jar", ".scr", ".reg", ".zip", ".7z", ".rar", ".iso", ".dll", ".com", ".lnk"}
INSTALLER_WORDS = ("setup", "install", "instal", "uninstall", "desinstal", "update", "actualiz")
BUILTIN_APPS = {"bloc de notas": "notepad.exe", "notepad": "notepad.exe", "calculadora": "calc.exe",
                "paint": "mspaint.exe", "explorador": "explorer.exe", "explorador de archivos": "explorer.exe",
                "configuracion": "ms-settings:", "ajustes": "ms-settings:"}


def desktop() -> Path:
    """El Escritorio real (puede estar en OneDrive)."""
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
        return Path(os.path.expandvars(winreg.QueryValueEx(key, "Desktop")[0]))


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in text if unicodedata.category(c) != "Mn").strip()


def create_file(name: str, content: str, open_after: bool = True) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", Path(name.strip()).name).strip(". ")
    path = Path(name)
    if not name or path.suffix.lower() not in WRITABLE:
        return f"No creado: el nombre debe terminar en uno de estos tipos: {', '.join(sorted(WRITABLE))}."
    if len(content) > MAX_FILE_CHARS:
        return "No creado: el contenido es demasiado largo."
    folder = desktop()
    target, n = folder / name, 2
    while target.exists():                     # nunca sobrescribe
        target = folder / f"{path.stem} ({n}){path.suffix}"
        n += 1
    target.write_text(content, encoding="utf-8")
    _register(target)
    if open_after:
        open_file(target)
    return f"Creado en el Escritorio como '{target.name}'" + (" y abierto." if open_after else ".")


# ---------- archivos que Pixel creó: los únicos que puede leer y editar ----------
def _registry() -> list[str]:
    try:
        return json.loads(REGISTRY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _register(path: Path) -> None:
    files = [p for p in _registry() if Path(p) != path] + [str(path)]
    REGISTRY.write_text(json.dumps(files[-50:], ensure_ascii=False, indent=1), encoding="utf-8")


def own_files() -> list[Path]:
    """Archivos creados por Pixel que todavía existen, del más reciente al más viejo."""
    return [Path(p) for p in reversed(_registry()) if Path(p).exists()]


def _own(name: str) -> Path | None:
    key = Path(name.strip()).name.lower()
    return next((p for p in own_files() if p.name.lower() == key), None)


def read_own_file(name: str) -> str:
    path = _own(name)
    if not path:
        return _not_own(name)
    content = path.read_text(encoding="utf-8", errors="replace")
    if len(content) > MAX_EDIT_CHARS:
        return f"'{path.name}' es demasiado grande para editarlo completo ({len(content)} caracteres)."
    return (f"Contenido actual de '{path.name}':\n{content}\n\n"
            "Siguiente paso: si el usuario ya dijo qué cambiar, llama a editar_archivo con el archivo "
            "COMPLETO modificado. No respondas con texto antes de editarlo.")


def edit_own_file(name: str, content: str, open_after: bool = True) -> str:
    """Reescribe un archivo que Pixel creó, guardando antes un respaldo de la versión anterior."""
    path = _own(name)
    if not path:
        return _not_own(name)
    if len(content) > MAX_FILE_CHARS or not content.strip():
        return "No editado: el contenido nuevo está vacío o es demasiado largo."
    BACKUPS.mkdir(exist_ok=True)
    backup = BACKUPS / f"{path.stem}-{time.strftime('%Y%m%d-%H%M%S')}{path.suffix}"
    shutil.copy2(path, backup)
    path.write_text(content, encoding="utf-8")
    if open_after:
        open_file(path)
    return (f"Editado '{path.name}'" + (" y abierto" if open_after else "")
            + f". La versión anterior quedó respaldada en {backup.name}.")


def own_path(name: str) -> Path | None:
    return _own(name)


# Cosas que una app creada por el modelo no debería necesitar; se le avisan al usuario
# en la ventana de permiso antes de ejecutar.
RISKY = [
    (r"\bpip\b|ensurepip|install", "intenta instalar paquetes"),
    (r"\bsubprocess\b|os\.system|os\.popen|os\.startfile", "ejecuta otros programas o comandos"),
    (r"os\.remove|os\.unlink|\.unlink\(|rmtree|os\.rmdir|\.rmdir\(", "borra archivos o carpetas"),
    (r"\brequests\b|urllib|http\.client|\bsocket\b", "se conecta a internet"),
    (r"\bwinreg\b|\bctypes\b", "toca el registro o funciones internas de Windows"),
]


def risks(path: Path) -> list[str]:
    code = path.read_text(encoding="utf-8", errors="replace")
    return [msg for pattern, msg in RISKY if re.search(pattern, code)]


def run_python_app(path: Path, wait: float = 4.0) -> str:
    """Abre la app en una consola nueva. Espera unos segundos por si truena al arrancar."""
    error_file = HERE / "ultimo_error.txt"
    error_file.unlink(missing_ok=True)
    python = HERE / ".venv" / "Scripts" / "python.exe"
    subprocess.Popen([str(python), str(HERE / "runner.py"), str(path), str(error_file)],
                     cwd=str(path.parent), creationflags=subprocess.CREATE_NEW_CONSOLE)
    end = time.time() + wait
    while time.time() < end:
        if error_file.exists():
            time.sleep(0.2)
            return (f"'{path.name}' se ejecutó pero falló al arrancar con este error:\n"
                    + error_file.read_text(encoding="utf-8", errors="replace")
                    + "\nExplícale el error en pocas palabras y ofrece arreglarlo con editar_archivo.")
        time.sleep(0.25)
    return f"'{path.name}' está corriendo en su propia ventana."


def _not_own(name: str) -> str:
    names = ", ".join(p.name for p in own_files()[:10]) or "ninguno"
    return (f"No puedo tocar '{name}': solo edito archivos que yo creé. Mis archivos: {names}.")


def open_file(path: Path) -> None:
    if path.suffix.lower() in OPEN_IN_BROWSER:
        webbrowser.open(path.as_uri())
    else:   # nunca ejecutar (.js o .py se correrían con os.startfile)
        subprocess.Popen(["notepad.exe", str(path)])


def open_url(url: str) -> str:
    url = url.strip()
    if not re.match(r"^[\w.-]+\.[a-z]{2,}", url) and not url.startswith(("http://", "https://")):
        return "No abierto: no es una dirección web."
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    parts = urllib.parse.urlparse(url)
    if parts.scheme not in ("http", "https"):
        return "No abierto: solo direcciones web."
    if Path(urllib.parse.unquote(parts.path)).suffix.lower() in DOWNLOADS:
        return ("No abierto: es un enlace directo a un instalador o descarga. Pixel no instala nada sin "
                "supervisión: abre la página oficial de descarga para que el usuario decida.")
    webbrowser.open(url)
    return f"Abierto en el navegador: {url}"


def play_youtube(query: str) -> str:
    """Busca en YouTube y abre el primer video (o la búsqueda si no lo encuentra)."""
    search = "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": query})
    try:
        req = urllib.request.Request(search, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "es-MX,es"})
        html = urllib.request.urlopen(req, timeout=8).read().decode("utf-8", "ignore")
        match = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})".*?"title":\{"runs":\[\{"text":"(.*?)"\}', html)
    except Exception:
        match = None
    if not match:
        webbrowser.open(search)
        return f"No pude elegir un video; abrí la búsqueda de YouTube de '{query}'."
    try:
        title = json.loads(f'"{match.group(2)}"')   # el título viene escapado como JSON
    except ValueError:
        title = query
    webbrowser.open(f"https://www.youtube.com/watch?v={match.group(1)}")
    return f"Reproduciendo en YouTube: '{title}'."


def open_program(name: str) -> str:
    key = _plain(name)
    if any(w in key for w in INSTALLER_WORDS):
        return "No abierto: Pixel no abre instaladores ni actualizadores; eso lo hace el usuario."
    if key in BUILTIN_APPS:
        os.startfile(BUILTIN_APPS[key])
        return f"Abierto: {name}."
    best = None
    for root in START_MENUS:
        for lnk in root.rglob("*.lnk"):
            title = _plain(lnk.stem)
            if any(w in title for w in INSTALLER_WORDS):
                continue
            if key == title:
                best = lnk
                break
            if key in title and (best is None or len(lnk.stem) < len(best.stem)):
                best = lnk
        if best and _plain(best.stem) == key:
            break
    if not best:
        return f"No encontré ningún programa instalado llamado '{name}'."
    os.startfile(best)
    return f"Abierto: {best.stem}."
