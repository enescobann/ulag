"""P2 TTS işçisi (MIMARI §2.2 "TTS işçisi", §3.4): Piper tr_TR-dfki-medium, CPU; parçalayıcı, Türkçe normalleştirici, 22,05 → 48 kHz.

S2 (13 Kasım, metin ajanı; PLAN §2.5–2.7, §3.4, K2b):
  * Normalleştirici ulag/norm.py'ye taşındı; normalize() oraya bağlantıdır. Varsayılan kip v0 (sayı, birim, tarih, aralık, Romen,
    kısaltma, markdown, emoji, URL, şablon belirteci; norm.py belgesi). ULAG_NORM_V0=0 → aşağıdaki Adım0 davranışı bire bir;
    ULAG_S1_KIPI=1 → S1 bire bir. Aşağıdaki "normalize" paragrafı S1 / Adım0 kurallarını anlatır (v0 bunların üstüne kurulur).
  * Chunker v0: yıldız saydamlığı bütün söylenmeyen markdown işaretlerine ve yalnız-emoji belirteçlerine genişledi; satır başı parça
    metninde "\n" olarak korunur; işleç / bileşik birim / Romen yapışması. 2/8/15 değişmedi. merge_punct seçeneği (varsayılan kapalı).
  * PiperTTS head_ms_first / head_ms_next: parça başı sessizliği kırpma SEÇENEĞİ (varsayılan kapalı; §3.4 dinleme kararı bekleniyor);
    kural head_cut() (s2_dinleme ile ortak). synth boş söylenen metinde soxr'u atlar (0 örnek).
  * TTSWorker: out["t_start"], out["kuyruk_ms"] = submit → sentez başı (K2b bileşeni); event_bodies(..., last=) son parça işareti.

Parçalar (hepsi torch'suz; P2'de koşar):
  normalize(text) → (söylenen metin, eşleme)   Türkçe sayı/birim/kısaltma normalleştiricisi (kurulum gerektirmeyen kısım).
      num2words 0.5.14 venv'de kurulu ve lang='tr' destekliyor ama bitişik yazıyor ("yirmibir", "binikiyüzotuzdört"); burada
      kendi boşluklu yazımız var (spell_int) ve num2words ile harf harf (boşluklar atılınca) çapraz sınanır (scripts/s1_tts_check.py).
      Kapsam: tam sayı (binlik noktalı "40.000" dahil), ondalık ("3,5" / "3.5" → "üç virgül beş"), yüzde ("%5"), saat ("14:30"),
      sıra sayısı ("3. sırada" → "üçüncü sırada"; yalnız ardından küçük harfle başlayan kelime gelirse), kesme işaretli ek
      ("5'te" → "beşte", "4'ü" → "dördü": yalnız "dört" ünlüyle başlayan ekte yumuşar), birim ("5 km" → "beş kilometre"),
      para ("$5", "5 TL"), kısaltma (vb., vs., Dr., Prof., …). Kapsam dışı (not): tarih biçimleri, aralık tiresi ("5-10"),
      Romen rakamı, büyük harf kısaltmaların harf harf okunuşu. espeak-ng bunların bir kısmını kendisi okuyor ama eki ayırıyor
      ("40.000'in" → "kırk bin ın"), birimi yanlış okuyor ("km" → "kame") ve sıra sayısını atlıyor ("3." → "üç").
      Eşleme: [(yazılı_baş, yazılı_son, söylenen)] — kelime defteri yazılı aralığı söylenen kelimeye bağlar (§3.4).
      Markdown yıldızları (S2 ilk adımı, 12 Kasım 2026 kullanıcı kararı, MVP; MD_STARS): vurgu yıldızları ("*", "**", "***") söylenmez.
      Kurallar yıldızsız metinde koşar; eşleme yazılı (yıldızlı) metnin konumlarıyla döner: silinen yıldız koşusu (baş, son, "")
      aralığıdır, bir kuralın aralığının içinde kalan yıldız o aralığa katılır. Yıldızsız metinde çıktı S1 ile bire bir aynı.
      İşleç yıldızı (13 Kasım düzeltmesi, inceleme B3): iki RAKAM arasındaki "*" / "**" (iki yanda ya hiç ya tek boşluk) vurgu değildir:
      "3*4", "3 * 4" → "üç çarpı dört"; "2**3" → "iki üzeri üç" (silinseydi "3*4" → "otuz dört" olurdu). Harfler arasındaki yıldız
      vurgu sayılır ve silinir ("**kitap**lar" → "kitaplar"; bilinen sınır: "x*y" → "xy").
      Bütün metne uygulanan normalize() ile parça parça uygulanan aynı sonucu verir, çünkü Chunker de yıldızları görmez (aşağıda).
  Chunker  §3.4 parçalayıcı, artımlı (beyin token'ları geldikçe feed): 1. parça ilk 2 TAM kelime ya da ilk noktalama (hangisi önce);
      2. parça ≤ 8 kelime ya da ilk virgül; sonrakiler yan cümle / cümle sınırında, en çok 15 kelime. Alt kelimede asla bölmez: kelime
      ancak ardından boşluk gelince (ya da finish'te) tamdır. Noktalama yalnız kelime sonundaysa sınırdır ("3,5" ve "vb." sınır değil).
      Yıldızlar (MD_STARS; 13 Kasım düzeltmesi, inceleme B1): kurallar (noktalama sınırı, sayı + birim ve sıra sayısı yapışması) kelimenin
      yıldızsız hâline bakar; yalnız yıldızdan oluşan belirteç ("**", liste imi "*") kelime sayılmaz, sonraki kelimenin önüne katılır
      (sonda kalırsa önceki kelimeye; kelime yoksa düşer: söylenen metni boş parça çıkmaz). Böylece yıldızlı metin yıldızsız hâliyle
      aynı yerlerden bölünür ("Yaklaşık **5 km**" tek parçada → "beş kilometre"). Parça metni yine yazılı (yıldızlı) metindir. 2/8/15
      sınırları değişmedi (karar 6); yıldızsız metinde parçalar S1 ile bire bir aynı.
  S1 kipi: ULAG_S1_KIPI=1 ortam değişkeni (modül yüklenirken okunur) S2 varsayılanlarını kapatır: MD_STARS = False (normalize ve
      Chunker S1 koduyla bire bir) ve ARENA_SHRINK = False. S1 / S1-D koşularını ve simülasyonlarını yeniden üretmek içindir (76'nın
      --yield_ms / --piper_shrink varsayılanları da bu değişkene uyar).
  PiperTTS  ORT oturumu ÇAĞIRAN iş parçacığında kurulur (intra_op 4, inter_op 1, allow_spinning 0; ORT havuz iş parçacıkları
      kurucunun CPU maskesini miras alır — scripts/s1_tts_check.py /proc/self/task ile doğrular). PiperVoice.load() KULLANILMAZ:
      varsayılan SessionOptions ile ikinci bir oturum kurar. Ses: normalize_audio=False + sabit kazanç (GAIN): Piper'ın varsayılanı her
      parçayı kendi tepesine ölçekler; ham tepe parçadan parçaya 0,14–0,35 (9–17 dB oynama) ölçüldü, yani parçalar arası ses düzeyi
      zıplardı. Son olmayan parçanın sondaki sessizliği TRAIL_MS'ye kırpılır (−40 dB re parça tepesi). soxr HQ ile 48 kHz.
      ORT arena küçültme (arena_shrink, S2'den itibaren VARSAYILAN AÇIK; 12 Kasım 2026 kullanıcı kararı, MVP; S1-D'de 76 sarmalayıcısında
      S1D_KUL_TTS_SHRINK=1 ile denenen yöntemin aynısı): her ORT run'ı RunOptions memory.enable_memory_arena_shrinkage = "cpu:0" ile
      koşar, arenanın boş bölgeleri her synth'ten sonra işletim sistemine döner (S1-D: 76'da P2 RSS eğimi 312,5 → 33,4 MiB/sa; bedeli
      76 tam yükte Piper ilk parça p90 +42 ms). PiperVoice run_options geçirmediği için oturum _RunOptsSession ile sarılır;
      arena_shrink=False → S1 davranışı (sarmalayıcı yok).
      Kelime zamanları: `onnx` paketi kurulu değil → Piper hizalama çıkışı yok (§3.4, §6.5: kurulum onayı gerekir). words =
      fonem sayısıyla orantılı TAHMİN [(w, s0, s1)] (48 kHz örnek); defter parça düzeyinde güvenilir, kelime düzeyi tahmindir.
  TTSWorker  kendi iş parçacığını E-çekirdeklere (8–11) sabitler (os.sched_setaffinity(0, …) Linux'ta yalnız çağıran iş parçacığını
      bağlar), oturumu orada kurar, ısınır; istekleri kuyruktan sırayla sentezler; on_chunk(req, out) TTS iş parçacığında çağrılır
      (P2 asyncio'ya loop.call_soon_threadsafe ile aktarır). event_bodies() §2.3 tts_chunk ve audio_out gövdelerini kurar.
"""
import json, os, queue, re, threading, time
import numpy as np

