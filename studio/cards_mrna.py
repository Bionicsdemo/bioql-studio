"""El resultado del pipeline de ARNm, legible, con los avisos ARRIBA.

Por que hace falta un detector
------------------------------
Medido el 2026-12-02 pasando la sesion REAL `ps-350bfacd4b8a` (vacuna de ARNm
para KRAS/PDAC, 48 claves de primer nivel) por `cards.card()`: salian **251
bloques**. Entre ellos, de 131 `series` y 70 `text` SIN TITULO, estaban
enterradas las seis figuras (tituladas "image" y "base64") y los dos bloques
3D. El usuario leyo esa tarjeta y concluyo, razonablemente, que **no se habia
generado ninguna visualizacion** -- cuando habia seis PNG y un PDB de Boltz-2 a
pLDDT 94,49 dentro del sobre.

Eso no es estetica. Un resultado de 251 bloques donde los avisos van en el
bloque 180 es un resultado cuyos avisos nadie lee.

Y el muro tiene una causa medible: `provenance_manifest` pesa **1,67 MB** en
ese resultado, `nmr_spectrum` 59 KB y `spectrum_1h.peaks` trae 200 filas. El
recorrido generico las vuelca enteras porque nadie las reclama.

Lo que va en la banda 0, antes de cualquier numero
--------------------------------------------------
1. Cuantos sistemas CONTESTARON de los que se intentaron. En la corrida medida,
   9 de 14: Protenix, Complexa, BioHNet, ChemBERTa e Hyaline quedaron fuera, y
   cada uno con su razon. Una tarjeta que no lo diga se lee como si el pipeline
   entero hubiera corrido.
2. Que PK y metabolismo NO se calcularon, cuando es el caso. El 2026-12-02 se
   cerro el fallo por el que corrian sobre un fragmento BRICS de 8 atomos en
   vez del farmaco; ahora se abstienen, y esa abstencion es informacion.
3. Que el ARN 3D esta FUERA DE ALCANCE y por que (421 nt contra un limite de
   400, mas el checkpoint de RibonanzaNet2 que devuelve 404). No es un fallo
   silencioso: el pipeline lo declara, y la tarjeta tiene que repetirlo.
4. Que el espacio activo NO es el farmaco, cuando viene su 3D.

Las rutas se marcan en `consumed` con el formato EXACTO de `_walk` (`a.b`,
`a[0].b`, sin prefijo inventado). Una ruta con otro formato no marca nada y el
recorrido generico vuelve a volcar el mismo arbol debajo.

MOLEVERA / BIOQL
"""

from __future__ import annotations

from typing import Any

MAX_OMITIDOS = 10
MAX_FIGURAS = 8


def _f(v: Any) -> str:
    """Un numero legible, o una raya. Nunca un 0 donde no habia dato."""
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
    """Un CONTEO: entero. "9.00 sistemas" se lee como una medida que no es."""
    if v is None:
        return "—"
    try:
        return f"{int(round(float(v))):,}"
    except (TypeError, ValueError):
        return str(v)


def _corta(v: Any, tope: int = 150) -> str:
    """Solo lo que cabe en una linea. `rna_3d.honest_note` trae parrafos."""
    s = str(v or "").strip().replace("\n", " ")
    return s if len(s) <= tope else s[: tope - 1].rstrip() + "…"


def _lista(v: Any) -> list:
    return v if isinstance(v, list) else []


def _dict(v: Any) -> dict:
    return v if isinstance(v, dict) else {}


def _es_de_arnm(payload: Any) -> dict | None:
    """El cuerpo del resultado de ARNm, o None. Acepta el envoltorio `result`."""
    for cuerpo in (payload, _dict(payload).get("result")):
        d = _dict(cuerpo)
        if not d:
            continue
        tuberia = str(d.get("pipeline") or "")
        if tuberia.startswith("mrna_therapeutic") or "construct_mode" in d:
            return d
    return None


