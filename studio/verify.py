"""The verifier: a result is not finished when it arrives, only when it has been checked.

It reads a pipeline's answer and reports where the ENVELOPE contradicts what the work actually was. It never judges
the science: BioQL's numbers are BioQL's. It judges labels, counters and provenance against each other — the class of
defect the owner's own audits kept finding by hand (a simulator presented as real hardware, a field named `*_quantum`
holding a classical result, an affinity claim with no control).

Every finding names its JSON path, so a person can go to the exact field. Nothing here changes a result: the
findings travel beside it, in the ledger, and a report built on a flagged result says so.

Checks, each from a real case:
  quantum_label_vs_execution  a quantum word in the envelope while the run says it was classical
  quantum_twin               `x_quantum` and `x_classical` carrying the same payload
  counter_vs_execution       a summary counting a quantum success where execution says fallback
  hardware_without_job       is_real_hardware true and no job id to prove it (real-or-null, CLAUDE.md)
  job_without_hardware       an IBM job id present while is_real_hardware says false
  subspace_fraction_missing  determinant selection with no dim/dim_FCI published (CLAUDE.md 2026-10-07)
  weak_arm_missing           a quantum advantage claim with no classical arm beside it
"""
from __future__ import annotations

import re
from typing import Any

from .claims import tokens

HIGH, WARN, NOTE = "high", "warn", "note"

QUANTUM_WORD = re.compile(r"(?:^|_)(quantum|qpu|vqe|sqd|qaoa|uccsd)(?:$|_)", re.I)
CLASSICAL_SAYS = re.compile(r"\b(classical|classic|fallback|no quantum|simulator|aer|statevector|lightgbm|mock)\b", re.I)
# "nada cuantico corrio", que NO es lo mismo que "corrio en un simulador". Un simulador ES un motor cuantico
# declarado, y esta plataforma simula por defecto a proposito, para no gastar los minutos de IBM (CLAUDE.md,
# Mission). Distinguirlos importa solo en `quantum_label_vs_execution`, mas abajo; `CLASSICAL_SAYS` se queda
# entera para todo lo demas, porque un simulador sigue siendo trabajo clasico cuando se le compara con hardware.
NOTHING_QUANTUM = re.compile(r"\b(classical|classic|fallback|no quantum|lightgbm|mock)\b", re.I)
# Los campos donde una corrida dice en que corrio.
MODE_KEYS = ("quantum_execution", "execution_mode", "quantum_engine", "backend", "quantum_backend", "method")
# Matched against TOKENISED text, where `ibm_fez` has already become `ibm fez` — so the pattern names the words,
# never the underscore. Written as `ibm_[a-z]+` it matched nothing after tokenising, which is how this check went
# quiet the moment the tokeniser was added.
HARDWARE_SAYS = re.compile(r"\b(ibm|ibmq|heron|fez|kingston|marrakesh|torino|garnet|ionq|quantinuum|rigetti|"
                           r"real hardware|on hardware)\b", re.I)