from . import ayar as _ayar
MODEL = _ayar.yol("piper_ses", "tr_TR-dfki-medium.onnx")       # S10f: ortam / `ulag kur` ayarı / geliştirme yolu (ulag/ayar.py)
SR_PIPER = 22050; SR_OUT = 48000; THREADS = 4; CPUS = (8, 9, 10, 11)
GAIN = 2.5; TRAIL_MS = 40; SIL_DB = -40.0
S1_KIPI = os.environ.get("ULAG_S1_KIPI") == "1"   # S1 / S1-D yeniden üretim kipi (modül belgesi): S2 varsayılanları kapalı
ARENA_SHRINK = not S1_KIPI          # S2 varsayılanı (PiperTTS arena_shrink); False = S1 davranışı
MD_STARS = not S1_KIPI              # S2 varsayılanı: yıldızlar normalize() ve Chunker'da işlenir; False = S1 davranışı (bire bir)

# =====================================================================================================================
# Türkçe normalleştirici: S2'den itibaren ulag/norm.py'de (PLAN §2.5). Buradaki adlar geriye uyum için yeniden dışa verilir
# (scripts/s1_tts_check.py, s2_adim0_unit.py, 76 ve S1-D betikleri T.spell_int, T.ONES, T._normalize_core … kullanıyor).
from . import norm as _norm
from .norm import (ONES, TENS, SCALES, VOW, BACK, ROUND, _three, spell_int, _last_vowel, _harm4, ordinal, attach_suffix,   # noqa: F401
                   UNITS, CURRENCY, ABBR, UNITS_V0, ABBR_V0, CUNIT, _L, _TIME, _NUM, _ABBR, _num_words, _normalize_core, _STAR,
                   _STAR_OP, STAR_OP, md_marker, FENCE_TOK)
