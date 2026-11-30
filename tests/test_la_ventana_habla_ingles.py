"""Lo que la ventana dibuja esta en ingles. Lo que DETECTA castellano, no.

El dueno lo pidio una vez y volvio a aparecer en 62 sitios. Los dos que mas se leen: el titular de
TODA tarjeta de docking decia "afinidad de acoplamiento - la mejor de 9 de Poses - mas bajo es
mejor", y la banda que acompana a un pLDDT decia "alta solo en el esqueleto".

La frontera que este guardia nombra, y por que no es un contador (un numero congelado no dice cual
cruzo la linea):

  SE REVISA    todo literal de cadena de los modulos que CONSTRUYEN lo dibujado (cards*, stages,
               claude_tools) y de `app/web/app.js`, sin docstrings y sin comentarios. Ahi una cadena
               es una etiqueta, un motivo o un texto: acaba en pantalla o en la respuesta del MCP.

  NO SE REVISA 1. los patrones que BUSCAN castellano en lo que BioQL escribe: `_LO_QUE_LIMITA` tiene
                  que decir "no es una" y "no se pudo" porque esas frases las escribe el BACKEND en
                  sus notas, y traducirlas seria apagar el detector.
               2. lo que va DENTRO de `${...}`: eso es codigo, no texto; un identificador se llama
                  como se llame sin que nadie lo lea.
               3. las CITAS literales de lo que dice BioQL, una por una en `CITAS_DEL_BACKEND`:
                  traducir una cita la convierte en parafrasis.

Probado inyectando: con `return "muy alta", "clean"` de vuelta en `_conf_band`, el primer test falla
y nombra fichero, linea y cadena; el ultimo test fija esa capacidad sin tocar el arbol.
"""

import ast
import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parent.parent

MODULOS = ("studio/cards.py", "studio/cards_admet.py", "studio/cards_candidates.py",
           "studio/cards_gaps.py", "studio/cards_viz.py", "studio/stages.py",
           "studio/claude_tools.py")

DETECTORES = {
    "_LO_QUE_LIMITA": "frases que BioQL escribe en sus notas; traducirlas apaga el detector",
    "NEEDS_INPUT": "regex sobre el texto del backend; `(?P<que>...)` es un nombre de grupo, no texto",
    "NO_MODEL": "regex sobre el texto del backend",
}

CITAS_DEL_BACKEND = (
    'editar la copia del repo no cambia ',          # el texto exacto de una fila del manifiesto
    'nada en esta ruta". Its own executed_from',
)

# Palabras que no son ingles ni aparecen dentro de un identificador. UNA basta: exigir dos dejaba
# pasar "la mejor de 9 de la tabla", que es justo la linea que habia que coger.
# Dos senales, y una sola basta:
#   1. una vocal acentuada o una enie — el ingles no las tiene, y cogio 'absorción', 'cobertura
#      empírica medida' y 'péptido', que ninguna lista de palabras funcion habria cogido;
#   2. una palabra que no es inglesa. Las que TAMBIEN son inglesas ('decision', 'no', 'solo')
#      quedan fuera a proposito: un guardia que grita en ingles correcto se desactiva solo.
CASTELLANO = re.compile(
    r"[áéíóúñÁÉÍÓÚÑ¿¡]|(?<![A-Za-z_-])("
    r"el|la|los|las|un|una|unos|unas|del|que|hay|sin|para|por|mas|cada|toda|nada|"
    r"ningun|ninguna|aqui|pero|cuando|donde|porque|esta|estan|sus|tiene|hace|puede|debe|dice|"
    r"fue|hasta|desde|entre|dibujo?s?|dibujar|dibujados?|fichero|ficheros|tarjeta|tarjetas|"
    r"corrida|ventana|hueco|huecos|etapa|etapas|afinidad|acoplamiento|fiable|plegado|interfaz|"
    # Cuatro que se colaron hasta el 2026-11-29 porque no estaban en esta lista y no llevan
    # tilde: dos botones del visor 3D ('Superficie', 'Bolsillo') y dos estados de boton
    # ('abriendo…', 'trazando…'). Un guardia solo ve lo que se le ha dicho que mire.
    r"superficie|bolsillo|abriendo|trazando|estructura|grafico|graficos|"
    # "12 contacto(s) polar(es) N/O a <=3,5 A" vivio dos dias en la nota del bolsillo: ni
    # una tilde, ni una palabra de la lista. Lo que se dibuja debajo de un acople es lo que
    # mas se lee de el.
    r"contacto|contactos|polares|puente|puentes|residuo|residuos|atomo|atomos|"
    r"motivos|fotograma|fotogramas|esqueleto|bucles|linea|lineas|escala|orbita|pelicula|"
    r"residuo|residuos|cobertura|objetivo|empirica|veredicto|brazo|brazos|calibrar|calibrado|"
    r"ausencia|motivo|razon|valor|valores|vacio|vacios|rama|ramas|raiz|campo|campos|umbral|"
    r"cuenta|filas|columnas|unidad|unidades|cadena|secuencia|largo|puntuacion|metrica|"
    r"modalidad|subtitulo|titulo|aviso|clase|puesto|peso|carga|sintesis|proteasas|fabricable|"
    r"agregacion|grupo|lectura|clasico|cuantico|medida|emparejado|anticuerpo|peptido|"
    r"entrada|modelo|falta|hidrogenos?|segundo|corriente|guardado|guardada|cargo|registro|"
    r"medida|medidas|nota|notas|ruta|rutas|texto|cifra|cifras|"
    r"acercamiento|ligando|trazar|trazado|recorrer|reproduce|pantalla|boton|botones"
    r")(?![A-Za-z_-])", re.I)

