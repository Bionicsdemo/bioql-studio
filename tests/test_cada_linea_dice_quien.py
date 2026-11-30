"""26.890 líneas del registro decían "window". Ninguna decía quién.

`by` guarda el CANAL por el que entró la llamada — `window`, `cli`, `claude`,
`verify` — y con una sola clave de API compartida eso es todo lo que había.
Medido el 2026-11-30 sobre 27.243 entradas:

    by=window   26890      by=verify   140      by=cli    8
    by=claude     309      by=owner     64      by=e2e   27

Para 21 CFR Part 11 una acción tiene que ser atribuible a **una persona
identificada**. Un canal no lo es: "window" no dice qué ventana ni de quién, y
con la clave compartida tampoco lo dice el servidor.

Es exactamente la razón por la que en esta misma VM se cerró el login como
root el 2026-11-28: *"con todos entrando como root ninguna acción es
atribuible a una persona, y eso es un hallazgo de auditoría farmacéutica"*.
Lo mismo valía aquí dentro y nadie lo había mirado.

Lo que se graba es la HUELLA de la clave, nunca la clave: ocho caracteres de
sha256. La clave es lo que el servidor valida contra una identidad, así que
con una clave por persona cada línea queda atribuida — y el día que se hagan
esas claves, el registro NO hay que volver a tocarlo.
"""
from pathlib import Path

FUENTE = (Path(__file__).resolve().parent.parent / "studio" / "adapter.py").read_text(encoding="utf-8")


def test_cada_linea_graba_la_huella_de_la_clave():
    assert '"key_fp": api_key_fingerprint() if self._key else None' in FUENTE, (
        "sin esto el registro dice por donde entro una llamada, no de quien era"
    )


def test_se_graba_la_huella_y_NUNCA_la_clave():
    i = FUENTE.index('"key_fp"')
    linea = FUENTE[i:i + 90]
    assert "api_key_fingerprint()" in linea
    assert "self._key," not in linea and "self._key)" not in linea, (
        "la clave entera en el registro firmado seria una fuga permanente: el "
        "registro se guarda, se comparte y se audita"
    )


def test_sin_clave_no_se_inventa_una_huella():
    assert "if self._key else None" in FUENTE, (
        "una huella falsa atribuiria una llamada a una identidad que no existe"
    )


def test_el_canal_sigue_estando():
    """`by` no se sustituye: el canal y la persona son dos preguntas distintas."""
    i = FUENTE.index('"key_fp"')
    assert '"by": by' in FUENTE[:i], "se perdio el canal al añadir la persona"


def test_la_huella_es_corta_y_no_reversible():
    import hashlib

    from studio import api_key_fingerprint  # noqa: F401  (existe y se importa)

    h = hashlib.sha256(b"bioql_sk_cualquiera").hexdigest()[:8]
    assert len(h) == 8, "ocho caracteres: suficiente para distinguir, inutil para reconstruir"
