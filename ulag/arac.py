"""Araç çağırma (S9; report/mimari/arac/PLAN.md): Qwen3.5 şablonunun araç bölümü, çağrı ayrıştırma, araç sonucu sırası.

Beyin istemi elle kuruyor (brain.pre / POST); bu modül şablonun araç parçalarını birebir üretir (tests/test_arac.py,
transformers apply_chat_template ile karşılaştırma). Model eğitilmez (karar 23 Ara); doğruluğu istem + kod taşır:
- ARAC_KURALLARI: Türkçe kurallar (A0 ölçümü: kuralsız tek araç %45 → kurallı %80);
- zaman / süre argümanları kullanıcının sözüyle istenir, ISO'ya / saniyeye ulag.zaman_tr çevirir (%80 → %92).

  sis = sistem_istemi(SYS, araclar)              # "# Tools ..." + bizim sistem istemimiz + kurallar
  cagrilar, once = ayristir(uretilen_metin)       # [{"ad": ..., "arg": {...}}], çağrıdan önceki konuşma metni
  arg = zaman_coz(cagri, araclar, simdi)          # zaman/süre argümanlarını çöz (çözülemezse ZamanCozulemedi)
  sira = sonuc_sirasi([json.dumps(sonuc)])        # "<|im_start|>user\n<tool_response>…</tool_response><|im_end|>\n"
"""
import datetime as dt
import json
import time
import re

from . import zaman_tr as ZT

IM_START, IM_END = "<|im_start|>", "<|im_end|>"
CAGRI_AC, CAGRI_KAPA = "<tool_call>", "</tool_call>"          # tek belirteç: 248058 / 248059
CAGRI_ORNEKLEYICI = dict(temperature=0.2, top_p=0.9, top_k=20, presence_penalty=0.0)   # <tool_call> sonrası: kopyalamaya uygun
# (A7/S4, 23 Ara: beynin örnekleyicisiyle (presence 1,5, sıcaklık 0,7) model kullanıcının zaman sözünü bozarak kopyalıyor:
#  "sabah onda" → "sabah on dört buçuk", "kırk beş saniye" → "otuz saniye")

SABLON_TALIMAT = (
    "\n\nIf you choose to call a function ONLY reply in the following format with NO suffix:\n\n<tool_call>\n<function=example_function_name>\n"
    "<parameter=example_parameter_1>\nvalue_1\n</parameter>\n<parameter=example_parameter_2>\nThis is the value for the second parameter\n"
    "that can span\nmultiple lines\n</parameter>\n</function>\n</tool_call>\n\n<IMPORTANT>\nReminder:\n"
    "- Function calls MUST follow the specified format: an inner <function=...></function> block must be nested within <tool_call></tool_call> XML tags\n"
    "- Required parameters MUST be specified\n"
    "- You may provide optional reasoning for your function call in natural language BEFORE the function call, but NOT after\n"
    "- If there is no function call available, answer the question like normal with your current knowledge and do not tell the user about function calls\n"
    "</IMPORTANT>")

ARAC_KURALLARI = (
    "Araç kuralları:\n"
    "- Kullanıcı bir eylem istiyorsa ({eylemler}) ilgili aracı MUTLAKA çağır. Aracı çağırmadan \"kurdum\", \"gönderdim\", \"açtım\" gibi yapmış gibi konuşma.\n"
    "- Zorunlu bir bilgi eksikse (saat, süre, kime, ne yazılacak) aracı çağırma; kısa bir soruyla sor.\n"
    "- Kullanıcı yalnız bir şey anlatıyorsa ya da bir soru soruyorsa araç çağırma, cevap ver.\n"
    "- \"Şunu unutma\", \"aklında tut\", \"hafızana kaydet\" hatirla aracıdır. unut aracı yalnız kullanıcı bir bilgiyi silmeni isterse.\n"
    "- Zaman, tarih ve süre argümanlarını kullanıcının kendi sözleriyle yaz (\"yarın sabah yedi buçuk\", \"iki dakika otuz saniye\"); hesaplama, çevirme.")