NORM_V0 = (not S1_KIPI) and os.environ.get("ULAG_NORM_V0", "1") != "0"   # S2 varsayılanı: normalleştirici v0 (+ Chunker işaret saydamlığı)


def normalize(text):
    """Söylenecek metin + eşleme [(yazılı_baş, yazılı_son, söylenen)] — ulag/norm.normalize'a bağlantı. Kip bu modülün bayraklarından:
    NORM_V0 ∧ MD_STARS → v0 (S2); yalnız MD_STARS → Adım0 (bire bir); ikisi de kapalı → S1 (bire bir). Bayraklar çalışırken
    değiştirilebilir (s2_adim0_unit.py D8 MD_STARS'ı kapatıp S1 eşdeğerliğini sınar)."""
    return _norm.normalize(text, md_stars=MD_STARS, v0=NORM_V0 and MD_STARS)


# =====================================================================================================================
SENT_P = ".!?…"; CLAUSE_P = ",;:"; _TRAIL = "\"'”’)»]"


class _Word(str):
    """Parçalayıcının v0 kelimesi (NORM_V0): metni önündeki söylenmeyen işaretlerle birlikte taşır ("- Elma", "** dikkat");
    core = asıl belirteç (kurallar ona bakar), ls = satır başında mı (parça metninde önüne "\n" konur). str olduğu için " ".join ve
    S1-D'nin Chunker alt sınıfları (scripts/s1d_oynatma_sim.py) çalışmaya devam eder."""

    def __new__(cls, text, core, ls):
        o = super().__new__(cls, text); o.core = core; o.ls = bool(ls); return o


