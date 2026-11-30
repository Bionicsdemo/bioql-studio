"""BioQL Studio: a layer around BioQL that never changes BioQL.

Studio reaches BioQL only through the HTTP entries BioQL already serves (127.0.0.1:5035), through a closed allowlist
the owner approves. It never imports a BioQL module, never writes inside BioQL's folders, and never starts or stops
BioQL's own services.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

# ---------------------------------------------------------------------------------------------------------------
# Esta capa NO escribe bytecode dentro del paquete de la app. El 2026-11-21 la app dejó de abrirse por esto.
#
# El servidor MCP corre con `cwd` y `PYTHONPATH` dentro del paquete instalado
# (`/Applications/BioQL Studio.app/Contents/Resources/bioql-studio`, así está en la configuración de Claude
# Desktop y de Claude Code). Python, al importar, escribe `studio/__pycache__/*.pyc` AL LADO del fuente — es
# decir, dentro del paquete firmado. Y una firma de macOS sella la lista de ficheros: un fichero AÑADIDO la
# invalida igual que uno modificado. `codesign --verify --strict` lo dijo exactamente así:
#
#     /Applications/BioQL Studio.app: a sealed resource is missing or invalid
#     file added: .../Resources/bioql-studio/studio/__pycache__/mcp_server.cpython-314.pyc
#
# Trece ficheros .pyc, ninguno escrito por la app: los escribió el servidor MCP al arrancar. Borrarlos devolvió
# el sello a «valid on disk» sin volver a firmar nada, y la app abrió.
#
# Tres cierres independientes, porque el que depende de que alguien configure algo se cae solo:
#   1. este, que apaga la escritura en cuanto el paquete está dentro de un `.app`;
#   2. `PYTHONDONTWRITEBYTECODE` en la configuración MCP, que cubre el `__init__` de este mismo fichero (su .pyc
#      se escribe ANTES de que esta línea corra, así que esto solo no basta);
#   3. la app barre el bytecode que encuentre en sus Recursos al arrancar (Service.swift), que repara el sello
#      para el arranque siguiente aunque los otros dos fallen.
if ".app/Contents/" in str(Path(__file__).resolve()):
    sys.dont_write_bytecode = True
    # Y se limpia el que ya está escrito, incluido el de ESTE fichero: su `.pyc` se guarda al compilarlo, antes
    # de que la línea de arriba corra, así que apagar la bandera llega tarde para él. Borrarlo es lo que
    # devolvió el sello a «valid on disk» cuando pasó de verdad. Python recompila del fuente si falta, y si el
    # árbol está de sólo lectura (así lo deja `install.sh`) aquí no había nada que borrar.
    try:
        import shutil
        shutil.rmtree(Path(__file__).resolve().parent / "__pycache__", ignore_errors=True)
    except Exception:                    # noqa: BLE001 — un fallo limpiando no puede impedir que la app arranque
        pass

# The version has ONE source, `app/__init__.py`, which `build.sh` and `dmg.sh` also read with sed and which the
# update channel compares against what GitHub publishes. `studio` used to keep a second copy, and the two had
# already drifted — `studio` said 0.1.0 while the app was 0.1.2. That is harmless until something compares
# versions, and now something does: a build that reported the wrong number to `release.latest` would see an
# update forever and install it forever.
#
# Read lazily and by TEXT, not by importing `app`: `studio` is the layer below it and must keep working without it.
def _version() -> str:
    import re
    try:
        src = (Path(__file__).resolve().parent.parent / "app" / "__init__.py").read_text()
    except OSError:
        return "0.0.0-unknown"
    m = re.search(r'^VERSION = "([^"]+)"', src, re.M)
    return m.group(1) if m else "0.0.0-unknown"


VERSION = _version()
NAME = "bioql-studio"           # its own identity: never "agtr-desktop" (that name is Agtr Desktop's, on 7790)


def home() -> Path:
    """Studio's own data folder. Outside ~/Documents (iCloud) and outside BioQL and Agtr."""
    raw = os.environ.get("BIOQL_STUDIO_HOME")
    p = Path(raw).expanduser() if raw else Path.home() / "Library" / "Application Support" / "BioQL Studio"
    p.mkdir(parents=True, exist_ok=True, mode=0o700)
    return p


