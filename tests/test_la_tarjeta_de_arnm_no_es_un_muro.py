"""El resultado de ARNm, legible: los avisos arriba y las figuras con su leyenda.

Medido el 2026-12-02 pasando la sesion REAL `ps-350bfacd4b8a` (vacuna de ARNm
para KRAS/PDAC, 48 claves de primer nivel) por `cards.card()`:

                              antes    despues
  bloques                       251        116
  curvas `series`               131          3
  figuras `chart_image`           6          2   (tres figuras, dibujadas DOS veces)
  titulos de las figuras   "image",    su leyenda de verdad
                           "base64"

Las 128 curvas que desaparecieron eran UNA rejilla 8x8x8 de densidad y potencial
(`qdiffvision.electronic_structure.density_grid`) desplegada como 64 + 64
graficas de ocho puntos: el 52% de la tarjeta. Una rejilla no es una curva.

Y las figuras venian por triplicado: en `visualizations.<nombre>.base64`, en
`visualizations.images[]` y otra vez en un `images` de primer nivel.

Por que importa y no es estetica: el usuario leyo esa tarjeta de 251 bloques y
concluyo, razonablemente, que **no se habia generado ninguna visualizacion** --
cuando dentro habia dos PNG, una estructura secundaria con su MFE y un PDB de
Boltz-2 a pLDDT 94,49. Un resultado cuyos avisos van en el bloque 180 es un
resultado cuyos avisos nadie lee.

MOLEVERA / BIOQL
"""
from __future__ import annotations

import json

from studio import cards, cards_mrna

PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg=="

# La forma real, recortada a lo que decide.
REAL = {
    "pipeline": "mrna_therapeutic_v1",
    "construct_mode": "vaccine",
    "summary": {
        "n_systems_used": 9,
        "n_systems_in_roster": 14,
        "systems_used": ["Boltz-2 (Modal GPU)", "ESMFold (Modal GPU)"],
        "systems_skipped": [
            "Protenix (Modal GPU) — no Protenix ipTM returned",
            "Complexa (Modal GPU) — Complexa unavailable",
        ],
    },
    "structure_3d": {"plddt": 94.48530077934265, "method": "Boltz-2 (Modal A100, cuEq)",
                     "length_aa": 30},
    "rna_3d": {
        "full_mrna_3d": None,
        "full_mrna_3d_reason": "out_of_scope_length — the full mRNA is 421 nt (> 400 nt foldable limit)",
        "max_foldable_nt": 400,
        "n_folded": 0,
        "n_skipped": 2,
        "skipped": [{"error": "RibonanzaNet2 checkpoint download failed: HTTPError: HTTP Error 404"}],
    },
    "active_space_3d": {
        "available": True, "kind": "active_space_conformer", "format": "pdb",
        "pdb": "HETATM    1  N1  UNL     1      -2.924   0.401  -0.973  1.00  0.00           N  \n",
        "heavy_atoms": 8, "source_heavy_atoms": 258, "selection": "BRICS_active_fragment",
        "what_this_is_NOT": "This is the active-space fragment ... NOT the drug",
    },
    "pk_and_metabolism_not_computed": {
        "state": "UNRESOLVABLE",
        "why": "SMILES ambiguo: 2 candidatos distintos",
        "what_it_does_NOT_mean": "this is not a statement that the molecule has no half-life",
    },
    "qdiffvision": {
        "electronic_structure": {
            "density_grid": {
                "shape": [8, 8, 8],
                "spacing_angstrom": [0.5, 0.5, 0.5],
                "origin_angstrom": [0.0, 0.0, 0.0],
                "integrated_electrons_in_finite_box": 41.50592802907428,
                "role": "densidad y potencial en una caja finita",
                # 8x8x8: lo que el recorrido generico volcaba como 64 curvas
                "density_e_per_bohr3": [[[0.1] * 8] * 8] * 8,
                "mep_hartree_per_e": [[[-0.02] * 8] * 8] * 8,
            }
        }
    },
    "visualizations": {
        "domain_architecture": {"base64": PNG, "caption": "Domain architecture: Antigen(30aa)",
                                "type": "image/png"},
        "mrna_chain_map": {"base64": PNG,
                           "caption": "mRNA chain: 5'UTR(56) + CDS(144) + 3'UTR(98) + polyA(120) nt",
                           "type": "image/png"},
        "rna_secondary_structure": {
            "caption": "CDS 5'-end secondary structure (ViennaRNA, MFE=-27.8 kcal/mol)",
            "dot_bracket": "........(((.((.(((.(((((.(..(.((.((.(((..((((((((......))))..",
            "mfe_kcal_mol": -27.8, "type": "text/dot-bracket",
        },
        "images": [{"type": "domain_architecture", "image": PNG, "caption": "x", "format": "png"},
                   {"type": "mrna_chain_map", "image": PNG, "caption": "y", "format": "png"}],
    },
    "images": [{"type": "domain_architecture", "image": PNG, "caption": "x", "format": "png"},
               {"type": "mrna_chain_map", "image": PNG, "caption": "y", "format": "png"}],
    "provenance_manifest": {"entries": [{"i": i, "stage": f"s{i}"} for i in range(200)]},
}


def _tarjeta(p):
    return cards.card(p, tool="pipeline_mrna_therapeutic")


def _por_tipo(c, t):
    return [b for b in c["blocks"] if b.get("type") == t]


def _palabras(c):
    return [b.get("word") for b in _por_tipo(c, "status")]


# ── los avisos, en la banda 0 ──────────────────────────────────────────────