ZAMAN_ACIKLAMA = ("Kullanıcının söylediği zaman ifadesi, kendi sözleriyle (ör. 'yarın sabah yedi buçuk', 'haftaya pazartesi', 'yarım saat sonra'). "
                  "Tarih ya da saat hesaplama, çevirme.")
SURE_ACIKLAMA = "Kullanıcının söylediği süre, kendi sözleriyle (ör. 'iki dakika otuz saniye', 'yarım saat'). Hesaplama."


def _tojson(x):
    """HF şablon ortamının tojson'u (ensure_ascii=False, varsayılan ayırıcılar)."""
    return json.dumps(x, ensure_ascii=False)


def sistem_istemi(sis, araclar, kurallar=True, eylemler=None):
    """Araçlı sistem mesajının İÇERİĞİ (şablondaki '<|im_start|>system\\n' ile '<|im_end|>' arası). araclar boşsa sis aynen.
    eylemler: kuraldaki eylem listesi (ör. "alarm, zamanlayıcı, mesaj"); verilmezse araç adlarından. A4/A5 (23 Ara): liste
    kaldırılınca tek araç %92 → %80; ölçülen metin listeliydi."""
    if not araclar: return sis
    ey = eylemler or ", ".join(a["function"]["name"].replace("_", " ") for a in araclar)
    ic = sis.strip() + ("\n\n" + kurallar_metni(araclar, ey) if kurallar else "")
    return "# Tools\n\nYou have access to the following functions:\n\n<tools>" + "".join("\n" + _tojson(_istem_tanimi(a)) for a in araclar) + \
        "\n</tools>" + SABLON_TALIMAT + ("\n\n" + ic if ic else "")


def _istem_tanimi(a):
    """İsteme giden tanım: ulag'a özgü üst bilgi ("ulag": yan etki, onay, kural, zaman) çıkar."""
    return {k: v for k, v in a.items() if k != "ulag"}


def kurallar_metni(araclar, eylemler):
    """Türkçe araç kuralları. hatirla/unut satırı yalnız iki araç da tanımlıysa (23 Ara: modüler araç kaydı; ölçülen 10 araçlık kümede
    metin aynı kalır); araçların kendi kuralları ("ulag": {"kural": ...}) sona eklenir."""
    adlar = {a["function"]["name"] for a in araclar}
    sat = ARAC_KURALLARI.format(eylemler=eylemler).split("\n")
    if not {"hatirla", "unut"} <= adlar: sat = [x for x in sat if "hatirla aracı" not in x]
    sat += [f"- {k}" for k in ((a.get("ulag") or {}).get("kural") for a in araclar) if k]
    return "\n".join(sat)


def _deger(v, tip):
    v = v.strip("\n")
    if tip in ("integer", "number"):
        try: return int(v) if tip == "integer" else float(v)
        except ValueError:
            try: f = float(v); return int(f) if tip == "integer" and f.is_integer() else f
            except ValueError: return v
    if tip == "boolean": return v.strip().lower() in ("true", "1", "evet")
    if tip in ("object", "array"):
        try: return json.loads(v)
        except ValueError: return v
    return v


def _tipler(araclar):
    return {a["function"]["name"]: {k: p.get("type", "string") for k, p in a["function"]["parameters"].get("properties", {}).items()}
            for a in araclar or []}


def ayristir(metin, araclar=None):
    """Üretilen metinden çağrılar. Dönüş: (cagrilar, once): cagrilar [{"ad", "arg"}], once çağrıdan önceki konuşma metni.
    Kapanmamış <tool_call> (üretim yarıda kesildi) atlanır. Argüman tipleri şemadan (integer → int)."""
    T = _tipler(araclar); cag = []
    for blok in re.findall(r"<tool_call>(.*?)</tool_call>", metin, re.S):
        m = re.search(r"<function=([^>\s]+)>(.*?)(</function>|$)", blok, re.S)
        if not m: continue
        ad = m.group(1).strip(); tip = T.get(ad, {})
        arg = {p: _deger(v, tip.get(p, "string")) for p, v in re.findall(r"<parameter=([^>\s]+)>\n?(.*?)\n?</parameter>", m.group(2), re.S)}
        cag.append({"ad": ad, "arg": arg})
    once = metin.split(CAGRI_AC)[0].strip() if CAGRI_AC in metin else metin.strip()
    return cag, once


