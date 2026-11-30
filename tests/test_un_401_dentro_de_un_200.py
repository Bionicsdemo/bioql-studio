"""Un fallo HTTP metido dentro de un 200 viajaba como RESOLVED.

`pipeline_job_result` contesta **200** con el error dentro:

    {"body": "{\\"error\\":\\"Authentication required\\",\\"hint\\":\\"Provide
      Authorization: Bearer <jwt>\\"}", "http_error": 401}

El resultado de un trabajo vive detrás de un **JWT Bearer**: una TERCERA puerta,
distinta de la de nginx y de `X-API-Key`. Medido el 2026-11-30 pidiendo el
resultado de un ADMET que había terminado bien en 6,8 s.

La comprobación de errores del adaptador miraba `error`, no `http_error`, así
que ese 401 llegaba a la ventana como `state: RESOLVED` y se dibujaba **como si
fuese el resultado**. No poder preguntar por un resultado no es un resultado:
es UNRESOLVABLE, y el tercer estado nunca degrada al segundo (CLAUDE.md).
"""
import json
import re
from pathlib import Path

import pytest

FUENTE = (Path(__file__).resolve().parent.parent / "studio" / "adapter.py").read_text(encoding="utf-8")


def _decidir(out: dict):
    """La decisión del adaptador sobre un cuerpo ya parseado, replicada tal cual.

    Se copia del fuente en vez de montar un servidor porque lo que se vigila es
    la REGLA, y el test falla si la regla desaparece del fichero (abajo).
    """
    if out.get("error") and out.get("ok") is not True and out.get("success") is not True:
        return "UNRESOLVABLE"
    dentro = out.get("http_error")
    if isinstance(dentro, int) and dentro >= 400:
        return "UNRESOLVABLE"
    return "RESOLVED"


CASOS = [
    ({"body": '{"error":"Authentication required","hint":"Provide Authorization: Bearer <jwt>"}',
      "http_error": 401}, "UNRESOLVABLE", "el 401 del JWT"),
    ({"http_error": 500, "body": "boom"}, "UNRESOLVABLE", "un 500 envuelto"),
    ({"http_error": 404}, "UNRESOLVABLE", "un 404 envuelto"),
    ({"http_error": 200, "value": 1}, "RESOLVED", "un 200 declarado no es un fallo"),
    ({"http_error": None, "value": 1}, "RESOLVED", "sin http_error"),
    ({"value": 1}, "RESOLVED", "un resultado normal"),
    ({"error": "nope"}, "UNRESOLVABLE", "el error de siempre sigue funcionando"),
    ({"error": "aviso", "success": True}, "RESOLVED", "un error con success no tumba la respuesta"),
]


@pytest.mark.parametrize("cuerpo,espera,porque", CASOS)
def test_la_regla(cuerpo, espera, porque):
    assert _decidir(cuerpo) == espera, porque


def test_la_regla_vive_en_el_adaptador():
    """Si el guardia replica una regla, la regla tiene que seguir en el fichero."""
    assert 'out.get("http_error")' in FUENTE, (
        "desaparecio la comprobacion del fallo envuelto; un 401 vuelve a viajar como RESOLVED"
    )
    assert "dentro >= 400" in FUENTE
    assert "unresolvable(" in FUENTE.split('out.get("http_error")')[1][:800], (
        "el fallo envuelto tiene que salir como UNRESOLVABLE, no como otra cosa"
    )


def test_el_401_del_jwt_se_nombra():
    """Las tres puertas se parecen en pantalla y no se arreglan igual."""
    trozo = FUENTE.split('out.get("http_error")')[1][:900]
    assert "JWT" in trozo or "Bearer" in trozo, (
        "sin nombrar la puerta, el mensaje no distingue este 401 del de la API key"
    )


def test_el_cuerpo_del_error_llega_al_mensaje():
    trozo = FUENTE.split('out.get("http_error")')[1][:900]
    assert re.search(r'out\.get\("body"\)', trozo), "el cuerpo del error se perdia"


def test_inyectar_el_defecto_hace_fallar_al_guardia():
    """Quitando la regla del fichero, el guardia de arriba tiene que caerse."""
    roto = FUENTE.replace('            dentro = out.get("http_error")', '            dentro = None', 1)
    assert roto != FUENTE, "ancla perdida"
    guardado = globals()["FUENTE"]
    globals()["FUENTE"] = roto
    try:
        with pytest.raises(AssertionError):
            test_la_regla_vive_en_el_adaptador()
    finally:
        globals()["FUENTE"] = guardado
