"""Dos cosas que se perdian en el ultimo paso.

1. LA CAUSA. `protenix_modal.py` captura el stderr del CLI y adjunta sus
   ultimos 2000 caracteres, con un comentario que dice que se anadio justo para
   no depurar a ciegas. Nunca se imprime, asi que no esta en los logs de Modal.
   Y el registro lo cortaba a 300, justo en
   "batch_inference.py:499] INFO runner." -- la unica copia de la causa, tirada
   una capa por encima de donde se genero. Medido el 2026-12-02 con el fallo
   real de Protenix sobre VVVGADGVGK + HLA-A.

   El tope existe por la CADENA, no por capricho: `ledger._last_hash` lee solo
   los ultimos 64 KB para encontrar el hash previo, asi que una linea enorme la
   rompe para todas las de despues. 2000 caracteres son ~3 KB: caben veinte
   veces en esa ventana.

2. EL PARTE QUE NO CADUCA. `_writing` sirve un parte sin `pid` porque no quiere
   inventar que murio. `snapshot` lleva pid; `unavailable` NO lo llevaba, asi
   que los partes de esa rama vivian para siempre. Medido el 2026-12-02: el
   trabajo 61859c05-cb2 salia "running" en la ventana mas de una hora,
   reescribiendose cada 20 s, mientras el backend lo tenia COMPLETED y no habia
   ni un pipeline activo.

MOLEVERA / BIOQL
"""
from __future__ import annotations

import inspect
import os

from studio import stages


# ── 1. la causa ────────────────────────────────────────────────────────────

def test_el_registro_guarda_2000_caracteres_de_causa_no_300():
    from studio import adapter

    fuente = inspect.getsource(adapter)
    assert '"detail": (detail or "")[:2000]' in fuente
    assert '"detail": (detail or "")[:300]' not in fuente


def test_el_stderr_de_protenix_cabe_entero():
    """2000 es exactamente lo que `protenix_modal` adjunta: ni mas ni menos."""
    cola = "x" * 2000
    assert len(cola[:2000]) == 2000
    # y la linea que importaba, que a 300 se cortaba
    real = ("batch_inference: Using default params for model protenix: cycle=10, "
            "step=200, use_msa=False\n" + "ruido " * 40 +
            "\nRuntimeError: la causa de verdad vive aqui")
    assert len(real) > 300
    assert "la causa de verdad" in real[:2000]
    assert "la causa de verdad" not in real[:300]


def test_el_tope_sigue_cabiendo_en_la_ventana_de_64_KB():
    """Si 2000 no cupiera, el arreglo romperia la cadena que protege."""
    por_linea = 2000 + 1200          # la causa mas el resto de los campos
    assert por_linea * 20 < 64 * 1024


# ── 2. el parte caduca ─────────────────────────────────────────────────────

def test_un_parte_sin_etapas_lleva_pid():
    p = stages.unavailable("no active pipeline")
    assert p["pid"] == os.getpid()
    assert p["stages"] == []
    assert p["stages_unavailable"] == "no active pipeline"


def test_el_parte_de_esta_rama_se_declara_vivo_mientras_su_escritor_vive():
    p = stages.unavailable("no active pipeline")
    assert stages._writing(p) is True


def test_y_deja_de_servirse_cuando_su_escritor_ya_no_esta():
    """Es el caso medido: la app se cierra a lo bruto y el parte se queda."""
    p = dict(stages.unavailable("no active pipeline"))
    p["pid"] = 2_000_001            # fuera del rango de pid_max por defecto
    assert stages._writing(p) is False


def test_un_parte_VIEJO_sin_pid_se_sigue_sirviendo():
    """No se inventa que murio: eso seria el otro extremo del mismo error."""
    assert stages._writing({"at": 0, "stages": []}) is True


def test_snapshot_y_unavailable_llevan_la_misma_red():
    fuente = inspect.getsource(stages)
    assert fuente.count("os.getpid()") >= 2, (
        "las dos ramas que escriben un parte deben llevar pid"
    )
