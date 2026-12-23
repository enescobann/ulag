"""S11a: tam metin kipi uçtan uca (Asistan(ses=False)): ses aygıtı, kulak ve Piper açılmaz; yazılı soru → cevap metni; kesmeyen yazı
cevabı bitirir, kesen yazı cevabı keser (duyulan kısım "…" ile). GPU ister (beyin).  .venv/bin/python tests/test_metin_kipi.py [çıktı dizini]"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ulag.asistan import Asistan
from ulag import ayar as _ayar

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAKET = os.environ.get("ULAG_PAKET") or _ayar.yol("paket") or _ayar.gelistirme("PAKET", "")


def cevaplar(a): return [m for m in a.mesajlar() if m.get("role") == "assistant"]


def bekle(kosul, s):
    t = time.monotonic() + s
    while time.monotonic() < t:
        if kosul(): return True
        time.sleep(0.05)
    return False


def main():
    cikti = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "runs", "s11", time.strftime("metin_kipi_%H%M%S"))
    n = 0; t0 = time.monotonic()
    hd = os.path.join(cikti + "_hafiza")                                   # kullanıcının hafızasına yazılmaz (sınamaya özel dizin)
    a = Asistan(paket=PAKET or None, ses=False, cikti=cikti, hafiza=hd); a.baslat(); t_hazir = time.monotonic() - t0
    try:
        c = a.sor("Merhaba! Türkiye'nin başkenti neresi?", 60); assert c.strip(), c; n += 1
        c2 = a.sor("Peki en kalabalık şehri hangisi?", 60); assert c2.strip() and c2 != c, c2; n += 1
        def n_take(): return sum(1 for e in a.olaylar(tur={"decision"}, takip=False) if e["body"]["kind"] == "take")
        k = len(cevaplar(a)); t = n_take(); a.yaz("Bana Osmanlı tarihini uzun uzun anlat.")
        assert bekle(lambda: n_take() > t, 10); time.sleep(0.4)                  # cevap başladı ve sürüyor
        a.yaz("Vazgeçtim, yalnız kuruluş yılını söyle.", kes=True)
        assert bekle(lambda: len(cevaplar(a)) >= k + 2 and not cevaplar(a)[-1].get("acik"), 60); n += 1
        kesilen, son = cevaplar(a)[-2]["content"], cevaplar(a)[-1]["content"]
        assert kesilen.endswith("…") and son.strip(), (kesilen, son); n += 1
        karar = [e["body"] for e in a.olaylar(tur={"decision"}, takip=False)]
        assert any(b["kind"] == "yield" and b["why"].startswith("metin:") for b in karar), karar; n += 1
    finally:
        rc = a.durdur()
    assert rc == 0, rc; n += 1
    r = json.load(open(os.path.join(cikti, "run.json"), encoding="utf-8"))
    assert r["ok"] and r["p2"]["warm"]["ear_load_and_warm_s"] == 0.0 and r["p2"]["s1d_opts"]["tts_kip"] == "sessiz", r.get("p2"); n += 1
    from ulag import hafiza as H                                           # hafıza M1: bütün döküm kaydedildi (kapanışta)
    assert "hafiza_blok" in r and r["secenekler"].get("n_ctx") == 8192, (r.get("hafiza_blok"), r.get("secenekler"))   # 23 Ara: varsayılan açık
    n += 1; tb = time.monotonic()
    while H.cikarim_suruyor(hd) and time.monotonic() - tb < 120: time.sleep(0.5)   # arka plan çıkarımı bitmeden oturum silinmesin
    h = a.hafiza(); assert r["hafiza"]["oturum"] and [o["id"] for o in h["oturumlar"]] == [r["hafiza"]["oturum"]], (r.get("hafiza"), h); n += 1
    dk = H.dokum(r["hafiza"]["oturum"], hd)
    assert [m["role"] for m in dk[:2]] == ["user", "assistant"] and dk[0]["content"].startswith("Merhaba") and len(dk) >= 8, dk; n += 1
    assert a.unut(r["hafiza"]["oturum"]) == "oturum" and a.hafiza()["oturumlar"] == [], a.hafiza(); n += 1
    print(f"test_metin_kipi: {n}/{n} geçti · hazır {t_hazir:.1f} s · {len(cevaplar(a))} cevap")


if __name__ == "__main__":
    main()
