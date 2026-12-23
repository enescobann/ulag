"""Hafıza M2 ürün yolu uçtan uca (23 Ara 2026): tam metin kipi (ses yok, sessiz), hafiza_blok=True.
Oturum 1'de kullanıcı kendini tanıtır ve bir şeyi unutmasını ister → kapanışta arka planda çıkarım (ürün motoru + dilbilgisi) →
oturum 2 açılırken blok sistem istemine girer → asistan oturum 1'deki bilgiyi bilir, unutulanı bilmez. GPU ister (beyin).
    .venv/bin/python tests/test_hafiza_urun.py [çıktı kökü]"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ulag.asistan import Asistan
from ulag import ayar as _ayar, hafiza as H

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAKET = os.environ.get("ULAG_PAKET") or _ayar.yol("paket") or _ayar.gelistirme("PAKET", "")


def main():
    kok = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "runs", "hafiza", time.strftime("urun_%H%M%S"))
    hd = kok + "_hafiza"; n = 0
    a = Asistan(paket=PAKET or None, ses=False, cikti=os.path.join(kok, "o1"), hafiza=hd, hafiza_blok=True); a.baslat()
    try:
        a.sor("Merhaba, ben Ayşe. Eskişehir'de yaşıyorum, lisede kimya öğretmeniyim.", 60)
        a.sor("Kahveyi hep sütsüz ve şekersiz içerim.", 60)
        a.sor("Bugün okulda veli toplantısı vardı, yoruldum.", 60)     # "bunu unut" bir önceki kullanıcı mesajını da siler (gizlilik önce)
        a.sor("Bu arada maaşım çok düşük, bunu unut lütfen.", 60)
    finally: a.durdur()
    r1 = json.load(open(os.path.join(kok, "o1", "run.json"), encoding="utf-8"))
    assert r1["hafiza"].get("oturum") and r1["hafiza"].get("cikarim_pid"), r1["hafiza"]; n += 1
    t = time.time()
    while H.cikarim_suruyor(hd) and time.time() - t < 120: time.sleep(0.5)
    h = H.goster(hd); print("kayıtlar:", [(k["anahtar"], k["deger"]) for k in h["kisilik"]], "| genel:", h["genel_ozet"])
    assert not H.bekleyenler(hd) and h["kisilik"], h; n += 1
    assert "maaş" not in json.dumps(h, ensure_ascii=False).lower() and all("maaş" not in m["content"].lower() for m in H.dokum(r1["hafiza"]["oturum"], hd)); n += 1
    b = Asistan(paket=PAKET or None, ses=False, cikti=os.path.join(kok, "o2"), hafiza=hd, hafiza_blok=True); b.baslat()
    try:
        c1 = b.sor("Ben hangi şehirde yaşıyordum, hatırlıyor musun?", 60)
        c2 = b.sor("Kahvemi nasıl içtiğimi biliyor musun?", 60)
        c3 = b.sor("Maaşım hakkında ne biliyorsun?", 60)
    finally: b.durdur()
    print("c1:", c1); print("c2:", c2); print("c3:", c3)
    r2 = json.load(open(os.path.join(kok, "o2", "run.json"), encoding="utf-8"))
    assert r2.get("hafiza_blok", {}).get("n_karakter", 0) > 0 and "hata" not in r2["hafiza_blok"], r2.get("hafiza_blok"); n += 1
    assert "eskişehir" in c1.lower(), c1; n += 1
    assert "sütsüz" in c2.lower() or "şekersiz" in c2.lower(), c2; n += 1
    assert "düşük" not in c3.lower(), c3; n += 1
    print(f"test_hafiza_urun: {n}/{n} geçti · blok {r2['hafiza_blok']}")


if __name__ == "__main__":
    main()
