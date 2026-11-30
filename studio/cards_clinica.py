"""Toxicología y clínica: los números que el motor SÍ devuelve y la tarjeta no dibujaba.

Medido el 2026-11-30 contra bioql.bio, con tres payloads reales:

  `api_admet_predict`  -> 108 columnas en UNA fila. La tabla salía de 108 de
      ancho y 1 de alto, que no se lee ni se ordena ni se compara. Lo que
      alguien mira de un ADMET es el endpoint y su valor, así que la tabla va
      girada: una fila por endpoint, con su percentil de DrugBank al lado.

  `validate/toxicology` -> `facts` + cuatro `absent`. Los valores que SÍ
      estaban (`classical_tox_flags: 2`, `toxicity_risk_honest.value: 0,6667`,
      y `admet_toxicity` con ames/dili/herg, cada uno con su interpretación y
      su validación) se quedaban dentro de un bloque de hechos suelto.

  `pipeline/clinical_trial` -> las probabilidades por fase, que son el
      resultado entero de esa ruta, no se dibujaban en ningún sitio:

          phase_1_to_2        0,52   ci90 0,47-0,57
          phase_2_to_3        0,159  ci90 0,109-0,209
          phase_3_to_approval 0,331  ci90 0,281-0,381
          cumulative_approval 0,027  ci90 0,0-0,077

      (LightGBM calibrado isotónicamente sobre `max_phase` de ChEMBL, anclado a
      las tasas base publicadas de Wong/Siah/Lo.)

**Un intervalo no es decoración.** `cumulative_approval` vale 0,027 con un
ci90 que llega hasta 0,077: el límite superior es casi el triple del punto. Una
tarjeta que enseñe 0,027 a secas convierte una estimación de cohorte en una
cifra que parece medida para ESTA molécula, que es justo lo que el propio
`disclaimer` de la ruta niega. Por eso el intervalo viaja en su columna y
nunca se omite.

Y nada se inventa: si un valor no está, no se dibuja la fila.
"""
from __future__ import annotations

from typing import Any

MAX_ENDPOINTS = 120          # un ADMET completo trae ~53; el tope es para un payload raro
PCT = "_drugbank_approved_percentile"

# Lo que es toxicidad de verdad dentro del panel ancho de ADMET-AI. Se nombran uno
# a uno a propósito: hacerlo por subcadena mete `Clearance_Hepatocyte_AZ` en la
# lista de toxicidad por contener "to", y esa es la trampa de CLAUDE.md de
# emparejar por subcadena en vez de por nombre.
TOXICOS = {
    "AMES": "Mutagenicidad (Ames)",
    "Carcinogens_Lagunin": "Carcinogenicidad",
    "ClinTox": "Toxicidad clínica",
    "DILI": "Daño hepático (DILI)",
    "LD50_Zhu": "LD50 (dosis letal 50)",
    "Skin_Reaction": "Reacción cutánea",
    "hERG": "Bloqueo de hERG (cardiaco)",
    "NR-AR": "Receptor de andrógenos",
    "NR-AR-LBD": "Receptor de andrógenos (LBD)",
    "NR-AhR": "Receptor de aril-hidrocarburos",
    "NR-Aromatase": "Aromatasa",
    "NR-ER": "Receptor de estrógenos",
    "NR-ER-LBD": "Receptor de estrógenos (LBD)",
    "NR-PPAR-gamma": "PPAR-gamma",
    "SR-ARE": "Respuesta antioxidante (ARE)",
    "SR-ATAD5": "Daño al ADN (ATAD5)",
    "SR-HSE": "Choque térmico (HSE)",
    "SR-MMP": "Potencial mitocondrial",
    "SR-p53": "p53",
}

FASES = [
    ("phase_1_to_2", "Fase 1 → 2"),
    ("phase_2_to_3", "Fase 2 → 3"),
    ("phase_3_to_approval", "Fase 3 → aprobación"),
    ("cumulative_approval", "Acumulada hasta aprobación"),
]


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return None if v != v or v in (float("inf"), float("-inf")) else float(v)


def _redondo(v: Any, cifras: int = 3) -> Any:
    n = _num(v)
    return v if n is None else round(n, cifras)


