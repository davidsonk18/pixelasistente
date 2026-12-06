"""Corre una app de Python que Pixel creó, en su propia ventana de consola.

Uso: python runner.py <app.py> <archivo_de_error>
Muestra la salida de la app; si termina con error, lo guarda para que Pixel
pueda leerlo y arreglar la app. Al final espera Enter para no cerrar la
ventana antes de que el usuario lea qué pasó.
"""

import subprocess
import sys
from pathlib import Path

target, error_file = Path(sys.argv[1]), Path(sys.argv[2])
print(f"Pixel está ejecutando {target.name}\n" + "-" * 50, flush=True)
proc = subprocess.Popen([sys.executable, "-X", "utf8", str(target)], cwd=target.parent,
                        stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
errors = []
for line in proc.stderr:
    sys.stderr.write(line)
    errors.append(line)
code = proc.wait()
if code:
    error_file.write_text("".join(errors)[-4000:] or f"terminó con código {code}", encoding="utf-8")
print("-" * 50 + f"\nLa app terminó{'' if code == 0 else ' con error'}. Presiona Enter para cerrar esta ventana.")
input()
