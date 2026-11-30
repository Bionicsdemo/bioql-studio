"""27.015 llamadas encadenadas, dibujadas como una pared de la palabra "absent".

El registro firmado tiene 22 campos y **seis están vacíos en el 96-99% de las
llamadas** — medido sobre las últimas 3.000:

    approved_by      99%   no hizo falta aprobación: la ruta era gratis
    wanted_hardware  99%   nadie pidió QPU real
    findings         99%   el verificador no encontró nada que señalar
    job_id           98%   no era un trabajo en segundo plano
    group            97%   no formaba parte de un lote
    args             96%   la llamada no llevaba argumentos

La regla de la tarjeta es buena y se queda: **nunca una celda en blanco**, que
se leería como "cero" o "no pasó nada" cuando la verdad es "aquí no aplica".
Pero cuando una columna sale `absent` en TODAS las filas, el bloque `absent`
ya lo dice una vez —"every row", con su motivo— y la columna sólo repite la
palabra tantas veces como filas haya, empujando los datos de verdad fuera de
la pantalla.

Lo que desaparece no es información: es su repetición. Y donde la celda SÍ
informa —una columna con valor en unas filas y no en otras— se queda, porque
sólo ella dice CUÁLES.
"""
import json
from pathlib import Path

import pytest

from studio import cards


def _tabla(payload, tool=None):
    tb = [b for b in cards.card(payload, tool=tool)["blocks"] if b.get("type") == "table"]
    return tb[0] if tb else None


FILAS = [
    {"tool": "a", "state": "RESOLVED", "seconds": 1.0, "job_id": None, "findings": [], "verdict": "clean"},
    {"tool": "b", "state": "RESOLVED", "seconds": 2.0, "job_id": None, "findings": [], "verdict": "clean"},
    {"tool": "c", "state": "RESOLVED", "seconds": 3.0, "job_id": "x7", "findings": [], "verdict": "clean"},
]


def test_una_columna_vacia_en_todas_las_filas_no_se_dibuja():
    t = _tabla({"rows": FILAS})
    assert t is not None
    assert not any("findings" in c for c in t["columns"]), (
        "`findings` esta vacio en las tres filas: la columna solo repite 'absent'"
    )


def test_la_que_informa_se_queda():
    """`job_id` vale en una fila y no en otras: la celda dice CUALES."""
    t = _tabla({"rows": FILAS})
    assert any("job" in c.lower() for c in t["columns"]), (
        "quitarla borraria la unica señal de que la fila 2 si tuvo trabajo de fondo"
    )
    i = next(i for i, c in enumerate(t["columns"]) if "job" in c.lower())
    assert t["rows"][0][i] == cards.ABSENT_CELL
    assert t["rows"][2][i] == "x7"


def test_la_regla_de_la_celda_en_blanco_sigue_entera():
    t = _tabla({"rows": FILAS})
    for fila in t["rows"]:
        for celda in fila:
            assert celda != "" and celda is not None, "volvio la celda en blanco"


def test_el_motivo_sigue_dicho_una_vez_y_con_su_columna():
    bloques = cards.card({"rows": FILAS})["blocks"]
    au = [b for b in bloques if b.get("type") == "absent"]
    nombres = " ".join(str(b.get("what")) for b in au).lower()
    assert "findings" in nombres, (
        "si se quita la columna y nadie nombra el campo, la informacion SI se perdio"
    )
    de_findings = next(b for b in au if "findings" in str(b.get("what")).lower())
    assert "every row" in str(de_findings.get("why"))


def test_no_se_vacia_la_tabla_entera():
    """Si TODAS las columnas estuvieran vacias no queda tabla: mejor dejarla."""
    vacias = [{"a": None, "b": None}, {"a": None, "b": None}]
    t = _tabla({"rows": vacias})
    assert t is None or len(t["columns"]) == 2, (
        "una tabla sin columnas no se puede leer ni exportar; con todo vacio se deja como estaba"
    )


@pytest.mark.skipif(not Path(
    "/Users/heinzjungbluth/Library/Application Support/BioQL Studio/runs.jsonl").exists(),
    reason="sin registro en esta maquina")
def test_sobre_el_registro_de_verdad():
    p = Path("/Users/heinzjungbluth/Library/Application Support/BioQL Studio/runs.jsonl")
    L = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    api = [e for e in L if str(e.get("tool", "")).startswith(("api_", "render_", "quantum_"))][-8:]
    if len(api) < 3:
        pytest.skip("no hay suficientes llamadas homogeneas")
    t = _tabla({"rows": api}, tool="studio_record")
    assert t is not None
    for fuera in ("approved_by", "wanted_hardware"):
        assert not any(fuera in c for c in t["columns"]), f"{fuera} sale vacio en todas y sigue dibujandose"
    assert any("tool" in c for c in t["columns"]) and any("state" in c for c in t["columns"]), (
        "se llevo por delante las columnas que si tienen el dato"
    )
