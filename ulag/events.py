"""Olay şeması v1 (MIMARI §2.3): tek kayıt defteri, katı doğrulayıcı, msgpack, JSONL; D9 gt yalıtımı (§4.13).

Şema veri olarak tutulur: TYPES[tür] = Ev(yön, izinli src, zorunlu/isteğe bağlı body alanları + türleri).
  make(tür, body, **zarf)  zarfı doldurur (t = SI.simdi_ns(), kaynak başına sayaç n), doğrular
  validate(ev)             hata listesi ("kod: yol: açıklama"); kodlar: notmap missing extra type value unknown_type src sem
  pack/unpack              msgpack (bin tipi: pcm bytes olarak kalır)
  JsonlWriter/read_jsonl   §8.1 kaydı: 'audio' yazılmaz (wav'a gider), başka bytes alanları {"$bytes": uzunluk} ile kısaltılır
  TURN_INPUTS / TurnInbox  sıra yöneticisinin beyaz listesi (§4.1); 'gt' API düzeyinde ona verilemez (D9)

Yorum kararları (belgede açık değil; rapora yazıldı):
  - n kaynak başına artar ama 'audio' kendi sayacını kullanır: ses kayıplı ve JSONL'e yazılmıyor; tek sayaçta her ses
    çerçevesi kayıtta bir boşluk bırakır ve ses dışı kayıp tespit edilemezdi. (src, ses mi) başına ardışık.
  - turn_state.from/to için durum adları: STATES (ASCII; §4.2'deki sırayla).
  - play.o_target isteğe bağlı (§7 S0a, 73'ün bip zamanlaması); decision.kind 'silent' (§4.6 G4'te geçiyor, §2.3 listesinde yok).
  - S0a görev E uzantıları (§2.3'te yok; MIMARI'ye işlenmesi kullanıcı/ana ajan kararı, ext alanlarında gerekçesi):
    hello.cfg (VAD ayarı + saat tanımları kayda), gt.a_end (tutmanın dönüşü), local.reason 'unknown_sys', yeni iç tür 'link'
    (eş bağlandı/koptu; G24'ün sunucu yarısı). tick'in src'si yalnız 'turn' (§2.3 "Sunucu içi"; 'harness' kaldırıldı).
  - Sıra yöneticisinin girişi (tür, src) beyaz listesi: TURN_SRC. src='harness' olan hiçbir olay step'e verilemez (D9).
  - S1 uzantısı: brain_cmd v2 (§2.3 "Açık kalanlar", G4). Eklemeli: v1 alanları ve anlamları aynı, V = 1 kalır (eski kayıtlar
    geçerli kalsın diye sürüm artırılmadı). Yeni op 'fork_decode' = seq_cp(0→1) + seq1'e TEK decode (kuyruk + nokta + POST), her
    parçanın son konumunda logit; içerik alanları parts / toks / text, üretim için max_tok / new. brain_out'a op 'fork_decode' ve
    emergency (G26 acil rebuild yapıldı) eklendi. Gerekçe ve anlamlar brain_cmd / brain_out 'ext' alanlarında; uygulayan ulag/brain.py.
  - S2 uzantısı (13 Kasım 2026, hat ajanı; PLAN S2 §2.0 b/e, §4.1 arayüz sözleşmesi). Hepsi EKLEMELİ ve isteğe bağlı (eski kayıtlar
    geçerli kalır, V = 1): brain_out.text (gen'in cevap metni; artımlı UTF-8 çözücüden sonra) ve brain_out.eog, tts_req.last / tts_chunk.last /
    audio_out.last (son parça işareti zincirin başından taşınır: sıra yöneticisi → TTS → istemci), hello.cfg.profile / play_wait_ms /
    guard (profil, istemcinin bekleyen play süresi ve başlama koruması kayda geçer). Map isteğe bağlı iç anahtar alabilir (_opt).
    Olay dışı yan dosyalar (şemada yok): p3_rows.jsonl, ticks.jsonl, TTS kuyruk_ms (ulag/server.py, ulag/brain_p3.py).
P1 modülü: torch ve numpy içe aktarmaz.
"""
import itertools, json, math, threading, time
from . import sistem as SI
from collections import Counter
import msgpack

V = 1
SRCS = ("client", "ear", "turn", "brain", "tts", "harness")
STATES = ("BOSTA", "DINLE", "SESSIZLIK", "KONUS_ERKEN", "KONUS", "KISIK", "DURAKLADI_ERKEN", "DURAKLADI_GEC")
LOSSY = frozenset({"audio"})          # bus'ta en-eskiyi-at politikası yalnız bunlara
_I64 = 1 << 63
ELIDED = "$bytes"


class SchemaError(ValueError):
    def __init__(self, errs):
        self.errs = list(errs) if isinstance(errs, (list, tuple)) else [str(errs)]
        super().__init__("; ".join(self.errs[:5]))


# ---------------------------------------------------------------- tür tanımları
class _Spec:
    def check(self, v, p, errs, el): raise NotImplementedError
    def sample(self, r): raise NotImplementedError


class Int(_Spec):
    def __init__(self, lo=None, hi=None): self.lo, self.hi = lo, hi
    def __repr__(self): return f"int[{self.lo},{self.hi}]"
    def check(self, v, p, errs, el):
        if type(v) is not int: errs.append(f"type: {p}: int bekleniyor, {type(v).__name__} geldi"); return
        if not -_I64 <= v < _I64: errs.append(f"value: {p}: int64 dışında"); return
        if (self.lo is not None and v < self.lo) or (self.hi is not None and v > self.hi):
            errs.append(f"value: {p}={v} aralık dışı [{self.lo},{self.hi}]")
    def sample(self, r):
        lo = 0 if self.lo is None else self.lo; hi = lo + 100000 if self.hi is None else self.hi
        return lo if r is None else r.randint(lo, hi)


