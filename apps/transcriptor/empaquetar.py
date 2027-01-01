"""Prepara Transcriptor.zip para publicarlo, y comprueba que el propio programa lo aceptaría al actualizarse.

    python apps/transcriptor/empaquetar.py [carpeta de salida]
    python apps/transcriptor/empaquetar.py --comprobar-publicada

Lo usa GitHub al aprobar cambios (.github/workflows/transcriptor.yml). La etiqueta de la publicación y
el nombre del archivo tienen que ser exactamente los que muestra al terminar: por ellos encuentran la
versión nueva los ordenadores que ya tienen el Transcriptor.
"""

import hashlib
import os
import re
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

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
    # Git cambia los finales de línea en Windows: se dejan igual para que el ZIP no dependa de dónde se prepara.
    datos = {n: r.read_bytes() if r.suffix == ".ico" else r.read_bytes().replace(b"\r\n", b"\n")
             for n, r in sorted(archivos.items())}
    # Windows, en cambio, no entiende bien un .cmd con finales de línea de Linux.
    datos[actualizar.ARRANQUE] = datos[actualizar.ARRANQUE].replace(b"\n", b"\r\n")
    return datos


def notas() -> str:
    """El apartado de esta versión en NOVEDADES.md."""
    texto = (AQUI / "NOVEDADES.md").read_text(encoding="utf-8")
    apartado = re.search(rf"^## {re.escape(__version__)}\n(.*?)(?=^## |\Z)", texto, re.S | re.M)
    if apartado is None or not actualizar.cambios(apartado[1]):
        raise SystemExit(f"Falta el apartado «## {__version__}» en NOVEDADES.md, con lo nuevo en líneas con guion.")
    return (f"{apartado[1].strip()}\n\nPara instalarlo por primera vez, descarga **{actualizar.PAQUETE}** "
            f"(no «Source code»). Cómo se hace: {actualizar.WEB}\n")


def comprobar_publicada() -> None:
    """Hace lo mismo que un Transcriptor más antiguo: la busca en GitHub, la descarga y la comprueba."""
    def abrir(url: str, espera: int):
        # Las máquinas de GitHub comparten dirección y agotan las consultas anónimas: aquí se identifica.
        permiso = {"Authorization": f"Bearer {os.environ['GH_TOKEN']}"} if "GH_TOKEN" in os.environ and "api." in url else {}
        peticion = urllib.request.Request(url, headers={"User-Agent": "Transcriptor", **permiso})
        return urllib.request.urlopen(peticion, timeout=espera)

    nueva = None
    with tempfile.TemporaryDirectory() as prueba, mock.patch.object(actualizar, "__version__", "0.0.0"), \
            mock.patch.object(actualizar, "_abrir", abrir), mock.patch.dict(os.environ, {"TRANSCRIPTOR_CONFIG": prueba}):
        for _ in range(10):  # GitHub puede tardar un poco en enseñarla
            try:
                nueva = actualizar.comprobar(ahora=True)
            except actualizar.ErrorActualizacion as error:
                print(error)
            if nueva and nueva["numero"] == __version__:
                actualizar.extraer(actualizar.descargar(nueva), Path(prueba) / "p", __version__)
                print(f"La versión {__version__} está publicada y se puede instalar: {nueva['url']}")
                return
            time.sleep(6)
    raise SystemExit(f"La versión {__version__} no aparece como la más reciente. Encuentro: {nueva and nueva['numero']}")


def empaquetar(salida: Path) -> Path:
    datos = contenido()
    for nombre in ("pyproject.toml", "README.md"):
        esperado = f'version = "{__version__}"' if nombre == "pyproject.toml" else f"/transcriptor-v{__version__}/"
        if esperado not in datos[nombre].decode("utf-8"):
            raise SystemExit(f"{nombre} no está puesto a la versión {__version__}.")
    nota = notas()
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
    (salida / "notas.md").write_text(nota, encoding="utf-8")
    return ruta


if __name__ == "__main__":
    if sys.argv[1:] == ["--comprobar-publicada"]:
        comprobar_publicada()
        raise SystemExit
    zip_ = empaquetar(Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd())
    print(f"{zip_}  ({zip_.stat().st_size:,} bytes)")
    print(f"Etiqueta de la publicación: transcriptor-v{__version__}")
    print(f"SHA-256: {hashlib.sha256(zip_.read_bytes()).hexdigest()}")
