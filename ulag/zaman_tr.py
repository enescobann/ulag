"""Türkçe konuşma dilindeki zaman ifadesini tarihe çevirir (araç çağırma, S9; report/mimari/arac/PLAN.md).

Neden: Qwen3.5-4B eğitimsiz hâlde takvim hesabını ve sayı sözcüğünden saat kurmayı güvenilir yapamıyor (A0, 23 Ara: "yarın" →
2027-01-01, "yedi kırk beş" → 07:35, "öğlen bir" → 12:00). Model ifadeyi olduğu gibi verir, hesap burada yapılır.

  coz("haftaya pazartesi sabah yedi kırk beş", simdi)  → datetime(2026, 12, 28, 7, 45)
  coz("yarım saat sonra", simdi)                       → simdi + 30 dk
  coz("bir şey", simdi)                                → None (çözülemedi: kullanıcıya sorulur)

Kurallar (bilinçli ve sınırlı):
- Gün: bugün / bu akşam / yarın / öbür gün / ertesi gün; gün adı (haftaya + gün adı = önümüzdeki haftanın o günü; yalnız gün adı = en
  yakın gelecek o gün, bugünse ve saat geçmediyse bugün); "25 aralık", "yılbaşı akşamı" (31 Aralık), "haftaya" (7 gün sonra).
- Saat: "7:30", "yedi buçuk", "yedi kırk beş", "sekize çeyrek var", "dokuzu çeyrek geçe", "sekize on var", "on iki".
  Dönem: sabah, öğle / öğlen / öğleden sonra (1–6 → +12), akşam (1–11 → +12), gece (6–11 → +12; 12 → 0).
  Dönem yoksa: 1–6 arası saatler öğleden sonra sayılır (alarm için sabah: tur="alarm").
- Göreli süre: "N saat / dakika / saniye sonra", "yarım saat sonra", "bir buçuk saat sonra".
- Gün verilip saat geçmişse ertesi güne değil, o güne yazılır; gün verilmeyip saat bugün geçmişse yarına.
"""
import datetime as dt
import re

BIRLER = {"bir": 1, "iki": 2, "üç": 3, "dört": 4, "beş": 5, "altı": 6, "yedi": 7, "sekiz": 8, "dokuz": 9}
ONLAR = {"on": 10, "yirmi": 20, "otuz": 30, "kırk": 40, "elli": 50}
SAYI = {**BIRLER, **ONLAR}
EKLER = ("", "e", "a", "ye", "ya", "de", "da", "te", "ta", "i", "ı", "u", "ü", "yi", "yı", "yu", "yü", "den", "dan", "ten", "tan", "ü")
GUNLER = ["pazartesi", "salı", "çarşamba", "perşembe", "cuma", "cumartesi", "pazar"]
AYLAR = ["ocak", "şubat", "mart", "nisan", "mayıs", "haziran", "temmuz", "ağustos", "eylül", "ekim", "kasım", "aralık"]


def _kucuk(s): return s.replace("I", "ı").replace("İ", "i").lower()


def _sayi_tok(w):
    """'yediye' → (7, 'ye'); 'kırk' → (40, ''); sayı değilse None. Rakamla yazılmışı da tanır ('8de')."""
    m = re.fullmatch(r"(\d+)'?(\w*)", w)
    if m: return int(m.group(1)), m.group(2)
    for kok in sorted(SAYI, key=len, reverse=True):
        if w.startswith(kok) and w[len(kok):] in EKLER: return SAYI[kok], w[len(kok):]
    return None


def _sayilari_birlestir(toklar):
    """['on', 'ikide'] → [(12, 'de')]; ['kırk', 'beşe'] → [(45, 'e')]; sayı olmayan sözcük olduğu gibi kalır."""
    out = []
    for w in toklar:
        s = _sayi_tok(w)
        if s and out and isinstance(out[-1], tuple) and out[-1][1] == "" and out[-1][0] in ONLAR.values() and s[0] < 10:
            out[-1] = (out[-1][0] + s[0], s[1])
        else: out.append(s if s else w)
    return out


