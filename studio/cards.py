"""Cards: any BioQL result payload turned into a card SPEC — pure data, no HTML and no rendering.

The window draws this spec and Claude reads the same spec, so it has to be honest and complete rather than pretty.

Cards are discovered BY THE SHAPE of the result, never by the tool's name. That is how BioQL's own dispatch works —
`cardRegistry.ts` is a manifest of dot-paths (`stages.1_protein_design.mature_length_aa`, `structure_3d.pdb`,
`raw_predictions`, `categories`), and `ChatMessage.extractPipelineData` sniffs those shapes with `deepFind` for
EVERY pipeline, not for a list of tool names. The consequence is the point: a pipeline nobody has heard of gets a
card for free, and a tool that lies about its name cannot change what is drawn. `tool` here only informs the
subtitle.

What the shapes are, and where each block type comes from:
  facts       a flat object of scalars — BioQL's `summary`, `downloads.session_id`, a receipt's `status`
  table       a list of uniform objects — `results[]`, `candidates[]`, `guides[]`
  molecule2d  `{image_base64, format: "png"}`, the `/api/render/2d` answer, where `format` is the image key's own
              sibling and nothing else counts as a statement of the format
  molecule3d  SDF text: `{mol: "<sdf>"}`, the `/api/smiles-to-3d` answer, and `mol_block`
  radar       `admet.radar_summary`, BioQL's OWN eight scores on 0..1 — the axes and the clamp are copied from
              `ADMETRadarChart.tsx`'s FIRST path, the one its own comment calls "quantum-computed, not heuristic".
              Its SECOND path is not copied: when `radar_summary` is missing, that component computes the shape
              itself — a category with no numbers becomes 0.5, a value above 1 is "assumed" to be a percentage, and
              the words "high"/"moderate"/"low" become 0.8/0.5/0.2. Measured on two real results (jobs
              10620ccd-07b and 5a362e56-077, fetched 2026-11-19): NEITHER carries `radar_summary`, so every radar
              :3000 draws for them is that fallback. A radar is read as a measurement; this one draws an axis only
              where BioQL stated the number, and leaves the rest as spokes with their reason.
  series      `iterations[]` with a numeric index and numeric metrics — ChatMessage's
              `renderOptimizationConvergence`, which reads `iterations[].iteration` and `.convergence`. That is the
              ONLY shape here that yields a series: `QuantumCalibrationCard`'s `points[]` has a STRING axis
              (`system`), so it is a table, as it is in BioQL.
  text        prose BioQL wrote, and every announcement this module makes about what it cut
  links       `downloads.files` and `open_in` (ArtifactsSection / ArtifactDownloads) — relative included, because
              BioQL's own values are relative `/api/...` routes the window resolves against the backend
  absent      a field BioQL did not compute, with BioQL's own reason: the honest-value contract of
              `HonestEngineCards.tsx` is `{value, units, method, provenance, is_estimate, disclaimer, null_reason}`
              and its rule is "ALWAYS show null_reason instead of hiding nulls"

The four rules that make it honest:
  1. `absent` is a first-class block. A field BioQL did not compute is DRAWN, with its reason — never dropped, never
     0, never "N/A", never a blank cell. Inside a table a missing cell carries the word "absent" and the column gets
     an `absent` block naming the rows and the reason, because a null cell IS the blank cell the rule forbids.
  2. Provenance is copied, never inferred. `is_real_hardware` comes only from a real boolean under that exact key —
     a backend string naming a device is NOT a hardware claim here (the verifier's job, not this module's). An
     absent flag stays null, a value BioQL wrote (`"NONE"`) is copied verbatim, and two answers that disagree stay
     "mixed" whichever side saw the disagreement.
  3. A verdict is never invented. `verdict`/`findings` are copied from `meta` when the caller passes them (the
     adapter already put the verifier's output there) and are `None`/`[]` otherwise, so the window says
     "not recorded" rather than "clean".
  4. A number keeps its unit, and only the unit the payload states: from the honest-value `units`/`unit`, from a
     sibling `<key>_units`, or from a key suffix that can only be a unit (`_kcal_mol`, `_nM`, `_A2`, `_ms`). BioQL's
     frontend also has a METRIC_GLOSSARY that supplies units "when the data omits them" (kd -> M, half_life -> h);
     that is a guess and is deliberately NOT ported. No unit beats a guessed one. A bare `_A` is not a unit either:
     `contacts_chain_A` is a chain, not an angstrom.

And rule 5: nothing returns an empty card. One recursive pass draws every leaf the detectors did not consume, with a
dotted label, so an unknown payload still shows its keys and their values — and rule 6: wherever a cap bites, a
`text` block says how many were left out. A cut that nobody is told about is the same defect as a missing field.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any

from . import (cards_admet, cards_candidates, cards_cellgemma, cards_clinica,
               cards_gaps, cards_informe, cards_mrna, cards_viz)

KINDS = ("molecule", "admet", "docking", "structure", "screening", "pipeline", "job", "catalogue", "table", "text")
BLOCK_TYPES = ("headline", "facts", "table", "molecule2d", "molecule3d", "chart_image", "status", "gates",
               "radar", "converge", "gallery", "contributed",
               "series", "text", "links", "absent")

MAX_TABLE_ROWS = 200
MAX_SERIES_POINTS = 2000
# Medido el 2026-11-25 en un docking real: el resultado trae **206** hechos y la tarjeta dibujaba 120, con un
# "86 of 206 facts are not shown" al pie. Para un revisor eso es descalificador: no puede ver que se midio. Y
# la ventana ya pliega lo que pasa de `FACTS_SHOWN` detras de un "N more measurement(s)", asi que el tope de
# aqui no estaba protegiendo la pantalla: estaba tirando datos antes de que la pantalla los viera.
MAX_FACTS = 400
MAX_SERIES_BLOCKS = 3
MAX_LINKS = 60
MAX_TEXT = 4000
MAX_SCALARS_IN_A_LIST = 40
#: A partir de aqui, un vector de numeros se dibuja en vez de escribirse en una fila.
#: Seis es donde una frase deja de leerse de un vistazo y una curva empieza a decir algo.
_MIN_PUNTOS_PARA_CURVA = 6
MAX_DEPTH = 12

# The word that stands in a table cell the payload did not fill. A word, because `null`, `0`, `""` and `"N/A"` are
# the four things rule 1 forbids; the column's `absent` block carries the reason.
ABSENT_CELL = "absent"

# Units, matched on the KEY's suffix and CASE-SENSITIVELY: `_nM` is nanomolar, `_nm` is nanometres, and `length_aa`
# must not read as angstrom. Longest suffix first. Every entry is a suffix that can ONLY be a unit — no `_A`
# (chain A), no bare `_kcal` (the "/mol" would be ours, not the payload's), no `_M`, no `_s`.
UNIT_SUFFIX: tuple[tuple[str, str], ...] = (
    ("_kcal_per_mol", "kcal/mol"), ("_kcal_mol", "kcal/mol"), ("_kcalmol", "kcal/mol"),
    ("_kj_mol", "kJ/mol"), ("_mg_kg", "mg/kg"), ("_ml_min_kg", "mL/min/kg"),
    ("_percent", "%"), ("_pct", "%"),
    ("_nM", "nM"), ("_uM", "uM"), ("_pM", "pM"), ("_mM", "mM"), ("_nm", "nm"),
    ("_Ha", "Ha"), ("_eV", "eV"), ("_kDa", "kDa"),
    ("_A2", "Å²"), ("_A3", "Å³"),
    ("_ms", "ms"), ("_ns", "ns"), ("_ps", "ps"),
    ("_hours", "h"), ("_days", "d"), ("_minutes", "min"),
    ("_nt", "nt"), ("_aa", "aa"), ("_bp", "bp"),
)

# A key whose value is prose, never a measurement: never carries a unit.
PROSE_KEYS = ("note", "notes", "reason", "why", "description", "interpretation", "message", "disclaimer", "label",
              "comment", "caption", "method", "provenance", "detail", "details", "null_reason")

# The honest-value fields that explain a number rather than being one. They travel in the row's `note`.
HONEST_NOTE_KEYS = ("method", "provenance", "disclaimer", "note", "interpretation", "is_estimate", "ci90")

HTTP_URL = re.compile(r"^https?://", re.I)
# A path on this origin: one leading slash, never two. `//host/x` in an anchor is a protocol-relative URL to
# ANOTHER origin, and a backslash is read as a slash by browsers, so both are refused.
SAME_ORIGIN_PATH = re.compile(r"^/(?!/)[^\s\\]*$")
PDB_MARK = re.compile(r"^(HEADER|ATOM|HETATM|MODEL|CRYST1)\b|\nATOM\s", re.M)
# An index a series can run along. The x axis has to be a number the payload wrote, not a row counter we invented.
INDEX_KEYS = ("iteration", "step", "cycle", "epoch", "generation", "round", "x", "time", "t")

PROVENANCE_JOB_KEYS = ("ibm_job_id", "ibm_job_ids", "qpu_job_id", "hardware_job_id")
PROVENANCE_BACKEND_KEYS = ("quantum_backend", "backend_name", "ibm_backend", "backend")
IMAGE_KEYS = ("image_base64", "png_base64", "image")
SDF_KEYS = ("mol", "sdf", "mol_block", "mol_3d", "sdf_text")
PDB_KEYS = ("pdb", "pdb_data", "complex_pdb", "pdb_text")

# A 3D structure, and the FORMAT read off the key rather than sniffed out of the text. Measured on a real
# `quantum_antibody_discovery` result (job 10620ccd-07b, 2026-07-30): the structure BioQL returns is not one file
# but a pair — `mol_3d.ligand_sdf` (1.6 KB) and `mol_3d.protein_pdb` (129 KB) — which is what BioQL's own window
# gives its viewer, a ligand inside its protein. Carrying only SDF, as this module did, dropped the protein and
# named the ligand "SDF only"; the card had no structure at all for that payload.
# Longest and most specific key first, because `pdb` is a suffix of nothing but `protein_pdb` IS a key of its own.
def _rol_por_contenido(role: str, fmt: str, text: str) -> str:
    """Corrige el rol mirando la ESTRUCTURA, no el nombre del formato.

    `_struct_parts` decide `role = "protein" if fmt in ("pdb","cif") else ...`,
    o sea por el formato. Pero el formato no dice QUE hay dentro: un confórmero
    de una molécula pequeña tambien es un PDB, y llegaba etiquetado `protein`.

    Importa porque el visor NO los dibuja igual: `app.js` separa receptor
    (`protein|complex|pocket`) de ligando (`ligand|molecule`) y al receptor lo
    trata como cadena. Un ligando de 21 átomos sin esqueleto peptídico dibujado
    como proteína sale vacío o deformado -- y eso no se lee como un fallo, se lee
    como "this molecule has no structure".

    La regla es del contenido: un PDB SIN un solo registro `ATOM  ` y con
    `HETATM` no es una proteína. Vale para cualquier ligando, no solo para los
    confórmeros que genera `pipeline_finalize`.
    """
    if role not in ("protein", "complex", "structure"):
        return role
    if fmt not in ("pdb", "cif", "pdbqt"):
        return role
    if re.search(r"(?m)^ATOM  ", text or ""):
        return role
    return "ligand" if "HETATM" in (text or "") else role


STRUCT_KEYS: tuple[tuple[str, str, str], ...] = (
    ("ligand_sdf", "sdf", "ligand"), ("ligand_mol", "sdf", "ligand"),
    ("protein_pdb", "pdb", "protein"), ("receptor_pdb", "pdb", "protein"),
    ("complex_pdb", "pdb", "complex"), ("pocket_pdb", "pdb", "pocket"),
    ("mol_block", "sdf", "molecule"), ("sdf_text", "sdf", "molecule"),
    ("pdb_text", "pdb", "protein"), ("pdb_data", "pdb", "protein"),
    # La pose de Vina llega en PDBQT, y sin estas claves caia a un bloque de TEXTO: 48 lineas HETATM con
    # coordenadas y cargas parciales, dibujadas como si fueran prosa, y cortadas a los 1 000 caracteres. Era a
    # la vez el bloque mas ruidoso de la tarjeta y lo que el investigador mas quiere ver, porque ES la pose.
    # `3Dmol-min.js` y `molstar.js` leen `pdbqt` nativamente —comprobado en el vendor de esta app—, asi que el
    # formato viaja con su nombre de verdad y no disfrazado de `pdb`.
    ("best_pose_pdbqt", "pdbqt", "pose"), ("pose_pdbqt", "pdbqt", "pose"),
    ("ligand_pdbqt", "pdbqt", "ligand"), ("receptor_pdbqt", "pdbqt", "protein"),
    ("pdbqt", "pdbqt", "pose"),
    ("mmcif", "cif", "structure"), ("cif", "cif", "structure"),
    ("mol_3d", "sdf", "molecule"),        # a STRING under this key is the structure itself; a dict under it is
                                          # a container, and `_walk` finds its `ligand_sdf` / `protein_pdb`
    ("sdf", "sdf", "molecule"), ("mol", "sdf", "molecule"), ("pdb", "pdb", "protein"),
)
# What each format must look like if the key is telling the truth. A key that says `ligand_sdf` over PDB text is a
# contradiction, and the card refuses it with the reason rather than handing a viewer a file it will misread.
STRUCT_MARK = {
    "sdf": re.compile(r"^.*\n.*\n.*\n\s*\d+\s+\d+.*V[23]000|\$\$\$\$|M  END", re.S),
    "pdb": PDB_MARK,
    # PDBQT son registros de atomos como el PDB, con dos columnas mas (carga parcial y tipo de atomo de
    # AutoDock). Se comprueba igual, y ademas se acepta el `ROOT`/`TORSDOF` que solo el PDBQT escribe.
    "pdbqt": re.compile(r"^(ATOM|HETATM|MODEL|ROOT|REMARK)\s|^TORSDOF\s", re.M),
    "cif": re.compile(r"^data_|_atom_site\.", re.M),
}
# One structure per card. A protein is ~129 KB and a result carries one per candidate; ten of them would be a card
# nobody can load. The rest are named and counted, never silently dropped.
MAX_STRUCT_BYTES = 4 * 1024 * 1024
# Cuantas estructuras DISTINTAS dibuja una tarjeta. Era 1, y una corrida de peptidos dejaba nueve
# fuera -- el ligando, el complejo y la pose de cada candidato -- resumidas en una frase.
MAX_STRUCTURES = 3


# --------------------------------------------------------------------------- small readers
def _is_scalar(v: Any) -> bool:
    return v is None or isinstance(v, (str, int, float, bool))


def _bad_number(v: Any) -> bool:
    """NaN and infinity. `bionics_bridge` writes `float("nan")` where a prediction is missing, and a NaN that reaches
    a card is both unprintable and not JSON — so it is an ABSENT value, not a number."""
    return isinstance(v, float) and not math.isfinite(v)


def _numeric(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _prose(key: str) -> bool:
    return str(key).lower().rsplit(".", 1)[-1] in PROSE_KEYS


def _honest(v: Any) -> bool:
    """Does this object look like BioQL's honest-value contract? (`HonestEngineCards.isHonestValue`)"""
    if not isinstance(v, dict):
        return False
    if "value" in v or "null_reason" in v:
        return True
    return "method" in v and ("provenance" in v or "disclaimer" in v)