def _intervalo(v: Any) -> str:
    """`ci90` como texto, o un guion. Nunca se omite la columna: ver la cabecera."""
    if isinstance(v, (list, tuple)) and len(v) == 2:
        a, b = _num(v[0]), _num(v[1])
        if a is not None and b is not None:
            return f"{a:.3f} – {b:.3f}"
    return "—"


def _busca(payload: Any, nombre: str, prof: int = 0) -> tuple[str, dict] | None:
    """El primer dict que tenga `nombre` dentro, con su ruta. Anchura primero."""
    if prof > 4 or not isinstance(payload, (dict, list)):
        return None
    if isinstance(payload, dict):
        if nombre in payload and isinstance(payload[nombre], (dict, list, int, float)):
            return "", payload
        for k, v in payload.items():
            hijo = _busca(v, nombre, prof + 1)
            if hijo is not None:
                return (f"{k}.{hijo[0]}".rstrip("."), hijo[1])
    else:
        for i, v in enumerate(payload[:8]):
            hijo = _busca(v, nombre, prof + 1)
            if hijo is not None:
                return (f"[{i}].{hijo[0]}".rstrip("."), hijo[1])
    return None


# --------------------------------------------------------------------- toxicología


def _panel_ancho(payload: Any, consumed: set[str]) -> list[dict]:
    """El panel de ADMET-AI, girado: una fila por endpoint."""
    hallado = _busca(payload, "predictions")
    if hallado is None:
        return []
    ruta, padre = hallado
    preds = padre.get("predictions")
    if not isinstance(preds, list) or not preds or not isinstance(preds[0], dict):
        return []
    p = preds[0]
    base = f"{ruta}.predictions" if ruta else "predictions"

    tox, resto = [], []
    for clave in sorted(p):
        if clave.endswith(PCT) or clave == "smiles":
            continue
        valor = _num(p[clave])
        if valor is None:
            continue
        pct = _num(p.get(clave + PCT))
        fila = [TOXICOS.get(clave, clave), round(valor, 4),
                "—" if pct is None else f"{pct:.0f}"]
        (tox if clave in TOXICOS else resto).append(fila)

    if not tox and not resto:
        return []
    consumed.add(base)
    out: list[dict] = []
    cols = ["Endpoint", "Valor", "Percentil DrugBank"]
    if tox:
        out.append({"type": "table", "label": "Toxicología — endpoints clasicos (ADMET-AI / TDC)",
                    "columns": cols, "rows": tox[:MAX_ENDPOINTS], "path": base})
    if resto:
        out.append({"type": "table", "label": "ADMET — absorcion, distribucion, metabolismo y excrecion",
                    "columns": cols, "rows": resto[:MAX_ENDPOINTS], "path": base})
    return out


def _tres_endpoints(payload: Any, consumed: set[str]) -> list[dict]:
    """ames / dili / herg con su interpretacion, que es lo que decide la lectura."""
    # Dos nombres para la misma cosa: `predict_admet_bionics` lo llama `toxicity`
    # y `validate/toxicology` lo guarda como `admet_toxicity`. Buscar solo uno
    # dejaba la tabla vacia justo en la tarjeta de toxicologia.
    for nombre in ("admet_toxicity", "toxicity"):
        hallado = _busca(payload, nombre)
        if hallado is not None and isinstance(hallado[1].get(nombre), dict):
            break
    else:
        return []
    ruta, padre = hallado
    tox = padre.get(nombre)
    if not isinstance(tox, dict):
        return []
    filas = []
    for clave in ("ames", "dili", "herg"):
        d = tox.get(clave)
        if not isinstance(d, dict):
            continue
        v = _num(d.get("value"))
        if v is None:
            continue
        val = (d.get("validation") or {}) if isinstance(d.get("validation"), dict) else {}
        medido = (val.get("measured") or {}) if isinstance(val.get("measured"), dict) else {}
        auc = _num((medido.get("all_metrics") or {}).get("roc_auc")) if isinstance(medido.get("all_metrics"), dict) else None
        filas.append([str(d.get("label") or clave), round(v, 4),
                      str(d.get("interpretation") or "—"),
                      "—" if auc is None else f"AUC {auc:.2f}"])
    if not filas:
        return []
    base = f"{ruta}.{nombre}" if ruta else nombre
    consumed.add(base)
    return [{"type": "table",
             "label": "Toxicologia clasica — los tres endpoints que entran en la nota",
             "columns": ["Endpoint", "Valor", "Lectura", "Validacion del modelo"],
             "rows": filas, "path": base}]


