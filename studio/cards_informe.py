"""La cabecera de informe: lo que un investigador necesita ANTES del detalle.

**El problema.** Una tarjeta de BioQL sale ordenada por tipo de bloque, no por
lo que alguien necesita saber. El 2026-11-30 el dueño miró un resultado que
contenía FEP/RBFE alquímico contra Wang 2015 JACS, la frontera de ventaja
cuántica medida contra FCI exacto, sitio de metabolismo sobre Zaretzki y las
fases clínicas con intervalos — ciencia buena, toda — y dijo que no entendía
nada y que una farma no podría trabajar con eso. Tenía razón: estaba leyendo
veinte tablas sin jerarquía.

Un investigador abre un resultado y necesita cuatro cosas, en este orden:

    1. QUÉ es esto           una línea, no veinte columnas
    2. QUÉ dice              la cifra que decide algo, con su incertidumbre
    3. SOBRE QUÉ se apoya    contra qué se validó, con qué n
    4. QUÉ **NO** es         el límite, dicho por el propio motor

El cuarto no es cortesía: es lo que separa un resultado utilizable de uno
peligroso. Una probabilidad de cohorte leída como predicción por molécula, o un
eNPV sin sus supuestos, es un número que mueve dinero y no debería.

Nada se inventa. Cada línea sale de un campo que el payload trae; si no está,
la línea no se escribe. Esto NO resume ni interpreta: ordena.
"""
from __future__ import annotations

from typing import Any

# El campo que lleva el veredicto, en orden de autoridad.
# `status` NO esta: "COMPLETE" es el estado del TRABAJO, no el veredicto de la
# ciencia, y ponerlo donde alguien busca la conclusion es decirle que todo fue
# bien cuando la conclusion era NO-GO.
VEREDICTO = ("decision", "recommendation", "verdict", "developability_flag")
# La cifra que decide, con su intervalo si lo trae.
TITULAR = (
    ("eNPV", "eNPV", "M$"), ("overall_approval_probability", "Probabilidad de aprobacion", None),
    ("cumulative_approval", "Aprobacion acumulada", None), ("binding_affinity", "Afinidad", "kcal/mol"),
    ("affinity_kcal_mol", "Afinidad", "kcal/mol"), ("pharmacology_score", "Nota de farmacologia", None),
    ("toxicity_risk_honest", "Riesgo toxicologico", None),
    ("toxicity_risk", "Riesgo toxicologico", None),
    ("classical_tox_flags", "Alertas toxicologicas clasicas", "de 3"), ("admet_score", "Nota ADMET", None),
    ("overall_score", "Nota global", None), ("roc_auc", "AUC", None), ("mae", "MAE", None),
)
# Lo que el motor dice que su numero NO es. Es lo mas importante de la tarjeta.
LIMITES = ("disclaimer", "binding_caveat", "caveat", "caveats", "honest_note", "note",
           "limitations", "validation_status", "null_reason", "why_not_shown")
# De donde sale: contra que se valido y con cuanto.
APOYO = ("benchmark", "data_source", "method", "source", "engine", "provenance",
         "reproduce", "rehacer", "n", "n_test", "model")

MAX_LINEAS = 6


def _num(v: Any) -> float | None:
    # Un dict honesto lleva su numero dentro: `{"value": 0.6667, "provenance": ...}`.
    # Mirar solo el escalar dejaba la tarjeta de toxicologia SIN titular teniendo
    # uno, porque el campo plano es null a proposito y el bueno esta en `.value`.
    if isinstance(v, dict) and "value" in v:
        v = v["value"]
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return None if v != v or v in (float("inf"), float("-inf")) else float(v)


def _todas(o: Any, nombre: str, prof: int = 0, tope: int = 4, ruta: str = "") -> list:
    """TODAS las apariciones de un nombre, con su ruta. Hace falta para saber si
    hay una sola.

    Una busqueda que devuelve "la primera" puede traer el campo de OTRO objeto:
    en un resultado clinico `cumulative_approval` aparece en `clinical_risk`
    (0.027, la cifra) y dentro de otros contenedores con otro valor. Ensenar el
    que toco primero es ensenar un numero equivocado con cara de titular, y eso
    es peor que no ensenar nada.
    """
    fuera = []
    if prof > tope or not isinstance(o, (dict, list)):
        return fuera
    if isinstance(o, dict):
        for k, v in o.items():
            r = f"{ruta}.{k}".lstrip(".")
            if k == nombre:
                fuera.append((v, r))
            fuera += _todas(v, nombre, prof + 1, tope, r)
    else:
        for i, v in enumerate(o[:6]):
            fuera += _todas(v, nombre, prof + 1, tope, f"{ruta}[{i}]")
    return fuera


