"""Los dos botones de PyMOL no servían sobre un acople, por tres sitios.

Las imágenes salieron llamando a `render3d.render` y `dock_film.film` desde
Python, con la pose recortada a mano. El camino que toma la VENTANA es otro, y
por él no salía nada:

  1. **Una pose no contaba como ligando.** El acople devuelve su mejor pose en
     `best_pose_pdbqt`, y `cards.py` le pone `role: "pose"`. Los dos
     manejadores buscaban `role === "ligand" || role === "molecule"`, cada uno
     con su selector escrito a mano. Es el mismo defecto que se cerró en el
     visor 3Dmol el 2026-11-29 y que quedó vivo aquí, justo porque había tres
     copias de la misma decisión.
  2. **`pdbqt` no era un formato que se escribiese a disco.** `EXT` no lo
     tiene, así que la pose volvía ABSENT.
  3. **El botón de la foto renderizaba la proteína PELADA**:
     `parts.find(p => p.role !== "ligand")` sobre `[proteína, pose]` es la
     proteína. La foto salía sin el resultado dentro.

Y una cuarta, que también tenía mi corrida a mano: el `protein_pdb` de 1M17
trae **AQ4 (29 átomos, la erlotinib del cristal) y 20 aguas**. Receptor + pose
pone DOS erlotinibs en el mismo hueco y nadie puede decir cuál es el resultado
de la corrida — y el `surface` de la película, que se traza con
`byres (receptor within 7.5 of ligand)`, se dibuja alrededor de las dos. Es la
misma confusión que ya costó un recuento de contactos de 1,03 Å.
"""
import json
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
APPJS = (BASE / "app" / "web" / "app.js").read_text(encoding="utf-8")

from studio import render3d  # noqa: E402
from studio.dock_film import film  # noqa: E402

CRISTAL = (
    "ATOM      1  N   MET A   1      10.000  10.000  10.000  1.00 20.00           N\n"
    "ATOM      2  CA  MET A   1      11.000  10.000  10.000  1.00 20.00           C\n"
    "HETATM 2000  C1  AQ4 A 500      12.000  10.000  10.000  1.00 20.00           C\n"
    "HETATM 2001  O   HOH A 600      13.000  10.000  10.000  1.00 20.00           O\n"
)

POSE_PDBQT = (
    "MODEL 1\n"
    "REMARK VINA RESULT:   -9.158\n"
    "ATOM      1  C   UNL     1      12.100  10.100  10.100  1.00  0.00     0.012 C \n"
    "ENDMDL\n"
    "MODEL 2\n"
    "ATOM      1  C   UNL     1      99.000  99.000  99.000  1.00  0.00     0.012 C \n"
    "ENDMDL\n"
)


# ------------------------------------------------------------------ el formato


def test_un_pdbqt_se_convierte_y_se_queda_con_la_primera_pose():
    salida = render3d.pdbqt_a_pdb(POSE_PDBQT)
    assert "12.100" in salida, "se perdio la mejor pose"
    assert "99.000" not in salida, (
        "entro la SEGUNDA pose: las de Vina vienen ordenadas por energia y la "
        "pelicula ensenaria dos ligandos"
    )
    assert "MODEL" not in salida and "REMARK" not in salida
    assert max(len(l) for l in salida.splitlines()) <= 66, (
        "quedaron las columnas de carga parcial y tipo de AutoDock, que no son PDB"
    )


def test_preparar_reconoce_pdbqt():
    _, ext = render3d.preparar(POSE_PDBQT, "pdbqt")
    assert ext == "pdb", "pdbqt volvia ABSENT y por eso el boton no filmaba nada"
    _, ext = render3d.preparar("x", "ladrillo")
    assert ext is None


# ------------------------------------------------------------------ el cristal


def test_lo_del_cristal_sale_y_se_cuenta():
    texto, fuera, nombres = render3d.sin_lo_del_cristal(CRISTAL)
    assert "AQ4" not in texto and "HOH" not in texto
    assert "MET" in texto, "se llevo por delante la proteina"
    assert fuera == 2
    assert nombres == ["AQ4"], "hay que poder NOMBRAR lo que se quito, no solo contarlo"


