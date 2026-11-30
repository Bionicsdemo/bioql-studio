"""Los números estaban y la tarjeta no los dibujaba.

Tres payloads reales de bioql.bio, medidos el 2026-11-30:

  `api_admet_predict` devuelve 108 columnas en UNA fila. La tabla salía de 108
  de ancho y 1 de alto: no se lee, no se ordena y no se compara. Lo que alguien
  mira de un ADMET es el endpoint y su valor, así que va girada.

  `validate/toxicology` traía `admet_toxicity` con ames/dili/herg —cada uno con
  su valor, su interpretación y el AUC del modelo que lo predice— y salían
  cuatro bloques `absent` y nada más.

  `pipeline/clinical_trial` devuelve las probabilidades por fase con intervalos
  de confianza, que son el resultado entero de esa ruta, y no se dibujaban.

Y el aviso: `cumulative_approval` vale 0,027 con un ci90 que llega a 0,077 —el
límite superior es casi el triple del punto—. Enseñar 0,027 a secas convierte
una estimación de cohorte en una cifra que parece medida para ESTA molécula,
que es justo lo que el `disclaimer` de la ruta niega. El intervalo no es
decoración: va en su columna.
"""
import json
from pathlib import Path

import pytest

from studio import cards, cards_clinica

ADMET_ANCHO = {
    "available": True,
    "predictions": [{
        "DILI": 0.9722, "DILI_drugbank_approved_percentile": 93.98,
        "hERG": 0.8062, "hERG_drugbank_approved_percentile": 79.82,
        "AMES": 0.5187, "AMES_drugbank_approved_percentile": 80.42,
        "Clearance_Hepatocyte_AZ": 53.89, "Clearance_Hepatocyte_AZ_drugbank_approved_percentile": 66.5,
        "logP": 3.405, "smiles": "CCO",
    }],
}

TRES = {"admet_toxicity": {
    "ames": {"value": 0.3857, "label": "Ames Mutagenicity", "interpretation": "non-mutagenic",
             "validation": {"measured": {"all_metrics": {"roc_auc": 0.83}}}},
    "dili": {"value": 0.871, "label": "Drug-Induced Liver Injury", "interpretation": "toxic",
             "validation": {"measured": {"all_metrics": {"roc_auc": 0.93}}}},
    "herg": {"value": 0.9976, "label": "hERG Channel Inhibition", "interpretation": "blocker",
             "validation": {"measured": {"all_metrics": {"roc_auc": 0.85}}}},
}}

FASES = {"clinical_risk": {
    "available": True,
    "phase_1_to_2": {"value": 0.52, "ci90": [0.47, 0.57], "method": "Published base rate"},
    "phase_2_to_3": {"value": 0.159, "ci90": [0.109, 0.209], "method": "Wong/Siah/Lo x ChEMBL"},
    "phase_3_to_approval": {"value": 0.331, "ci90": [0.281, 0.381], "method": "Wong/Siah/Lo x ChEMBL"},
    "cumulative_approval": {"value": 0.027, "ci90": [0.0, 0.077], "method": "Product of calibrated"},
    "disclaimer": "Cohort estimate. NOT a per-molecule guarantee.",
}}


def _tablas(payload, tool=None):
    return [b for b in cards.card(payload, tool=tool)["blocks"] if b.get("type") == "table"]


# ------------------------------------------------------------------ el panel girado


def test_el_panel_ancho_se_gira():
    """108 columnas por una fila no es una tabla que alguien pueda leer."""
    tb = _tablas(ADMET_ANCHO, "api_admet_predict")
    assert tb, "el panel de ADMET no produjo ninguna tabla"
    for t in tb:
        assert t["columns"] == ["Endpoint", "Valor", "Percentil DrugBank"]
        assert len(t["rows"]) >= 1
        assert len(t["columns"]) == 3, "volvio la tabla de 108 columnas"


def test_la_toxicidad_va_aparte_del_resto():
    """DILI y hERG no se leen igual que un logP, y no van en la misma tabla."""
    tb = _tablas(ADMET_ANCHO, "api_admet_predict")
    etiquetas = [t["label"] for t in tb]
    assert any("Toxicolog" in e for e in etiquetas), "no hay tabla de toxicologia"
    tox = next(t for t in tb if "Toxicolog" in t["label"])
    nombres = [f[0] for f in tox["rows"]]
    assert "Daño hepático (DILI)" in nombres
    assert "Bloqueo de hERG (cardiaco)" in nombres
    assert not any("Clearance" in n for n in nombres), (
        "`Clearance_Hepatocyte_AZ` entro en toxicidad: emparejar por subcadena "
        "en vez de por nombre es la trampa que CLAUDE.md nombra"
    )