def cagri_metni(cagrilar, once=""):
    """Geçmişe yazılacak asistan sırasının içeriği (şablonun kanonik biçimi; <|im_start|>assistant\\n<think>… hariç)."""
    s = once.strip()
    for i, c in enumerate(cagrilar):
        bas = ("\n\n" if s else "") if i == 0 else "\n"
        s += bas + f"<tool_call>\n<function={c['ad']}>\n" + "".join(
            f"<parameter={k}>\n{_tojson(v) if isinstance(v, (dict, list)) else v}\n</parameter>\n" for k, v in c["arg"].items()) + "</function>\n</tool_call>"
    return s


def sonuc_sirasi(sonuclar):
    """Araç sonuçlarının kullanıcı sırası (şablon: ardışık tool mesajları tek user sırasında birleşir)."""
    return f"{IM_START}user" + "".join(f"\n<tool_response>\n{s}\n</tool_response>" for s in sonuclar) + f"{IM_END}\n"


def zaman_tanimlari(araclar):
    """Araç tanımlarında zaman/süre argümanlarını sözle istenir hâle getir (format 'date-time' / 'duration' ya da ad
    zaman/baslangic/tarih/sure_saniye). Dönüş: yeni tanımlar + {(araç, argüman): "zaman"|"tarih"|"sure"}."""
    import copy
    A = copy.deepcopy(araclar); tur = {}
    for a in A:
        ad = a["function"]["name"]
        for p, s in a["function"]["parameters"].get("properties", {}).items():
            f = s.get("format")
            if f == "duration" or p in ("sure_saniye",):
                tur[(ad, p)] = "sure"; a["function"]["parameters"]["properties"][p] = {"type": "string", "description": SURE_ACIKLAMA}
            elif f in ("date-time", "date") or p in ("zaman", "baslangic", "tarih"):
                tur[(ad, p)] = "tarih" if (f == "date" or p == "tarih") else "zaman"
                s["type"] = "string"; s["description"] = ZAMAN_ACIKLAMA + (" Bugün için boş." if tur[(ad, p)] == "tarih" else "")
    return A, tur


class ZamanCozulemedi(ValueError):
    pass


def zaman_coz(cagri, tur, simdi=None, gelecek=None):
    """Çağrının zaman/süre argümanlarını çöz: zaman → 'YYYY-AA-GGTSS:DD', tarih → 'YYYY-AA-GG', süre → saniye (int).
    Çözülemezse ZamanCozulemedi (ürün kullanıcıya sorar)."""
    simdi = simdi or dt.datetime.now(); arg = dict(cagri["arg"])
    for (ad, p), t in tur.items():
        if ad != cagri["ad"] or p not in arg or arg[p] in ("", None): continue
        v = arg[p]
        if t == "sure":
            sn = ZT.sure_coz(v)
            if sn is None: raise ZamanCozulemedi(f"{p}: {v!r}")
            arg[p] = sn
        else:
            if isinstance(v, str) and re.fullmatch(r"\d{4}-\d\d-\d\d(T\d\d:\d\d(:\d\d)?)?", v): continue      # model zaten ISO verdi
            ileri = ad in gelecek if gelecek is not None else "alarm" in ad          # saat geçmişse ertesi gün (alarm gibi)
            r = ZT.coz(str(v), simdi, tur="alarm" if ileri else None, saat_zorunlu=t == "zaman")
            if r is None: raise ZamanCozulemedi(f"{p}: {v!r}")
            arg[p] = r.date().isoformat() if t == "tarih" else r.strftime("%Y-%m-%dT%H:%M")
    return dict(cagri, arg=arg)