class Num(_Spec):
    def __init__(self, lo=None, hi=None): self.lo, self.hi = lo, hi
    def __repr__(self): return f"num[{self.lo},{self.hi}]"
    def check(self, v, p, errs, el):
        if type(v) not in (int, float): errs.append(f"type: {p}: sayı bekleniyor, {type(v).__name__} geldi"); return
        if type(v) is float and not math.isfinite(v): errs.append(f"value: {p}: sonlu değil ({v})"); return
        if type(v) is int and not -_I64 <= v < _I64: errs.append(f"value: {p}: int64 dışında"); return
        if (self.lo is not None and v < self.lo) or (self.hi is not None and v > self.hi):
            errs.append(f"value: {p}={v} aralık dışı [{self.lo},{self.hi}]")
    def sample(self, r):
        lo = -1000.0 if self.lo is None else float(self.lo); hi = lo + 2000.0 if self.hi is None else float(self.hi)
        return (lo + hi) / 2 if r is None else r.uniform(lo, hi)


class Str(_Spec):
    def __init__(self, nonempty=False): self.nonempty = nonempty
    def __repr__(self): return "str+" if self.nonempty else "str"
    def check(self, v, p, errs, el):
        if type(v) is not str: errs.append(f"type: {p}: str bekleniyor, {type(v).__name__} geldi")
        elif self.nonempty and not v: errs.append(f"value: {p}: boş olamaz")
    def sample(self, r):
        if r is None: return "örnek"
        return "".join(r.choice("abcçdefgğhıijklmnoöprsştuüvyz .?") for _ in range(r.randint(int(self.nonempty), 12))) or "a"


class Bool(_Spec):
    def __repr__(self): return "bool"
    def check(self, v, p, errs, el):
        if type(v) is not bool: errs.append(f"type: {p}: bool bekleniyor, {type(v).__name__} geldi")
    def sample(self, r): return False if r is None else r.random() < 0.5


class Bytes(_Spec):
    def __repr__(self): return "bytes"
    def check(self, v, p, errs, el):
        if type(v) is bytes: return
        if el and type(v) is dict and set(v) == {ELIDED} and type(v[ELIDED]) is int and v[ELIDED] >= 0: return
        errs.append(f"type: {p}: bytes bekleniyor, {type(v).__name__} geldi")
    def sample(self, r): return bytes(64) if r is None else r.randbytes(2 * r.randint(0, 64))


class Enum(_Spec):
    def __init__(self, *vals): self.vals = tuple(vals)
    def __repr__(self): return "enum" + repr(self.vals)
    def check(self, v, p, errs, el):
        if type(v) is not type(self.vals[0]): errs.append(f"type: {p}: {type(self.vals[0]).__name__} bekleniyor, {type(v).__name__} geldi")
        elif v not in self.vals: errs.append(f"value: {p}={v!r} izinli değil {self.vals}")
    def sample(self, r): return self.vals[0] if r is None else r.choice(self.vals)


class Opt(_Spec):
    def __init__(self, s): self.s = s
    def __repr__(self): return f"{self.s!r}?"
    def check(self, v, p, errs, el):
        if v is not None: self.s.check(v, p, errs, el)
    def sample(self, r): return self.s.sample(r) if r is None or r.random() < 0.7 else None


class Union(_Spec):
    def __init__(self, *ss): self.ss = ss
    def __repr__(self): return "|".join(map(repr, self.ss))
    def check(self, v, p, errs, el):
        for s in self.ss:
            e = []; s.check(v, p, e, el)
            if not e: return
        errs.append(f"type: {p}: {self!r} bekleniyor, {type(v).__name__} geldi")
    def sample(self, r): return (self.ss[0] if r is None else r.choice(self.ss)).sample(r)


class List(_Spec):
    def __init__(self, s, maxn=None): self.s, self.maxn = s, maxn
    def __repr__(self): return f"[{self.s!r}]"
    def check(self, v, p, errs, el):
        if type(v) not in (list, tuple): errs.append(f"type: {p}: liste bekleniyor, {type(v).__name__} geldi"); return
        if self.maxn is not None and len(v) > self.maxn: errs.append(f"value: {p}: en çok {self.maxn} öğe"); return
        n0 = len(errs)
        for i, x in enumerate(v):
            self.s.check(x, f"{p}[{i}]", errs, el)
            if len(errs) - n0 >= 3: break
    def sample(self, r): return [self.s.sample(r) for _ in range(2 if r is None else r.randint(0, 4))]


class Tup(_Spec):
    def __init__(self, *ss): self.ss = ss
    def __repr__(self): return "(" + ",".join(map(repr, self.ss)) + ")"
    def check(self, v, p, errs, el):
        if type(v) not in (list, tuple): errs.append(f"type: {p}: {len(self.ss)}'li demet bekleniyor, {type(v).__name__} geldi"); return
        if len(v) != len(self.ss): errs.append(f"value: {p}: {len(self.ss)} öğe bekleniyor, {len(v)} geldi"); return
        for i, (s, x) in enumerate(zip(self.ss, v)): s.check(x, f"{p}[{i}]", errs, el)
    def sample(self, r): return [s.sample(r) for s in self.ss]


class Map(_Spec):
    """İç içe sözlük: anahtar kümesi tam olarak bu (değeri null olabilecekler Opt ile). _opt: bulunmayabilecek anahtarlar (S2 uzantısı;
    ör. hello.cfg.profile). sample(None) isteğe bağlıları da yazar (belirlenimci tam örnek)."""
    def __init__(self, _opt=None, **fields): self.f = fields; self.o = dict(_opt or {})
    def __repr__(self):
        return "{" + ",".join([f"{k}:{s!r}" for k, s in self.f.items()] + [f"{k}?:{s!r}" for k, s in self.o.items()]) + "}"
    def check(self, v, p, errs, el):
        if type(v) is not dict: errs.append(f"type: {p}: sözlük bekleniyor, {type(v).__name__} geldi"); return
        _fields(v, self.f, self.o, p, errs, el)
    def sample(self, r):
        d = {k: s.sample(r) for k, s in self.f.items()}
        for k, s in self.o.items():
            if r is None or r.random() < 0.5: d[k] = s.sample(r)
        return d