def _unit_for(key: str, value: Any, sibling: dict | None = None) -> str | None:
    """The unit the PAYLOAD states, or nothing. Never a guess from what the metric usually is."""
    if isinstance(value, dict):
        for k in ("units", "unit"):
            u = value.get(k)
            if isinstance(u, str) and u.strip():
                return u.strip()
    leaf = str(key).rsplit(".", 1)[-1]
    if isinstance(sibling, dict):
        for k in (f"{leaf}_units", f"{leaf}_unit"):
            u = sibling.get(k)
            if isinstance(u, str) and u.strip():
                return u.strip()
    # A suffix only names the unit of a MEASUREMENT. `note_nt` is prose that happens to end in a unit's letters, and
    # "sequence trimmed nt" is a card saying something the payload never said.
    inner = value.get("value") if isinstance(value, dict) else value
    if _prose(leaf) or not _numeric(inner):
        return None
    for suffix, unit in UNIT_SUFFIX:
        if leaf.endswith(suffix):
            return unit
    return None


def _note_for(value: Any) -> str | None:
    """What an honest value says ABOUT its number: method, provenance, the estimate flag, the 90% interval. BioQL
    renders these as a tooltip; here they travel in the row's note, because dropping them loses the one thing that
    says whether the number is measured or guessed."""
    if not isinstance(value, dict):
        return None
    bits: list[str] = []
    for k in HONEST_NOTE_KEYS:
        v = value.get(k)
        if v is None or v is False or v == "" or v == []:
            continue
        if k == "is_estimate":
            bits.append("estimate")
        elif k == "ci90" and isinstance(v, (list, tuple)) and len(v) >= 2:
            bits.append(f"ci90 {v[0]}–{v[1]}")
        elif isinstance(v, str):
            bits.append(v.strip())
    out = " · ".join(b for b in bits if b)
    return out[:300] or None


def _honest_absent(value: Any) -> str | None:
    """The reason this value is missing, in BioQL's own words, or None when it is a value.

    The order is the frontend's: `null_reason || reason || disclaimer` (PipelineResultCards.formatValue), then the
    section order `reason || null_reason || context` of HonestEngineCards. When there is no reason anywhere, the
    answer states the literal fact — what the payload holds — and never invents a cause.
    """
    if value is None:
        return "null in the payload, with no reason given"
    if _bad_number(value):
        return "not a number in the payload (NaN or infinity)"
    if isinstance(value, str) and value.strip().lower() in ("", "n/a", "na"):
        # Only the spellings BioQL's own frontend renders as "N/A". `"NONE"` is NOT one of them: it is BioQL's word
        # for "no quantum backend", an honest denial a reader is not misled by (studio/claims.py), and turning it
        # into an absence would throw away the one field that says what really ran.
        return f"the payload holds {value!r}, with no reason given"
    if isinstance(value, list) and not value:
        # `ibm_job_ids: []` is not a null: the payload answered, and what it answered is "none of these".
        return "the payload holds an empty list"
    if _honest(value) and (value.get("value") is None or _bad_number(value.get("value"))):
        for k in ("null_reason", "reason", "disclaimer", "context", "note"):
            r = value.get(k)
            if isinstance(r, str) and r.strip():
                return r.strip()
        return "null in the payload, with no reason given"
    if isinstance(value, dict) and not value:
        return "the payload holds an empty object"
    return None


def _walk(o: Any, path: str = "", depth: int = 0, limit: int = MAX_DEPTH):
    """Every (path, value) in the payload. Lists are NOT truncated here: a cut walk could read a payload that
    contradicts itself as consistent."""
    yield path, o
    if depth >= limit:
        return
    if isinstance(o, dict):
        for k, v in o.items():
            yield from _walk(v, f"{path}.{k}" if path else str(k), depth + 1, limit)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from _walk(v, f"{path}[{i}]", depth + 1, limit)


def _leaf_key(path: str) -> str:
    return path.rsplit(".", 1)[-1].split("[")[0]


def _first(payload: Any, *names: str) -> tuple[str | None, Any]:
    """The shallowest value whose KEY is exactly one of these names. By token, never by substring: `"kd" in path`
    also matches `score_breakdown`, which once inflated an audit from 60% to 94% (CLAUDE.md)."""
    best: tuple[int, str | None, Any] = (10 ** 6, None, None)
    for path, value in _walk(payload):
        if _leaf_key(path) in names and value not in (None, "", [], {}):
            rank = path.count(".") + path.count("[")
            if rank < best[0]:
                best = (rank, path, value)
    return best[1], best[2]


def _parent_of(payload: Any, path: str) -> Any:
    """The container a path sits in, so a sibling (`format` next to `image_base64`) can be read as a sibling and not
    as "somewhere in the payload"."""
    if not path:
        return None
    cur = payload
    parts = re.findall(r"\[(\d+)\]|\.?([^.\[]+)", path)
    for idx, name in parts[:-1]:
        try:
            cur = cur[int(idx)] if idx else cur[name]
        except (KeyError, IndexError, TypeError):
            return None
    return cur


def _dicts_with(payload: Any, *names: str) -> list[tuple[str, dict]]:
    """Every dict that has one of these keys, shallowest first."""
    out = [(p, v) for p, v in _walk(payload) if isinstance(v, dict) and any(n in v for n in names)]
    return sorted(out, key=lambda pv: pv[0].count(".") + pv[0].count("["))


# --------------------------------------------------------------------------- provenance (rule 2)
def provenance(payload: Any) -> dict:
    """What BioQL ITSELF said about where the work ran. Copied, never inferred.

    `is_real_hardware` is read only from a real boolean under that exact key. A backend string that names a device
    (`ibm_fez`) is recorded as a backend and NOTHING more: turning a name into a hardware claim is precisely the
    inference this card must not make, and the verifier is the piece that judges a name against a job id. An absent
    flag stays null, and two answers that disagree are "mixed" rather than one of them.
    """
    flags: list[bool] = []
    jobs: list[str] = []
    backends: list[str] = []
    for path, value in _walk(payload):
        key = _leaf_key(path)
        if key == "is_real_hardware" and isinstance(value, bool):
            flags.append(value)
        elif key in PROVENANCE_JOB_KEYS and value:
            for j in (value if isinstance(value, list) else [value]):
                if isinstance(j, str) and j.strip() and j not in jobs:
                    jobs.append(j)
        elif key in PROVENANCE_BACKEND_KEYS and isinstance(value, str) and value.strip():
            if value not in backends:
                backends.append(value)        # verbatim, "NONE" included: it is BioQL's own word
    said = sorted(set(flags))
    return {"is_real_hardware": None if not said else (said[0] if len(said) == 1 else "mixed"),
            "ibm_job_ids": jobs, "backends": backends}


def _provenance_of(payload: Any, given: Any) -> dict:
    """This module's own walk of the payload, widened by what the caller already copied out of the same answer (the
    adapter records the backends under `quantum_backends`; the card's key is `backends` either way).

    Union, never override. "mixed" on EITHER side stays "mixed": the adapter's walk caps long lists, so it can see
    one claim where this walk sees two that disagree, and letting it override would turn a contradiction into a
    clean `true` — the degradation rule 2 exists to prevent.
    """
    mine = provenance(payload)
    if not isinstance(given, dict):
        return mine
    theirs = given.get("is_real_hardware")
    flags = [f for f in (mine["is_real_hardware"], theirs) if isinstance(f, bool)]
    if mine["is_real_hardware"] == "mixed" or theirs == "mixed" or len(set(flags)) > 1:
        real: Any = "mixed"
    else:
        real = flags[0] if flags else None
    jobs = list(mine["ibm_job_ids"])
    for j in (given.get("ibm_job_ids") or []):
        if isinstance(j, str) and j and j not in jobs:
            jobs.append(j)
    backends = list(mine["backends"])
    for b in (given.get("backends") or given.get("quantum_backends") or []):
        if isinstance(b, str) and b and b not in backends:
            backends.append(b)
    return {"is_real_hardware": real, "ibm_job_ids": jobs, "backends": backends}


# --------------------------------------------------------------------------- blocks
def _short_json(v: Any, limit: int = 200) -> str:
    try:
        s = json.dumps(v, ensure_ascii=False, default=str, allow_nan=False)
    except ValueError:
        s = json.dumps(v, ensure_ascii=False, default=str)
    return s if len(s) <= limit else s[:limit] + f"… (+{len(s) - limit} characters)"


#: Segmentos de ruta que no aportan nada a un lector humano: son la fontaneria del resultado.
_RUIDO_DE_RUTA = frozenset({
    "value", "values", "data", "result", "results", "payload", "body", "out", "output",
    "detail", "details", "info", "meta", "fields", "items", "entries", "content",
})

#: Siglas y nombres propios que se escriben como son, no capitalizados a lo bruto.
_TAL_CUAL = {
    "vqe": "VQE", "qaoa": "QAOA", "qubo": "QUBO", "qsvm": "QSVM", "qnn": "QNN", "gpu": "GPU",
    "cpu": "CPU", "ibm": "IBM", "admet": "ADMET", "smiles": "SMILES", "pdb": "PDB",
    "sdf": "SDF", "rmsd": "RMSD", "iptm": "ipTM", "ptm": "pTM", "sqd": "SQD", "mps": "MPS",
    "ai": "AI", "ml": "ML", "api": "API", "id": "ID", "ec50": "EC50", "ic50": "IC50",
    "kd": "Kd", "ki": "Ki", "tpm": "TPM", "ntpm": "nTPM", "hpa": "HPA", "fda": "FDA",
    "pk": "PK", "pd": "PD", "pbpk": "PBPK", "mmgbsa": "MM-GBSA", "grn": "GRN", "qmf": "QMF",
    "qgr": "QGR", "crn": "CRN", "dna": "DNA", "rna": "RNA", "mw": "MW", "logp": "logP",
}


def _parece_ruta(label: str) -> bool:
    """¿Es una ruta de campo, o una frase que alguien ya escribio para leerse?

    Una ruta no lleva espacios y se construye con puntos, guiones bajos o indices: `admet.logp`,
    `candidates[0].mol_3d`, `optimal_params`. Una frase los lleva. La distincion importa porque
    `_humano` reescribe mayusculas y separadores, y hacerle eso a un descargo escrito a mano le
    cambia el enfasis.
    """
    if not label:
        return False
    if " " in label.strip():
        return False
    return ("." in label) or ("_" in label) or ("[" in label) or label.islower()


def _humano(path: str) -> str:
    """Una etiqueta que una persona lee, a partir de la ruta del campo.

    Por que existe: hasta el 2026-11-25 la etiqueta ERA la ruta. El dueño veia esto en su propia
    aplicacion, y lo llamo "desordenado como JSON" tres veces:

        cell_state_transition_detail.basis: 2 genes up vs 0 down (net activation)
        quantum_compute.qgr_vqe_gpu.optimal_params: 0.7350292869745088, 0.386621827886697, ...
        geneformer_xcheck.honest_note: Geneformer is an INDEPENDENT single-cell ...

    Tenia razon y no era una cuestion de gusto: una ruta con puntos seguida de dos puntos y un valor
    ES JSON, solo con otra tipografia. La informacion estaba ahi y la forma la escondia.

    Lo que hace: se queda con los dos ultimos segmentos utiles, tira la fontaneria (`value`, `data`,
    `result`, `detail`…), separa las palabras y respeta las siglas — `qgr_vqe_gpu` no es "Qgr Vqe
    Gpu". Dos segmentos y no uno porque `basis` a secas no dice de que, y dos bastan para situarlo.

    La ruta COMPLETA no se tira: quien llama la guarda en el campo `path` del bloque. Esa es la
    regla de la casa — se muestra de donde sale un numero — y una etiqueta legible no es excusa para
    perder la procedencia, solo para no gritarla.
    """
    limpio = path.replace("[", ".").replace("]", "")
    segs = [s for s in limpio.split(".") if s and not s.isdigit()]
    utiles = [s for s in segs if s.lower() not in _RUIDO_DE_RUTA] or segs[-1:]
    if not utiles:
        return ""
    def _pal(s: str) -> str:
        trozos = [_TAL_CUAL.get(w.lower(), w) for w in s.split("_") if w]
        trozos = [w if w in _TAL_CUAL.values() else w.lower() for w in trozos]
        return " ".join(trozos)
    etq = " · ".join(_pal(s) for s in utiles[-2:])
    return etq[:1].upper() + etq[1:] if etq else ""


def _text_block(s: str, label: str = "") -> dict:
    body = s if len(s) <= MAX_TEXT else s[:MAX_TEXT] + f"\n… {len(s) - MAX_TEXT} further characters are not shown."
    if not label:
        return {"type": "text", "text": body}
    if not _parece_ruta(label):
        # Ya es una frase escrita para leerse: pasarla por `_humano` la desfigura. Paso el 2026-11-25
        # con "what this number is NOT", el descargo del motor de MD, que salio como
        # "Lo que este numero no es" — y con una frase que avisa de lo que un numero NO es, cambiarle
        # las mayusculas es cambiarle el enfasis.
        return {"type": "text", "text": f"{label}: {body}"}
    etq = _humano(label)
    # `path` conserva la ruta exacta aunque la etiqueta ya no la grite.
    return {"type": "text", "text": f"{etq}: {body}" if etq else body, "path": label}


def _cut(what: str, left_out: int, total: int, cap: int, unit: str) -> dict:
    return {"type": "text", "text": f"{left_out} of {total} {unit} of {what} are not shown "
                                    f"(the card holds at most {cap})."}


def _uniform_objects(v: Any) -> bool:
    """A list worth a table: dict entries that share at least one key, or one dict with several keys."""
    if not isinstance(v, list) or not v:
        return False
    items = [x for x in v if isinstance(x, dict)]
    if not items or len(items) * 2 < len(v):
        return False
    if len(items) == 1:
        return len(items[0]) > 1
    return bool(set(items[0]) & set(items[1]))



