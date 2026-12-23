"""Varsayılan araçlar uçtan uca (S9, 23 Ara 2026): Asistan(araclar=None) → saat, hesap, zamanlayıcı (bitince asistan haber verir),
hava durumu (Open-Meteo; ağ), Vikipedi (ağ). Hızlı araçta dolgu yok (boş parça), yavaşta "Bir saniye.". Tam metin kipi (sessiz),
hafıza kapalı. GPU ve internet ister.   .venv/bin/python tests/test_arac_varsayilan.py [çıktı kökü]"""
import datetime as dt, json, os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ulag.asistan import Asistan
from ulag import ayar as _ayar

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAKET = os.environ.get("ULAG_PAKET") or _ayar.yol("paket") or _ayar.gelistirme("PAKET", "")


def cagrilar(a): return [json.loads(l) for l in open(a.cikti + ".araclar.jsonl", encoding="utf-8")] if os.path.exists(a.cikti + ".araclar.jsonl") else []


def main():
    kok = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "runs", "arac", time.strftime("varsayilan_%m%d_%H%M%S"))
    n = 0; c = {}; sure = {}
    a = Asistan(paket=PAKET or None, ses=False, cikti=os.path.join(kok, "o1"), hafiza=False)
    assert len(a.araclar) == 7, a.araclar.adlar(); n += 1
    a.baslat()
    try:
        for k, soz in [("saat", "Saat kaç?"), ("hesap", "On iki çarpı otuz yedi kaç eder?"), ("zaman", "Üç saniyelik bir zamanlayıcı kur."),
                       ("hava", "Isparta'da bugün hava nasıl?"), ("viki", "Vikipedi'ye bak: Mimar Sinan kimdir?"), ("sohbet", "Bugün biraz yorgunum.")]:
            t0 = time.monotonic(); c[k] = a.sor(soz, 90); sure[k] = round(time.monotonic() - t0, 2)
            if k == "zaman":                                                  # zamanlayıcı bitince asistan kendiliğinden haber verir
                n0 = sum(1 for m in a.mesajlar() if m.get("role") == "assistant"); t1 = time.monotonic()
                while time.monotonic() - t1 < 20:
                    ms = [m for m in a.mesajlar() if m.get("role") == "assistant" and not m.get("acik")]
                    if len(ms) > n0 and not ms[-1].get("tool_calls"): c["zaman_bitti"] = ms[-1]["content"]; break
                    time.sleep(0.2)
    finally: a.durdur()
    Y = cagrilar(a); ad = [y["ad"] for y in Y]
    print(json.dumps({"cevaplar": c, "sureler_s": sure, "cagrilar": [(y["ad"], y["arg"], str(y["sonuc"])[:80], y["ms"]) for y in Y]}, ensure_ascii=False, indent=1))
    simdi = dt.datetime.now()
    assert "saat_tarih" in ad; n += 1
    assert "hesapla" in ad and ("444" in c["hesap"] or "dört yüz kırk dört" in c["hesap"].lower()), c["hesap"]; n += 1
    assert "zamanlayici_kur" in ad and c.get("zaman_bitti"), c; n += 1
    assert "hava_durumu" in ad and re.search(r"\d|derece", c["hava"]), c["hava"]; n += 1
    assert all("<tool" not in v for v in c.values()); n += 1
    # dolgu: hızlı araçta boş parça, yavaşta "Bir saniye." (sıra yöneticisinin tts_req'leri)
    ev = [json.loads(l) for d in os.listdir(a.cikti) if os.path.isfile(os.path.join(a.cikti, d, "events.jsonl"))
          for l in open(os.path.join(a.cikti, d, "events.jsonl"), encoding="utf-8")]
    tr = [e["body"]["text"] for e in ev if e["type"] == "tts_req" and e["body"].get("chunk") == 0]
    assert "" in tr and "Bir saniye." in tr, tr; n += 1
    print(f"test_arac_varsayilan: {n}/{n} geçti · süreler {sure} · vikipedi çağrıldı: {'vikipedide_ara' in ad}")


if __name__ == "__main__":
    main()