def _fields(d, req, opt, p, errs, el):
    for k in req:
        if k not in d: errs.append(f"missing: {p}.{k}")
    for k in d:
        if k not in req and k not in opt: errs.append(f"extra: {p}.{k!s}")
    for k, s in req.items():
        if k in d: s.check(d[k], f"{p}.{k}", errs, el)
    for k, s in opt.items():
        if k in d: s.check(d[k], f"{p}.{k}", errs, el)


U = lambda: Int(0)                    # noqa: E731  negatif olmayan int (indeks, sayaç)
F0 = lambda: Num(0)                   # noqa: E731  negatif olmayan süre (ms)
PROB = lambda: Num(0, 1)              # noqa: E731
WORDS_I = lambda: List(Tup(U(), Str()))               # noqa: E731  [(i, w)]
WORDS_T = lambda: List(Tup(Str(), Num(), Num()))      # noqa: E731  [(w, s0, s1)]
SEQ = lambda: Int(0, 1)               # noqa: E731  n_seq_max 2
BRAIN_OPS = ("append", "fork", "decode_multi", "gen", "drop", "commit", "rebuild")
BRAIN_OPS_V2 = BRAIN_OPS + ("fork_decode",)                         # S1 uzantısı (§2.3 brain_cmd v2)
PROFILES = ("s0a", "t0", "kayit", "s3", "s4", "s5", "s6")     # S2 (s3: 18 Kas; s5: 21 Kas; s6: 22 Kas): hello.cfg.profile (ulag/run.py --profile)
ARA_MS_VARSAYILAN = 128                            # S3b varsayılan (20 Kas kullanıcı kararı "1 ve 2 öneriler kabul"; S3_rapor §2.8)


def ara_varsayilan(profile, v):
    """S3b ara flush'ı (ms): açıkça verilmişse o; verilmezse sistem profillerinde (s3, s4, s5, s6) 128, tabanlarda (t0, kayit, s0a) 0 = kapalı."""
    return int(v) if v is not None else (ARA_MS_VARSAYILAN if profile in ("s3", "s4", "s5", "s6") else 0)


def yield_pre_varsayilan(profile, v, yield_ms):
    """--yield_pre (öngörülü yol verme; kullanıcı 21 Kas: varsayılan "evet"): açıkça verilmişse o; verilmezse yalnız T0 profilinde
    ve yield_ms > 0 iken 1 (sunucu onu yalnız t0'da etkinleştirir), öteki hâllerde 0. Eski T0 koşularını yeniden üretmek için --yield_pre 0."""
    return int(v) if v is not None else (1 if (profile == "t0" and yield_ms) else 0)


class Ev:
    __slots__ = ("type", "dir", "src", "req", "opt", "ext", "sem", "fix")
    def __init__(self, dir, src, req, opt=None, ext=None, sem=None, fix=None):
        self.dir, self.src, self.req, self.opt = dir, tuple(src), req, opt or {}
        self.ext, self.sem, self.fix, self.type = ext or {}, sem, fix, None


def _sem_audio(b):
    if len(b["pcm"]) != 2 * b["n"]: return [f"sem: body.pcm {len(b['pcm'])} bayt, n={b['n']} int16 için {2 * b['n']} olmalı"]
    return []

def _fix_audio(b, r):
    b["n"] = 320; b["pcm"] = bytes(640) if r is None else r.randbytes(640)

def _sem_pcm_even(b):
    return [f"sem: body.pcm tek uzunlukta ({len(b['pcm'])} bayt), int16 olmalı"] if len(b["pcm"]) % 2 else []


def _sem_brain_cmd(b):
    if b["op"] != "fork_decode": return []
    e = []
    if b["seq"] != 1: e.append("sem: body.seq fork_decode'da 1 olmalı (seq_cp 0→1)")
    if not (b.get("parts") or b.get("toks")): e.append("sem: body.parts ya da body.toks fork_decode'da zorunlu")
    return e

def _fix_brain_cmd(b, r):
    if b["op"] == "fork_decode":
        b["seq"] = 1
        if not (b.get("parts") or b.get("toks")): b["parts"] = ["kuyruk", ".", "POST"]


