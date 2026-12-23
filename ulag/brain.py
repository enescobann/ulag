"""ulag/brain.py — beyin ara katmanı (MIMARI §3.2, §4.3 adım 3, §4.11). P3 süreci; torch İÇE AKTARMAZ (ctypes + numpy).

Motordan bağımsız arayüz BrainBase'de (LlamaBrain burada, HFBrain ulag_duzenek/brain_hf.py'de; ikisi aynı sınıftan türer, aynı imzalar):
  tokenize(text, special=True) → [tok]            bayt düzeyli BPE; özel token'lar (<|im_end|> …) metinden ayrıştırılır
  append(seq, toks)          → Out                  seq'e yazar; son konumda logit istatistiği (P_son, ilk K)
  fork(src=0, dst=1)         → ms                   llama_memory_seq_cp (kv_unified: KV hücreleri paylaşılır, kopya yok)
  decode_multi(seq, parts)   → Out                  parçaların hepsi TEK decode; her boş olmayan parçanın son konumunda logit;
                                                    Out.part_idx her çıkışın hangi parçadan geldiğini söyler
  fork_decode(parts)         → (fork_ms, Out)       G4: çatal + çok konumlu decode tek atomik komut (brain_cmd v2 'fork_decode');
                                                    decode hata verirse çatal geri alınır (drop(1)), hata yükseltilir
  gen(seq, max_tok, …)       → Gen                  gerçek örnekleyici (presence 1,5 → top_k 20 → temp 0,7 → top_p 0,8 → dist)
  drop(seq=1)                → ms                   seq_rm(seq, -1, -1)
  commit(toks, heard=None)   → (Out, drop_ms)       ÖNCE drop(1), SONRA seq0'a (kuyruk + POST_HIST + duyulan token'lar + <|im_end|>\\n)
                                                    (S1 gözden geçirme: seq1 yaşarken seq0'a yazmak KV'de delik bırakıyordu)
  rebuild(toks=None, between=None) → dict         seq_rm(0) + metinden yeniden doldurma, 64'lük ubatch'lerle; araya `between`
  execute(brain_cmd gövdesi) → [(tür, gövde)]       brain_cmd v2 yürütücüsü (aşağıda rol eşlemesi)
Metin çözme: token_to_piece bayt döndürür; DİZİ BAŞINA bir Utf8Stream artımlı UTF-8 çözücü tutulur (yeni cevapta, fork/drop/commit'te
  sıfırlanır; yalnız EOG'da flush edilir). Böylece bir cevap birden çok gen(new=False) çağrısıyla üretilince (§2.4 (e)) parça sınırına
  düşen çok baytlı karakter bölünmez.
G26 sert bağlam denetimi (D11): her append ve fork'tan önce  n_used(seq0) + planlanan + max_reply ≤ n_ctx − 256.
  Tutmazsa acil yol: drop(seq1) + rebuild(kendi geçmişinden); `self.events`'e ("rebuild", "emergency") yazılır; brain_out.emergency.
P_son ham logitten okunur: softmax(logit)[<|im_end|>] (örnekleyici dönüşümleri uygulanmadan).
Rol eşlemesi (execute, decode_multi / fork_decode): parts KONUMSALDIR — 3 parça (kuyruk_np, nokta, POST) → (P_son_np, P_son_p, ilk
  cevap token'ı); 2 parça (kuyruk_np, POST); 1 parça (POST). Boş parça çıkış vermez ve rolü boş kalır (kayma yok). Kuyruk boşsa
  (§4.3 adım 3) P_son_np seq0'ın son çıkışlı konumunun saklanan logitinden okunur (seq0'ın şu anki son konumuysa; değilse null).
  toks biçiminde logit_pos çıkış konumlarıdır; roller sayıyla aynı kuralla: 3 → (np, p, post), 2 → (np, post), 1 → (post); logit_pos
  yoksa tek çıkış sonda (post). Kuyruğu boş bir karar anı toks biçiminde ifade edilemez; parts biçimi kullanılır.
Şablon: Qwen3.5 enable_thinking=False. PRE/POST 59/62/65/71 ile aynı (SYS dahil); geçmiş asistan sırası şablonun kanonik biçimiyle
  (düşünme bloğu olmadan) commit edilir — append-only seq0 bu yüzden şablonun çok sıralı çıktısıyla aynı token dizisini taşır.
GPU denetimi: n_gpu_layers ≠ 0 iken arka uçta GPU aygıtı yoksa (CUDA_VISIBLE_DEVICES="", çalışma zamanı bulunamadı) LlamaBrain hata
  verir (require_gpu); llama.cpp günlüğü bu durumda da "offloaded 34/34 layers to GPU" yazdığı için günlük satırı kanıt değildir.
"""
import codecs, ctypes as C, os, time
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
from . import ayar as _ayar
# S10f (28 Kas): yollar ulag/ayar.py'den (ortam değişkeni → `ulag kur`'un ayar dosyası → geliştirme makinesinin yolu)
from . import sistem as _SI
LIB_PATH = _ayar.yol("shim", os.path.join(ROOT, "ulag", _SI.kitaplik_adi("brain_shim")))   # libbrain_shim.so | brain_shim.dll (S11c)
GGUF = _ayar.gelistirme("GGUF")                                     # paketsiz (ULAG_PAKET yok) geliştirme varsayılanı
BACKEND_DIR = _ayar.yol("llama_dizini", "")                          # libllama.so, libggml-cuda.so / libggml-cpu-*.so (devingen arka uçlar)

SYS = "Sen Türkçe konuşan bir sesli asistansın. Kısa ve doğal cevap ver."          # 59 / 62 / 65 / 71 ile aynı (M4 eşdeğerliği)
SYS_VOICE = ("Sen Türkçe konuşan bir sesli asistansın. Cevapların sesli okunacak: kısa ve doğal konuş, ilk cümlen kısa olsun. "
             "Rakamları ve sayıları yazıyla yaz. Markdown, liste, başlık ve emoji kullanma. "
             "Yapamayacağın bir eylemi (mesaj gönderme, alarm kurma, arama yapma gibi) yapmış gibi davranma; yapamıyorsan söyle.")
# S2 sesli asistan istemi v2 (PLAN §2.6; metin ajanı). SYS_VOICE + "en fazla üç kısa cümle", "ilk cümle birkaç kelime", "kısaltma ve
# sembol yok". IP-11: metin scripts/s2_sohbet30.py koşmadan önce dondurulur, sha256'sı rapora yazılır (report/mimari/s2/metin_rapor.md);
# yineleme yalnız data/s2/sohbet_gelistirme.json ile.
SYS_VOICE_V2 = ("Sen Türkçe konuşan bir sesli asistansın. Cevapların sesli okunacak: kısa ve doğal konuş, en fazla üç kısa cümle kur. "
                "İlk cümlen yalnız birkaç kelime olsun. Rakamları ve sayıları yazıyla yaz; kısaltma ve sembol kullanma. "
                "Markdown, liste, başlık ve emoji kullanma. "
                "Yapamayacağın bir eylemi (mesaj gönderme, alarm kurma, arama yapma gibi) yapmış gibi davranma; yapamıyorsan söyle.")
IM_START, IM_END = "<|im_start|>", "<|im_end|>"


def pre(sys=SYS): return f"{IM_START}system\n{sys}{IM_END}\n{IM_START}user\n"
POST = f"{IM_END}\n{IM_START}assistant\n<think>\n\n</think>\n\n"       # üretim istemi (enable_thinking=False)
POST_HIST = f"{IM_END}\n{IM_START}assistant\n"                          # geçmişteki asistan sırası (şablonda düşünme bloğu yok)
END_HIST = f"{IM_END}\n"
USER_OPEN = f"{IM_START}user\n"
ROLES = {3: ("np", "p", "post"), 2: ("np", "post"), 1: ("post",)}