def mrna_blocks(payload: Any, consumed: set[str]) -> list[dict]:
    """Los bloques del resultado de ARNm. Lista vacia si no es uno."""
    d = _es_de_arnm(payload)
    if d is None:
        return []
    # El prefijo: si el resultado venia envuelto, las rutas de `_walk` lo llevan.
    pre = "" if d is payload else "result."

    fuera: list[dict] = []
    marca = lambda *rutas: [consumed.add(pre + r) for r in rutas]  # noqa: E731

    # ── banda 0: los avisos ────────────────────────────────────────────────
    modo = d.get("construct_mode")
    if modo:
        fuera.append({"type": "status", "word": str(modo).upper(),
                      "where": "construct_mode: para que se diseno el ARNm"})
        marca("construct_mode")

    res = _dict(d.get("summary"))
    usados, omitidos = _lista(res.get("systems_used")), _lista(res.get("systems_skipped"))
    if usados or omitidos:
        n_usados = res.get("n_systems_used", len(usados))
        n_lista = res.get("n_systems_in_roster")
        fuera.append({
            "type": "status",
            "word": f"{_n(n_usados)} OF {_n(n_lista) if n_lista else '?'} SYSTEMS",
            "where": (
                f"{_n(len(omitidos))} systems returned nothing this run and are named below "
                "with their reason. A card that does not say this reads as if the whole "
                "pipeline had run."
            ),
        })
        marca("summary.systems_used", "summary.systems_skipped",
              "summary.n_systems_used", "summary.n_systems_in_roster",
              "summary.n_systems", "summary.n_systems_note")

    sin_pk = _dict(d.get("pk_and_metabolism_not_computed"))
    if sin_pk:
        fuera.append({
            "type": "status", "word": "NO PK",
            "where": _corta(sin_pk.get("why"), 190) + " — " + _corta(
                sin_pk.get("what_it_does_NOT_mean"), 190),
        })
        marca("pk_and_metabolism_not_computed.why",
              "pk_and_metabolism_not_computed.state",
              "pk_and_metabolism_not_computed.what_it_does_NOT_mean")

    arn = _dict(d.get("rna_3d"))
    if arn and not arn.get("full_mrna_3d"):
        motivo = _corta(arn.get("full_mrna_3d_reason"), 200)
        omitidas = _lista(arn.get("skipped"))
        err = ""
        for s in omitidas:
            if isinstance(s, dict) and s.get("error"):
                err = " " + _corta(s["error"], 150)
                break
        fuera.append({
            "type": "status", "word": "RNA 3D OUT OF SCOPE",
            "where": (motivo or "the full mRNA was not folded") + err,
        })
        marca("rna_3d.full_mrna_3d", "rna_3d.full_mrna_3d_reason", "rna_3d.honest_note",
              "rna_3d.note", "rna_3d.policy", "rna_3d.max_foldable_nt",
              "rna_3d.n_folded", "rna_3d.n_skipped", "rna_3d.elements",
              "rna_3d.engine", "rna_3d.source")
        for i in range(len(omitidas)):
            marca(f"rna_3d.skipped[{i}].error", f"rna_3d.skipped[{i}].element",
                  f"rna_3d.skipped[{i}].reason")

    esp = _dict(d.get("active_space_3d"))
    if esp.get("available"):
        fuera.append({
            "type": "status", "word": "ACTIVE SPACE ≠ DRUG",
            "where": (
                f"the 3D below with {_n(esp.get('heavy_atoms'))} heavy atoms is the "
                f"{esp.get('selection') or 'active-space'} fragment the quantum step ran on, "
                f"not the drug ({_n(esp.get('source_heavy_atoms'))} heavy atoms)"
            ),
        })
        marca("active_space_3d.what_this_is_NOT", "active_space_3d.selection",
              "active_space_3d.heavy_atoms", "active_space_3d.source_heavy_atoms",
              "active_space_3d.pymol_script_note", "active_space_3d.kind",
              "active_space_3d.source", "active_space_3d.n_atoms",
              "active_space_3d.format", "active_space_3d.available")

    # ── el informe, que va primero por su `path` ──────────────────────────
    filas: list[dict] = []
    if d.get("pipeline"):
        filas.append({"field": "pipeline", "value": str(d["pipeline"])})
        marca("pipeline")
    est = _dict(d.get("structure_3d"))
    if est.get("plddt") is not None:
        filas.append({"field": "pLDDT del constructo", "value": _f(est.get("plddt")),
                      "note": _corta(est.get("method"), 90)})
        marca("structure_3d.plddt", "structure_3d.method", "structure_3d.length_aa",
              "structure_3d.display_note")
    cod = _dict(d.get("codon_optimization"))
    if cod:
        filas.append({
            "field": "optimizacion de codones",
            "value": _corta(cod.get("backend"), 70),
            "note": ("coincide con el clasico" if cod.get("agrees_with_classical")
                     else "NO coincide con el brazo clasico"),
        })
        marca("codon_optimization.backend", "codon_optimization.agrees_with_classical",
              "codon_optimization.available")
    gen = _dict(d.get("trained_generator"))
    if gen.get("checkpoint_name"):
        filas.append({
            "field": "generador propio",
            "value": str(gen.get("checkpoint_name")),
            "note": _corta(gen.get("training_status"), 80),
        })
        marca("trained_generator.checkpoint_name", "trained_generator.training_status",
              "trained_generator.honest_note", "trained_generator.dataset",
              "trained_generator.required_next_evidence")
    if filas:
        fuera.append({"type": "facts", "label": "El constructo", "rows": filas,
                      "path": "__informe__mrna"})

    # ── la tabla que explica los huecos ───────────────────────────────────
    if omitidos:
        tf = []
        for s in omitidos[:MAX_OMITIDOS]:
            txt = str(s)
            sistema, _, razon = txt.partition("—")
            tf.append({"system": sistema.strip() or txt[:60],
                       "why it returned nothing": razon.strip() or "—"})
        fuera.append({
            "type": "table",
            "label": f"Sistemas que no devolvieron nada ({_n(len(omitidos))})",
            "rows": tf,
            "note": ("Esto NO es un fallo oculto: el pipeline los declara. Un resultado "
                     "sin esta tabla se lee como si todo hubiera corrido."),
        })

    # ── las figuras, UNA vez y con su leyenda ─────────────────────────────
    #
    # Medido: cada figura viene DOS veces -- en `visualizations.<nombre>.base64`
    # y otra vez en `visualizations.images[i].image` -- asi que salian seis
    # bloques para tres figuras, y tituladas "image" y "base64", que no dicen
    # nada. La leyenda ya venia en el propio sobre; solo habia que usarla.
    vis = _dict(d.get("visualizations"))
    imgs = _lista(vis.get("images"))
    for nombre in ("domain_architecture", "mrna_chain_map"):
        fig = _dict(vis.get(nombre))
        b64 = fig.get("base64")
        if not isinstance(b64, str) or len(b64) < 64:
            continue
        titulo = _corta(fig.get("caption"), 110) or nombre.replace("_", " ")
        fuera.append({"type": "chart_image", "png_base64": b64, "title": titulo})
        marca(f"visualizations.{nombre}.base64", f"visualizations.{nombre}.caption",
              f"visualizations.{nombre}.type")
        # y la copia de `images[]`, para que no se dibuje la misma figura dos veces
        for i, it in enumerate(imgs):
            if isinstance(it, dict) and it.get("type") == nombre:
                for k in ("image", "caption", "format", "title", "type", "width", "height"):
                    marca(f"visualizations.images[{i}].{k}")
                marca(f"visualizations.images[{i}]")

    # `images` existe DOS veces: dentro de `visualizations` y en el primer nivel
    # (47 KB en el resultado medido). Son las mismas figuras por tercera vez, y
    # salian tituladas "image". Se reclaman las que ya se dibujaron arriba.
    ya = {"domain_architecture", "mrna_chain_map"}
    for raiz, items in (("images", _lista(d.get("images"))),
                        ("visualizations.images", imgs)):
        for i, it in enumerate(items):
            if not isinstance(it, dict) or it.get("type") not in ya:
                continue
            for k in list(it.keys()):
                marca(f"{raiz}[{i}].{k}")
            marca(f"{raiz}[{i}]")
        if items and all(isinstance(x, dict) and x.get("type") in ya for x in items):
            marca(raiz)

    arn2 = _dict(vis.get("rna_secondary_structure"))
    if arn2.get("dot_bracket"):
        fuera.append({
            "type": "facts",
            "label": _corta(arn2.get("caption"), 110) or "Estructura secundaria del ARN",
            "rows": [
                {"field": "MFE", "value": _f(arn2.get("mfe_kcal_mol")) + " kcal/mol"},
                {"field": "longitud", "value": _n(len(str(arn2.get("dot_bracket") or "")))
                 + " nt"},
                {"field": "notacion de puntos y parentesis",
                 "value": _corta(arn2.get("dot_bracket"), 120)},
            ],
            "note": ("Es una estructura SECUNDARIA (emparejamiento de bases), no un "
                     "plegado 3D: son dos cosas distintas y no se puntuan igual."),
        })
        for k in ("dot_bracket", "mfe_kcal_mol", "caption", "type", "sequence"):
            marca(f"visualizations.rna_secondary_structure.{k}")
        marca("visualizations.rna_secondary_structure")

    # ── la rejilla de densidad: un campo, no 128 graficas de lineas ───────
    #
    # `density_grid` trae `density_e_per_bohr3` y `mep_hartree_per_e` como listas
    # anidadas 8x8x8. El recorrido generico convierte cada rebanada en una curva
    # de indice contra valor -- y con razon, porque veinte flotantes en una frase
    # no se leen -- pero aqui salen 64 + 64 = 128 curvas de ocho puntos, que es
    # el 52% de los 251 bloques de la tarjeta medida. Una rejilla no es una
    # curva: es un campo, y lo que se hace con ella es una SUPERFICIE sobre la
    # molecula, no 128 graficas.
    rej = _dict(_dict(d.get("qdiffvision")).get("electronic_structure")).get("density_grid")
    rej = _dict(rej)
    if rej:
        forma = _lista(rej.get("shape"))
        n_pts = 1
        for x in forma:
            try:
                n_pts *= int(x)
            except (TypeError, ValueError):
                n_pts = 0
        esp = _lista(rej.get("spacing_angstrom"))
        fuera.append({
            "type": "facts",
            "label": "Rejilla electronica (densidad y potencial)",
            "rows": [
                {"field": "forma", "value": "×".join(str(x) for x in forma) or "—",
                 "note": f"{_n(n_pts)} puntos" if n_pts else None},
                {"field": "espaciado", "value": (" / ".join(_f(x) for x in esp) + " Å")
                 if esp else "—"},
                {"field": "electrones integrados en la caja",
                 "value": _f(rej.get("integrated_electrons_in_finite_box"))},
                {"field": "para que sirve", "value": _corta(rej.get("role"), 120)},
            ],
            "note": (
                "La rejilla NO se dibuja como curvas: un campo 3D pintado como 128 "
                "graficas de ocho puntos no dice nada. Con el PDB del espacio activo "
                "de arriba, estos valores son una superficie de potencial sobre la "
                "molecula."
            ),
        })
        for sub in ("density_e_per_bohr3", "mep_hartree_per_e", "shape",
                    "spacing_angstrom", "origin_angstrom", "role",
                    "integrated_electrons_in_finite_box"):
            _marca_sub(rej.get(sub), f"qdiffvision.electronic_structure.density_grid.{sub}",
                       pre, consumed)
        marca("qdiffvision.electronic_structure.density_grid")

    # ── las ramas gordas: una ficha en vez de 200 filas ───────────────────
    for rama, etiqueta in (("provenance_manifest", "Manifiesto de procedencia"),
                           ("nmr_spectrum", "Espectro de RMN"),
                           ("predicted_spectrum", "Espectro predicho"),
                           ("spectrum_1h", "Espectro 1H")):
        v = d.get(rama)
        if not isinstance(v, (dict, list)) or not v:
            continue
        import json as _json

        try:
            peso = len(_json.dumps(v, default=str))
        except Exception:  # noqa: BLE001
            peso = 0
        n_items = len(v)
        fuera.append({
            "type": "facts",
            "label": etiqueta,
            "rows": [
                {"field": "entradas", "value": _n(n_items)},
                {"field": "tamano", "value": f"{peso / 1024:.0f} KB"},
                {"field": "no se despliega aqui",
                 "value": "esta entero en el resultado firmado"},
            ],
        })
        _marca_rama(d, rama, pre, consumed)

    return fuera


def _marca_rama(d: dict, rama: str, pre: str, consumed: set[str]) -> None:
    """Marca TODA una rama con el formato de `_walk`, para que no se vuelque.

    Sin esto el recorrido generico dibuja las 200 filas del manifiesto debajo de
    la ficha que acaba de resumirlo -- y el muro sigue ahi, solo que mas abajo.
    """

    def anda(nodo: Any, ruta: str) -> None:
        consumed.add(pre + ruta)
        if isinstance(nodo, dict):
            for k, v in nodo.items():
                anda(v, f"{ruta}.{k}")
        elif isinstance(nodo, list):
            for i, v in enumerate(nodo):
                anda(v, f"{ruta}[{i}]")

    anda(d.get(rama), rama)


def _marca_sub(nodo: Any, ruta: str, pre: str, consumed: set[str]) -> None:
    """Marca una sub-rama anidada entera, con el formato de `_walk`."""
    consumed.add(pre + ruta)
    if isinstance(nodo, dict):
        for k, v in nodo.items():
            _marca_sub(v, f"{ruta}.{k}", pre, consumed)
    elif isinstance(nodo, list):
        for i, v in enumerate(nodo):
            _marca_sub(v, f"{ruta}[{i}]", pre, consumed)