C, S, I, H = "c2s", "s2c", "int", "harness"
TYPES = {
    # ---- istemciden sunucuya
    "hello": Ev(C, ["client"], dict(ver=Union(Int(0), Str(True)), sr_dev=Int(1), sr_in=Int(1), sr_out=Int(1),
                                    block_ms=Num(0), D_ms=Opt(F0()), t_sample=Int(0)),
                opt=dict(cfg=Map(vad=Map(model=Str(True), sha256=Opt(Str()), pad_ms=Num(0), th_on=PROB(), th_off=PROB(),
                                         n_on=Int(1), n_off=Int(1), hyst=Bool(), win=Int(1)),
                                 a_est=Str(), o_clock=Str(), gt_t0=Opt(Str()),
                                 _opt=dict(profile=Enum(*PROFILES), play_wait_ms=F0(), guard=Bool(), early=Bool(), echo=Str(), aec=Str(), barge=Bool(),
                                           mic=Str(), kip=Str(), cihaz=Str(), d_ek_ms=Num()))),   # S0b (26 Kas): canlı istemci; cihaz = JSON metni. d_ek_ms (22 Ara): chirp ölçümü − PortAudio kestirimi, işaretli
                ext={"cfg": "S0a görev E (§3.5, §5.1: a_est'in pad'i ve her saatin tanımı kayda geçer): VAD ayarı, model (mock | onnx + "
                            "sha256), a_est / o / gt saat tanımları. S2 (PLAN §2.0 a, §2.3): isteğe bağlı profile (s0a | t0 | kayit), "
                            "play_wait_ms (sesi henüz gelmemiş sys için play'in bekleme süresi; 0 = S0a davranışı, hemen refuse) ve guard "
                            "(istemcinin başlama koruması; T0'da kapalı, ⚠ sözü kesme). Yoksa S0a davranışı (profil s0a, bekleme 0, koruma açık)"}),
    "audio": Ev(C, ["client"], dict(a0=U(), n=Int(1), pcm=Bytes()), sem=_sem_audio, fix=_fix_audio),
    "vad": Ev(C, ["client"], dict(ev=Enum("start", "end"), a_est=U(), p=PROB(), voiced_ms=F0())),
    "playback_pos": Ev(C, ["client"], dict(sys=Opt(U()), chunk=Opt(U()), o_played=U(), dac_t=Opt(Int(0)),
                                           state=Enum("play", "duck", "pause", "idle")), opt=dict(o_item=Opt(U())),
                       ext={"o_item": "S6 defter v1 (23 Kas): öğe içi çalınan örnek (oyuncunun done'ı); yoksa defter v0"}),
    "local": Ev(C, ["client"], dict(kind=Enum("duck", "unduck", "pause", "refuse", "fade_eof"),
                                    reason=Enum("vad", "early", "t_stop", "guard", "timeout", "eof", "unknown_sys"),
                                    sys=Opt(U()), a=Opt(U()), o=Opt(U())),
                ext={"reason=unknown_sys": "S0a görev E: istemci tutmadığı sys için play alınca refuse ile cevap verir (KONUŞ canlılığı)"}),
    "xrun": Ev(C, ["client"], dict(dir=Enum("in", "out"), count=U())),
    "user_text": Ev(C, ["client"], dict(text=Str(True)), opt=dict(kes=Opt(Bool()), arac=Opt(Bool())),
                    ext={"user_text": "S11a (30 Kas): yazılı kullanıcı sözü (Asistan.yaz → istemci denetim soketi). Varsayılan bekler: kuyruğa girer, "
                                      "sıra boşalınca (asistan susmuş, kullanıcı konuşmuyor) beklemesiz söz alınır. kes=true: çalan cevap kesilir",
                         "arac": "S9 (23 Ara): metin araç sonucudur (<tool_response> blokları); boşlukları korunur, beyne şablon biçimiyle girer"}),
    # ---- sunucudan istemciye
    "audio_out": Ev(S, ["tts", "turn"], dict(sys=U(), chunk=U(), sr=Int(1), pcm=Bytes(), words=WORDS_T(), hold=Bool()),
                    opt=dict(last=Opt(Bool())),
                    ext={"last": "S2 (PLAN §2.0 e, IP-12 a): son parça işareti. Varsa (true/false) istemci bu sys için tampon boşalmasını "
                                 "alttan taşma sayar ve playback_pos{idle}'ı yalnız last=true parçası bitince yollar; yoksa S0a davranışı "
                                 "(tampon boşalınca idle)"},
                    sem=_sem_pcm_even),
    "play": Ev(S, ["turn"], dict(sys=U(), policy=Map(E_ms=F0(), T_stop_ms=F0(), duck_db=Num(), ramp_ms=F0())),
               opt=dict(o_target=U()), ext={"o_target": "§7 S0a, 73: bip örnek düzeyinde zamanlanır"}),
    "cancel": Ev(S, ["turn"], dict(sys=U(), reason=Str()), opt=dict(keep=Opt(Bool())),
                 ext={"keep": "S4 G13a (18 Kas): true ise istemci çalmayı durdurur ama tutulan sesi atmaz (sonra play ile baştan çalınır)"}),
    "resume": Ev(S, ["turn"], dict(sys=U(), o_from=U())),
    "unduck": Ev(S, ["turn"], dict(sys=U())),
    "backchannel": Ev(S, ["turn"], dict(clip_id=Union(Str(True), U()), gain_db=Num())),
    "partial_text": Ev(S, ["ear", "turn"], dict(turn=U(), text=Str(), n_final=U())),
    "turn_state": Ev(S, ["turn"], dict(
        **{"from": Enum(*STATES), "to": Enum(*STATES)}, reason=Str(),
        signals=Map(s_ms=Opt(Num()), cls=Opt(Enum("bos", "A", "B", "C")), p_son_np=Opt(PROB()), p_son_p=Opt(PROB()),
                    punct=Opt(Bool()), veto=Opt(Bool()), morph=Opt(Bool()), filler=Opt(Bool()), probe=Opt(PROB()),
                    n_words=Opt(U())),
        thr=Map(W_A=F0(), W_B=F0(), W_C=F0(), E=F0(), T_stop=F0()))),
    # ---- sunucu içi (kayıt; sıra yöneticisinin girdi/çıktıları)
    "tick": Ev(I, ["turn"], dict(a_now=U())),                      # §2.3 sunucu içi; 'harness' tik yayımlayamaz (D9)
    "link": Ev(I, ["turn"], dict(peer=Enum(*SRCS), state=Enum("up", "down"), reason=Str())),
    "asr_chunk": Ev(I, ["ear"], dict(k=U(), a_end=U(), tokens_new=List(Tup(U(), U())), words_final=WORDS_I(),
                                     partial=Str(), step_ms=F0())),
    "ear_flush": Ev(I, ["ear"], dict(k=U(), kind=Enum("boundary", "mid", "bargein", "vad_end"), words=WORDS_I(),
                                     punct=Str(), voiced_no_token_ms=F0(), clone_ms=F0(), ms=F0())),
    "prosody": Ev(I, ["ear", "turn"], dict(k=U(), f0_slope=Opt(Num()), last_syl_ratio=Opt(F0()), int_drop_db=Opt(Num()),
                                          hold_bit=Bool())),
    "probe": Ev(I, ["ear"], dict(k=U(), p=PROB(), layer=U())),
    # S0a görev E bulgusu: v1 brain_cmd "fork + decode_multi tek atomik komut"u (§2.3, §4.3 adım 1) tek olayda taşıyamıyordu (op tek değer,
    # içerik alanı yok). S1: brain_cmd v2 EKLEMELİ uzantı olarak eklendi (aşağıdaki ext; V artırılmadı, v1 olayları aynen geçerli).
    "brain_cmd": Ev(I, ["turn"], dict(op=Enum(*BRAIN_OPS_V2), seq=SEQ(), n_tok=U(), logit_pos=Opt(List(U()))),
                    opt=dict(parts=Opt(List(Str())), toks=Opt(List(U())), text=Opt(Str()), max_tok=Opt(U()), new=Opt(Bool()),
                             heard=Opt(U()), cut=Opt(Str()), heard_txt=Opt(Str())),
                    ext={"op=fork_decode": "S1 brain_cmd v2 (G4, §4.3 adım 1–3): seq_cp(0→1) + seq1'e TEK decode; parts sırayla yazılır, "
                                           "her boş olmayan parçanın son konumunda logit (ör. [kuyruk_np, nokta, POST] → P_son_np, P_son_p, "
                                           "ilk cevap token'ı). seq = 1 olmalı; parts ya da toks zorunlu. n_tok = planlanan token (G26 için, "
                                           "0 = içerikten)",
                         "parts": "S1 v2: decode_multi / fork_decode içeriği, metin parçaları (P3 token'laştırır; özel token'lar ayrıştırılır)",
                         "toks": "S1 v2: içerik token kimlikleri olarak (parts/text yerine); append, commit, rebuild, decode_multi",
                         "text": "S1 v2: append / commit / rebuild içeriği metin olarak",
                         "max_tok": "S1 v2: gen'de en çok token (yoksa n_tok)",
                         "new": "S1 v2: gen'de yeni cevap (örnekleyici ve presence kümesi sıfırlanır); false = aynı cevaba devam",
                         "heard": "S1 v2: commit'te duyulan asistan token sayısı; P3 seq0'a içerik + POST_HIST + seq1 cevabının ilk "
                                  "'heard' token'ı + <|im_end|>\\n yazar (§2.4 (g); token kimlikleri yeniden token'laştırılmaz)",
                         "cut": "S6 (22 Kas, G21): commit'te duyulan önekten sonra, <|im_end|>'den önce yazılan işaret (\"…\"; §4.11 madde 5)"},
                    sem=_sem_brain_cmd, fix=_fix_brain_cmd),
    "brain_out": Ev(I, ["brain"], dict(op=Enum(*BRAIN_OPS_V2), seq=SEQ(), n_tok=U(), ms=F0(), p_son_np=Opt(PROB()),
                                       p_son_p=Opt(PROB()), first_tok=Opt(Union(Int(0), Str())), n_ctx_used=U()),
                    opt=dict(emergency=Opt(Bool()), text=Opt(Str()), eog=Opt(Bool())),
                    ext={"op=fork_decode": "S1 brain_cmd v2'nin cevabı (aynı alanlar)",
                         "text": "S2 (PLAN §2.0 b): gen'in bu çağrıda ürettiği cevap metni (artımlı UTF-8 çözücüden sonra, Gen.text; EOG'da "
                                 "çözücü boşaltılmış). Sıra yöneticisi parçalayıcıyı bununla besler; brain_tok yalnız kayda gider",
                         "eog": "S2 (hat ajanı; PLAN §2.2 GP 'EOG ya da 160 token → son parça'): gen EOG ile bitti mi (Gen.eog). n_tok EOG "
                                "token'ını da sayar; n_tok < max_tok sezgisi EOG son konumda örneklendiğinde yanılır, bu alan kesindir. "
                                "Duyulan token sayısı (commit.heard) = Σ n_tok − (eog ? 1 : 0)",
                         "emergency": "S1 (G26 / D11): komuttan önce sert bağlam denetimi tutmadı; P3 drop(seq1) + rebuild yaptı "
                                      "(sıra yöneticisi decision{rebuild, emergency} yazar)"}),
    "brain_tok": Ev(I, ["brain"], dict(sys=U(), seq=SEQ(), i=U(), text=Str())),
    "tts_req": Ev(I, ["turn"], dict(sys=U(), chunk=U(), text=Str()), opt=dict(last=Opt(Bool())),
                  ext={"last": "S2 (PLAN §2.0 e, IP-12 a): sıra yöneticisi son parçayı işaretler; yürütücü TTSWorker.submit(last=…)'e, "
                               "tts_chunk.last ve audio_out.last'a geçirir (84 tekrarı son parça kararını da kapsar)"}),
    "tts_chunk": Ev(I, ["tts"], dict(sys=U(), chunk=U(), text=Str(), n=U(), ms=F0(), words=WORDS_T()), opt=dict(last=Opt(Bool())),
                    ext={"last": "S2 (PLAN §2.0 e): isteğin (tts_req.last) son parça işareti aynen"}),
    "decision": Ev(I, ["turn"], dict(kind=Enum("prepare", "reprepare", "take", "silent_cancel", "merge", "resume", "replay",
                                               "yield", "bc", "adapt", "rebuild", "filler_upgrade", "noise", "clarify",
                                               "silent"),
                                     why=Opt(Str())), ext={"kind=silent": "§4.6 G4: 'boşsa yalnız decision{silent}'"}),
    "ctx": Ev(I, ["turn", "brain"], dict(seq0_hash=Str(), heard_words=Union(List(Str()), U()), cut=Opt(U()), mismatch=Bool())),
    "metrics": Ev(I, ["turn", "harness"], dict(ear_p99=Opt(F0()), tok_s=Opt(F0()), xruns=U(), gpu_mib=Opt(F0()),
                                              tick_late_p99=Opt(F0()), D_ms=Opt(F0()), noise=F0())),
    # ---- düzenek (yalnız sınamada)
    "gt": Ev(H, ["harness"], dict(kind=Enum("user_end", "hold_mid", "hold_between", "hold_natural", "filler", "bc", "barge",
                                            "speech_start"),
                                  a=U()), opt=dict(a_end=U()),
             ext={"a_end": "S0a görev E (§8.3 TOR kayıttan): tutmanın sonu = kullanıcının dönüşü (devam sesinin ilk örneği)",
                  "kind=speech_start": "S2 (PLAN §2.3, S0a açık maddesi 'çakışmalı başlamanın ilk söz aralığı'): kullanıcının İLK konuşma "
                                     "başı (61 seti: çevrimdışı Silero başı, 62 ile aynı ayarlar; RTT: etiketli ilk konuşma başı). "
                                     "metrics.speech_after_holds ilk sözü de görsün diye; tutma ya da söz sonu değildir"}),
}
# §2.3'te olmayan, kodda eklenen türler (belge ↔ şema sınamasında 'uzantı' sayılır; MIMARI'ye işlenmesi kullanıcı kararı)
EXT_TYPES = {"link": "S0a görev E: sunucu içi; P2 eşin bağlandığını (hello) / koptuğunu (soket kapandı) sıra yöneticisine bildirir — "
                     "G24'ün sunucu yarısı (→ BOŞTA). src='turn' (olayı sunucu üretir), body.peer = eş adı."}