def _legible(v: Any) -> Any:
    """Un numero como se lee, no como se almacena.

    `0.3333333337000839` y `-4.73436529325789` no son mas precisos en pantalla:
    son ILEGIBLES. Diecisiete cifras significativas en una tabla de veinte
    columnas es lo que convierte un resultado bueno en una pared, y es lo que el
    dueño estaba mirando el 2026-11-30 cuando dijo que no entendia nada.

    Se recorta a SEIS cifras significativas, que es mas de lo que cualquiera
    compara a ojo y mas de lo que ningun ensayo mide. Lo que NO se toca:

      * los enteros, que son cuentas y no medidas;
      * lo que ya es corto, porque redondear un 0.52 no mejora nada;
      * la exportacion a CSV y el JSON crudo, que siguen llevando el valor
        entero -- el recorte es de la VISTA, no del dato. Un numero recortado en
        pantalla y completo en el fichero es honesto; uno recortado en los dos
        seria perdida de informacion.

    Y nunca convierte a cero: un 6.148e-10 se queda en notacion cientifica,
    porque "muy pequeno" y "cero" son cosas distintas y confundirlas es
    exactamente lo que CLAUDE.md prohibe.
    """
    if isinstance(v, bool) or not isinstance(v, float):
        return v
    if v != v or v in (float("inf"), float("-inf")):
        return v
    if v == int(v) and abs(v) < 1e15:
        return int(v)
    corto = f"{v:.6g}"
    return float(corto) if "e" not in corto and "E" not in corto else corto


def _table(items: list, label: str) -> list[dict]:
    """A list of uniform objects as a table, with one `absent` block per column that has a missing cell.

    A null in a cell is the empty cell rule 1 forbids, so the cell carries the word "absent" and the column says
    which rows and why. Grouping by column is what keeps this bounded: one block per column, not one per cell.
    """
    rows_in = [r for r in items if isinstance(r, dict)]
    others = [r for r in items if not isinstance(r, dict)]
    columns: list[str] = []
    for r in rows_in:
        for k in r:
            if k not in columns and not (k.endswith("_units") or k.endswith("_unit")):
                columns.append(k)
    if not columns:
        return [_text_block(_short_json(items), label)]
    kept = rows_in[:MAX_TABLE_ROWS]
    body: list[list] = []
    missing: dict[str, list[tuple[int, str]]] = {}
    exactas: list[list] = []
    for i, r in enumerate(kept):
        line, exacta = [], []
        for c in columns:
            raw = r.get(c)
            why = _honest_absent(raw) if c in r else "the row does not carry this field"
            if why is not None:
                missing.setdefault(c, []).append((i, why))
                line.append(ABSENT_CELL)
                exacta.append(ABSENT_CELL)
                continue
            v = raw.get("value") if _honest(raw) else raw
            crudo = v if _is_scalar(v) and not isinstance(v, str) else (
                v if isinstance(v, str) and len(v) <= 200 else _short_json(v))
            exacta.append(crudo)
            line.append(_legible(crudo) if _is_scalar(crudo) and not isinstance(crudo, str) else crudo)
        body.append(line)
        exactas.append(exacta)
    # The unit belongs to the column, so it is said once, in the header.
    head = []
    for c in columns:
        sample = next((r[c] for r in kept if c in r and _honest_absent(r.get(c)) is None), None)
        unit = _unit_for(c, sample, rows_in[0] if rows_in else None)
        head.append(f"{c} ({unit})" if unit else c)
    # El titulo no es adorno: una tabla con columnas `sign / source / target` y sin nombre no dice
    # si son interacciones de genes, contactos del ligando o aristas de una ruta. El dueño veia tres
    # tablas seguidas sin titulo el 2026-11-25 y no podia distinguirlas.
    # Una columna que sale `absent` en TODAS las filas no se dibuja.
    #
    # La regla de no dejar celdas en blanco sigue entera: lo que desaparece no es
    # la informacion, es su repeticion. El bloque `absent` de abajo ya dice "every
    # row" y el motivo, una vez. Mantener ademas la columna escribe la palabra
    # "absent" tantas veces como filas haya y empuja los datos de verdad fuera de
    # la pantalla. Medido sobre el registro firmado: de sus 22 campos, SEIS estan
    # vacios en el 96-99% de las llamadas (approved_by, wanted_hardware, findings,
    # job_id, group, args), asi que la tabla salia con seis columnas de "absent"
    # repetido y las 27.015 llamadas encadenadas se leian como ruido.
    #
    # Donde si se queda es donde informa: si la columna tiene valor en unas filas
    # y no en otras, la celda `absent` dice CUALES, y eso no lo dice el bloque.
    vacias = {c for c, hits in missing.items() if len(hits) == len(kept)}
    if vacias and len(vacias) < len(columns):
        quedan = [i for i, c in enumerate(columns) if c not in vacias]
        head = [head[i] for i in quedan]
        body = [[fila[i] for i in quedan] for fila in body]

    tabla: dict = {"type": "table", "columns": head, "rows": body}
    # El valor entero viaja al lado para el CSV: la pantalla recorta a seis cifras
    # y el fichero que alguien analiza NO. Recortar en los dos seria perdida de
    # informacion disfrazada de limpieza.
    if any(e != b for e, b in zip(exactas, body)):
        tabla["rows_exact"] = exactas
    if label:
        etq = _humano(label) if _parece_ruta(label) else label
        if etq:
            tabla["label"] = etq
            tabla["path"] = label
    out: list[dict] = [tabla]
    for c, hits in missing.items():
        whys = sorted({w for _, w in hits})
        where = "every row" if len(hits) == len(kept) else "rows " + ", ".join(str(i) for i, _ in hits[:20])
        out.append({"type": "absent", "what": _humano(f"{label}.{c}") or f"{label}.{c}",
                    "why": f"{where}: {'; '.join(whys)[:400]}", "path": f"{label}.{c}"})
    if len(rows_in) > len(kept):
        out.append(_cut(label, len(rows_in) - len(kept), len(rows_in), MAX_TABLE_ROWS, "rows"))
    if others:
        out.append(_text_block(_short_json(others), f"{label} (entries that are not records)"))
    return out


def _series_blocks(items: list, label: str) -> list[dict]:
    """A list of records with a numeric index and numeric metrics, as one series per metric."""
    rows = [r for r in items if isinstance(r, dict)]
    if len(rows) < 2:
        return []
    index = next((k for k in INDEX_KEYS if all(_numeric(r.get(k)) for r in rows)), None)
    if index is None:
        return []
    metrics = [k for k in rows[0] if k != index and not _prose(k) and all(_numeric(r.get(k)) for r in rows)]
    out: list[dict] = []
    for metric in metrics[:MAX_SERIES_BLOCKS]:
        unit = _unit_for(metric, rows[0].get(metric), rows[0])
        out.append({"type": "series", "x_label": index,
                    "y_label": f"{label}.{metric} ({unit})" if unit else f"{label}.{metric}",
                    "points": [[r[index], r[metric]] for r in rows[:MAX_SERIES_POINTS]]})
        if len(rows) > MAX_SERIES_POINTS:
            out.append(_cut(f"{label}.{metric}", len(rows) - MAX_SERIES_POINTS, len(rows), MAX_SERIES_POINTS,
                            "points"))
    if len(metrics) > MAX_SERIES_BLOCKS:
        out.append({"type": "text",
                    "text": f"{len(metrics) - MAX_SERIES_BLOCKS} further numeric series in {label} are not drawn: "
                            f"{', '.join(metrics[MAX_SERIES_BLOCKS:][:12])}."})
    return out


def _links(payload: Any, consumed: set[str]) -> list[dict]:
    """An artifact BioQL declares in `downloads.files` or `open_in` is a link whether its value is relative or
    absolute — BioQL's own `ArtifactDownloads` keeps `/api/...` relative and the window resolves it against the
    backend. A `*_url` ANYWHERE ELSE is a route, and only an absolute one becomes a link: a relative route such as
    `poll_url: "/api/pipeline/job/x"` is drawn as a fact, because Studio follows the allowlist's route and never one
    a body names.
    """
    items: list[dict] = []
    seen: set[str] = set()
    for path, value in _walk(payload):
        key = _leaf_key(path)
        declared = key in ("files", "open_in") and isinstance(value, dict)
        pairs = list(value.items()) if declared else \
            [(key, value)] if key.endswith("_url") and isinstance(value, str) else []
        for label, url in pairs:
            if isinstance(url, list):
                url = url[0] if url and isinstance(url[0], str) else None
            if not isinstance(url, str) or not url.strip():
                continue
            # A link is drawn as an anchor by the window, so the scheme decides whether this is a download or a
            # script. `javascript:`, `data:` and `vbscript:` are rejected, and so is a protocol-relative `//host`,
            # which an anchor reads as another ORIGIN rather than a path on this one. A declared artifact may be a
            # same-origin path; anything else must be an absolute http(s) URL.
            url = url.strip()
            if not (HTTP_URL.match(url) or (declared and SAME_ORIGIN_PATH.match(url))) or url in seen:
                continue
            seen.add(url)
            items.append({"label": str(label), "url": url})
        if declared and pairs:
            consumed.add(path)
    out: list[dict] = []
    if items:
        out.append({"type": "links", "items": items[:MAX_LINKS]})
        if len(items) > MAX_LINKS:
            out.append(_cut("the download list", len(items) - MAX_LINKS, len(items), MAX_LINKS, "links"))
    return out


