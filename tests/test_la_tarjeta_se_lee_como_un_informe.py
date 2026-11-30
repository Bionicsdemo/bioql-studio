"""Ciencia buena, presentada como una pared.

El 2026-11-30 el dueño miró un resultado que contenía FEP/RBFE alquímico contra
Wang 2015 JACS (red Tyk2 completa, OpenFE HREX+MBAR en A100), la frontera de
ventaja cuántica medida contra FCI exacto, sitio de metabolismo sobre Zaretzki,
y las fases clínicas con sus intervalos — y dijo que eran "mensajes de errores
o datos faltantes" y que una farma no podría trabajar con eso.

No eran errores. Era todo resultados. Lo que fallaba era la presentación:
veinte tablas sin jerarquía, booleanos sueltos y `0.3333333337000839`.

Un investigador abre un resultado y necesita cuatro cosas EN ESTE ORDEN:
qué dice · sobre qué se apoya · qué NO es · y luego el detalle.

Esto vigila que la cabecera diga la verdad, no que exista: una cabecera que
saca el número de otro campo es peor que ninguna.
"""
import json

import pytest

from studio import cards, cards_informe

CLINICO = {
    "status": "COMPLETE",
    "clinical_viable": False,
    "clinical_risk": {"cumulative_approval": {"value": 0.027, "ci90": [0.0, 0.077]}},
    "program_decision": {
        "available": True, "decision": "NO-GO",
        "economics": {"eNPV": -53.4, "eNPV_ci90": [-56.9, -50.2]},
    },
    "disclaimer": "Cohort estimate with calibrated uncertainty. NOT a per-molecule guarantee.",
    "method": "Calibrated clinical-risk model: isotonic-calibrated LightGBM on ChEMBL max_phase",
}


def _cabecera(payload, tool=None):
    bs = cards.card(payload, tool=tool)["blocks"]
    return next((b for b in bs if b.get("path") == "__informe__"), None)


def test_la_cabecera_va_la_primera():
    bs = cards.card(CLINICO, tool="pipeline_clinical_trial")["blocks"]
    assert bs and bs[0].get("path") == "__informe__", (
        "enterrada entre tablas no sirve de nada: es lo que alguien lee para "
        "saber si el resto le interesa"
    )


def test_el_veredicto_es_la_conclusion_y_no_el_estado_del_trabajo():
    c = _cabecera(CLINICO)
    v = next(r for r in c["rows"] if r["label"] == "Veredicto")
    assert v["value"] == "NO-GO", (
        "`status: COMPLETE` es que el TRABAJO acabo, no que la ciencia dijera que si; "
        "ponerlo donde alguien busca la conclusion le dice lo contrario de lo que hay"
    )


def test_un_booleano_no_es_un_veredicto():
    c = _cabecera(CLINICO)
    assert not any(str(r["value"]) in ("True", "False") for r in c["rows"]), (
        "`clinical_viable: False` impreso como 'False' no dice nada a nadie"
    )


def test_el_titular_lleva_su_intervalo():
    c = _cabecera(CLINICO)
    e = next(r for r in c["rows"] if r["label"] == "eNPV")
    assert "90%" in e["value"] and "-56.9" in e["value"], (
        "un eNPV sin su intervalo es una estimacion disfrazada de medida"
    )


def test_un_nombre_ambiguo_no_se_ensena():
    """Dos sitios con el mismo nombre y distinto valor: elegir uno es inventar cual manda."""
    ambiguo = {"a": {"cumulative_approval": 0.027}, "b": {"cumulative_approval": 0.70}}
    assert cards_informe._unico(ambiguo, ("cumulative_approval",),
                                sirve=lambda x: cards_informe._num(x) is not None) is None


def test_el_valor_sale_del_dict_honesto():
    """El campo plano es null a proposito; el numero vive en `.value`."""
    tox = {"toxicity_risk": None,
           "toxicity_risk_honest": {"value": 0.6667, "provenance": "Bionics ADMET"}}
    c = _cabecera(tox)
    assert c is not None, "la tarjeta de toxicologia salia SIN titular teniendo uno"
    assert any("0.6667" in str(r["value"]) for r in c["rows"])


def test_el_limite_se_dice():
    bs = cards.card(CLINICO, tool="pipeline_clinical_trial")["blocks"]
    lim = [b for b in bs if b.get("label") == "Lo que este numero NO es"]
    assert lim, "sin el limite, una cifra de cohorte se lee como una prediccion por molecula"
    assert "NOT a per-molecule" in lim[0]["text"]


def test_sin_nada_que_encabezar_no_se_inventa_cabecera():
    assert cards_informe.informe_blocks({"cosas": [1, 2, 3]}, set()) == []


# ------------------------------------------------------------------ los numeros

@pytest.mark.parametrize("crudo,esperado", [
    (0.3333333337000839, 0.333333),
    (-4.73436529325789, -4.73437),
    (393.4430000000002, 393.443),
    (0.52, 0.52),
    (14, 14),
    (True, True),
])
def test_seis_cifras_en_pantalla(crudo, esperado):
    assert cards._legible(crudo) == esperado


def test_un_numero_muy_pequeno_no_se_vuelve_cero():
    """`muy pequeno` y `cero` son cosas distintas."""
    r = cards._legible(6.148255238258571e-10)
    assert r != 0 and "e-10" in str(r)


def test_el_csv_lleva_el_valor_entero():
    filas = [{"x": 0.3333333337000839}, {"x": 1.0}]
    t = next(b for b in cards.card({"rows": filas})["blocks"] if b["type"] == "table")
    assert t["rows"][0][0] == 0.333333, "la pantalla recorta"
    assert t["rows_exact"][0][0] == 0.3333333337000839, (
        "el fichero que alguien analiza NO se recorta: recortar en los dos seria "
        "perdida de informacion disfrazada de limpieza"
    )