for _t, _e in TYPES.items(): _e.type = _t
C2S = frozenset(t for t, e in TYPES.items() if e.dir == C)
S2C = frozenset(t for t, e in TYPES.items() if e.dir == S)
INTERNAL = frozenset(t for t, e in TYPES.items() if e.dir == I)
HARNESS = frozenset(t for t, e in TYPES.items() if e.dir == H)

ENV = dict(v=Int(V, V), t=Int(0), a=Opt(Int(0)), o=Opt(Int(0)), src=Enum(*SRCS), type=Str(True), sess=Str(True),
           turn=Int(0), seg=Int(0), sys=Opt(Int(0)), n=Int(0))
ENV_KEYS = tuple(ENV) + ("body",)

# §4.1: step'in girdileri ve çıktıları. 'gt' hiçbir zaman girdi değil (D9).
TURN_INPUTS = frozenset({"vad", "tick", "asr_chunk", "ear_flush", "probe", "brain_out", "tts_chunk", "playback_pos", "local", "link", "user_text"})
TURN_OUTPUTS = frozenset({"brain_cmd", "tts_req", "audio_out", "play", "cancel", "resume", "unduck", "backchannel",
                          "turn_state", "decision"})
assert "gt" not in TURN_INPUTS and TURN_INPUTS <= set(TYPES) and TURN_OUTPUTS <= set(TYPES) and not (HARNESS & TURN_INPUTS)
assert set(EXT_TYPES) <= set(TYPES)
# Girişin (tür, src) beyaz listesi: tür beyaz listede olsa da src düzenek ('harness') ya da türe yabancıysa step'e verilmez.
TURN_SRC = {t: frozenset(TYPES[t].src) - {"harness"} for t in TURN_INPUTS}
assert all(TURN_SRC.values()) and not any("harness" in v for v in TURN_SRC.values())