# --------------------------------------------------------------------------- the recursive pass (rules 5 and 6)
class _Draw:
    """One recursive walk that draws everything the detectors did not consume.

    Dotted labels all the way down, the same caps everywhere, and a `text` block for every cut — a payload twelve
    stages deep lands in the card, and whatever does not fit is counted out loud. The hand-unrolled two levels this
    replaces silently lost the third.
    """

    # Un subarbol repetido se dibuja UNA vez.
    #
    # BioQL devuelve el mismo bloque bajo varios nombres a la vez: en la corrida PD-L1 real, el ensayo clinico
    # vive en `clinical_trial`, `clinical_trials`, `best_candidate.clinical_trial`,
    # `best_candidate.analyses.clinical_trial` y `best_candidate_full`, identico en los cinco. La tarjeta salia
    # con 36 tablas de las que la mayoria eran la misma. Se recuerda la huella del contenido; la segunda vez se
    # dice de que es copia y se para. No se oculta nada: se dice donde esta.
    DUP_MIN = 3            # objetos de menos de tres claves no valen la huella
    BARE_ONE_BY_ONE = 12   # hasta aqui, cada hueco con su nombre; pasado, se agrupa por rama

    def _fingerprint(self, v: Any) -> str | None:
        try:
            if isinstance(v, dict) and len(v) >= self.DUP_MIN:
                return json.dumps(v, sort_keys=True, default=str)[:20000]
            if isinstance(v, list) and len(v) >= self.DUP_MIN:
                return json.dumps(v, sort_keys=True, default=str)[:20000]
        except (TypeError, ValueError):
            return None
        return None

    def __init__(self, consumed: set[str]) -> None:
        self.consumed = consumed
        self.seen: dict[str, str] = {}
        self.copies: list[tuple[str, str]] = []
        self.rows: list[dict] = []
        self.gone: list[dict] = []
        self.blocks: list[dict] = []
        self.deeper = 0
        self.dropped_rows = 0

    def run(self, value: Any, label: str = "", path: str = "", depth: int = 0,
            parent: dict | None = None) -> None:
        if path and path in self.consumed:
            return
        why = _honest_absent(value)
        if why is not None:
            self.gone.append({"type": "absent", "what": _humano(label) or "payload", "why": why,
                              **({"path": label} if label else {})})
            return
        if _honest(value):
            self._row(label, value.get("value"), value, parent)
            return
        if _is_scalar(value):
            self._row(label, value, None, parent)
            return
        if depth >= MAX_DEPTH:
            self.deeper += 1
            self.blocks.append(_text_block(_short_json(value), label))
            return
        fp = self._fingerprint(value) if depth else None
        if fp is not None:
            first = self.seen.get(fp)
            if first is not None and first != label:
                # Se anotan y se dicen JUNTAS al final: treinta y siete avisos de copia intercalados son el
                # mismo ruido que se acaba de quitar, con otra forma.
                self.copies.append((label or "this branch", first))
                return
            self.seen[fp] = label or "the root"

        if isinstance(value, dict):
            for k, v in value.items():
                if k.endswith("_units") or k.endswith("_unit"):
                    continue                     # carried as the unit of its own field; counted if orphaned
                self.run(v, f"{label}.{k}" if label else str(k), f"{path}.{k}" if path else str(k), depth + 1,
                         parent=value)
            for k in value:
                stem = k[:-6] if k.endswith("_units") else k[:-5] if k.endswith("_unit") else None
                if stem is not None and stem not in value:
                    # An orphan `x_units` with no `x` beside it is data, not a unit: counted, never dropped.
                    self._row(f"{label}.{k}" if label else k, value[k], None, None)
            return
        if isinstance(value, list):
            if _uniform_objects(value):
                rich = [x for x in value if isinstance(x, dict)
                        and any(isinstance(v, (dict, list)) and v for v in x.values())]
                if len(value) <= 3 and rich:
                    # A table flattens a nested row to JSON. `results[0].admet_classical.backend` is exactly the
                    # field that must not become a truncated string, so a short list of rich records is drawn in
                    # depth instead.
                    for i, v in enumerate(value):
                        self.run(v, f"{label}[{i}]" if label else f"[{i}]",
                                 f"{path}[{i}]" if path else f"[{i}]", depth + 1)
                    return
                self.blocks += _series_blocks(value, label or "rows")
                self.blocks += _table(value, label or "rows")
                return
            if all(_is_scalar(x) for x in value):
                # Un vector de numeros se DIBUJA; solo los cortos se escriben en una fila.
                #
                # Hasta el 2026-11-25 todo iba a `", ".join(str(x))`, y el dueño veia esto en su
                # propia aplicacion:
                #
                #   QGR VQE GPU · optimal params: 0.7350292869745088, 0.386621827886697,
                #   0.07883999720562514, 0.5224652027914818, 0.22321968874899173, 1.108...
                #
                # Veinte flotantes a doble precision en una frase no se leen: se saltan. Una curva de
                # indice contra valor dice en un golpe de vista lo que la frase esconde — si los
                # parametros estan cerca de cero, si uno se escapa, si el optimizador se movio.
                #
                # Los valores van COMPLETOS en `points`: redondear aqui seria cambiar lo que el
                # resultado dice, y el redondeo de pantalla es cosa de quien dibuja.
                numeros = [x for x in value if _numeric(x)]
                if len(value) >= _MIN_PUNTOS_PARA_CURVA and len(numeros) == len(value):
                    self.blocks.append({
                        "type": "series", "x_label": "index",
                        "y_label": _humano(label) if _parece_ruta(label) else (label or "value"),
                        "points": [[i, float(x)] for i, x in enumerate(value[:MAX_SERIES_POINTS])],
                    })
                    if len(value) > MAX_SERIES_POINTS:
                        self.blocks.append(_cut(label or "the list", len(value) - MAX_SERIES_POINTS,
                                                len(value), MAX_SERIES_POINTS, "points"))
                    return
                kept = value[:MAX_SCALARS_IN_A_LIST]
                self._row(label, ", ".join("" if x is None else str(x) for x in kept), None, parent=None)
                if len(value) > len(kept):
                    self.blocks.append(_cut(label or "the list", len(value) - len(kept), len(value),
                                            MAX_SCALARS_IN_A_LIST, "entries"))
                return
            for i, v in enumerate(value[:MAX_TABLE_ROWS]):
                self.run(v, f"{label}[{i}]", f"{path}[{i}]", depth + 1)
            if len(value) > MAX_TABLE_ROWS:
                self.blocks.append(_cut(label or "the list", len(value) - MAX_TABLE_ROWS, len(value),
                                        MAX_TABLE_ROWS, "entries"))
            return
        self.blocks.append(_text_block(_short_json(value), label))

    def _row(self, label: str, value: Any, wrapper: Any, parent: dict | None) -> None:
        why = _honest_absent(value)
        if why is not None:
            self.gone.append({"type": "absent", "what": _humano(label) or "payload", "why": why,
                              **({"path": label} if label else {})})
            return
        if isinstance(value, str) and len(value) > 200:
            self.blocks.append(_text_block(value, label))     # a structure file is not a fact
            return
        if len(self.rows) >= MAX_FACTS:
            self.dropped_rows += 1
            return
        # La etiqueta que se LEE es humana; la ruta exacta viaja en `path`. Antes la fila decia
        # `domain_scores.activity` y, sin ruta, el literal "value".
        row: dict = {"label": _humano(label) or "Value", "value": value}
        if label:
            row["path"] = label
        unit = _unit_for(label, wrapper if wrapper is not None else value, parent)
        if unit:
            row["unit"] = unit
        note = _note_for(wrapper)
        if note:
            row["note"] = note
        self.rows.append(row)

    # Las frases que escribe `_honest_absent` cuando NADIE dio una razon. Son un conjunto cerrado, y distinguen
    # las dos ausencias que no se leen igual: la que BioQL explica ("no validated per-molecule dose model") y la
    # que solo constata un hueco ("null in the payload").
    _MUDAS = ("with no reason given", "the payload holds an empty list", "the payload holds an empty object",
              "not a number in the payload")

    @classmethod
    def _muda(cls, why: str) -> bool:
        w = str(why or "")
        return any(m in w for m in cls._MUDAS)

    def _absences(self) -> list[dict]:
        """Las ausencias, legibles.

        Una corrida real de peptido (PD-L1, 47507341-379) daba **147 bloques de ausencia** en una sola tarjeta,
        casi todos "null in the payload, with no reason given". Eso no son 147 hechos: es un hecho sobre el
        resultado, repetido 147 veces, y entierra los cuatro que si dicen algo.

        Asi que se separan. Lo que BioQL EXPLICA sale entero, una linea cada uno -- son las frases que un
        cientifico necesita leer antes que el numero de al lado. Lo que solo constata un hueco se agrupa por su
        rama y se cuenta, con los nombres de las hojas dentro. Nada se pierde: cambia el nivel de agregacion,
        no el contenido.
        """
        dichas = [g for g in self.gone if not self._muda(g.get("why", ""))]
        mudas = [g for g in self.gone if self._muda(g.get("why", ""))]
        out: list[dict] = []

        # Por RAZON, no por campo. BioQL repite el mismo bloque bajo seis nombres -- `clinical_trial`,
        # `clinical_trials`, `best_candidate.clinical_trial`, `best_candidate.analyses.clinical_trial`,
        # `best_candidate_full`... -- asi que "clinical probability-of-success not predicted here (no validated
        # per-molecule dose model)" salia TREINTA veces en una sola tarjeta. Es un hecho sobre la corrida, no
        # treinta. Se dice una vez, con cuantos campos cayeron por el y unos cuantos nombres.
        # Se agrupa por razon, pero la RUTA viaja con el campo: agrupar no es motivo para perder la
        # procedencia. Cuando la razon la causa un solo campo, su ruta exacta sigue en el bloque; con
        # varios, los nombres ya los lista `what` y no hay una ruta unica que poner.
        porque: dict[str, list[tuple[str, str | None]]] = {}
        for g in dichas:
            porque.setdefault(str(g.get("why", "")), []).append(
                (str(g.get("what") or "payload"), g.get("path")))
        for why, campos in list(porque.items())[:MAX_FACTS]:
            if len(campos) == 1:
                nombre, ruta = campos[0]
                out.append({"type": "absent", "what": nombre, "why": why,
                            **({"path": ruta} if ruta else {})})
            else:
                nombres = [n for n, _ in campos]
                out.append({"type": "absent",
                            "what": f"{len(nombres)} field(s): " + ", ".join(nombres[:3])
                                    + (" …" if len(nombres) > 3 else ""),
                            "why": why})
        if len(porque) > MAX_FACTS:
            out.append(_cut("the absent fields", len(porque) - MAX_FACTS, len(porque), MAX_FACTS, "reasons"))

        # Agrupar sólo cuando son muchas. En un ADMET de doce endpoints cada hueco importa POR SU NOMBRE: quien
        # lee quiere saber que `ld50_zhu` salió nulo, no que "1 campo vacío en algún sitio". El muro aparece en
        # los pipelines grandes, y es ahí y sólo ahí donde se resume.
        if len(mudas) <= self.BARE_ONE_BY_ONE:
            return out + mudas

        # Se agrupa por la RUTA, no por la etiqueta de pantalla. La etiqueta es humana desde el
        # 2026-11-25 ("A · campo 0") y no tiene puntos que partir: hacerlo sobre ella metia los
        # cuarenta huecos en un solo grupo llamado "el resultado" y devolvia los nombres
        # desfigurados ("campo 0" por "campo_0"), que es justo lo que este bloque existe para no
        # perder — quien lee quiere el nombre del campo que salio vacio.
        grupos: dict[str, list[str]] = {}
        for g in mudas:
            ruta = str(g.get("path") or g.get("what") or "payload")
            rama, _, hoja = ruta.rpartition(".")
            grupos.setdefault(rama or "the result", []).append(hoja or ruta)
        for rama, hojas in list(grupos.items())[:8]:
            # El nombre de la rama tambien se lee: "en validations.metabolic_route" era la ultima
            # ruta cruda que quedaba en pantalla tras el cambio del 2026-11-25.
            rama_etq = _humano(rama) if _parece_ruta(rama) else rama
            out.append({"type": "absent",
                        "what": f"{len(hojas)} empty field(s) in {rama_etq or rama}",
                        "path": rama,
                        "why": "no value and no reason in the result: " + ", ".join(hojas[:10])
                               + (f" and {len(hojas) - 10} more" if len(hojas) > 10 else "")})
        if len(grupos) > 8:
            otras = sum(len(v) for v in list(grupos.values())[8:])
            out.append({"type": "text",
                        "text": f"{otras} more empty field(s), in {len(grupos) - 8} branch(es) not listed"})
        return out

    def out(self) -> list[dict]:
        out: list[dict] = []
        if self.rows:
            # CON etiqueta. Este es el bloque de lo que ningun detector reclamo,
            # y salia sin titulo: quien lo lee no sabe de que habla ni de donde
            # sale, asi que parece un resto pegado al final en vez de parte del
            # resultado. Cada fila SI lleva su ruta, que es la procedencia; lo
            # que faltaba era decir que son todas juntas.
            #
            # No se esconden: un detector que no conoce una clave es un hueco de
            # la tarjeta, no una razon para tirar el dato. El usuario lo dijo de
            # otra manera -- "no me gustan asi sueltos" -- y la respuesta no es
            # quitarlos, es nombrarlos.
            out.append({"type": "facts", "label": "Other values in this result",
                        "rows": self.rows})
        out += self.blocks
        out += self._absences()
        if self.copies:
            muestra = "; ".join(f"{a} = {b}" for a, b in self.copies[:6])
            out.append({"type": "text",
                        "text": f"{len(self.copies)} branch(es) of the result are a verbatim copy of another and are "
                                f"drawn once: {muestra}"
                                + (f"; and {len(self.copies) - 6} more" if len(self.copies) > 6 else "")})
        if self.dropped_rows:
            out.append(_cut("this payload", self.dropped_rows, self.dropped_rows + len(self.rows), MAX_FACTS,
                            "facts"))
        if self.deeper:
            out.append({"type": "text", "text": f"{self.deeper} branch(es) deeper than {MAX_DEPTH} levels are shown "
                                                f"as JSON rather than drawn field by field."})
        return out


# --------------------------------------------------------------------------- shape detectors
def _dict_at(payload: Any, path: str | None, value: Any) -> dict | None:
    return value if isinstance(value, dict) else None


def _molecule_blocks(payload: Any, consumed: set[str]) -> list[dict]:
    """A 2D depiction and a 3D structure, each only where the payload states the format it really is."""
    out: list[dict] = []
    b64_path, b64 = _first(payload, *IMAGE_KEYS)
    smiles_path, smiles = _first(payload, "smiles", "canonical_smiles")
    if isinstance(b64, str) and b64.strip():
        parent = _parent_of(payload, b64_path or "")
        fmt = parent.get("format") or parent.get("image_format") if isinstance(parent, dict) else None
        name = str(fmt).strip().lower() if isinstance(fmt, str) else ""
        if "chart" in (b64_path or "").lower():
            # `visualization.charts[].image_base64` is a plot, not a depiction of the molecule. It used to be
            # refused for want of a block type — but BioQL has ALREADY drawn this chart, and throwing away the
            # engine's own picture to redraw a worse one from the numbers would be the card preferring itself to
            # the engine. It gets its own block, and `molecule2d` stays what it says it is.
            consumed.add(b64_path)
        elif name in ("png", "image/png") or b64.startswith("data:image/png"):
            block: dict = {"type": "molecule2d", "png_base64": b64}
            if isinstance(smiles, str) and smiles.strip():
                block["smiles"] = smiles.strip()
            out.append(block)
            consumed.add(b64_path)
        else:
            out.append({"type": "absent", "what": "molecule2d",
                        "why": f"the payload carries an image the card cannot claim is a PNG: the sibling of "
                               f"{b64_path} states format {fmt!r}"})
            out.append({"type": "facts", "rows": [{"label": f"{b64_path} (base64 characters)", "value": len(b64)}]})
            consumed.add(b64_path)
    if not any(b.get("type") == "molecule2d" for b in out) and isinstance(smiles, str) and smiles.strip():
        out.append({"type": "molecule2d", "smiles": smiles.strip()})

    out += _structure_blocks(payload, consumed)
    if smiles_path and any(b.get("type") in ("molecule2d", "molecule3d") for b in out):
        consumed.add(smiles_path)
    return out


def _struct_parts(payload: Any) -> list[tuple[str, str, str, str]]:
    """Every 3D structure in the payload as (path, role, format, text), shallowest first.

    The format comes from the key — `ligand_sdf` is SDF because BioQL named it so — and the text is then CHECKED
    against that format. A key and its contents that disagree are not guessed between: the caller refuses the pair
    and says which key and which format, because a mislabelled structure handed to a viewer is drawn wrong rather
    than not drawn.
    """
    found: list[tuple[int, str, str, str, str]] = []
    seen: set[str] = set()
    # BioQL sometimes hands the viewer its own embed: `visualization.molecular.embed_3dmol` is
    # `{data: "<pdb text>", format: "pdb", style: "cartoon"}` — measured on job 10620ccd-07b. There the format is
    # a SIBLING and not the key, which is the one place this module reads it from anywhere but the key, because
    # BioQL stated it right there.
    for path, value in _walk(payload):
        if not isinstance(value, dict):
            continue
        data, fmt = value.get("data"), value.get("format")
        if isinstance(data, str) and data.strip() and isinstance(fmt, str) \
                and fmt.strip().lower() in STRUCT_MARK:
            role = "protein" if fmt.strip().lower() in ("pdb", "cif") else "molecule"
            found.append((path.count(".") + path.count("["), f"{path}.data", role, fmt.strip().lower(), data))
            seen.add(f"{path}.data")
    for path, value in _walk(payload):
        if not isinstance(value, str) or not value.strip() or path in seen:
            continue
        key = _leaf_key(path)
        for name, fmt, role in STRUCT_KEYS:
            if key != name:
                continue
            seen.add(path)
            found.append((path.count(".") + path.count("["), path, role, fmt, value))
            break
    found.sort(key=lambda r: r[0])
    return [(p, role, fmt, text) for _, p, role, fmt, text in found]



# Una imagen se reconoce por lo que ES, no por como la llamaron. `IMAGE_KEYS` nombra tres claves y BioQL emite
# muchas mas: medido el 2026-11-24 sobre una corrida real de peptidos, `structure_png_b64` (39 220 caracteres de
# PNG en base64) y `structure_svg` (3 461 de SVG) salian VOLCADOS COMO TEXTO en la tarjeta, uno por candidato.
# Eso es la mayor parte de lo que el dueño llamaba "se ve muy JSON": no eran datos, era una foto escrita en
# letras. Un PNG en base64 empieza siempre por la cabecera `\x89PNG`, que en base64 es `iVBORw0KGgo`; un SVG
# lleva su propia etiqueta. Las dos son comprobaciones sobre el CONTENIDO y no aciertan por casualidad.
PNG_B64_HEAD = "iVBORw0KGgo"
MAX_PICTURES = 8


def _picture_blocks(payload: Any, consumed: set[str]) -> list[dict]:
    """Toda imagen del resultado, dibujada en vez de escrita.

    Devuelve `chart_image` para los PNG y `molecule2d` para los SVG, que son los dos bloques que la ventana ya
    sabe pintar. No renombra nada: el titulo sale de la rama donde estaba.
    """
    out: list[dict] = []
    for path, value in _walk(payload):
        if len(out) >= MAX_PICTURES:
            break
        if not isinstance(value, str) or len(value) < 64 or path in consumed:
            continue
        txt = value.strip()
        hoja = path.rsplit(".", 1)[-1].split("[")[0]
        if txt.startswith("data:image/"):
            out.append({"type": "chart_image", "png_base64": txt, "title": hoja.replace("_", " ")})
            consumed.add(path)
        elif txt.startswith(PNG_B64_HEAD):
            out.append({"type": "chart_image", "png_base64": txt, "title": hoja.replace("_", " ")})
            consumed.add(path)
        elif "<svg" in txt[:400] and "</svg>" in txt[-400:]:
            # Por `chart_image` y NO por `molecule2d`: ese bloque solo admite PNG, y se niega a proposito a
            # llamar PNG a lo que no lo es (`_molecule_blocks`: "the card cannot claim is a PNG"). Un SVG se
            # dibuja igual de bien y se declara como lo que es.
            out.append({"type": "chart_image", "svg": txt, "title": hoja.replace("_", " ")})
            consumed.add(path)
    return out