def _gbnf_lit(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def cagri_dilbilgisi(araclar, tur=None, coklu=True):
    """<tool_call> belirtecinden SONRASI için GBNF: yalnız tanımlı araç ve argüman adları; tamsayı argümanlara rakam; metin '<' ve
    satır sonu içermez; tur (zaman_tanimlari) verilirse zaman/süre argümanları tire içeremez: model ISO yazıp kendisi hesaplayamaz,
    sözle yazar (A6/S3: "cuma altıyı çeyrek geçe" → model "2026-12-23T22:40"). Ardışık çağrılar şablon biçiminde. (llama-server 'tools' verilince benzerini kendisi kurar; ürün yolu
    bunu ara katmanda <tool_call> örneklenince başlatır.)"""
    kur = ["root ::= \"\\n\" cagri" + (" ( \"\\n<tool_call>\\n\" cagri )*" if coklu else ""), "cagri ::= \"<function=\" ( " +
           " | ".join(f"f{i}" for i in range(len(araclar))) + " )",
           "metin ::= [^<\\n]+", "ifade ::= [^<\\n-]+", "tamsayi ::= [-+]? [0-9]+", "sayi ::= [-+]? [0-9]+ ( \".\" [0-9]+ )?",
           "mantik ::= \"true\" | \"false\""]
    for i, a in enumerate(araclar):
        f = a["function"]; pr = f["parameters"].get("properties", {})
        dal = []
        for p, s in pr.items():
            t = s.get("type", "string")
            v = "tamsayi" if t == "integer" else "sayi" if t == "number" else "mantik" if t == "boolean" else "metin"
            if tur and (f["name"], p) in tur: v = "ifade"
            if s.get("enum"): v = "( " + " | ".join(_gbnf_lit(str(e)) for e in s["enum"]) + " )"
            dal.append(_gbnf_lit(p + ">\n") + " " + v)
        # her argüman en çok bir kez, tanım sırasıyla (B2/s060, 23 Ara: "p*" aynı argümanı döngüyle yazdırdı, çağrı kapanmadı)
        par = " ".join(f'( "<parameter=" {d} "\\n</parameter>\\n" )?' for d in dal)
        kur.append(f"f{i} ::= {_gbnf_lit(f['name'] + '>' + chr(10))} {par} {_gbnf_lit('</function>' + chr(10) + '</tool_call>')}")
    return "\n".join(kur)


def beyinle_uret(beyin, seq, gbnf, max_tok=250, seed=None, ornekleyici=None):
    """Ürün motoruyla (ulag.brain.LlamaBrain) araç farkında üretim. Sohbet örnekleyicisiyle üretir; <tool_call> örneklenince gövdeyi
    dilbilgisiyle (gbnf: cagri_dilbilgisi(..., coklu=False)) ve CAGRI_ORNEKLEYICI ile </tool_call>'a dek üretir, sonra sohbet
    örnekleyicisine döner (ikinci çağrı ya da <|im_end|>). Dizinin bekleyen logiti olmalı (append'in son çıkışı).
    Dönüş: (metin, {"n_tok", "ms", "ms_ilk_cagri", "n_cagri"}). Metin ayristir() ile çağrılara bölünür."""
    ac, kapa = beyin.tokenize(CAGRI_AC)[0], beyin.tokenize(CAGRI_KAPA)[0]
    orn = dict(CAGRI_ORNEKLEYICI, **(ornekleyici or {}))
    parca, n, ilk, ncag, yeni = [], 0, None, 0, True
    t0 = time.perf_counter()
    while n < max_tok:
        g = beyin.gen(seq, max_tok - n, seed=seed, new=yeni, on_tok=lambda i, t, d: t != ac)
        yeni = False; parca.append(g.text); n += len(g.toks)
        if g.eog or not g.toks or g.toks[-1] != ac: break
        if ilk is None: ilk = 1000 * (time.perf_counter() - t0)
        beyin.dilbilgisi(gbnf, temp=orn["temperature"], top_p=orn["top_p"])
        g = beyin.gen(seq, max_tok - n, mode=beyin.MOD_DILBILGISI, new=False, on_tok=lambda i, t, d: t != kapa)
        parca.append(g.text); n += len(g.toks); ncag += 1
        if g.eog or not g.toks or g.toks[-1] != kapa: break
    return "".join(parca), {"n_tok": n, "ms": 1000 * (time.perf_counter() - t0), "ms_ilk_cagri": ilk, "n_cagri": ncag}


# ---------------------------------------------------------------------------------------------------------- modüler araç kaydı (23 Ara)
# Kullanıcı (23 Ara): "dışarıdan araç tanımlanabilir ve silinebilir olacak mı? … Modüler olması daha iyi olurdu."
# Araç = tanım (OpenAI biçimi) + yürütücü (Python işlevi) + üst bilgi "ulag": {"yan_etki": "okuma"|"yazma", "onay": bool, "kural": str,
# "zaman": "gelecek"}. Tanım, tür ipuçlu bir işlevden kendiliğinden çıkarılabilir (@arac). Zaman ve süre argümanları için Zaman, Tarih,
# Sure türleri: model bunları kullanıcının sözüyle yazar, ulag.zaman_tr çevirir, işlev ISO metni / saniye alır.
class Zaman(str):
    """Tarih ve saat ('YYYY-AA-GGTSS:DD'). Model sözle yazar ('yarın sabah yedi buçuk'), işleve ISO gelir."""


class Tarih(str):
    """Tarih ('YYYY-AA-GG')."""


class Sure(int):
    """Süre, saniye. Model sözle yazar ('iki dakika otuz saniye'), işleve saniye gelir."""


_TUR = {int: {"type": "integer"}, float: {"type": "number"}, bool: {"type": "boolean"}, str: {"type": "string"},
        list: {"type": "array"}, dict: {"type": "object"}, Zaman: {"type": "string", "format": "date-time"},
        Tarih: {"type": "string", "format": "date"}, Sure: {"type": "integer", "format": "duration"}}


def _dok_parcala(dok, adlar=()):
    """Belge metni → (açıklama, {argüman: açıklama}). Argüman satırları 'ad: açıklama' (ad işlevin bir argümanı)."""
    sat = (dok or "").strip().split("\n"); ac, par = [], {}
    for x in sat:
        m = re.match(r"^\s*(\w+)\s*:\s*(.+)$", x)
        if m and m.group(1) in adlar: par[m.group(1)] = m.group(2).strip()
        elif x.strip() and not par: ac.append(x.strip())
    return " ".join(ac), par


def arac(f=None, *, ad=None, aciklama=None, yan_etki="yazma", onay=False, kural=None, gelecek=False, hizli=False):
    """Bir Python işlevini araç olarak işaretle (tanım tür ipuçlarından ve belge metninden):

        @arac(onay=True)
        def mesaj_gonder(kisi: str, metin: str):
            \"\"\"Bir kişiye kısa mesaj gönderir.
                kisi: alıcının adı
                metin: mesajın metni\"\"\"

    yan_etki "okuma" (hava durumu gibi; ileride kullanıcı konuşurken önden yürütülebilir) | "yazma". onay: yürütmeden önce kullanıcıya
    sorulur. gelecek: zaman argümanında geçmiş saat ertesi güne kayar (alarm gibi). hizli: yürütme ~yarım saniyeden kısa (ağ yok); cevap
    yalnız hızlı araç çağrısıysa "Bir saniye." dolgusu söylenmez (23 Ara). İşaretsiz araç yavaş sayılır (dolgulu; güvenli taraf)."""
    def sar(fn):
        fn.__ulag_arac__ = dict(ad=ad, aciklama=aciklama, yan_etki=yan_etki, onay=onay, kural=kural, gelecek=gelecek, hizli=hizli)
        return fn
    return sar(f) if f is not None else sar


def islevden_tanim(fn):
    """Tür ipuçlu işlev → OpenAI biçiminde tanım (+ "ulag" üst bilgisi)."""
    import inspect, typing
    m = getattr(fn, "__ulag_arac__", {}) or {}
    ac, par_ac = _dok_parcala(inspect.getdoc(fn), set(inspect.signature(fn).parameters))
    try: ipucu = typing.get_type_hints(fn)
    except Exception: ipucu = getattr(fn, "__annotations__", {})
    pr, zorunlu = {}, []
    for p in inspect.signature(fn).parameters.values():
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD): continue
        t = ipucu.get(p.name, str); sema = dict(_TUR.get(t, {"type": "string"}))
        if p.name in par_ac: sema["description"] = par_ac[p.name]
        pr[p.name] = sema
        if p.default is p.empty: zorunlu.append(p.name)
    t = {"type": "function", "function": {"name": m.get("ad") or fn.__name__, "description": m.get("aciklama") or ac or fn.__name__,
                                          "parameters": {"type": "object", "properties": pr, "required": zorunlu}}}
    u = {k: m[k] for k in ("yan_etki", "onay", "kural") if m.get(k)}
    if m.get("gelecek"): u["zaman"] = "gelecek"
    u["hiz"] = "hizli" if m.get("hizli") else "yavas"
    if u: t["ulag"] = u
    return t