# ---------------------------------------------------------------- doğrulama
def validate(ev, allow_elided=False):
    """Katı doğrulama → hata listesi (boşsa geçerli). allow_elided: JSONL'den okunan {"$bytes": n} kısaltmalarını kabul et."""
    errs = []
    if type(ev) is not dict: return [f"notmap: olay sözlük değil ({type(ev).__name__})"]
    for k in ENV_KEYS:
        if k not in ev: errs.append(f"missing: {k}")
    for k in ev:
        if k not in ENV and k != "body": errs.append(f"extra: {k!s}")
    for k, s in ENV.items():
        if k in ev and k != "type": s.check(ev[k], k, errs, allow_elided)
    t = ev.get("type"); e = TYPES.get(t) if type(t) is str else None
    if e is None:
        errs.append(f"unknown_type: type={t!r}"); return errs
    if ev.get("src") in SRCS and ev["src"] not in e.src: errs.append(f"src: src={ev['src']} '{t}' için izinli değil {e.src}")
    b = ev.get("body")
    if "body" in ev and type(b) is not dict: errs.append(f"type: body: sözlük bekleniyor, {type(b).__name__} geldi"); return errs
    if b is None: return errs
    n0 = len(errs)
    _fields(b, e.req, e.opt, "body", errs, allow_elided)
    if e.sem and len(errs) == n0 and not (allow_elided and _has_elided(b)): errs.extend(e.sem(b))
    return errs


def _has_elided(x):
    if type(x) is dict: return ELIDED in x or any(_has_elided(v) for v in x.values())
    if type(x) in (list, tuple): return any(_has_elided(v) for v in x)
    return False


def check(ev, allow_elided=False):
    errs = validate(ev, allow_elided)
    if errs: raise SchemaError(errs)
    return ev


# ---------------------------------------------------------------- olay üretimi
SESSION = time.strftime("%Y%m%d-%H%M%S")
_ctr, _ctr_lock = {}, threading.Lock()


def set_session(sess):
    global SESSION
    SESSION = str(sess)


def reset_counters():
    """Yalnız sınamalar için: kaynak sayaçlarını sıfırla."""
    with _ctr_lock: _ctr.clear()