def test_dice_cuantos_sistemas_contestaron_de_los_que_se_intentaron():
    c = _tarjeta(REAL)
    assert "9 OF 14 SYSTEMS" in _palabras(c)
    donde = next(b["where"] for b in _por_tipo(c, "status") if b["word"] == "9 OF 14 SYSTEMS")
    assert "returned nothing" in donde


def test_los_sistemas_omitidos_salen_con_su_razon():
    c = _tarjeta(REAL)
    t = next(b for b in _por_tipo(c, "table") if "no devolvieron" in str(b.get("label")))
    assert len(t["rows"]) == 2
    assert any("Protenix" in str(r) for r in t["rows"])
    assert any("ipTM" in str(r) for r in t["rows"])


def test_la_abstencion_de_PK_se_ve_y_dice_lo_que_NO_significa():
    c = _tarjeta(REAL)
    assert "NO PK" in _palabras(c)
    donde = next(b["where"] for b in _por_tipo(c, "status") if b["word"] == "NO PK")
    assert "ambiguo" in donde
    assert "no half-life" in donde


def test_el_arn_3d_fuera_de_alcance_sale_con_el_numero_y_el_404():
    c = _tarjeta(REAL)
    assert "RNA 3D OUT OF SCOPE" in _palabras(c)
    donde = next(b["where"] for b in _por_tipo(c, "status") if b["word"] == "RNA 3D OUT OF SCOPE")
    assert "421 nt" in donde and "400" in donde
    assert "404" in donde, "el checkpoint que no se puede bajar es la causa, y debe viajar"


def test_declara_que_el_espacio_activo_NO_es_el_farmaco():
    c = _tarjeta(REAL)
    assert "ACTIVE SPACE ≠ DRUG" in _palabras(c)
    donde = next(b["where"] for b in _por_tipo(c, "status") if "ACTIVE SPACE" in str(b["word"]))
    assert "8" in donde and "258" in donde


# ── las figuras ───────────────────────────────────────────────────────────

def test_cada_figura_se_dibuja_UNA_vez_y_con_su_leyenda():
    c = _tarjeta(REAL)
    figs = _por_tipo(c, "chart_image")
    assert len(figs) == 2, [f.get("title") for f in figs]
    titulos = [f["title"] for f in figs]
    assert "Domain architecture: Antigen(30aa)" in titulos
    assert any("5'UTR(56)" in t for t in titulos)
    for f in figs:
        assert f["title"] not in ("image", "base64", "images")


def test_la_estructura_secundaria_no_se_disfraza_de_plegado():
    c = _tarjeta(REAL)
    b = next(b for b in _por_tipo(c, "facts") if "secondary structure" in str(b.get("label")))
    plano = json.dumps(b, ensure_ascii=False)
    assert "-27.80 kcal/mol" in plano or "-27.8 kcal/mol" in plano
    assert "no un plegado 3D" in b["note"]


# ── la rejilla, que era el 52% de la tarjeta ───────────────────────────────

def test_la_rejilla_sale_como_UN_bloque_y_no_como_128_curvas():
    c = _tarjeta(REAL)
    curvas = _por_tipo(c, "series")
    assert len(curvas) <= 3, [x.get("y_label") for x in curvas]
    b = next(b for b in _por_tipo(c, "facts") if "Rejilla" in str(b.get("label")))
    plano = json.dumps(b, ensure_ascii=False)
    assert "8×8×8" in plano
    assert "512" in plano                      # los puntos, contados
    assert "41.51" in plano or "41.5" in plano  # los electrones integrados
    assert "superficie de potencial" in b["note"]


def test_el_manifiesto_de_1700_kB_no_se_despliega():
    c = _tarjeta(REAL)
    b = next(b for b in _por_tipo(c, "facts") if "Manifiesto" in str(b.get("label")))
    assert any("no se despliega" in str(r.get("field")) for r in b["rows"])
    assert not any(str(x.get("label", "")).startswith("Provenance manifest")
                   for x in _por_tipo(c, "table")), "volvio a volcarse"


def test_la_tarjeta_entera_no_vuelve_a_ser_un_muro():
    c = _tarjeta(REAL)
    assert len(c["blocks"]) < 60, f"{len(c['blocks'])} bloques: el muro ha vuelto"


# ── que no reclame lo que no es suyo ──────────────────────────────────────

def test_un_resultado_que_no_es_de_arnm_no_se_toca():
    for ajeno in ({"admet_classical": {"logp": 2.1}}, {"docking": {"poses": []}},
                  {"pipeline": "docking_v2"}, [], "texto", None, 7):
        assert cards_mrna.mrna_blocks(ajeno, set()) == []


def test_acepta_el_resultado_envuelto_en_result():
    assert cards_mrna.mrna_blocks({"result": REAL}, set())


def test_una_clave_ausente_no_dibuja_su_bloque_ni_inventa_un_valor():
    recortado = {k: v for k, v in REAL.items()
                 if k not in ("rna_3d", "pk_and_metabolism_not_computed", "active_space_3d")}
    c = _tarjeta(recortado)
    assert "RNA 3D OUT OF SCOPE" not in _palabras(c)
    assert "NO PK" not in _palabras(c)
    assert "ACTIVE SPACE ≠ DRUG" not in _palabras(c)
    malos = {"none", "nan", "undefined", "null"}
    for b in c["blocks"]:
        for fila in b.get("rows") or []:
            if isinstance(fila, dict):
                for v in fila.values():
                    assert str(v).strip().lower() not in malos, (b.get("label"), fila)