def _unico(o: Any, nombres: tuple, sirve=None):
    """(valor, ruta) solo si el nombre aparece UNA vez con un valor que sirve.

    Si aparece dos veces con valores distintos, no se ensena: que dos sitios
    digan cosas distintas es informacion, pero elegir uno al azar es inventarse
    cual manda.
    """
    for n in nombres:
        hits = [(v, r) for v, r in _todas(o, n) if sirve is None or sirve(v)]
        if not hits:
            continue
        valores = {str(v) for v, _ in hits}
        if len(valores) == 1:
            return hits[0]
    return None


def _busca(o: Any, nombres: tuple, prof: int = 0, tope: int = 4, sirve=None):
    """(valor, ruta) del primer nombre que aparezca Y SIRVA. Anchura primero.

    El filtro va DENTRO de la busqueda, no fuera. Devolver la primera
    coincidencia y descartarla despues pierde la buena que estaba mas abajo: en
    un resultado clinico, `clinical_viable: False` esta en la raiz y
    `program_decision.decision: "NO-GO"` tres niveles dentro, asi que filtrar
    fuera dejaba la tarjeta SIN veredicto teniendo uno.
    """
    if prof > tope or not isinstance(o, (dict, list)):
        return None
    if isinstance(o, dict):
        for n in nombres:
            if n in o and o[n] not in (None, "", [], {}) and (sirve is None or sirve(o[n])):
                return o[n], n
        for k, v in o.items():
            hijo = _busca(v, nombres, prof + 1, tope, sirve)
            if hijo is not None:
                return hijo[0], f"{k}.{hijo[1]}"
    else:
        for i, v in enumerate(o[:6]):
            hijo = _busca(v, nombres, prof + 1, tope, sirve)
            if hijo is not None:
                return hijo[0], f"[{i}].{hijo[1]}"
    return None


def _intervalo_de(o: Any, clave: str) -> str | None:
    """El ci90/ci95 hermano de una cifra, si lo hay. Un titular sin su intervalo
    es una estimacion disfrazada de medida."""
    if not isinstance(o, dict):
        return None
    for suf in ("_ci90", "_ci95", "_ci"):
        ci = o.get(clave + suf)
        if isinstance(ci, (list, tuple)) and len(ci) == 2:
            a, b = _num(ci[0]), _num(ci[1])
            if a is not None and b is not None:
                return f"{a:.6g} – {b:.6g}"
    return None


def _padre_con(o: Any, clave: str, prof: int = 0):
    if prof > 4 or not isinstance(o, (dict, list)):
        return None
    if isinstance(o, dict):
        if clave in o:
            return o
        for v in o.values():
            r = _padre_con(v, clave, prof + 1)
            if r is not None:
                return r
    else:
        for v in o[:6]:
            r = _padre_con(v, clave, prof + 1)
            if r is not None:
                return r
    return None


def informe_blocks(payload: Any, consumed: set[str]) -> list[dict]:
    """La cabecera. Vacia si el payload no trae nada que encabezar."""
    if not isinstance(payload, dict):
        return []

    filas: list[dict] = []

    # Un booleano suelto NO es un veredicto. `clinical_viable: False` impreso como
    # "False" no dice nada a nadie; `decision: "NO-GO"` si. Se buscan los nombres
    # en orden de autoridad y se exige que el valor sea TEXTO.
    v = _unico(payload, VEREDICTO, sirve=lambda x: isinstance(x, str) and x.strip())
    if v is not None:
        filas.append({"label": "Veredicto", "value": v[0].strip()[:120]})

    for clave, nombre, unidad in TITULAR:
        hallado = _unico(payload, (clave,), sirve=lambda x: _num(x) is not None)
        if hallado is None:
            continue
        n = _num(hallado[0])
        if n is None:
            continue
        padre = _padre_con(payload, clave)
        ci = _intervalo_de(padre, clave)
        txt = f"{n:.6g}" + (f" {unidad}" if unidad else "")
        if ci:
            txt += f"   (90%: {ci})"
        # La misma cifra con dos nombres se lee como dos resultados.
        # `overall_score` y `cumulative_approval` valen los dos 0.027 en una
        # corrida clinica, y repetirlos sugiere una coincidencia que no existe.
        if any(f["value"] == txt for f in filas):
            continue
        filas.append({"label": nombre, "value": txt})
        if len(filas) >= MAX_LINEAS:
            break

    if not filas:
        return []

    out: list[dict] = [{"type": "facts", "label": "Lo que dice este resultado",
                        "rows": filas, "path": "__informe__"}]

    apoyo = _unico(payload, APOYO, sirve=lambda x: isinstance(x, str) and len(x.strip()) > 15)
    if apoyo is not None:
        out.append({"type": "text", "label": "Sobre que se apoya", "text": apoyo[0].strip()[:500]})

    limite = _unico(payload, LIMITES, sirve=lambda x: isinstance(x, str) and len(x.strip()) > 20)
    if limite is not None:
        # Lo ultimo de la cabecera y lo primero que hay que leer antes de usar
        # el numero de arriba para decidir algo.
        out.append({"type": "text", "label": "Lo que este numero NO es",
                    "text": limite[0].strip()[:600]})
    return out
