# Pixel — pendientes y mejoras

Estado al 05/12/2026. Lo marcado con ⚠ son problemas vistos en uso real.

## 1. Probar y calibrar con uso real (prioridad)
- [ ] ⚠ **Palmadas falsas.** Chasquidos de boca o golpes cerca del micrófono a veces cuentan como dos palmadas. Hoy se ignoran si acabas de hablar o si Pixel está trabajando, pero el detector sigue siendo solo por volumen. Hay que grabar palmadas reales y ruidos con `python clap_launcher.py --test` y agregar análisis de frecuencia (las palmadas tienen mucho agudo; la voz y los chasquidos, menos).
- [ ] Calibrar `ABS_THRESHOLD` y `QUIET_BEFORE` en `clap_launcher.py` con tus palmadas reales y con los audífonos G435.
- [ ] Calibrar el detector de voz (`MIN_START`, `END_SILENCE` en `ears.py`) con tu voz real y con ruido de fondo (música, TV, juego).
- [ ] Revisar que Pixel no se active solo con ruido. Si pasa, exigir decir "Pixel" para hablarle (palabra de activación).
- [ ] Probar en uso real que ya no responda "voy a editarlo" sin editar (se arregló con un recordatorio automático; en pruebas funcionó 3 de 3).
- [ ] Probar las voces naturales (menú ⋯ → Cambiar voz) y elegir una. Hoy está en Sabina con tono +10 y velocidad +20.
- [ ] Probar "córrela" con una app de Python real: que aparezca la ventana de permiso y que el "sí" por voz funcione.

## 2. Confiabilidad del modelo (qwen3.5:9b)
- [ ] El 9B a veces dice que hizo algo sin llamar la herramienta. Ya hay comandos fijos (pausar, reanudar, callar, adiós) y un recordatorio para editar. Faltan más comandos fijos en `commands.py`: dormir, conversación nueva, abrir programa o web obvios ("abre YouTube").
- [ ] Guardia general: si la respuesta dice "listo, ya abrí/creé/edité…" y no hubo herramienta en ese turno, pedirle que la llame.
- [ ] El contexto es de 8192 tokens. El prompt y las herramientas usan ~2900 y un archivo de 5.5 KB ~2000, así que conversaciones largas con archivos grandes pueden cortarse. Medir y, si hace falta, subir `num_ctx` (cuidado: cambiarlo recarga el modelo, ~25 s).
- [ ] Con más RAM (32 GB), probar `qwen3.5:35b-a3b` (MoE, más listo) en lugar de `qwen3.5:9b`.

## 3. Archivos y apps que crea Pixel
- [ ] Crear o editar archivos largos tarda 50–70 s porque el modelo escribe todo de golpe. Mostrar el progreso con streaming (contador de líneas en el panel de actividad).
- [ ] Editar archivos de más de 12 000 caracteres: cambiar por partes (buscar y reemplazar) en vez de reescribir todo.
- [ ] Botón "deshacer la última edición" en la interfaz (restaurar el respaldo más reciente de `respaldos/`).
- [ ] Limpiar respaldos viejos automáticamente (p. ej. conservar los últimos 20 por archivo).
- [ ] Si una app .py falla al arrancar, que Pixel ofrezca arreglarla y volver a correrla (hoy recibe el error y lo explica).
- [ ] Panel "Mis archivos" en la interfaz: lista de lo que Pixel creó, con abrir, ver respaldos y quitar de la lista.
- [ ] Apps de varios archivos (carpeta propia en el Escritorio) en vez de un solo archivo.

## 4. Voz y escucha
- [ ] Voz natural SIN internet: Piper o Kokoro (TTS neuronal local en español), para no depender de Microsoft.
- [ ] Interrumpir a Pixel mientras habla (barge-in). Hoy el micrófono se ignora mientras él habla.
- [ ] Respuestas en streaming: empezar a hablar con la primera frase en vez de esperar la respuesta completa.
- [ ] Mientras Pixel trabaja (pensando o escribiendo un archivo) no escucha. Permitir "cancela" por voz.

## 5. Más cosas que pueda hacer
- [ ] Recordatorios y alarmas, clima, controlar volumen, pausar o siguiente en YouTube/Spotify.
- [ ] Leer páginas web completas además de los fragmentos de la búsqueda, para respuestas más detalladas.
- [ ] Siempre respetando: **nada de instalar, descargar ni ejecutar sin tu permiso en el momento** (ver `hands.py`).

## 6. Interfaz
- [ ] Cambiar tu nombre desde la interfaz (hoy está en `settings.json`, clave `name`).
- [ ] Buscar dentro de las conversaciones pasadas desde el panel izquierdo.
- [ ] Renombrar conversaciones (hoy el título es el primer mensaje).
- [ ] Modo pantallita real: pantalla LCD pequeña por USB/HDMI con Pixel en pantalla completa.

## 7. Proyecto
- [ ] Pruebas automáticas (pytest) de lo que ya se probó a mano: `commands.detect`, `commands.yes_no`, el detector de palmadas con audio simulado y los límites de `hands.py` (no salirse del Escritorio, bloquear instaladores).
- [ ] Script de instalación (`instalar.ps1`): crear el venv con uv, instalar `requirements.txt`, bajar el modelo de Ollama y crear el acceso directo de inicio.

## Hecho
- [x] Cara LCD sin pupilas, panel de conversaciones, panel de actividad, pantalla completa.
- [x] Oído con whisper large-v3-turbo en GPU. Cerebro qwen3.5:9b con búsqueda web.
- [x] Dos palmadas como interruptor del micrófono, con aviso por voz ("¡Ya puedo escucharte, David!").
- [x] Comandos fijos sin pasar por el modelo: pausar, reanudar, callar, hablar, adiós (se cierra solo).
- [x] Voces naturales (edge-tts) con selector, tono y velocidad; Sabina como respaldo sin internet.
- [x] Manos (`hands.py`): crear archivos en el Escritorio, editarlos y abrirlos (solo los suyos, con respaldo), abrir webs, YouTube y programas, correr apps propias con permiso. Bloqueo de instaladores.

## Notas técnicas
- Pixel ocupa ~8.8 GB de VRAM (modelo 9B + whisper turbo). Cerrar Pixel antes de jugar.
- El modelo de Ollama se descarga de la GPU a los 15 min sin uso (`keep_alive`).
- `av` está fijado a `<19` porque faster-whisper 1.2 no funciona con PyAV 19.
- `num_ctx` debe ser igual en la precarga y en cada pregunta, o Ollama recarga el modelo.
- El Escritorio real está en OneDrive (`hands.desktop()` lo lee del registro de Windows).