def test_el_percentil_viaja_con_el_valor():
    tox = next(t for t in _tablas(ADMET_ANCHO, "api_admet_predict") if "Toxicolog" in t["label"])
    fila = next(f for f in tox["rows"] if f[0].startswith("Daño"))
    assert fila[1] == 0.9722
    assert fila[2] == "94", "sin el percentil, 0,97 no dice si es alto o normal"


def test_smiles_no_es_un_endpoint():
    for t in _tablas(ADMET_ANCHO, "api_admet_predict"):
        assert not any(f[0] == "smiles" for f in t["rows"])


# ------------------------------------------------------------------ los tres endpoints


def test_los_tres_endpoints_traen_su_lectura_y_su_auc():
    tb = _tablas(TRES, "api_quantum_cell_validate_toxicology")
    assert tb, "la tarjeta de toxicologia volvio a salir sin tabla"
    t = tb[0]
    filas = {f[0]: f for f in t["rows"]}
    assert filas["Drug-Induced Liver Injury"][2] == "toxic"
    assert filas["hERG Channel Inhibition"][2] == "blocker"
    assert filas["Drug-Induced Liver Injury"][3] == "AUC 0.93", (
        "sin el AUC del modelo, un 0,871 no dice cuanto fiarse"
    )


def test_los_dos_nombres_de_la_misma_cosa():
    """`toxicity` en bionics, `admet_toxicity` en la validacion."""
    otro = {"toxicity": TRES["admet_toxicity"]}
    assert _tablas(otro, "x"), "mirar solo un nombre dejaba la tabla vacia"


# ------------------------------------------------------------------ las fases


def test_las_fases_se_dibujan_con_su_intervalo():
    tb = _tablas(FASES, "pipeline_clinical_trial")
    t = next(x for x in tb if "fase" in x["label"].lower())
    assert t["columns"] == ["Transicion", "Probabilidad", "Intervalo 90%", "De donde sale"]
    filas = {f[0]: f for f in t["rows"]}
    assert filas["Fase 1 → 2"][1] == 0.52
    assert filas["Fase 1 → 2"][2] == "0.470 – 0.570"
    assert filas["Acumulada hasta aprobación"][1] == 0.027
    assert filas["Acumulada hasta aprobación"][2] == "0.000 – 0.077", (
        "el intervalo llega a 0,077, casi el triple del punto: sin el, 0,027 "
        "parece una medida de ESTA molecula"
    )


def test_la_ruta_dice_que_es_su_cifra():
    bloques = cards.card(FASES, tool="pipeline_clinical_trial")["blocks"]
    avisos = [b for b in bloques if b.get("type") == "text" and "NOT a per-molecule" in str(b.get("text"))]
    assert avisos, "se perdio el disclaimer: una estimacion de cohorte sin el se lee como una prediccion"


def test_sin_fases_no_se_inventa_una_tabla():
    assert cards_clinica.clinical_blocks({"otra_cosa": 1}, set()) == []
    assert cards_clinica.tox_blocks({"otra_cosa": 1}, set()) == []


def test_una_fase_sin_valor_no_produce_fila():
    parcial = {"clinical_risk": {"phase_1_to_2": {"value": 0.52, "ci90": [0.47, 0.57]},
                                 "phase_2_to_3": {"value": None}}}
    t = cards_clinica.clinical_blocks(parcial, set())[0]
    assert len(t["rows"]) == 1, "una fase sin valor se dibujo igualmente"


DEFECTOS = {
    "la toxicidad se empareja por subcadena": (
        'TOXICOS = {',
        'TOXICOS = {\n    "Clearance_Hepatocyte_AZ": "Clearance (colado)",',
    ),
    "el intervalo deja de dibujarse": (
        '        "columns": ["Transicion", "Probabilidad", "Intervalo 90%", "De donde sale"],',
        '        "columns": ["Transicion", "Probabilidad", "De donde sale"],',
    ),
}