def _chart_blocks(payload: Any, consumed: set[str]) -> list[dict]:
    """The charts BioQL drew itself. `visualization.charts[]` is `{title, image_base64, png_url}` — measured on a
    real result (job 10620ccd-07b: "Candidate Ranking" and one more) — and this carries them as the engine made
    them. The title is BioQL's; nothing here renames a plot."""
    out: list[dict] = []
    for path, value in _walk(payload):
        if not isinstance(value, dict):
            continue
        b64 = value.get("image_base64") or value.get("png_base64")
        if not isinstance(b64, str) or not b64.strip():
            continue
        if "chart" not in path.lower() and "chart" not in str(value.get("title", "")).lower():
            continue
        block = {"type": "chart_image", "png_base64": b64}
        if isinstance(value.get("title"), str):
            block["title"] = value["title"]
        url = value.get("png_url") or value.get("url")
        if isinstance(url, str) and SAME_ORIGIN_PATH.match(url):
            block["url"] = url
        out.append(block)
        consumed.add(path)
        for k in ("image_base64", "png_base64", "png_url", "url", "title"):
            consumed.add(f"{path}.{k}")
        if len(out) >= 8:
            break
    return out


# A word that states how something came out. Only these: a status this module cannot read is left as a fact, not
# coloured in by guessing which way it leans.
STATUS_GOOD = ("pass", "passed", "ok", "success", "go", "clean", "complete", "completed")
STATUS_BAD = ("fail", "failed", "error", "no-go", "no_go", "blocked", "contradicted", "rejected")


def _status_blocks(payload: Any, consumed: set[str]) -> list[dict]:
    """A verdict BioQL wrote, with its counters. `consistency_audit` answers
    `{status: "pass", n_issues: 0, n_critical: 0, issues: []}` and `visualization.card` answers `{verdict: "GO"}`;
    both are a sentence about the whole run, and both read as a line of facts among two hundred others."""
    out: list[dict] = []
    for path, value in _walk(payload):
        if not isinstance(value, dict):
            continue
        word = value.get("status") if isinstance(value.get("status"), str) else value.get("verdict")
        if not isinstance(word, str) or not word.strip():
            continue
        low = word.strip().lower()
        tone = "good" if low in STATUS_GOOD else "bad" if low in STATUS_BAD else "plain"
        counts = {k: v for k, v in value.items()
                  if k.startswith("n_") and isinstance(v, int) and not isinstance(v, bool)}
        issues = value.get("issues")
        # `where` dice DE DONDE sale el veredicto, y por eso se humaniza sin perder la ruta: sin
        # eso, la linea decia "geneformer_xcheck" y se leia como una clave de JSON.
        # Un veredicto SIN ruta es el de la corrida entera, y ponerle "result" dejaba la linea en
        # "completed · result", que no informa de nada: la tarjeta ya se titula con lo que es. Se nombra lo
        # que de verdad terminó.
        donde = (_humano(path) if path and _parece_ruta(path) else path) or "the run"
        block: dict = {"type": "status", "word": word.strip(), "tone": tone, "where": donde}
        if path:
            block["path"] = path
        if counts:
            block["counts"] = counts
        if isinstance(issues, list):
            block["issues"] = [str(i)[:200] for i in issues[:12]]
            block["issues_total"] = len(issues)
        # BioQL repite el mismo veredicto bajo dos ramas (`geneformer_xcheck` y su copia), y el
        # 2026-11-25 salian DOS lineas identicas "DISCORDANT … FLAG for review" seguidas. Un
        # veredicto repetido no es dos veredictos; se dice una vez, y la rama que lo nombra primero
        # es la que se queda.
        if any(b.get("word") == block["word"] and b.get("counts") == block.get("counts")
               and b.get("issues") == block.get("issues") for b in out):
            consumed.add(f"{path}.status" if "status" in value else f"{path}.verdict")
            continue
        out.append(block)
        consumed.add(f"{path}.status" if "status" in value else f"{path}.verdict")
        for k in counts:
            consumed.add(f"{path}.{k}")
        if len(out) >= 4:
            break
    return out


def _gates_blocks(payload: Any, consumed: set[str]) -> list[dict]:
    """A gate and the reason BioQL gave for it. `qdiffvision.capability_gates` pairs every flag with its own
    `reason_<flag>` — `learned_se3_diffusion: true` next to "validated graph-specific checkpoint; fixed topology
    only". Drawn as a bare true/false it loses exactly the half that says what the claim is worth."""
    out: list[dict] = []
    for path, value in _walk(payload):
        if not isinstance(value, dict):
            continue
        flags = {k: v for k, v in value.items() if isinstance(v, bool)}
        reasons = {k[len("reason_"):]: v for k, v in value.items()
                   if k.startswith("reason_") and isinstance(v, str)}
        paired = [k for k in flags if k in reasons]
        if len(flags) < 2 or not paired:
            continue
        rows = []
        for k, v in flags.items():
            row = {"label": k, "open": bool(v)}
            why = reasons.get(k)
            if isinstance(why, str) and why.strip():
                row["why"] = why.strip()[:300]
            rows.append(row)
            consumed.add(f"{path}.{k}")
            consumed.add(f"{path}.reason_{k}")
        out.append({"type": "gates", "rows": rows, "where": path})
        if len(out) >= 3:
            break
    return out

# Cuánto se puede creer el plegado que se acaba de dibujar. BioQL lo dice y hasta ahora no se veía.
#
# Medido en las corridas reales de esta máquina: `.structure_3d` es
# `{method, sequence, length_aa, plddt, pdb, boltz2_crosscheck, payload_pdb_esmfold, display_note}` — es decir, la
# confianza es HERMANA del texto de la estructura — y los nodos `protenix_structure` traen `plddt`, `ptm` e `iptm`
# sueltos y repetidos dentro de un `confidence`. Un payload de los grandes tiene 175 de estos escalares.
#
# Importa porque un pLDDT de 75 no es un detalle de catálogo: el esqueleto está bien y los bucles y las cadenas
# laterales no, así que un acople dentro de un bucle de esa estructura no quiere decir nada. Quien mira una
# proteína dibujada necesita ese número AL LADO, no en la fila 180.
#
# Las bandas son las publicadas, no unas inventadas aquí: pLDDT 90/70/50 es la escala de AlphaFold DB, e ipTM
# 0,8/0,6 la de AlphaFold-Multimer. La palabra describe la banda; no dice nada de esta molécula en concreto.
CONF_KEYS = {"plddt": "pLDDT", "mean_plddt": "pLDDT", "plddt_mean": "pLDDT",
             "ptm": "pTM", "ptm_score": "pTM", "iptm": "ipTM", "iptm_score": "ipTM"}


def _conf_band(kind: str, v: float) -> tuple[str, str] | None:
    """(palabra, tono) para un valor en su escala, o None cuando la escala no está clara.

    El `None` es la regla de los tres estados aplicada a una escala: un `plddt` de 0,75 puede ser 0,75 sobre 1
    (bueno) o 0,75 sobre 100 (catastrófico) y el payload no lo dice. Entonces se enseña el número desnudo, que es
    el dato, y no una palabra que puede estar del revés.
    """
    if kind == "pLDDT":
        if v <= 1.0:
            return None                                   # escala ambigua: 0-1 o un 0,75 sobre 100
        if v >= 90:
            return "very high", "clean"
        if v >= 70:
            # Verde sólo por encima de 90. Entre 70 y 90 AlphaFold dice "confident", que significa esqueleto
            # correcto y bucles y cadenas laterales no: un acople en un bucle de aquí no quiere decir nada, así
            # que la ventana no lo pinta de verde.
            return "high in the backbone only", "neutral"
        if v >= 50:
            return "low: loops not reliable", "concerns"
        return "not reliable", "bad"
    if kind == "ipTM":
        if v > 1.0:
            return None
        if v >= 0.8:
            return "interface reliable", "clean"
        if v >= 0.6:
            return "interface uncertain", "concerns"
        return "interface probably wrong", "bad"
    if kind == "pTM":
        if v > 1.0:
            return None
        return ("global fold correct", "clean") if v >= 0.5 else ("global fold doubtful", "concerns")
    return None


def _confidence_of(payload: Any, stem: str, consumed: set[str]) -> list[dict]:
    """Lo que el payload dice sobre la estructura de `stem`: hermana directa, o dentro de su `confidence`.

    Las dos rutas no se escriben igual y eso ya ha costado tiempo en este fichero: `_walk` (y por tanto
    `consumed`) numera las listas como `candidates[0].x`, y `_at` las lee como `candidates.0.x`. Se marca
    consumida la primera y se busca por la segunda.
    """
    if not stem:
        # La estructura cuelga de la raíz, así que no tiene hermanas: un `iptm` suelto en el primer nivel del
        # payload está en el mismo sitio, no es SOBRE ella. Medido: en la corrida 9a261d5c el `mol_3d` de la raíz
        # se habría llevado un ipTM de 0,566 que es de un complejo de proteína — una etiqueta del revés.
        return []
    out: list[dict] = []
    vistos: set[str] = set()
    for sufijo in ("", ".confidence"):
        for clave, kind in CONF_KEYS.items():
            ruta = f"{stem}{sufijo}.{clave}" if stem else f"{clave}"
            v = _at(payload, ruta.replace("[", ".").replace("]", ""))
            if not isinstance(v, (int, float)) or isinstance(v, bool) or kind in vistos:
                continue
            vistos.add(kind)
            consumed.add(ruta)
            d: dict = {"kind": kind, "value": float(v), "where": ruta}
            banda = _conf_band(kind, float(v))
            if banda:
                d["word"], d["tone"] = banda
            out.append(d)
    return out


def _structure_blocks(payload: Any, consumed: set[str]) -> list[dict]:
    """Las estructuras 3D del resultado, hasta `MAX_STRUCTURES`. Cada una entera: un ligando y la proteina en la
    que se mete son UNA foto, que es lo que recibe el visor de BioQL.

    Hasta el 2026-11-24 se dibujaba UNA y las demas se resumian en una frase — "9 further structure(s) in this
    result are not drawn, one card carries one". En una corrida de peptidos esas nueve son el ligando, el
    complejo plegado y la pose de cada candidato: justo lo que se quiere mirar. Una frase que las cuenta no es
    una visualizacion.

    El tope real sigue siendo el tamano (`MAX_STRUCT_BYTES`), compartido entre todas: una tarjeta no se vuelve
    pesada por dibujar tres en vez de una, porque el presupuesto de bytes es el mismo.

    Nunca se corta: una estructura a la que le faltan lineas es otra molecula, asi que una parte demasiado grande
    se nombra con su tamano y se deja fuera ENTERA, y el resto viaja.
    """
    parts = _struct_parts(payload)
    if not parts:
        return []

    # Agrupadas por su rama, en el orden en que aparecen: `[0].mol_3d` y `[1].mol_3d` son dos estructuras
    # distintas, mientras `mol_3d.ligand_sdf` y `mol_3d.protein_pdb` son dos partes de la misma.
    orden: list[str] = []
    por_rama: dict[str, list] = {}
    for path, role, fmt, text in parts:
        rama = path.rsplit(".", 1)[0] if "." in path else ""
        if rama not in por_rama:
            por_rama[rama] = []
            orden.append(rama)
        por_rama[rama].append((path, role, fmt, text))

    dibujos: list[dict] = []
    avisos: list[dict] = []
    hechas: list[str] = []
    total = 0
    for rama in orden[:MAX_STRUCTURES]:
        carried: list[dict] = []
        for path, role, fmt, text in por_rama[rama]:
            consumed.add(path)
            mark = STRUCT_MARK.get(fmt)
            if mark is not None and not mark.search(text):
                avisos.append({"type": "absent", "what": f"molecule3d ({role})",
                               "why": f"{path} is named {fmt} and its text does not read as {fmt}; the card will "
                                      f"not hand a viewer a structure under a format the payload contradicts"})
                continue
            if total + len(text) > MAX_STRUCT_BYTES:
                avisos.append({"type": "absent", "what": f"molecule3d ({role})",
                               "why": f"{path} is {len(text)} bytes and the card carries at most "
                                      f"{MAX_STRUCT_BYTES} across every structure; a structure is never cut, so "
                                      f"this part is left out whole"})
                continue
            total += len(text)
            rol = _rol_por_contenido(role, fmt, text)
            carried.append({"role": rol, "format": fmt, "data": text, "path": path, "bytes": len(text)})
        if not carried:
            continue
        # La etiqueta: el NOMBRE de la cosa si lo trae, y solo si no, su ruta.
        # Una etiqueta como `rna_3d.elements[0]` es la ruta del dato, no el
        # nombre del objeto: dice donde estaba guardado, no que es. Con varias
        # estructuras en la misma tarjeta, ademas, no se distinguen entre si.
        humano = _at(payload, rama.replace("[", ".").replace("]", "")) if rama else None
        nombre = ""
        if isinstance(humano, dict):
            for k in ("name", "label", "element_name", "region", "title", "id"):
                v = humano.get(k)
                if isinstance(v, str) and v.strip():
                    nombre = v.strip()[:60]
                    break
        block: dict = {"type": "molecule3d", "parts": carried,
                       "label": nombre or rama or por_rama[rama][0][0]}
        # pLDDT, pTM e ipTM son metricas de un PLEGADO. Una tabla de SDF no se pliega, asi que solo se buscan
        # cuando lo que se dibuja incluye una macromolecula (el formato lo dice: pdb o cif).
        macro = any(c["format"] in ("pdb", "cif") for c in carried)
        conf = _confidence_of(payload, rama, consumed) if macro else []
        if conf:
            block["confidence"] = conf
        only = [c for c in carried if c["format"] == "sdf"]
        if len(carried) == 1 and only:
            block["sdf"] = only[0]["data"]          # the one-SDF shape this block had before it carried parts
        dibujos.append(block)
        hechas.append(rama)

    # La pose SIN la proteina en la que se mete no es un acople: es una molecula flotando en negro.
    #
    # Medido con el docking real de 1M17: la respuesta trae `best_pose_pdbqt` y `pdb_id: "1M17"`, y NINGUN
    # receptor. Un identificador de PDB no es una estructura, y esta ventana no puede ir a buscarlo fuera
    # (su CSP es `connect-src 'self'`). Pero BioQL SI lo tiene: `/api/render/docking_complex` devuelve, con
    # solo el `pdb_id`, los 252 720 caracteres de la proteina, el ligando en SDF y el sitio de union —ruta
    # `local`, 0,2 s, sin aprobacion ni gasto—. La tarjeta no se lo pedia nunca.
    #
    # Asi que cuando hay con que pedirlo y falta la proteina, el bloque lo DICE y la ventana pone el boton.
    # No se pide aqui: construir una tarjeta no puede llamar a nadie, o mirar un resultado guardado escribiria
    # lineas nuevas en el registro firmado.
    if dibujos and not any(c["role"] in ("protein", "complex", "pocket")
                           for b in dibujos for c in b.get("parts", [])):
        _, pdb_id = _first(payload, "pdb_id", "pdb", "target_pdb")
        _, smiles = _first(payload, "smiles", "canonical_smiles")
        if isinstance(pdb_id, str) and re.fullmatch(r"[0-9A-Za-z]{4}", pdb_id.strip()) \
                and isinstance(smiles, str) and smiles.strip():
            _, afinidad = _first(payload, "vina_score_kcal", "binding_affinity", "affinity_kcal_mol")
            oferta = {"pdb_id": pdb_id.strip().upper(), "smiles": smiles.strip()}
            if isinstance(afinidad, (int, float)):
                oferta["affinity"] = float(afinidad)
            # El nombre de la diana NO se adivina. `_first(payload, "target")` cogio `FOXA2` de la
            # columna `target` de la tabla de aristas de la GRN: un nombre sacado de otra cosa es peor que
            # ninguno, porque se lee como si alguien lo hubiera dicho. BioQL solo necesita el `pdb_id`.
            dibujos[0]["receptor_offer"] = oferta

    resto = [r for r in orden if r not in hechas]
    if resto:
        avisos.append({"type": "text",
                       "text": f"{len(resto)} further structure(s) in this result are not drawn; this card draws "
                               f"up to {MAX_STRUCTURES}: " + ", ".join(sorted(resto)[:6])})
    return dibujos + avisos


