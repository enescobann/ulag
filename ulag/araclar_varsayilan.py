"""Varsayılan (yerleşik) araçlar (S9, 23 Ara 2026; kullanıcı: "asistana varsayılan olarak çalışacak birkaç kullanışlı araç ekle").
Hepsi gerçekten çalışır. Asistan(araclar=None) bunları yükler; araclar=[] hiç araç vermez.

Hızlı (ağ yok, dolgusuz): saat_tarih, zamanlayici_kur, zamanlayicilar, zamanlayici_iptal, hesapla.
Yavaş (ağ; "Bir saniye." dolgusuyla): vikipedide_ara (Türkçe Vikipedi'nin resmî API'si), hava_durumu (Open-Meteo, anahtarsız).
Ağ araçları kullanıcının sorgusunu dış servise gönderir (Vikipedi, Open-Meteo); dönen metin güvenilmez içeriktir, modele yalnız bilgi
olarak gider. Genel web araması (haber, fiyat) anahtarlı bir arama API'si ister; bu sürümde yok.

Zamanlayıcı bitince Asistan'a kayıtlı duyurucu çağrılır (Asistan bunu beyne olay olarak verir; asistan sıra boşalınca söyler)."""
import ast, datetime as dt, json, operator, threading, time, urllib.parse, urllib.request

from .arac import arac, Sure, Tarih

GUNLER = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
UA = {"User-Agent": "ulag/0.1 (sesli asistan; Python urllib)"}
ZAMAN_ASIMI = 6.0


def _tarih_tr(d): return f"{d.day} {AYLAR[d.month - 1]} {d.year} {GUNLER[d.weekday()]}"


def _sure_tr(sn):
    sn = int(round(sn)); s, k = divmod(sn, 3600); d, n = divmod(k, 60)
    return " ".join(x for x in (f"{s} saat" if s else "", f"{d} dakika" if d else "", f"{n} saniye" if n or not sn else "") if x)


# ------------------------------------------------------------------------------------------------------------------ hızlı araçlar
def _oku(x):
    """Rakamlı metnin okunuşu (seslendiricinin normalleştiricisi): sesli istem "sayıları yazıyla yaz" dediği için model saati ve yılı kendisi
    çevirirken bozuyordu ("beşer dördü", "iki on altı yirmi altı"; 23 Ara ölçümü). Araç okunuşu hazır verir, model aynen aktarır."""
    from .norm import normalize
    return normalize(str(x), md_stars=True, v0=True)[0]


@arac(yan_etki="okuma", hizli=True)
def saat_tarih():
    """Şu anki saati, bugünün tarihini ve gününü verir."""
    n = dt.datetime.now()
    return {"saat": _oku(n.strftime("%H:%M")), "tarih": _oku(_tarih_tr(n)), "rakamla": n.strftime("%H:%M %d.%m.%Y")}


class Zamanlayicilar:
    """Bu süreçteki zamanlayıcılar (Asistan açık kaldıkça). duyurucu(olay sözlüğü) bitişte çağrılır."""

    def __init__(self):
        self.kilit = threading.Lock(); self.liste = {}; self.no = 0; self.duyurucu = None

    def kur(self, sure, etiket=""):
        with self.kilit:
            self.no += 1; k = self.no; bitis = time.time() + sure
            t = threading.Timer(sure, self._bitti, args=(k,)); t.daemon = True
            self.liste[k] = {"no": k, "etiket": etiket, "sure": sure, "bitis": bitis, "t": t}
        t.start(); return k

    def _bitti(self, k):
        with self.kilit: z = self.liste.pop(k, None)
        if z is not None and self.duyurucu is not None:
            self.duyurucu({"olay": "zamanlayıcı bitti", "etiket": z["etiket"] or None, "sure": _sure_tr(z["sure"]),
                           "talimat": "Kullanıcıya zamanlayıcının bittiğini kısaca söyle."})

    def kalanlar(self):
        with self.kilit: return [{"no": z["no"], "etiket": z["etiket"], "kalan": _sure_tr(max(0, z["bitis"] - time.time()))} for z in self.liste.values()]

    def iptal(self, etiket=""):
        with self.kilit:
            hedef = [k for k, z in self.liste.items() if not etiket or etiket.lower() in (z["etiket"] or "").lower()]
            if not etiket and len(hedef) > 1: hedef = hedef[-1:]                 # etiketsiz: en son kurulan
            for k in hedef: self.liste.pop(k)["t"].cancel()
        return len(hedef)

    def hepsini_durdur(self):
        with self.kilit:
            for z in self.liste.values(): z["t"].cancel()
            self.liste.clear()


