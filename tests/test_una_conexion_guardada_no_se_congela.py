"""El servidor al que se llama se lee cuando se usa, no una vez al arrancar.

Medido el 2026-11-25 en la maquina del dueno. El servidor MCP llevaba 3 dias y 16 horas en pie (arrancado el
2026-11-21 a las 17:24) y construye UN `Adapter` en `main()` que usa durante toda la vida del proceso. La
conexion a `https://bioql.bio` se guardo despues, el 2026-11-23 a las 21:50. Resultado: la VENTANA de Studio
llamaba al servidor y las HERRAMIENTAS llamaban a este Mac, y los dos tenian codigo distinto —`digest`
58c25ef7843b9afd contra deee865377de9ca3—. La misma pregunta, dos motores, ninguna senal de que fueran dos.

No es un detalle de arranque: es la forma de la trampa de la ruta sombra, pero entre maquinas.
"""
import json

import pytest

from studio import connection_signature, resolve_server
from studio.adapter import Adapter

OTRO = "https://ejemplo.invalid"


def _guardar(home, url, user="bioql", secreto="x"):
    home.mkdir(parents=True, exist_ok=True)
    (home / "server.json").write_text(json.dumps({"url": url, "user": user}), encoding="utf-8")
    (home / "server.secret").write_text(secreto, encoding="utf-8")


def test_sin_conexion_guardada_se_llama_a_este_mac(studio_home):
    assert Adapter(entries={}).base == "http://127.0.0.1:5035"


def test_guardar_una_conexion_cambia_el_destino_sin_reconstruir(studio_home):
    """El fallo exacto: el Adapter ya existia cuando se guardo el servidor."""
    a = Adapter(entries={})
    assert a.base == "http://127.0.0.1:5035"
    _guardar(studio_home, OTRO)
    assert a.base == OTRO, "el mismo Adapter debe ver la conexion nueva"


def test_cambiar_de_servidor_cambia_tambien_la_credencial(studio_home):
    _guardar(studio_home, OTRO, secreto="uno")
    a = Adapter(entries={})
    primera = a._auth
    assert primera is not None
    _guardar(studio_home, OTRO, secreto="dos")
    assert a.base == OTRO
    assert a._auth != primera, "la contrasena nueva tiene que viajar, no la vieja"


def test_borrar_la_conexion_no_deja_hablando_con_el_servidor_viejo(studio_home):
    _guardar(studio_home, OTRO)
    a = Adapter(entries={})
    assert a.base == OTRO
    (studio_home / "server.json").unlink()
    (studio_home / "server.secret").unlink()
    assert a.base == "http://127.0.0.1:5035"
    assert a._auth is None, "sin fichero no hay credencial que mandar"


def test_una_direccion_dada_a_mano_no_la_pisa_el_fichero(studio_home):
    """`Adapter(base=...)` es del llamador —las pruebas y el override del dueno— y no se relee."""
    a = Adapter(base="http://127.0.0.1:9999", entries={})
    _guardar(studio_home, OTRO)
    assert a.base == "http://127.0.0.1:9999"


def test_no_se_vuelve_a_resolver_cuando_nada_cambio(studio_home, monkeypatch):
    """La propiedad se lee en cada URL que se arma: no puede costar una lectura del secreto cada vez."""
    _guardar(studio_home, OTRO)
    a = Adapter(entries={})
    veces = {"n": 0}
    import studio.adapter as mod
    real = mod.resolve_server

    def contando():
        veces["n"] += 1
        return real()

    monkeypatch.setattr(mod, "resolve_server", contando)
    for _ in range(20):
        _ = a.base
    assert veces["n"] == 0, "sin cambios en disco no se resuelve otra vez"
    _guardar(studio_home, "https://otra.invalid")
    _ = a.base
    assert veces["n"] == 1


def test_la_firma_distingue_los_dos_ficheros(studio_home):
    sin = connection_signature()
    _guardar(studio_home, OTRO, secreto="uno")
    con = connection_signature()
    assert sin != con
    _guardar(studio_home, OTRO, secreto="uno-mas-largo")
    assert connection_signature() != con, "cambiar solo el secreto tambien cuenta"


def test_el_problema_tambien_se_refresca(studio_home):
    """Guardar un servidor remoto SIN contrasena es UNRESOLVABLE, y debe notarse en el Adapter que ya existia."""
    a = Adapter(entries={})
    assert a._problem is None
    studio_home.mkdir(parents=True, exist_ok=True)
    (studio_home / "server.json").write_text(json.dumps({"url": OTRO, "user": "bioql"}), encoding="utf-8")
    _ = a.base
    assert a._problem and "password" in a._problem
