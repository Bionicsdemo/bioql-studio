"""Una tarjeta abierta trae TODO lo que la corrida devolvió, y cada bloque sale por algún sitio.

Lo que estos guardias fijan, y por qué cada uno existe:

1. **Ningún tipo de bloque se queda sin dibujar.** `cards.py` y sus hermanos emiten los bloques; `app.js`
   los dibuja en un encadenado de `b.type === "..."`. Son dos ficheros que nadie obliga a estar de acuerdo:
   añadir un tipo en Python y olvidarlo en JavaScript no rompe nada —el bloque simplemente NO SE VE—, que
   es exactamente el defecto que esta aplicación existe para no tener.

2. **Ningún tipo dibujado se queda sin sección.** El panel reparte los bloques en pestañas. Un tipo que no
   esté en ninguna lista tiene que caer en `Overview`; si ese respaldo desapareciera, un bloque nuevo se
   dibujaría en ninguna pestaña y tampoco se vería.

3. **La vista abierta no recorta.** Los tres topes de la tarjeta del chat —ocho hechos, ocho filas y 600
   caracteres— tienen que estar atados a `full`. El cuarto, un `slice(0, 60)` sobre las filas, no ocultaba:
   CORTABA, así que de una tabla de 200 filas que BioQL había entregado entera, 140 no estaban en ninguna
   parte de la ventana.

4. **Un panel cerrado suelta su visor 3D.** Un contexto WebGL vivo no se recoge solo y el navegador tira el
   más viejo pasados unos dieciséis: sin esto, el quinto panel con visor se queda en negro sin decir por qué.

Los cuatro se prueban por inyección (el último test): una copia del texto con el defecto metido a mano tiene
que hacerlos fallar. Un guardia que nunca falla es el mismo defecto que previene.
"""
from __future__ import annotations

import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parent.parent
APP_JS = (RAIZ / "app/web/app.js").read_text(encoding="utf-8")

# Los que no son bloques de tarjeta: `cards.py` también construye diccionarios con `type` para otras cosas.
NO_SON_BLOQUES = {"group"}


def tipos_que_emite_python() -> set[str]:
    """Todo `"type": "x"` escrito en los módulos que construyen tarjetas."""
    out: set[str] = set()
    for f in sorted((RAIZ / "studio").glob("cards*.py")):
        out |= set(re.findall(r'"type":\s*"([a-z_0-9]+)"', f.read_text(encoding="utf-8")))
    return out - NO_SON_BLOQUES


def tipos_que_dibuja(js: str) -> set[str]:
    out = set(re.findall(r'b\.type === "([a-z_0-9]+)"', js))
    # `text` no se dibuja por su tipo sino por tener texto: es la última rama del encadenado, la que recoge
    # lo que no encajó en ninguna otra. Cuenta como dibujado mientras esa rama exista.
    if re.search(r"\} else if \(b\.text\) \{", js):
        out.add("text")
    return out


def tipos_con_seccion(js: str) -> set[str]:
    """Los que alguna sección del panel nombra. `types: [...]` dentro de DESK_SECTS."""
    out: set[str] = set()
    for lista in re.findall(r'types:\s*\[([^\]]*)\]', js):
        out |= set(re.findall(r'"([a-z_0-9]+)"', lista))
    return out


def hay_respaldo_de_seccion(js: str) -> bool:
    """`sectOf` devuelve "overview" cuando ningún tipo encaja."""
    m = re.search(r'function sectOf\(b\)\s*\{(.+?)\n\}', js, re.S)
    return bool(m) and '"overview"' in m.group(1) and "s ?" in m.group(1)


def recortes_sin_atar(js: str) -> list[str]:
    """Topes que NO dependen de `full`, y el corte duro que no ocultaba sino que tiraba filas."""
    malos = []
    if not re.search(r"const FSHOW = full \? Infinity : FACTS_SHOWN;", js):
        malos.append("los hechos no estan atados a `full`")
    if not re.search(r"const RSHOW = full \? Infinity : ROWS_SHOWN;", js):
        malos.append("las filas no estan atadas a `full`")
    if not re.search(r"const cut = !full && t\.length > 600;", js):
        malos.append("el texto se recorta tambien en el panel")
    if re.search(r"\.rows \|\| \[\]\)\.slice\(0, 60\)", js):
        malos.append("quedan filas CORTADAS en la fila 60, no ocultas")
    if not re.search(r"i >= \(full \? Infinity : ROWS_SHOWN\)", js):
        malos.append("la tabla del panel sigue ocultando filas")
    return malos


def dibuja_solo_lo_comparable(js: str) -> list[str]:
    """Dos números comparten eje sólo si comparten unidad declarada, o si TODOS caen entre 0 y 1.

    El primer intento agrupaba por rama y ya está: en el docking de 1M17 eso puso `elapsed_s` 84,35 al lado de
    `overall_score` 0,53 en el mismo eje, y la barra larga decía "esto duró mucho", no "esto vale más". Es la
    trampa que CLAUDE.md ya tiene escrita (el brazo clásico flojo): un eje común sólo significa algo entre
    cantidades comparables.
    """
    m = re.search(r"function barsForRows\(rows, title\)\s*\{(.+?)\n\}", js, re.S)
    if not m:
        return ["`barsForRows` ya no existe: los hechos vuelven a ser una reja de texto sin un solo dibujo"]
    cuerpo = m.group(1)
    malos = []
    if "r.value >= 0 && r.value <= 1" not in cuerpo:
        malos.append("ya no se MIDE que el grupo caiga entre 0 y 1: se esta suponiendo la escala")
    if "if (!unidad && !cero_uno) return;" not in cuerpo:
        malos.append("un grupo sin unidad declarada y fuera de 0..1 vuelve a compartir eje")
    if '"\\u0000" + (r.unit || "")' not in cuerpo:
        malos.append("ya no se parte por unidad: kcal/mol y una fraccion compartirian eje")
    return malos