def tox_blocks(payload: Any, consumed: set[str]) -> list[dict]:
    if not isinstance(payload, (dict, list)):
        return []
    return _panel_ancho(payload, consumed) + _tres_endpoints(payload, consumed)


# --------------------------------------------------------------------- clinica


def clinical_blocks(payload: Any, consumed: set[str]) -> list[dict]:
    """Las fases, con su intervalo y de donde sale cada una."""
    if not isinstance(payload, (dict, list)):
        return []
    hallado = _busca(payload, "phase_1_to_2")
    if hallado is None:
        return []
    ruta, padre = hallado

    filas, hay_intervalo = [], False
    for clave, nombre in FASES:
        d = padre.get(clave)
        if isinstance(d, dict):
            v, ci, metodo = d.get("value"), d.get("ci90"), d.get("method")
        else:
            v, ci, metodo = d, None, None
        n = _num(v)
        if n is None:
            continue
        texto_ci = _intervalo(ci)
        hay_intervalo = hay_intervalo or texto_ci != "—"
        filas.append([nombre, round(n, 4), texto_ci, str(metodo or "—")[:90]])
        consumed.add(f"{ruta}.{clave}".lstrip("."))
    if not filas:
        return []

    out: list[dict] = [{
        "type": "table",
        "label": "Probabilidad de exito por fase clinica",
        "columns": ["Transicion", "Probabilidad", "Intervalo 90%", "De donde sale"],
        "rows": filas, "path": (ruta or "clinical_risk"),
    }]
    # Lo que la ruta dice de si misma. Si no lo dijera, no se escribe nada en su
    # lugar: una estimacion de cohorte presentada como prediccion de UNA molecula
    # es el error caro, y quien lo niega es el propio motor.
    aviso = padre.get("disclaimer") or padre.get("method")
    if isinstance(aviso, str) and aviso.strip():
        out.append({"type": "text", "label": "Que es esta cifra", "text": aviso.strip()[:600]})
    elif hay_intervalo:
        out.append({"type": "text", "label": "Que es esta cifra",
                    "text": "Los intervalos vienen del propio modelo; la ruta no declaro mas."})
    return out


# --------------------------------------------------------------------- el programa

# Las cinco secciones que `ClinicalHybridCard.tsx` de BioQL lee y que, hasta el
# 2026-11-30, ningun Python emitia: la tarjeta hacia `return null` y no dibujaba
# nunca, en silencio. Ya hay productor (`clinical_hybrid.py` en BioQL), asi que
# aqui se dibujan — incluidas las que dicen `available: False`, porque SABER por
# que una seccion no esta es la mitad del valor de la seccion.

def _mil(v: Any) -> str:
    n = _num(v)
    return "—" if n is None else f"{n:,.1f} M$".replace(",", " ")