def yukle(yol):
    """Tanım dosyası (JSON listesi ya da {"araclar": [...]})."""
    v = json.load(open(yol, encoding="utf-8"))
    return v.get("araclar", []) if isinstance(v, dict) else v


class AracHatasi(ValueError):
    pass


class AracKaydi:
    """Araçların kaydı: ekle / sil / tanımlar / yürüt. Tanımı olup işlevi olmayan araç (yalnız JSON) çağrılınca 'yürütücü yok' döner."""

    def __init__(self, araclar=()):
        self._a = {}
        for x in araclar or (): self.ekle(x)

    def ekle(self, x, islev=None):
        """x: @arac işlevi ya da tür ipuçlu herhangi bir işlev, ya da OpenAI biçiminde tanım (sözlük; islev ayrıca verilir)."""
        if isinstance(x, dict) and "function" not in x and x.get("name"):     # Realtime biçimi {"type": "function", "name", ...}
            x = {"type": "function", "function": {k: x[k] for k in ("name", "description", "parameters") if k in x},
                 **({"ulag": x["ulag"]} if "ulag" in x else {})}
        if callable(x) and not isinstance(x, dict): t, islev = islevden_tanim(x), x
        elif isinstance(x, dict) and isinstance(x.get("function"), dict) and x["function"].get("name"): t = json.loads(json.dumps(x))
        else: raise AracHatasi("araç: işlev ya da {'type': 'function', 'function': {'name': ...}} tanımı olmalı")
        ad = t["function"]["name"]
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", ad): raise AracHatasi(f"araç adı yalnız harf, rakam ve '_' olabilir: {ad!r}")
        t["function"].setdefault("parameters", {"type": "object", "properties": {}, "required": []})
        self._a[ad] = (t, islev); return ad

    def sil(self, ad):
        if ad not in self._a: raise KeyError(ad)
        del self._a[ad]

    def adlar(self): return list(self._a)
    def tanimlar(self): return [t for t, _ in self._a.values()]
    def ust(self, ad): return (self._a[ad][0].get("ulag") or {}) if ad in self._a else {}
    def __len__(self): return len(self._a)

    def istemci_mi(self, ad, ws=False):
        """Realtime (ws) kipinde yürütücüsü bu süreçte olmayan araç istemcinindir (uygulama yürütür, sonucu function_call_output ile verir)."""
        return bool(ws) and ad in self._a and self._a[ad][1] is None

    def yaz(self, yol, istemci=False):
        """Tanımları dosyaya (P2 istemi, P3 dilbilgisi, ws_istemci). istemci=True: yürütücüsüz araçlar "ulag": {"istemci": true} alır."""
        T = []
        for t, f in self._a.values():
            if istemci and f is None: t = dict(t, ulag=dict(t.get("ulag") or {}, istemci=True))
            T.append(t)
        with open(yol + ".tmp", "w", encoding="utf-8") as f: json.dump(T, f, ensure_ascii=False, indent=1)
        import os; os.replace(yol + ".tmp", yol)

    def yurut(self, cagri, simdi=None):
        """Çağrıyı yürüt: zaman / süre argümanları çözülür, işlev çağrılır. Dönüş: araç sonucu (JSON'a çevrilebilir sözlük). Hata
        modele sonuç olarak döner ("hata": ...), böylece model kullanıcıya söyleyebilir ya da sorabilir."""
        ad = cagri.get("ad")
        if ad not in self._a: return {"hata": f"'{ad}' adlı bir araç yok"}
        t, islev = self._a[ad]
        if islev is None: return {"hata": "bu aracın yürütücüsü tanımlı değil"}
        _, tur = zaman_tanimlari([t]); gel = {ad} if self.ust(ad).get("zaman") == "gelecek" else None
        try: arg = zaman_coz(cagri, tur, simdi, gelecek=gel)["arg"]
        except ZamanCozulemedi as e: return {"hata": f"zaman anlaşılamadı ({e}); kullanıcıya sor"}
        bilinen = set(t["function"]["parameters"].get("properties", {}))
        eksik = [p for p in t["function"]["parameters"].get("required", []) if p not in arg]
        if eksik: return {"hata": "eksik bilgi: " + ", ".join(eksik) + "; kullanıcıya sor"}
        try: r = islev(**{k: v for k, v in arg.items() if k in bilinen})
        except Exception as e: return {"hata": f"{type(e).__name__}: {e}"[:300]}
        if r is None: return {"durum": "tamam"}
        return r if isinstance(r, dict) else {"sonuc": r}


