"""Una explicacion se lee como frases; un PDB como datos. Lo decide el contenido, no la longitud.

El 2026-11-25 el dueño dijo "todo debe ser en cards" despues de que las etiquetas ya se leyesen. Lo
que seguia pareciendo un volcado era el texto DENTRO de las tarjetas: `cardNode` mandaba a
`<pre class="sdf">` —monoespaciada, pensada para SDF y PDB— todo lo que tuviese mas de tres lineas.
Las notas honestas de BioQL son prosa y son largas:

    Geneformer is an INDEPENDENT single-cell foundation-model prediction (a SECOND OPINION).
    It does NOT validate the quantum result; it is a different model trained on different data...

Eso son frases, y en monoespaciada sin ancho de lectura se leen como un log. El numero de lineas no
distingue prosa de datos; el contenido si.

Y habia un segundo fallo encadenado: la regex que saca el titulillo de una linea `etiqueta: valor`
usaba la clase `[a-z0-9_. ]`, que NO incluye el `·` con el que se componen las etiquetas desde ese
mismo dia. Ninguna etiqueta nueva encajaba, asi que la linea entera salia como un parrafo sin su
titulo — el arreglo de las etiquetas quedaba a medias en pantalla.

Este test EJECUTA `looksLikeData` con node en vez de buscar su nombre en el fichero: un guardia que
solo comprueba que una funcion existe no comprueba que funcione.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
JS = (RAIZ / "app" / "web" / "app.js").read_text()
NODE = shutil.which("node")


def _fuente_de(nombre: str) -> str:
    """El cuerpo de una funcion de primer nivel del fichero.

    Se corta en la primera linea que es exactamente `}` sin sangrar. Contar llaves no vale: estas
    funciones llevan regex con llaves dentro (`/^[[{]/`, `{40,}`) y el conteo se desequilibra.
    """
    lineas = JS.split("\n")
    i = next(n for n, l in enumerate(lineas) if l.startswith(f"function {nombre}("))
    j = next(n for n in range(i + 1, len(lineas)) if lineas[n] == "}")
    return "\n".join(lineas[i:j + 1])


# (texto, es_dato) — los casos reales de una tarjeta de BioQL.
CASOS = [
    ("Geneformer is an INDEPENDENT single-cell foundation-model prediction (a SECOND OPINION).\n"
     "It does NOT validate the quantum result; it is a different model trained on different\n"
     "data, and when the two agree that agreement is evidence, not proof.\n"
     "When they disagree the result is flagged for review.", False),
    ("fewer reads is a shorter search, not the same answer faster: the QUBO is sampled, and\n"
     "halving the reads halves the search.", False),
    ("una sola frase corta", False),
    ('{"energy": -8.5, "unit": "kcal/mol"}', True),
    ("HEADER    PROTEIN\nATOM      1  N   MET A   1      27.340  24.430   2.614\n"
     "ATOM      2  CA  MET A   1      26.266  25.413   2.842\nEND", True),
    ("\n     RDKit          3D\n\n 17 16  0  0  0  0  0  0  0  0999 V2000\n"
     "    1.0000    0.0000    0.0000 C   0  0\nM  END\n$$$$", True),
    ("0.735\n0.386\n0.078\n0.522", True),
    ("col_a\tcol_b\tcol_c\n1\t2\t3\n4\t5\t6", True),
]


@pytest.mark.skipif(NODE is None, reason="node no esta instalado en esta maquina")
def test_EL_detector_separa_prosa_de_datos():
    """Ejecutado, no grepeado. Un guardia que solo mira si la funcion existe no prueba nada."""
    prog = _fuente_de("looksLikeData") + "\nconst casos = " + json.dumps([c[0] for c in CASOS]) + ";\n" \
           "console.log(JSON.stringify(casos.map(looksLikeData)));"
    salida = subprocess.run([NODE, "-e", prog], capture_output=True, text=True, timeout=30)
    assert salida.returncode == 0, salida.stderr
    got = json.loads(salida.stdout.strip())
    fallos = [(CASOS[i][0][:60], CASOS[i][1], got[i]) for i in range(len(CASOS)) if got[i] != CASOS[i][1]]
    assert not fallos, fallos


@pytest.mark.skipif(NODE is None, reason="node no esta instalado en esta maquina")
def test_la_regex_del_titulillo_admite_el_separador_nuevo():
    """Sin esto, el arreglo de las etiquetas se queda a medias: se componen bien y no se reconocen."""
    m = re.search(r'const m = t\.match\((/\^.*?/i)\);', JS)
    assert m, "no se encuentra la regex del titulillo"
    patron = m.group(1)
    assert "\\u00b7" in patron or "·" in patron, f"la regex no admite el separador: {patron}"
    prog = f"const re = {patron};\n" \
           'console.log(JSON.stringify(["Pharmacology \\u00b7 AI reasoning: porque si",' \
           '"ADMET \\u00b7 logP: 2.1","sin etiqueta ninguna"].map(s => !!s.match(re))));'
    salida = subprocess.run([NODE, "-e", prog], capture_output=True, text=True, timeout=30)
    assert salida.returncode == 0, salida.stderr
    assert json.loads(salida.stdout.strip()) == [True, True, False]


@pytest.mark.skipif(NODE is None, reason="node no esta instalado en esta maquina")
def test_factKey_parte_por_el_separador_nuevo_y_por_el_viejo():
    """Una tarjeta guardada antes del cambio debe seguir dibujandose igual."""
    prog = _fuente_de("factKey") + "\nconsole.log(JSON.stringify([" \
           'factKey("Domain scores \\u00b7 activity"), factKey("domain_scores.activity"), factKey("solo")]));'
    salida = subprocess.run([NODE, "-e", prog], capture_output=True, text=True, timeout=30)
    assert salida.returncode == 0, salida.stderr
    nuevo, viejo, solo = json.loads(salida.stdout.strip())
    assert nuevo["key"] == "activity" and nuevo["branch"] == "Domain scores"
    assert viejo["key"] == "activity" and viejo["branch"] == "domain scores"
    assert solo["key"] == "solo" and solo["branch"] == ""


def test_el_texto_largo_ya_no_va_a_monoespaciada_por_ser_largo():
    """El guardia de la causa: la condicion era el numero de lineas."""
    assert 't.split("\\n").length <= 3 && / /.test(t)' not in JS, \
        "volvio la condicion por numero de lineas"
    assert "if (!looksLikeData(t)) {" in JS
