"""Un docking entregado, no un acuse marcado "listo".

El 2026-11-24, recien instalado Vina en el VM, un docking real de erlotinib en 1M17 devolvio 9 poses y
-8,663 kcal/mol. La app entregaba esto:

    estado: RESOLVED
    {"status": "completed", "job_id": "4dc136b4-4de",
     "result": {"body": "{\\"job_id\\":\\"dock-f937807583d7\\",\\"status\\":\\"submitted\\"}", "http_error": 202}}

Nueve poses medidas, y en la ventana un "completado" con cero ciencia. El motivo son DOS registros de
trabajos que no se conocen: `/api/docking/classical` guarda el suyo en `_docking_jobs` y lo publica en
`/api/docking/status/<id>`, mientras el remitente asincrono de BioQL abre su PROPIO trabajo alrededor del
POST y lo cierra en cuanto el POST contesta -- con un 202, que significa "aceptado", no "hecho".

El adaptador seguia el trabajo de fuera, lo veia `completed`, y devolvia lo que llevaba dentro.

Lo que fija este fichero: el acuse se reconoce envuelto y como texto, el trabajo anidado se sigue en la
ruta que la ENTRADA declara (nunca en una URL que la respuesta nombre), y lo que no se puede seguir sale
UNRESOLVABLE con su causa -- jamas ABSENT, que diria que no habia poses.
"""
from __future__ import annotations

import json

import pytest

from studio import adapter as adapter_mod
from studio import allowlist as al

ENTRADA = {
    "docking": al._norm("docking", {
        "method": "POST", "path": "/api/docking/classical", "via": "submit", "kind": "compute",
        "schema_known": True, "required": ["smiles", "pdb_id"],
        "optional": ["center", "which"], "timeout": 60,
        "poll": "/api/docking/status/{job_id}"}),
    "sin_poll": al._norm("sin_poll", {
        "method": "POST", "path": "/api/docking/classical", "via": "submit", "kind": "compute",
        "schema_known": True, "required": [], "optional": ["which"], "timeout": 60}),
}

ARGS = {"smiles": "CCO", "pdb_id": "1M17", "which": "dockwrap"}


def _adaptador(base):
    return adapter_mod.Adapter(base=base, entries=dict(ENTRADA), log=False, poll_every=0.01)


# ------------------------------------------------------------------ reconocer el acuse
@pytest.mark.parametrize("valor,espera", [
    ({"job_id": "dock-1", "status": "submitted"}, "dock-1"),
    ({"job_id": "dock-2", "status": "accepted"}, "dock-2"),
    # envuelto por el remitente, y el acuse como TEXTO: la forma real
    ({"job_id": "fuera", "status": "completed",
      "result": {"body": json.dumps({"job_id": "dock-3", "status": "submitted"}), "http_error": 202}}, "dock-3"),
    # un resultado NO es un acuse, aunque traiga un job_id
    ({"job_id": "dock-4", "status": "completed", "poses": [{"vina_score_kcal": -8.6}]}, None),
    ({"poses": [{"vina_score_kcal": -8.6}]}, None),
    # el trabajo de fuera, terminado, no se confunde con el de dentro
    ({"job_id": "fuera", "status": "completed", "result": {"poses": []}}, None),
    (None, None),
    ("no es json", None),
])
def test_un_acuse_se_reconoce_envuelto_y_como_texto(valor, espera):
    assert adapter_mod.nested_job(valor) == espera


def test_el_de_dentro_gana_al_de_fuera():
    """Si los dos fueran acuses, el que importa es el anidado."""
    v = {"job_id": "fuera", "status": "accepted",
         "result": {"body": json.dumps({"job_id": "dentro", "status": "submitted"})}}
    assert adapter_mod.nested_job(v) == "dentro"


# ------------------------------------------------------------------ el camino completo
def test_el_docking_llega_con_sus_poses(studio_home, fake_bioql):
    """EL test. Lo que se entrega son las poses, no el acuse."""
    res = _adaptador(fake_bioql).call("docking", dict(ARGS))
    assert res.state == "RESOLVED", res.detail
    v = res.value
    assert [p["vina_score_kcal"] for p in v["poses"]] == [-8.663, -8.461]
    assert v["vina_version"].startswith("AutoDock Vina")
    assert "dock-abc123" in res.detail, "no se dice cual trabajo se siguio"


