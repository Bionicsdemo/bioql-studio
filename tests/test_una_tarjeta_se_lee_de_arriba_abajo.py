"""El orden en que se lee una tarjeta, medido sobre un docking real.

El 2026-11-25 el dueño dijo que un investigador de big pharma rechazaria esto porque no se entiende. Medido
sobre su resultado real de erlotinib sobre 1M17, la tarjeta salia asi:

    4 x <absent>  ->  3 x <status>  ->  <molecule2d>  ->  <facts: box, centro, exhaustiveness>
    ->  <text: volcado de PDBQT donde vivia "VINA RESULT: -9.158">  ->  <table poses>  ->  2 tablas GRN
    ->  7 x <text>  ->  15 x <absent>  ->  3 notas al pie          (36 bloques)

El numero que contesta la pregunta estaba en el septimo bloque, dentro de un volcado, detras de cuatro
ausencias y de los parametros de configuracion. No faltaban datos: faltaba jerarquia, y encontrar la
respuesta no es trabajo del que lee.

Seis cosas cambiaron, y cada test de aqui fija una:
 1. el titular primero, con unidad, direccion y procedencia
 2. el titulo es un nombre y no una cadena SMILES
 3. la pose es una estructura 3D, no prosa monoespaciada cortada
 4. las advertencias se leen CON el resultado, no quince bloques despues
 5. la misma advertencia repetida en tres ramas se dice una vez, nombrando las tres
 6. el veredicto de la raiz dice de que es
"""
import json
import pathlib

import pytest

from studio.cards import cards_of

DATOS = pathlib.Path(__file__).parent / "datos_docking_1m17.json"


@pytest.fixture(scope="module")
def tarjeta():
    d = json.loads(DATOS.read_text())
    return cards_of(d.get("result", d), tool="docking_classical", meta={})


def tipos(t):
    return [b["type"] for b in t["blocks"]]


# ─────────────────── 1. el titular
def test_lo_primero_es_el_numero_que_contesta(tarjeta):
    b = tarjeta["blocks"][0]
    assert b["type"] == "headline"
    assert b["value"] == pytest.approx(-9.158)
    assert b["unit"] == "kcal/mol"


def test_el_titular_dice_su_direccion_y_de_donde_sale(tarjeta):
    """Un numero grande sin unidad ni direccion no se puede leer; sin procedencia no se puede creer."""
    b = tarjeta["blocks"][0]
    assert "lower" in b["direction"]
    assert b["path"] == "poses[0].vina_score_kcal"
    assert "9" in str(b["context"]), b["context"]      # la mejor de 9 poses


def test_el_titular_sale_de_un_dato_de_la_tarjeta_no_de_un_calculo(tarjeta):
    """El valor tiene que estar en la tabla: un titular que no se puede comprobar es peor que ninguno."""
    poses = [b for b in tarjeta["blocks"] if b["type"] == "table" and b.get("path") == "poses"]
    assert poses, "sin la tabla de poses el titular no es verificable"
    col = poses[0]["columns"].index("vina_score_kcal")
    assert min(f[col] for f in poses[0]["rows"]) == pytest.approx(tarjeta["blocks"][0]["value"])


# ─────────────────── 2. el titulo
def test_el_titulo_es_un_nombre_no_un_smiles(tarjeta):
    """Era "Docking · COCCOc1cc2ncnc(Nc3cccc(C#C)c3)c2cc1OCCOC". Nadie lee eso."""
    assert tarjeta["title"] == "Docking · 1M17"
    assert "COCCO" not in tarjeta["title"]


# ─────────────────── 3. la pose
def test_la_pose_es_una_estructura_y_no_un_volcado(tarjeta):
    est = [b for b in tarjeta["blocks"] if b["type"] == "molecule3d"]
    assert est, "la pose seguia saliendo como texto"
    assert [p["format"] for p in est[0]["parts"]] == ["pdbqt"]
    assert est[0]["parts"][0]["role"] == "pose"


def test_el_pdbqt_ya_no_sale_como_prosa(tarjeta):
    for b in tarjeta["blocks"]:
        if b["type"] == "text":
            assert "HETATM" not in str(b.get("text") or ""), b.get("text", "")[:80]


# ─────────────────── 4 y 5. las advertencias
def test_las_advertencias_van_antes_de_la_prosa_normal(tarjeta):
    t = tipos(tarjeta)
    textos = [i for i, b in enumerate(tarjeta["blocks"]) if b["type"] == "text"]
    avisos = [i for i in textos if "NOT validated" in str(tarjeta["blocks"][i].get("text") or "")]
    otros = [i for i in textos if i not in avisos]
    assert avisos, "se perdio la advertencia"
    assert min(avisos) < min(otros), "una limitacion que se lee despues del resultado ya no limita nada"


def test_la_misma_advertencia_en_tres_ramas_se_dice_una_vez(tarjeta):
    avisos = [b for b in tarjeta["blocks"]
              if b["type"] == "text" and "in-silico scaffolding" in str(b.get("text") or "")]
    assert len(avisos) == 1, f"{len(avisos)} copias de la misma frase"
    # y las tres ramas siguen nombradas: juntar no es perder
    for rama in ("Cell simulation", "Pharmacology", "Toxicology"):
        assert rama in avisos[0]["text"], rama


# ─────────────────── 6. el veredicto
def test_el_veredicto_de_la_raiz_dice_de_que_es(tarjeta):
    """Decia "completed · result", que no informa de nada."""
    raiz = [b for b in tarjeta["blocks"] if b["type"] == "status" and b.get("word") == "completed"]
    assert raiz and raiz[0]["where"] == "the run"


# ─────────────────── y el conjunto
def test_las_ausencias_no_son_un_muro(tarjeta):
    aus = [b for b in tarjeta["blocks"] if b["type"] == "absent"]
    assert len(aus) == 1, f"{len(aus)} bloques de ausencia"
    assert len(aus[0]["items"]) == 19, "las 19 siguen contadas"
    assert all(i.get("what") for i in aus[0]["items"])


def test_no_se_esconde_un_tercio_de_los_datos(tarjeta):
    """Habia un "86 of 206 facts are not shown" al pie. Para un revisor eso es descalificador."""
    # La cabecera de informe NO cuenta: sus filas son un resumen de datos que ya
    # estan abajo, no datos nuevos. Contarlas haria subir el total sin que se
    # ensene ni un campo mas, y lo que este guardia vigila es que no se esconda
    # nada, no cuantas veces se repite.
    filas = sum(len(b.get("rows", [])) for b in tarjeta["blocks"]
                if b["type"] == "facts" and b.get("path") != "__informe__")
    assert filas == 206, filas
    for b in tarjeta["blocks"]:
        assert "not shown" not in str(b.get("text") or ""), b.get("text")


def test_la_tarjeta_cabe_en_una_pantalla_de_lectura(tarjeta):
    assert len(tarjeta["blocks"]) <= 22, f"{len(tarjeta['blocks'])} bloques (eran 36)"


def test_no_se_perdio_ningun_tipo_de_contenido(tarjeta):
    """Reordenar y juntar no puede tirar una clase de bloque."""
    t = set(tipos(tarjeta))
    for necesario in ("headline", "facts", "table", "molecule3d", "status", "text", "absent"):
        assert necesario in t, necesario
