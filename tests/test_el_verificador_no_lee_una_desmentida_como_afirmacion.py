"""De 96 resultados verificados, el único marcado en rojo lo estaba por esto.

El 2026-11-30 la app decía "1 of 96 need a look". El resultado señalado llevaba:

    'local (Aer simulator / classical ML) — NOT IBM quantum hardware'
     at $.result.backend names real quantum hardware, and the answer carries
     no job id to prove anything ran there

Esa cadena dice, **con esas palabras**, que NO corrió en IBM. El verificador la
marcaba por contener `ibm` como subcadena, sin mirar el `NOT` que tiene delante
ni que el mismo campo se declara clásico.

**Un verificador que grita con una etiqueta honesta es peor que ninguno**:
enseña a ignorarlo, y el día que marque algo de verdad nadie lo mira. Y la
etiqueta que marcaba es exactamente la que el resto del sistema exige escribir.

Lo que esto vigila NO es que el badge se ponga verde: es que el guardia siga
mordiendo donde debe. Por eso la mitad de los casos de abajo son fabricaciones
que TIENEN que seguir saltando.
"""
import pytest

from studio import verify

SIN_JOB = {"ibm_job_ids": [], "is_real_hardware": False, "quantum_backends": []}


def _marca(result, prov=None):
    return any(f["severity"] == "high" for f in verify.check(result, prov or SIN_JOB))


# ─────────────────────────── lo que NO debe saltar

def test_una_etiqueta_que_se_desmiente_a_si_misma():
    r = {"backend": "local (Aer simulator / classical ML) — NOT IBM quantum hardware",
         "quantum_chem_advantage_boundary": {"method": "pyscf FCI/CCSD(T) + ffsim-LUCJ SQD"}}
    assert not _marca(r), (
        "la cadena dice NOT IBM: leerla como una afirmacion de hardware convierte "
        "al verificador en ruido"
    )


# "hardware real" (orden espanol) no esta en HARDWARE_SAYS, asi que nunca se
# marca y no necesita negacion: el caso no aplica.
@pytest.mark.parametrize("texto", [
    "local (Aer simulator / classical ML) — NOT IBM quantum hardware",
    "no IBM hardware was used",
    "never ran on IBM",
])
def test_la_negacion_mata_la_coincidencia(texto):
    assert verify.NIEGA_HARDWARE.search(texto), texto


def test_un_campo_que_niega_explicitamente_no_reclama_un_qpu():
    """La desmentida se ESCRIBE. No basta con que aparezca la palabra 'classical'."""
    assert not _marca({"quantum_backend": "classical ML fallback, no IBM"})
    # y mencionar un simulador NO exime por si solo
    assert _marca({"quantum_backend": "simulator-backed, ran on ibm_fez"}), (
        "nombrar un simulador no puede tapar la reclamacion de un chip real"
    )


# ─────────────────────────── lo que SI debe seguir saltando

@pytest.mark.parametrize("result,prov,porque", [
    ({"quantum_backend": "ibm_fez", "energy": -1.1}, SIN_JOB,
     "nombra un chip real y no hay job id que lo respalde"),
    ({"backend": "IBM Heron r2 (156q)", "e": 1}, SIN_JOB,
     "Heron sin job id"),
    ({"backend": "CLASSICAL_FALLBACK", "quantum_scores": {"x": 1}}, SIN_JOB,
     "un nombre cuantico sobre un fallback clasico declarado"),
    ({"backend": "aer"}, {"ibm_job_ids": [], "is_real_hardware": True},
     "is_real_hardware true sin un solo job id"),
    ({"backend": "aer_simulator", "quantum_scores": {"x": 1}}, SIN_JOB,
     "el nombre en un sitio y la etiqueta en otro: el caso que esta regla existe para pillar"),
])
def test_la_fabricacion_sigue_saltando(result, prov, porque):
    assert _marca(result, prov), f"dejo de saltar: {porque}"


def test_el_arreglo_no_abre_un_agujero_por_la_palabra_not():
    """Negar UNA cosa no exime de afirmar OTRA en el mismo campo."""
    r = {"quantum_backend": "not a simulator — ran on ibm_fez"}
    assert _marca(r), (
        "un 'not' delante de otra palabra no puede servir de salvoconducto para "
        "el nombre del chip que viene despues"
    )