def next_n(src, typ):
    """(src, ses mi) başına ardışık sayaç; itertools.count.__next__ GIL altında atomik."""
    key = (src, typ in LOSSY)
    c = _ctr.get(key)
    if c is None:
        with _ctr_lock: c = _ctr.setdefault(key, itertools.count())
    return next(c)


def _norm(x):
    """tuple → list (msgpack/JSON dönüşünde eşitlik), numpy skaler → Python, dizi/memoryview → bytes (pcm)."""
    tx = type(x)
    if tx is dict: return {k: _norm(v) for k, v in x.items()}
    if tx in (list, tuple): return [_norm(v) for v in x]
    if tx in (int, float, str, bool, bytes) or x is None: return x
    if tx in (bytearray, memoryview): return bytes(x)
    if hasattr(x, "dtype"):
        return x.item() if getattr(x, "ndim", 0) == 0 else x.tobytes()
    return x


def make(type, body=None, *, src=None, sess=None, a=None, o=None, turn=0, seg=0, sys=None, t=None, n=None, check=True):
    """Olay kur: t = SI.simdi_ns() (verilmezse), n = kaynak sayacı (verilmezse), src tek izinliyse kendiliğinden."""
    t = SI.simdi_ns() if t is None else t
    e = TYPES.get(type)
    if e is None: raise SchemaError([f"unknown_type: type={type!r}"])
    if src is None:
        if len(e.src) != 1: raise SchemaError([f"src: '{type}' için src verilmeli {e.src}"])
        src = e.src[0]
    ev = {"v": V, "t": t, "a": a, "o": o, "src": src, "type": type, "sess": SESSION if sess is None else sess,
          "turn": turn, "seg": seg, "sys": sys, "n": 0 if n is None else n, "body": _norm(body or {})}
    if check:
        errs = validate(ev)
        if errs: raise SchemaError(errs)
    if n is None: ev["n"] = next_n(src, type)          # geçersiz olay sayacı ilerletmez
    return ev


def sample(type, rng=None):
    """Şemadan geçerli bir body: rng None → belirlenimci; random.Random → rastgele (bulanık test, D8)."""
    e = TYPES[type]
    b = {k: s.sample(rng) for k, s in e.req.items()}
    for k, s in e.opt.items():
        if rng is not None and rng.random() < 0.5: b[k] = s.sample(rng)
    if e.fix: e.fix(b, rng)
    return b


def random_event(rng, types=None, **env):
    t = rng.choice(sorted(types or TYPES))
    env.setdefault("src", rng.choice(TYPES[t].src))
    return make(t, sample(t, rng), **env)


def schema():
    """Şemanın JSON'a yazılabilir özeti (belge ve sınama için)."""
    return {t: {"dir": e.dir, "src": list(e.src), "req": {k: repr(s) for k, s in e.req.items()},
                "opt": {k: repr(s) for k, s in e.opt.items()}, "ext": e.ext} for t, e in TYPES.items()}


# ---------------------------------------------------------------- msgpack
def pack(ev):
    return msgpack.packb(ev, use_bin_type=True)


def unpack(b):
    return msgpack.unpackb(b, raw=False, use_list=True, strict_map_key=True)


# ---------------------------------------------------------------- JSONL kaydı (§8.1)
def _elide(x):
    tx = type(x)
    if tx is bytes: return {ELIDED: len(x)}
    if tx is dict: return {k: _elide(v) for k, v in x.items()}
    if tx in (list, tuple): return [_elide(v) for v in x]
    return x


