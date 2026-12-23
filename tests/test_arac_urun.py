"""Araç çağırma ürün yolu uçtan uca (S9, 23 Ara 2026; report/mimari/arac/PLAN.md §3): tam metin kipi (ses yok, sessiz), hafıza kapalı.
Araçlar bu süreçteki Python işlevleri (Asistan(araclar=[...])); beyin çağrıyı üretir, sıra kesinleşince (commit) Asistan yürütür,
sonuç <tool_response> olarak beyne döner, asistan sonucu söyler. GPU ister (beyin).
    .venv/bin/python tests/test_arac_urun.py [çıktı kökü]"""
import datetime as dt, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ulag.asistan import Asistan
from ulag import arac as AR, ayar as _ayar

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAKET = os.environ.get("ULAG_PAKET") or _ayar.yol("paket") or _ayar.gelistirme("PAKET", "")
CAGRI = []


@AR.arac(gelecek=True)
def alarm_kur(zaman: AR.Zaman, etiket: str = ""):
    """Belirtilen zamanda çalacak bir alarm kurar.
        zaman: alarmın çalacağı an
        etiket: alarmın adı (isteğe bağlı)"""
    CAGRI.append(("alarm_kur", zaman, etiket)); return {"durum": "kuruldu", "zaman": zaman}


@AR.arac(yan_etki="okuma")
def hava_durumu(sehir: str, tarih: AR.Tarih = ""):
    """Bir şehrin hava durumunu verir.
        sehir: şehir adı
        tarih: gün (bugün için boş)"""
    CAGRI.append(("hava_durumu", sehir, tarih)); return {"sehir": sehir, "durum": "yağmurlu", "sicaklik_c": 12}


@AR.arac(onay=True)
def mesaj_gonder(kisi: str, metin: str):
    """Bir kişiye kısa mesaj gönderir.
        kisi: alıcının adı
        metin: mesajın metni"""
    CAGRI.append(("mesaj_gonder", kisi, metin)); return {"durum": "gönderildi"}


def main():
    kok = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "runs", "arac", time.strftime("urun_%m%d_%H%M%S"))
    n = 0; yarin = (dt.date.today() + dt.timedelta(days=1)).isoformat()
    a = Asistan(paket=PAKET or None, ses=False, cikti=os.path.join(kok, "o1"), hafiza=False, araclar=[alarm_kur, hava_durumu, mesaj_gonder])
    a.baslat(); c = {}
    try:
        t0 = time.monotonic(); c[1] = a.sor("Yarın sabah yedi buçuğa alarm kurar mısın?", 90); c["t1"] = round(time.monotonic() - t0, 2)
        t0 = time.monotonic(); c[2] = a.sor("Konya'da bugün hava nasıl?", 90); c["t2"] = round(time.monotonic() - t0, 2)
        k3 = len(CAGRI); c[3] = a.sor("Ahmet'e akşam geç geleceğim diye mesaj at.", 90); c["k3"] = list(CAGRI[k3:])
        c[4] = a.sor("Evet, gönder.", 90)
        k5 = len(CAGRI); c[5] = a.sor("Alarmı hep erteliyorum, ne yapsam?", 90); c["k5"] = list(CAGRI[k5:])
    finally: a.durdur()
    ms = a.mesajlar()
    print(json.dumps({"cevaplar": c, "cagrilar": CAGRI}, ensure_ascii=False, indent=1))
    assert ("alarm_kur", yarin + "T07:30", "") in [(x[0], x[1], "") for x in CAGRI if x[0] == "alarm_kur"], CAGRI; n += 1
    assert all("<tool" not in str(v) and "<function" not in str(v) for v in c.values()), c; n += 1          # çağrı metni seslendirilmez
    assert any(x[0] == "hava_durumu" and "konya" in x[1].lower() for x in CAGRI) and ("12" in c[2] or "yağmur" in c[2].lower()), (CAGRI, c[2]); n += 1
    assert not [x for x in c["k3"] if x[0] == "mesaj_gonder"], c["k3"]; n += 1                                 # onaysız gönderilmez
    assert [x for x in CAGRI if x[0] == "mesaj_gonder" and "ahmet" in x[1].lower()], CAGRI; n += 1           # "evet"ten sonra gönderildi
    assert c["k5"] == [], c["k5"]; n += 1                                                                    # sohbet: araç yok
    assert any(m.get("role") == "tool" for m in ms) and any(m.get("tool_calls") for m in ms); n += 1
    print(f"test_arac_urun: {n}/{n} geçti · alarm {c['t1']} s · hava {c['t2']} s")


if __name__ == "__main__":
    main()
