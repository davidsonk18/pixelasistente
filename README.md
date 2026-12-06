# Pixel

Carita animada estilo pantallita LCD (solo ojos y cejas) que vive en tu PC. Le hablas por voz o le escribes,
te contesta con voz y gestos, busca en internet y hace cosas en tu PC: crear y editar archivos en el Escritorio,
abrir webs, poner videos de YouTube, abrir programas y correr las apps que te hace (con tu permiso).
Todo el "cerebro" corre local con Ollama.

## Requisitos
- Windows 11, GPU NVIDIA (probado con RTX 3060 12 GB), micrófono.
- [Ollama](https://ollama.com) con el modelo `qwen3.5:9b`: `ollama pull qwen3.5:9b`
- [uv](https://docs.astral.sh/uv/) y Python 3.12.

## Instalación
```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```
La primera vez descarga el modelo de whisper (`large-v3-turbo`, ~1.6 GB).

## Uso
```powershell
.venv\Scripts\pythonw.exe pixel.py            # abre a Pixel
.venv\Scripts\pythonw.exe clap_launcher.py    # dos palmadas lo abren (ponlo en el inicio de Windows)
.venv\Scripts\python.exe clap_launcher.py --test   # ver niveles y palmadas detectadas
```

- **Dos palmadas:** abren a Pixel. Ya abierto, son el interruptor del micrófono.
- **Teclas:** F11 pantalla completa, M micrófono, Ctrl+N conversación nueva.
- **Menú ⋯:** cambiar voz (voces naturales de Microsoft, necesitan internet; o Sabina sin internet), siempre encima.
- **"Adiós" o "ciérrate":** se despide y se cierra.

## Archivos
| Archivo | Qué hace |
|---|---|
| `pixel.py` | App principal (ventana pywebview, estado, herramientas, palmadas) |
| `brain.py` | Ollama + prompt + definición de herramientas + búsqueda web |
| `ears.py` | Micrófono, detector de voz y transcripción con faster-whisper |
| `voice.py` | Voz (edge-tts o SAPI) |
| `commands.py` | Comandos que se obedecen sin pasar por el modelo (pausar, adiós…) |
| `hands.py` | Acciones en la PC, con sus límites de seguridad |
| `runner.py` | Corre las apps .py que crea Pixel en su propia consola |
| `store.py` | Conversaciones guardadas en `conversaciones/` |
| `clap_launcher.py` | Detector de dos palmadas en segundo plano |
| `ui/index.html` | Cara SVG, chat, paneles |

## Seguridad
Pixel **no instala, descarga ni ejecuta nada sin permiso**. Solo crea archivos de texto en el Escritorio y
nunca sobrescribe. Solo edita, abre o corre archivos que él mismo creó, y guarda un respaldo antes de cada
edición. Las apps .py se corren únicamente si las apruebas en ese momento. Detalles en `hands.py`.

Pendientes en [TODO.md](TODO.md).