class JsonlWriter:
    """Oturum başına events.jsonl. 'audio' yazılmaz (§2.3: wav'a gider); başka bytes alanı {"$bytes": n} olur.
    İş parçacığı güvenli; check=True her satırı yazmadan önce doğrular. Satır tamponlu (buffering=1): her satır yazılınca diske
    gider, çöken süreç (SIGKILL, OOM) en çok yarım son satırı kaybeder (~5,5 KB/s, ~40 satır/s; görev E bulgusu: blok tamponda kuyruk
    kayboluyordu). read_jsonl yarım son satırı atlar ve bildirir."""

    def __init__(self, path, skip=LOSSY, check=False, mode="w"):
        self.path, self.skip, self.validate_rows = path, frozenset(skip), check
        self.f = open(path, mode, encoding="utf-8", buffering=1); self.lock = threading.Lock()
        self.n = 0; self.skipped = Counter()

    def write(self, ev):
        if ev["type"] in self.skip: self.skipped[ev["type"]] += 1; return False
        if self.validate_rows: check(ev)
        line = json.dumps(_elide(ev), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        with self.lock:
            self.f.write(line); self.f.write("\n"); self.n += 1
        return True

    def flush(self):
        with self.lock: self.f.flush()

    def close(self):
        with self.lock:
            if not self.f.closed: self.f.close()

    def __enter__(self): return self
    def __exit__(self, *a): self.close()


def read_jsonl(path, types=None, info=None):
    """Satır satır olaylar; types verilirse yalnız o türler. bytes alanları {"$bytes": n} (validate(..., allow_elided=True)).
    Çöken yazarın yarım SON satırı atlanır: info verilirse info['truncated'] = True, info['truncated_bytes'] = n. Ortadaki bozuk satır
    bozulmadır, istisna verir (sessizce atlanmaz). info['no_final_newline']: son satır tam ama satır sonu yok."""
    if info is not None: info.update(truncated=False, truncated_bytes=0, no_final_newline=False, lines=0)
    with open(path, encoding="utf-8") as f:
        prev = None
        for line in f:
            if prev is not None:
                ev = _jline(prev, False, info)
                if ev is not None and (types is None or ev.get("type") in types): yield ev
            prev = line
        if prev is not None:
            ev = _jline(prev, True, info)
            if ev is not None and (types is None or ev.get("type") in types): yield ev


def _jline(line, last, info):
    if not line.strip(): return None
    try: ev = json.loads(line)
    except json.JSONDecodeError:
        if not last: raise
        if info is not None: info.update(truncated=True, truncated_bytes=len(line.encode("utf-8")))
        return None
    if info is not None:
        info["lines"] += 1
        if last and not line.endswith("\n"): info["no_final_newline"] = True
    return ev


# ---------------------------------------------------------------- D9: sıra yöneticisinin girişi
class GtLeak(RuntimeError):
    """'gt' sıra yöneticisine verilmeye çalışıldı (D9)."""


class NotForTurn(ValueError):
    """Beyaz listede olmayan tür sıra yöneticisine verilmeye çalışıldı."""


def turn_src_ok(ev):
    """(tür, src) sıra yöneticisinin girişine izinli mi (istisnasız; Router süzgeci için)."""
    return type(ev) is dict and ev.get("src") in TURN_SRC.get(ev.get("type"), ())


def turn_guard(ev):
    t = ev.get("type") if type(ev) is dict else None
    if t == "gt": raise GtLeak("gt olayı sıra yöneticisine verilemez (D9)")
    if t not in TURN_INPUTS: raise NotForTurn(f"'{t}' sıra yöneticisinin girdisi değil (§4.1)")
    src = ev.get("src")
    if src == "harness": raise GtLeak(f"düzenek kaynaklı (src=harness) '{t}' sıra yöneticisine verilemez (D9)")
    if src not in TURN_SRC[t]: raise NotForTurn(f"'{t}' için src={src!r} sıra yöneticisinin girişine izinli değil {sorted(TURN_SRC[t])}")
    return ev


def turn_stream(evs, skipped=None):
    """Kayıttan (R0) sıra yöneticisine giden akış: yalnız TURN_INPUTS; gt ve diğerleri süzülür (skipped sayacına)."""
    for ev in evs:
        t = ev.get("type")
        if t in TURN_INPUTS: yield ev
        elif skipped is not None: skipped[t] += 1


class TurnInbox:
    """Sıra yöneticisine olay vermenin tek yolu: push() beyaz liste dışını (gt, src='harness' dahil) reddeder.
    step(state, ev) → (state', komutlar); wrap verilirse her komut önce ona (zarflama + şema doğrulaması), emit verilirse sonuç ona.
    Atomik: bütün komutlar zarflanıp doğrulanmadan durum ilerlemez (zarflamada istisna → durum ve n eski). Yayımda (emit) istisna:
    durum işlenmiştir, geri kalan komutlar yine denenir, ilk istisna sonunda yükseltilir (komut kaybolmaz). Tek iş parçacığı: ilk
    push'un iş parçacığına bağlanır; başka iş parçacığından ya da push içinden push RuntimeError (kayıt gruplaması buna dayanır)."""

    def __init__(self, step, state, emit=None, wrap=None):
        self._step, self.state, self.emit, self.wrap = step, state, emit, wrap
        self.n = 0; self.skipped = Counter(); self._tid = None; self._busy = False

    def push(self, ev):
        turn_guard(ev)
        tid = threading.get_ident()
        if self._tid is None: self._tid = tid
        elif tid != self._tid: raise RuntimeError("TurnInbox.push başka iş parçacığından (sıra yöneticisi tek iş parçacıklı)")
        if self._busy: raise RuntimeError("TurnInbox.push yeniden girildi (emit içinden push)")
        self._busy = True
        try:
            s1, cmds = self._step(self.state, ev)
            out = [self.wrap(c) for c in cmds] if self.wrap is not None else list(cmds)
            self.state = s1; self.n += 1
            if self.emit is not None:                   # her komut denenir; yayım hatası sonrakileri düşürmez, sonunda bildirilir
                errs = []
                for c in out:
                    try: self.emit(c)
                    except Exception as e: errs.append(e)
                if errs: raise errs[0]
        finally:
            self._busy = False
        return cmds

    def offer(self, ev):
        """Karışık akış için: beyaz liste dışıysa sessizce atla (sayılır), değilse push."""
        if ev.get("type") not in TURN_INPUTS: self.skipped[ev.get("type")] += 1; return None
        return self.push(ev)


# ---------------------------------------------------------------- kayıp tespiti
class GapTracker:
    """(src, akış) başına n sürekliliği; akış = 'audio' ya da 'ev'. Ses için a0 sürekliliği ayrıca (örnek cinsinden atlama).
    Yalnız kaynağın bütün olaylarını taşıyan bağlantıda/kayıtta anlamlı (ör. P1 → P2; P2 → P1'de 'turn' olaylarının
    bir kısmı iç olaydır, boşluk kayıp değildir)."""

    def __init__(self):
        self.last, self.seen, self.missing, self.dup = {}, Counter(), Counter(), Counter()
        self.a_next, self.a_jump = {}, Counter()

    def observe(self, ev):
        key = (ev["src"], "audio" if ev["type"] in LOSSY else "ev"); n = ev["n"]; last = self.last.get(key)
        if last is not None:
            if n > last + 1: self.missing[key] += n - last - 1
            elif n <= last: self.dup[key] += 1
        if last is None or n > last: self.last[key] = n
        self.seen[key] += 1
        if ev["type"] == "audio":
            b = ev["body"]; exp = self.a_next.get(ev["src"])
            if exp is not None and b["a0"] != exp: self.a_jump[ev["src"]] += b["a0"] - exp
            self.a_next[ev["src"]] = b["a0"] + b["n"]

    def report(self):
        keys = sorted(set(self.seen) | set(self.missing))
        out = {f"{s}/{k}": {"seen": self.seen[(s, k)], "missing": self.missing[(s, k)], "dup": self.dup[(s, k)]} for s, k in keys}
        for s, j in self.a_jump.items(): out[f"{s}/audio"]["a0_jump_samples"] = j
        return out