class CtxFull(RuntimeError):
    """G26 tutmadı ve acil yol kapalı (ya da acil yoldan sonra da yer yok)."""


class DecodeError(RuntimeError):
    pass


class Utf8Stream:
    """Artımlı UTF-8 çözücü: yarım çok baytlı karakteri bir sonraki parçaya kadar tutar."""
    def __init__(self):
        self.d = codecs.getincrementaldecoder("utf-8")(errors="replace")
    def feed(self, b): return self.d.decode(b, final=False)
    def flush(self): return self.d.decode(b"", final=True)
    def pending(self): return len(self.d.getstate()[0])


class Out:
    """Bir decode'un sonucu. p_end/lse: (n_out,), top_ids/top_l: (n_out, K), rows: (n_out, V) ya da None. part_idx: çıkışın parçası."""
    __slots__ = ("rc", "ms", "ms_dec", "n_tok", "n_done", "p_end", "lse", "top_ids", "top_l", "rows", "seq", "emergency", "part_idx", "n_parts")
    def __repr__(self): return f"Out(rc={self.rc}, ms={self.ms:.2f}, n_tok={self.n_tok}, p_end={np.round(self.p_end, 4).tolist()})"


class Gen:
    __slots__ = ("toks", "text", "eog", "ms_sample", "ms_decode", "ms_wall", "n_fffd", "pieces", "n_dec", "n_cagri")


def _empty_out(K, emergency=False):
    o = Out(); o.n_tok = 0; o.n_done = 0; o.ms = 0.0; o.ms_dec = 0.0; o.rc = 0; o.emergency = emergency; o.rows = None; o.seq = None
    o.p_end = np.zeros(0, np.float32); o.lse = np.zeros(0, np.float32); o.top_ids = np.zeros((0, K), np.int32)
    o.top_l = np.zeros((0, K), np.float32); o.part_idx = []; o.n_parts = 0
    return o