# The eight axes of BioQL's own ADMET radar, in its own order, read off `ADMETRadarChart.tsx`'s `radar_summary`
# branch. The key is BioQL's; the label is the one its chart shows.
RADAR_AXES: tuple[tuple[str, str], ...] = (
    ("absorption", "Absorption"), ("distribution", "Distribution"), ("metabolism", "Metabolism"),
    ("excretion", "Excretion"), ("safety", "Safety"), ("drug_likeness", "Drug-likeness"),
    ("solubility", "Solubility"), ("selectivity", "Selectivity"),
)


def _radar_blocks(payload: Any, consumed: set[str]) -> list[dict]:
    """BioQL's ADMET radar, from the numbers BioQL computed and from nothing else.

    `ADMETRadarChart.tsx` clamps each score into 0..1 and that clamp is copied. What is NOT copied is its fallback:
    an axis BioQL did not state is drawn as a spoke with no vertex and named in an `absent` block, never as the
    0.5 that component uses, because a radar is read as an assessment and a shape made of defaults is the
    plausible-value-instead-of-stopping defect in a picture.
    """
    path, summary = _first(payload, "radar_summary")
    if not isinstance(summary, dict):
        return []
    consumed.add(path)
    axes: list[dict] = []
    missing: list[str] = []
    for key, label in RADAR_AXES:
        v = summary.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            axes.append({"label": label, "value": None,
                         "why": f"{path}.{key} is not a number BioQL stated"})
            missing.append(label)
            continue
        axes.append({"label": label, "value": min(1.0, max(0.0, float(v)))})
    out: list[dict] = [{"type": "radar", "axes": axes, "source": path, "max": 1}]
    if missing:
        out.append({"type": "absent", "what": "radar axes",
                    "why": f"{', '.join(missing)} — {path} does not state them, and an axis drawn at a value this "
                           f"window chose would be a measurement nobody made"})
    return out


def _md_ensemble_blocks(payload: Any, consumed: set[str]) -> list[dict]:
    """La MD corta de BioQL (`openmm_md_engine.run_short_md_trajectory`): NO devuelve coordenadas.

    Se busco una trayectoria que reproducir y no la hay. Lo que la funcion devuelve es `per_frame_dg_kcal` — una
    MM-GBSA por fotograma — con su media, su desviacion y el reparto por replicas. Asi que no se dibuja una
    pelicula: se dibuja lo unico que esos numeros pueden contestar, que es **si convergio**.

    Y una cosa que no se puede dibujar mal. Los fotogramas vienen de REPLICAS INDEPENDIENTES (`replica_detail`),
    no de una trayectoria seguida: unirlos en una sola linea de tiempo diria que la simulacion avanzo 30 ps cuando
    fueron tres de 10 ps que ni se conocen. El eje es el numero de fotograma, las fronteras entre replicas van
    marcadas, y la media corriente — que es la señal de convergencia de verdad — va encima.

    El descargo de responsabilidad del motor viaja con el bloque, visible. Dice que esto NO es un resultado de
    energia libre convergido y que la desviacion es una cota inferior honesta, no una barra de error completa.
    Eso es exactamente lo que alguien que mira una media bonita necesita leer en el mismo sitio.
    """
    holders = _dicts_with(payload, "per_frame_dg_kcal")
    out: list[dict] = []
    for path, holder in holders:
        raw = holder.get("per_frame_dg_kcal")
        if not isinstance(raw, list) or not raw:
            continue
        here = f"{path}.per_frame_dg_kcal" if path else "per_frame_dg_kcal"
        dgs = [float(v) for v in raw if _numeric(v) and not _bad_number(v)]
        dropped = len(raw) - len(dgs)
        if len(dgs) < 2:
            out.append({"type": "absent", "what": here,
                        "why": f"{len(dgs)} usable frame(s) of {len(raw)}: two are needed before anything "
                               f"can be said about convergence"})
            consumed.add(here)
            continue
        run, acc = [], 0.0
        for i, v in enumerate(dgs):
            acc += v
            run.append(round(acc / (i + 1), 3))
        reps = holder.get("replica_detail")
        bounds, seen = [], 0
        if isinstance(reps, list):
            for r in reps[:-1]:
                n = r.get("n_frames") if isinstance(r, dict) else None
                if isinstance(n, int) and n > 0:
                    seen += n
                    if 0 < seen < len(dgs):
                        bounds.append(seen)
        block = {
            "type": "converge", "source": here, "unit": "kcal/mol",
            "points": [[i, round(v, 3)] for i, v in enumerate(dgs)],
            "running": [[i, v] for i, v in enumerate(run)],
            "boundaries": bounds,
            "x_label": "frame",
            "y_label": holder.get("method") or "MM-GBSA ΔG",
        }
        for key in ("dg_mean_kcal", "dg_std_kcal"):
            v = holder.get(key)
            if _numeric(v) and not _bad_number(v):
                block[key.replace("dg_", "").replace("_kcal", "")] = float(v)
        ps = holder.get("frame_interval_ps")
        if _numeric(ps) and not _bad_number(ps):
            block["frame_interval_ps"] = float(ps)
        out.append(block)
        if dropped:
            out.append({"type": "absent", "what": f"{here} (frames with no number)",
                        "why": f"{dropped} de {len(raw)} are not a number and are not drawn: a gap filled "
                               f"with the mean would be a sample nobody took"})
        if bounds:
            out.append(_text_block(
                f"{len(bounds) + 1} independent replicas, not one trajectory followed over "
                f"{len(dgs)} frames: the boundaries are marked and the axis is the frame, not time"))
        if holder.get("stopped_early"):
            out.append({"type": "absent", "what": f"{path or 'the simulation'} (stopped early)",
                        "why": str(holder.get("stop_reason") or "the engine did not say why")[:400]})
        note = holder.get("disclaimer")
        if isinstance(note, str) and note.strip():
            out.append(_text_block(note.strip()[:700], "what this number is NOT"))
        consumed.add(here)
    return out


def _admet_blocks(payload: Any, consumed: set[str]) -> list[dict]:
    """BioQL's ADMET answer: `raw_predictions` is a flat object of TDC endpoints, and a missing endpoint is a null
    (or a `float("nan")`, which `bionics_bridge` writes) that must be DRAWN as absent with its reason."""
    out: list[dict] = []
    holders = _dicts_with(payload, "raw_predictions")
    for path, holder in holders:
        preds = holder.get("raw_predictions")
        if not isinstance(preds, dict) or not preds:
            continue
        label = f"{path}.raw_predictions" if path else "raw_predictions"
        out.append(_text_block(f"{len(preds)} endpoint(s) from {label}"))
        draw = _Draw(set())
        draw.run(preds)
        out += draw.out()
        consumed.add(f"{path}.raw_predictions" if path else "raw_predictions")
    return out


def _catalogue_blocks(payload: Any, consumed: set[str]) -> list[dict]:
    """The motif catalogue: `{categories: {name: [...]}, total_motifs: n}`, and the flat `{motifs: {name: smarts}}`
    the tools panel reads. The entries themselves are drawn, not just counted: a catalogue whose contents are gone
    is a number, not a catalogue."""
    out: list[dict] = []
    cat_path, cats = _first(payload, "categories")
    if isinstance(cats, dict) and cats:
        counts = [[name, len(items) if isinstance(items, (list, dict)) else 1] for name, items in cats.items()]
        out.append({"type": "table", "columns": ["category", "entries"], "rows": counts[:MAX_TABLE_ROWS]})
        if len(counts) > MAX_TABLE_ROWS:
            out.append(_cut("the categories", len(counts) - MAX_TABLE_ROWS, len(counts), MAX_TABLE_ROWS, "rows"))
        flat: list[list] = []
        total = 0
        for name, items in cats.items():
            entries = items if isinstance(items, list) else [items]
            total += len(entries)
            for e in entries:
                if len(flat) >= MAX_TABLE_ROWS:
                    continue
                if isinstance(e, dict):
                    flat.append([name, str(e.get("name") or e.get("id") or _short_json(e, 80)),
                                 str(e.get("smarts") or e.get("smiles") or e.get("pattern") or "")])
                else:
                    flat.append([name, str(e), ""])
        if flat:
            out.append({"type": "table", "columns": ["category", "entry", "pattern"], "rows": flat})
            if total > len(flat):
                out.append(_cut("the catalogue entries", total - len(flat), total, MAX_TABLE_ROWS, "rows"))
        consumed.add(cat_path or "categories")
    mot_path, motifs = _first(payload, "motifs")
    if isinstance(motifs, dict) and motifs:
        rows = [[name, value if isinstance(value, str) else _short_json(value, 120)]
                for name, value in motifs.items()]
        out.append({"type": "table", "columns": ["motif", "pattern"], "rows": rows[:MAX_TABLE_ROWS]})
        if len(rows) > MAX_TABLE_ROWS:
            out.append(_cut("the motifs", len(rows) - MAX_TABLE_ROWS, len(rows), MAX_TABLE_ROWS, "rows"))
        consumed.add(mot_path or "motifs")
    return out


# --------------------------------------------------------------------------- kind and title
def _kind_of(payload: Any) -> str:
    """The card's kind, from the shape alone. Specific before general, and a hit has to be the right TYPE: a
    `scoring: {"admet": 0.3}` weight is a number, not an ADMET result, and reading it as one is how a 12-stage
    pipeline lost its structure to an ADMET card."""
    if not isinstance(payload, dict):
        return "table" if _uniform_objects(payload) else "text"
    def container(*names: str) -> bool:
        _, v = _first(payload, *names)
        return isinstance(v, (dict, list)) and bool(v)
    def present(*names: str) -> bool:
        return _first(payload, *names)[0] is not None
    if container("stages"):
        # Only a real stage structure. BioQL's ADMET envelope carries `pipeline: "ADMET_STANDALONE"` as a NAME, and
        # reading a name as a shape is the very dispatch-by-name this module refuses; the name titles the card.
        return "pipeline"
    if container("raw_predictions", "admet_classical", "admet_quantum", "admet"):
        return "admet"
    if container("categories", "motifs") or present("total_motifs"):
        return "catalogue"
    if container("docking", "poses") or present("binding_affinity_kcal_mol", "binding_affinity_kcal",
                                                "poses_generated"):
        return "docking"
    if container("structure_3d", "complex_structure_3d") or present("pdb_data", "complex_pdb", "plddt", "iptm"):
        return "structure"
    if present(*SDF_KEYS, *IMAGE_KEYS):
        return "molecule"
    if container("candidates", "screening", "hits", "ranked"):
        return "screening"
    if present("job_id", "poll_url") and not present("results", "result"):
        return "job"
    if payload:
        # Structured data with no shape Studio recognises. The blocks say what it is; "table" only states that there
        # is data rather than prose.
        return "table"
    return "text"


def _title_of(payload: Any, kind: str, tool: str | None) -> tuple[str, str | None]:
    """A name for the card, and a subtitle. The tool's name may reach the subtitle and NOTHING else: a tool that
    lies about what it is cannot change a kind or a block. The name is read from a TOP-LEVEL field only, so a card
    is never titled after the first entry of a nested catalogue."""
    label = {"admet": "ADMET", "catalogue": "Catalogue", "docking": "Docking", "structure": "Structure",
             "molecule": "Molecule", "pipeline": "Pipeline", "screening": "Screening", "job": "Job",
             "table": "Result", "text": "Result"}[kind]
    name = None
    if isinstance(payload, dict):
        # `smiles` iba cuarto, asi que un resultado sin `target` se titulaba con la cadena SMILES. Medido en
        # un docking real de erlotinib: el titulo era
        # "Docking · COCCOc1cc2ncnc(Nc3cccc(C#C)c3)c2cc1OCCOC". Nadie lee eso como un nombre, y encima
        # desplazaba al identificador que SI se lee: `pdb_id` 1M17. Ahora el SMILES es el ultimo recurso y,
        # si se usa, se acorta: la cadena entera sigue entera en sus hechos y en la figura.
        for key in ("pipeline", "pipeline_name", "target", "target_name", "pdb_id", "receptor",
                    "compound_name", "ligand_name", "name", "title", "job_id", "smiles"):
            v = payload.get(key)
            if isinstance(v, str) and v.strip():
                name = v.strip()
                if key == "smiles" and len(name) > 24:
                    name = name[:22] + "\u2026"      # acortado: el completo esta en los hechos
                name = name[:80]
                break
    title = f"{label} · {name}" if name else label
    bits = [b for b in (tool.strip() if isinstance(tool, str) and tool.strip() else None,
                        f"{len(payload)} top-level field(s)" if isinstance(payload, dict) else
                        f"{len(payload)} entries" if isinstance(payload, list) else None) if b]
    return title, " · ".join(bits) or None


