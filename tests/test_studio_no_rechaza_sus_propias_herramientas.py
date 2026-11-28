"""Studio rechazaba sus propias ocho herramientas, y el mensaje mandaba a mirar el sitio equivocado.

Medido el 2026-11-25 en el registro real de la app (`runs.jsonl`, 21 338 lineas). Nueve rechazos:

    x2  'mcp__bioql__studio_record'   is not in Studio's allowlist
    x2  'studio_record'               is not in Studio's allowlist
    x2  'mcp__bioql__studio_sections' is not in Studio's allowlist
    x3  'studio_contribute'           is not in Studio's allowlist

Dos causas distintas con el mismo sintoma:

1. **El prefijo del cliente.** `Adapter._resolve` solo lo quita cuando lo que queda ES una entrada del
   allowlist de BioQL. Las herramientas propias de Studio no lo son —no son rutas de BioQL—, asi que
   `mcp__bioql__studio_record` llegaba con el prefijo puesto, no entraba en `claude_tools.NAMES` y caia a
   `Adapter.call`, que la buscaba donde nunca estuvo.
2. **`run_many` no las enrutaba.** `_called` si lo hacia; `_one` iba directo a `ad.call`. Asi que dentro de un
   lote las ocho fallaban siempre, y leer el registro solo funcionaba FUERA del lote, que es justo cuando no
   hace falta.

Y el mensaje es parte del defecto: "no esta en el allowlist" manda a revisar el allowlist, donde esta bien.
Es el mismo coste que ya se pago el 2026-11-20 con un rechazo mal dirigido.
"""
import pytest

from studio import claude_tools
from studio.adapter import Adapter
from studio.fanout import run_many


LAS_PROPIAS = sorted(claude_tools.NAMES)


def test_son_nueve_y_estan_declaradas():
    assert len(LAS_PROPIAS) == 9  # +studio_propuestas (2026-11-28)
    assert claude_tools.NAMES == {t["name"] for t in claude_tools.TOOLS}


@pytest.mark.parametrize("n", LAS_PROPIAS)
def test_el_prefijo_del_cliente_se_quita_siempre(n):
    """Aunque el nombre desnudo NO sea una entrada de BioQL."""
    assert Adapter.sin_prefijo(f"mcp__bioql__{n}") == n
    assert Adapter.sin_prefijo(n) == n


def test_un_prefijo_con_otro_nombre_de_servidor_tambien():
    """El prefijo lo inventa quien registra el servidor: puede ser cualquier cosa."""
    assert Adapter.sin_prefijo("mcp__bioql-studio__studio_record") == "studio_record"
    assert Adapter.sin_prefijo("mcp__lo.que.sea__run_many") == "run_many"


def test_un_nombre_sin_prefijo_no_se_toca():
    for n in ("backend_health", "peptide_discovery", "api_quantum_qsvm", ""):
        assert Adapter.sin_prefijo(n) == n


def test_no_se_confunde_con_un_nombre_que_empieza_por_mcp():
    assert Adapter.sin_prefijo("mcp_server_health") == "mcp_server_health"


@pytest.mark.parametrize("como", ["studio_record", "mcp__bioql__studio_record"])
def test_dentro_de_un_lote_el_registro_se_puede_leer(studio_home, como):
    """El fallo exacto: `run_many` con una herramienta propia de Studio."""
    ad = Adapter(base="http://127.0.0.1:1", entries={})   # no se llama a BioQL: la resuelve Studio
    out = run_many(ad, [{"name": como, "args": {"limit": 1}}])
    r = out["runs"][0]
    assert r["state"] == "RESOLVED", r.get("detail")
    assert "allowlist" not in str(r.get("detail", "")).lower()


def test_el_lote_mezcla_las_propias_con_las_de_bioql(studio_home):
    """Una propia que resuelve y una de BioQL que no se puede alcanzar: dos estados, no un lote fallido."""
    ad = Adapter(base="http://127.0.0.1:1",
                 entries={"backend_health": {"path": "/api/bioql/health", "method": "GET",
                                             "enabled": True, "params": {}}})
    out = run_many(ad, [{"name": "studio_usage", "args": {}},
                        {"name": "backend_health", "args": {}}])
    estados = [r["state"] for r in out["runs"]]
    assert estados[0] == "RESOLVED"
    assert estados[1] != "RESOLVED"          # 127.0.0.1:1 no contesta, y eso es su estado, no el del lote


def test_el_rechazo_no_renombra_lo_que_se_pidio(studio_home):
    """Si de verdad no existe, el mensaje tiene que nombrar lo que escribio quien llamo."""
    ad = Adapter(base="http://127.0.0.1:1", entries={})
    out = run_many(ad, [{"name": "mcp__bioql__no_existe_esta", "args": {}}])
    r = out["runs"][0]
    assert r["state"] == "REFUSED"
    assert "no_existe_esta" in str(r.get("detail", ""))