def _bare(word):
    """Parçalayıcının kural gözüyle kelime (MD_STARS): yıldızlar silinmiş, baştaki/sondaki boşluk atılmış ("**5" → "5", "** dikkat" →
    "dikkat"). Yıldızsız kelimede ve MD_STARS kapalıyken kimlik (S1 ile bire bir). v0 kelimesinde (_Word) çekirdek belirtecin
    yıldızsız, uçlarındaki _ ` ~ atılmış hâli."""
    if isinstance(word, _Word): return word.core.replace("*", "").strip("_`~ \t")
    return word.replace("*", "").strip() if MD_STARS and "*" in word else word


def _boundary(word):
    """Kelime sonundaki noktalama: 'sent' | 'clause' | None. Kısaltma (ABBR; v0'da ABBR_V0) ve sayı içi ayırıcı sınır değildir.
    Yıldızlar görülmez (_bare): "**Merhaba!**" cümle sonudur."""
    w = _bare(word).rstrip(_TRAIL)
    if not w: return None
    if w in (ABBR_V0 if isinstance(word, _Word) else ABBR): return None
    if w[-1] in SENT_P: return "sent"
    if w[-1] in CLAUSE_P: return "clause"
    return None


def _enc(sep):
    """v0: işaret ile kelime arasındaki boşluğun parça metnindeki karşılığı: tek boşluk/sekme aynen, satır sonu "\n", çoklu boşluk "  "."""
    return sep if sep in (" ", "\t") else ("\n" if "\n" in sep else "  ")


_OPTOK = re.compile(r"[-–−+=x×/÷*]{1,2}|%")
_ROMTOK = re.compile(r"[IVX]{1,6}\.")