# --------------------------------------------------------------------------- el orden en que se lee
# Lo que se midio el 2026-11-25 en un docking real (job de erlotinib sobre 1M17), tal como salia la tarjeta:
#
#   4 x <absent>  ->  3 x <status>  ->  <molecule2d>  ->  <facts: box, centro, exhaustiveness>
#   ->  <text: volcado de PDBQT donde vive "VINA RESULT: -9.158">  ->  <table poses>  ->  2 tablas GRN
#   ->  7 x <text>  ->  15 x <absent>  ->  3 notas al pie
#
# El numero que contesta la pregunta —-9,158 kcal/mol, best of 9 poses— estaba dentro de un volcado, en
# el septimo bloque, despues de cuatro ausencias y de los parametros de configuracion. No faltaban datos:
# faltaba jerarquia. Un investigador tiene que encontrar la respuesta, y encontrarla no es su trabajo.
#
# Y las advertencias —"in-silico scaffolding — NOT validated"— estaban mezcladas entre siete parrafos de
# prosa, quince bloques por debajo del numero. Eso no es solo incomodo: una limitacion que se lee despues
# del resultado ya no limita nada.
# El numero que CONTESTA la pregunta, con su unidad y su direccion. Sin esta tabla, la afinidad de un docking
# real (-9,158 kcal/mol) salia dentro de un volcado de PDBQT, en el septimo bloque. El dato estaba: lo que no
# habia era un sitio donde mirarlo.
#
# Es una tabla de PRESENTACION, no de quimica: dice que `vina_score_kcal` se lee en kcal/mol y que mas
# negativo es mejor. No calcula nada y no inventa nada — si ninguna columna encaja, no hay titular.
CABECERAS = (
    #  patron en el nombre        unidad       mejor   que mide
    ("vina_score",                "kcal/mol",  "min",  "docking affinity"),
    ("affinity_kcal",             "kcal/mol",  "min",  "binding affinity"),
    ("binding_affinity_kcal",     "kcal/mol",  "min",  "binding affinity"),
    ("binding_affinity",          "kcal/mol",  "min",  "binding affinity"),
    ("docking_score",             "kcal/mol",  "min",  "docking score"),
    ("delta_g",                   "kcal/mol",  "min",  "binding free energy"),
    ("ddg",                       "kcal/mol",  "min",  "free-energy change"),
    ("ic50_nm",                   "nM",        "min",  "IC50"),
    ("kd_nm",                     "nM",        "min",  "Kd"),
    ("predicted_binding_kd_nm",   "nM",        "min",  "predicted Kd"),
    ("composite_score",           "",          "max",  "composite score"),
    ("plddt",                     "",          "max",  "pLDDT"),
    ("iptm",                      "",          "max",  "ipTM"),
    ("qed",                       "",          "max",  "QED"),
)

_DIRECCION = {"min": "lower is better", "max": "higher is better"}


def _encaja_cabecera(nombre: str):
    n = str(nombre or "").lower()
    for patron, unidad, mejor, que in CABECERAS:
        if patron in n:
            return unidad, mejor, que
    return None


def _cabecera_de(blocks: list[dict]) -> dict | None:
    """El titular, sacado de lo que la tarjeta YA tiene. None si nada encaja: un titular inventado seria peor.

    Se mira primero en las tablas, porque una tabla de poses trae el conjunto entero y "best of 9" es
    informacion; despues en los hechos, por si el numero viene suelto.
    """
    for b in blocks:
        if not isinstance(b, dict) or b.get("type") != "table":
            continue
        cols = b.get("columns") or []
        filas = b.get("rows") or []
        for j, col in enumerate(cols):
            enc = _encaja_cabecera(col)
            if not enc:
                continue
            unidad, mejor, que = enc
            vals = [(i, f[j]) for i, f in enumerate(filas)
                    if isinstance(f, (list, tuple)) and j < len(f) and _numeric(f[j])]
            if not vals:
                continue
            i_mejor, v = (min(vals, key=lambda t: float(t[1])) if mejor == "min"
                          else max(vals, key=lambda t: float(t[1])))
            ruta = b.get("path") or b.get("label") or "tabla"
            return {"type": "headline", "value": float(v), "unit": unidad, "what": que,
                    "direction": _DIRECCION[mejor],
                    "context": (f"best of {len(vals)} in {b.get('label') or 'the table'}"
                                if len(vals) > 1 else f"only value in {b.get('label') or 'the table'}"),
                    "path": f"{ruta}[{i_mejor}].{col}"}
    for b in blocks:
        if not isinstance(b, dict) or b.get("type") != "facts":
            continue
        for r in b.get("rows") or []:
            enc = _encaja_cabecera(r.get("path") or r.get("label"))
            if enc and _numeric(r.get("value")):
                unidad, mejor, que = enc
                return {"type": "headline", "value": float(r["value"]), "unit": unidad, "what": que,
                        "direction": _DIRECCION[mejor], "context": None,
                        "path": r.get("path") or r.get("label")}
    return None


BANDA_DE_LECTURA = {
    # el numero que contesta
    "headline": -1,
    # el veredicto primero: si algo falla, se ve antes que el numero
    "gates": 0, "status": 0, "converge": 0,
    # la evidencia: figuras y tablas, que es lo que se mira
    "molecule3d": 1, "molecule2d": 1, "chart_image": 1, "radar": 1, "series": 1, "gallery": 1, "table": 1,
    # los numeros
    "facts": 2,
    # lo que limita el resultado (se eleva desde la prosa, mas abajo)
    "contributed": 4, "text": 4, "links": 5,
    # y al final, de una sola vez, lo que no habia
    "absent": 6,
}
BANDA_ADVERTENCIA = 3

# Una frase que LIMITA el resultado, no que lo describe. Se detecta por lo que dice, no por el campo del que
# viene, porque BioQL las escribe en notas de campos distintos cada vez.
_LO_QUE_LIMITA = (
    "not validated", "no validado", "not validated", "in-silico scaffolding", "not a ", "no es una",
    "no es un ", "nunca se ha", "sin validar", "unresolvable", "no se pudo", "no measurement",
    "fabricad", "placeholder", "orientativ", "preliminar", "caveat", "aviso:", "no significa",
)


def _limita(b: dict) -> bool:
    txt = " ".join(str(b.get(k) or "") for k in ("text", "label", "note", "what", "why")).lower()
    return any(t in txt for t in _LO_QUE_LIMITA)


def _una_sola_ausencia(ausentes: list[dict]) -> dict:
    """Las 19 ausencias de una tarjeta, en un bloque.

    Diecinueve bloques diciendo "esto no estaba" ocupan mas sitio que el resultado y entierran lo que si
    estaba. Se cuentan y se listan: la informacion es la MISMA, el sitio que ocupa no.
    """
    # Cada una conserva SU motivo. La primera version de esto ponia solo los nombres en `items` y resumia los
    # motivos en "27 motivos distintos", y lo pillo `test_la_corrida_real_cabe_en_una_tarjeta`: la frase "no
    # quantum or AI binding component present this run" desaparecia de la tarjeta. Juntar para que ocupe menos
    # no puede significar tirar informacion; significa plegarla.
    items = [{"what": str(a.get("what") or "?"),
              "why": str(a.get("why") or "")} for a in ausentes]
    porques = {i["why"] for i in items if i["why"]}
    uno = {"type": "absent", "what": f"{len(items)} field(s) with no value", "items": items[:80]}
    if len(items) > 80:
        uno["more"] = len(items) - 80
    if len(porques) == 1:
        uno["why"] = porques.pop()
    elif porques:
        uno["why"] = f"{len(porques)} distinct reasons, each with its own field"
    return uno


def _juntar_prosa_repetida(blocks: list[dict]) -> list[dict]:
    """La misma frase escrita una vez por rama, junta y con las ramas nombradas.

    Medido en el docking real de 1M17, tres bloques consecutivos:

        Cell simulation · validation status: in-silico scaffolding — NOT validated against real...
        Pharmacology    · validation status: in-silico scaffolding — NOT validated against real...
        Toxicology      · validation status: in-silico scaffolding — NOT validated against real...

    Una advertencia repetida tres veces no avisa tres veces: se lee como relleno y se salta, que es lo
    contrario de lo que una advertencia tiene que conseguir. Junta dice lo mismo en una linea y nombra las
    tres ramas, asi que no se pierde cual aplica a cual.

    Solo se juntan si el CAMPO coincide ademas del cuerpo: "validation status" en las tres. Si una rama lo
    dice de otro campo, es otra afirmacion y se queda sola.
    """
    def partes(b):
        t = str(b.get("text") or "")
        if ": " not in t:
            return None
        cab, cuerpo = t.split(": ", 1)
        if " \u00b7 " not in cab:
            return None
        *rama, campo = cab.split(" \u00b7 ")
        if not rama:
            return None
        return (" \u00b7 ".join(rama), campo, cuerpo)

    grupos: dict = {}
    for i, b in enumerate(blocks):
        if not (isinstance(b, dict) and b.get("type") == "text"):
            continue
        pz = partes(b)
        if pz is None:
            continue
        grupos.setdefault((pz[1], pz[2]), []).append((i, pz[0]))

    fusionar = {}
    for (campo, cuerpo), miembros in grupos.items():
        if len(miembros) < 2:
            continue
        primero = miembros[0][0]
        ramas = ", ".join(r for _, r in miembros)
        fusionar[primero] = f"{ramas} \u00b7 {campo}: {cuerpo}"
        for i, _ in miembros[1:]:
            fusionar[i] = None

    if not fusionar:
        return blocks
    fuera = []
    for i, b in enumerate(blocks):
        if i in fusionar:
            if fusionar[i] is None:
                continue
            b = {**b, "text": fusionar[i]}
        fuera.append(b)
    return fuera


def ordenar_para_leer(blocks: list[dict]) -> list[dict]:
    """Los mismos bloques, en el orden en que se leen. No se quita ni uno.

    Estable dentro de cada banda, asi que el orden con el que BioQL los produjo se conserva donde importa
    (las poses siguen en su orden, los hechos en el suyo).
    """
    if not isinstance(blocks, list):
        return blocks
    blocks = _juntar_prosa_repetida(blocks)
    ausentes = [b for b in blocks if isinstance(b, dict) and b.get("type") == "absent"]
    resto = [b for b in blocks if not (isinstance(b, dict) and b.get("type") == "absent")]

    def banda(par):
        i, b = par
        t = b.get("type") if isinstance(b, dict) else "text"
        # La cabecera de informe va la PRIMERA. No es un bloque mas: es lo que
        # alguien lee para saber si el resto le interesa, y enterrarla entre
        # tablas es lo que convierte un resultado bueno en una pared.
        if isinstance(b, dict) and str(b.get("path") or "").startswith("__informe__"):
            return (-1, i)
        base = BANDA_DE_LECTURA.get(t, 4)
        if base >= 4 and _limita(b):
            base = BANDA_ADVERTENCIA          # una limitacion se lee con el resultado, no 15 bloques despues
        return (base, i)

    fuera = [b for _, b in sorted(enumerate(resto), key=banda)]
    if not any(isinstance(b, dict) and b.get("type") == "headline" for b in fuera):
        cab = _cabecera_de(fuera)
        if cab:
            fuera.insert(0, cab)
    # El umbral es el que ya estaba decidido aqui, `_Draw.BARE_ONE_BY_ONE`, y por la razon que su comentario
    # da: en un ADMET de doce endpoints cada hueco importa POR SU NOMBRE —quien lee quiere saber que `ld50_zhu`
    # salio nulo, no que "falta un campo"—. Lo que esto arregla es otra cosa: el muro. En el docking real de
    # 1M17 llegaban DIECINUEVE bloques de ausencia, porque vienen de emisores distintos y cada uno aplicaba el
    # umbral por separado, asi que el total nunca se miraba. Pasado el mismo 12, se juntan.
    if len(ausentes) > _Draw.BARE_ONE_BY_ONE:
        fuera.append(_una_sola_ausencia(ausentes))
    else:
        fuera.extend(ausentes)
    return fuera


# --------------------------------------------------------------------------- the one public call
def card(payload: Any, tool: str | None = None, meta: dict | None = None) -> dict:
    """One BioQL result as a card spec. Never raises on a payload, and never returns a card with no blocks."""
    meta = meta if isinstance(meta, dict) else {}
    kind = _kind_of(payload)
    title, subtitle = _title_of(payload, kind, tool)

    consumed: set[str] = set()
    blocks: list[dict] = []
    if isinstance(payload, (dict, list)):
        # Every detector runs, whatever the kind says. They are guarded by the shapes they read, and gating them on
        # one kind is what let a pipeline carrying `mol_3d` be drawn as an ADMET card with no structure in it.
        # El sobre universal de BioQL va PRIMERO: es lo que el propio motor decidio enseñar de esta corrida,
        # y trae la estructura y los graficos dentro. Lo demas de esta cadena rellena lo que el sobre no cubre.
        # LA PRIMERA: que es, que dice, sobre que se apoya y que NO es. Un
        # investigador abre el resultado y necesita eso antes que veinte tablas.
        blocks += cards_informe.informe_blocks(payload, consumed)
        blocks += cards_viz.viz_blocks(payload, consumed)
        blocks += cards_admet.admet_blocks(payload, consumed)
        # CellGemma: antes de `cards_gaps`, que reclamaba `published_quality` como
        # hueco generico y la dibujaba AUSENTE teniendo valor. Y antes del recorrido
        # generico, que convertia el aviso de ruido y la abstencion del guardia en
        # parrafos anonimos entre otros siete.
        blocks += cards_cellgemma.cellgemma_blocks(payload, consumed)
        # ARNm: antes del recorrido generico por la misma razon, y con una medida.
        # El 2026-12-02 la sesion real ps-350bfacd4b8a salia en 251 bloques: 131
        # `series` y 70 `text` sin titulo, con las SEIS figuras tituladas "image" y
        # "base64" y los dos bloques 3D enterrados entre ellos. El usuario concluyo
        # que no se habia generado ninguna visualizacion. Tambien reclama las ramas
        # gordas (`provenance_manifest` pesaba 1,67 MB) para que no se vuelquen.
        blocks += cards_mrna.mrna_blocks(payload, consumed)
        # Antes de `cards_gaps`: si no, reclama `per_molecule_outcome_model` y
        # `trial_design_optimization` como huecos genericos y salen DOS veces, una con
        # su nombre y otra con la clave cruda.
        blocks += cards_clinica.tox_blocks(payload, consumed)
        blocks += cards_clinica.clinical_blocks(payload, consumed)
        blocks += cards_clinica.program_blocks(payload, consumed)
        # Antes que la cadena generica: el panel ancho de ADMET-AI salia como una tabla de 108
        # columnas por UNA fila, y las fases clinicas no se dibujaban en ningun sitio.
        blocks += cards_candidates.candidate_blocks(payload, consumed)
        blocks += cards_gaps.gap_blocks(payload, consumed)
        blocks += _status_blocks(payload, consumed)
        blocks += _chart_blocks(payload, consumed)
        # Despues de `_chart_blocks`, que ya reclama las de `visualization.charts[]` con su titulo propio; esto
        # recoge las que quedan sueltas por el arbol y que si no acabarian escritas en base64.
        blocks += _picture_blocks(payload, consumed)
        blocks += _gates_blocks(payload, consumed)
        blocks += _radar_blocks(payload, consumed)
        blocks += _md_ensemble_blocks(payload, consumed)
        blocks += _admet_blocks(payload, consumed)
        blocks += _catalogue_blocks(payload, consumed)
        blocks += _molecule_blocks(payload, consumed)
        blocks += _links(payload, consumed)

    draw = _Draw(consumed)
    draw.run(payload)
    blocks += draw.out()
    if not blocks:
        # A payload with nothing in it is still drawn, and says what it was rather than nothing at all.
        blocks = [_text_block(f"the payload is {type(payload).__name__} and carries no fields"),
                  {"type": "absent", "what": "content", "why": "BioQL's answer held no fields to draw"}]

    verdict = meta.get("verdict")
    findings = meta.get("findings")
    return {"kind": kind, "title": title, "subtitle": subtitle,
            "provenance": _provenance_of(payload, meta.get("provenance")),
            "verdict": verdict if isinstance(verdict, str) and verdict.strip() else None,
            "findings": list(findings) if isinstance(findings, list) else [],
            "blocks": ordenar_para_leer(blocks)}


