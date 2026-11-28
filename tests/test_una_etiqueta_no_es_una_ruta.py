"""La etiqueta se escribe para leerse; la ruta viaja aparte.

El 2026-11-25 el dueño dijo tres veces que el resultado salia "desordenado como JSON" en su propia
aplicacion. Tenia razon, y no era cuestion de gusto. Medido sobre una validacion de celula real
(job f9525ed7-ac8, 1 001 hojas), de 274 etiquetas en pantalla las 274 eran rutas de campo:

    cell_state_transition_detail.basis: 2 genes up vs 0 down (net activation)
    quantum_compute.qgr_vqe_gpu.optimal_params: 0.7350292869745088, 0.386621827886697, ...
    domain_scores.activity: 0.1196

Una ruta con puntos, dos puntos y un valor ES JSON, solo con otra tipografia. Y tres tablas seguidas
con columnas `sign / source / target` y sin titulo son indistinguibles entre si.

Lo que NO se podia hacer para arreglarlo: tirar la ruta. La regla de la casa es que se vea de donde
sale un numero. Asi que la etiqueta pasa a ser legible y la ruta exacta viaja en `path`, que la
interfaz muestra al pasar el raton. Tras el cambio, de 274 etiquetas quedan 0 con forma de ruta y
275 filas o bloques llevan su `path`.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from studio import cards
from studio.cards import _humano, _parece_ruta


def _etiquetas(spec) -> list[tuple[str, str, str | None]]:
    """(tipo, etiqueta, ruta) de todo lo que lleva etiqueta en una tarjeta."""
    out = []
    for sub in (spec.get("cards") or [spec]):
        for b in sub.get("blocks") or []:
            if b.get("type") == "facts":
                for r in b.get("rows") or []:
                    out.append(("facts", r.get("label") or "", r.get("path")))
            elif b.get("type") == "absent":
                out.append(("absent", b.get("what") or "", b.get("path")))
            elif b.get("type") == "table" and b.get("label"):
                out.append(("table", b["label"], b.get("path")))
            elif b.get("type") == "status":
                out.append(("status", b.get("where") or "", b.get("path")))
    return out


_FORMA_DE_RUTA = re.compile(r"[a-z0-9]\.[a-z_]|^[a-z_]+_[a-z_]+$")


def _parece_json(e: str) -> bool:
    return bool(e) and bool(_FORMA_DE_RUTA.search(e)) and " · " not in e


PAYLOAD = {
    "validations": {"pharmacology": {"ai_reasoning": "x" * 300, "domain_scores": {"activity": 0.1196}},
                    "metabolic_route": {"flux": None, "note": None}},
    "quantum_compute": {"qgr_vqe_gpu": {"optimal_params": [0.735, 0.386, 0.078, 0.522, 0.223, 1.108, 0.9]}},
    "cell_state_transition_detail": {"basis": "2 genes up vs 0 down", "n_genes_up": 2},
    "grn_edges": [{"source": "A", "target": "B", "sign": 1}, {"source": "B", "target": "C", "sign": -1}],
}


def test_EL_caso_ninguna_etiqueta_tiene_forma_de_ruta():
    """La medida que define el cambio: 274 de 274 antes, 0 despues."""
    malas = [(t, e) for t, e, _ in _etiquetas(cards.cards_of(PAYLOAD, tool="quantum_cell_validate", meta={}))
             if _parece_json(e)]
    assert not malas, malas


def test_la_ruta_exacta_no_se_pierde():
    """Hacer legible la etiqueta no puede costar la procedencia."""
    etqs = _etiquetas(cards.cards_of(PAYLOAD, tool="quantum_cell_validate", meta={}))
    con_ruta = [x for x in etqs if x[2]]
    assert con_ruta, "ninguna etiqueta conserva su ruta: se perdio la procedencia"
    for _, _, ruta in con_ruta:
        assert "." in ruta or "_" in ruta or "[" in ruta, ruta


def test_un_vector_de_numeros_se_dibuja_no_se_escribe():
    """Veinte flotantes a doble precision en una frase no se leen: se saltan."""
    spec = cards.cards_of(PAYLOAD, tool="quantum_cell_validate", meta={})
    bl = [b for sub in (spec.get("cards") or [spec]) for b in (sub.get("blocks") or [])]
    curvas = [b for b in bl if b.get("type") == "series"]
    assert curvas, "el vector de parametros sigue siendo una frase"
    assert len(curvas[0]["points"]) == 7
    # los valores van COMPLETOS: redondear aqui cambiaria lo que el resultado dice
    assert curvas[0]["points"][0] == [0, 0.735]


def test_una_lista_corta_sigue_siendo_una_fila():
    """Tres numeros se leen de un vistazo; dibujarlos seria ruido."""
    spec = cards.cards_of({"ci90": [4.0, 9.1]}, tool="t", meta={})
    bl = [b for sub in (spec.get("cards") or [spec]) for b in (sub.get("blocks") or [])]
    assert not [b for b in bl if b.get("type") == "series"]


def test_una_tabla_dice_de_que_es():
    spec = cards.cards_of(PAYLOAD, tool="quantum_cell_validate", meta={})
    bl = [b for sub in (spec.get("cards") or [spec]) for b in (sub.get("blocks") or [])]
    tablas = [b for b in bl if b.get("type") == "table"]
    assert tablas, "no se genero ninguna tabla con este payload"
    for t in tablas:
        assert t.get("label"), f"tabla sin titulo: columnas {t.get('columns')}"


def test_una_frase_escrita_a_mano_no_se_reescribe():
    """`_humano` reescribe mayusculas y separadores. A un descargo escrito a mano eso le cambia el
    enfasis, y paso con "what this number is NOT" del motor de MD."""
    assert not _parece_ruta("what this number is NOT")
    assert _parece_ruta("admet.logp") and _parece_ruta("optimal_params")


def test_las_siglas_no_se_capitalizan_a_lo_bruto():
    assert _humano("quantum_compute.qgr_vqe_gpu") == "Quantum compute · QGR VQE GPU"
    assert _humano("admet.logp") == "ADMET · logP"
    assert _humano("x.iptm") == "X · ipTM"


def test_la_fontaneria_no_llega_a_la_etiqueta():
    """`value`, `data`, `result`, `detail`… no dicen nada a quien lee."""
    assert _humano("result.value") == "Value"
    assert _humano("payload.data.binding_energy") == "Binding energy"


def test_un_veredicto_repetido_se_dice_una_vez():
    """BioQL repite el mismo veredicto bajo dos ramas y salian dos lineas identicas seguidas."""
    p = {"a": {"status": "DISCORDANT — FLAG for review"}, "b": {"status": "DISCORDANT — FLAG for review"}}
    spec = cards.cards_of(p, tool="t", meta={})
    bl = [b for sub in (spec.get("cards") or [spec]) for b in (sub.get("blocks") or [])]
    palabras = [b["word"] for b in bl if b.get("type") == "status"]
    assert len(palabras) == len(set(palabras)), palabras


def test_dos_veredictos_DISTINTOS_siguen_saliendo_los_dos():
    p = {"a": {"status": "CONCORDANT"}, "b": {"status": "DISCORDANT — FLAG for review"}}
    spec = cards.cards_of(p, tool="t", meta={})
    bl = [b for sub in (spec.get("cards") or [spec]) for b in (sub.get("blocks") or [])]
    assert len({b["word"] for b in bl if b.get("type") == "status"}) == 2
