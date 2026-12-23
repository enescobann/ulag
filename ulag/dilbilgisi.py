"""ulag/dilbilgisi.py — JSON şemasından GBNF (llama.cpp dilbilgisi) üretimi (23 Ara 2026).

Beynin C ara katmanı (bs_grammar_set, mode 3) bu dilbilgisiyle kısıtlı üretir. llama-server'ın `response_format: json_schema`
yolunun ürün motorundaki karşılığı. Desteklenen alt küme (hafıza çıkarım şeması için yeterli):
object (properties sırasıyla; YALNIZ required alanlar üretilir), array (items), string (enum olabilir), integer, number, boolean.
"""
import json
import re

TEMEL = r'''ws ::= [ \t\n]{0,20}
char ::= [^"\\\x7F\x00-\x1F] | "\\" ( ["\\/bfnrt] | "u" [0-9a-fA-F]{4} )
string ::= "\"" char* "\"" ws
integer ::= "-"? ( [0] | [1-9] [0-9]{0,15} ) ws
number ::= "-"? ( [0] | [1-9] [0-9]{0,15} ) ( "." [0-9]+ )? ws
boolean ::= ( "true" | "false" ) ws'''


def lit(s):
    """GBNF sabit dizgisi."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def sema_gbnf(sema):
    kur = {}

    def gez(s, yol):
        t = s.get("type")
        if "enum" in s: govde = "( " + " | ".join(lit(json.dumps(e, ensure_ascii=False)) for e in s["enum"]) + " ) ws"
        elif t in ("string", "integer", "number", "boolean"): return t
        elif t == "array":
            it = gez(s["items"], yol + "-oge")
            govde = f'"[" ws ( {it} ( "," ws {it} )* )? "]" ws'
        elif t == "object":
            gerek = s.get("required", list(s["properties"]))
            par = [("\",\" ws " if i else "") + lit(json.dumps(k, ensure_ascii=False)) + ' ws ":" ws ' + gez(s["properties"][k], f"{yol}-{k}")
                   for i, k in enumerate(k for k in s["properties"] if k in gerek)]
            govde = '"{" ws ' + " ".join(par) + ' "}" ws'
        else: raise ValueError(f"desteklenmeyen şema: {s}")
        ad = "k" + re.sub(r"[^a-zA-Z0-9-]", "-", yol) if yol else "root"
        kur[ad] = govde; return ad

    gez(sema, "")
    return "\n".join(f"{k} ::= {v}" for k, v in kur.items()) + "\n" + TEMEL