# --------------------------------------------------------------------------- the sections of a result
# One BioQL result is not one card in BioQL's own window: `ChatMessage.tsx` splits it and draws a card per section —
# the ADMET one, the docking one, toxicology, pharmacology, the clinical simulation, the candidates, the audit.
# The dot-paths below are COPIED from `src/frontend/src/services/cardRegistry.ts`, which is BioQL's own manifest of
# which card fires on which shape, read on 2026-11-19 (43 entries). They are not guessed and they are not matched by
# tool name: a pipeline nobody has heard of gets its sections for free, exactly as BioQL intends.
#
# Measured against a real `quantum_antibody_discovery` result (job 10620ccd-07b): BioQL's window draws 12 cards for
# it and this module drew ONE, 276 blocks deep, with every section's numbers in the same undivided list.
# Las 39 secciones del manifiesto de BioQL, GENERADAS de `cardRegistry.ts` y no escritas a mano: id de
# enriquecimiento, titulo, y sus condiciones. Cada condicion es una tupla de rutas en OR —cualquiera vale—
# y TODAS las condiciones deben cumplirse, que es exactamente lo que hace `evaluateCard` alli. La seccion se
# muestra desde la primera ruta de la PRIMERA condicion que resolvio: la principal.
SECTIONS: tuple[tuple[str, str, tuple[tuple[str, ...], ...]], ...] = (
    ('macrocycle', 'Macrocycle',
     (('stages.1_build',), ('candidates',))),   # MacrocycleCard
    ('consistencyAudit', 'Consistency audit',
     (('consistency_audit.status',),)),   # ConsistencyAuditCard
    ('generativeModel', 'Generative model',
     (('trained_generator', 'stages.iglm_proposer'),)),   # GenerativeModelCard
    ('qdiffvision', 'QDiffVision',
     (('qdiffvision',),)),   # QDiffVisionCard — `pipeline` quitado de sus
     # alternativas: cualquier resultado tiene esa clave, asi que la tarjeta se encenderia en TODOS. El propio
     # `cardRegistry.ts` dice que una entrada rancia ahi es un fallo del manifiesto, no del despachador.
    ('moleveraVeterinaryAntibodyDesign', 'Molevera Veterinary Antibody Design',
     (('antigen_identity.status',), ('stages',), ('candidates', 'antigen_identity.reason'))),   # MoleveraVeterinaryAntibodyDesignCard
     # `stages` sola encenderia en casi todo, pero aqui va EN Y con `antigen_identity`, que es suya.
    ('veterinaryAntibodyProgram', 'Veterinary Antibody Program',
     (('program_id',), ('phase_statuses',), ('artifact_bundle.manifest_path', 'summary.decision'))),   # VeterinaryAntibodyProgramCard
    ('replicon', 'Replicon',
     (('genome.organism',), ('genome.resolved',), ('replicon_design.construct',), ('summary.measured_quantum_pct',))),   # RepliconCard
    (None, 'Mrna Therapeutic',
     (('stages.1_protein_design.mature_length_aa',), ('structure_3d.length_aa', 'structure_3d.sequence'))),   # MrnaTherapeuticCard
    ('protenix', 'Protenix Confidence Panel',
     (('confidence.plddt', 'confidence.ptm', 'confidence.iptm', 'plddt', 'iptm'),)),   # ProtenixConfidencePanel
    ('mol3d', 'Structure',
     (('mol_3d', 'stages.10_3d_structure.mol_block', 'best_candidate.mol_3d', 'candidates.0.mol_3d'),)),   # (inline: InteractiveMoleculeViewer / MoleculeViewer3D)
    ('docking', 'Docking',
     (('docking', 'stages.9_docking', 'stages.6_docking', 'analyses.docking', 'best_candidate.analyses.docking', 'best_candidate.docking', 'candidates.0.analyses.docking', 'candidates.0.docking'),)),   # (inline JSX block)
    ('admet', 'ADMET',
     (('admet', 'stages.2_admet.data', 'analyses.admet', 'best_candidate.analyses.admet', 'best_candidate.admet', 'candidates.0.analyses.admet', 'candidates.0.admet'),)),   # ADMETRadarChart
    ('candidates', 'Candidates',
     (('candidates', 'discovery.candidates', 'candidates_generated.small_molecules', 'candidates_generated.peptides', 'candidates_generated.nanobodies'),)),   # PipelineResultsChart
    ('toxicology', 'Toxicology',
     (('toxicology', 'stages.3_toxicology.data', 'toxicology_study', 'admet.toxicology', 'analyses.toxicology', 'best_candidate.analyses.toxicology', 'best_candidate.toxicology', 'best_candidate.admet.toxicology', 'candidates.0.analyses.toxicology', 'candidates.0.toxicology', 'candidates.0.admet.toxicology', 'discovery.toxicology', 'stages.7_toxicology.data', 'acute_toxicity', 'ada_risk'),)),   # (inline: renderToxicology helper)
    ('pharmacology', 'Pharmacology',
     (('pharmacology', 'stages.4_pharmacology.data', 'pharmacology_study', 'analyses.pharmacology', 'best_candidate.analyses.pharmacology', 'best_candidate.pharmacology', 'candidates.0.analyses.pharmacology', 'candidates.0.pharmacology', 'discovery.pharmacology', 'pharmacokinetics', 'admet.excretion.half_life_days'),)),   # (inline: renderPharmacology helper)
    ('clinical', 'Clinical simulation',
     (('clinical_trial', 'stages.5_clinical_trial.data', 'stages.clinical_trial_simulation.trials.0', 'clinical_trials', 'analyses.clinical_trial', 'best_candidate.analyses.clinical_trial', 'best_candidate.clinical_trial', 'candidates.0.analyses.clinical_trial', 'candidates.0.clinical_trial', 'phase_I', 'phase_1'),)),   # (inline: renderClinicalTrial helper)
    ('quantumCell', 'Quantum cell',
     (('quantum_cell', 'cell_simulation'),)),   # `success` quitado: es una
     # clave que lleva medio BioQL, y una tarjeta de celula cuantica encendida por ella no habla de una celula.   # QuantumCellCard
    ('biomolecules', 'Biomolecules',
     (('therapeutic_peptides.candidates', 'antibody_fragments.candidates', 'enzyme_mimetics.candidates'),)),   # (inline: renderBiomolecules helper)
    ('structure3dPdb', 'Structure3d Pdb',
     (('structure_3d.pdb', 'structure_3d.pdb_data', 'pdb_data', 'complex_pdb'), ('structure_3d.length_aa',))),   # (inline: InteractiveMoleculeViewer, via structure3dPdb + structure3dMeta)
    ('complexPdb', 'Complex Pdb',
     (('complex_structure_3d.pdb',),)),   # (inline: InteractiveMoleculeViewer, via complexPdb + complexMeta)
    ('fep', 'FEP',
     (('fep_rbfe_alchemical', 'fep_rbfe'),)),   # FEPResultsCard
    ('diffdock', 'DiffDock',
     (('diffdock', 'docking.diffdock', 'engine~diffdock', 'docking.engine~diffdock'),)),   # DiffDockCard
     # `engine` a secas quitado: la lleva medio BioQL y titulaba "DiffDock" cualquier resultado con motor.
    ('genmol', 'GenMol',
     (('generative_genmol', 'genmol'),)),   # GenMolCard
    ('binder', 'Binder Design',
     (('denovo_scaffold', 'denovo_binder_design'),)),   # BinderDesignCard
    ('crispr', 'CRISPR',
     (('offtarget', 'guides'),)),   # CrisprOfftargetCard
    ('metabolism', 'Metabolism',
     (('site_of_metabolism', 'pk_clearance', 'pk_half_life'),)),   # MetabolismCard
    ('qchem', 'Quantum Chem Boundary',
     (('quantum_chem_advantage_boundary',),)),   # QuantumChemBoundaryCard
    ('trustBadges', 'Trust Badges',
     (('validated', 'component', 'badge'),)),   # TrustBadgesCard
    ('selectivity', 'Selectivity',
     (('selectivity_panel.selectivity_score', 'selectivity.selectivity_score', 'selectivity_panel.n_tested', 'selectivity_panel.targets', 'selectivity_panel.matrix', 'selectivity_panel.off_targets'),)),   # SelectivityCard
    ('translational', 'Translational Safety',
     (('structural_alerts', 'dose_response_model', 'pharmacogenomics', 'functional_engagement'),)),   # TranslationalSafetyCard
    ('bionemoAug', 'Bio Ne Mo Aug',
     (('bionemo_msa', 'msa_folding_uplift', 'bionemo_singlecell', 'quantum_cell_singlecell_xcheck'),)),   # BioNeMoAugCard
    ('antibodyBench', 'Antibody Benchmark',
     (('biophi_humanness', 'abbibench_zeroshot', 'abbind_ddg', 'abag_interaction', 'flab_developability', 'denovo_binder_design'),)),   # AntibodyBenchmarkCard
    ('audit', 'Audit Panel',
     (('audit',),)),   # AuditPanel
    ('insights', 'Insight',
     (('insights', 'best_candidate_full.insights'),)),   # InsightCard
    ('validation', 'Validation Banner',
     (('validation',),)),   # ValidationBanner
    ('provenance', 'Provenance Panel',
     (('provenance', 'best_candidate_full.provenance'),)),   # ProvenancePanel
    ('molecularRelationships', 'Molecular Relationship Graph',
     (('molecular_relationships', 'best_candidate_full.molecular_relationships'),)),   # MolecularRelationshipGraph
    ('externalValidation', 'Clinical Validation Panel',
     (('external_validation',),)),   # ClinicalValidationPanel
    ('visualization', 'Visualization',
     (('visualization',),)),   # PipelineVisualization
# 39 secciones
)


def _mira(payload: Any, spec: str) -> tuple[str, Any] | None:
    """(ruta, valor) si la condicion resuelve, o None.

    `ruta` sola es la semantica de BioQL: basta con que el campo este. `ruta~texto` exige ADEMAS que el valor
    nombre ese texto, y existe porque una condicion de sola-presencia sobre una clave generica enciende la
    tarjeta en todos los resultados. Lo dice ya dos veces este mismo fichero —`pipeline` en QDiffVision,
    `success` en Quantum cell— y volvio a pasar con `engine`: una corrida de celula cuantica cuyo motor era
    "quantum_cell (Molevera) + Bionics" salia titulada "DiffDock", y la seccion se LLEVABA el campo `engine`
    fuera del resto, asi que el motor de verdad no se leia en ningun sitio.

    El predicado solo se aplica a un valor escalar: con un diccionario, `str(v)` contendria el texto por
    accidente, y una coincidencia por accidente es el defecto que esto cierra.
    """
    ruta, _, exige = spec.partition("~")
    v = _at(payload, ruta)
    if not _nonempty(v):
        return None
    if exige:
        if not isinstance(v, (str, int, float, bool)):
            return None
        if exige.lower() not in str(v).lower():
            return None
    return (ruta, v)


def _at(payload: Any, path: str) -> Any:
    """A dot-path, with a numeric part reading a list index — `candidates.0.admet` is how the registry writes it."""
    cur = payload
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def _nonempty(v: Any) -> bool:
    """BioQL's own `isNonEmpty` (cardRegistry.ts): null, "", [] and {} are absent, and 0 and false are NOT."""
    if v is None or v == "":
        return False
    if isinstance(v, (list, dict, tuple)) and len(v) == 0:
        return False
    return True


def sections(payload: Any) -> list[tuple[str, str, str, Any]]:
    """(id, title, the path it was shown from, the subtree) for every section BioQL's own manifest fires on.

    The semantics are BioQL's, not a simplification of them: within one condition the paths are alternatives (its
    `alsoPaths`), and ACROSS conditions every one must resolve (its `requiredKeys` are an AND). A card whose second
    condition is missing does not render over there, and it must not render here either — that is the difference
    between "this result has a macrocycle stage" and "this result has a `candidates` key like almost every result".
    """
    out: list[tuple[str, str, str, Any]] = []
    if not isinstance(payload, (dict, list)):
        return out
    for sid, title, specs in SECTIONS:
        shown: tuple[str, Any] | None = None
        ok = True
        for alternatives in specs:
            hit = None
            for path in alternatives:
                hit = _mira(payload, path)
                if hit is not None:
                    break
            if hit is None:
                ok = False
                break
            if shown is None:
                shown = hit
        if ok and shown is not None:
            out.append((sid, title, shown[0], shown[1]))
    return out


def cards_of(payload: Any, tool: str | None = None, meta: dict | None = None) -> dict:
    """One result as the cards BioQL's own window draws for it: one per section, plus one for what is left.

    A section that is not there is simply not a card — never an empty one. What no section claimed still gets its
    card, because a number that falls between the sections must not disappear: that is how a result quietly loses
    the one field somebody was looking for.
    """
    found = sections(payload)
    if len(found) < 2:
        return card(payload, tool=tool, meta=meta)
    meta = meta if isinstance(meta, dict) else {}
    claimed = {path for _, _, path, _ in found}
    rest = payload
    if isinstance(payload, dict):
        rest = {k: v for k, v in payload.items() if k not in {p.split(".")[0] for p in claimed}}
    kids = []
    for sid, title, path, sub in found:
        c = card(sub, tool=f"{title} — {path}", meta=meta)
        c["title"] = title
        c["subtitle"] = path
        c["section"] = sid
        kids.append(c)
    if isinstance(rest, dict) and rest:
        c = card(rest, tool=tool, meta=meta)
        c["title"] = "The rest of the result"
        c["subtitle"] = "what no section claimed — nothing is dropped"
        c["section"] = "rest"
        kids.append(c)
    title, subtitle = _title_of(payload, _kind_of(payload), tool)
    return {"kind": "group", "title": title, "subtitle": f"{len(kids)} card(s) · {subtitle}" if subtitle else
            f"{len(kids)} card(s)", "cards": kids, "blocks": [],
            "provenance": kids[0].get("provenance") if kids else {},
            "verdict": meta.get("verdict"), "findings": meta.get("findings") or []}
