"""Ninguna respuesta cae al volcado de JSON. Tooodo es tarjeta.

El 2026-11-25, con las etiquetas ya legibles, el dueño pidio "todo debe ser en cards". Quedaban tres
sitios en la interfaz que pintan `JSON.stringify(v, null, 1)` dentro de un `<pre class="sdf">`:
`reportNode` y dos botones de accion. Los tres se disparan por la MISMA condicion — que no llegue
tarjeta — y la tarjeta no llegaba por dos lineas en `_card_of`:

    if not isinstance(payload, dict):
        return None

Asi que cualquier respuesta que no fuera un diccionario —una lista de candidatos, una cadena, un
numero— se dibujaba como JSON. Y no hacia falta: `cards.cards_of` ya sabia dibujar esas formas. Era
trabajo hecho que se tiraba en la puerta.

Este test fija las dos mitades: que el servicio devuelve tarjeta para TODA forma, y que los tres
volcados de la interfaz siguen siendo lo que son — una ultima red, no el camino normal.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
SERVICIO = (RAIZ / "app" / "service.py").read_text()
JS = (RAIZ / "app" / "web" / "app.js").read_text()

from studio import cards

# Las formas que una herramienta de BioQL devuelve de verdad y que antes no eran diccionarios.
FORMAS = [
    [1, 2, 3],
    ["GLP1R", "GIPR", "GCGR"],
    "No peptide candidates could be generated",
    42,
    3.14,
    None,
    True,
    [],
    [{"candidate_id": 1, "sequence": "ACDEF"}, {"candidate_id": 2, "sequence": "GHIKL"}],
    [[1, 2], [3, 4]],
]


@pytest.mark.parametrize("forma", FORMAS, ids=lambda f: str(f)[:28])
def test_EL_caso_toda_forma_produce_bloques(forma):
    """Si esto falla para una forma, esa forma vuelve a salir como JSON crudo."""
    spec = cards.cards_of(forma, tool="t", meta={})
    bloques = (spec.get("blocks") or []) + [b for s in (spec.get("cards") or [])
                                            for b in (s.get("blocks") or [])]
    assert bloques, f"{forma!r} no produjo ni un bloque"
    assert spec.get("kind"), forma
    assert isinstance(spec.get("title"), str) and spec["title"]


def test_el_servicio_ya_no_se_niega_ante_lo_que_no_es_un_diccionario():
    """El guardia de la causa exacta: el `return None` que alimentaba los tres volcados."""
    i = SERVICIO.index("def _card_of")
    cuerpo = SERVICIO[i:i + 3000]
    # El `return None` de la cabecera ya no esta; el de "no es un dict" tampoco.
    assert "if not isinstance(payload, dict):\n            return None" not in cuerpo
    assert "cards.cards_of(payload" in cuerpo, "una forma no-dict ya no llega a cards_of"


def test_los_volcados_que_quedan_son_una_red_y_lo_dicen():
    """No se borran: si algun dia no hay tarjeta, ensenar los datos es mejor que ensenar nada. Pero
    tienen que decir que son eso, no pasar por el resultado normal."""
    sitios = [m.start() for m in re.finditer(r'JSON\.stringify\([^)]*null, 1\)', JS)]
    assert sitios, "desaparecieron los volcados: entonces una respuesta sin tarjeta no muestra nada"
    for s in sitios:
        ventana = JS[max(0, s - 700):s]
        assert "card" in ventana, f"un volcado sin comprobar antes si hay tarjeta, en {s}"


def test_una_cadena_que_no_es_json_no_revienta():
    """`json.loads` sobre una cadena normal lanza, y antes eso era `return None` -> volcado."""
    i = SERVICIO.index("def _card_of")
    cuerpo = SERVICIO[i:i + 3000]
    assert "payload = body" in cuerpo, "una cadena que no es JSON vuelve a perderse"


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node no instalado")
def test_la_fila_de_estado_no_recorta_un_json_por_la_mitad():
    """Era el ultimo volcado de la interfaz: `JSON.stringify(v).slice(0, 220)`.

    Un JSON cortado a 220 caracteres no es un resumen, es un volcado partido. Ahora los campos se
    dicen en palabras, y un valor ausente se nombra como ausente en vez de aparecer como "null".
    """
    import json as _json
    import shutil as _sh
    import subprocess as _sp

    lineas = JS.split("\n")
    i = next(n for n, x in enumerate(lineas) if x.startswith("function summaryWords("))
    j = next(n for n in range(i + 1, len(lineas)) if lineas[n] == "}")
    prog = "\n".join(lineas[i:j + 1]) + """
console.log(JSON.stringify([
  summaryWords({status:'healthy'}),
  summaryWords({qubits:156, processor:'Heron r2', operational:true}),
  summaryWords({ibm_job_ids:[], is_real_hardware:null}),
  summaryWords({}), summaryWords(null)]));"""
    r = _sp.run([_sh.which("node"), "-e", prog], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    got = _json.loads(r.stdout.strip())
    assert got[0] == "status healthy"
    assert "qubits 156" in got[1] and "Heron r2" in got[1] and "operational" in got[1]
    assert "not given" in got[2], "un null vuelve a salir como null"
    assert "{" not in "".join(got) and "null" not in got[2].replace("not given", "")
    assert got[3] and got[4], "una respuesta vacia debe decirse, no quedarse en blanco"
    # y la causa, fijada
    assert "JSON.stringify(v).slice(0, 220)" not in JS
