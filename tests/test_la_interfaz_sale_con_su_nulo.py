"""La interfaz sale agrupada, con su nulo al lado, y nunca como un numero suelto.

Estos campos ya llegaban a la tarjeta por el recorrido generico, pero caian
SUELTOS en un bloque sin etiqueta -- y un ipTM suelto es justo lo que el backend
de BioQL dejo de publicar el 2026-12-03.

Por que el numero no vale solo. Medido ese dia sobre 12 complejos
peptido:receptor del PDB, rayos X <=2,5 A, PUBLICADOS tras 2024-06-01 (o sea
posteriores al corte de entrenamiento de Boltz-2, para que no fuera memoria), uno
por receptor con <=80% de identidad entre receptores:

                                   media    rango
    binder REAL en complejo real   0,935    0,884-0,971
    el MISMO peptido BARAJADO      0,901    0,809-0,955

Un peptido aleatorio sobre un receptor real saca 0,90. Asi que un "0,75" por si
solo esta POR DEBAJO de lo que saca el ruido, y una tarjeta que lo muestre sin su
nulo al lado desinforma mas que una que no muestre nada.

El pLDDT se etiqueta como NO metrica de interfaz porque el barajado puntua MAS
alto que el real (0,877 contra 0,851): mide el plegado de una cadena, no el
contacto.

MOLEVERA / BIOQL
"""
from __future__ import annotations

from studio import cards_mrna


def _payload(boltz2: dict) -> dict:
    return {
        "pipeline": "mrna_therapeutic_v1",
        "construct_mode": "vaccine",
        "stages": {"3_activation_classification": {"stage": "Activation", "boltz2": boltz2}},
    }


def _b2(**extra) -> dict:
    base = {
        "status": "success",
        "receptor": "P03420",
        "interface": {
            "metric": "iptm",
            "absolute_value_is_not_a_binding_score": True,
            "n_replicates": 3,
            "mean": 0.7549,
            "sd": 0.0403,
            "verdict": "no_evidence_of_specific_interface",
            "null": {"n": 5, "mean_iptm": 0.5269, "sd_iptm": 0.2007,
                     "n_controls_at_or_above_real": 1, "p_empirical": 0.3333},
        },
        "fold_quality_plddt": {"value": 0.8512, "is_interface_metric": False},
    }
    base.update(extra)
    return base


def _seccion(payload: dict) -> dict | None:
    consumed: set[str] = set()
    for b in cards_mrna.mrna_blocks(payload, consumed):
        if b.get("path") == "__informe__interfaz":
            return b
    return None


def _valor(bloque: dict, trozo: str) -> str | None:
    for r in bloque["rows"]:
        if trozo.lower() in str(r["field"]).lower():
            return str(r["value"])
    return None


# ── existe, con etiqueta ──────────────────────────────────────────────────
def test_la_interfaz_tiene_su_propia_seccion_con_nombre():
    s = _seccion(_payload(_b2()))
    assert s is not None, "la interfaz no puede caer al bloque generico sin etiqueta"
    assert "Interfaz" in s["label"] and "nulo" in s["label"]


def test_el_veredicto_va_en_la_seccion():
    s = _seccion(_payload(_b2()))
    assert "no evidence of specific interface" in (_valor(s, "Veredicto") or "")


# ── el numero NUNCA sin su nulo ───────────────────────────────────────────
def test_el_iptm_sale_con_su_nulo_en_la_misma_seccion():
    s = _seccion(_payload(_b2()))
    assert "0,7549" in (_valor(s, "ipTM medio") or "") or "0.7549" in (_valor(s, "ipTM medio") or "")
    nulo = _valor(s, "Nulo barajado")
    assert nulo and ("0,5269" in nulo or "0.5269" in nulo), (
        "el nulo tiene que estar en la misma seccion que el valor"
    )


