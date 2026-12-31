"""Prepara Transcriptor.zip para publicarlo, y comprueba que el propio programa lo aceptaría al actualizarse.

    python apps/transcriptor/empaquetar.py [carpeta de salida]

La etiqueta de la publicación y el nombre del archivo tienen que ser exactamente los que muestra
al terminar: por ellos encuentran la versión nueva los ordenadores que ya tienen el Transcriptor.
"""

import hashlib
import sys
import tempfile
import time
import zipfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

from transcriptor import __version__, actualizar  # noqa: E402

SUELTOS = (actualizar.ARRANQUE, "README.md", "pyproject.toml", ".env.ejemplo")
TIPOS = {".py", ".js", ".css", ".html", ".ico"}


def contenido() -> dict[str, bytes]:
    archivos = {n: AQUI / n for n in SUELTOS} | {"LICENSE": AQUI.parents[1] / "LICENSE"}
    for ruta in (AQUI / "transcriptor").rglob("*"):
        if ruta.suffix in TIPOS and ruta.is_file():
            archivos[ruta.relative_to(AQUI).as_posix()] = ruta
    datos = {n: r.read_bytes() for n, r in sorted(archivos.items())}
    # Windows no entiende bien un .cmd con finales de línea de Linux.
    datos[actualizar.ARRANQUE] = datos[actualizar.ARRANQUE].replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return datos


def empaquetar(salida: Path) -> Path:
    datos = contenido()
    for nombre in ("pyproject.toml", "README.md"):
        esperado = f'version = "{__version__}"' if nombre == "pyproject.toml" else f"/transcriptor-v{__version__}/"
        if esperado not in datos[nombre].decode("utf-8"):
            raise SystemExit(f"{nombre} no está puesto a la versión {__version__}.")
    ruta = salida / actualizar.PAQUETE
    # La fecha importa: si dos versiones tuvieran la misma, al descomprimir una encima de la otra Python
    # podría seguir usando lo que ya tenía preparado de la anterior.
    fecha = time.localtime()[:6]
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for nombre, cuerpo in datos.items():
            z.writestr(zipfile.ZipInfo(f"Transcriptor/{nombre}", fecha), cuerpo, zipfile.ZIP_DEFLATED)
    with tempfile.TemporaryDirectory() as prueba:
        actualizar.extraer(ruta.read_bytes(), Path(prueba) / "p", __version__)
        actualizar.preparar(Path(prueba) / "p", AQUI, __version__)
    return ruta


if __name__ == "__main__":
    zip_ = empaquetar(Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd())
    print(f"{zip_}  ({zip_.stat().st_size:,} bytes)")
    print(f"Etiqueta de la publicación: transcriptor-v{__version__}")
    print(f"SHA-256: {hashlib.sha256(zip_.read_bytes()).hexdigest()}")
