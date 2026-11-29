"""ulag/norm.py — Türkçe metin normalleştirici (MIMARI §3.4; S2 PLAN §2.5 "normalleştirici v0"). torch'suz, saf Python.

Üç kip (aynı modül; ulag/tts.py `normalize()` bunları modül bayraklarıyla seçer):
  S1      normalize(t, md_stars=False, v0=False)  S1 CPU ajanının kuralları (_normalize_core): tam sayı, binlik, ondalık, yüzde, saat,
          sıra sayısı, kesme işaretli ek, birim, para, kısaltma sözlüğü. ULAG_S1_KIPI=1 ile varsayılan budur (S1 / S1-D yeniden üretimi).
  Adım0   normalize(t, md_stars=True, v0=False)   S1 + markdown yıldızları (12 Kasım kararı; 13 Kasım düzeltmesiyle işleç yıldızı
          "3*4" → "üç çarpı dört", "2**3" → "iki üzeri üç"). Adım0'ın ulag/tts.py'deki kodunun AYNISI (_normalize_adim0; kopyalandı,
          kaynak: runs/s2/once/tts.py.0139). ULAG_NORM_V0=0 ile varsayılan budur.
  v0      normalize(t)  (S2 varsayılanı)            Adım0 + aşağıdaki geçişler. Eşleme [(yazılı_baş, yazılı_son, söylenen)] her
          kipte döner; değişmez: yazılı metin aralıklarla yeniden kurulunca söylenen metin çıkar (rebuild(t, spans) == söylenen).

v0 geçişleri (sırayla; her biri çalışma metninde değiştirme listesi üretir, karakter başına yazılı aralık tutulur, sonda aralıklar
yazılı metne geri eşlenir; bkz. _Work):
  1 şablon ve düşünme belirteçleri: <think>…</think> bloğu (kapanmamışsa metin sonuna kadar), tek başına </think>, <|…|> (rol adıyla),
    <tool_call> vb. silinir (güvenlik ağı; sızıntı K4'te ayrıca sayılır).
  2 kod: ``` çitli blok (içeriğiyle) silinir; satır içi kodun ters tırnakları silinir, İÇERİĞİ OKUNUR (PLAN §2.5 "satır içi kod
    silinir" diyor; "`ls` komutunu çalıştır" → "komutunu çalıştır" anlamı yok ettiği için içerik okunur — rapora sapma olarak yazıldı).
  3 satır düzeyi markdown: yatay çizgi ve tablo ayırıcı satırı silinir; başlık (#), alıntı (>), liste imi (-, *, +, •, "1.", "1)")
    satır başında silinir; tablo satırında baştaki/sondaki | silinir, içteki | → ", ". Satır sonu: önceki karakter noktalama değilse
    ". " (cümle sınırı), noktalamaysa " " (geçiş 13).
  4 bağlantı: [metin](url) → metin, ![alt](url) → alt; parça sınırına düşen yarım bağlantı ("](url)", tek "[" / "]") silinir;
    çıplak URL → "bağlantı"; e-posta → "e-posta adresi" (seçim altın örneklerle; rapor).
  5 vurgu: ~~, _x_ / __x__ altçizgileri silinir.
  6 emoji ve semboller: emoji, varyasyon seçicileri (U+FE0E/F), ZWJ, ten rengi, bayrak harfleri, ©®™ silinir; oklar silinir.
  7 yıldızlar (Adım0 kuralıyla aynı): rakamlar arası "*" / "**" işleç → " çarpı " / " üzeri ", kalan yıldızlar silinir. Ardından
    satır düzeyi geçiş (3) bir kez daha (yıldız silinince açığa çıkan "-**x" → "- x" gibi işaretler; normalize(normalize(x)) == normalize(x)).
  8 sayı + sembol: tarih ("12.11.2026", "12/11/2026", "2026-11-12" → "on iki kasım iki bin yirmi altı", ek yıla: "'da" →
    "altıda"); bileşik birim ("100 km/sa" → "saatte yüz kilometre"); "50%" → "yüzde elli"; aralık ("5-10" → "beş ila on"; TDK: aralık
    tiresi "ila" okunur; ardında "=" varsa çıkarma: "5 - 3 = 2" → "beş eksi üç eşittir iki"); eksi işareti ("−5 °C", " -5" → "eksi
    beş"); kesir ("3/4" → "dörtte üç"); "3x4" / "×" → "çarpı"; "+" → "artı", "=" → "eşittir", "÷" → "bölü", "±" → "artı eksi",
    "≈" / "~" (sayı önünde) → "yaklaşık", "^" (rakamlar arası) → "üzeri", ² / ³ → "kare" / "küp", ½ ¼ ¾; baştaki sıfırlar
    ("0532" → "sıfır beş yüz otuz iki", "007" → "sıfır sıfır yedi"); 16+ haneli dizi rakam rakam.
  9 Romen rakamı (yalnız I/V/X, 1–39): noktalı çok harfli ("II. Mehmet" → "ikinci Mehmet", "XIX. yüzyıl"), tek harfli ancak bağlam
    kelimesiyle ("I. Dünya Savaşı"), noktasız ancak "yüzyıl" / "asır" önünde.
 10 S1 çekirdeği (_normalize_core) genişletilmiş birim ve kısaltma sözlüğüyle (UNITS_V0, ABBR_V0): "5 km'den" → "beş kilometreden",
    "m²" → "metrekare", "M.Ö." → "milattan önce" …
 11 büyük harf kısaltma: sözlük (ACR: "NATO" → "nato", "ÖSYM" → "ö se ye me", "YÖK" → "yök"); sözlükte yoksa ünlüsüz ya da ≤3 harf
    → harf harf (TDK harf adları; H "ha"), eki son harfe bitişir ("ABD'de" → "a be dede"); yoksa küçük harfle kelime ("ASELSAN'ın" →
    "aselsanın", "ÖNEMLİ" → "önemli"). Kısa Türkçe kelimeler (ÇOK, BU, VE …) kelime okunur. Yalnız I/V/X'ten oluşan belirteç dokunulmaz.
 12 artık işaretler: aralıklı tire / uzun tire / | / • → ", "; harfler arası "/" → " ".
 13 boşluk: satır sonu (geçiş 3), çoklu boşluk tek, noktalama önündeki boşluk, baştaki noktalama, yinelenen virgül.

Parçalayıcıyla ilişki (ulag/tts.Chunker, v0): md_marker(belirteç, satır_başı) markdown işaretini ve yalnız-emoji belirteçlerini
"kelime değil" sayar (Adım0'ın yıldız saydamlığının genellemesi); satır başı bilgisi parça metninde "\\n" olarak korunur; satır
ORTASINDAN başlayan parçanın metni bir boşlukla başlar (sözleşme: baştaki boşluk = satır başı değil; ilk satıra satır başı işaret
kuralları uygulanmaz, "3. Sonra" parça başında da "üç. Sonra" okunur), böylece
parça parça normalize ile bütün metne uygulanan normalize aynı kuralları görür (yalnız parça sınırına düşen satır sonu noktası farkı
kalabilir; 75 --part unit bunu ölçer).
"""
import os, re