def test_se_espera_a_que_termine(studio_home, fake_bioql, fake_log):
    """El trabajo contesta `running` la primera vez: una sola vuelta habria devuelto un trabajo a medias."""
    _adaptador(fake_bioql).call("docking", dict(ARGS))
    assert fake_log.polls.get("dock", 0) >= 2


def test_el_hueco_cuantico_viaja_con_su_razon(studio_home, fake_bioql):
    """Que el refinamiento no corriera tiene que llegar DICHO, no como un campo que falta."""
    v = _adaptador(fake_bioql).call("docking", dict(ARGS)).value
    assert v["quantum_refinement"]["available"] is False
    assert "IBM" in v["quantum_refinement"]["reason"]
    assert v["ibm_job_ids"] == []


# ------------------------------------------------------------------ lo que no se puede seguir
def test_un_trabajo_que_no_se_encuentra_no_es_ausencia(studio_home, fake_bioql, fake_log):
    """404 en la ruta de estado = no se pudo preguntar. Decir ABSENT seria decir que no hubo poses."""
    fake_log.inner = "dock-perdido"
    res = _adaptador(fake_bioql).call("docking", dict(ARGS))
    assert res.state == "UNRESOLVABLE"
    assert "dock-perdido" in res.detail
    with pytest.raises(Exception):
        _ = res.value


def test_un_trabajo_que_falla_dice_por_que(studio_home, fake_bioql, fake_log):
    fake_log.inner = "dock-fallo"
    res = _adaptador(fake_bioql).call("docking", dict(ARGS))
    assert res.state == "UNRESOLVABLE"
    assert "no poses" in res.detail


def test_un_id_que_no_se_seguiria_se_rechaza(studio_home, fake_bioql, fake_log):
    """La ruta se construye con el id de la respuesta: un id raro no se mete en una URL."""
    fake_log.inner = "../../api/security/dashboard"
    res = _adaptador(fake_bioql).call("docking", dict(ARGS))
    assert res.state == "UNRESOLVABLE"
    assert "not one Studio will follow" in res.detail


def test_sin_poll_declarado_nada_cambia(studio_home, fake_bioql):
    """Esto no toca ninguna otra entrada: sin `poll`, la respuesta sale como salia."""
    res = _adaptador(fake_bioql).call("sin_poll", {"which": "dockwrap"})
    assert res.state == "RESOLVED"
    assert "body" in json.dumps(res.value), "se siguio algo que no se habia declarado"


# ------------------------------------------------------------------ la ruta la declara la entrada
def test_la_ruta_de_seguimiento_sale_del_allowlist_y_no_de_la_respuesta(studio_home, fake_bioql, fake_log):
    """`poll_url` en el cuerpo apunta a `/evil/route` en el doble de BioQL: no se usa."""
    _adaptador(fake_bioql).call("docking", dict(ARGS))
    assert fake_log.polls.get("dock", 0) >= 2, "no se siguio la ruta declarada"


@pytest.mark.parametrize("mala,porque", [
    ("api/docking/status/{job_id}", "bad poll path"),
    ("/api/docking/status/x", "without {job_id}"),
    ("/api/docking/status/{job_id}?x=1", "bad poll path"),
    ("/api/admin/{job_id}", "never callable"),
])
def test_una_ruta_de_seguimiento_mala_se_dice(mala, porque):
    e = al._norm("x", {"method": "POST", "path": "/api/docking/classical", "poll": mala})
    assert any(porque in p for p in al.problems(e)), al.problems(e)


def test_las_entradas_reales_declaran_su_seguimiento():
    """Las dos rutas de docking de BioQL contestan 202 y guardan el trabajo aparte."""
    ents = al.load()
    for n in ("docking_classical", "api_docking_batch"):
        assert ents[n]["poll"] == "/api/docking/status/{job_id}", f"{n} volveria a entregar el acuse"
        assert not al.problems(ents[n])
    assert "api_docking_status" in ents, "la ruta que se sigue tambien tiene que estar permitida"
