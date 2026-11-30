"""La película animaba un camino que nadie calculó, y lo presentaba sin decirlo.

Vina devuelve una **pose**, no una trayectoria. `dock_film` mete el ligando en
línea recta por el eje centro-del-receptor → sitio con un smoothstep: el último
fotograma es la pose calculada, y los 23 anteriores son un dibujo de cómo
podría haber entrado.

El pie de la ventana decía `ligand close-up` y nada más. Alguien que mira 24
fotogramas de una molécula entrando en un bolsillo lee una historia de unión
—por dónde entra, qué toca primero—, y aquí no hay nada de eso que medir.

Es el mismo defecto que ya se cerró en la tarjeta de acople el 2026-11-29,
cuando el `ligand_sdf` de BioQL (un confórmero de RDKit trasladado al centro
del bolsillo, a 0,56 Å de la proteína) se dibujaba al lado de −9,158 kcal/mol
como si fuese la pose medida. Aquí la pose SÍ es la medida; lo inventado es el
camino hasta ella.

Y `approach_ok` vivía sólo dentro del guion de PyMOL, así que la ventana no
distinguía siquiera una entrada de una órbita.
"""
import ast
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
FILM = (BASE / "studio" / "dock_film.py").read_text(encoding="utf-8")
APPJS = (BASE / "app" / "web" / "app.js").read_text(encoding="utf-8")


def test_el_guion_dice_que_movimiento_hizo():
    assert "FILMMOTION" in FILM, "approach_ok volvio a quedarse dentro del guion"
    assert 'print("FILMMOTION' in FILM


def test_el_padre_lo_lee_y_lo_pasa():
    assert 'ln.startswith("FILMMOTION ")' in FILM
    assert '"motion": movimiento' in FILM
    assert '"motion_note"' in FILM


def test_la_nota_dice_que_el_camino_no_se_calculo():
    i = FILM.find('"motion_note"')
    trozo = FILM[i:i + 900]
    assert "was not computed" in trozo, (
        "la nota tiene que decir que el camino es un dibujo, no una trayectoria medida"
    )
    # La cadena viaja partida en dos lineas de fuente, asi que se junta antes de mirar.
    junto = trozo.replace('"\n', "").replace('"', "").replace("\n", " ")
    junto = " ".join(junto.split())
    assert "the final frame is the computed pose" in junto, (
        "y tiene que separar lo que SI se calculo (la pose) de lo que no (el camino)"
    )


def test_la_orbita_tambien_se_explica():
    i = FILM.find('"motion_note"')
    trozo = FILM[i:i + 900]
    assert "no approach was animated because none was computed" in trozo


def test_la_ventana_lo_enseña():
    # No basta con que el nombre aparezca: tiene que ser la nota la que decide que se
    # dibuje. Con `if (false)` el nombre seguia en el fichero y el aviso no salia.
    assert "if (v.motion_note)" in APPJS, "la nota llega a la ventana y no se dibuja"
    assert 'el("p", "fine film-note", v.motion_note)' in APPJS
    assert 'v.motion === "approach"' in APPJS, (
        "el pie volvio a poner lo mismo para una entrada y para una orbita"
    )


def test_el_pie_ya_no_dice_solo_ligand_close_up():
    assert '"ligand close-up"' not in APPJS, (
        "'ligand close-up' no distingue una entrada dibujada de una orbita"
    )


DEFECTOS = {
    "el guion deja de declarar el movimiento": (
        'print("FILMMOTION %s" % ("approach" if approach_ok else "orbit"))\n',
        "",
        "FILM",
    ),
    "la nota desaparece del valor": (
        '                         "motion_note": (',
        '                         "motion_note_desactivada": (',
        "FILM",
    ),
    "la ventana deja de dibujar la nota": (
        "  if (v.motion_note) {",
        "  if (false) {",
        "APPJS",
    ),
}


@pytest.mark.parametrize("nombre", sorted(DEFECTOS))
def test_inyectar_el_defecto_hace_fallar_al_guardia(nombre):
    """Un guardia que nunca falla es el mismo defecto que previene."""
    viejo, nuevo, cual = DEFECTOS[nombre]
    fuente = FILM if cual == "FILM" else APPJS
    assert fuente.count(viejo) == 1, f"ancla perdida para: {nombre}"
    roto = fuente.replace(viejo, nuevo, 1)

    g = dict(globals())
    g[cual] = roto
    fallo = []
    for f in (test_el_guion_dice_que_movimiento_hizo, test_el_padre_lo_lee_y_lo_pasa,
              test_la_nota_dice_que_el_camino_no_se_calculo, test_la_orbita_tambien_se_explica,
              test_la_ventana_lo_enseña, test_el_pie_ya_no_dice_solo_ligand_close_up):
        probada = type(f)(f.__code__, g, f.__name__, f.__defaults__, f.__closure__)
        try:
            probada()
        except AssertionError:
            fallo.append(f.__name__)
    assert fallo, f"inyectado '{nombre}' y los guardias siguieron en verde"