LOCAL_BIOQL = "http://127.0.0.1:5035"
SERVER_FILE = "server.json"      # the address and the user name; never the password
SECRET_FILE = "server.secret"    # the password, 0600, read here and nowhere else
# La clave de la API de BioQL. NO es la contrasena de nginx: son dos puertas distintas y seguidas. nginx deja
# pasar la peticion, y DESPUES BioQL mira `X-API-Key` y decide si contesta. Desde que las claves se guardan
# hasheadas (BioQL b79fe25, 2026-11-28) la segunda puerta esta cerrada, asi que Studio cruzaba la primera y
# chocaba con la segunda: `backend_health` contestaba 200 y TODO lo que calcula o dibuja contestaba
#   401 {"error":"Authentication required","hint":"Provide X-API-Key header or Authorization: Bearer <key>"}
# La ventana se veia conectada y en verde, y no podia correr nada. Medido el 2026-11-29 contra bioql.bio.
APIKEY_FILE = "bioql.key"        # la clave de BioQL, 0600, leida aqui y en ningun otro sitio


def bioql_url() -> str:
    return resolve_server()[0]


def connection_signature() -> tuple:
    """Lo que decide a QUE servidor se llama, en una forma comparable y barata (dos `stat`).

    Existe para que un proceso largo pueda notar que la conexion cambio sin volver a leer el secreto en cada
    llamada. No lleva el secreto dentro: solo su tamano y su fecha.
    """
    out: list = []
    for name in (SERVER_FILE, SECRET_FILE, APIKEY_FILE):
        try:
            st = (home() / name).stat()
            out.append((name, st.st_mtime_ns, st.st_size))
        except OSError:
            out.append((name, None, None))
    out.append(("BIOQL_BACKEND_URL", os.environ.get("BIOQL_BACKEND_URL") or ""))
    return tuple(out)


def _loopback(host: str | None) -> bool:
    return host in ("127.0.0.1", "localhost", "::1")


def resolve_server() -> tuple[str, str | None, str | None]:
    """(url, Authorization header or None, why the call may not be sent or None).

    A reason means UNRESOLVABLE. It never means a call without the credential, a call to another host, or a quiet
    fallback to this Mac: the third state does not degrade into the second. BIOQL_BACKEND_URL is the owner's own
    override and carries no credentials. Otherwise the server is the one the person saved in the Server Health page.
    """
    env = os.environ.get("BIOQL_BACKEND_URL")
    if env:
        return env.rstrip("/"), None, None
    cfg_path = home() / SERVER_FILE
    if not cfg_path.exists():
        return LOCAL_BIOQL, None, None
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return LOCAL_BIOQL, None, "server.json cannot be read; connect Studio to the server again"
    if not isinstance(cfg, dict):
        return LOCAL_BIOQL, None, "server.json has no server address"
    url = str(cfg.get("url") or "").rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return LOCAL_BIOQL, None, "server.json has no valid server address"
    user = str(cfg.get("user") or "")
    if not user:
        if _loopback(parts.hostname):
            return url, None, None      # this Mac, or a tunnel to it: no access control to answer
        return url, None, "no user is saved for this server"
    try:
        secret = (home() / SECRET_FILE).read_text(encoding="utf-8") if (home() / SECRET_FILE).exists() else ""
    except OSError:
        return url, None, "server.secret cannot be read"
    if not secret:
        return url, None, "no password is saved for this server"
    if parts.scheme != "https" and not _loopback(parts.hostname):
        return url, None, "the password would travel over plain HTTP to a server other than this Mac"
    token = base64.b64encode(f"{user}:{secret}".encode("utf-8")).decode("ascii")
    return url, f"Basic {token}", None