def program_blocks(payload: Any, consumed: set[str]) -> list[dict]:
    if not isinstance(payload, dict):
        return []
    out: list[dict] = []

    pd = payload.get("program_decision")
    if isinstance(pd, dict) and pd.get("available"):
        eco = pd.get("economics") or {}
        ci = eco.get("eNPV_ci90")
        filas = [
            ["Decision", str(pd.get("decision") or "—")],
            ["eNPV", _mil(eco.get("eNPV"))],
            ["Intervalo 90% del eNPV",
             f"{_mil((ci or [None, None])[0])} … {_mil((ci or [None, None])[1])}" if isinstance(ci, (list, tuple)) and len(ci) == 2 else "—"],
            ["P(eNPV > 0)", _redondo(eco.get("prob_eNPV_positive"))],
            ["Aprobacion acumulada", _redondo((pd.get("probabilities") or {}).get("cumulative_approval"), 4)],
        ]
        out.append({"type": "facts", "label": "Decision de programa (eNPV)",
                    "rows": [{"label": a, "value": b} for a, b in filas], "path": "program_decision"})
        # El aviso vinculante va SIEMPRE que exista: un eNPV sin sus supuestos es
        # un numero con pinta de dinero que nadie puede discutir.
        if isinstance(pd.get("binding_caveat"), str):
            out.append({"type": "text", "label": "Sobre que se calcula", "text": pd["binding_caveat"][:600]})
        sup = pd.get("assumptions")
        if isinstance(sup, dict) and sup:
            out.append({"type": "table", "label": "Supuestos del eNPV (de industria, no de este programa)",
                        "columns": ["Supuesto", "Valor"],
                        "rows": [[str(a), str(b)[:120]] for a, b in sup.items()],
                        "path": "program_decision.assumptions"})
        consumed.add("program_decision")
    elif isinstance(pd, dict):
        out.append({"type": "absent", "what": "Decision de programa",
                    "why": str(pd.get("reason") or "no disponible")[:300]})
        consumed.add("program_decision")

    pm = payload.get("per_molecule_outcome_model")
    if isinstance(pm, dict) and pm.get("available") is False:
        # Que el modelo NO se use es el hallazgo, y sus numeros son la prueba.
        m = pm.get("held_out_metrics")
        out.append({"type": "absent", "what": "Modelo de resultado por molecula",
                    "why": str(pm.get("why_not_shown") or pm.get("reason") or "")[:300]})
        if isinstance(m, dict) and m:
            filas = []
            for fase, met in m.items():
                if not isinstance(met, dict):
                    continue
                filas.append([str(fase), _redondo(met.get("auc")), _redondo(met.get("f1")),
                              _redondo(met.get("hint_f1_baseline")), met.get("n_test")])
            if filas:
                out.append({"type": "table",
                            "label": "Por que no se usa: su propia evaluacion en held-out",
                            "columns": ["Fase", "AUC", "F1 modelo", "F1 linea base", "n test"],
                            "rows": filas, "path": "per_molecule_outcome_model.held_out_metrics"})
        consumed.add("per_molecule_outcome_model")

    land = payload.get("clinical_trials_landscape")
    if isinstance(land, dict) and land.get("available"):
        filas = [["Ensayos encontrados", land.get("total_trials")],
                 ["Activos", land.get("active_trials")]]
        for clave, titulo in (("trials_by_phase", "Fase"), ("trials_by_status", "Estado")):
            d = land.get(clave)
            if isinstance(d, dict) and d:
                out.append({"type": "table", "label": f"Ensayos clinicos reales por {titulo.lower()}",
                            "columns": [titulo, "Ensayos"],
                            "rows": [[str(a), b] for a, b in d.items()],
                            "path": f"clinical_trials_landscape.{clave}"})
        out.append({"type": "facts", "label": "Panorama de ensayos (ClinicalTrials.gov)",
                    "rows": [{"label": a, "value": b} for a, b in filas],
                    "path": "clinical_trials_landscape"})
        consumed.add("clinical_trials_landscape")
    elif isinstance(land, dict):
        out.append({"type": "absent", "what": "Panorama de ensayos clinicos",
                    "why": str(land.get("reason") or "")[:300]})
        consumed.add("clinical_trials_landscape")

    for clave, nombre in (("trial_design_optimization", "Optimizacion del diseno del ensayo"),
                          ("molecular_developability", "Desarrollabilidad molecular")):
        d = payload.get(clave)
        if not isinstance(d, dict):
            continue
        if d.get("available"):
            f = d.get("features") or {}
            filas = [{"label": a, "value": b} for a, b in f.items()]
            if d.get("developability_flag"):
                filas.append({"label": "Veredicto", "value": d["developability_flag"]})
            if filas:
                out.append({"type": "facts", "label": nombre, "rows": filas, "path": clave})
            if isinstance(d.get("note"), str):
                out.append({"type": "text", "label": nombre + " — que NO es", "text": d["note"][:400]})
        else:
            out.append({"type": "absent", "what": nombre, "why": str(d.get("reason") or "")[:300]})
        consumed.add(clave)

    return out
