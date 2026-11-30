"""Un número en pantalla que deja de preguntarse es una afirmación, no una lectura.

El 2026-11-30 la barra lateral decía **"1 of 96 need a look"** mientras el
registro firmado ya traía **0 marcadas de 100**: el único resultado en rojo se
había quedado fuera de la ventana de cien filas, y el contador no se había
vuelto a calcular.

Por qué: el tick de seis segundos sólo redibujaba la página ABIERTA, y el
contador se recalculaba dentro de `drawFindings`. Quien trabajaba en el chat
—que es donde se trabaja— se quedaba con el número del arranque para siempre, y
la única forma de enterarse de que ya no había nada era abrir la página de
hallazgos.

Ese número dice *cuántos problemas hay*. Congelado en 1 cuando hay 0 enseña a
desconfiar del indicador; congelado en 0 cuando hay 1 es peor.

Las páginas de trabajo siguen SIN redibujarse en el tick, y eso se queda: cada
una sostiene resultados que alguien recuperó a mano, y un refresco de seis
segundos los tiraría mientras se leen.
"""
from pathlib import Path

FUENTE = (Path(__file__).resolve().parent.parent / "app" / "web" / "app.js").read_text(encoding="utf-8")


def _tick() -> str:
    """El cuerpo del intervalo de seis segundos."""
    i = FUENTE.index("setInterval(async () => {")
    return FUENTE[i:i + 2400]


def test_el_contador_se_recalcula_desde_cualquier_vista():
    assert "else if (SECTIONS[view].kind !== \"findings\") await drawFindings(" in _tick(), (
        "si solo se recalcula dentro de su pagina, quien trabaja en el chat se "
        "queda con el numero del arranque para siempre"
    )


def test_el_motor_y_el_estado_se_siguen_preguntando():
    """Lo que ya estaba bien no se rompe."""
    tick = _tick()
    assert "await drawState()" in tick
    assert "await drawEngine()" in tick


def test_las_paginas_de_trabajo_no_se_redibujan_en_el_tick():
    """Un refresco de seis segundos tiraria resultados que alguien esta leyendo."""
    tick = _tick()
    assert '["findings", "ledger", "usage", "board"].includes(SECTIONS[view].kind)' in tick, (
        "volvio a redibujarse todo en cada tick, o se dejo de redibujar lo que si debe"
    )
    for trabajo in ("chat", "candidates", "sar"):
        assert f'"{trabajo}", "findings"' not in tick


def test_el_contador_cuenta_lo_que_necesita_atencion():
    """Un veredicto limpio es buena noticia, y la buena noticia no va en un badge."""
    i = FUENTE.index("const flagged = rows.filter")
    trozo = FUENTE[i:i + 700]
    assert 'r.verdict !== "clean"' in trozo
    assert "em.textContent = flagged.length ? String(flagged.length)" in trozo, (
        "el badge volvio a enseñar el total: un numero en un badge se lee como "
        "un numero de problemas"
    )
