"""La tarjeta de ARNm no deja bloques sueltos, y la confianza del ARN sale en ella.

Dos quejas del usuario el 2026-12-03, y resultan ser el MISMO fallo:

  1. "las cards ya funcionan como te pedi?" -- no: la confianza del plegado de
     ARN (lDDT estimado, energia de contactos, veredicto de los dos marcadores)
     se calculaba en el backend y no aparecia por ninguna parte en Studio.
  2. "las cards de los resultados del orquestador no me gustan asi sueltos" --
     salian bloques `facts` SIN ETIQUETA.

La causa comun: lo que el detector no RECLAMA cae al recorrido generico, que lo
vuelca en un bloque sin titulo. Un bloque sin etiqueta no es un resultado, es un
resto: no dice de que habla ni de donde sale. Y `stages` era el peor caso --
solo se usaba para ELEGIR el tipo de tarjeta, nunca para dibujar, asi que en un
resultado real sus decenas de filas caian ahi enteras.

Medido antes del arreglo con el resultado REAL del tRNA (pMoL 0,810 de
lociPARSE y -5,78 kBT/atomo de rsRNASP, calculados en la droplet): 3 bloques,
uno de ellos sin etiqueta, y NINGUNO con la confianza.

MOLEVERA / BIOQL
"""
from __future__ import annotations

import pytest

from studio import cards

# El elemento tal como lo emite `rnapro_backend` + `rna_confianza`, con las
# cifras REALES medidas en la droplet el 2026-12-02.
ELEMENTO = {
    "name": "tRNA_5pUTR",
    "n_residues": 72,
    "engine": "RNAPro",
    "confidence": None,
    "external_confidence": {
        "source": "lociPARSE QAmodel_lociPARSE.pt (GPL-3.0, subproceso)",
        "state": "RESOLVED",
        "pmol": 0.81,
        "pnul": [0.85, 0.55, 0.42, 0.9],
        "banda": "compatible_con_casi_nativa",
    },
    "second_opinion": {
        "source": "rsRNASP (GPL-3.0, binario; Tan et al. NAR 2022)",
        "state": "RESOLVED",
        "energia_kbt": -8892.895258,
        "n_atomos": 1539,
        "energia_por_atomo": -5.778359491877843,
    },
    "confidence_verdict": {
        "acuerdo": "de_acuerdo_cerca_de_nativa",
        "que_significa": "los dos por su camino",
        "pmol": 0.81,
        "energia_por_atomo": -5.778359491877843,
    },
}

OMITIDO = {
    "name": "CDS_5p_end_144nt",
    "n_residues": 120,
    "reason": "no_structured_signal",
    "structure_signal": {"state": "RESOLVED", "z": -0.19, "corte_z": -2.0},
    "what_to_do": "usar la estructura secundaria de esta region",
}


def _payload(elementos=None, omitidos=None, etapas=None):
    return {
        "pipeline": "mrna_therapeutic_v1",
        "stages": etapas if etapas is not None else {
            "rna_3d": {"ok": True},
            "codon_optimization": {"ok": True},
            "immunogenicity": {"error": "modal timeout"},
        },
        "rna_3d": {
            "engine": "RNAPro",
            "n_folded": len(elementos or []),
            "n_skipped": len(omitidos or []),
            "elements": elementos if elementos is not None else [ELEMENTO],
            "skipped": omitidos if omitidos is not None else [OMITIDO],
        },
    }


def _tarjeta(p=None):
    return cards.card(p or _payload(), tool="mrna_therapeutic_pipeline")


def _sueltos(c):
    """Bloques que no dicen de que hablan: `facts`/`table` sin etiqueta."""
    return [b for b in c["blocks"]
            if b.get("type") in ("facts", "table") and not b.get("label")]


def _plano(c):
    import json
    return json.dumps(c, default=str, ensure_ascii=False)


# ── lo que el usuario pidio: nada suelto ───────────────────────────────────


def test_NINGUN_bloque_se_queda_sin_etiqueta():
    assert _sueltos(_tarjeta()) == []


def test_las_etapas_salen_en_su_tabla_y_no_en_un_resto():
    c = _tarjeta()
    t = next(b for b in c["blocks"] if b.get("label") == "Etapas de la via")
    por_etapa = {r["etapa"]: r for r in t["rows"]}
    assert por_etapa["rna 3d"]["estado"] == "ok"
    # una etapa que fallo se ve, CON su motivo: sin el, se lee como un fallo
    # silencioso
    assert por_etapa["immunogenicity"]["estado"] == "fallo"
    assert "modal timeout" in por_etapa["immunogenicity"]["detalle"]


def test_muchas_etapas_no_revientan_la_tarjeta():
    c = _tarjeta(_payload(etapas={f"etapa_{i}": {"ok": True} for i in range(60)}))
    t = next(b for b in c["blocks"] if b.get("label") == "Etapas de la via")
    assert len(t["rows"]) <= 24
    assert _sueltos(c) == []


# ── la confianza del ARN, que es lo que faltaba ────────────────────────────


