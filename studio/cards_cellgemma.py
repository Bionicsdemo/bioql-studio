"""La respuesta de CellGemma, con lo que la hace fiable ARRIBA y no enterrado.

Por que hace falta un detector y no basta el recorrido generico
---------------------------------------------------------------
Medido el 2026-12-01 pasando una respuesta real de `/api/cellgemma/predict` por
`cards.card()`: salia tarjeta, pero la de respaldo. Titulo "Result", subtitulo
"18 top-level field(s)", un bloque de `facts` y OCHO bloques de texto sin
titulo. Los campos estaban, pero como ocho parrafos anonimos:

  - el Jaccard entre dos corridas identicas quedaba suelto entre ellos,
  - el aviso de que el resultado es de VIA y no de gen no aparecia,
  - y `published_quality` se dibujaba como **ausente** teniendo valor.

Eso no es un problema de estetica. Una lista de genes sin el aviso de ruido se
lee gen a gen, que es exactamente lo que este modelo no soporta: dos corridas
identicas coinciden en ~1/3 de los genes de cabeza. Y una respuesta cuya
exactitud se dibuja como ausente parece mejor medida de lo que esta.

Lo que este modulo pone en la banda 0 (`status`), antes que cualquier numero
---------------------------------------------------------------------------
1. La ABSTENCION del guardia de expresion. Medido: con ALB (expresion 0,000) el
   canal de knockdown devuelve 1317 genes movidos, mas que con MYC. No sabe
   abstenerse, asi que el guardia se abstiene por el -- y que el guardia pare es
   informacion, no un fallo. Si la tarjeta no lo dice, el usuario ve una tarjeta
   corta y no sabe que se le ahorro una respuesta inventada.
2. Que el resultado es de VIA, con el Jaccard medido al lado.
3. Que la celula base la construimos NOSOTROS, cuando es asi. La de PBMC no
   viene con el modelo y no esta validada con el.
4. La FENOCOPIA: para un peptido no se predice el peptido, se predice el
   knockdown de su diana.

Las rutas se marcan en `consumed` con el formato EXACTO de `_walk` (`a.b`,
`a[0].b`, sin prefijo inventado). Una ruta con otro formato no marca nada y el
recorrido generico vuelve a volcar el mismo arbol debajo.

MOLEVERA / BIOQL
"""

from __future__ import annotations

from typing import Any

MAX_GENES = 24
MAX_LIMITES = 8


def _f(v: Any) -> str:
    """Un numero legible, o una raya. Nunca un 0 inventado donde no habia dato."""
    if v is None:
        return "—"
    try:
        n = float(v)
    except (TypeError, ValueError):
        return str(v)
    if n != n or n in (float("inf"), float("-inf")):
        return "—"
    if abs(n) >= 100:
        return f"{n:,.0f}"
    if abs(n) >= 1:
        return f"{n:.2f}"
    return f"{n:.4f}".rstrip("0").rstrip(".")


def _n(v: Any) -> str:
    """Un CONTEO. Un numero de genes es entero: `_f` le ponia dos decimales y
    "10.00 genes" se lee como una medida con precision que no tiene."""
    if v is None:
        return "—"
    try:
        n = float(v)
    except (TypeError, ValueError):
        return str(v)
    if n != n or n in (float("inf"), float("-inf")):
        return "—"
    return f"{int(round(n)):,}"


def _cabecera(v: Any, tope: int = 90) -> str:
    """La PRIMERA LINEA de un campo, acotada.

    Medido sobre una respuesta real: `perturbation` no trae "IFNG", trae el
    bloque entero del grafo de conocimiento que se le dio al modelo -- cientos
    de lineas de "IFNG functional IFNGR1". Su primera linea SI es el nombre
    ("Gene knockdown: IFNG"), asi que es lo que se dibuja; volcar el resto
    convierte la tarjeta en un muro y entierra todo lo demas.
    """
    t = str(v or "").strip()
    if not t:
        return ""
    primera = t.split("\n", 1)[0].strip()
    if len(primera) > tope:
        primera = primera[:tope].rstrip() + "…"
    return primera


