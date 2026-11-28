"""Una seccion se titula por lo que el resultado DICE, no por tener un campo con el nombre adecuado.

Medido el 2026-11-24 en un resultado real de validacion de celula: el motor era
`quantum_cell (Molevera) + Bionics` y la seccion salia titulada **DiffDock**. La condicion era `engine` a
secas, y `engine` lo lleva medio BioQL. Dos veces mas en este mismo fichero esta escrito el mismo defecto con
otra clave (`pipeline` en QDiffVision, `success` en Quantum cell), asi que no es un despiste: es la forma.

Y no era solo el titulo. `cards_of` saca del "resto" la clave raiz de toda ruta que encendio una seccion, asi
que la tarjeta equivocada se LLEVABA `engine`: el motor de verdad no quedaba escrito en ninguna parte.

El contrato de verdad lo dice el registro del frontend (`cardRegistry.ts:462`): "matches root.engine ===
'diffdock-l-nim' OR root.docking.engine === same, OR a deepFind('diffdock')". Es una igualdad sobre el VALOR.
"""
from studio.cards import cards_of, sections


def _ids(payload):
    return [i for i, _, _, _ in sections(payload)]


def _titulos(payload):
    return [t for _, t, _, _ in sections(payload)]


CELULA = {"engine": "quantum_cell (Molevera) + Bionics",
          "quantum_cell": {"cell_type": "HEK293", "viability": 0.91},
          "validation": {"status": "passed"},
          "provenance": {"is_real_hardware": None, "ibm_job_ids": []}}


def test_una_celula_cuantica_no_se_titula_diffdock():
    assert "diffdock" not in _ids(CELULA)
    assert "DiffDock" not in _titulos(CELULA)


def test_el_motor_de_verdad_sigue_estando_en_el_resultado():
    """Lo que la tarjeta equivocada se llevaba: el campo que nombra el motor."""
    out = cards_of(CELULA)
    texto = repr(out)
    assert "quantum_cell (Molevera) + Bionics" in texto, "el motor tiene que leerse en alguna tarjeta"


def test_el_motor_que_si_es_diffdock_enciende_la_tarjeta():
    """El valor que el frontend compara de verdad."""
    assert "diffdock" in _ids({"engine": "diffdock-l-nim", "docking": {"poses": 9}})
    assert "diffdock" in _ids({"docking": {"engine": "diffdock-l-nim", "poses": 9}})


def test_una_clave_diffdock_propia_tambien_la_enciende():
    assert "diffdock" in _ids({"diffdock": {"poses": 9, "confidence": 0.8}})


def test_un_motor_cualquiera_no_la_enciende():
    for motor in ("vina", "autodock-gpu", "quantum_cell", "boltz2", ""):
        assert "diffdock" not in _ids({"engine": motor, "docking": {"poses": 1}}), motor


def test_el_predicado_no_mira_dentro_de_un_diccionario():
    """`str(dict)` contiene el texto por accidente, y una coincidencia por accidente es el defecto que esto cierra."""
    assert "diffdock" not in _ids({"engine": {"name": "diffdock-l-nim"}})


def test_la_ruta_que_se_ensena_es_la_limpia():
    """El subtitulo de la tarjeta es la ruta de donde salio: `engine`, no `engine~diffdock`."""
    rutas = [p for i, _, p, _ in sections({"engine": "diffdock-l-nim"}) if i == "diffdock"]
    assert rutas == ["engine"], rutas


def test_una_condicion_sin_predicado_sigue_siendo_de_sola_presencia():
    """La semantica de BioQL no cambia donde no hay `~`."""
    assert "admet" in _ids({"admet": {"logp": 1.2}})
    assert "docking" in _ids({"docking": {"poses": 3}})