S1_KIPI = os.environ.get("ULAG_S1_KIPI") == "1"
MD_STARS = not S1_KIPI                                            # Adım0 (12 Kasım kararı)
V0 = (not S1_KIPI) and os.environ.get("ULAG_NORM_V0", "1") != "0"   # S2 normalleştirici v0 (PLAN §2.5)

# =====================================================================================================================
# Türkçe sayılar (S1; ulag/tts.py'den taşındı, değiştirilmedi)
ONES = ["", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
TENS = ["", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"]
SCALES = ["", "bin", "milyon", "milyar", "trilyon", "katrilyon", "kentilyon"]
VOW = "aeıioöuü"; BACK = "aıou"; ROUND = "oöuü"


def _three(n):
    h, t, o = n // 100, n // 10 % 10, n % 10; w = []
    if h: w += ([ONES[h]] if h > 1 else []) + ["yüz"]
    if t: w.append(TENS[t])
    if o: w.append(ONES[o])
    return w


def spell_int(n):
    """Boşluklu Türkçe yazım: 1234 → 'bin iki yüz otuz dört'; 1000 → 'bin'; 1000000 → 'bir milyon'."""
    n = int(n)
    if n == 0: return "sıfır"
    if n < 0: return "eksi " + spell_int(-n)
    w, g = [], 0
    while n:
        n, r = divmod(n, 1000)
        if r:
            if g >= len(SCALES): raise ValueError("sayı çok büyük")
            part = [] if (g == 1 and r == 1) else _three(r)
            w = part + ([SCALES[g]] if g else []) + w
        g += 1
    return " ".join(w)


def _last_vowel(w):
    for c in reversed(w.lower()):
        if c in VOW: return c
    return "e"


def _harm4(w):
    """4'lü ünlü uyumu (ı/i/u/ü) son ünlüye göre."""
    v = _last_vowel(w)
    return ("u" if v in ROUND else "ı") if v in BACK else ("ü" if v in ROUND else "i")


def ordinal(words):
    """'üç' → 'üçüncü'; 'dört' → 'dördüncü'; 'altı' → 'altıncı'; son kelimeye -(I)ncI."""
    ws = words.split(); last = ws[-1]; h = _harm4(last)
    if last == "dört": last = "dörd"
    ws[-1] = last + ("" if last[-1] in VOW else h) + "nc" + h
    return " ".join(ws)


def attach_suffix(words, suf):
    """Kesme işaretli ek: yazılı ek zaten söylenen sayıya uyumlu yazılır ("5'te", "6'da"); yalnız ünsüz yumuşaması:
    'dört' + ünlüyle başlayan ek → 'dörd'. ("üç", "kırk" gibi tek heceliler yumuşamaz: "üçü", "kırkı".)"""
    if not suf: return words
    ws = words.split(); last = ws[-1]
    if last == "dört" and suf[0] in VOW: last = "dörd"
    ws[-1] = last + suf
    return " ".join(ws)


def locative(words):
    """Bulunma eki (-DA): 'dört' → 'dörtte', 'iki' → 'ikide', 'altı' → 'altıda' (kesir paydası: "3/4" → "dörtte üç")."""
    last = words.split()[-1]
    return words + ("t" if last[-1] in "fstkçşhp" else "d") + ("a" if _last_vowel(last) in BACK else "e")


UNITS = {"km": "kilometre", "cm": "santimetre", "mm": "milimetre", "m": "metre", "kg": "kilogram", "mg": "miligram", "g": "gram",
         "ml": "mililitre", "lt": "litre", "l": "litre", "TL": "lira", "°C": "derece", "°": "derece", "dk": "dakika", "sn": "saniye",
         "sa": "saat", "GB": "gigabayt", "MB": "megabayt", "kHz": "kilohertz", "Hz": "hertz", "kW": "kilovat", "W": "vat"}
CURRENCY = {"$": "dolar", "€": "avro", "₺": "lira", "£": "sterlin"}
ABBR = {"vb.": "ve benzeri", "vs.": "vesaire", "Dr.": "doktor", "Prof.": "profesör", "Doç.": "doçent", "örn.": "örneğin",
        "bkz.": "bakınız", "yy.": "yüzyıl", "No.": "numara", "Av.": "avukat", "Sn.": "sayın", "Mah.": "mahallesi",
        "Cad.": "caddesi", "Sok.": "sokağı", "Tel.": "telefon", "&": "ve"}
# v0 eklemeleri (yalnız v0 kipinde; S1 / Adım0 sözlükleri değişmedi)
UNITS_V0 = dict(UNITS, **{"m²": "metrekare", "km²": "kilometrekare", "cm²": "santimetrekare", "m³": "metreküp", "cm³": "santimetreküp",
                          "°F": "fahrenhayt", "kcal": "kilokalori", "TB": "terabayt", "KB": "kilobayt", "ms": "milisaniye",
                          "mAh": "miliamper saat", "V": "volt", "gr": "gram", "cl": "santilitre", "dl": "desilitre", "nm": "nanometre",
                          "GHz": "gigahertz", "MHz": "megahertz", "kWh": "kilovat saat", "Mbps": "megabit"})
ABBR_V0 = dict(ABBR, **{"M.Ö.": "milattan önce", "M.S.": "milattan sonra", "A.Ş.": "anonim şirketi", "T.C.": "te ce",
                        "Ltd.": "limitet", "Şti.": "şirketi", "vd.": "ve diğerleri", "Yrd.": "yardımcı", "Bkz.": "bakınız",
                        "Örn.": "örneğin"})
_L = "a-zçğıöşüA-ZÇĞİÖŞÜâîû"
_TIME = re.compile(r"(?<![\d.,:])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])")


def _num_re(units):
    alt = "|".join(sorted(map(re.escape, units), key=len, reverse=True))
    return re.compile(
        rf"(?P<pre>[%$€₺£])?(?<![\d.,])(?P<int>\d{{1,3}}(?:\.\d{{3}})+(?!\d)|\d+)"
        rf"(?:(?P<dsep>[.,])(?P<frac>\d+))?"
        rf"(?P<ord>\.(?=\s+[a-zçğıöşü]))?"
        rf"(?:(?P<sp>\s?)(?P<unit>{alt})(?![{_L}\d]))?"
        rf"(?:['’](?P<suf>[a-zçğıöşü]+))?")


def _abbr_re(abbr):
    return re.compile(r"(?<![\w.])(" + "|".join(map(re.escape, sorted(abbr, key=len, reverse=True))) + r")(?![\w])")


_NUM = _num_re(UNITS); _ABBR = _abbr_re(ABBR)
_NUM_V0 = _num_re(UNITS_V0); _ABBR_V0 = _abbr_re(ABBR_V0)


def _num_words(m, units=UNITS, harm=False):
    g = m.groupdict(); i = int(g["int"].replace(".", "")); w = spell_int(i)
    if g["frac"] is not None:
        f = g["frac"]; lead0 = len(f) - len(f.lstrip("0"))
        w = f"{w} virgül " + " ".join(["sıfır"] * lead0 + ([spell_int(int(f))] if f.strip("0") else []))
    if g["ord"]: w = ordinal(w)
    if g["pre"] == "%": w = "yüzde " + w
    if g["unit"]: w = w + " " + units[g["unit"]]
    if g["pre"] in CURRENCY: w = w + " " + CURRENCY[g["pre"]]
    if harm and g["suf"]: return attach_suffix(w, harmonize(w, g["suf"]))   # v0: ek söylenen son kelimeye uyar ("1.250 TL'ye" → "liraya")
    return attach_suffix(w, g["suf"])


def _normalize_core(text, v0=False):
    """S1 normalleştiricisi (yıldız işlemesiz). v0=True: genişletilmiş birim / kısaltma sözlüğü ve büyük sayı koruması (S1 kodu aynı)."""
    num, abbr, units, ab = (_NUM_V0, _ABBR_V0, UNITS_V0, ABBR_V0) if v0 else (_NUM, _ABBR, UNITS, ABBR)
    spans = []
    for m in _TIME.finditer(text):
        h, mi = int(m.group(1)), int(m.group(2))
        spans.append((m.start(), m.end(), spell_int(h) + " " + ("sıfır " + spell_int(mi) if 0 < mi < 10 else spell_int(mi) if mi else "sıfır sıfır")))
    taken = lambda a, b: any(a < e and s < b for s, e, _ in spans)     # noqa: E731
    for m in num.finditer(text):
        if not m.group("int") or taken(m.start(), m.end()): continue
        if v0 and len(m.group("int").replace(".", "")) > 21:              # spell_int sınırı (10^21): rakam rakam
            spans.append((m.start(), m.end(), " ".join(spell_int(int(c)) for c in m.group(0) if c.isdigit()))); continue
        spans.append((m.start(), m.end(), _num_words(m, units, harm=v0)))
    for m in abbr.finditer(text):
        if not taken(m.start(), m.end()): spans.append((m.start(), m.end(), ab[m.group(1)]))
    spans.sort(); out = []; k = 0
    for s, e, w in spans: out.append(text[k:s]); out.append(w); k = e
    out.append(text[k:])
    return "".join(out), spans


# =====================================================================================================================
# Adım0 (ulag/tts.py 13 Kasım sürümünden aynen; runs/s2/once/tts.py.0139)
_STAR = re.compile(r"\*+")
# İşleç yıldızı (inceleme B3): iki rakam arasında, iki yanda ya hiç ya tek boşluk/sekme. Simetri şartı vurgu kapanışını ayırır:
# "**5** 3" ("5**" + boşluk + "3") işleç değildir. Satır sonu boşluk sayılmaz ("5\n* 20" liste imidir).
_STAR_OP = re.compile(r"(?<=\d)(?:\*{1,2}|[ \t]\*{1,2}[ \t])(?=\d)")
STAR_OP = {"*": "çarpı", "**": "üzeri"}


def _normalize_adim0(text):
    """Adım0 normalize() (MD_STARS açık): vurgu yıldızları silinir, rakamlar arasındaki işleç yıldızı "çarpı" / "üzeri" okunur."""
    if "*" not in text: return _normalize_core(text)
    ops = [(m.start(), m.end(), " " + STAR_OP[m.group().strip(" \t")] + " ") for m in _STAR_OP.finditer(text)]
    core, pos, k = [], [], 0                                             # pos[i]: çekirdek metnin i. karakterinin yazılı aralığı
    for s, e, w in ops + [(len(text), len(text), "")]:
        for i in range(k, s):
            if text[i] != "*": core.append(text[i]); pos.append((i, i + 1))
        for ch in w: core.append(ch); pos.append((s, e))                 # işlecin söylenen kelimesi yazılı yıldız aralığına bağlanır
        k = e
    spoken, cs = _normalize_core("".join(core))
    spans = [(pos[s][0], pos[e - 1][1], w) for s, e, w in cs]            # kural aralıkları boş değil (e > s)
    inside = lambda a, b: any(s < b and a < e for s, e, _ in spans)     # noqa: E731
    spans += [x for x in ops if not inside(x[0], x[1])]
    spans += [(m.start(), m.end(), "") for m in _STAR.finditer(text) if not inside(m.start(), m.end())]
    spans.sort()
    return spoken, spans


# =====================================================================================================================
# v0
class _Work:
    """Çalışma metni s; pos[i] = s[i]'nin yazılı metindeki aralığı (a, b); ident[i] = s[i] yazılı metnin a. karakterinin değişmemiş
    kopyası. apply(değiştirmeler): sıralı, örtüşmesiz (baş, son, yeni) — baş < son (boş aralığa ekleme yok; ekleme komşu karakter
    değiştirilerek yapılır). spans(): değişen yazılı aralıklar (örtüşenler birleşir), rebuild(yazılı, spans) == s."""

    def __init__(self, text):
        self.s = text; self.pos = [(i, i + 1) for i in range(len(text))]; self.ident = [True] * len(text); self.dele = []

    def apply(self, repl):
        repl = [r for r in repl if r[0] < r[1] and self.s[r[0]:r[1]] != r[2]]
        if not repl: return
        out, pos, idn, k = [], [], [], 0
        for s, e, w in repl:
            assert s >= k, ("örtüşen değiştirme", s, k)
            out.append(self.s[k:s]); pos += self.pos[k:s]; idn += self.ident[k:s]
            a, b = self.pos[s][0], self.pos[e - 1][1]
            if w: out.append(w); pos += [(a, b)] * len(w); idn += [False] * len(w)
            else: self.dele.append((a, b))
            k = e
        out.append(self.s[k:]); pos += self.pos[k:]; idn += self.ident[k:]
        self.s = "".join(out); self.pos = pos; self.ident = idn

    def sub(self, rx, fn):
        """rx eşleşmelerinin her biri için fn(m) → yeni metin (None: dokunma)."""
        rep = []
        for m in rx.finditer(self.s):
            w = fn(m)
            if w is not None: rep.append((m.start(), m.end(), w))
        self.apply(rep)

    def spans(self):
        items, i, n = [], 0, len(self.s)
        while i < n:
            if self.ident[i]: i += 1; continue
            j, r = i, self.pos[i]
            while j < n and not self.ident[j] and self.pos[j] == r: j += 1
            items.append([r[0], r[1], self.s[i:j]]); i = j
        items += [[a, b, ""] for a, b in self.dele]
        items.sort(key=lambda x: (x[0], x[1])); out = []
        for a, b, w in items:
            if out and a < out[-1][1]: out[-1][1] = max(out[-1][1], b); out[-1][2] += w
            else: out.append([a, b, w])
        return [tuple(x) for x in out]


# --- 1 şablon / düşünme
_THINK_BLOCK = re.compile(r"<think>.*?(?:</think>|\Z)", re.S)     # kapanmayan blok sonuna kadar (parçalayıcının düşünme kipiyle aynı)
_TMPL = re.compile(r"<\|im_start\|>(?:system|user|assistant)?[ \t]*\n?|</?think>|<\|[^|<>\s]{1,40}\|>|</?tool_(?:call|response)>")
# --- 2 kod
_FENCE = re.compile(r"```.*?(?:```|\Z)", re.S)
_ICODE = re.compile(r"`([^`\n]+)`")
# --- 3 satır düzeyi
_LINE = re.compile(r"[^\n]*")
_HR = re.compile(r"[ \t]*(?:[-*_=][ \t]*){3,}")
_TSEP = re.compile(r"[ \t]*\|?(?:[ \t]*:?-{2,}:?[ \t]*\|)+(?:[ \t]*:?-{2,}:?[ \t]*)?\|?[ \t]*|[ \t]*\|[ \t|:-]*")
_HEAD = re.compile(r"[ \t]*#{1,6}(?:[ \t]+|$)")
_QUOTE = re.compile(r"[ \t]*(?:>[ \t]?)+")
_LIST = re.compile(r"[ \t]*(?:[-*+•·▪◦‣–—]|\d{1,3}\)|\d{1,3}\.(?=[ \t]+[^a-zçğıöşü \t]))[ \t]+")   # "3. sırada" sıra sayısıdır (S1 kuralı)
# --- 4 bağlantı
_IMG = re.compile(r"!\[([^\]\n]*)\]\([^)\s]*\)")
_LINK = re.compile(r"\[([^\]\n]+)\]\([^)\s]*\)")
_LINK_TAIL = re.compile(r"\]\([^)\s]*\)")
_BRACK = re.compile(r"[\[\]]")
_URL = re.compile(r"(?:https?://|www\.)[^\s<>\"'’()\[\]]+")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_SUFX = re.compile(r"['’](?P<suf>[a-zçğıöşü]+)")
# --- 5 vurgu
_STRIKE = re.compile(r"~~")
_UND_OPEN = re.compile(r"(?<![\w])_{1,3}(?=[^\s_])")
_UND_CLOSE = re.compile(r"(?<=[^\s_])_{1,3}(?![\w])")
# --- 6 emoji
_ZW = re.compile(r"[\u200B\u200C\u2060\uFEFF\u00AD]+")
_ARROW = re.compile(r"[←-⇿⟰-⟿⤀-⥿]+")


def _is_emoji(ch):
    o = ord(ch)
    return (0x1F000 <= o <= 0x1FAFF or 0x2600 <= o <= 0x27BF or 0x2B00 <= o <= 0x2BFF or 0x2300 <= o <= 0x23FF
            or 0xE000 <= o <= 0xF8FF or o in (0xFE0F, 0xFE0E, 0x200D, 0x20E3, 0x3030, 0x303D, 0x00A9, 0x00AE, 0x2122, 0x2139, 0x24C2)
            or 0xE0020 <= o <= 0xE007F)


_EMOJI = re.compile("[" + "".join(f"\\U{a:08X}-\\U{b:08X}" for a, b in [
    (0x1F000, 0x1FAFF), (0x2600, 0x27BF), (0x2B00, 0x2BFF), (0x2300, 0x23FF), (0xE000, 0xF8FF), (0xE0020, 0xE007F)])
    + "️︎‍⃣〰〽©®™ℹⓂ]+")
# --- 8 sayı + sembol
AYLAR = ["", "ocak", "şubat", "mart", "nisan", "mayıs", "haziran", "temmuz", "ağustos", "eylül", "ekim", "kasım", "aralık"]
_SUF = r"(?:['’](?P<suf>[a-zçğıöşü]+))?"
_DATE_DMY = re.compile(r"(?<![\d.,/])(?P<d>\d{1,2})(?P<s>[./])(?P<m>\d{1,2})(?P=s)(?P<y>\d{4})(?![\d.,]*\d)" + _SUF)
_DATE_ISO = re.compile(r"(?<![\d.,/-])(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})(?![\d])" + _SUF)
CUNIT = {"km/sa": ("saatte", "km"), "km/h": ("saatte", "km"), "m/sn": ("saniyede", "m"), "m/s": ("saniyede", "m")}
_CUNIT = re.compile(r"(?<![\d.,])(?P<n>\d+(?:[.,]\d+)?)[ \t]?(?P<u>km/sa|km/h|m/sn|m/s)(?![\w/])")
_PCT_AFTER = re.compile(r"(?<![\d.,%])(?P<n>\d+(?:[.,]\d+)?(?:[ \t]?[-–][ \t]?\d+(?:[.,]\d+)?)?)[ \t]?%")
_URANGE = re.compile(r"(?<=\d)(?P<u>[ \t]?(?:°C|°F|°|%))[ \t]*[-–][ \t]*(?=\d)")
_RANGE = re.compile(r"(?<=\d)(?P<a>[ \t]?)(?P<d>[-–])(?P<b>[ \t]?)(?=\d)")
_UMINUS = re.compile(r"−[ \t]?(?=\d)")
_NEG = re.compile(r"(?:^|(?<=[\s(\[]))[-–](?=\d)")
_FRAC = re.compile(r"(?<![\d.,/])(?P<a>\d{1,3})/(?P<b>\d{1,3})(?![\d/.,]*\d)" + _SUF)
_MULX = re.compile(r"(?<=\d)[ \t]?[x×][ \t]?(?=\d)|×")
_LEAD0 = re.compile(r"(?<![\d.,:])(?P<n>0\d+)(?![\d]|[.,:]\d)" + _SUF)
_LONG = re.compile(r"(?<![\d.,])(?P<n>\d{16,})(?![\d])" + _SUF)
_SYM = re.compile(r"[ \t]*(?:\+|=|÷|±|≈)[ \t]*|~[ \t]?(?=\d)|\^(?=[ \t]?\d)|(?<![a-zA-Z°])[²³]|[¹⁰⁴-⁹]+|[½¼¾]")
SYM = {"+": " artı ", "=": " eşittir ", "÷": " bölü ", "±": " artı eksi ", "≈": " yaklaşık ", "^": " üzeri ", "²": " kare", "³": " küp"}
# --- 9 Romen
_ROMAN_V = r"X{0,3}(?:IX|IV|V?I{0,3})"
_ROMAN_CTX = (r"yüzyıl|yy\.|asır|Dünya|bölüm|Bölüm|kısım|sınıf|cilt|dönem|Murat|Mehmet|Selim|Ahmet|Mahmut|Mustafa|Osman|Bayezid|Bayezit|"
              r"Süleyman|Abdülhamit|Abdülhamid|Louis|Henri|Charles|George|Napolyon|Katerina|Petro|Ramses|Frederick|Wilhelm|Lig")
_ROMAN_DOT = re.compile(rf"(?<![\w.])(?P<r>{_ROMAN_V})\.(?=[,;:]?\s+(?P<nx>[^\s*_`~]+))")
_ROMAN_CENT = re.compile(rf"(?<![\w.])(?P<r>{_ROMAN_V})(?=[ \t]+(?:yüzyıl|asır))")
ROMAN = {"I": 1, "V": 5, "X": 10}
# --- 11 kısaltma
LETTER = {"A": "a", "B": "be", "C": "ce", "Ç": "çe", "D": "de", "E": "e", "F": "fe", "G": "ge", "Ğ": "yumuşak ge", "H": "ha", "I": "ı",
          "İ": "i", "J": "je", "K": "ka", "L": "le", "M": "me", "N": "ne", "O": "o", "Ö": "ö", "P": "pe", "Q": "kü", "R": "re",
          "S": "se", "Ş": "şe", "T": "te", "U": "u", "Ü": "ü", "V": "ve", "W": "ve", "X": "iks", "Y": "ye", "Z": "ze"}
ACR = {"MÖ": "milattan önce", "NATO": "nato", "NASA": "nasa", "UNESCO": "unesko", "UNICEF": "unisef", "FIFA": "fifa", "UEFA": "uefa", "YÖK": "yök",
       "ÖSYM": "ö se ye me", "TÜBİTAK": "tübitak", "ASELSAN": "aselsan", "TOKİ": "toki", "ODTÜ": "odtü", "COVID": "kovid",
       "OK": "okey", "FBI": "ef bi ay", "CIA": "si ay ey", "BBC": "bi bi si", "CNN": "si en en", "TÜİK": "tüik", "BOTAŞ": "botaş", "TÜPRAŞ": "tüpraş", "İSKİ": "iski", "ASKİ": "aski", "HAVELSAN": "havelsan"}
ACR_WORD = {"BU", "ŞU", "O", "VE", "DE", "DA", "Kİ", "Mİ", "MI", "MU", "MÜ", "NE", "BEN", "SEN", "BİZ", "SİZ", "ÇOK", "YOK", "VAR", "AMA",
            "İLE", "EN", "HEP", "HER", "BİR", "İKİ", "ÜÇ", "ON", "YÜZ", "BİN", "SON", "İLK", "AZ", "İYİ", "ŞEY", "ALO", "AH", "OH", "EY",
            "HEY", "YA", "SU", "AT", "ET", "EL", "GÖL", "YOL", "GÜN", "AY", "YIL", "AN", "İŞ", "ÖN", "ARA", "UZUN", "DUR", "GEL", "GİT",
            "OL", "AL", "VER", "BAK", "SEÇ", "EVE", "ADI", "SAĞ", "SOL", "ÜST", "ALT", "İÇ", "DIŞ", "YAŞ", "YER", "KİM", "NE", "HANİ"}
_ACRO = re.compile(r"(?<![\w'’-])(?P<w>[A-ZÇĞİÖŞÜQWX]{2,}(?:-[A-ZÇĞİÖŞÜQWX]{2,})*)(?:['’](?P<suf>[a-zçğıöşü]+))?(?![\w-])")
# --- 12, 13
_DASH_SP = re.compile(r"[ \t]+[-–—][ \t]+|[ \t]*[—|•][ \t]*")
_SLASH = re.compile(r"(?<=[^\W\d_])/(?=[^\W\d_])")
_NL = re.compile(r"[ \t]*\n[ \t\n]*")
_WS = re.compile(r"[ \t ]{2,}| ")
_SP_PUNCT = re.compile(r"[ \t]+(?=[.,!?;:…])")
_LEAD_P = re.compile(r"^[\s,;:]+")
_DUP_C = re.compile(r",(?:[ \t]*,)+")
_TERM = ".!?…:;,"


def tr_lower(s): return s.replace("I", "ı").replace("İ", "i").lower()


def roman_val(r):
    if not r or not re.fullmatch(_ROMAN_V, r): return None
    v = 0
    for i, c in enumerate(r):
        x = ROMAN[c]; v += -x if i + 1 < len(r) and ROMAN[r[i + 1]] > x else x
    return v if 1 <= v <= 39 else None


def spell_acronym(w):
    """Büyük harf kısaltma (geçiş 11): sözlük; ünlüsüz ya da ≤3 harf → harf harf; aksi halde küçük harfle kelime."""
    if w in ACR: return ACR[w], ACR[w] in (tr_lower(w),)
    if w in ACR_WORD: return tr_lower(w), True
    if len(w) <= 3 or not any(c in "AEIİOÖUÜ" for c in w): return " ".join(LETTER.get(c, c) for c in w), False
    return tr_lower(w), True


def _p_template(W):
    W.sub(_THINK_BLOCK, lambda m: ""); W.sub(_TMPL, lambda m: "")


def _p_code(W):
    W.sub(_FENCE, lambda m: "")
    rep = []
    for m in _ICODE.finditer(W.s): rep += [(m.start(), m.start() + 1, ""), (m.end() - 1, m.end(), "")]
    W.apply(rep); W.sub(re.compile("`+"), lambda m: "")


def _p_lines(W):
    rep, kinds = [], []                                                 # kinds: satır başına 'struct' (liste/başlık/tablo/çizgi) | 'plain'
    for m in _LINE.finditer(W.s):
        a, b = m.start(), m.end()
        if a == b and (a == len(W.s) or (a > 0 and W.s[a - 1] != "\n" and a != 0)):
            continue                                                    # finditer'in satır sonundaki boş eşleşmesi
        ln = W.s[a:b]; kind = "plain"
        if a == 0 and ln[:1] in (" ", "\t") and W.ident[0] and W.pos[0][0] == 0:   # YAZILI metnin baştaki boşluğu: satır ortasından başlayan parça (Chunker v0
            if "|" in ln:                                               # sözleşmesi) — satır başı işaret kuralları uygulanmaz
                rep += [(a + mm.start(), a + mm.end(), ", ") for mm in re.finditer(r"[ \t]*\|+[ \t]*", ln) if mm.start() > 0]
            kinds.append(kind); continue
        if ln.strip() and _HR.fullmatch(ln): rep.append((a, b, "")); kinds.append("struct"); continue
        if "|" in ln and "-" in ln and _TSEP.fullmatch(ln): rep.append((a, b, "")); kinds.append("struct"); continue
        k = a; again = True
        while again:                                                    # iç içe işaretler ("> - x", "1. > x") sırası ne olursa olsun
            again = False
            for rx in (_QUOTE, _HEAD, _LIST):
                mm = rx.match(W.s, k, b)
                if mm and mm.end() > k:
                    rep.append((k, mm.end(), "")); k = mm.end(); again = True
                    if rx is not _QUOTE: kind = "struct"
        if "|" in W.s[k:b]:                                              # tablo satırı: baştaki/sondaki | silinir, içteki → ", "
            kind = "struct"; seg = W.s[k:b]; ls = len(seg) - len(seg.lstrip(" \t|")); rs = len(seg) - len(seg.rstrip(" \t|"))
            if not seg.strip(" \t|"): rep.append((k, b, ""))
            else:
                if ls: rep.append((k, k + ls, ""))
                inner_a, inner_b = k + ls, b - rs
                for mm in re.finditer(r"[ \t]*\|+[ \t]*", W.s[inner_a:inner_b]):
                    rep.append((inner_a + mm.start(), inner_a + mm.end(), ", "))
                if rs: rep.append((b - rs, b, ""))
        elif W.s[k:b].strip() and re.fullmatch(r"[-–—•·.…,;:!?\s]+", W.s[k:b]):
            rep.append((k, b, ""))                                      # yalnız tire/nokta kalan satır ("-", "> -", "1. -", "…"): söylenecek bir şey yok
        kinds.append(kind)
    rep.sort(); clean = []
    for r in rep:                                                       # üst üste binen silmeleri birleştir
        if clean and r[0] < clean[-1][1]:
            if r[1] > clean[-1][1]: clean[-1] = (clean[-1][0], r[1], clean[-1][2] + r[2])
            continue
        clean.append(r)
    W.apply(clean)
    # sert satır sonu: yapısal bir satırın (liste, başlık, tablo, çizgi) önündeki ya da ardındaki satır sonu cümle sınırıdır; önceki
    # karakter noktalama değilse "\n" → ".\n". (Yumuşak satır sonu geçiş 13'te: sonraki satır küçük harfle başlıyorsa boşluk.)
    nls = [i for i, c in enumerate(W.s) if c == "\n"]; rep = []; last = -1
    for j, i in enumerate(nls):
        if j + 1 >= len(kinds) or not (kinds[j] == "struct" or kinds[j + 1] == "struct"): continue
        if last >= 0 and not W.s[last + 1:i].strip(): continue          # arada yalnız boşluk: nokta zaten kondu
        L = W.s[:i].rstrip(" \t\n*_`~")                                   # vurgu işaretleri henüz silinmedi ("**Malzemeler:**")
        if L and L[-1] not in _TERM: rep.append((i, i + 1, ".\n")); last = i
    W.apply(rep)


def _p_links(W):
    for rx in (_IMG, _LINK):
        rep = []
        for m in rx.finditer(W.s):
            g0, g1 = m.start(1), m.end(1)
            rep += [(m.start(), g0, ""), (g1, m.end(), "")]
        W.apply(rep)
    W.sub(_LINK_TAIL, lambda m: "")
    def with_suf(word, s, e):                                           # "info@x.com'a" → "e-postaya", "x.com'un" → "bağlantının"
        mm = _SUFX.match(W.s, e)
        if not mm: return (s, e, word)
        return (s, mm.end(), word + harmonize(word, mm.group("suf")))
    rep = []
    for m in _URL.finditer(W.s):
        u = m.group(); t = len(u) - len(u.rstrip(".,;:!?"))
        rep.append(with_suf("bağlantı", m.start(), m.end() - t) if not t else (m.start(), m.end() - t, "bağlantı"))
    W.apply(rep)
    W.apply([with_suf("e-posta", m.start(), m.end()) for m in _EMAIL.finditer(W.s)])
    W.sub(_BRACK, lambda m: "")


def _p_emph(W):
    W.sub(_STRIKE, lambda m: "")
    W.sub(_UND_OPEN, lambda m: ""); W.sub(_UND_CLOSE, lambda m: "")


def _p_emoji(W):
    def f(m):
        s, e = m.start(), m.end(); L = W.s[s - 1:s]; R = W.s[e:e + 1]
        return " " if (L and not L.isspace() and R and not R.isspace()) else ""
    W.sub(_EMOJI, f); W.sub(_ARROW, f)
    W.sub(_ZW, lambda m: "")                                             # sıfır genişlikli boşluk / birleştirici (FLEURS'te var)


def _p_stars(W):
    W.sub(_STAR_OP, lambda m: " " + STAR_OP[m.group().strip(" \t")] + " ")
    W.sub(_STAR, lambda m: "")


def _suf(w, m):
    return attach_suffix(w, m.group("suf")) if m.groupdict().get("suf") else w


_RATIO = re.compile(r"(?<![\d.,:])(?P<a>\d{1,3}):(?P<b>\d{1,2})(?![\d:])")
_HDOT = re.compile(r"(?<![\d.,])(?P<h>[01]?\d|2[0-3])\.(?P<m>[0-5]\d)(?=['’][a-zçğıöşü]|[ \t]+(?:GMT|UTC)\b)|(?<=[Ss]aat )(?P<h2>[01]?\d|2[0-3])\.(?P<m2>[0-5]\d)(?![\d])")
_LETDIG = re.compile(r"(?<![\w'’])(?P<l>[A-ZÇĞİÖŞÜ]{1,3})(?P<n>\d{1,4})(?P<l2>[A-ZÇĞİÖŞÜ]{0,3})(?![\w])")
_TIME_SUF = re.compile(r"(?<![\d.,:])(?P<h>[01]?\d|2[0-3]):(?P<m>[0-5]\d)(?![\d:])['’](?P<suf>[a-zçğıöşü]+)")


def harmonize(words, suf):
    """Ekin ilk ünlüsünü (a/e; ı/i/u/ü) ve baştaki d/t'yi söylenen kelimenin sonuna uydurur ("on dört" + "den" → "ten")."""
    last = words.split()[-1]; v = _last_vowel(last); cv = last[-1] in VOW
    if not cv and len(suf) > 1 and suf[0] in "yn" and suf[1] in VOW and not (suf[0] == "n" and len(suf) < 3): suf = suf[1:]   # kaynaştırma düşer
    elif cv and suf[:1] in VOW: suf = ("n" if suf in ("ın", "in", "un", "ün") else "y") + suf                         # kaynaştırma eklenir
    out = list(suf)
    if out and out[0] in "dt": out[0] = "t" if last[-1] in "fstkçşhp" else "d"
    for i, c in enumerate(out):
        if c in "ae": out[i] = "a" if v in BACK else "e"; break
        if c in "ıiuü": out[i] = _harm4(last); break
    return "".join(out)


def dative(words):
    """Yönelme eki (-(y)A): 'üç' → 'üçe', 'dört' → 'dörde', 'iki' → 'ikiye', 'altı' → 'altıya' (oran: "3:2" → "üçe iki")."""
    ws = words.split(); last = ws[-1]; a = "a" if _last_vowel(last) in BACK else "e"
    if last == "dört": last = "dörd"
    ws[-1] = last + ("y" + a if last[-1] in VOW else a)
    return " ".join(ws)


_KURUS = re.compile(r"(?<![\d.,])(?P<i>\d{1,3}(?:\.\d{3})+|\d+),(?P<k>\d{2})(?![\d])[ \t]?(?:TL|₺)(?![\w])" + _SUF)
_MS = re.compile(r"(?<![\w'’])(?P<w>MS|MÖ|M\.S\.|M\.Ö\.)(?=[ \t]+\d)")


def _p_numbers(W):
    W.sub(_MS, lambda m: "milattan sonra" if "S" in m.group("w") else "milattan önce")   # "MS 400" (multiple skleroz değil)

    def date(m):
        d, mo, y = int(m.group("d")), int(m.group("m")), int(m.group("y"))
        if not (1 <= d <= 31 and 1 <= mo <= 12): return None
        return _suf(f"{spell_int(d)} {AYLAR[mo]} {spell_int(y)}", m)
    W.sub(_DATE_DMY, date); W.sub(_DATE_ISO, date)
    W.sub(_CUNIT, lambda m: f"{CUNIT[m.group('u')][0]} {m.group('n')} {CUNIT[m.group('u')][1]}")

    def kurus(m):                                                       # "1.299,90 TL" → "bin iki yüz doksan dokuz lira doksan kuruş"
        i, k = int(m.group("i").replace(".", "")), int(m.group("k"))
        w = f"{spell_int(i)} lira" + (f" {spell_int(k)} kuruş" if k else "")
        return attach_suffix(w, harmonize(w, m.group("suf"))) if m.group("suf") else w
    W.sub(_KURUS, kurus)
    W.sub(_HDOT, lambda m: f"{m.group('h') or m.group('h2')}:{m.group('m') or m.group('m2')}")   # "12.00 GMT", "saat 9.30" → saat kuralı
    W.sub(_RATIO, lambda m: None if (len(m.group("b")) == 2 and int(m.group("a")) <= 23 and int(m.group("b")) <= 59)
          else f"{dative(spell_int(int(m.group('a'))))} {spell_int(int(m.group('b')))}")      # "3:2" → "üçe iki", "16:9"
    W.sub(_LETDIG, lambda m: " ".join(LETTER.get(c, c) for c in m.group("l")) + " " + spell_int(int(m.group("n")))
          + "".join(" " + LETTER.get(c, c) for c in m.group("l2")))      # "M16" → "me on altı", "F1", "H2O" → "ha iki o"

    def tsuf(m):                                                        # saat + ek: "11:35'te" → "on bir otuz beşte"; tam saatte
        h, mi = int(m.group("h")), int(m.group("m"))                    # yalnız saat okunur: "14:00'den" → "on dörtten"
        w = spell_int(h) + ((" " + ("sıfır " + spell_int(mi) if mi < 10 else spell_int(mi))) if mi else "")
        return attach_suffix(w, harmonize(w, m.group("suf")))
    W.sub(_TIME_SUF, tsuf)
    W.sub(_PCT_AFTER, lambda m: "%" + m.group("n"))

    def rng(m):
        s = W.s; L = s[:m.start()]; R = s[m.end():]
        ln = re.search(r"\d+(?:[.,]\d+)*$", L); rn = re.match(r"\d+(?:[.,]\d+)*", R)
        if not ln or not rn: return None
        if re.search(r"[-–/]$", L[:ln.start()]) or re.match(r"[-–/]\d", R[rn.end():]): return None   # zincir (telefon, tarih)
        if re.match(r"[ \t]*=", R[rn.end():]): return " eksi "
        try: av, bv = float(ln.group().replace(".", "").replace(",", ".")), float(rn.group().replace(".", "").replace(",", "."))
        except ValueError: av, bv = 0.0, 1.0
        return " ila " if av < bv else " "                              # artan: aralık ("5-10" → "ila"); eşit/azalan: skor ("6-6", "3-2")
    W.sub(_RANGE, rng)
    W.sub(_URANGE, lambda m: m.group("u") + " ila ")                    # "85°C - 90°C", "%20 - %30" değil (yalnız rakamdan önce)
    W.sub(_UMINUS, lambda m: " eksi ")
    W.sub(_NEG, lambda m: "eksi ")

    def frac(m):
        a, b = int(m.group("a")), int(m.group("b"))
        if b == 0: return None
        return _suf(f"{locative(spell_int(b))} {spell_int(a)}", m)
    W.sub(_FRAC, frac)
    W.sub(_MULX, lambda m: " çarpı ")
    W.sub(_LONG, lambda m: _suf(" ".join(spell_int(int(c)) for c in m.group("n")), m))

    def lead0(m):
        n = m.group("n"); z = len(n) - len(n.lstrip("0")); rest = n.lstrip("0")
        return _suf(" ".join(["sıfır"] * z + ([spell_int(int(rest))] if rest else [])), m)
    W.sub(_LEAD0, lead0)

    def sym(m):
        t = m.group().strip(" \t")
        if t in SYM: return SYM[t]
        if t.startswith("~"): return "yaklaşık "
        if t == "½": return " buçuk" if W.s[m.start() - 1:m.start()].isdigit() else "yarım"
        if t == "¼": return "çeyrek"
        if t == "¾": return "dörtte üç"
        return ""                                                       # diğer üst simgeler
    W.sub(_SYM, sym)


def _p_roman(W):
    def dot(m):
        v = roman_val(m.group("r"))
        if v is None: return None
        if len(m.group("r")) == 1 and not re.match(_ROMAN_CTX, m.group("nx")): return None
        return ordinal(spell_int(v))
    W.sub(_ROMAN_DOT, dot)
    W.sub(_ROMAN_CENT, lambda m: ordinal(spell_int(roman_val(m.group("r")))) if roman_val(m.group("r")) else None)


def _p_core(W):
    _, spans = _normalize_core(W.s, v0=True); W.apply(spans)


def _p_acro(W):
    def f(m):
        w = m.group("w")
        if "-" not in w and roman_val(w) is not None: return None      # yalnız I/V/X: Romen olabilir, dokunma
        sp = " ".join(spell_acronym(x)[0] if roman_val(x) is None else x for x in w.split("-"))   # "XDR-TB" → "iks de re te be"
        return sp + (m.group("suf") or "")
    W.sub(_ACRO, f)


_DIG = re.compile(r"\d+")


def _p_tidy(W):
    W.sub(_DIG, lambda m: " ".join(["sıfır"] * (len(m.group()) - len(m.group().lstrip("0"))) +
                                   ([spell_int(int(m.group()))] if m.group().strip("0") else [])) if len(m.group()) <= 15 else
          " ".join(spell_int(int(c)) for c in m.group()))              # güvenlik ağı: kurallara girmeyen rakam ("x.7", ",0")
    W.sub(_DASH_SP, lambda m: ", ")
    W.sub(_SLASH, lambda m: " ")
    W.sub(re.compile(r"[²³]"), lambda m: SYM[m.group()])                # birimsiz kalan üst simge ("m² fiyatı")

    def nl(m):
        s = W.s; L = s[:m.start()].rstrip(" \t")
        if not L or m.end() == len(s): return ""
        if L[-1] in _TERM or s[m.end()].islower(): return " "           # noktalamadan sonra ya da yumuşak satır sonu (küçük harfle devam)
        return ". "
    W.sub(_NL, nl)
    W.sub(_DASH_SP, lambda m: ", ")                                     # satır birleşince doğan aralıklı tire
    W.sub(_WS, lambda m: " ")
    W.sub(_DUP_C, lambda m: ",")
    W.sub(_SP_PUNCT, lambda m: "")
    W.sub(_LEAD_P, lambda m: "")
    t = len(W.s) - len(W.s.rstrip())
    if t: W.apply([(len(W.s) - t, len(W.s), "")])
    W.sub(re.compile(r",(?=[.!?…])|(?<=[.!?…]),"), lambda m: "")


PASSES_V0 = [("template", _p_template), ("code", _p_code), ("emoji", _p_emoji), ("lines", _p_lines), ("links", _p_links), ("emph", _p_emph),
             ("stars", _p_stars), ("lines", _p_lines), ("numbers", _p_numbers), ("roman", _p_roman), ("core", _p_core),
             ("acro", _p_acro), ("tidy", _p_tidy)]
OFF = set()                                                             # kör değil sınaması: adı burada olan geçiş atlanır


def normalize_v0(text, off=None):
    off = OFF if off is None else off
    W = _Work(text)
    for name, fn in PASSES_V0:
        if name not in off: fn(W)
    return W.s, W.spans()


def normalize(text, md_stars=None, v0=None):
    """Söylenecek metin + eşleme [(yazılı_baş, yazılı_son, söylenen)]. Değişmeyen aralıklar eşlemede yok (kimlik). Kip modül belgesinde."""
    md_stars = MD_STARS if md_stars is None else md_stars
    v0 = V0 if v0 is None else v0
    if v0: return normalize_v0(text)
    if md_stars: return _normalize_adim0(text)
    return _normalize_core(text)


def rebuild(text, spans):
    out, k = [], 0
    for s, e, w in spans: out.append(text[k:s]); out.append(w); k = e
    out.append(text[k:]); return "".join(out)


# =====================================================================================================================
# Parçalayıcıyla ortak: markdown işareti belirteçleri (ulag/tts.Chunker v0)
_MK_ANY = re.compile(r"\*+|#{1,6}|`{3,}\S*|~~|\|+|[←-⇿]+|(?:<\|[^|\s]{1,40}\|>|</?think>|</?tool_(?:call|response)>)+")
_MK_LS = re.compile(r"[-+•·▪◦‣–—]|>+|\d{1,3}[.)]|[-_=]{3,}")
FENCE_TOK = re.compile(r"`{3,}\S*")


def md_marker(tok, line_start):
    """Belirteç (boşluksuz) söylenmeyen bir markdown işareti mi? Her yerde: yıldız koşusu, #…, ```çit, ~~, |, ok; yalnız emoji/sembol;
    şablon / düşünme belirteci (<|im_end|>, <think>, </think>, <tool_call> …). Satır başında ayrıca: liste imi (-, +, •, "1.", "1)"), alıntı (>), yatay çizgi."""
    if not tok: return False
    if _MK_ANY.fullmatch(tok) or all(_is_emoji(c) for c in tok): return True
    return bool(line_start) and bool(_MK_LS.fullmatch(tok))
