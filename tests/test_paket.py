"""S10a: paket yükleyicisinin açık hata verdiği durumlar (pytest gerekmez). Gerçek paket (ULAG_PAKET ya da `ulag kur` ayarı) geçici
dizine BAĞLANTILARLA kurulur (sabit bağlantı, olmazsa sembolik bağlantı; ikisi de olmazsa kopya): asıl dosyalara dokunulmaz, her kopyada
yalnız manifest gerçek, ayrı bir dosyadır. Geçici dizinler test bitince silinir (Windows sınaması T3, 1 Ara 2026: eski hâli her koşuda
paketin tamamını 9 kez kopyalayıp ~24 GB bırakıyordu). Tam sağlama denetimi yalnız sağlam paket ve 'sha' senaryosunda.
  .venv/bin/python tests/test_paket.py"""
import json, os, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ulag import paket as P

from ulag import ayar as _ayar
# Yerel model paketi: ULAG_PAKET, sonra `ulag kur`'un ayarı, sonra geliştirme makinesinin yolu (ulag_duzenek/_gelistirme.py).
KAYNAK = os.environ.get("ULAG_PAKET") or _ayar.yol("paket") or _ayar.gelistirme("PAKET", "")


GECICI = []
YONTEM = set()


def _bagla(kaynak, hedef):
    try: os.link(kaynak, hedef); YONTEM.add("sabit bağlantı"); return hedef
    except OSError: pass
    try: os.symlink(os.path.realpath(kaynak), hedef); YONTEM.add("sembolik bağlantı"); return hedef
    except OSError: pass
    YONTEM.add("kopya"); return shutil.copy2(kaynak, hedef)


def _kopya(degistir=None):
    g = tempfile.mkdtemp(prefix="ulag_test_paket_"); GECICI.append(g)
    d = os.path.join(g, "pk"); shutil.copytree(KAYNAK, d, symlinks=True, copy_function=_bagla)
    m = json.load(open(os.path.join(KAYNAK, "manifest.json"), encoding="utf-8"))
    os.remove(os.path.join(d, "manifest.json"))                 # bağlantıya yazılırsa asıl manifest değişir: önce sil, sonra yeni dosya
    if degistir: degistir(m, d)
    with open(os.path.join(d, "manifest.json"), "w", encoding="utf-8") as f: json.dump(m, f, ensure_ascii=False)
    return d


HATALAR = [
    ("surum", lambda m, d: m.update(surum=2), "biçim sürümü"),                    # (ad, değişiklik, beklenen hata)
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
    try: _main()
    finally:
        for g in GECICI: shutil.rmtree(g, ignore_errors=True)     # yalnız bağlantılar ve geçici manifestler; asıl dosyalar yerinde
        assert not any(os.path.exists(g) for g in GECICI), "geçici dizin kaldı"


def _main():
    n = 0
    m0 = open(os.path.join(KAYNAK, "manifest.json"), "rb").read()
    p = P.yukle(_kopya()); assert p.profil == "s6" and os.path.isfile(p.yol("beyin")) and os.path.isdir(p.yol("kulak")); n += 1
    for ad, deg, mesaj in HATALAR:
        try: P.yukle(_kopya(deg), "tam" if ad == "sha" else "boyut"); raise AssertionError(f"{ad}: hata vermedi")
        except P.PaketHatasi as e: assert mesaj in str(e), f"{ad}: beklenen '{mesaj}', gelen: {e}"
        n += 1
    assert open(os.path.join(KAYNAK, "manifest.json"), "rb").read() == m0 and os.path.isfile(os.path.join(KAYNAK, "kulak/seda/tokens.txt")); n += 1
    os.environ.pop("ULAG_PAKET", None); P._AKTIF.clear(); assert P.aktif() is None and P.yol("beyin", "/x") == "/x"; n += 1
    os.environ["ULAG_PAKET"] = KAYNAK; P._AKTIF.clear(); assert P.yol("beyin", "/x").startswith(KAYNAK)
    from ulag import server as S
    assert S.sys_prompt()[2] == json.load(open(os.path.join(KAYNAK, "manifest.json"), encoding="utf-8"))["sistem_istemi"]["sha256"]; n += 1
    os.environ.pop("ULAG_PAKET"); P._AKTIF.clear()
    print(f"test_paket: {n}/{n} geçti ({', '.join(sorted(YONTEM))})")


if __name__ == "__main__":
    main()