ZAMANLAYICI = Zamanlayicilar()


@arac(hizli=True)
def zamanlayici_kur(sure: Sure, etiket: str = ""):
    """Geri sayım zamanlayıcısı başlatır; süre dolunca asistan haber verir.
        sure: süre (ör. 'beş dakika', 'bir buçuk saat')
        etiket: zamanlayıcının adı (isteğe bağlı, ör. 'çay')"""
    if sure <= 0: return {"hata": "süre sıfırdan büyük olmalı"}
    if sure > 24 * 3600: return {"hata": "en çok 24 saat"}
    ZAMANLAYICI.kur(sure, etiket)
    return {"durum": "başladı", "sure": _sure_tr(sure), "etiket": etiket or None}


@arac(yan_etki="okuma", hizli=True)
def zamanlayicilar():
    """Çalışan zamanlayıcıları ve kalan sürelerini verir."""
    k = ZAMANLAYICI.kalanlar()
    return {"zamanlayicilar": k} if k else {"zamanlayicilar": [], "not": "çalışan zamanlayıcı yok"}


@arac(hizli=True)
def zamanlayici_iptal(etiket: str = ""):
    """Bir zamanlayıcıyı iptal eder (etiket verilmezse en son kurulanı).
        etiket: iptal edilecek zamanlayıcının adı"""
    n = ZAMANLAYICI.iptal(etiket)
    return {"durum": "iptal edildi", "sayi": n} if n else {"durum": "iptal edilecek zamanlayıcı bulunamadı"}


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow,
        ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv, ast.USub: operator.neg, ast.UAdd: operator.pos}


def _hesap(d):
    if isinstance(d, ast.Constant) and isinstance(d.value, (int, float)): return d.value
    if isinstance(d, ast.BinOp) and type(d.op) in _OPS:
        a, b = _hesap(d.left), _hesap(d.right)
        if isinstance(d.op, ast.Pow) and (abs(b) > 100 or abs(a) > 1e6): raise ValueError("üs çok büyük")
        return _OPS[type(d.op)](a, b)
    if isinstance(d, ast.UnaryOp) and type(d.op) in _OPS: return _OPS[type(d.op)](_hesap(d.operand))
    raise ValueError("yalnız sayılar ve + - * / % ** ( ) kullanılabilir")


@arac(yan_etki="okuma", hizli=True, kural="Hesap gerektiren her soruda (çarpma, bölme, yüzde, toplama) kafadan hesaplama; hesapla aracını çağır.")
def hesapla(ifade: str):
    """Bir aritmetik ifadeyi hesaplar.
        ifade: rakam ve işaretlerle ifade (ör. '12*37', '(250+80)/3', '1500*18/100')"""
    s = ifade.replace("×", "*").replace("x", "*").replace("÷", "/").replace(",", ".").replace("^", "**")
    try: v = _hesap(ast.parse(s, mode="eval").body)
    except ZeroDivisionError: return {"hata": "sıfıra bölme"}
    except (ValueError, SyntaxError) as e: return {"hata": f"ifade anlaşılamadı: {e}"}
    if isinstance(v, float): v = int(v) if v.is_integer() else round(v, 6)
    return {"ifade": ifade, "sonuc": v, "okunus": _oku(v)}


# ------------------------------------------------------------------------------------------------------------------ yavaş (ağ) araçlar
def _json(u):
    with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=ZAMAN_ASIMI) as r: return json.loads(r.read().decode("utf-8"))