def _saat(T):
    """Belirteç listesinden (saat, dakika) ve dönem sözcüğü. Bulunamazsa (None, None, dönem)."""
    donem = next((w for w in T if isinstance(w, str) and re.match(r"(sabah|öğle|öğlen|akşam|gece|ikindi)", w)), None)
    if donem: donem = re.match(r"(sabah|öğleden|öğle|öğlen|akşam|gece|ikindi)", donem).group(1)
    yedek = None                                        # çıplak sayı ("bir de" → 1) yalnız başka aday yoksa
    for i, w in enumerate(T):
        if not isinstance(w, tuple): continue
        nxt = T[i + 1] if i + 1 < len(T) else None; n2 = T[i + 2] if i + 2 < len(T) else None
        onceki = T[i - 1] if i > 0 else None
        if isinstance(nxt, str) and re.match(r"(saat|dakika|saniye|gün|hafta)", nxt): continue     # süre ya da tarih, saat değil
        if isinstance(nxt, str) and nxt in AYLAR or (isinstance(nxt, str) and any(nxt.startswith(a) for a in AYLAR)): continue
        if w[0] > 24: continue
        h, ek = w
        if isinstance(nxt, str) and nxt.startswith("buçu"): return h, 30, donem
        var_mi = isinstance(n2, str) and re.match(r"(var|kala)", n2); gece_mi = isinstance(n2, str) and n2.startswith("geçe")   # ekli: "geçeye", "kala"
        if isinstance(nxt, str) and nxt == "çeyrek":
            if var_mi: return (h - 1) % 24, 45, donem
            if gece_mi: return h, 15, donem
        if isinstance(nxt, tuple) and var_mi: return (h - 1) % 24, 60 - nxt[0], donem
        if isinstance(nxt, tuple) and gece_mi: return h, nxt[0], donem
        if isinstance(nxt, tuple) and nxt[0] < 60 and ek == "": return h, nxt[0], donem
        if ek or (isinstance(onceki, str) and onceki == "saat"): return h, 0, donem
        if donem and yedek is None: yedek = (h, 0, donem)
    return yedek or (None, None, donem)


def _donem_uygula(h, donem, tur):
    if donem in ("öğle", "öğlen", "öğleden", "ikindi"): return h + 12 if 1 <= h <= 6 else h
    if donem == "akşam": return h + 12 if 1 <= h <= 11 else h
    if donem == "gece": return h + 12 if 6 <= h <= 11 else 0 if h == 12 else h
    if donem == "sabah": return 0 if h == 12 else h
    if tur == "alarm": return h
    return h + 12 if 1 <= h <= 6 else h


