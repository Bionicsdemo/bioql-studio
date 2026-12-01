"""Siete rutas `*_health` seguidas en rojo por listar lo que tienen.

La app decía "12 of 73 need a look". Siete de los ocho hallazgos eran el mismo
código sobre rutas de salud:

    'ibm_fez' at $.backend names real quantum hardware, and the answer
    carries no job id to prove anything ran there
      -> api_tools_pipeline_pbpk_health          (kind: status)
      -> api_tools_pipeline_rwe_health
      -> api_tools_pipeline_regulatory_health      ... y cuatro más

`api_tools_pipeline_pbpk_health` contesta `{"backend": "ibm_fez", ...}`, que
dice *el backend configurado es ibm_fez* — no *esto corrió en ibm_fez*. Una
comprobación de salud **no ejecuta nada**: lista lo que hay.

Se exime SOLO la regla de "nombró hardware sin job id". Todo lo demás se
comprueba igual, y —esto es lo que no se puede romper— la ciencia de un trabajo
terminado llega por `/api/pipeline/job/<id>/result`, que NO es una ruta de
salud: eximir todas las `status` saltaría justo el cuerpo que importa. El
propio adaptador ya lo advertía en un comentario antes de que esto existiera.
"""
import pytest

from studio import verify

SIN_JOB = {"ibm_job_ids": [], "is_real_hardware": False, "quantum_backends": []}


def _reclama(result, tool):
    return any(f["code"] == "hardware_named_without_job"
               for f in verify.check(result, SIN_JOB, tool=tool))


@pytest.mark.parametrize("tool", [
    "api_tools_pipeline_pbpk_health",
    "api_render_pymol_health",
    "backend_health",
    "api_quantum_gpu_health",
])
def test_una_ruta_de_salud_puede_nombrar_el_backend(tool):
    assert not _reclama({"backend": "ibm_fez", "status": "ok"}, tool), (
        "listar el backend configurado no es afirmar haber corrido en el"
    )


@pytest.mark.parametrize("tool,result", [
    ("quantum_gpu_vqe", {"backend": "ibm_fez", "energy": -1.1}),
    ("pipeline_job_result", {"backend": "ibm_fez", "energy": -1.1}),
    ("quantum_ewf_sqd", {"quantum_backend": "heron", "e": 1}),
])
def test_un_resultado_que_nombra_hardware_sin_job_sigue_saltando(tool, result):
    assert _reclama(result, tool), f"{tool} dejo de comprobarse"


def test_el_resultado_de_un_trabajo_NO_es_una_ruta_de_salud():
    """Por ahi llega la ciencia: eximirlo saltaria el cuerpo que importa."""
    assert not verify.ES_SALUD.search("pipeline_job_result")
    assert not verify.ES_SALUD.search("api_recovery_session_id_result")


def test_sin_nombre_de_herramienta_no_se_exime_nada():
    """Quien no diga quien es, se comprueba entero."""
    assert _reclama({"backend": "ibm_fez"}, None)


def test_las_demas_reglas_siguen_corriendo_en_una_ruta_de_salud():
    """Solo se exime la del hardware, no el resto del verificador."""
    fs = verify.check({"backend": "ibm_fez", "status": "ok"},
                      {"ibm_job_ids": ["abc123"], "is_real_hardware": False},
                      tool="api_tools_pipeline_pbpk_health")
    assert any(f["code"] == "job_without_hardware" for f in fs), (
        "un job id con is_real_hardware=false sigue siendo una contradiccion, "
        "la cuente quien la cuente"
    )