ONAY_EVET = re.compile(r"\b(evet|olur|tamam|gönder|yap|onayl[ıi]yorum|aynen|tabii|tabi|kur|ekle|doğru)\b", re.I)
ONAY_HAYIR = re.compile(r"\b(hayır|hayir|yok|vazgeç|iptal|dur|bekle|yapma|gönderme|istemiyorum|olmaz)\b", re.I)


def onay_cevabi_mi(metin):
    """Kullanıcının sözü onay mı? True / False / None (belirsiz). Olumsuz söz önceliklidir ("hayır yapma")."""
    k = metin.replace("I", "ı").replace("İ", "i").lower()
    if ONAY_HAYIR.search(k): return False
    if ONAY_EVET.search(k): return True
    return None


ONAY_ISTEGI = {"durum": "onay_gerekli", "not": "Bu işlem geri alınamaz ve henüz YAPILMADI. Kullanıcıya ne yapacağını tek cümleyle söyle ve "
               "onay iste. Kullanıcı onaylarsa aynı aracı aynı bilgilerle yeniden çağır."}


def onay_istegi(ad, arg):
    """Onay gerektiren aracın ilk çağrısına dönen sonuç: işlem yapılmadı; modele kullanıcıya SORMASI söylenir (23 Ara ürün testi: genel
    notla model "Bu mesajı göndermek için onaylıyorum." dedi, soru sormadı)."""
    bilgi = ", ".join(f"{k}: {v}" for k, v in arg.items())
    return {"durum": "yapılmadı, kullanıcının onayı gerekiyor", "islem": f"{ad} ({bilgi})",
            "talimat": "Kullanıcıya bu işlemi yapmak isteyip istemediğini SOR. Tek kısa soru cümlesi kur, soru işaretiyle bitir "
                       "(ör. \"Zeynep'e 'toplantı yarına kaldı' yazayım mı?\"). Kullanıcı evet derse aynı aracı aynı bilgilerle yeniden çağır."}