@pytest.mark.parametrize("nombre", sorted(DEFECTOS))
def test_inyectar_el_defecto_hace_fallar_al_guardia(nombre, tmp_path):
    """Un guardia que nunca falla es el mismo defecto que previene."""
    viejo, nuevo = DEFECTOS[nombre]
    fuente = (Path(cards_clinica.__file__)).read_text(encoding="utf-8")
    assert fuente.count(viejo) == 1, f"ancla perdida para: {nombre}"
    roto = fuente.replace(viejo, nuevo, 1)

    import importlib.util
    f = tmp_path / "cards_clinica_roto.py"
    f.write_text(roto, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("cards_clinica_roto", f)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    fallo = False
    try:
        tox = mod.tox_blocks(ADMET_ANCHO, set())
        t = next(x for x in tox if "Toxicolog" in x["label"])
        if any("Clearance" in f0[0] for f0 in t["rows"]):
            fallo = True
    except Exception:
        fallo = True
    try:
        cl = mod.clinical_blocks(FASES, set())
        if cl and "Intervalo 90%" not in cl[0]["columns"]:
            fallo = True
    except Exception:
        fallo = True
    assert fallo, f"inyectado '{nombre}' y nada lo noto"


# ------------------------------------------------------------------ el programa

HIBRIDO = {
    "program_decision": {
        "available": True, "decision": "NO-GO", "recommendation_confidence": 1.0,
        "economics": {"eNPV": -53.4, "eNPV_ci90": [-56.9, -50.2], "prob_eNPV_positive": 0.0},
        "probabilities": {"cumulative_approval": 0.0274},
        "assumptions": {"pico_ventas_musd": 1500.0, "fuente": "rangos publicados; NO son cifras de este programa"},
        "binding_caveat": "Los costes y el pico son supuestos de industria, NO cifras de este programa.",
    },
    "per_molecule_outcome_model": {
        "available": False, "reason": "no bate a la linea base",
        "why_not_shown": "AUC 0.53 en fase I es azar (0.50)",
        "held_out_metrics": {"phase_I": {"auc": 0.53, "f1": 0.606, "hint_f1_baseline": 0.665, "n_test": 627}},
    },
    "clinical_trials_landscape": {
        "available": True, "total_trials": 14, "active_trials": 14,
        "trials_by_phase": {"PHASE2": 7, "PHASE3": 1}, "trials_by_status": {"RECRUITING": 14},
    },
    "trial_design_optimization": {"available": False, "reason": "sin paridad clasica medida"},
    "molecular_developability": {"available": True, "features": {"qed": 0.418, "mw": 393.4},
                                 "developability_flag": "LOW", "note": "NO probabilidad de aprobacion"},
}


def test_las_cinco_secciones_se_dibujan():
    c = cards.card(HIBRIDO, tool="pipeline_clinical_trial")
    texto = json.dumps(c, ensure_ascii=False)
    for pista in ("Decision de programa", "Modelo de resultado por molecula",
                  "Ensayos clinicos reales", "Optimizacion del diseno", "Desarrollabilidad molecular"):
        assert pista in texto, f"falta la seccion: {pista}"


def test_el_enpv_nunca_sale_sin_su_intervalo():
    c = cards.card(HIBRIDO, tool="pipeline_clinical_trial")
    hechos = [b for b in c["blocks"] if b.get("type") == "facts" and "eNPV" in str(b.get("label"))]
    assert hechos, "no se dibujo la decision de programa"
    etiquetas = [r["label"] for r in hechos[0]["rows"]]
    assert "eNPV" in etiquetas and "Intervalo 90% del eNPV" in etiquetas, (
        "un eNPV sin su intervalo es un numero con pinta de dinero y sin su incertidumbre"
    )
    assert "P(eNPV > 0)" in etiquetas


def test_los_supuestos_del_enpv_se_enseñan():
    c = cards.card(HIBRIDO, tool="pipeline_clinical_trial")
    t = [b for b in c["blocks"] if b.get("type") == "table" and "Supuestos" in str(b.get("label"))]
    assert t, "un eNPV cuyos supuestos no se ven no se puede discutir"


def test_el_modelo_que_no_se_usa_enseña_sus_numeros():
    c = cards.card(HIBRIDO, tool="pipeline_clinical_trial")
    t = [b for b in c["blocks"] if b.get("type") == "table" and "held-out" in str(b.get("label"))]
    assert t, "sin sus metricas, 'no se usa' es una opinion"
    assert t[0]["columns"] == ["Fase", "AUC", "F1 modelo", "F1 linea base", "n test"]
    assert t[0]["rows"][0][1] == 0.53


def test_una_seccion_reclamada_no_sale_dos_veces():
    """`cards_gaps` repetia la clave cruda junto a la seccion ya dibujada."""
    c = cards.card(HIBRIDO, tool="pipeline_clinical_trial")
    au = [b.get("what") for b in c["blocks"] if b.get("type") == "absent"]
    assert "per_molecule_outcome_model" not in au, (
        "el mismo hueco contado dos veces se lee como dos problemas"
    )
    assert "trial_design_optimization" not in au
    assert "Modelo de resultado por molecula" in au, "y el bueno, con su nombre, tiene que seguir"
