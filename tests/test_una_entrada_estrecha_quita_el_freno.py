"""Una puerta que rechaza el interruptor del gasto.

El 2026-11-24, con el prompt del tri-agonista en la mano, las tres llamadas a `peptide_discovery` se negaron:

    'peptide_discovery' does not take ['mmgbsa', 'optimize_for']
    (it takes ['constraints', 'indication', 'n_candidates', 'pdb_id', 'peptide_length', 'target', 'target_fasta'])

Los dos nombres rechazados EXISTEN en el handler (`script_executor_server._run_peptide_discovery`):

    optimize_for = data.get("optimize_for", "binding")
    _bfe_flag    = data.get("compute_binding_free_energy", data.get("mmgbsa", None))

El registro de BioQL declara 7 parametros y el handler lee 18. La entrada traia `schema_known`, asi que
`Adapter.check` rechazaba los once que faltan — y uno de ellos era `mmgbsa`, **el freno de gasto**. El efecto
practico: el unico modo de llamar a una ruta cara era sin poder apagar lo que cuesta.

Medido sobre el allowlist real: 25 de las 120 entradas con esquema declarado leen nombres que no declaran.

Tres cambios, y el tercero es el que importa para el dinero:

1. `Adapter.check` acepta lo que esta en `params_seen` — los nombres que el handler LEE, sacados de su codigo.
   No pasan a `required` (una lectura is not a declaracion), solo a lo permitido.
2. `allowlist.load()` ya no deja que el barrido RECORTE una entrada escrita a mano: los opcionales se suman y
   los obligatorios los pone el de mano. El fichero exigia `indication`, que el handler resuelve con "".
3. `peptide_discovery` se escribe a mano con los 18, y su `why` dice la verdad incomoda: **`mmgbsa: false` no
   hace la llamada gratis**. El plegado del candidato rank-1 (`_chai_task`, ESMFold2 con respaldo Chai-1,
   ~99 s de GPU) corre bajo `if rank == 1:` y no mira esa bandera.
"""
from __future__ import annotations

import pytest

from studio import allowlist as al
from studio.adapter import Adapter, Refused


@pytest.fixture
def ad(studio_home):
    return Adapter(entries=al.load(), log=False)


# ------------------------------------------------------------------ el caso que paso
def test_el_freno_de_gasto_se_puede_pasar(ad):
    """EL test. `mmgbsa` es lo que decide si esa llamada pliega por candidato o no."""
    ad.check("peptide_discovery", {"target": "GLP1R", "mmgbsa": False})


def test_la_llamada_entera_del_prompt_pasa(ad):
    ad.check("peptide_discovery", {"target": "GLP1R", "indication": "type 2 diabetes and obesity",
                                   "n_candidates": 8, "peptide_length": 39,
                                   "optimize_for": "binding", "mmgbsa": False})


def test_el_otro_nombre_de_la_misma_ruta_tambien(ad):
    ad.check("quantum_peptide_discovery", {"target": "GCGR", "mmgbsa": False, "run_quantum": False})


# ------------------------------------------------------------------ y sigue siendo una puerta
def test_un_nombre_inventado_se_sigue_rechazando(ad):
    with pytest.raises(Refused) as e:
        ad.check("peptide_discovery", {"target": "GLP1R", "invented number_por_el_modelo": 1})
    assert "does not take ['invented number_por_el_modelo']" in str(e.value)


def test_lo_obligatorio_se_sigue_exigiendo(ad):
    with pytest.raises(Refused) as e:
        ad.check("peptide_discovery", {"indication": "obesity"})
    assert "needs ['target']" in str(e.value)


def test_los_nombres_reservados_se_siguen_rechazando(ad):
    """La ruta y la aprobacion son del allowlist, nunca del que llama."""
    with pytest.raises(Refused):
        ad.check("peptide_discovery", {"target": "X", "endpoint": "/api/security/dashboard"})


# ------------------------------------------------------------------ la regla general
def test_lo_que_el_handler_lee_se_acepta():
    """`params_seen` son nombres sacados del codigo de BioQL: rechazarlos es rechazar su propia ruta."""
    e = al._norm("x", {"method": "POST", "path": "/api/x", "schema_known": True,
                       "required": ["a"], "optional": [], "params_seen": ["b"]})
    a = Adapter(entries={"x": e}, log=False)
    a.check("x", {"a": 1, "b": 2})
    with pytest.raises(Refused):
        a.check("x", {"a": 1, "c": 3})


def test_params_seen_no_vuelve_obligatorio_nada():
    """Leer un nombre en el codigo no es declararlo necesario. Marcarlo romperia llamadas que hoy funcionan."""
    e = al._norm("x", {"method": "POST", "path": "/api/x", "schema_known": True,
                       "required": ["a"], "params_seen": ["b", "c"]})
    Adapter(entries={"x": e}, log=False).check("x", {"a": 1})


# ------------------------------------------------------------------ el barrido no recorta lo escrito a mano
def test_el_fichero_no_recorta_una_entrada_de_mano(tmp_path):
    f = tmp_path / "allowlist.json"
    f.write_text('{"peptide_discovery": {"method": "POST", "path": "/api/quantum/peptide_discovery",'
                 ' "required": ["target", "indication"], "optional": ["n_candidates"], "kind": "compute"}}')
    e = al.load(f)["peptide_discovery"]
    assert "mmgbsa" in e["optional"], "el barrido borro el freno de gasto"
    assert "n_candidates" in e["optional"], "el barrido perdio lo suyo"
    assert e["required"] == ["target"], "el fichero exigia `indication`, que el handler resuelve con ''"


def test_la_entrada_dice_que_mmgbsa_false_NO_es_gratis():
    """La frase existe porque es lo que decide si alguien pulsa. El plegado de rank-1 no mira esa bandera."""
    why = al.load()["peptide_discovery"]["why"]
    assert "ALWAYS folds" in why and "not free" in why


def test_ninguna_entrada_escrita_a_mano_rechaza_lo_que_su_handler_lee():
    """La invariante, no un contador: si alguien escribe una entrada a mano y se deja fuera un nombre que el
    propio BioQL lee, esto lo dice. Vale en cualquier maquina, con o sin el fichero del dueno."""
    malas = []
    for name, raw in al.DEFAULTS.items():
        e = al._norm(name, raw)
        fuera = set(e["params_seen"]) - set(e["required"]) - set(e["optional"]) - set(al.PARAM.findall(e["path"]))
        if e["schema_known"] and fuera:
            malas.append(f"{name}: {sorted(fuera)}")
    assert not malas, "entradas de mano mas estrechas que su handler:\n  " + "\n  ".join(malas)