def _lista(v: Any) -> list:
    return v if isinstance(v, list) else []


def _holders(payload: Any) -> list[tuple[str, dict]]:
    """Donde vive la respuesta: en la raiz o envuelta en `result`."""
    out: list[tuple[str, dict]] = []
    if not isinstance(payload, dict):
        return out
    for base, node in (("", payload), ("result", payload.get("result"))):
        if not isinstance(node, dict):
            continue
        cg = node.get("cellgemma") or node.get("cell_response")
        tiene_genes = isinstance(cg, dict) and (
            isinstance(cg.get("genes_up"), list) or isinstance(cg.get("genes_down"), list)
        )
        # Tolerante con el nombre: el backend emitia `guard` por la rama de
        # abstencion y `expression_guard` por la de exito. Ya se unifico alli,
        # pero un consumidor que se rompe por un renombrado es fragil, y este
        # no puede permitirselo: la rama que importa es justo la abstencion.
        se_abstuvo = bool(node.get("why_it_was_not_asked")) and isinstance(
            node.get("expression_guard") or node.get("guard"), dict
        )
        fenocopia = isinstance(node.get("is_a_phenocopy_not_the_peptide"), dict)
        if tiene_genes or se_abstuvo or fenocopia:
            out.append((base, node))
    return out


def cellgemma_blocks(payload: Any, consumed: set[str]) -> list[dict]:
    """La respuesta de CellGemma como bloques, o nada si el payload no es una."""
    holders = _holders(payload)
    if not holders:
        return []

    out: list[dict] = []
    for base, h in holders[:2]:
        pre = f"{base}." if base else ""

        def marca(*claves: str) -> None:
            for k in claves:
                consumed.add(f"{pre}{k}")

        cg = h.get("cellgemma") if isinstance(h.get("cellgemma"), dict) else h.get("cell_response")
        cg = cg if isinstance(cg, dict) else {}
        _g = h.get("expression_guard") or h.get("guard")
        guardia = _g if isinstance(_g, dict) else {}
        por_que_no = h.get("why_it_was_not_asked")
        feno = h.get("is_a_phenocopy_not_the_peptide")
        feno = feno if isinstance(feno, dict) else {}
        ruido = h.get("sampling_noise") if isinstance(h.get("sampling_noise"), dict) else {}
        calidad = h.get("published_quality") if isinstance(h.get("published_quality"), dict) else {}
        senal = h.get("signal_comes_from") if isinstance(h.get("signal_comes_from"), dict) else {}

        sube = _lista(cg.get("genes_up"))
        baja = _lista(cg.get("genes_down"))
        n_sube = cg.get("n_up")
        n_baja = cg.get("n_down")
        abstenido = bool(por_que_no) and not sube and not baja

        # ── banda 0: los avisos, antes que cualquier numero ──────────────────
        if por_que_no:
            donde = str(por_que_no)
            exp = guardia.get("mean_expression")
            if exp is not None:
                donde += f"  ·  expresion media medida: {_f(exp)}"
                umbral = guardia.get("threshold")
                if umbral is not None:
                    donde += f" (umbral {_f(umbral)})"
            if h.get("what_to_do"):
                donde += f"  ·  que hacer: {h['what_to_do']}"
            out.append({
                "type": "status",
                "word": "NOT ASKED" if abstenido else "GUARD WARNING",
                "tone": "warn",
                "where": donde,
            })
            marca("why_it_was_not_asked", "what_to_do", "expression_guard", "guard")
            for k in ("mean_expression", "threshold", "cell_line", "dataset"):
                consumed.add(f"{pre}expression_guard.{k}")

        if (sube or baja) and ruido:
            # `jaccard_between_two_identical_runs` viene POR DIRECCION
            # ({'genes_up': 0.333, 'genes_down': 0.707}), no como un escalar.
            # Pasarlo por un formateador de numeros imprimia el dict entero en
            # medio de la frase: plausible de lejos y basura de cerca.
            j = ruido.get("jaccard_between_two_identical_runs")
            donde = str(ruido.get("how_to_read_it") or "")
            medida = ""
            if isinstance(j, dict) and j:
                partes = [f"{str(k).replace('genes_', '')} {_f(v)}" for k, v in j.items()]
                medida = f"dos corridas identicas coinciden: {', '.join(partes)} (Jaccard). "
            elif j is not None:
                medida = f"dos corridas identicas coinciden en {_f(j)} (Jaccard). "
            if medida:
                donde = (medida + "Un gen concreto no significa nada por si solo. " + donde).strip()
            if ruido.get("measured_on"):
                donde += f"  ·  medido en: {ruido['measured_on']}"
            out.append({"type": "status", "word": "PATHWAY LEVEL", "tone": "warn", "where": donde})
            marca("sampling_noise")
            for k in ("jaccard_between_two_identical_runs", "how_to_read_it",
                      "measured_on", "experiment_path"):
                consumed.add(f"{pre}sampling_noise.{k}")

        if h.get("baseline_cell_built_by_us") is True:
            donde = ("la celula base la construimos nosotros: no viene con el modelo y no esta "
                     "validada con el.")
            if h.get("baseline_cell_provenance"):
                donde += f" {h['baseline_cell_provenance']}"
            out.append({"type": "status", "word": "OUR BASELINE", "tone": "warn", "where": donde})
            marca("baseline_cell_built_by_us", "baseline_cell_provenance")

        if feno:
            donde = (f"se pidio {feno.get('what_was_asked') or '—'} y se predijo "
                     f"{feno.get('what_was_predicted') or '—'}.")
            if feno.get("why_it_is_valid"):
                donde += f" {feno['why_it_is_valid']}"
            out.append({"type": "status", "word": "PHENOCOPY", "tone": "warn", "where": donde})
            consumed.add(f"{pre}is_a_phenocopy_not_the_peptide")
            for k in ("what_was_asked", "what_was_predicted", "why_it_is_valid",
                      "docking_affinity_kcal", "affinity_is_not_an_input_to_the_model"):
                consumed.add(f"{pre}is_a_phenocopy_not_the_peptide.{k}")

        fuera = h.get("out_of_distribution")
        if fuera:
            out.append({
                "type": "status", "word": "OUT OF DISTRIBUTION", "tone": "warn",
                "where": fuera if isinstance(fuera, str) else str(fuera),
            })
            marca("out_of_distribution", "in_distribution")

        # ── banda 1: la evidencia ────────────────────────────────────────────
        if sube or baja:
            filas = []
            for i in range(min(MAX_GENES, max(len(sube), len(baja)))):
                filas.append({
                    "up": str(sube[i]) if i < len(sube) else "",
                    "down": str(baja[i]) if i < len(baja) else "",
                })
            etq = "Genes movidos"
            if n_sube is not None or n_baja is not None:
                etq += f" — {_n(n_sube)} suben / {_n(n_baja)} bajan"
            if len(sube) > MAX_GENES or len(baja) > MAX_GENES:
                etq += f" (los {MAX_GENES} primeros de cada lado)"
            out.append({"type": "table", "label": etq,
                        "columns": ["up", "down"], "rows": filas,
                        "path": f"{pre}cellgemma" if h.get("cellgemma") else f"{pre}cell_response"})
            clave_cg = "cellgemma" if h.get("cellgemma") else "cell_response"
            marca(clave_cg)
            for k in ("genes_up", "genes_down", "n_up", "n_down"):
                consumed.add(f"{pre}{clave_cg}.{k}")

        # ── banda 2: los numeros, con la cabecera que se lee primero ─────────
        filas = []
        for etq, v in (("perturbacion", _cabecera(h.get("perturbation"))),
                       ("dataset", h.get("dataset")),
                       ("linea celular", h.get("cell_line")),
                       ("tipo celular", h.get("cell_type"))):
            if v not in (None, ""):
                filas.append({"field": etq, "value": str(v)})
        if n_sube is not None and n_baja is not None:
            try:
                filas.append({"field": "genes movidos en total",
                              "value": _n(float(n_sube) + float(n_baja))})
            except (TypeError, ValueError):
                pass
        if filas:
            out.append({"type": "facts", "label": "Lo que se corrio", "rows": filas,
                        "path": "__informe__cellgemma"})
            marca("perturbation", "dataset", "cell_line", "cell_type", "cell")

        # `published_quality` SE DIBUJA. El recorrido generico la daba por ausente
        # teniendo valor, y una exactitud que parece no medida se lee como mejor
        # de lo que es.
        if calidad:
            filas = []
            reparto = calidad.get("by_split")
            if isinstance(reparto, dict):
                for k, v in reparto.items():
                    filas.append({"field": str(k).replace("_", " "), "value": _f(v)})
            if filas or calidad.get("metric"):
                out.append({
                    "type": "facts",
                    "label": str(calidad.get("metric") or "Exactitud publicada"),
                    "rows": filas or [{"field": "metrica", "value": str(calidad.get("metric"))}],
                    "path": f"{pre}published_quality",
                })
            if calidad.get("caveat"):
                out.append({"type": "text", "label": "Sobre esa exactitud",
                            "text": str(calidad["caveat"])})
            marca("published_quality")
            for k in ("metric", "by_split", "caveat"):
                consumed.add(f"{pre}published_quality.{k}")
            if isinstance(reparto, dict):
                for k in reparto:
                    consumed.add(f"{pre}published_quality.by_split.{k}")

        if senal:
            filas = [{"field": etq, "value": str(senal[k])}
                     for etq, k in (("la senal viene de", "answer"), ("evidencia", "evidence"),
                                    ("consecuencia", "consequence"))
                     if senal.get(k)]
            if filas:
                out.append({"type": "facts", "label": "De donde viene la senal", "rows": filas,
                            "path": f"{pre}signal_comes_from"})
            marca("signal_comes_from")
            for k in ("answer", "evidence", "consequence"):
                consumed.add(f"{pre}signal_comes_from.{k}")

        # ── banda 4: lo que limita el resultado ──────────────────────────────
        no_cubre = _lista(feno.get("what_it_does_NOT_cover"))
        if no_cubre:
            cuerpo = "\n".join(f"· {x}" for x in no_cubre[:MAX_LIMITES])
            if len(no_cubre) > MAX_LIMITES:
                cuerpo += f"\n… y {len(no_cubre) - MAX_LIMITES} mas"
            out.append({"type": "text", "label": "Lo que esta aproximacion NO cubre",
                        "text": cuerpo})
            consumed.add(f"{pre}is_a_phenocopy_not_the_peptide.what_it_does_NOT_cover")

        if feno.get("docking_affinity_kcal") is not None:
            txt = f"afinidad del docking: {_f(feno['docking_affinity_kcal'])} kcal/mol"
            if feno.get("affinity_is_not_an_input_to_the_model"):
                txt += f" — {feno['affinity_is_not_an_input_to_the_model']}"
            out.append({"type": "text", "label": "Afinidad", "text": txt})

        if h.get("usage_note"):
            out.append({"type": "text", "label": "Para que sirve",
                        "text": str(h["usage_note"])})
            marca("usage_note")

        # Campos de servicio que no aportan nada dibujados, y que si no acaban
        # como parrafos anonimos debajo de la tarjeta.
        marca("available", "mean_shift_baseline", "decoder_error")

    return out
