"""Un hueco declarado is not a mentira, y un simulador declarado tampoco.

El 2026-11-24, el primer docking real desde la app (erlotinib en 1M17, 9 poses, -9,158 kcal/mol) llego a la
pestana Findings con DOS veredictos `contradicted` en rojo, los dos del mismo codigo:

    quantum_label_vs_execution — 'quantum_cell_validation' holds a result, but the run reports 'n/a' at
    $.result.quantum_cell_validation.cell_simulation.cell_viability_honest.method and there is no job id:
    a quantum name over classical work

Lo que habia en ese campo era esto:

    "cell_viability": null,
    "cell_viability_honest": {"value": null, "method": "n/a", "is_estimate": true,
                              "null_reason": "no toxicology/dose-response model and no measured perturbation
                                              data — viability cannot be computed honestly"}

Es decir: BioQL hizo EXACTAMENTE lo que este proyecto exige — no inventar un numero y decir por que no lo hay
(CLAUDE.md, el invariante de los tres estados) — y el verificador lo marco en rojo. Tres defectos, uno por capa:

1. un `method` DENTRO de un hueco declarado se leia como "the run says it was classical". No dice eso: dice
   que no hay valor;
2. `quantum_cell_validation` lleva su propia etiqueta al lado (`backend: "AerSimulator"`), asi que el nombre no
   tapa nada. El defecto que este codigo persigue es el nombre cuantico en un sitio y la etiqueta en otro;
3. `quantum_refinement: {"available": false, "reason": "...submits a real job to IBM..."}` se marcaba como que
   "holds a result" — un hueco declarado no tiene resultado, y la frase era literalmente falsa.

Un guardia que salta sobre la honestidad ensena a ignorar al guardia. Pero uno que deja de saltar no sirve de
nada, asi que la mitad de este fichero son los casos REALES que tienen que seguir saltando.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from studio import verify

RAIZ = Path(__file__).resolve().parent
LIMPIO = {"is_real_hardware": False, "ibm_job_ids": [], "quantum_backends": []}


def codigos(result, prov=None):
    return [f["code"] for f in verify.check(result, prov or LIMPIO)]


# ------------------------------------------------------------------ lo que NO puede saltar
def test_el_docking_real_de_1m17_no_tiene_ni_un_hallazgo():
    """EL test: el cuerpo entero que devolvio el VM, tal cual."""
    d = json.loads((RAIZ / "datos_docking_1m17.json").read_text())
    assert verify.check(d, LIMPIO) == []


def test_un_method_dentro_de_un_hueco_declarado_no_es_el_modo_de_la_corrida():
    r = {"quantum_cell_validation": {"backend": "AerSimulator", "cell_simulation": {
            "cell_viability": None,
            "cell_viability_honest": {"value": None, "method": "n/a",
                                      "null_reason": "viability cannot be computed honestly"}}}}
    assert "quantum_label_vs_execution" not in codigos(r)


def test_un_bloque_cuantico_con_su_propia_etiqueta_no_tapa_nada():
    """La etiqueta viaja PEGADA al nombre: quien lee uno lee la otra."""
    r = {"quantum_cell_validation": {"backend": "AerSimulator", "score": 0.74}}
    assert "quantum_label_vs_execution" not in codigos(r)


def test_un_hueco_declarado_no_holds_a_result():
    r = {"quantum_refinement": {"available": False,
                                "reason": "quantum refinement not requested; it submits a real job to IBM ibm_fez"},
         "backend": "classical"}
    assert "quantum_label_vs_execution" not in codigos(r)


# ------------------------------------------------------------------ lo que TIENE que seguir saltando
def test_el_caso_admet_original_sigue_saltando():
    """`quantum_backend: "NONE"` con campos cuanticos llenos: el caso por el que existe esta comprobacion."""
    r = {"quantum_backend": "NONE", "quantum_scores": {"qsvm": 0.81, "vqe": -1.2}}
    assert "quantum_label_vs_execution" in codigos(r)


def test_classical_fallback_sigue_saltando():
    """La palabra propia de BioQL para este defecto, que el guion escondia de `\\bclassical\\b`."""
    r = {"execution_mode": "CLASSICAL_FALLBACK", "vqe_result": {"energy": -74.9}}
    assert "quantum_label_vs_execution" in codigos(r)


def test_un_bloque_cuantico_cuya_PROPIA_etiqueta_dice_que_no_corrio_sigue_saltando():
    """Auto-etiquetarse is not a exencion: si la etiqueta dice que no corrio nada, el nombre sobra."""
    r = {"quantum_scores": {"backend": "CLASSICAL_FALLBACK", "qsvm": 0.81}}
    assert "quantum_label_vs_execution" in codigos(r)


def test_un_simulador_LEJOS_del_nombre_sigue_saltando():
    """El `aer_simulator` que el comentario del codigo nombra. Sin etiqueta propia, el nombre cuantico esta solo."""
    r = {"backend": "aer_simulator", "quantum_scores": {"qsvm": 0.81}}
    assert "quantum_label_vs_execution" in codigos(r)


@pytest.mark.parametrize("etiqueta", ["NONE", "N/A", "no quantum", "mock", "lightgbm"])
def test_cada_forma_de_decir_que_no_corrio_nada_sigue_saltando(etiqueta):
    assert "quantum_label_vs_execution" in codigos({"quantum_backend": etiqueta, "vqe_result": {"e": 1}})


def test_las_otras_comprobaciones_no_se_tocaron():
    """`hardware_without_job` y `job_without_hardware` son las que de verdad separan simulador de hardware."""
    assert "hardware_without_job" in codigos({"x": 1}, {"is_real_hardware": True, "ibm_job_ids": []})
    assert "job_without_hardware" in codigos({"x": 1}, {"is_real_hardware": False, "ibm_job_ids": ["dbv1"]})
    assert "hardware_named_without_job" in codigos({"quantum_backend": "ibm_fez"})


# ------------------------------------------------------------------ el ayudante, a solas
@pytest.mark.parametrize("nodo,espera", [
    ({"value": None, "null_reason": "no model"}, True),
    ({"value": None, "reason": "sin datos"}, True),
    ({"available": False, "reason": "no se pidio"}, True),
    ({"value": None}, False),                      # un null sin razon NO es un hueco declarado
    ({"value": 0.5, "null_reason": "x"}, False),   # hay valor: no hay hueco
    ({"available": True, "reason": "x"}, False),
    ("no soy un dict", False),
])
def test_que_cuenta_como_hueco_declarado(nodo, espera):
    assert verify._declares_absence(nodo) is espera


# ---------------------------------------------------------------------------------------------------------------
# Los seis rojos del 2026-11-24 por la tarde: compuesto != contradiccion, y la etiqueta viaja
# ---------------------------------------------------------------------------------------------------------------
CELULA_REAL = {"result": {"cell_simulation": {
    "quantum_metadata": {"backend": "aer_simulator"},
    "quantum_compute": {"qmf_qaoa_gpu": {"backend": "CUDA-Q cuStateVec (Modal A100)",
                                         "qaoa_params": [0.1, 0.2]}}}}}


def test_una_corrida_compuesta_no_es_una_contradiccion():
    """Tres rojos venian de aqui: el GRN se midio en IBM (true, con job id) y la celula en Aer (false).
    Las DOS etiquetas son ciertas y cada bloque dice la suya. Marcarlo en rojo castiga el etiquetado
    granular que el resto del sistema exige."""
    cuerpo = {"result": {"a": {"is_real_hardware": True}, "b": {"is_real_hardware": False}}}
    prov = {"is_real_hardware": "mixed", "ibm_job_ids": ["dc2tmauq4uuc73a5uuf0"], "quantum_backends": []}
    cods = codigos(cuerpo, prov)
    assert "hardware_mixed" not in cods
    assert "hardware_composite" in cods
    f = [x for x in verify.check(cuerpo, prov) if x["code"] == "hardware_composite"][0]
    assert f["severity"] != "high", "un compuesto honesto is not a alarma"
    assert "dc2tmauq4uuc73a5uuf0" in f["detail"], "no se cita la prueba de la parte de hardware"


def test_mixto_SIN_job_sigue_siendo_alarma():
    """Decir que parte corrio en hardware sin UN SOLO job id que lo respalde si es una contradiccion."""
    cuerpo = {"result": {"a": {"is_real_hardware": True}, "b": {"is_real_hardware": False}}}
    cods = codigos(cuerpo, {"is_real_hardware": "mixed", "ibm_job_ids": [], "quantum_backends": []})
    assert "hardware_mixed" in cods


def test_la_etiqueta_vale_desde_dentro_del_nodo():
    """`quantum_compute` no se etiqueta a si mismo, pero DENTRO lleva el backend de su kernel."""
    assert "quantum_label_vs_execution" not in codigos(CELULA_REAL)


def test_la_etiqueta_vale_desde_un_antepasado():
    """`qaoa_params` no se etiqueta, su padre `qmf_qaoa_gpu` si."""
    assert "quantum_label_vs_execution" not in codigos(CELULA_REAL)


def test_pero_una_etiqueta_en_la_RAIZ_no_exime_a_nadie():
    """EL limite. Una etiqueta en la raiz habla de toda la corrida, no de un nodo: exentar por ella seria
    desactivar la comprobacion justo en el caso para el que existe — el nombre en un sitio y la etiqueta
    en otro."""
    assert "quantum_label_vs_execution" in codigos({"backend": "aer_simulator",
                                                    "quantum_scores": {"qsvm": 0.81}})