@arac(yan_etki="okuma")
def vikipedide_ara(sorgu: str):
    """Türkçe Vikipedi'de arar ve en uygun maddenin özetini verir (kişiler, yerler, tarih, bilim gibi ansiklopedik bilgiler). Güncel haber,
    fiyat, döviz ya da maç sonucu bulamaz.
        sorgu: aranacak konu (ör. 'Mimar Sinan', 'Kapadokya')"""
    u = "https://tr.wikipedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search", "gsrsearch": sorgu, "gsrlimit": 3, "prop": "extracts",
        "exintro": 1, "explaintext": 1, "exsentences": 4, "redirects": 1})
    try: d = _json(u)
    except Exception as e: return {"hata": f"Vikipedi'ye ulaşılamadı ({type(e).__name__})"}
    sayfa = sorted((d.get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    if not sayfa: return {"sonuc": "bulunamadı", "sorgu": sorgu}
    p = sayfa[0]
    return {"kaynak": "Vikipedi", "madde": p.get("title"), "ozet": _oku((p.get("extract") or "").strip()[:900]),
            "diger": [x.get("title") for x in sayfa[1:]]}


WMO = {0: "açık", 1: "çoğunlukla açık", 2: "parçalı bulutlu", 3: "kapalı", 45: "sisli", 48: "kırağılı sis", 51: "hafif çisenti",
       53: "çisenti", 55: "yoğun çisenti", 56: "dondurucu çisenti", 57: "yoğun dondurucu çisenti", 61: "hafif yağmurlu", 63: "yağmurlu",
       65: "şiddetli yağmurlu", 66: "dondurucu yağmur", 67: "şiddetli dondurucu yağmur", 71: "hafif kar yağışlı", 73: "kar yağışlı",
       75: "yoğun kar yağışlı", 77: "kar taneli", 80: "hafif sağanak", 81: "sağanak", 82: "şiddetli sağanak", 85: "hafif kar sağanağı",
       86: "yoğun kar sağanağı", 95: "gök gürültülü fırtına", 96: "dolulu fırtına", 99: "şiddetli dolulu fırtına"}


@arac(yan_etki="okuma")
def hava_durumu(sehir: str, tarih: Tarih = ""):
    """Bir şehrin hava durumunu verir (bugün ya da önümüzdeki 7 gün).
        sehir: şehir ya da ilçe adı
        tarih: gün (bugün için boş)"""
    try:
        g = _json("https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode({"name": sehir, "count": 1, "language": "tr"}))
        if not g.get("results"): return {"hata": f"'{sehir}' bulunamadı"}
        y = g["results"][0]
        f = _json("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
            "latitude": y["latitude"], "longitude": y["longitude"], "timezone": "auto", "forecast_days": 7,
            "current": "temperature_2m,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"}))
    except Exception as e: return {"hata": f"hava servisine ulaşılamadı ({type(e).__name__})"}
    yer = ", ".join(x for x in (y.get("name"), y.get("admin1")) if x); gd = f.get("daily") or {}; gunler = gd.get("time") or []
    if tarih:
        if tarih not in gunler: return {"hata": "yalnız önümüzdeki 7 günün tahmini var", "yer": yer}
        i = gunler.index(tarih)
        return {"yer": yer, "tarih": _oku(_tarih_tr(dt.date.fromisoformat(tarih))), "durum": WMO.get(gd["weather_code"][i], "bilinmiyor"),
                "en_yuksek_c": round(gd["temperature_2m_max"][i]), "en_dusuk_c": round(gd["temperature_2m_min"][i]),
                "yagis_olasiligi_yuzde": gd["precipitation_probability_max"][i]}
    c = f.get("current") or {}
    return {"yer": yer, "simdi_c": round(c.get("temperature_2m", 0)), "durum": WMO.get(c.get("weather_code"), "bilinmiyor"),
            "ruzgar_kmsa": round(c.get("wind_speed_10m", 0)),
            **({"bugun_en_yuksek_c": round(gd["temperature_2m_max"][0]), "bugun_en_dusuk_c": round(gd["temperature_2m_min"][0]),
                "yagis_olasiligi_yuzde": gd["precipitation_probability_max"][0]} if gunler else {})}


VARSAYILAN = [saat_tarih, zamanlayici_kur, zamanlayicilar, zamanlayici_iptal, hesapla, vikipedide_ara, hava_durumu]
