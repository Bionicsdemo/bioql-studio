"""Un PNG de BioQL no lleva el prefijo dos veces.

Visto en la pasada visual del 2026-11-21: la molecula 2D de una corrida real salia con un icono de imagen rota,
porque el `src` era `data:image/png;base64,data:image/png;base64,...`. BioQL manda el PNG a veces pelado y a veces
ya como data: URL, y la interfaz lo prefijaba a ciegas en cinco sitios.

Dos guardias: uno estatico (nadie vuelve a concatenar el prefijo fuera del ayudante) y uno de comportamiento
(el ayudante deja pasar una data: URL y prefija un base64 pelado). El de comportamiento necesita node; si no
esta, se salta y lo dice.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
JS = (RAIZ / "app" / "web" / "app.js").read_text(encoding="utf-8")
PREFIJO = "data:image/png;base64,"


def test_el_prefijo_solo_vive_en_el_ayudante():
    """El literal aparece UNA vez: dentro de `pngSrc`. Cualquier otra concatenacion es el defecto."""
    lineas = [(i, l) for i, l in enumerate(JS.splitlines(), 1)
              if PREFIJO in l and not l.lstrip().startswith("//")]
    assert len(lineas) == 1, f"el prefijo aparece fuera del ayudante: {lineas}"
    assert "function pngSrc(" in JS


def test_ningun_sitio_concatena_un_png_directamente():
    """`"data:image/png;base64," + algo` es justo la forma que duplicaba. Todos pasan por `pngSrc`."""
    # La unica concatenacion permitida es la del propio ayudante (la que antepone si falta el prefijo).
    malos = [(i, l.strip()) for i, l in enumerate(JS.splitlines(), 1)
             if re.search(r"data:image/png;base64,\"\s*\+", l)
             and "return s.startsWith" not in l]
    assert not malos, f"concatenacion directa del prefijo: {malos}"


def test_los_cinco_sitios_usan_el_ayudante():
    usos = len(re.findall(r"\bpngSrc\(", JS))
    assert usos >= 5, f"se esperan al menos 5 usos de pngSrc y hay {usos}"


@pytest.mark.skipif(shutil.which("node") is None, reason="node no esta instalado")
def test_el_ayudante_no_duplica_ni_pierde_nada():
    """Se extrae la funcion del fichero y se ejecuta con node: el comportamiento, no el texto."""
    m = re.search(r"function pngSrc\(v\) \{.*?\n\}", JS, re.S)
    assert m, "no se encuentra pngSrc"
    programa = m.group(0) + (
        "\nconsole.log(JSON.stringify(["
        "pngSrc('iVBORw0KGgo='),"
        "pngSrc('data:image/png;base64,iVBORw0KGgo='),"
        "pngSrc(null),"
        "pngSrc(undefined)"
        "]));")
    r = subprocess.run(["node", "-e", programa], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stderr
    dentro = json.loads(r.stdout)
    assert dentro[0] == PREFIJO + "iVBORw0KGgo=", "un base64 pelado debe llevar el prefijo una vez"
    assert dentro[1] == PREFIJO + "iVBORw0KGgo=", "una data: URL debe pasar tal cual, sin duplicarse"
    assert dentro[1].count(PREFIJO) == 1
    assert dentro[2] == PREFIJO and dentro[3] == PREFIJO, "un valor vacio no debe romper la funcion"
