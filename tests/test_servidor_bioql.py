"""Studio talks to one BioQL server, and the password it needs never travels where it should not.

Three states, as in the rest of Studio: a server that answers, a server that says no (401), and a server that cannot
be asked (unreadable config, plain HTTP to another host, a redirect). The last two are UNRESOLVABLE, never a call
without the credential, never a call to another host, never a quiet fallback to this Mac.
"""
from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from studio import adapter as adapter_mod
from studio import clear_server, describe_server, resolve_server, save_server


@pytest.fixture(autouse=True)
def _sin_entorno(monkeypatch):
    monkeypatch.delenv("BIOQL_BACKEND_URL", raising=False)


def _basic(user: str, secret: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{secret}".encode()).decode()


def test_sin_configuracion_sigue_yendo_a_este_mac(studio_home):
    assert resolve_server() == ("http://127.0.0.1:5035", None, None)
    assert describe_server()["local"] is True


def test_guardado_con_https_manda_la_credencial_al_servidor(studio_home):
    save_server("https://bioql.example", "heinz", "s3cret-de-prueba")
    url, auth, problem = resolve_server()
    assert (url, problem) == ("https://bioql.example", None)
    assert auth == _basic("heinz", "s3cret-de-prueba")


def test_la_contrasena_no_aparece_en_lo_que_se_muestra(studio_home):
    save_server("https://bioql.example", "heinz", "s3cret-de-prueba")
    shown = json.dumps(describe_server())
    assert "s3cret-de-prueba" not in shown
    assert describe_server()["secured"] is True and describe_server()["user"] == "heinz"


def test_la_contrasena_no_viaja_por_http_a_otro_host(studio_home):
    with pytest.raises(ValueError):
        save_server("http://203.0.113.7", "heinz", "s3cret")
    studio_home.mkdir(parents=True, exist_ok=True)
    (studio_home / "server.json").write_text(json.dumps({"url": "http://203.0.113.7", "user": "heinz"}))
    (studio_home / "server.secret").write_text("s3cret")
    url, auth, problem = resolve_server()
    assert auth is None and problem and "plain HTTP" in problem


def test_config_ilegible_no_cae_a_este_mac_en_silencio(studio_home):
    studio_home.mkdir(parents=True, exist_ok=True)
    (studio_home / "server.json").write_text("{no es json")
    url, auth, problem = resolve_server()
    assert auth is None and problem and "cannot be read" in problem

    class _Opener:
        def open(self, *a, **k):
            raise AssertionError("una llamada sin servidor valido no debe salir de Studio")
    ad = adapter_mod.Adapter(entries={}, opener=_Opener(), log=False)
    res, status = ad._http("GET", ad.base + "/api/x", None, 2, False)
    assert res.state == "UNRESOLVABLE" and status is None


def test_sin_usuario_en_un_servidor_remoto_es_un_problema(studio_home):
    studio_home.mkdir(parents=True, exist_ok=True)
    (studio_home / "server.json").write_text(json.dumps({"url": "https://bioql.example", "user": ""}))
    url, auth, problem = resolve_server()
    assert auth is None and problem == "no user is saved for this server"


def test_cambiar_de_host_exige_escribir_la_contrasena_otra_vez(studio_home):
    save_server("https://uno.example", "heinz", "s3cret")
    with pytest.raises(ValueError):
        save_server("https://dos.example", "heinz", "")


def test_quitar_la_conexion_vuelve_a_este_mac(studio_home):
    save_server("https://bioql.example", "heinz", "s3cret")
    clear_server()
    assert resolve_server() == ("http://127.0.0.1:5035", None, None)
    assert not (studio_home / "server.secret").exists()


class _Servidor(BaseHTTPRequestHandler):
    esperado = ""
    vistos: list[str] = []

    def do_GET(self):  # noqa: N802
        _Servidor.vistos.append(self.path + " auth=" + (self.headers.get("Authorization") or "-"))
        if self.path == "/redirige":
            self.send_response(302)
            self.send_header("Location", "/destino")
            self.end_headers()
            return
        if self.headers.get("Authorization") != _Servidor.esperado:
            self.send_response(401)
            self.end_headers()
            return
        body = json.dumps({"ok": True, "path": self.path}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture()
def servidor():
    _Servidor.vistos = []
    srv = HTTPServer(("127.0.0.1", 0), _Servidor)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_el_servidor_recibe_la_credencial_y_responde(studio_home, servidor):
    srv, base = servidor
    _Servidor.esperado = _basic("heinz", "s3cret")
    save_server(base, "heinz", "s3cret")          # 127.0.0.1 por http: solo este Mac, permitido
    ad = adapter_mod.Adapter(entries={}, log=False)
    res, status = ad._http("GET", ad.base + "/api/x", None, 5, False)
    assert res.state == "RESOLVED" and status == 200
    assert res.value["ok"] is True


def test_una_contrasena_mala_es_unresolvable_y_no_resuelto(studio_home, servidor):
    srv, base = servidor
    _Servidor.esperado = _basic("heinz", "la-buena")
    save_server(base, "heinz", "la-mala")
    ad = adapter_mod.Adapter(entries={}, log=False)
    res, status = ad._http("GET", ad.base + "/api/x", None, 5, False)
    assert res.state == "UNRESOLVABLE" and status == 401


def test_un_redireccionamiento_no_se_sigue_con_la_credencial(studio_home, servidor):
    srv, base = servidor
    _Servidor.esperado = _basic("heinz", "s3cret")
    save_server(base, "heinz", "s3cret")
    ad = adapter_mod.Adapter(entries={}, log=False)
    res, status = ad._http("GET", ad.base + "/redirige", None, 5, False)
    assert res.state == "UNRESOLVABLE" and status == 302
    assert not any(v.startswith("/destino") for v in _Servidor.vistos), "la redireccion se siguio"