class Chunker:
    """Artımlı parçalayıcı (§3.4). feed(metin) → tamamlanan parçalar; finish() → kalanlar (sonuncusu last=True).
    Parça: {"chunk": i, "text": ..., "n_words": k, "last": bool, "why": 'punct' | 'limit' | 'finish'}.
    v0 (NORM_V0 ∧ MD_STARS; S2 varsayılanı): Adım0'ın yıldız saydamlığı bütün söylenmeyen markdown işaretlerine genişler
    (norm.md_marker: yıldız, #, ```çit ve içi, ~~, |, ok, yalnız emoji, şablon belirteci, <think>…</think> bloğu ve içi; satır başında
    liste imi -, +, •, "1.", alıntı >, çizgi). İşaret
    kelime sayılmaz, sonraki kelimenin önüne katılır (sonda kalırsa son kelimeye; kelime yoksa düşer). Satır başı parça metninde "\n"
    olarak korunur (normalleştiricinin satır kuralları parçada da işler). Yapışma kuralları genişler: işleç ("5 - 10", "3 + 4 = 7"),
    bileşik birim ("100 km/sa"), "50 %", Romen rakamı + kelime ("XIX. yüzyıl"). 2/8/15 sınırları değişmedi (karar 6).
    merge_punct (SEÇENEK, varsayılan kapalı; kullanıcı kararı bekliyor): söylenen metni harf/rakam içermeyen parça (ör. '" =' değil,
    '"' ya da '—') sentezlenmez, sonraki parçanın önüne katılır; finish'te önceki parça aynı çağrıda dönüyorsa ona katılır."""

    def __init__(self, first=2, second=8, rest=15, min_clause=3, merge_punct=False):
        self.lim = (first, second, rest); self.min_clause = min_clause; self.buf = ""; self.words = []; self.i = 0
        self.pend = ""; self.sep = "\n"; self.sep_open = True    # MD_STARS: bekleyen yalnız-yıldız belirteçleri, son boşluk (başta satır başı)
        self.v0 = NORM_V0 and MD_STARS; self.pend_ls = True; self.code = False; self.think = False; self.merge_punct = merge_punct; self.carry = []

    def _limit(self): return self.lim[min(self.i, 2)]

    def _glued(self, j, final):
        """j ile j+1 arasında kesilemez mi? (sayı + birim: "5 km"; sıra sayısı: "3. sırada"; MD_STARS: işleç "3 * 4"). Kurallar
        yıldızsız hâle bakar (_bare: "**5" + "km**" yapışık). None: sonraki kelime henüz yok."""
        if self.v0: return self._glued_v0(j, final)
        w = _bare(self.words[j])
        if not any(c.isdigit() for c in w): return False
        if j + 1 >= len(self.words): return False if final else None
        nw = self.words[j + 1]
        if MD_STARS and self.words[j][-1:].isdigit() and re.match(r"\*{1,2}[ \t]\d", nw): return True  # normalize _STAR_OP ile aynı
        nx = re.split(r"['’]", _bare(nw).rstrip(_TRAIL + SENT_P + CLAUSE_P))[0]
        return nx in UNITS or (bool(re.fullmatch(r"\d+\.", w)) and nx[:1].islower())

    def _glued_v0(self, j, final):
        w = _bare(self.words[j]); dig = any(c.isdigit() for c in w); rom = bool(_ROMTOK.fullmatch(w))
        op = bool(_OPTOK.fullmatch(w)) and j > 0 and any(c.isdigit() for c in _bare(self.words[j - 1]))
        if not (dig or rom or op): return False
        if j + 1 >= len(self.words): return False if final else None
        nw = self.words[j + 1]; nb = _bare(nw)
        if rom: return True
        if op: return nb[:1].isdigit() or nb[:1] in "-−–~"
        if str(self.words[j])[-1:].isdigit() and re.match(r"\*{1,2}[ \t]\d", nw): return True              # Adım0 işleç yıldızı
        if _OPTOK.fullmatch(nb) or (w[-1:] in "-–−" and nb[:1].isdigit()): return True                   # "5" + "-" (+ "10")
        nx = re.split(r"['’]", nb.rstrip(_TRAIL + SENT_P + CLAUSE_P))[0]
        return nx in UNITS_V0 or nx in CUNIT or (bool(re.fullmatch(r"\d+\.", w)) and nx[:1].islower())

    def _add(self, parts):
        """Tamamlanan belirteçler (re.split(r"(\\s+)") parçaları: kelimeler ve aralarındaki boşluklar). Kapalıyken (MD_STARS False)
        S1: her boş olmayan belirteç bir kelime. MD_STARS: yalnız yıldızdan oluşan belirteç ("**", liste imi "*") kelime sayılmaz, kendi
        boşluklarıyla sonraki kelimenin önüne katılır ("** dikkat"). Parça metni kelimeleri tek boşlukla birleştirdiği için, yıldızın
        önündeki boşluk tek boşluk/sekme değilse (satır başı, çift boşluk, metin başı) öne bir boşluk daha konur: normalize()'ın işleç
        kuralı (_STAR_OP: iki yanda aynı tek boşluk) parçada da bütün metindeki kararı verir ("5\\n* 20" liste imi kalır, "3 * 4" işleç).
        Parça metnine satır sonu girmez (S1'de olduğu gibi; espeak'e giden metin). v0: _add_v0 (sınıf belgesi)."""
        if not MD_STARS: self.words += [p for p in parts if p and not p.isspace()]; return
        if self.v0: return self._add_v0(parts)
        sp = lambda: self.sep if self.sep in (" ", "\t") else "  "        # noqa: E731  tek boşluk/sekme değilse iki boşluk (satır sonu yok)
        for p in parts:
            if not p: continue
            if p.isspace():                 # feed sınırında bölünen boşluk birleşir (artımlı besleme = tek seferde besleme)
                self.sep = self.sep + p if self.sep_open else p; self.sep_open = True; continue
            self.sep_open = False
            if set(p) == {"*"}: self.pend = (self.pend + sp() if self.pend else ("" if self.sep in (" ", "\t") else " ")) + p
            else: self.words.append(self.pend + sp() + p if self.pend else p); self.pend = ""

    def _add_v0(self, parts):
        for p in parts:
            if not p: continue
            if p.isspace():
                self.sep = self.sep + p if self.sep_open else p; self.sep_open = True; continue
            self.sep_open = False; ls = "\n" in self.sep
            fence = "```" in p
            if not self.code and not self.think and "<think>" in p and "</think>" not in p.split("<think>")[-1]:
                self.think = True                                                            # düşünme bloğu (sızıntı): içi söylenmez
                if self.pend: self.pend += _enc(self.sep) + p
                else: self.pend = ("" if (self.sep in (" ", "\t") or ls) else " ") + p; self.pend_ls = ls
                continue
            if self.think:
                if "</think>" in p: self.think = False
                self.pend += _enc(self.sep) + p
                continue
            if self.code or md_marker(p, ls):
                if self.code and fence: self.code = False                                   # kapanan çit
                elif not self.code and FENCE_TOK.fullmatch(p) and not (len(p) >= 6 and p.endswith("```") and p.count("`") >= 6):
                    self.code = True                                                         # açılan çit (tek belirteçte kapanmayan)
                if self.pend: self.pend += _enc(self.sep) + p
                else: self.pend = ("" if (self.sep in (" ", "\t") or ls) else " ") + p; self.pend_ls = ls
                continue
            if self.pend: self.words.append(_Word(self.pend + _enc(self.sep) + p, p, self.pend_ls))
            else: self.words.append(_Word(p, p, ls))
            self.pend = ""

    def _join(self, ws):
        if not self.v0: return " ".join(ws)
        t = ws[0] + "".join(("\n" if getattr(w, "ls", False) else " ") + w for w in ws[1:])
        return t if getattr(ws[0], "ls", True) else " " + t       # satır ortasından başlayan parça: baştaki boşluk (norm.py sözleşmesi)

    def _cut(self, final=False):
        out = []
        while self.words:
            lim = self._limit(); cut = None; why = None; wait = False
            for j, w in enumerate(self.words[:lim]):
                b = _boundary(w)
                if b is None: continue
                if self.i == 0 or b == "sent" or (self.i == 1 and b == "clause") or (b == "clause" and j + 1 >= self.min_clause):
                    g = self._glued(j, final)
                    if g is None: wait = True; break
                    if g: continue
                    cut = j + 1; why = "punct"; break
            if cut is None and not wait and len(self.words) >= lim:
                cut = lim; g = self._glued(cut - 1, final)
                if g is None: cut = None
                elif g:
                    cut += 1
                    while self.v0 and cut <= len(self.words):                           # v0: yapışma zinciri ("5 - 10", "3 + 4 = 7")
                        g = self._glued(cut - 1, final)
                        if g is None: cut = None; break
                        if not g: break
                        cut += 1
                    if cut is not None and cut > len(self.words): cut = None if not final else len(self.words)
                why = "limit"
            if cut is None and final: cut = len(self.words); why = "finish"
            if cut is None: break
            ws, self.words = self.words[:cut], self.words[cut:]
            if self.merge_punct:
                ws = self.carry + ws; self.carry = []
                if not any(c.isalnum() for c in normalize(self._join(ws))[0]):        # yalnız noktalama söyleyen parça
                    if self.words or not final: self.carry = ws; continue              # sonrakinin önüne (metin sürüyorsa da bekler)
                    if out:                                                            # son parça: aynı çağrıdaki öncekine katılır
                        prev = out[-1]; prev["text"] = self._join([prev["text"]] + ws) if not self.v0 else prev["text"] + " " + self._join(ws)
                        prev["n_words"] += len(ws); continue
            out.append({"chunk": self.i, "text": self._join(ws), "n_words": len(ws), "last": False, "why": why}); self.i += 1
        return out

    def feed(self, s):
        self.buf += s
        parts = re.split(r"(\s+)", self.buf)
        # son parça boşluk değilse henüz tamamlanmamış kelimedir
        if parts and parts[-1] != "" and not parts[-1].isspace():
            self.buf = parts[-1]; parts = parts[:-1]
        else: self.buf = ""
        self._add(parts)
        return self._cut()

    def finish(self):
        if self.buf.strip(): self._add([self.buf.strip()])
        self.buf = ""
        if self.pend:                       # sonda kalan yalnız-yıldız belirteci: son kelimeye katılır; kelime kalmadıysa düşer (söylenmez)
            if self.words:
                w = self.words[-1]
                t = w + ("\n" if (self.v0 and self.pend_ls) else " ") + self.pend.strip()   # v0: satır başındaki işaret satırını korur
                self.words[-1] = _Word(t, w.core, w.ls) if isinstance(w, _Word) else t
            self.pend = ""
        out = self._cut(final=True)
        if self.carry:                      # merge_punct: geriye kalan yalnız-noktalama (önceki parça daha önce gönderilmiş) — tek başına gider
            out.append({"chunk": self.i, "text": self._join(self.carry), "n_words": len(self.carry), "last": False, "why": "finish"})
            self.i += 1; self.carry = []
        if out: out[-1]["last"] = True
        return out