# Una NEGACION delante del nombre de un fabricante no es una afirmacion.
#
# `"local (Aer simulator / classical ML) — NOT IBM quantum hardware"` dice,
# con esas palabras, que NO corrio en IBM. El verificador lo marcaba como
# "names real quantum hardware" porque `\bibm\b` casa dentro de la frase y
# nadie miraba el `NOT` que tiene delante. Medido el 2026-11-30: de 96
# resultados verificados, el UNICO marcado en rojo lo estaba por esto.
#
# Un verificador que grita con una etiqueta honesta es peor que ninguno: enseña
# a ignorarlo, y entonces el dia que marque algo de verdad nadie lo mira.
# La ventana es CORTA a proposito: la negacion tiene que gobernar el nombre del
# fabricante, no estar sueltea en la misma frase. Con 40 caracteres,
# `"not a simulator — ran on ibm_fez"` quedaba exento -- un `not` cualquiera
# servia de salvoconducto para el chip que viniera despues, que es un agujero
# peor que el falso positivo que esto venia a cerrar. Lo encontro el guardia de
# este mismo arreglo. Ocho caracteres cubren "NOT IBM" y "no IBM hardware" y no
# alcanzan a una afirmacion que venga detras.
# Como MUCHO dos palabras entre la negacion y el fabricante: la negacion tiene
# que GOBERNAR el nombre, no andar suelta en la misma frase. Con una ventana
# ancha, `"not a simulator — ran on ibm_fez"` quedaba exento y un `not`
# cualquiera servia de salvoconducto para el chip que viniera despues -- un
# agujero peor que el falso positivo que esto venia a cerrar. Lo encontro el
# guardia de este mismo arreglo.
#   "NOT IBM quantum hardware"        0 palabras  -> niega
#   "never ran on IBM"                2 palabras  -> niega
#   "not a simulator - ran on ibm"    4 palabras  -> NO niega, y se marca
NIEGA_HARDWARE = re.compile(
    r"\b(?:not|no|sin|never|non)\b(?:\s+\w+){0,2}[\s\-—]*\b(ibm|ibmq|heron|fez|kingston|"
    r"marrakesh|torino|garnet|ionq|quantinuum|rigetti|real hardware|on hardware)\b", re.I)

SELECTION = re.compile(r"(?:^|_)(sqd|determinant|selected_determinants|cisd|subspace)(?:$|_)", re.I)
ADVANTAGE = re.compile(r"\b(quantum advantage|outperform|better than classical|speedup|supremacy)\b", re.I)
CLASSICAL_ARM = ("classical_baseline", "classical_arm", "baseline", "hdiag", "bare_coupling", "classical_reference",
                 "control", "negative_control")


def _walk(o: Any, path: str = "$", depth: int = 0, limit: int = 7):
    yield path, o
    if depth >= limit:
        return
    if isinstance(o, dict):
        for k, v in o.items():
            yield from _walk(v, f"{path}.{k}", depth + 1, limit)
    elif isinstance(o, list):
        for i, v in enumerate(o[:20000]):   # a cap here hides a contradiction past it
            yield from _walk(v, f"{path}[{i}]", depth + 1, limit)


def _flat_text(o: Any, limit: int = 4000) -> str:
    out = []
    for _, v in _walk(o):
        if isinstance(v, str) and len(v) < 400:
            out.append(v)
        if len(out) > limit:
            break
    return " ".join(out)


def _find(o: Any, name: str) -> list[tuple[str, Any]]:
    """Every value whose KEY is exactly this name. By token, never by substring: `"kd" in path` also matches
    `score_breakdown`, which once inflated an audit from 60% to 94% (CLAUDE.md)."""
    return [(p, v) for p, v in _walk(o) if p.rsplit(".", 1)[-1].split("[")[0] == name]


def _at(raiz: Any, ruta: str) -> Any:
    """El nodo que vive en esa ruta, o None. Las rutas son las que escribe `_walk`: `$.a.b[0].c`."""
    if not ruta or ruta == "$":
        return raiz
    cur = raiz
    for trozo in ruta.lstrip("$").lstrip(".").replace("[", ".").replace("]", "").split("."):
        if not trozo:
            continue
        if isinstance(cur, dict):
            cur = cur.get(trozo)
        elif isinstance(cur, list) and trozo.isdigit():
            i = int(trozo)
            cur = cur[i] if 0 <= i < len(cur) else None
        else:
            return None
        if cur is None:
            return None
    return cur