def test_la_confianza_del_plegado_SALE_en_la_tarjeta():
    plano = _plano(_tarjeta())
    assert "0.81" in plano            # el lDDT estimado
    assert "-5.78" in plano           # la energia por atomo
    assert "de acuerdo cerca de nativa" in plano


def test_el_numero_sale_con_sus_dos_anclas_medidas():
    """Un 0,50 no es media confianza: es lo que saca un gas de atomos al azar.
    Y 1,0 no lo alcanza ni una estructura experimental."""
    plano = _plano(_tarjeta())
    assert "azar 0.50" in plano
    assert "experimental 0.83" in plano
    assert "nativo -5.86" in plano    # el ancla de la energia


def test_se_dice_cuantos_nucleotidos_caen_bajo_el_azar():
    # el fixture tiene uno de cuatro por debajo de 0,50
    assert "1 de 4 nt bajo el azar" in _plano(_tarjeta())


def test_NUNCA_se_promedia_a_los_dos_marcadores():
    """Fallan en sitios distintos y medidos: su media borra lo que cada uno
    aporta. Los dos numeros salen enteros."""
    plano = _plano(_tarjeta())
    media = (0.81 + -5.778359491877843) / 2
    assert f"{media:.2f}" not in plano


def test_un_desacuerdo_sube_a_la_banda_de_avisos():
    """Es el caso en el que hay que mirar: no puede quedarse en una fila."""
    el = dict(ELEMENTO)
    el["confidence_verdict"] = {
        "acuerdo": "discrepan_contactos_malos",
        "que_significa": "el lDDT estimado es alto pero la energia de contactos es floja",
    }
    c = _tarjeta(_payload(elementos=[el]))
    avisos = [b for b in c["blocks"] if b.get("type") == "status"]
    assert any("DISCREPAN" in str(b.get("word")) for b in avisos)
    assert "energia de contactos es floja" in _plano(c)


@pytest.mark.parametrize("estado", ["UNRESOLVABLE", "ABSENT"])
def test_si_no_se_pudo_medir_se_dice_y_no_se_inventa_un_numero(estado):
    el = dict(ELEMENTO)
    el["external_confidence"] = {"state": estado, "why": "lociPARSE no esta instalado"}
    el["second_opinion"] = {"state": estado, "why": "rsRNASP no esta compilado"}
    el.pop("confidence_verdict")
    c = _tarjeta(_payload(elementos=[el]))
    plano = _plano(c)
    assert estado in plano
    assert "no esta instalado" in plano
    assert "0.81" not in plano        # no se arrastra el numero de otro sitio
    assert _sueltos(c) == []


# ── las dos puertas: por que algo NO se plego ──────────────────────────────


def test_lo_que_no_se_plego_sale_con_su_medida_y_que_hacer():
    c = _tarjeta()
    t = next(b for b in c["blocks"] if b.get("label") == "No se plegaron, y por que")
    f = t["rows"][0]
    assert f["elemento"] == "CDS_5p_end_144nt"
    assert "sin señal de estructura" in f["por que"]
    assert "z = -0.19" in f["medida"] and "-2" in f["medida"]
    assert "estructura secundaria" in f["que hacer"]


def test_el_indice_de_lo_omitido_se_marca_con_el_ORIGINAL():
    """`consumed` usa el indice de la lista ENTERA, no el de la filtrada. Con el
    indice equivocado no se marca nada y el resto reaparece suelto."""
    otro = {"name": "algo", "reason": "out_of_scope_length", "n_residues": 900}
    c = _tarjeta(_payload(omitidos=[otro, OMITIDO]))  # el de la puerta es el [1]
    assert _sueltos(c) == []
    assert "CDS_5p_end_144nt" in _plano(c)


def test_un_rechazo_por_calidad_tambien_sale():
    rech = {
        "name": "horquilla_rara", "n_residues": 90, "reason": "fold_rejected_by_quality",
        "confidence_verdict": {"acuerdo": "discrepan_contactos_malos"},
        "what_to_do": "mirar el PDB rechazado",
    }
    c = _tarjeta(_payload(omitidos=[rech]))
    t = next(b for b in c["blocks"] if b.get("label") == "No se plegaron, y por que")
    assert "los 2 marcadores no lo respaldan" in t["rows"][0]["por que"]
    assert _sueltos(c) == []


# ── que no se rompa con lo de siempre ──────────────────────────────────────


def test_sin_arn_3d_la_tarjeta_sigue_saliendo():
    c = cards.card({"pipeline": "mrna_therapeutic_v1", "stages": {"codon": {"ok": True}}},
                   tool="mrna_therapeutic_pipeline")
    assert c["blocks"]
    assert _sueltos(c) == []


@pytest.mark.parametrize("ajeno", [{}, [], "texto", 7, None, {"pipeline": "otra_cosa"}])
def test_un_payload_que_no_es_de_ARNm_no_se_toca(ajeno):
    from studio import cards_mrna
    assert cards_mrna.mrna_blocks(ajeno, set()) == []