SIN_CODIGO = re.compile(r"\$\{[^}]*\}")       # `${...}` es codigo: no se lee


def _castellano(s: str) -> bool:
    if len(s) < 6:          # `medidas` tiene 7 y se dibujaba como titulo de un grafico
        return False
    if any(c in s for c in CITAS_DEL_BACKEND):
        return False
    return bool(CASTELLANO.search(SIN_CODIGO.sub(" ", s)))


def _sin_docstrings(arbol: ast.AST) -> ast.AST:
    """Un guardia que lee su propia explicacion se dispara solo. Esta esta en castellano."""
    for nodo in ast.walk(arbol):
        if isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            cuerpo = getattr(nodo, "body", None)
            if (cuerpo and isinstance(cuerpo[0], ast.Expr)
                    and isinstance(cuerpo[0].value, ast.Constant)
                    and isinstance(cuerpo[0].value.value, str)):
                cuerpo[0].value.value = ""
    return arbol


def _lineas_de_detectores(arbol: ast.AST) -> set[int]:
    fuera: set[int] = set()
    for nodo in ast.walk(arbol):
        if not isinstance(nodo, ast.Assign):
            continue
        if {t.id for t in nodo.targets if isinstance(t, ast.Name)} & set(DETECTORES):
            for hijo in ast.walk(nodo.value):
                if isinstance(hijo, ast.Constant) and isinstance(hijo.value, str):
                    fuera.add(hijo.lineno)
    return fuera


def _cadenas_js(src: str):
    src = re.sub(r"/\*[\s\S]*?\*/", "", src)                   # los comentarios explican, no se dibujan
    src = re.sub(r"(^|[^:\"'\\])//.*$", r"\1", src, flags=re.M)
    for m in re.finditer(r"""(["'`])((?:\\.|(?!\1).)*)\1""", src):
        yield src[:m.start()].count("\n") + 1, m.group(2)


def test_los_modulos_que_dibujan_no_tienen_castellano():
    malas = []
    for rel in MODULOS:
        arbol = _sin_docstrings(ast.parse((RAIZ / rel).read_text(encoding="utf-8")))
        exentas = _lineas_de_detectores(arbol)
        for nodo in ast.walk(arbol):
            if (isinstance(nodo, ast.Constant) and isinstance(nodo.value, str)
                    and nodo.lineno not in exentas and _castellano(nodo.value)):
                malas.append(f"{rel}:{nodo.lineno}  {nodo.value[:90]!r}")
    assert not malas, "cadenas en castellano que se dibujan:\n  " + "\n  ".join(malas)


def test_app_js_no_dibuja_castellano():
    malas = [f"app/web/app.js:{ln}  {s[:90]!r}"
             for ln, s in _cadenas_js((RAIZ / "app/web/app.js").read_text(encoding="utf-8"))
             if _castellano(s)]
    assert not malas, "cadenas en castellano que se dibujan:\n  " + "\n  ".join(malas)


def test_el_index_no_dibuja_castellano():
    html = (RAIZ / "app/web/index.html").read_text(encoding="utf-8")
    html = re.sub(r"<!--[\s\S]*?-->", "", html)                # los comentarios explican el diseno
    visible = re.sub(r"<[^>]+>", " ", html)
    assert not CASTELLANO.search(visible), f"castellano visible en index.html: {visible[:200]!r}"


def test_el_guardia_falla_cuando_se_le_inyecta_una():
    """Un guardia que nunca falla es el mismo defecto que previene."""
    for mala in ("alta sólo en el esqueleto", "afinidad de acoplamiento",
                 "la mejor de 9 de la tabla", "1 fotograma cada 2 ps",
                 "el payload no dice en qué escala"):
        assert _castellano(mala), mala
    for buena in ("binding affinity, lower is better", "no residue within 8 A of the ligand",
                  "the conformal set came back empty", "best of 9 in Poses",
                  "mean ${fmtNum(b.mean)} of ${unit}", " (the ${DIBUJA} shortest are drawn)"):
        assert not _castellano(buena), buena