def coz(ifade, simdi, tur=None, saat_zorunlu=False):
    """Zaman ifadesini datetime'a çevir; çözülemezse None. simdi: datetime. tur="alarm": dönemsiz 1–6 sabah sayılır.
    saat_zorunlu: saat söylenmemişse (yalnız "yarın", "yarın sabah erken") None; alarm/hatırlatma saati tahmin edilmez, sorulur."""
    s = _kucuk(ifade); s = re.sub(r"[^\w:]+", " ", s)
    m = re.search(r"(\d{1,2}):(\d{2})", s); hm = (int(m.group(1)), int(m.group(2))) if m else None
    s = re.sub(r"(\d{1,2}):(\d{2})", " ", s)
    T = _sayilari_birlestir(s.split())
    # göreli süre
    sure = dt.timedelta()
    for i, w in enumerate(T):
        nxt = T[i + 1] if i + 1 < len(T) else ""
        if isinstance(w, str) and w == "yarım" and isinstance(nxt, str) and nxt.startswith("saat"): sure += dt.timedelta(minutes=30)
        if isinstance(w, tuple) and isinstance(nxt, str):
            ek = 0.5 if (i + 2 < len(T) and isinstance(T[i + 2], str) and T[i + 2].startswith("buçu")) else 0
            if nxt.startswith("saat") and any(isinstance(x, str) and x in ("sonra", "içinde", "sonrasına", "sonraya") for x in T[i:]):
                sure += dt.timedelta(hours=w[0] + ek)
            elif nxt.startswith("dakika"): sure += dt.timedelta(minutes=w[0])
            elif nxt.startswith("saniye"): sure += dt.timedelta(seconds=w[0])
        if isinstance(w, str) and w == "buçuk" and i + 1 < len(T) and isinstance(T[i + 1], str) and T[i + 1].startswith("saat") and i > 0 and isinstance(T[i - 1], tuple):
            pass                                            # "bir buçuk saat": yukarıda ek ile sayıldı
    if sure and any(isinstance(x, str) and re.match(r"(sonra|içinde|sonrasına|sonraya)", x) for x in T):
        return (simdi + sure).replace(second=0, microsecond=0) if sure >= dt.timedelta(minutes=1) else simdi + sure
    # gün
    gun = None; kelimeler = [w for w in T if isinstance(w, str)]
    if any(w.startswith("yarın") for w in kelimeler): gun = simdi.date() + dt.timedelta(days=1)
    elif "öbür" in kelimeler or "ertesi" in kelimeler: gun = simdi.date() + dt.timedelta(days=2)
    elif any(w.startswith("bugün") for w in kelimeler) or "bu" in kelimeler and any(w.startswith(("akşam", "gece", "sabah", "öğle")) for w in kelimeler):
        gun = simdi.date()
    haftaya = any(w.startswith("haftaya") for w in kelimeler) or ("gelecek" in kelimeler and any(w.startswith("hafta") for w in kelimeler))
    gad = next((GUNLER.index(g) for w in kelimeler for g in sorted(GUNLER, key=len, reverse=True) if w.startswith(g) and
                (len(w) == len(g) or w[len(g):] in ("ya", "ye", "da", "de", "ki", "günü", "sı", "si", "yı", "yi", "a", "e", "dan", "den"))), None)
    if gad is not None:
        bas = simdi.date()
        if haftaya: gun = bas - dt.timedelta(days=bas.weekday()) + dt.timedelta(days=7 + gad)
        else:
            fark = (gad - bas.weekday()) % 7; gun = bas + dt.timedelta(days=fark)
    elif haftaya and gun is None: gun = simdi.date() + dt.timedelta(days=7)
    if any(w.startswith("yılbaşı") for w in kelimeler):
        gun = dt.date(simdi.year, 12, 31) if any(w.startswith(("akşam", "gece")) for w in kelimeler) else dt.date(simdi.year + 1, 1, 1)
    for i, w in enumerate(T):
        if isinstance(w, tuple) and i + 1 < len(T) and isinstance(T[i + 1], str):
            ay = next((k for k, a in enumerate(AYLAR) if T[i + 1].startswith(a)), None)
            if ay is not None and 1 <= w[0] <= 31:
                y = simdi.year + (1 if (ay + 1, w[0]) < (simdi.month, simdi.day) else 0); gun = dt.date(y, ay + 1, w[0])
    # saat
    if hm: h, mi, donem = hm[0], hm[1], _saat(T)[2]
    else: h, mi, donem = _saat(T)
    if h is None:
        if gun is None or saat_zorunlu: return None
        h, mi = {"sabah": (9, 0), "öğle": (12, 0), "öğlen": (12, 0), "öğleden": (15, 0), "akşam": (19, 0), "gece": (22, 0)}.get(donem, (None, None))
        if h is None: return dt.datetime.combine(gun, dt.time(0, 0)) if gun else None
    elif not hm or h <= 12: h = _donem_uygula(h, donem, tur)
    t = dt.datetime.combine(gun or simdi.date(), dt.time(h % 24, mi))
    if gun is None and t <= simdi: t += dt.timedelta(days=1)
    return t


def tarih_mi(ifade):
    """Yalnız gün mü verilmiş (saat yok)? hava durumu gibi tarih isteyen araçlar için."""
    s = _kucuk(ifade)
    return not re.search(r"\d{1,2}:\d{2}|saat|buçuk|sabah|öğle|akşam|gece|dakika", s)


def sure_coz(ifade):
    """Süre ifadesini saniyeye çevir: "iki dakika otuz saniye" → 150, "yarım saat" → 1800, "bir buçuk saat" → 5400,
    "çeyrek saat" → 900, "90" → 90 (çıplak sayı saniye). Çözülemezse None."""
    s = re.sub(r"[^\w]+", " ", _kucuk(str(ifade)))
    if re.fullmatch(r"\s*\d+\s*", s): return int(s)
    T = _sayilari_birlestir(s.split()); top = 0.0; bulundu = False
    BIRIM = (("saat", 3600), ("dakika", 60), ("dk", 60), ("saniye", 1), ("sn", 1))
    for i, w in enumerate(T):
        nxt = T[i + 1] if i + 1 < len(T) else None
        if isinstance(w, str) and w in ("yarım", "çeyrek") and isinstance(nxt, str):
            b = next((c for k, c in BIRIM if nxt.startswith(k)), None)
            if b: top += b * (0.5 if w == "yarım" else 0.25); bulundu = True
        if isinstance(w, tuple):
            ek = 0.5 if isinstance(nxt, str) and nxt.startswith("buçu") else 0
            birim_w = T[i + 2] if ek and i + 2 < len(T) else nxt
            b = next((c for k, c in BIRIM if isinstance(birim_w, str) and birim_w.startswith(k)), None)
            if b: top += b * (w[0] + ek); bulundu = True
    return int(round(top)) if bulundu else None