def test_declara_cuantas_replicas_una_tirada_no_es_una_medida():
    s = _seccion(_payload(_b2()))
    campos = " ".join(str(r["field"]) for r in s["rows"])
    assert "n=3" in campos


def test_sin_controles_LO_DICE_en_vez_de_dejar_el_numero_solo():
    b = _b2()
    b["interface"]["null"] = {"n": 0}
    s = _seccion(_payload(b))
    nulo = _valor(s, "Nulo barajado")
    assert nulo and "sin controles" in nulo
    assert "no es evidencia" in nulo


# ── lo comparable entre modelos ───────────────────────────────────────────
def test_el_rmsd_de_pose_sale_en_angstroms():
    s = _seccion(_payload(_b2(agreement={
        "verdicts_agree": True, "agree": True,
        "pose": {"comparable": True, "peptide_rmsd_angstrom": 2.37, "same_site": True},
    })))
    v = _valor(s, "RMSD de pose")
    assert v and "2,37" in v or "2.37" in v
    assert "A" in v and "mismo sitio" in v


def test_una_pose_no_comparable_dice_por_que():
    s = _seccion(_payload(_b2(agreement={
        "verdicts_agree": True, "agree": True,
        "pose": {"comparable": False, "why": "one of the two structures was not returned"},
    })))
    v = _valor(s, "RMSD de pose")
    assert v and "no comparable" in v and "not returned" in v


def test_misma_etiqueta_con_magnitudes_dispares_NO_es_acuerdo():
    s = _seccion(_payload(_b2(agreement={
        "verdicts_agree": True, "agree": False, "iptm_gap": 0.6259,
    })))
    assert "magnitudes dispares" in (_valor(s, "Acuerdo") or "")


# ── la fisica y el pLDDT ──────────────────────────────────────────────────
def test_el_delta_g_sale_en_kcal_mol():
    s = _seccion(_payload(_b2(energy={"dg_bind": -42.5, "units": "kcal/mol"})))
    v = _valor(s, "ΔG")
    assert v and ("-42,50" in v or "-42.50" in v) and "kcal/mol" in v


def test_sin_delta_g_dice_la_causa():
    s = _seccion(_payload(_b2(energy={"dg_bind": None, "why": "OpenMM: no template"})))
    v = _valor(s, "ΔG")
    assert v and "no calculado" in v and "no template" in v


def test_el_plddt_se_marca_como_NO_metrica_de_interfaz():
    s = _seccion(_payload(_b2()))
    campos = " ".join(str(r["field"]) for r in s["rows"])
    assert "pLDDT (NO es metrica de interfaz)" in campos


# ── los tres estados y el no-duplicado ────────────────────────────────────
def test_un_error_de_la_etapa_sale_con_su_motivo():
    b = {"status": "error", "receptor": "P03420",
         "reason": "could not ask UniProt for P03420 (not evidence about it)",
         "interface": {"metric": "iptm", "mean": None, "verdict": "no_replicate_resolved",
                       "null": {"n": 0}}}
    s = _seccion(_payload(b))
    assert s is not None
    assert "not evidence about it" in (_valor(s, "No se pudo medir") or "")


def test_lo_que_la_seccion_pinta_NO_se_repite_en_el_bloque_generico():
    """Marcar lo consumido es lo que evita que el numero salga DOS veces, una
    de ellas suelta. Resumir no es tapar, pero duplicar es peor que ambas."""
    consumed: set[str] = set()
    cards_mrna.mrna_blocks(_payload(_b2(energy={"dg_bind": -1.0, "units": "kcal/mol"})), consumed)
    pre = "stages.3_activation_classification.boltz2."
    for clave in ("interface.mean", "interface.null", "interface.verdict",
                  "fold_quality_plddt", "energy"):
        assert pre + clave in consumed, f"{clave} se pintaria otra vez sin etiqueta"


def test_sin_etapa_de_boltz_no_inventa_la_seccion():
    assert _seccion({"pipeline": "x", "stages": {}}) is None
