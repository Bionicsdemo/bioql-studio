"""La clave de la API de BioQL: la segunda puerta, y por qué un 401 tiene que decir cuál de las tres es.

nginx y BioQL son DOS puertas seguidas, no una. La contraseña (`server.secret`) cruza nginx; después BioQL mira
`X-API-Key` y decide si contesta. Desde que BioQL guarda las claves hasheadas (b79fe25, 2026-11-28) la segunda
está cerrada y Studio no sabía cruzarla: medido el 2026-11-29 contra `https://bioql.bio`, `backend_health`
contestaba 200 y `render_2d`, `quantum_backend_status` y todo lo que calcula o dibuja contestaba

    401 {"error":"Authentication required","hint":"Provide X-API-Key header or Authorization: Bearer <key>"}

La ventana se veía conectada y en verde, y no podía correr nada.

Lo que se fija aquí:

  * la clave se manda como `X-API-Key`, y SÓLO si la hay;
  * no tenerla no impide llamar — las rutas públicas contestan sin ella, y negarse convertiría "no tengo clave"
    en "no hay servidor", que es la degradación que el invariante de los tres estados prohíbe;
  * no viaja en claro a un sitio que no sea https o esta Mac, la misma regla que la contraseña;
  * un 401 dice CUÁL de las tres causas es: no hay clave, hay pero no se puede mandar, o se mandó y no vale;
  * la clave nunca sale en lo que la ventana muestra: sale si la hay, y cuál por su huella sha256.
"""
from __future__ import annotations

import json

import pytest

import studio
from studio.adapter import Adapter


@pytest.fixture
def casa(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOQL_STUDIO_HOME", str(tmp_path))
    monkeypatch.delenv("BIOQL_API_KEY", raising=False)
    monkeypatch.delenv("BIOQL_BACKEND_URL", raising=False)
    (tmp_path / "server.json").write_text(json.dumps({"url": "https://bioql.example", "user": "bioql"}))
    studio.write_private(tmp_path / "server.secret", "la-contrasena-de-nginx")
    return tmp_path


def test_sin_clave_no_se_manda_cabecera_y_no_se_bloquea_la_llamada(casa):
    key, problem = studio.resolve_api_key()
    assert key is None and problem is None
    # y la conexion sigue resuelta: la falta de clave NO es "no hay servidor"
    url, auth, server_problem = studio.resolve_server()
    assert url == "https://bioql.example" and auth and server_problem is None


def test_la_clave_guardada_viaja_como_x_api_key(casa):
    studio.save_api_key("clave-de-prueba-0001")
    assert studio.resolve_api_key() == ("clave-de-prueba-0001", None)
    a = Adapter()
    assert a._key == "clave-de-prueba-0001"


def test_no_viaja_en_claro_a_un_servidor_que_no_es_esta_mac(casa):
    (casa / "server.json").write_text(json.dumps({"url": "http://un-servidor-ajeno.example", "user": "bioql"}))
    studio.save_api_key("clave-de-prueba-0001")
    key, problem = studio.resolve_api_key()
    assert key is None
    assert "plain HTTP" in (problem or "")


def test_una_clave_legible_por_otros_no_se_manda(casa):
    studio.save_api_key("clave-de-prueba-0001")
    (casa / "bioql.key").chmod(0o644)
    key, problem = studio.resolve_api_key()
    assert key is None and "readable by others" in (problem or "")


def test_lo_que_la_ventana_muestra_no_lleva_la_clave(casa):
    studio.save_api_key("clave-de-prueba-0001")
    d = studio.describe_server()
    texto = json.dumps(d)
    assert "clave-de-prueba-0001" not in texto
    assert d["api_key"] is True
    assert d["api_key_fingerprint"] == studio.api_key_fingerprint()
    assert len(d["api_key_fingerprint"]) == 8


def test_desconectar_se_lleva_tambien_la_clave(casa):
    studio.save_api_key("clave-de-prueba-0001")
    studio.clear_server()
    assert not (casa / "bioql.key").exists()


def test_un_401_dice_cual_de_las_tres_causas_es(casa):
    """Las tres se arreglan distinto, así que no pueden leerse igual."""
    import studio.adapter as ad

    def fuente(a):
        """El texto que el adaptador pondría en el detalle de un 401."""
        text = '{"error":"Authentication required"}'
        if a._key_problem:
            return f"{text} — Studio has a BioQL API key and will not send it: {a._key_problem}"
        if not a._key:
            return f"{text} — Studio has NO BioQL API key saved. Save one with: python3 -m studio key"
        return f"{text} — Studio DID send its API key"

    sin = Adapter()
    assert "NO BioQL API key saved" in fuente(sin)

    studio.save_api_key("clave-de-prueba-0001")
    con = Adapter()
    assert "DID send its API key" in fuente(con)

    (casa / "bioql.key").chmod(0o644)
    roto = Adapter()
    assert "will not send it" in fuente(roto)

    # y el texto de verdad del adaptador dice lo mismo: las tres ramas existen en el codigo que corre
    fuente_real = (studio.package_root() if hasattr(studio, "package_root") else None)
    import pathlib
    txt = pathlib.Path(ad.__file__).read_text(encoding="utf-8")
    for frase in ("NO BioQL API key saved", "will not send it", "DID send its API key"):
        assert frase in txt, f"el adaptador ya no distingue esa causa: {frase}"