def chunk_text(text, **kw):
    c = Chunker(**kw); return c.feed(text) + c.finish()


# =====================================================================================================================
def thread_affinities():
    """{tid: (ad, Cpus_allowed_list)} bu süreçteki bütün iş parçacıkları (/proc/self/task)."""
    r = {}
    if not os.path.isdir("/proc/self/task"): return r                 # Windows (S11c): kayıt yok
    for t in os.listdir("/proc/self/task"):
        try:
            st = open(f"/proc/self/task/{t}/status").read()
            name = st.split("Name:", 1)[1].split("\n", 1)[0].strip(); cpus = st.split("Cpus_allowed_list:", 1)[1].split("\n", 1)[0].strip()
            r[int(t)] = (name, cpus)
        except (FileNotFoundError, IndexError): pass
    return r


def _word_phone_counts(ph):
    """Bir cümlenin fonem listesi → kelime başına fonem sayısı. espeak noktalamadan önce boşluk koyabiliyor ("ay ,"): harf içermeyen
    (yalnız noktalama/vurgu) gruplar önceki kelimeye katılır."""
    groups, cur = [], []
    for p in ph:
        if p == " ": groups.append(cur); cur = []
        else: cur.append(p)
    groups.append(cur); cnt = []
    for g in groups:
        n = sum(1 for p in g if any(ch.isalpha() for ch in p))
        if n == 0:
            if cnt: cnt[-1] += len(g)
            continue
        cnt.append(len(g))
    return cnt


