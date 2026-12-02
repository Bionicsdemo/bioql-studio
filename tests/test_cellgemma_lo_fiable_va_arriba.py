"""CellGemma en una tarjeta, con lo que la hace fiable arriba y no enterrado.

El fixture `fixtures/cellgemma_real.json` es la respuesta de verdad de
`/api/cellgemma/predict` para IFN-gamma en celulas T (2026-12-01, dataset
`parse`, celula base de PBMC construida aqui). No hay ni un numero inventado, y
por eso sostiene las dos afirmaciones incomodas de este fichero.

Lo que habia antes de este detector, medido pasando ESTE fixture por
`cards.card()`: salia tarjeta, pero la de respaldo. Titulo "Result", subtitulo
"18 top-level field(s)", un bloque de `facts` y OCHO bloques de texto SIN
TITULO. El Jaccard entre dos corridas identicas quedaba suelto entre ellos, el
aviso de que el resultado es de via y no de gen no aparecia, y
`published_quality` se dibujaba como AUSENTE teniendo valor.

Y dos cosas que solo se ven con el dato real, no con uno sintetico:

  - `jaccard_between_two_identical_runs` viene POR DIRECCION
    ({'genes_up': 0.333, 'genes_down': 0.707}), no como un escalar. Pasarlo por
    un formateador de numeros imprimia el dict entero en medio de la frase.
  - `perturbation` NO trae "IFNG": trae el bloque entero del grafo de
    conocimiento que se le dio al modelo, cientos de lineas de "IFNG functional
    IFNGR1". Dibujarlo entero convierte la tarjeta en un muro.

MOLEVERA / BIOQL
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from studio import cards

FIX = Path(__file__).parent / "fixtures" / "cellgemma_real.json"

# El caso ALB: el guardia de expresion se abstiene POR el modelo, porque el
# modelo no sabe. Medido el 2026-12-01: con ALB (expresion 0,000) el canal de
# knockdown devuelve 1317 genes movidos, mas que con MYC.
ABSTENIDO = {
    "available": False,
    "dataset": "k562",
    "expression_guard": {"mean_expression": 0.0074, "threshold": 0.05, "cell_line": "K562"},
    "why_it_was_not_asked": (
        "ALB has mean expression 0.0074 in K562: below 0.05, so inhibiting it cannot do "
        "anything. It does not know how to abstain, so we abstain here"
    ),
    "what_to_do": "pick a cell line where the target is expressed",
}

FENOCOPIA = {
    "available": True,
    "is_a_phenocopy_not_the_peptide": {
        "what_was_asked": "the effect of a peptide on this target",
        "what_was_predicted": "knockdown of MYC",
        "why_it_is_valid": "a functional antagonist approximates knocking the target down",
        "what_it_does_NOT_cover": [
            "dose-response: a knockdown is near-total loss",
            "effects of the peptide itself: immunogenicity, membrane lysis",
            "if the peptide is an agonist, knockdown is the WRONG mechanism",
        ],
        "docking_affinity_kcal": -9.4,
        "affinity_is_not_an_input_to_the_model": "CellGemma does not use it",
    },
    "cellgemma": {"genes_up": ["NOP16", "NOLC1"], "genes_down": ["GART"], "n_up": 10, "n_down": 7},
}


@pytest.fixture(scope="module")
def real() -> dict:
    return json.loads(FIX.read_text())


def _tarjeta(payload: dict) -> dict:
    return cards.card(payload, tool="api_cellgemma_predict")


def _por_tipo(c: dict, tipo: str) -> list[dict]:
    return [b for b in c["blocks"] if b.get("type") == tipo]


def _palabras(c: dict) -> list[str]:
    return [b.get("word") for b in _por_tipo(c, "status")]


def _plano(c: dict) -> str:
    return json.dumps(c, default=str, ensure_ascii=False)


# ── lo que hace fiable el resultado, en la banda de los avisos ──────────────

def test_el_aviso_de_que_es_de_via_y_no_de_gen_sale_como_estado(real):
    c = _tarjeta(real)
    assert "PATHWAY LEVEL" in _palabras(c)


def test_el_jaccard_por_direccion_se_lee_como_numeros_no_como_un_dict(real):
    """El fallo concreto: el dict impreso en medio de la frase."""
    c = _tarjeta(real)
    aviso = next(b["where"] for b in _por_tipo(c, "status") if b["word"] == "PATHWAY LEVEL")
    assert "0.707" in aviso and "0.333" in aviso
    assert "{" not in aviso and "genes_up" not in aviso


def test_la_celula_base_propia_se_declara(real):
    assert "OUR BASELINE" in _palabras(_tarjeta(real))


def test_la_exactitud_publicada_se_DIBUJA_y_no_se_da_por_ausente(real):
    """Era el fallo mas caro: una exactitud que parece no medida se lee como
    mejor de lo que es."""
    c = _tarjeta(real)
    plano = _plano(c)
    assert "0.56" in plano                      # el valor que trae el reparto
    ausentes = " ".join(str(b.get("what", "")) for b in _por_tipo(c, "absent"))
    assert "uality" not in ausentes             # ni "Published quality" ni "Calidad"


def test_de_donde_viene_la_senal_se_dibuja(real):
    c = _tarjeta(real)
    etiquetas = [b.get("label") for b in _por_tipo(c, "facts")]
    assert any("senal" in str(x) for x in etiquetas), etiquetas
    assert "SMILES" in _plano(c)                # la respuesta: la estructura, no el nombre


# ── el muro de texto del grafo de conocimiento ──────────────────────────────

def test_la_perturbacion_no_vuelca_el_grafo_entero(real):
    """`perturbation` trae cientos de lineas. Solo su primera linea se dibuja."""
    bruto = str(real.get("perturbation") or "")
    assert bruto.count("\n") > 50, "el fixture ya no tiene el bloque del grafo: revisar"
    c = _tarjeta(real)
    fila = next(r for b in _por_tipo(c, "facts") if b.get("label") == "Lo que se corrio"
                for r in b["rows"] if r["field"] == "perturbacion")
    assert fila["value"] == "Gene knockdown: IFNG"
    assert len(_plano(c)) < 20000, "la tarjeta volvio a ser un muro"


# ── la abstencion ───────────────────────────────────────────────────────────

def test_una_abstencion_del_guardia_SE_VE_con_la_expresion_medida():
    c = _tarjeta(ABSTENIDO)
    assert "NOT ASKED" in _palabras(c)
    donde = next(b["where"] for b in _por_tipo(c, "status") if b["word"] == "NOT ASKED")
    assert "0.0074" in donde                       # la expresion medida
    assert "0.05" in donde                         # y el umbral contra el que se compara
    assert "pick a cell line" in donde             # que hacer


def test_una_abstencion_no_se_disfraza_de_respuesta():
    c = _tarjeta(ABSTENIDO)
    assert not _por_tipo(c, "table"), "no hay genes que ensenar: no se dibuja la tabla"


# ── la fenocopia ────────────────────────────────────────────────────────────

def test_la_fenocopia_se_declara_con_lo_que_no_cubre():
    c = _tarjeta(FENOCOPIA)
    assert "PHENOCOPY" in _palabras(c)
    plano = _plano(c)
    assert "knockdown of MYC" in plano
    assert "agonist" in plano                      # el limite que invierte el mecanismo
    assert "does not use it" in plano              # la afinidad no entra al modelo


def test_los_conteos_de_genes_son_enteros():
    """"10.00 genes" se lee como una medida con precision que no tiene."""
    c = _tarjeta(FENOCOPIA)
    etq = next(b["label"] for b in _por_tipo(c, "table"))
    assert "10 suben" in etq and "7 bajan" in etq
    assert "10.00" not in etq


# ── que no se reclame lo que no es ──────────────────────────────────────────

def test_un_payload_que_no_es_de_cellgemma_no_se_toca():
    from studio import cards_cellgemma
    for ajeno in ({"admet_classical": {"logp": 2.1}}, {"docking": {"poses": []}},
                  {"available": True, "dataset": "k562"}, [], "texto", None, 7):
        assert cards_cellgemma.cellgemma_blocks(ajeno, set()) == []


def test_acepta_la_respuesta_envuelta_en_result():
    from studio import cards_cellgemma
    assert cards_cellgemma.cellgemma_blocks({"result": ABSTENIDO}, set())


def test_lo_dibujado_se_marca_consumido_y_no_se_vuelca_dos_veces(real):
    """Si una ruta no se marca, el recorrido generico repite el mismo arbol debajo."""
    from studio import cards_cellgemma
    consumed: set[str] = set()
    cards_cellgemma.cellgemma_blocks(real, consumed)
    for ruta in ("sampling_noise", "published_quality", "signal_comes_from",
                 "cellgemma", "baseline_cell_built_by_us", "perturbation"):
        assert ruta in consumed, ruta


def test_una_clave_ausente_no_inventa_su_bloque_ni_un_valor(real):
    recortado = {k: v for k, v in real.items()
                 if k not in ("sampling_noise", "published_quality", "signal_comes_from")}
    c = _tarjeta(recortado)
    assert "PATHWAY LEVEL" not in _palabras(c)
    # Por VALOR, no por subcadena: buscar "nan" dentro del JSON entero casa en
    # mitad de una palabra legitima -- la misma trampa que inflo un recuento de
    # auditoria del 60% al 94% por un `"kd" in path` que casaba `score_brea(kd)own`.
    malos = {"none", "nan", "undefined", "null", "—nan"}
    for b in c["blocks"]:
        for fila in b.get("rows") or []:
            if isinstance(fila, dict):
                for v in fila.values():
                    assert str(v).strip().lower() not in malos, (b.get("label"), fila)
