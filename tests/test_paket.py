"""S10a: paket yükleyicisinin açık hata verdiği durumlar (pytest gerekmez). Gerçek paket (ULAG_PAKET ya da `ulag kur` ayarı) bağlantılarla
geçici dizine kopyalanır; asıl dosyalara dokunulmaz, yalnız manifest ya da geçici bağlantı değişir.
  .venv/bin/python tests/test_paket.py"""
import json, os, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ulag import paket as P

from ulag import ayar as _ayar
# Yerel model paketi: ULAG_PAKET, sonra `ulag kur`'un ayarı, sonra geliştirme makinesinin yolu (ulag/_gelistirme.py).
KAYNAK = os.environ.get("ULAG_PAKET") or _ayar.yol("paket") or _ayar.gelistirme("PAKET", "")


def _kopya(degistir=None):
    d = os.path.join(tempfile.mkdtemp(), "pk"); shutil.copytree(KAYNAK, d, symlinks=True)
    m = json.load(open(os.path.join(d, "manifest.json")))
    if degistir: degistir(m, d)
    json.dump(m, open(os.path.join(d, "manifest.json"), "w"), ensure_ascii=False)
    return d


HATALAR = [
    ("surum", lambda m, d: m.update(surum=2), "biçim sürümü"),
    ("kopru", lambda m, d: m.update(kopru="vektor"), "köprü türü"),
    ("parca", lambda m, d: m["parcalar"].pop("kulak"), "parça eksik"),
    ("sha", lambda m, d: m["dosyalar"]["kulak/seda/tokens.txt"].update(sha256="0" * 64), "sağlama toplamı tutmuyor"),
    ("boyut", lambda m, d: m["dosyalar"]["kulak/seda/tokens.txt"].update(boyut=1), "boyut tutmuyor"),
    ("eksik", lambda m, d: os.remove(os.path.join(d, "kulak/seda/tokens.txt")), "eksik: kulak/seda/tokens.txt"),
    ("istem", lambda m, d: m["sistem_istemi"].update(metin="başka"), "sistem istemi"),
    ("politika", lambda m, d: m["ayarlar"]["politika"].update(W_A=600), "sıra ayarları"),
]


def main():
    if not os.path.isdir(KAYNAK): print("test_paket: ATLANDI (yerel model paketi yok; ULAG_PAKET=<dizin> verin)"); return
    n = 0
    p = P.yukle(_kopya()); assert p.profil == "s6" and os.path.isfile(p.yol("beyin")) and os.path.isdir(p.yol("kulak")); n += 1
    for ad, deg, mesaj in HATALAR:
        try: P.yukle(_kopya(deg)); raise AssertionError(f"{ad}: hata vermedi")
        except P.PaketHatasi as e: assert mesaj in str(e), f"{ad}: beklenen '{mesaj}', gelen: {e}"
        n += 1
    os.environ.pop("ULAG_PAKET", None); P._AKTIF.clear(); assert P.aktif() is None and P.yol("beyin", "/x") == "/x"; n += 1
    os.environ["ULAG_PAKET"] = KAYNAK; P._AKTIF.clear(); assert P.yol("beyin", "/x").startswith(KAYNAK)
    from ulag import server as S
    assert S.sys_prompt()[2] == json.load(open(os.path.join(KAYNAK, "manifest.json")))["sistem_istemi"]["sha256"]; n += 1
    os.environ.pop("ULAG_PAKET"); P._AKTIF.clear()
    print(f"test_paket: {n}/{n} geçti")


if __name__ == "__main__":
    main()