def raw_declara_su_corte(js: str) -> list[str]:
    """`brain.py` corta cada respuesta en 200 000 caracteres. Por encima, `Raw` NO es la respuesta entera."""
    m = re.search(r"function rawPane\(pane, raw\)\s*\{(.+?)\n\}", js, re.S)
    if not m:
        return ["`rawPane` ya no existe"]
    cuerpo = m.group(1)
    malos = []
    if "raw.length >= 200000" not in cuerpo:
        malos.append("`Raw` no mira si el relevo del chat corto la respuesta")
    if "CUT by the chat relay" not in cuerpo:
        malos.append("una respuesta cortada se sigue leyendo como la entera")
    return malos


def suelta_el_visor(js: str) -> list[str]:
    malos = []
    if "_dispose" not in js:
        malos.append("nadie apunta como se suelta un visor")
    if js.count("box._dispose = () =>") < 2:
        malos.append(f"solo {js.count('box._dispose = () =>')} de los dos visores (Mol*, 3Dmol) dice como se suelta")
    m = re.search(r"function deskFree\(node\)\s*\{(.+?)\n\}", js, re.S)
    if not m or "_dispose" not in m.group(1):
        malos.append("cerrar un panel no suelta el visor que tenia dentro")
    return malos


# ------------------------------------------------------------------ los guardias
def test_todo_tipo_de_bloque_que_python_emite_lo_dibuja_la_ventana():
    faltan = sorted(tipos_que_emite_python() - tipos_que_dibuja(APP_JS))
    assert not faltan, ("tipos de bloque que `studio/cards*.py` emite y `app.js` no dibuja "
                        f"(no se verian en ninguna parte): {faltan}")


def test_todo_tipo_dibujado_cae_en_alguna_seccion_del_panel():
    sin = sorted(tipos_que_dibuja(APP_JS) - tipos_con_seccion(APP_JS))
    assert hay_respaldo_de_seccion(APP_JS), ("`sectOf` ya no manda a `overview` lo que no encaja: un bloque "
                                             f"nuevo no se dibujaria en ninguna pestana. Sin seccion propia: {sin}")


def test_la_vista_abierta_no_recorta_nada():
    assert not recortes_sin_atar(APP_JS), recortes_sin_atar(APP_JS)


def test_solo_se_dibuja_junto_lo_que_es_comparable():
    assert not dibuja_solo_lo_comparable(APP_JS), dibuja_solo_lo_comparable(APP_JS)


def test_raw_no_llama_entera_a_una_respuesta_cortada():
    assert not raw_declara_su_corte(APP_JS), raw_declara_su_corte(APP_JS)


def test_cerrar_un_panel_suelta_su_visor_3d():
    assert not suelta_el_visor(APP_JS), suelta_el_visor(APP_JS)


def test_los_guardias_fallan_cuando_el_defecto_vuelve():
    """Inyección: con el defecto dentro, cada guardia tiene que verlo."""
    # 1. un tipo que Python emite y la ventana deja de dibujar
    alguno = sorted(tipos_que_emite_python() & tipos_que_dibuja(APP_JS))[0]
    roto = APP_JS.replace(f'b.type === "{alguno}"', 'b.type === "jamas"')
    assert alguno in sorted(tipos_que_emite_python() - tipos_que_dibuja(roto))

    # 2. el respaldo de sección quitado
    sin_respaldo = APP_JS.replace('return s ? s.id : "overview";', 'return s.id;')
    assert not hay_respaldo_de_seccion(sin_respaldo)

    # 3. cada uno de los cuatro recortes, de vuelta
    assert "los hechos no estan atados a `full`" in recortes_sin_atar(
        APP_JS.replace("const FSHOW = full ? Infinity : FACTS_SHOWN;", "const FSHOW = FACTS_SHOWN;"))
    assert "el texto se recorta tambien en el panel" in recortes_sin_atar(
        APP_JS.replace("const cut = !full && t.length > 600;", "const cut = t.length > 600;"))
    assert "quedan filas CORTADAS en la fila 60, no ocultas" in recortes_sin_atar(
        APP_JS.replace("rows.forEach((row, i) => {", "(b.rows || []).slice(0, 60).forEach((row, i) => {"))

    # 4. el visor que no se suelta
    assert suelta_el_visor(APP_JS.replace("box._dispose = () =>", "const noop = () =>"))

    # 5. el eje comun de vuelta sobre lo que no es comparable
    assert dibuja_solo_lo_comparable(APP_JS.replace("if (!unidad && !cero_uno) return;", ""))

    # 6. `Raw` llamando entera a una respuesta cortada
    assert raw_declara_su_corte(APP_JS.replace("raw.length >= 200000", "false"))