HEAD_MS_FIRST = None   # §3.4 ilk parça baş kırpması (dinleme önerisi 10 ms); None = kapalı (varsayılan; kullanıcı dinleyerek karar verecek)
HEAD_MS_NEXT = None    # §3.4 sonraki parçaların baş sınırı (dinleme önerisi 60 ms); None = kapalı (varsayılan)


def head_cut(pcm, sr, keep_ms, db=SIL_DB):
    """Parça başı sessizliği kırpma kuralı (S2 PLAN §3.4; scripts/s2_dinleme.py ile ORTAK — B sürümü bu işlevle kesilirse örnek düzeyinde
    aynıdır). Çıkış örnekleri (soxr'dan sonra, int16) üzerinde: eşik = |pcm| tepesi · 10^(db/20) (−40 dB, parça tepesine göre;
    scripts/s1d_oynatma_lead.py onset_ms ile aynı tanım), ilk aşan örnekten keep_ms öncesine kadar olan baş atılır.
    Dönüş: kesim indeksi (0 = kırpma yok: keep_ms None, boş ya da sessiz parça, baş zaten kısa)."""
    if keep_ms is None or not len(pcm): return 0
    x = np.abs(np.asarray(pcm, np.float32)); thr = x.max() * 10 ** (db / 20); nz = np.flatnonzero(x > thr)
    if not len(nz): return 0
    return int(max(0, int(nz[0]) - int(round(keep_ms * sr / 1000))))