def test_quitar_en_silencio_no_vale():
    """Lo quitado viaja hasta la ventana en los dos sitios."""
    for fuente in (
        (BASE / "studio" / "render3d.py").read_text(encoding="utf-8"),
        (BASE / "studio" / "dock_film.py").read_text(encoding="utf-8"),
    ):
        assert '"removed_het"' in fuente and '"crystal_ligands"' in fuente
    # Que el nombre aparezca no basta: con la funcion renombrada las dos llamadas
    # seguian ahi y el guardia pasaba. Se exige la DEFINICION y los dos usos.
    assert "function crystalNote(v) {" in APPJS, "se quito la funcion que lo dice"
    assert APPJS.count("crystalNote(") >= 3, "la foto y la pelicula tienen que llamarla"
    assert "crystal heteroatom(s) left out" in APPJS


# ------------------------------------------------------------------ la ventana


def test_una_sola_definicion_de_quien_es_el_ligando():
    assert "ROLES_LIGANDO" in APPJS
    assert '"pose"' in APPJS.split("ROLES_LIGANDO")[1][:120], (
        "una pose del acople tiene que contar como ligando"
    )
    # y los selectores a mano, fuera: tres copias fue lo que dejo vivo el defecto
    assert APPJS.count('p.role === "ligand" || p.role === "molecule"') == 0, (
        "volvio un selector escrito a mano en vez de ligandPart()"
    )


def test_la_foto_lleva_el_ligando_dentro():
    assert 'parts.find((p) => p.role !== "ligand")' not in APPJS, (
        "el boton PyMOL volvio a mandar la proteina pelada"
    )
    i = APPJS.find('await api("/api/render3d"')
    assert i != -1
    trozo = APPJS[i:i + 300]
    assert "ligand:" in trozo and "ligand_format:" in trozo


def test_los_dos_botones_usan_los_mismos_ayudantes():
    assert APPJS.count("receptorPart(parts)") >= 2
    assert APPJS.count("ligandPart(parts") >= 2


# ------------------------------------------------------------------ de verdad


@pytest.mark.skipif(not render3d.binary(), reason="no hay PyMOL en esta maquina")
def test_la_pose_cruda_del_acople_se_dibuja_de_verdad():
    """Sin recortar nada a mano: el pdbqt tal cual lo da la tarjeta."""
    r = render3d.render(CRISTAL, "pdb", style="cartoon", width=320, height=240,
                        ligand=POSE_PDBQT, ligand_fmt="pdbqt")
    assert r.state == "RESOLVED", r.detail
    assert r.value["has_ligand"] is True
    assert r.value["removed_het"] == 2
    assert r.value["crystal_ligands"] == ["AQ4"]


DEFECTOS = {
    "una pose deja de ser ligando": ('const ROLES_LIGANDO = ["pose", "ligand", "molecule"];',
                                     'const ROLES_LIGANDO = ["ligand", "molecule"];'),
    "la foto vuelve a ir sin ligando": ("        ligand: suyo ? suyo.data : \"\", ligand_format: suyo ? suyo.format : \"\",",
                                        ""),
    "lo quitado deja de decirse": ("function crystalNote(v) {", "function crystalNoteApagada(v) {"),
}


@pytest.mark.parametrize("nombre", sorted(DEFECTOS))
def test_inyectar_el_defecto_hace_fallar_al_guardia(nombre):
    viejo, nuevo = DEFECTOS[nombre]
    assert APPJS.count(viejo) == 1, f"ancla perdida para: {nombre}"
    g = dict(globals())
    g["APPJS"] = APPJS.replace(viejo, nuevo, 1)
    fallo = []
    for f in (test_una_sola_definicion_de_quien_es_el_ligando, test_la_foto_lleva_el_ligando_dentro,
              test_quitar_en_silencio_no_vale, test_los_dos_botones_usan_los_mismos_ayudantes):
        probada = type(f)(f.__code__, g, f.__name__, f.__defaults__, f.__closure__)
        try:
            probada()
        except AssertionError:
            fallo.append(f.__name__)
    assert fallo, f"inyectado '{nombre}' y los guardias siguieron en verde"