def resolve_api_key() -> tuple[str | None, str | None]:
    """(la clave de BioQL o None, por que no se puede mandar o None).

    No tenerla NO impide la llamada: las rutas publicas de BioQL (`backend_health`) contestan sin ella, y
    negarse a llamar convertiria "no tengo clave" en "no hay servidor". Lo que si hace es que un 401 pueda
    DECIR por que, en vez de dejar a quien mira adivinando entre una clave que falta, una caducada y un
    backend caido, que son tres estados distintos.

    Viaja con la misma regla que la contrasena: nunca en claro a un sitio que no sea https o esta Mac.
    """
    env = os.environ.get("BIOQL_API_KEY")
    if env and env.strip():
        return env.strip(), None
    p = home() / APIKEY_FILE
    if not p.exists():
        return None, None
    try:
        key = p.read_text(encoding="utf-8").strip()
    except OSError:
        return None, f"{APIKEY_FILE} cannot be read"
    if not key:
        return None, f"{APIKEY_FILE} is empty"
    mode = os.stat(p).st_mode & 0o777
    if mode & 0o077:
        return None, f"{p} is readable by others (mode {mode:o}). Run: chmod 600 {p}"
    parts = urlsplit(resolve_server()[0])
    if parts.scheme != "https" and not _loopback(parts.hostname):
        return None, "the API key would travel over plain HTTP to a server other than this Mac"
    return key, None


def api_key_fingerprint() -> str:
    """Ocho caracteres de su sha256: dice CUAL clave hay guardada sin ensenar ninguna parte de ella."""
    key, _ = resolve_api_key()
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:8] if key else ""


def save_api_key(key: str) -> None:
    """Guarda la clave, 0600 desde el primer byte. Una cadena vacia la BORRA, que es como se quita."""
    key = (key or "").strip()
    p = home() / APIKEY_FILE
    if not key:
        p.unlink(missing_ok=True)
        return
    write_private(p, key)


def describe_server() -> dict:
    """What the window may show about the connection. The password is never in it."""
    url, auth, problem = resolve_server()
    user = ""
    try:
        user = str(json.loads((home() / SERVER_FILE).read_text(encoding="utf-8")).get("user") or "")
    except (OSError, ValueError, AttributeError):
        pass
    key, key_problem = resolve_api_key()
    # La clave NUNCA sale de aqui. Sale SI la hay, y cual es por su huella, que no se puede deshacer.
    return {"url": url, "user": user, "secured": auth is not None, "problem": problem, "local": url == LOCAL_BIOQL,
            "api_key": bool(key), "api_key_fingerprint": api_key_fingerprint(), "api_key_problem": key_problem}


def save_server(url: str, user: str, password: str | None) -> None:
    """Saves the connection. An empty password keeps the one saved, unless the address changes host: then the
    password is needed again, because it must not travel to a host the person did not type it for."""
    url = url.strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("the address must start with https://")
    if parts.scheme != "https" and not _loopback(parts.hostname):
        raise ValueError("use https:// for a server that is not this Mac")
    if not user.strip():
        raise ValueError("enter the user name")
    old = describe_server()
    old_host = urlsplit(old["url"]).hostname if old.get("url") else None
    if password:
        write_private(home() / SECRET_FILE, password)
    elif old_host != parts.hostname or not (home() / SECRET_FILE).exists():
        raise ValueError("enter the password")
    write_private(home() / SERVER_FILE, json.dumps({"url": url, "user": user.strip()}))


def clear_server() -> None:
    """Back to this Mac's own BioQL. Removes both files."""
    for name in (SERVER_FILE, SECRET_FILE, APIKEY_FILE):
        try:
            (home() / name).unlink()
        except FileNotFoundError:
            pass


def write_private(path: Path, text: str) -> None:
    """Atomic write, 0600 from the first byte (never written open and chmod'ed after)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