class BrainBase:
    """Motordan bağımsız kısım. Alt sınıf şunları sağlar: tokenize, piece, n_used, pos_max, _decode(seq, toks, out_idx, rows) → Out,
    _fork_raw(src, dst), _rm(seq) → bool, _step(seq, mode, want_p_end) → (tok, eog, ms_sample, ms_decode), _sampler_reset(seed),
    _has_pending(seq), reset_engine(). Ortak durum _init_state()'te."""
    engine = "?"

    def _init_state(self):
        self.seq_toks = {0: [], 1: []}         # dizinin bu ara katmanca bilinen içeriği (rebuild ve G26 için)
        self.open1 = False                      # D3: açık çatal
        self.last_stats = {}                    # dizi başına son çıkışın istatistiği + konumu (§4.3 adım 3: boş kuyrukta P_son_np)
        self.ans_toks = []                      # seq1'in şu anki cevabının üretilmiş token'ları (commit'te duyulan önek)
        self.last_exec = {}                     # execute()'un son komutunun ayrıntılı süreleri
        self._dec = {0: Utf8Stream(), 1: Utf8Stream()}
        self.gen_live = set()
        self.pend = {0: [], 1: []}              # S1-D kanonik biçim: mantıksal olarak yazılmış ama henüz decode edilmemiş token'lar
        self.lazy = {}                          # G3 kararı (18 Kas): gen'in son token'ı örneklendi, decode'u ertelendi {seq: tok}
        self.lazy_ms = []                       # ertelenmiş decode süreleri (finish_lazy)

    # ---------------------------------------------------------------- yardımcılar
    def detok(self, toks, special=False):
        s = Utf8Stream(); return "".join(s.feed(self.piece(t, special)) for t in toks) + s.flush()

    def mesajlar(self, toks=None):
        """S10e: seq0 (ya da verilen token listesi) → OpenAI tarzı mesaj listesi (ulag/mesajlar.py)."""
        from .mesajlar import bol
        return bol(self.detok(list(self.seq_toks[0]) if toks is None else toks, special=True))

    def _as_toks(self, x):
        if x is None: return []
        if isinstance(x, str): return self.tokenize(x)
        return [int(t) for t in x]

    def _note_stats(self, seq, o, out_idx, n):
        """Son çıkış dizinin son konumundaysa o konumun istatistiğini sakla (konumuyla)."""
        if len(out_idx) and out_idx[-1] == n - 1 and o.n_done == n:
            self.last_stats[seq] = {"p_end": float(o.p_end[-1]), "top_id": int(o.top_ids[-1, 0]), "lse": float(o.lse[-1]),
                                    "pos": len(self.seq_toks[seq]) - 1}

    def seq_last_p(self, seq=0):
        """Dizinin ŞU ANKİ son konumundaki P_son (saklanmış çıkıştan); son konumda çıkış alınmadıysa None."""
        s = self.last_stats.get(seq)
        if s is None or s["pos"] != len(self.seq_toks[seq]) - 1 or not self.seq_toks[seq]: return None
        return s["p_end"]

    # ---------------------------------------------------------------- G26 / D11
    def ctx_ok(self, planned):
        return self.n_used(0) + planned + self.max_reply <= self.n_ctx - self.margin

    def _g26(self, planned, what):
        if self.ctx_ok(planned): return False
        if not self.emergency_on: raise CtxFull(f"G26: {what}: n_used0={self.n_used(0)} + {planned} + {self.max_reply} > {self.n_ctx} - {self.margin}")
        if self.open1: self.drop(1)
        r = self.rebuild(); self.events.append(("rebuild", "emergency", what, r["n_tok"]))
        if not self.ctx_ok(planned): raise CtxFull(f"G26: acil rebuild'den sonra da yer yok ({what}, planned={planned})")
        return True

    # ---------------------------------------------------------------- dizi işlemleri
    def append(self, seq, toks, out="last", rows=False, check=True):
        toks = self._as_toks(toks)
        em = self._g26(len(toks), "append") if (check and seq == 0) else False
        if not toks: return _empty_out(self.K, em)
        if out == "last" and getattr(self, "canon", None): out = None   # S1-D kanonik: append'in son konumu bekletilebilir (P_son yalnız kayıt)
        idx = [len(toks) - 1] if out == "last" else ([] if out is None else list(out))
        o = self._decode(seq, toks, idx, rows); o.emergency = em; o.part_idx = [0] * len(idx); o.n_parts = 1
        return o

    def fork(self, src=0, dst=1):
        if self.open1 and dst == 1: raise RuntimeError("D3: açık çatal kapanmadan yeni fork")
        ms = self._fork_raw(src, dst)
        self.seq_toks[dst] = list(self.seq_toks[src]); self.open1 = True; self._dec[dst] = Utf8Stream()
        if src in self.last_stats: self.last_stats[dst] = dict(self.last_stats[src])
        if getattr(self, "canon", None): self.pend[dst] = list(self.pend[src])
        return ms

    def decode_multi(self, seq, parts, rows=False, out_pos=None):
        """parts: [toks | str]; her boş olmayan parçanın son konumunda logit (ya da out_pos verilirse o konumlarda; tek parça).
        Tek decode çağrısı (n_batch'i aşarsa parçalı)."""
        toks, idx, pidx = [], [], []
        P = [self._as_toks(p) for p in parts]
        for pi, t in enumerate(P):
            toks += t
            if t and out_pos is None: idx.append(len(toks) - 1); pidx.append(pi)
        if out_pos is not None:
            idx = [int(x) for x in out_pos]; pidx = list(range(len(idx)))
            if any(b <= a for a, b in zip(idx, idx[1:])) or (idx and (idx[0] < 0 or idx[-1] >= len(toks))):
                raise ValueError(f"logit_pos artan ve [0, {len(toks)}) içinde olmalı: {idx}")
        if not toks: o = _empty_out(self.K); o.seq = seq; return o
        if (getattr(self, "canon", None) and out_pos is None and len(P) >= 2 and not P[0] and self.pend.get(seq)):
            idx.insert(0, -1); pidx.insert(0, 0)        # S1-D kanonik: kuyruk boş, seq0'ın son token'ı bekliyor → P_son_np o konumda
        o = self._decode(seq, toks, idx, rows); o.part_idx = pidx; o.n_parts = len(parts) if out_pos is None else len(idx)
        return o

    def fork_decode(self, parts, rows=False, check=True, out_pos=None):
        """G4: seq_cp(0→1) + seq1'e tek decode (kuyruk + nokta + POST), üç konumda logit. Dönüş: (fork_ms, Out).
        Decode hata verirse çatal geri alınır (drop(1)) ve hata yükseltilir: açık çatal kalmaz (G4 atomikliği)."""
        parts = [self._as_toks(p) for p in parts]
        em = self._g26(sum(map(len, parts)), "fork") if check else False
        ms = self.fork(0, 1); self.ans_toks = []
        try:
            o = self.decode_multi(1, parts, rows, out_pos=out_pos)
        except BaseException:
            try: self.drop(1)
            except Exception: pass
            raise
        o.emergency = em
        return ms, o

    def drop(self, seq=1):
        t = time.perf_counter(); ok = self._rm(seq); ms = 1000 * (time.perf_counter() - t)
        if not ok: raise RuntimeError(f"seq_rm({seq}) reddedildi")
        self.seq_toks[seq] = []; self.last_stats.pop(seq, None); self.gen_live.discard(seq); self._dec[seq] = Utf8Stream()
        if seq == 1: self.open1 = False
        if getattr(self, "canon", None): self.pend[seq] = []
        self._after_rm(seq)
        return ms

    def commit(self, toks, heard=None, rows=False, cut=None, heard_txt=None):
        """§2.4 (g): ÖNCE drop(1), SONRA seq0'a henüz yazılmamış kuyruk + POST_HIST + duyulan asistan token'ları + END_HIST.
        heard None ise toks olduğu gibi yazılır; heard = k ise toks (kuyruk) + POST_HIST + seq1 cevabının ilk k token'ı + END_HIST.
        Sıra (S1 gözden geçirme bulgusu): seq1 yaşarken seq0'a yazılırsa seq0 seq1'in hücrelerinin ARKASINA düşer, drop'tan sonra KV'de
        delik kalır ve sonraki sıraların logitleri temiz düzenle birebir olmaz. Duyulan token'lar drop'tan önce kopyalanır.
        S6 (G21): cut verilirse (ör. "…") duyulan token'lardan sonra, END_HIST'ten önce yazılır (kesilen cevabın temsili, MIMARI §4.11 m. 5).
        Dönüş: (Out | None, drop_ms)."""
        toks = self._as_toks(toks); ans = list(self.ans_toks)
        d = self.drop(1) if self.open1 else 0.0
        if heard is not None:
            more = self.tokenize((" " if heard else "") + heard_txt) if heard_txt else []      # S6 defter v1: yarım parçanın duyulan kelimeleri
            toks = toks + self.tokenize(POST_HIST) + ans[:heard] + more + (self.tokenize(cut) if cut else []) + self.tokenize(END_HIST)
        o = self.append(0, toks, rows=rows) if toks else None
        return o, d

    def gen(self, seq, max_tok, mode=None, seed=None, new=True, on_tok=None, p_end=False, lazy_last=False):
        """Gerçek örnekleyiciyle üretim. Son logit bu diziye ait olmalı (fork_decode/append'in son çıkışı ya da saklanmış satır).
        on_tok(i, tok, text_delta) False dönerse durur. Metin dizi başına artımlı çözücüden: yarım karakter sonraki çağrıya kalır,
        EOG'da flush edilir. Dönüş: Gen (text = bu çağrının tam karakterleri; n_dec = decode edilen token, EOG hariç)."""
        mode = self.mode if mode is None else mode
        if new:
            self._sampler_reset(self.seed if seed is None else seed); self._dec[seq] = Utf8Stream()
        if not self._has_pending(seq): raise RuntimeError(f"gen({seq}): bu dizinin bekleyen logiti yok")
        g = Gen(); g.toks, g.pieces, g.ms_sample, g.ms_decode = [], [], [], []; g.eog = False
        dec = self._dec[seq]; txt = []; self.gen_live.add(seq)
        t0 = time.perf_counter()
        try:
            for i in range(max_tok):
                if lazy_last and i == max_tok - 1 and not p_end and hasattr(self, "_step_lazy"):
                    tok, eog, ms_s, ms_d = self._step_lazy(seq, mode)       # G3: son token örneklenir, decode finish_lazy'de
                else: tok, eog, ms_s, ms_d = self._step(seq, mode, p_end)
                g.toks.append(tok); g.ms_sample.append(ms_s); g.ms_decode.append(ms_d)
                if eog: g.eog = True; break
                self.seq_toks[seq].append(tok)
                if seq == 1: self.ans_toks.append(tok)
                pc = self.piece(tok); g.pieces.append(pc); d = dec.feed(pc); txt.append(d)
                if on_tok is not None and on_tok(i, tok, d) is False: break
        finally:
            self.gen_live.discard(seq)
        if g.eog:
            txt.append(dec.flush()); self._dec[seq] = Utf8Stream()
        g.text = "".join(txt); g.n_fffd = g.text.count("\ufffd"); g.n_dec = len(g.toks) - int(g.eog)
        g.ms_wall = 1000 * (time.perf_counter() - t0)
        return g

    # ---------------------------------------------------------------- S9: araç çağırma (report/mimari/arac/PLAN.md §3)
    def araclari_kur(self, gbnf, ornekleyici=None, max_cagri=300):
        """Araç farkında üretimi aç (gbnf: ulag.arac.cagri_dilbilgisi(..., coklu=False); None: kapat). Açıkken execute('gen')
        arac_gen'i kullanır: <tool_call> örneklenince çağrı gövdesi dilbilgisiyle ve düşük sıcaklıkla </tool_call>'a dek AYNI komutta
        tamamlanır (gen parçası max_tok'u aşabilir; en çok max_cagri belirteç)."""
        if gbnf is None: self.arac = None; return
        from . import arac as A
        if not self.dilbilgisi_var: raise RuntimeError("araç çağırma dilbilgisi ister (bs_grammar_set); `ulag kur` ile yeniden derleyin")
        o = dict(A.CAGRI_ORNEKLEYICI, **(ornekleyici or {}))
        self.arac = {"ac": self.tokenize(A.CAGRI_AC)[0], "kapa": self.tokenize(A.CAGRI_KAPA)[0], "gbnf": gbnf, "orn": o, "max_cagri": max_cagri}

    def arac_gen(self, seq, max_tok, new=True, on_tok=None, seed=None):
        """gen() + araç çağrısı (araclari_kur). Çağrıdan sonra yalnız EOG ya da yeni çağrı beklenir (şablon: çağrıdan SONRA metin yok);
        4 belirteçte gelmezse üretim biter (eog = doğru sayılır). Dönüş: birleşik Gen (toks, text, eog, ms_sample, ms_decode, n_cagri)."""
        A = self.arac; T = Gen(); T.toks, T.pieces, T.ms_sample, T.ms_decode, T.eog, T.n_cagri = [], [], [], [], False, 0
        txt = []; t0 = time.perf_counter(); yeni = new; butce = max_tok; cagri_sonrasi = False

        def ekle(g):
            T.toks += g.toks; T.pieces += g.pieces; T.ms_sample += g.ms_sample; T.ms_decode += g.ms_decode; txt.append(g.text)

        while True:
            def cb(i, t, d):
                r = None if on_tok is None else on_tok(i, t, d)
                return False if t == A["ac"] else r
            g = self.gen(seq, max(1, butce), seed=seed, new=yeni, on_tok=cb); yeni = False; ekle(g)
            if g.eog: T.eog = True; break
            if not g.toks or g.toks[-1] != A["ac"]:
                if cagri_sonrasi: T.eog = True              # çağrıdan sonra konuşma: kesilir (zorla bitiş)
                break
            self.dilbilgisi(A["gbnf"], temp=A["orn"]["temperature"], top_p=A["orn"]["top_p"], presence=A["orn"].get("presence_penalty", 0.0))
            try:
                def cb2(i, t, d):
                    if on_tok is not None: on_tok(i, t, d)
                    return False if t == A["kapa"] else None
                g2 = self.gen(seq, A["max_cagri"], mode=self.MOD_DILBILGISI, new=False, on_tok=cb2)
            finally: self.dilbilgisi(None)
            ekle(g2); T.n_cagri += 1
            if g2.eog or not g2.toks or g2.toks[-1] != A["kapa"]: T.eog = True; break
            cagri_sonrasi = True; butce = 4
        if T.eog and not (T.toks and self.is_eog(T.toks[-1])): txt.append(self.flush_text(seq))
        T.text = "".join(txt); T.n_fffd = T.text.count("\ufffd"); T.n_dec = len(T.toks) - int(bool(T.toks) and self.is_eog(T.toks[-1]))
        T.ms_wall = 1000 * (time.perf_counter() - t0)
        return T

    def flush_text(self, seq):
        """Cevap EOG'suz bittiyse (en çok token) çözücüde kalan yarım karakter: flush (U+FFFD olabilir) ve sıfırla."""
        s = self._dec[seq].flush(); self._dec[seq] = Utf8Stream(); return s

    # ---------------------------------------------------------------- bağlam yeniden kurma (§4.11 madde 6)
    def history_tokens(self, keep=None):
        """seq0'ın token'ları <|im_start|> sınırlarında mesajlara bölünür; ilk mesaj (sistem) + sondan geriye ≤ keep token'lık
        tam mesajlar + açık son mesaj. D2: seq0 yalnız kesin kelime, duyulan token ve şablon token'ı taşıdığı için yeniden yazım
        aynı içeriği taşır."""
        keep = self.keep if keep is None else keep
        S = self.tokenize(IM_START)[0]; t = self.seq_toks[0]
        cut = [i for i, x in enumerate(t) if x == S] + [len(t)]
        msgs = [t[a:b] for a, b in zip(cut[:-1], cut[1:])]
        if not msgs: return list(t)
        head, rest = msgs[0], msgs[1:]
        out, n = [], 0
        for m in reversed(rest):
            if out and n + len(m) > keep: break
            out.insert(0, m); n += len(m)
        return head + [x for m in out for x in m]

    def rebuild(self, toks=None, between=None):
        """D7: yalnız seq1 yokken. seq_rm(0) + toks (None ise kendi geçmişinden) 64'lük ubatch'lerle; her ubatch'ten sonra between(i)."""
        if self.open1: raise RuntimeError("D7: seq1 varken rebuild yok")
        toks = self.history_tokens() if toks is None else self._as_toks(toks)
        t0 = time.perf_counter(); ok = self._rm(0)
        if not ok: raise RuntimeError("rebuild: seq_rm(0) reddedildi")
        self.seq_toks[0] = []; self.last_stats.pop(0, None); self._dec[0] = Utf8Stream(); self._after_rm(0)
        per = []
        if getattr(self, "canon", None): self.pend[0] = []
        for i in range(0, len(toks), self.n_ubatch):
            ch = toks[i:i + self.n_ubatch]
            o = self._decode(0, ch, [len(ch) - 1] if (i + self.n_ubatch >= len(toks) and not getattr(self, "canon", None)) else [])
            per.append(o.ms)
            if between is not None: between(i // self.n_ubatch)
        return {"n_tok": len(toks), "ms": 1000 * (time.perf_counter() - t0), "ubatch_ms": per}

    def reset(self):
        self.reset_engine(); self._init_state()

    def warmup(self, sys_text=SYS):
        """MIMARI §7 S1 "ısınma açılışa bağlanır": tek sentetik tam sıra — append, fork, çok çıkışlı decode, gen, drop, commit,
        64 token'lık rebuild ubatch'i. Bütün kod yolları (seq1'in yinelemeli kopyalı ilk decode'u dahil) bir kez koşar."""
        t = time.perf_counter(); self.reset()
        self.append(0, pre(sys_text) + "merhaba bugün")
        self.append(0, " hava nasıl")
        self.fork_decode([" olacak", "?", POST]); self.gen(1, 4); self.drop(1)
        self.append(0, " yarın")
        self.fork_decode([" sabah", ".", POST]); self.gen(1, 4); self.gen(1, 4, new=False)
        self.commit(" sabah.", heard=3)
        h = self.history_tokens(); self.rebuild(h[: max(1, min(len(h), self.n_ubatch))])
        self.reset()
        return 1000 * (time.perf_counter() - t)

    # ---------------------------------------------------------------- brain_cmd v2 (ulag/events.py uzantısı) → brain_out gövdeleri
    def _roles(self, o, n_roles_from):
        """Out → {rol: çıkış satırı}. n_roles_from: parça sayısı (parts) ya da logit_pos uzunluğu (toks)."""
        names = ROLES.get(n_roles_from)
        if names is None: raise ValueError(f"rol eşlemesi 1–3 parça/konum içindir, {n_roles_from} geldi")
        return {names[pi]: j for j, pi in enumerate(o.part_idx)}, names

    def execute(self, b, sys=0, on_tok=None, emit=None):
        """brain_cmd gövdesi → [(tür, gövde)] (brain_out, brain_tok). Gövde alanları events.py'deki v2 uzantısında; rol eşlemesi modül
        belgesinde. emit(tür, gövde) verilirse brain_tok'lar üretildikçe hemen gönderilir (P3 akışı); dönüş listesinde yalnız brain_out."""
        if self.lazy: self.finish_lazy()          # G3: ertelenmiş decode her komuttan önce tamamlanır (P3 normalde brain_out'tan hemen sonra yapar)
        op = b["op"]; seq = b["seq"]; out = []; t0 = time.perf_counter()
        body = {"op": op, "seq": seq, "n_tok": 0, "ms": 0.0, "p_son_np": None, "p_son_p": None, "first_tok": None, "n_ctx_used": 0}
        em = False
        if op == "append":
            o = self.append(seq, b.get("toks") if b.get("toks") is not None else b.get("text", ""))
            body.update(n_tok=o.n_tok, p_son_np=float(o.p_end[-1]) if len(o.p_end) else None); em = o.emergency
            self.last_exec = {"dec_ms": o.ms, "dec_c_ms": o.ms_dec}
        elif op == "fork":
            self.last_exec = {"fork_ms": self.fork(0, seq)}
        elif op in ("decode_multi", "fork_decode"):
            lp = b.get("logit_pos")
            if b.get("parts") is not None:
                parts = list(b["parts"]); out_pos = None; nr = len(parts)
            elif b.get("toks") is not None:
                parts = [b["toks"]]; out_pos = lp if lp else [len(b["toks"]) - 1]; nr = len(out_pos)
            else:
                parts = [b.get("text", "")]; out_pos = None; nr = 1
            np0 = self.seq_last_p(0) if op == "fork_decode" else self.seq_last_p(seq)     # boş kuyrukta P_son_np (§4.3 adım 3)
            if op == "fork_decode":
                fms, o = self.fork_decode(parts, out_pos=out_pos); em = o.emergency
                self.last_exec = {"fork_ms": fms, "dec_ms": o.ms, "dec_c_ms": o.ms_dec, "n_tok": o.n_tok}
            else:
                o = self.decode_multi(seq, parts, out_pos=out_pos); self.last_exec = {"dec_ms": o.ms, "dec_c_ms": o.ms_dec, "n_tok": o.n_tok}
            if em: np0 = self.seq_last_p(0)                                                  # acil rebuild seq0'ı yeniden yazdı
            role, names = self._roles(o, nr)
            pe = [float(x) for x in o.p_end]
            p_np = pe[role["np"]] if "np" in role else (np0 if "np" in names else None)
            p_p = pe[role["p"]] if "p" in role else None
            ft = int(o.top_ids[role["post"], 0]) if "post" in role else (int(o.top_ids[-1, 0]) if len(pe) else None)
            body.update(n_tok=o.n_tok, first_tok=ft, p_son_np=p_np, p_son_p=p_p)
            self.last_exec["roles"] = {k: pe[j] for k, j in role.items()}
        elif op == "gen":
            def cb(i, tok, d):
                if emit is not None: emit("brain_tok", {"sys": sys, "seq": seq, "i": i, "text": d})
                else: out.append(("brain_tok", {"sys": sys, "seq": seq, "i": i, "text": d}))
                return None if on_tok is None else on_tok(i, tok, d)
            if getattr(self, "arac", None):              # S9: araç farkında üretim (bayrak: brain_p3 --araclar)
                g = self.arac_gen(seq, b.get("max_tok") or b.get("n_tok") or 1, new=b.get("new", True), on_tok=cb); self._s2_last_gen = g
            else:
                g = self.gen(seq, b.get("max_tok") or b.get("n_tok") or 1, new=b.get("new", True), on_tok=cb, lazy_last=bool(getattr(self, "lazy_last", False)))
            body.update(n_tok=len(g.toks), first_tok=g.toks[0] if g.toks else None)
            self.last_exec = {"sample_ms": g.ms_sample, "decode_ms": g.ms_decode, "eog": g.eog, "n_dec": g.n_dec}
        elif op == "drop":
            self.last_exec = {"drop_ms": self.drop(seq)}
        elif op == "commit":
            o, dms = self.commit(b.get("toks") if b.get("toks") is not None else b.get("text", ""), heard=b.get("heard"), cut=b.get("cut"),
                                heard_txt=b.get("heard_txt"))
            body.update(n_tok=o.n_tok if o else 0); em = bool(o and o.emergency)
            self.last_exec = {"append_ms": o.ms if o else 0.0, "drop_ms": dms}
        elif op == "rebuild":
            r = self.rebuild(b.get("toks") if b.get("toks") is not None else (b.get("text") or None)); body.update(n_tok=r["n_tok"])
            self.last_exec = r
        else:
            raise ValueError(op)
        body["ms"] = 1000 * (time.perf_counter() - t0); body["n_ctx_used"] = max(0, self.n_used(0))
        if em: body["emergency"] = True              # şemada p_son_np / p_son_p / first_tok zorunlu anahtar, değer null olabilir
        out.append(("brain_out", body))
        return out


def _nv_dizinleri():
    """nvidia-cuda-runtime-cu12 / nvidia-cublas-cu12 tekerlerinin kurulu olduğu 'nvidia' ad alanı dizinleri (bu yorumlayıcının
    site-packages'ı; geliştirme ortamında torch cu124 tekerlerinin CUDA 12.x çalışma zamanı)."""
    import importlib.util
    try:
        sp = importlib.util.find_spec("nvidia")
        return list(sp.submodule_search_locations) if sp and sp.submodule_search_locations else []
    except (ImportError, ValueError):
        return []


def _preload_cuda():
    """libggml-cuda.so libcudart.so.12 / libcublas.so.12 istiyor; sistemde yok, venv'in nvidia tekerlerinde var (gguf_cevir.sh ve
    §12d'deki llama-bench koşuları da LD_LIBRARY_PATH ile bunları kullandı). Soname'leri RTLD_GLOBAL ile önceden yüklemek, arka uç
    dlopen edildiğinde aynı kütüphanelerin bulunmasını sağlar (LD_LIBRARY_PATH gerekmez). torch içe aktarılmaz."""
    for rel in ("cuda_runtime/lib/libcudart.so.12", "cublas/lib/libcublasLt.so.12", "cublas/lib/libcublas.so.12"):
        for nv in _nv_dizinleri():
            p = os.path.join(nv, rel)
            if os.path.exists(p): C.CDLL(p, mode=C.RTLD_GLOBAL); break


def _win_dll_yollari():
    """S11c Windows: llama.cpp DLL'leri ve CUDA çalışma zamanı (nvidia tekerleri: <nv>/cuda_runtime/bin, <nv>/cublas/bin) bağımlılık
    aramasına eklenir. ggml arka uçları (ggml-cuda.dll) C tarafında LoadLibrary ile yüklendiği için PATH de güncellenir."""
    dirs = [BACKEND_DIR] + [os.path.join(nv, alt, "bin") for nv in _nv_dizinleri() for alt in ("cuda_runtime", "cublas")]
    dirs = [d for d in dirs if d and os.path.isdir(d)]
    for d in dirs:
        try: os.add_dll_directory(d)
        except (OSError, AttributeError): pass
    os.environ["PATH"] = os.pathsep.join(dirs + [os.environ.get("PATH", "")])


def dilbilgisi_dosyada(yol=None):
    """Ara katman dosyası dilbilgisi işlevini (bs_grammar_set) taşıyor mu? Kitaplık yüklenmeden (CUDA yok), dışa aktarım adı aranır.
    Eski derleme (Windows'un önceden derlenmiş DLL'i, `ulag kur`'u yeniden koşmamış kurulum) False; dosya yoksa None (hata yükleyicide)."""
    yol = yol or LIB_PATH
    if not os.path.isfile(yol): return None
    with open(yol, "rb") as f: return b"bs_grammar_set" in f.read()


def _load_lib():
    if _SI.WINDOWS:
        if not BACKEND_DIR or not os.path.isfile(os.path.join(BACKEND_DIR, "llama.dll")):
            raise RuntimeError(f"llama.cpp DLL'leri bulunamadı (llama_dizini={BACKEND_DIR!r}); önce `ulag kur`")
        if not os.path.isfile(LIB_PATH): raise RuntimeError(f"beyin ara katmanı yok: {LIB_PATH}; önce `ulag kur`")
        _win_dll_yollari()
        for k in ("ggml-base", "ggml", "llama"): C.CDLL(os.path.join(BACKEND_DIR, k + ".dll"))
        return _imzalar(C.CDLL(LIB_PATH))
    if not BACKEND_DIR or not os.path.isfile(os.path.join(BACKEND_DIR, "libllama.so")):
        raise RuntimeError(f"llama.cpp kütüphaneleri bulunamadı (llama_dizini={BACKEND_DIR!r}); önce `ulag kur` "
                           "ya da ULAG_LLAMA_DIZINI=<llama.cpp b11972 dizini>")
    if not os.path.isfile(LIB_PATH):
        raise RuntimeError(f"beyin ara katmanı yok: {LIB_PATH}; önce `ulag kur` (gcc ile derler) ya da ULAG_SHIM=<libbrain_shim.so>")
    _preload_cuda()
    for so in ("libggml-base.so", "libggml.so", "libllama.so"):     # S10f: ara katmanın RUNPATH'ine bağlı kalmasın (aynı dosyalar)
        C.CDLL(os.path.join(BACKEND_DIR, so), mode=C.RTLD_GLOBAL)
    return _imzalar(C.CDLL(LIB_PATH))


def _imzalar(lib):
    vp, i32, f32, u32 = C.c_void_p, C.c_int32, C.c_float, C.c_uint32
    P = C.POINTER
    sig = {
        "bs_init": (vp, [C.c_char_p, C.c_char_p] + [C.c_int] * 10 + [C.c_int, f32, f32, f32, u32]),
        "bs_free": (None, [vp]),
        "bs_n_vocab": (C.c_int, [vp]), "bs_n_ctx": (C.c_int, [vp]), "bs_n_ctx_seq": (C.c_int, [vp]),
        "bs_n_batch": (C.c_int, [vp]), "bs_n_ubatch": (C.c_int, [vp]), "bs_n_seq_max": (C.c_int, [vp]),
        "bs_is_eog": (C.c_int, [vp, i32]),
        "bs_tokenize": (C.c_int, [vp, C.c_char_p, C.c_int, P(i32), C.c_int, C.c_int, C.c_int]),
        "bs_piece": (C.c_int, [vp, i32, C.c_char_p, C.c_int, C.c_int]),
        "bs_row_stats": (C.c_int, [vp, C.c_int, i32, C.c_int, P(f32), P(f32), P(i32), P(f32), P(f32)]),
        "bs_decode": (C.c_int, [vp, P(i32), C.c_int, C.c_int, C.c_int, P(i32), C.c_int, i32, C.c_int, P(f32), P(f32), P(i32), P(f32),
                                P(f32), P(C.c_int64), P(C.c_int)]),
        "bs_seq_cp": (None, [vp, C.c_int, C.c_int]), "bs_seq_rm": (C.c_int, [vp, C.c_int, C.c_int, C.c_int]),
        "bs_seq_pos_min": (C.c_int, [vp, C.c_int]), "bs_seq_pos_max": (C.c_int, [vp, C.c_int]),
        "bs_mem_clear": (None, [vp]), "bs_state_seq_size": (C.c_size_t, [vp, C.c_int]),
        "bs_sampler_reset": (None, [vp, u32]), "bs_sample": (i32, [vp, C.c_int, C.c_int, P(f32)]),
        "bs_gen_step": (C.c_int, [vp, C.c_int, C.c_int, i32, P(f32), P(i32), P(f32), P(C.c_int64)]),
        "bs_gen_sample": (C.c_int, [vp, C.c_int, P(f32), P(i32), P(C.c_int64)]),          # G3 kararı (18 Kas): ertelenmiş üretim adımı
        "bs_decode_one": (C.c_int, [vp, C.c_int, i32, P(C.c_int64)]),
        "bs_log_get": (C.c_size_t, [C.c_char_p, C.c_size_t]), "bs_log_clear": (None, []),
        "bs_gpu_devices": (C.c_int, [C.c_char_p, C.c_int]),
    }
    for k, (r, a) in sig.items():
        f = getattr(lib, k); f.restype = r; f.argtypes = a
    if hasattr(lib, "bs_grammar_set"):         # S9 (23 Ara): araç çağrısı dilbilgisi; eski derlenmiş ara katmanda yok (araçlar kapalı kalır)
        lib.bs_grammar_set.restype = C.c_int; lib.bs_grammar_set.argtypes = [vp, C.c_char_p, f32, f32, f32]
    return lib


def _p(a, t): return a.ctypes.data_as(C.POINTER(t))


class LlamaBrain(BrainBase):
    """llama.cpp b11972 (CUDA) üzerinde Qwen3.5-4B Q4_K_M. Varsayılanlar MIMARI §3.2'nin yapılandırması."""
    engine = "llama.cpp-b11972 Q4_K_M"

    def __init__(self, gguf=None, n_ctx=4096, n_seq_max=2, n_batch=64, n_ubatch=64, kv_unified=True, flash_attn=1,
                 n_gpu_layers=-1, n_threads=2, vocab_only=False, verbose=0, top_k=20, top_p=0.8, temp=0.7, presence=1.5,
                 seed=1234, sampler_mode=1, max_reply=160, ctx_margin=256, keep_tokens=1500, emergency=True, K=8, require_gpu=None,
                 canon=None):
        if gguf is None:                                              # S10a: etkin paket (ULAG_PAKET) varsa onun beyni
            from . import paket as _P; gguf = _P.yol("beyin", GGUF)
            if not gguf: raise RuntimeError("beyin modeli yok: model paketi verin (ULAG_PAKET ya da `ulag kur`) ya da gguf= yolu")
        self.lib = _load_lib()
        self.cfg = dict(gguf=gguf, n_ctx=n_ctx, n_seq_max=n_seq_max, n_batch=n_batch, n_ubatch=n_ubatch, kv_unified=kv_unified,
                        flash_attn=flash_attn, n_gpu_layers=n_gpu_layers, n_threads=n_threads, top_k=top_k, top_p=top_p, temp=temp,
                        presence=presence, seed=seed, sampler_mode=sampler_mode, max_reply=max_reply, ctx_margin=ctx_margin,
                        keep_tokens=keep_tokens, graph_reuse_disable=os.environ.get("LLAMA_GRAPH_REUSE_DISABLE", "0"))
        t = time.perf_counter()
        self.h = self.lib.bs_init(gguf.encode(), BACKEND_DIR.encode(), n_ctx, n_seq_max, n_batch, n_ubatch, int(kv_unified), int(flash_attn), n_gpu_layers,
                                  n_threads, int(vocab_only), verbose, top_k, top_p, temp, presence, seed)
        if not self.h: raise RuntimeError("bs_init başarısız:\n" + self.log()[-3000:])
        self.load_s = time.perf_counter() - t
        gb = C.create_string_buffer(1024); ng = self.lib.bs_gpu_devices(gb, 1024)
        self.cfg["gpu_devices"] = gb.value.decode("utf-8", "replace"); self.cfg["n_gpu_devices"] = ng
        need = (n_gpu_layers != 0 and not vocab_only) if require_gpu is None else bool(require_gpu)
        if need and ng == 0:
            self.lib.bs_free(self.h); self.h = None
            raise RuntimeError("LlamaBrain: arka uçta GPU aygıtı yok (CUDA_VISIBLE_DEVICES ya da CUDA çalışma zamanı); model CPU'da "
                               "koşardı. CPU isteniyorsa n_gpu_layers=0 ya da require_gpu=False verin.")
        self.vocab_only = vocab_only
        self.n_vocab = self.lib.bs_n_vocab(self.h)
        self.K = K; self.mode = sampler_mode; self.seed = seed
        self.max_reply, self.margin, self.keep = max_reply, ctx_margin, keep_tokens
        self.emergency_on = emergency; self.events = []
        self.canon = _canon_cfg(canon); self.cfg["canon"] = self.canon      # S1-D: None = varsayılan (S1) yol, değişmedi
        self.canon_stats = {"blocks": 0, "noncanon": 0, "deferred": 0}
        self.END = self.tokenize(IM_END)[0]
        self._buf = C.create_string_buffer(256)
        if vocab_only: return
        self.n_ctx = self.lib.bs_n_ctx(self.h); self.n_ctx_seq = self.lib.bs_n_ctx_seq(self.h)
        self.n_batch = self.lib.bs_n_batch(self.h); self.n_ubatch = self.lib.bs_n_ubatch(self.h)
        self.cur_seq = None                     # bağlamdaki son logit hangi diziye ait
        self.saved = {}                         # başka diziye decode'dan önce saklanan bekleyen logit satırı
        self._init_state()
        self._tok = C.c_int32(); self._pe = C.c_float(); self._tns = (C.c_int64 * 2)()

    # ---------------------------------------------------------------- yardımcılar
    def log(self):
        n = self.lib.bs_log_get(C.create_string_buffer(1), 1) + 1
        b = C.create_string_buffer(n); self.lib.bs_log_get(b, n); return b.value.decode("utf-8", "replace")

    def close(self):
        if getattr(self, "h", None): self.lib.bs_free(self.h); self.h = None

    def __del__(self):
        try: self.close()
        except Exception: pass

    def tokenize(self, text, special=True):
        b = text.encode("utf-8"); n = len(b) + 16
        out = np.zeros(n, np.int32)
        k = self.lib.bs_tokenize(self.h, b, len(b), _p(out, C.c_int32), n, 0, int(special))
        if k < 0:
            out = np.zeros(-k, np.int32); k = self.lib.bs_tokenize(self.h, b, len(b), _p(out, C.c_int32), -k, 0, int(special))
        return out[:k].tolist()

    def piece(self, tok, special=False):
        k = self.lib.bs_piece(self.h, tok, self._buf, 256, int(special))
        if k < 0:
            b = C.create_string_buffer(-k); k = self.lib.bs_piece(self.h, tok, b, -k, int(special)); return b.raw[:k]
        return self._buf.raw[:k]

    def is_eog(self, tok): return bool(self.lib.bs_is_eog(self.h, tok))
    def pos_max(self, seq): return self.lib.bs_seq_pos_max(self.h, seq)
    def pos_min(self, seq): return self.lib.bs_seq_pos_min(self.h, seq)
    def n_used(self, seq=0):
        return self.pos_max(seq) + 1 + (len(self.pend.get(seq, [])) if self.canon else 0)
    def state_seq_size(self, seq): return int(self.lib.bs_state_seq_size(self.h, seq))

    # ---------------------------------------------------------------- motor ilkelleri
    def _protect_pending(self, seq):
        """Bağlamın logit tamponu tek: başka bir diziye decode'dan önce, üretimi süren ya da açık çataldaki seq1'in bekleyen son logitini
        sakla. (S1 gözden geçirme: koruma yalnız gen() içindeydi; seq1 cevabı üretilirken gen çağrıları ARASINDA seq0'a yapılan append
        seq1'in logitini siliyor, sonraki gen(1, new=False) hata veriyordu.)"""
        c = self.cur_seq
        if c is not None and c != seq and c not in self.saved and (c in self.gen_live or (c == 1 and self.open1)):
            row = np.empty(self.n_vocab, np.float32)
            self.lib.bs_row_stats(self.h, -1, -1, 0, None, None, None, None, _p(row, C.c_float)); self.saved[c] = row

    def _decode(self, seq, toks, out_idx, rows=False):
        if self.canon: return self._decode_canon(seq, toks, out_idx, rows)
        n = len(toks); no = len(out_idx); K = self.K
        self._protect_pending(seq)
        ta = np.asarray(toks, np.int32); oi = np.asarray(out_idx, np.int32)
        o = Out(); o.seq = seq; o.n_tok = n; o.emergency = False; o.part_idx = []; o.n_parts = 0
        o.p_end = np.zeros(no, np.float32); o.lse = np.zeros(no, np.float32)
        o.top_ids = np.zeros((no, K), np.int32); o.top_l = np.zeros((no, K), np.float32)
        o.rows = np.zeros((no, self.n_vocab), np.float32) if rows and no else None
        tns = (C.c_int64 * 2)(); nd = C.c_int()
        t = time.perf_counter()
        rc = self.lib.bs_decode(self.h, _p(ta, C.c_int32), n, seq, -1, _p(oi, C.c_int32), no, self.END, K, _p(o.lse, C.c_float),
                                _p(o.p_end, C.c_float), _p(o.top_ids, C.c_int32), _p(o.top_l, C.c_float),
                                _p(o.rows, C.c_float) if o.rows is not None else None, tns, C.byref(nd))
        o.ms = 1000 * (time.perf_counter() - t); o.ms_dec = tns[1] / 1e6; o.rc = rc; o.n_done = nd.value
        if o.n_done: self.seq_toks[seq] += [int(x) for x in toks[: o.n_done]]
        if rc != 0:
            self.cur_seq = None
            raise DecodeError(f"llama_decode rc={rc} (seq {seq}, n {n}, işlenen {o.n_done})")
        # her decode bağlamın logit tamponunu değiştirir: son logit yalnız son token çıkış verdiyse bu diziye ait
        if no and out_idx[-1] == n - 1:
            self.cur_seq = seq; self.saved.pop(seq, None)
        else:
            self.cur_seq = None
        self._note_stats(seq, o, out_idx, n)
        return o

    def _fork_raw(self, src, dst):
        t = time.perf_counter(); self.lib.bs_seq_cp(self.h, src, dst); return 1000 * (time.perf_counter() - t)

    def _rm(self, seq): return bool(self.lib.bs_seq_rm(self.h, seq, -1, -1))

    def _after_rm(self, seq):
        self.saved.pop(seq, None)
        if self.cur_seq == seq: self.cur_seq = None

    def _sampler_reset(self, seed): self.lib.bs_sampler_reset(self.h, seed)

    MOD_DILBILGISI = 3

    @property
    def dilbilgisi_var(self): return hasattr(self.lib, "bs_grammar_set")

    def dilbilgisi(self, gbnf, temp=0.2, top_p=0.9, presence=0.0, seed=None):
        """S9: dilbilgisi kur (None: kaldır). Sonra gen(..., mode=MOD_DILBILGISI). Durum her kurulumda sıfırdan. presence: son 64 belirteçte
        görülene ceza (llama-server'ın presence_penalty'si, repeat_last_n 64). seed verilirse örnekleyici o tohumla sıfırlanır (önce)."""
        if not self.dilbilgisi_var: raise RuntimeError("bu ara katman derlemesinde dilbilgisi yok (bs_grammar_set); `ulag kur` ile yeniden derleyin")
        if seed is not None: self._sampler_reset(seed)
        rc = self.lib.bs_grammar_set(self.h, gbnf.encode() if gbnf else None, temp, top_p, presence)
        if rc != 0: raise ValueError("dilbilgisi ayrıştırılamadı:\n" + self.log()[-2000:])

    def _has_pending(self, seq): return self.cur_seq == seq or seq in self.saved

    def _step_lazy(self, seq, mode):
        """G3 kararı: _step'in örnekleme yarısı (bs_gen_sample); EOG değilse token self.lazy'ye, decode finish_lazy'de (bs_decode_one).
        Örnekleyici durumu _step'le aynı ilerler. ms_d = 0 (decode ertelendi)."""
        if self.canon and self.pend.get(seq): raise RuntimeError("kanonik kipte ertelenmiş üretim yok")
        row = self.saved.pop(seq, None)
        if row is None and self.cur_seq != seq: raise RuntimeError("gen: logit kayboldu")
        rc = self.lib.bs_gen_sample(self.h, mode, _p(row, C.c_float) if row is not None else None, C.byref(self._tok), self._tns)
        if rc < 0: raise DecodeError(f"bs_gen_sample rc={rc}")
        tok = self._tok.value; ms_s = self._tns[0] / 1e6
        if rc == 1: return tok, True, ms_s, 0.0
        self.lazy[seq] = tok
        if self.cur_seq == seq: self.cur_seq = None           # bu dizinin logiti tüketildi; finish_lazy decode edince cur_seq = seq
        return tok, False, ms_s, 0.0

    def finish_lazy(self):
        """Ertelenmiş token(lar)ın decode'u (bs_decode_one; bs_gen_step'in decode yarısının aynısı). Döner: toplam ms."""
        tot = 0.0
        for seq, tok in list(self.lazy.items()):
            self._protect_pending(seq)                      # _decode ile aynı koruma (başka dizinin bekleyen logiti)
            rc = self.lib.bs_decode_one(self.h, seq, tok, self._tns)
            if rc < 0: raise DecodeError(f"bs_decode_one rc={rc}")
            ms = self._tns[0] / 1e6; self.lazy_ms.append(ms); tot += ms; self.cur_seq = seq
            del self.lazy[seq]
        return tot

    def _step(self, seq, mode, want_p_end):
        if self.canon and self.pend.get(seq): raise RuntimeError(f"kanonik: gen({seq}) bekleyen token varken (önce çıkışlı decode)")
        row = self.saved.pop(seq, None)
        if row is None and self.cur_seq != seq: raise RuntimeError("gen: logit kayboldu")
        rc = self.lib.bs_gen_step(self.h, seq, mode, self.END, _p(row, C.c_float) if row is not None else None,
                                  C.byref(self._tok), C.byref(self._pe) if want_p_end else None, self._tns)
        if rc < 0: raise DecodeError(f"bs_gen_step rc={rc}")
        tok = self._tok.value; ms_s = self._tns[0] / 1e6; ms_d = self._tns[1] / 1e6
        if rc == 1: return tok, True, ms_s, ms_d
        self.cur_seq = seq
        return tok, False, ms_s, ms_d

    def sample(self, mode=None, seed=None, new=True):
        """Son logitten tek token örnekle (decode etmeden)."""
        if new: self.lib.bs_sampler_reset(self.h, self.seed if seed is None else seed)
        return int(self.lib.bs_sample(self.h, -1, self.mode if mode is None else mode, None))

    def reset_engine(self):
        self.lib.bs_mem_clear(self.h); self.cur_seq = None; self.saved = {}

    # ---------------------------------------------------------------- S1-D kanonik biçim (yalnız canon verilince; varsayılan yol yukarıda)
    def _canon_split(self, m):
        """m token'ı [lo, hi] aralığındaki bloklara böl (olabildiğince eşit); olmuyorsa None."""
        lo, hi = self.canon["lo"], self.canon["hi"]
        if m <= 0: return []
        nb = -(-m // hi)
        while nb * lo <= m:
            if m <= nb * hi:
                q, r = divmod(m, nb); return [q + 1] * r + [q] * (nb - r)
            nb += 1
        return None

    def _canon_flush_len(self, m):
        """Çıkışsız yazımda decode edilecek önek boyu: en az `keep` token bekletilir, önek bloklara bölünebilmeli."""
        y = m - self.canon["keep"]
        while y >= self.canon["lo"]:
            if self._canon_split(y) is not None: return y
            y -= 1
        return 0

    def _decode_canon(self, seq, toks, out_idx, rows=False):
        """S1-D kanonik decode. Her llama_decode bloğu [lo, hi] boy sınıfında, her blokta en çok max_out çıkış; çıkışsız yazımda en az
        `keep` token bekletilir (sonraki çıkışlı okuma için son blok sınıfın içinde kalsın); seq1 açıkken seq0'a yazım ertelenir (KV deliği
        olmasın). out_idx toks'a göredir; -1.. negatifler bekleyen token'lar (boş kuyrukta P_son_np). Dönüş: Out (istenen çıkışlar)."""
        c = self.canon; K = self.K; toks = [int(t) for t in toks]
        pend = self.pend[seq]; off = len(pend); allt = pend + toks
        want = [off + int(i) for i in out_idx]; no = len(want)
        if any(w < 0 for w in want) or any(b <= a_ for a_, b in zip(want, want[1:])): raise ValueError(f"kanonik: çıkış konumları {out_idx}")
        o = Out(); o.seq = seq; o.n_tok = len(toks); o.emergency = False; o.part_idx = []; o.n_parts = 0
        o.p_end = np.zeros(no, np.float32); o.lse = np.zeros(no, np.float32)
        o.top_ids = np.zeros((no, K), np.int32); o.top_l = np.zeros((no, K), np.float32)
        o.rows = np.zeros((no, self.n_vocab), np.float32) if rows and no else None
        o.ms = 0.0; o.ms_dec = 0.0; o.rc = 0; o.n_done = len(toks)
        self.seq_toks[seq] += toks
        if seq == 0 and self.open1 and not no:
            self.pend[0] = allt; self.canon_stats["deferred"] += 1; return o
        if no:
            e = len(allt); parts = self._canon_split(e)
            if parts is None or (seq == 0 and self.open1):
                self.canon_stats["noncanon"] += 1; parts = [min(self.n_batch, e - i) for i in range(0, e, self.n_batch)]
        else:
            e = self._canon_flush_len(len(allt)); parts = self._canon_split(e) if e else []
        if not parts:
            self.pend[seq] = allt; return o
        self._protect_pending(seq)
        tns = (C.c_int64 * 2)(); nd = C.c_int(); s0 = 0; t = time.perf_counter()
        last_out_at_end = False
        for bs in parts:
            bw = [(j, w - s0) for j, w in enumerate(want) if s0 <= w < s0 + bs]
            if len(bw) > c["max_out"]: self.canon_stats["noncanon"] += 1
            ta = np.asarray(allt[s0:s0 + bs], np.int32); oi = np.asarray([x for _, x in bw], np.int32); nb = len(bw)
            pe = np.zeros(nb, np.float32); ls = np.zeros(nb, np.float32); ti = np.zeros((nb, K), np.int32); tl = np.zeros((nb, K), np.float32)
            rr = np.zeros((nb, self.n_vocab), np.float32) if (o.rows is not None and nb) else None
            rc = self.lib.bs_decode(self.h, _p(ta, C.c_int32), bs, seq, -1, _p(oi, C.c_int32), nb, self.END, K, _p(ls, C.c_float), _p(pe, C.c_float),
                                    _p(ti, C.c_int32), _p(tl, C.c_float), _p(rr, C.c_float) if rr is not None else None, tns, C.byref(nd))
            o.ms_dec += tns[1] / 1e6; self.canon_stats["blocks"] += 1
            if rc != 0:
                self.cur_seq = None; self.pend[seq] = []
                raise DecodeError(f"kanonik llama_decode rc={rc} (seq {seq}, blok {bs}, işlenen {nd.value})")
            for k, (j, _) in enumerate(bw):
                o.p_end[j] = pe[k]; o.lse[j] = ls[k]; o.top_ids[j] = ti[k]; o.top_l[j] = tl[k]
                if rr is not None: o.rows[j] = rr[k]
            last_out_at_end = bool(bw) and bw[-1][1] == bs - 1
            s0 += bs
        o.ms = 1000 * (time.perf_counter() - t)
        self.pend[seq] = allt[s0:]
        if last_out_at_end and not self.pend[seq]:
            self.cur_seq = seq; self.saved.pop(seq, None)
        else:
            self.cur_seq = None
        if out_idx and int(out_idx[-1]) == len(toks) - 1 and not self.pend[seq]:
            self.last_stats[seq] = {"p_end": float(o.p_end[-1]), "top_id": int(o.top_ids[-1, 0]), "lse": float(o.lse[-1]),
                                    "pos": len(self.seq_toks[seq]) - 1}
        return o


CANON_PRESETS = {
    # E1 (GPU, b11972): blok boyu sınıfları {2–4}, {5–8}, {9–16}, {17–32}, {33–63} içinde bölme değişmez; çıkış sayısı ≤4 tek sınıf.
    "k916": {"lo": 9, "hi": 16, "keep": 9, "max_out": 4},
    "k58": {"lo": 5, "hi": 8, "keep": 5, "max_out": 4},
    "k24": {"lo": 2, "hi": 4, "keep": 2, "max_out": 4},
}


def _canon_cfg(canon):
    """None/'off' → None (varsayılan S1 yolu). Ön ayar adı ya da {"lo","hi","keep","max_out"} sözlüğü."""
    if canon in (None, "", "off", False): return None
    if isinstance(canon, str): return dict(CANON_PRESETS[canon], name=canon)
    d = dict(canon); d.setdefault("name", f"k{d['lo']}{d['hi']}"); return d
