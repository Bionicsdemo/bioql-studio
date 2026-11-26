"""El rol de una estructura se decide por su CONTENIDO, no por su formato.

QUE PASABA
    `_struct_parts` asignaba `role = "protein" if fmt in ("pdb", "cif") else ...`.
    El formato no dice que hay dentro: un conformero de una molecula pequeña
    tambien es un PDB, y llegaba al visor etiquetado como proteina.

    Importa porque `app/web/app.js` NO los dibuja igual -- separa receptor
    (`protein|complex|pocket`) de ligando (`ligand|molecule`) y al receptor lo
    trata como cadena. Un ligando de 21 atomos, sin esqueleto peptidico,
    dibujado como proteina sale vacio o deformado. Y eso no se lee como un
    fallo: se lee como "esta molecula no tiene estructura".

    Aparecio el 2026-11-26 al empezar a publicar conformeros para toxicologia y
    farmacologia, que son estudios sobre moleculas pequeñas. Medido sobre una
    sesion real: el PDB del conformero de aspirina trae 0 `ATOM` y 21 `HETATM`,
    y el bloque salia con `role: "protein"`.

LA REGLA, Y SU LIMITE
    Un PDB SIN un solo registro `ATOM  ` y con `HETATM` no es una proteina. Un
    complejo proteina+ligando SI trae `ATOM`, asi que sigue siendo `protein` --
    que es lo correcto: el receptor manda el modo de dibujo. La regla no mira
    nombres de clave ni campos propios, asi que vale para cualquier ligando y no
    solo para los conformeros que genera `pipeline_finalize`.
"""

from __future__ import annotations

import pytest

from studio import cards

PROTEINA = (
    "ATOM      1  N   MET A   1      27.340  24.430   2.614  1.00  0.00           N  \n"
    "ATOM      2  CA  MET A   1      26.266  25.413   2.842  1.00  0.00           C  \n"
)
LIGANDO = (
    "HETATM    1  C1  UNL     1       3.291  -0.552  -0.535  1.00  0.00           C  \n"
    "HETATM    2  O1  UNL     1       1.719  -0.828   1.273  1.00  0.00           O  \n"
)


def test_un_pdb_de_puro_hetatm_es_un_ligando():
    assert cards._rol_por_contenido("protein", "pdb", LIGANDO) == "ligand"


def test_una_proteina_de_verdad_no_se_toca():
    assert cards._rol_por_contenido("protein", "pdb", PROTEINA) == "protein"


def test_un_complejo_con_aguas_sigue_siendo_proteina():
    """ATOM + HETATM es un receptor con ligandos o aguas: manda el receptor."""
    assert cards._rol_por_contenido("protein", "pdb", PROTEINA + LIGANDO) == "protein"


@pytest.mark.parametrize("rol", ["ligand", "molecule", "pose", "pocket"])
def test_los_roles_que_ya_eran_correctos_no_se_tocan(rol):
    assert cards._rol_por_contenido(rol, "pdb", LIGANDO) == rol


@pytest.mark.parametrize("fmt", ["sdf", "mol2", "xyz"])
def test_solo_aplica_a_formatos_de_tipo_pdb(fmt):
    """Un SDF ya venia con su rol correcto de la tabla; no se reinterpreta."""
    assert cards._rol_por_contenido("protein", fmt, LIGANDO) == "protein"


def test_un_texto_vacio_no_revienta_ni_reclasifica():
    assert cards._rol_por_contenido("protein", "pdb", "") == "protein"
    assert cards._rol_por_contenido("protein", "pdb", None) == "protein"


def test_el_bloque_molecule3d_sale_con_el_rol_corregido():
    """De punta a punta: un payload con un conformero produce `role: ligand`."""
    payload = {
        "pipeline": "TOXICOLOGY_STUDY",
        "structure_3d": {
            "available": True,
            "kind": "ligand_conformer",
            "format": "pdb",
            "pdb": LIGANDO,
        },
    }
    bloques = cards.card(payload)["blocks"]
    tresd = [b for b in bloques if b.get("type") == "molecule3d"]
    assert tresd, "el conformero tiene que producir un bloque de visor"
    roles = [p.get("role") for b in tresd for p in b.get("parts", [])]
    assert "ligand" in roles, "roles=%r" % roles
    assert "protein" not in roles, "un conformero NO es una proteina: roles=%r" % roles