def _norm_kip():
    return "v0" if (NORM_V0 and MD_STARS) else ("adim0" if MD_STARS else "s1")


def __getattr__(ad):
    """PiperTTS ve _RunOptsSession 28 Kas 2026'da GPL eklentiye taşındı (ulag_piper/motor.py); eski içe aktarımlar için tembel yönlendirme.
    ulag_piper kurulu değilse ImportError verir."""
    if ad in ("PiperTTS", "_RunOptsSession"):
        from ulag_piper import motor
        return getattr(motor, ad)
    raise AttributeError(f"module {__name__!r} has no attribute {ad!r}")


class TTSWorker:
    """Kendi iş parçacığı E-çekirdeklere sabitli Piper işçisi. submit(sys, chunk, text, last, first) kuyruğa koyar;
    on_chunk(req, out) TTS iş parçacığında çağrılır. ready: oturum kuruldu ve ısındı."""

    def __init__(self, on_chunk, cpus=CPUS, warm=True, **kw):
        self.on_chunk, self.cpus, self.warm, self.kw = on_chunk, cpus, warm, kw
        self.q = queue.Queue(); self.ready = threading.Event(); self.err = None; self.tts = None; self.tid = None; self.aff_after = None
        self.th = threading.Thread(target=self._run, name="tts", daemon=True)

    def start(self, timeout=60):
        self.th.start()
        if not self.ready.wait(timeout): raise TimeoutError("TTS işçisi hazır olmadı")
        if self.err: raise self.err
        return self

    def _run(self):
        try:
            self.tid = threading.get_native_id()
            if self.cpus and hasattr(os, "sched_setaffinity"): os.sched_setaffinity(0, set(self.cpus))   # yalnız bu iş parçacığı (Linux: 0 = çağıran tid)
            from ulag_piper.motor import PiperTTS                         # GPL eklenti (süreç içi deney kipi)
            self.tts = PiperTTS(**self.kw)
            if self.warm: self.tts.warmup()
            self.aff_after = thread_affinities()
        except Exception as e:
            self.err = e; self.ready.set(); return
        self.ready.set()
        while True:
            req = self.q.get()
            if req is None: break
            t_start = time.perf_counter()
            try: out = self.tts.synth(req["text"], last=req.get("last", True), first=req.get("first", False))
            except Exception as e: out = {"error": repr(e)}
            out["t_req"] = req["t"]; out["t_start"] = t_start; out["kuyruk_ms"] = 1000 * (t_start - req["t"]); out["t_done"] = time.perf_counter()
            try: self.on_chunk(req, out)
            except Exception: pass

    def submit(self, sys, chunk, text, last=False, first=None):
        self.q.put({"sys": sys, "chunk": chunk, "text": text, "last": last, "first": chunk == 0 if first is None else first,
                    "t": time.perf_counter()})

    def stop(self, timeout=10):
        self.q.put(None); self.th.join(timeout)


def event_bodies(req, out, hold=True, last=None):
    """§2.3 gövdeleri: tts_chunk (sunucu içi kayıt) ve audio_out (istemciye; ilk parça hold=True)."""
    words = [[w, float(s0), float(s1)] for w, s0, s1 in out["words"]]
    tc = {"sys": int(req["sys"]), "chunk": int(req["chunk"]), "text": out["spoken"], "n": int(out["n_out"]),
          "ms": float(round(out["ms"]["total"], 3)), "words": words}
    ao = {"sys": int(req["sys"]), "chunk": int(req["chunk"]), "sr": int(out["sr"]), "pcm": out["pcm"].tobytes(), "words": words,
          "hold": bool(hold)}
    if last is not None: tc["last"] = bool(last); ao["last"] = bool(last)           # S2 §2.0 (e): son parça işareti (verilirse; şema isteğe bağlı)
    return tc, ao
