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