def _declares_absence(node: Any) -> bool:
    """Si este nodo dice que NO tiene valor, con su razon.

    Un `method` dentro de un hueco declarado no describe en que corrio nada: describe que no hay nada. El caso
    real (2026-11-24, docking de erlotinib en 1M17) venia asi, y es la forma que CLAUDE.md exige:

        "cell_viability_honest": {"value": null, "method": "n/a",
                                  "null_reason": "...viability cannot be computed honestly"}

    El verificador leyo ese "n/a" como "the run says it was classical" y marco TODO el bloque
    `quantum_cell_validation` como "un nombre cuantico sobre trabajo clasico". Un guardia que salta sobre la
    honestidad ensena a ignorar al guardia, que es peor que no tenerlo.
    """
    if not isinstance(node, dict):
        return False
    if node.get("available") is False:
        return True
    if "value" in node and node["value"] is None:
        return any(isinstance(node.get(k), str) and node[k].strip()
                   for k in ("null_reason", "reason", "why", "absent_reason", "detail"))
    return False


def _own_mode(node: Any) -> list[str]:
    """Las etiquetas de ejecucion que el propio nodo lleva encima."""
    if not isinstance(node, dict):
        return []
    return [str(node[k]) for k in MODE_KEYS if isinstance(node.get(k), (str, int, float))]


# Una COMPROBACION DE SALUD lista lo que hay; no afirma haber corrido en ello.
#
# `api_tools_pipeline_pbpk_health` contesta `{"backend": "ibm_fez", ...}` y eso
# dice "el backend configurado es ibm_fez", no "esto corrio en ibm_fez": una
# ruta de salud no ejecuta nada. El verificador lo leia como una reclamacion de
# hardware sin job id y marcaba en rojo SIETE rutas `*_health` seguidas.
#
# Solo se exime la regla de "nombro hardware sin job": todo lo demas se
# comprueba igual, y la ruta por la que llega la CIENCIA de un trabajo
# terminado (`/api/pipeline/job/<id>/result`) no es de salud, asi que sigue
# comprobandose entera. Exentar todas las rutas `status` saltaria justo el
# cuerpo que importa.
ES_SALUD = re.compile(r"(^|_)health$|/health$|(^|_)status$", re.I)


def check(result: Any, provenance: dict | None = None, tool: str | None = None) -> list[dict]:
    """[{severity, code, detail, path}], worst first. An empty list means nothing contradicted itself."""
    prov = provenance or {}
    out: list[dict] = []
    say = lambda sev, code, detail, path: out.append({"severity": sev, "code": code, "detail": detail, "path": path})

    # --- what the run says it was
    # Un campo que vive DENTRO de un hueco declarado no dice en que corrio la cosa: dice que no hay cosa.
    absent_at = tuple(f"{p}." for p, v in _walk(result) if _declares_absence(v))
    modes = [(p, str(v)) for p, v in _walk(result)
             if p.rsplit(".", 1)[-1] in MODE_KEYS and isinstance(v, (str, int, float))
             and not p.startswith(absent_at)]
    # Every comparison goes through `tokens` first. `\bclassical\b` cannot see into `CLASSICAL_FALLBACK` — the
    # underscore is a word character — so BioQL's own word for this very defect was invisible here, and the real
    # ADMET run was caught only through `quantum_backend: "NONE"` and some leaf prose. Same blind spot hid
    # `aer_simulator`.
    classical = [(p, v) for p, v in modes if CLASSICAL_SAYS.search(tokens(v)) or v.strip().upper() in ("NONE", "N/A")]
    # Un campo NO es una afirmacion de hardware si (a) lo niega con palabras, o
    # (b) el MISMO campo se declara clasico. Una etiqueta que dice
    # "classical ML - NOT IBM quantum hardware" es una DESMENTIDA, no una
    # afirmacion, y leerla al reves convierte al verificador en ruido.
    # Solo la negacion EXPLICITA exime. Excluir ademas todo lo que mencione un
    # simulador era demasiado ancho: una cadena puede nombrar un simulador Y
    # reclamar un chip ("not a simulator - ran on ibm_fez"), y esa exclusion la
    # dejaba pasar. Una desmentida se escribe; no se deduce de que aparezca la
    # palabra "simulator" en algun sitio.
    hardware = [(p, v) for p, v in modes
                if HARDWARE_SAYS.search(tokens(v)) and not NIEGA_HARDWARE.search(v)]
    real = prov.get("is_real_hardware")
    jobs = list(prov.get("ibm_job_ids") or [])

    # --- provenance against itself (real-or-null)
    if real is True and not jobs:
        say(HIGH, "hardware_without_job", "the answer says is_real_hardware true but carries no job id to prove it", "$")
    salud = bool(tool and ES_SALUD.search(tool))
    if hardware and not jobs and real is not True and not salud:
        # A field naming a real device IS a hardware claim, even when no `is_real_hardware` flag was set. Reading
        # only the flag let `quantum_backend: "ibm_fez"` with no job id pass in silence.
        say(HIGH, "hardware_named_without_job",
            f"{hardware[0][1]!r} at {hardware[0][0]} names real quantum hardware, and the answer carries no job id "
            f"to prove anything ran there", hardware[0][0])
    if jobs and real is False:
        say(HIGH, "job_without_hardware", f"an IBM job id is present ({jobs[0]}) while is_real_hardware says false", "$")
    if real == "mixed":
        # COMPUESTO no es CONTRADICCION.
        #
        # Una validacion de celula mide el GRN en IBM (`true`, con su job id) y la parte metabolica en
        # Aer (`false`). Las dos etiquetas son ciertas y cada bloque dice la suya: eso es un resultado
        # compuesto, y marcarlo en rojo castiga precisamente el etiquetado granular que el resto del
        # sistema exige. Medido el 2026-11-24: tres corridas en rojo, las tres honestas.
        #
        # Lo que SI es una contradiccion es decir "mixed" sin UN SOLO job id que respalde la parte de
        # hardware: ahi alguien afirma haber tocado un QPU y no hay con que probarlo.
        if jobs:
            say(NOTE, "hardware_composite",
                f"parts of this answer ran on real hardware and parts on simulation; each part states "
                f"its own backend, and the hardware part carries job id {jobs[0]}", "$")
        else:
            say(HIGH, "hardware_mixed",
                "parts of this answer claim real hardware and parts deny it, and there is no job id "
                "backing the hardware part", "$")

    # --- a quantum-named field holding a classical result
    if classical and real is not True and not jobs:
        for p, v in _walk(result):
            key = p.rsplit(".", 1)[-1].split("[")[0]
            if QUANTUM_WORD.search(key) and isinstance(v, (dict, list)) and v:
                # Un hueco DECLARADO no "holds a result" -- que es lo que esta frase afirmaria. El caso real:
                # `quantum_refinement: {"available": false, "reason": "...submits a real job to IBM..."}`, que
                # es la forma correcta de decir que algo no corrio. Marcarlo castiga exactamente la conducta
                # que el resto del sistema exige.
                if _declares_absence(v):
                    continue
                # El defecto es un NOMBRE QUE TAPA: la palabra cuantica en un sitio y la etiqueta de lo que
                # corrio en otro, donde el lector no la ve. Si el propio nodo lleva su etiqueta y esa etiqueta
                # no dice que no corriera nada cuantico ("AerSimulator" dice que SI corrio, simulado), el nombre
                # no tapa nada y esto no es un hallazgo. Si su etiqueta dice CLASSICAL_FALLBACK o NONE, si lo es.
                # La etiqueta puede estar EN el nodo, DENTRO de el, o en un ANTEPASADO. Las tres cuentan,
                # porque en las tres quien mira el nombre ve la etiqueta a su lado.
                #
                # Caso real (2026-11-24, tres veces en rojo): `quantum_compute` no se etiqueta a si mismo,
                # pero DENTRO lleva `qmf_qaoa_gpu.backend = "CUDA-Q cuStateVec (Modal A100)"`. Y al reves,
                # `qaoa_params` no se etiqueta pero su PADRE si. Mirar solo el nodo marcaba los dos.
                own = list(_own_mode(v))
                if not own:
                    for _sub, _nodo in _walk(v, "", 0, 3):   # dentro de el, poco hondo
                        own.extend(_own_mode(_nodo))
                # Antepasados SI, raiz NO. Una etiqueta en la raiz habla de TODA la corrida, no de este
                # nodo: exentar por ella es exactamente el caso que esta comprobacion existe para pillar
                # (`{"backend": "aer_simulator", "quantum_scores": {...}}` — el nombre en un sitio y la
                # etiqueta en otro). Por eso el ascenso para antes de llegar arriba.
                rama = p
                while not own and rama.count(".") > 1:
                    rama = rama.rsplit(".", 1)[0]
                    own = list(_own_mode(_at(result, rama)))
                if own and not any(NOTHING_QUANTUM.search(tokens(x)) or x.strip().upper() in ("NONE", "N/A")
                                   for x in own):
                    continue
                say(HIGH, "quantum_label_vs_execution",
                    f"{key!r} holds a result, but the run reports {classical[0][1]!r} at {classical[0][0]} "
                    f"and there is no job id: a quantum name over classical work", p)
                break

    # --- x_quantum and x_classical carrying the same thing
    for p, v in _walk(result):
        key = p.rsplit(".", 1)[-1].split("[")[0]
        if key.endswith("_quantum") and isinstance(v, (dict, list)):
            twin = p[: -len("_quantum")] + "_classical"
            for q, w in _walk(result):
                if q == twin and w == v:
                    say(HIGH, "quantum_twin",
                        f"{key!r} and its _classical twin carry an identical payload: the same work under two names", p)
                    break

    # --- counters that disagree with the execution mode
    for p, v in _walk(result):
        if not isinstance(v, dict):
            continue
        qs, cf = v.get("quantum_success"), v.get("classical_fallback")
        # The contradiction is `quantum_success > 0` on a run the envelope calls classical. Requiring
        # `classical_fallback == 0` as well gave two free escapes: omit the companion counter, or set it above zero
        # — so "5 quantum successes, 1 fallback" on a fully classical run passed in silence.
        if isinstance(qs, (int, float)) and not isinstance(qs, bool) and classical and qs > 0:
            seen = f"quantum_success={qs}" + (f" and classical_fallback={cf}" if isinstance(cf, (int, float)) else
                                              " with no classical_fallback beside it")
            say(HIGH, "counter_vs_execution",
                f"this summary counts {seen}, while the run reports {classical[0][1]!r} at {classical[0][0]}", p)

    # --- determinant selection with no subspace fraction (CLAUDE.md 2026-10-07)
    if any(SELECTION.search(p.rsplit(".", 1)[-1]) for p, _ in _walk(result)):
        if not (_find(result, "subspace_fraction") or _find(result, "dim_fci") or _find(result, "dim_FCI")):
            say(WARN, "subspace_fraction_missing",
                "a determinant-selection result with no dim/dim_FCI: without it the point cannot tell sampling "
                "from full CI", "$")

    # --- an advantage claim with no classical arm
    text = _flat_text(result)
    if ADVANTAGE.search(text) and not any(_find(result, k) for k in CLASSICAL_ARM):
        say(WARN, "weak_arm_missing",
            "this answer claims an advantage and carries no classical arm beside it (a cheap baseline is hard to "
            "beat and costs seconds)", "$")

    order = {HIGH: 0, WARN: 1, NOTE: 2}
    return sorted(out, key=lambda f: order[f["severity"]])


def verdict(findings: list[dict]) -> str:
    """"clean" | "concerns" | "contradicted". Never "pass": the verifier does not bless science, it reports labels."""
    if any(f["severity"] == HIGH for f in findings):
        return "contradicted"
    return "concerns" if findings else "clean"
