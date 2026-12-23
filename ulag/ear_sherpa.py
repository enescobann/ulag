"""ulag/ear_sherpa.py — işlemcide akan Türkçe kulak (sherpa-onnx transducer: seda-v0.2 c32 / mihuai turkish-stt-66m-v2), ulag_duzenek.ear.Ear ile AYNI
sunucu API'si (kulak taraması canlı denemesi, 22 Kas 2026; kullanıcı: "seda ve mihuai canlıda test edilsin").

Ear'dan farklar (bilinçli):
  - Flush klonla değil, akışa SENTETİK SESSİZLİK eklenerek yapılır (sherpa-onnx akışı kopyalanamıyor). Akış eklenen sessizlikle sürer;
    gerçek ses saati (a) ayrıca tutulur, eklemeler a'ya sayılmaz (token zamanları eklemeler çıkarılarak a'ya çevrilir). Bedeli: karar anı
    sözün içine düşerse (VAD yanlış sonu) kelime eklenen sessizlikle bölünür; Nemotron'un klonunda bu yok.
  - Prob yok (probe None; Nemotron L18 probu yalnız kayda yazıyordu). Yol verme kancası takılmaz (kulak GPU'da değil).
  - asr_chunk her ≥ EMIT_MS (320 ms, Nemotron parça aralığı) gerçek seste bir (sherpa kendi parça sınırında çözer; seda 0,64 s, mihuai 0,32 s).
  - Kelime tamamlanma kuralı Ear ile aynı: sonraki kelime başlayınca (token ' ' ile başlar). Işın aramasında (mihuai) eski token'lar
    değişirse tamamlanmış kelime geri alınmaz; sayılır (diag.n_revise).
  - seda ham çıktısı noktasız küçük harf: flush kuyruğuna seda biçimleyicisinin yalnız NOKTALAMASI eklenir (bağlam: son cümle sonu
    flush'ından bu yana kelimeler; büyük harf / kesme yok;
    sıra yöneticisi G5 / G9'da kelimeyi küçük harf ve sondaki noktalama atılmış biçimde kıyaslıyor, kesme eklemek uyuşmazlık doğururdu).
  - Boşta ≥ reset_idle_ms sessizlikte bekleyen kelime tamamlanır (Ear'ın sıfırlama öğesiyle aynı biçimde); akış sıfırlanmaz.
Geliştirme makinesinde modeller güvenilmez veri dizininde, sherpa_onnx ayrı ortamda (ulag_duzenek/_gelistirme.py); kurulumda paketten ve pip'ten.
"""
import bisect, os, sys, time
import numpy as np

SR = 16000
FRAME = 1280                       # Ear ile aynı ızgara (tokens_new f'si): 80 ms
EMIT_MS = 320                      # Nemotron la3 parça aralığıyla aynı (sunucu sessizlikte her asr_chunk'ta sınır flush'ı dener)
from . import ayar as _ayar_g
KULAK_DIR = _ayar_g.gelistirme("KULAK_DIR")                          # paketsiz geliştirme varsayılanı (ulag_duzenek/_gelistirme.py)
SHERPA_SITE = _ayar_g.GELISTIRME.get("sherpa_site")                 # yalnız geliştirme makinesi (ulag/ayar.py sherpa_site)
CFG = {   # tarama düzeni (report/mimari/s5/kulak_taramasi.md): seda c32 açgözlü + biçimleyici; mihuai ışın 4 (noktası ışında geliyor)
    "seda": dict(dir="seda", sub="c32", dec="decoder.onnx", beam=4, pad=0.9, formatter="formatter"),
    "mihuai": dict(dir="mihuai", sub="", dec="decoder.int8.onnx", beam=4, pad=0.6, formatter=None),
}
PUNCT = ".?!,:;"
RING_S = 3                         # restart ön payı için tutulan son gerçek ses (s)


def _trail_punct(w):
    k = len(w)
    while k > 0 and not w[k - 1].isalnum(): k -= 1
    return w[k:]


class _Fmt:
    """seda biçimleyicisinden yalnız kelime sonu noktalama etiketi (scripts/kulak_tarama.py Formatter'ının noktalama kısmı)."""
    P = ("", ",", ".", "?", "!", ":", ";")

    def __init__(self, d, threads=1):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.tok = Tokenizer.from_file(os.path.join(d, "tokenizer.json")); self.tok.enable_truncation(128); self.tok.no_padding()
        o = ort.SessionOptions(); o.intra_op_num_threads = threads; o.inter_op_num_threads = 1
        self.s = ort.InferenceSession(os.path.join(d, "formatter.int8.onnx"), o, providers=["CPUExecutionProvider"])

    def punct(self, words):
        if not words: return []
        win = words[-48:]; enc = self.tok.encode(win, is_pretokenized=True)
        p, _, _ = self.s.run(None, {"input_ids": np.array([enc.ids], np.int64), "attention_mask": np.array([enc.attention_mask], np.int64)})
        first = {}
        for j, wi in enumerate(enc.word_ids):
            if wi is not None and wi not in first: first[wi] = j
        lab = [self.P[int(p[0, first[i]].argmax())] if i in first else "" for i in range(len(win))]
        return [""] * (len(words) - len(win)) + lab


class SherpaEar:
    gpu = False

    def __init__(self, kind="seda", threads=1, reset_idle_ms=2000, kulak_dir=None, beam=None, max_stream_s=None):
        if kulak_dir is None:                                         # S10a: etkin paket (ULAG_PAKET) varsa onun kulağı
            from . import paket as _P; kulak_dir = _P.yol("kulak", KULAK_DIR)
            if not kulak_dir: raise RuntimeError("kulak modeli yok: model paketi verin (ULAG_PAKET ya da `ulag kur`) ya da kulak_dir= yolu")
        try: import sherpa_onnx                                          # S10f: kurulumda normal bağımlılık
        except ImportError:
            from . import ayar as _ayar
            site = _ayar.yol("sherpa_site")                               # geliştirme ortamı: ayrı venv_kulak (indirme kuralı)
            if not site: raise
            if site not in sys.path: sys.path.append(site)
            import sherpa_onnx
        c = CFG[kind]; d = os.path.join(kulak_dir, c["dir"]); m = os.path.join(d, c["sub"]) if c["sub"] else d
        c = dict(c, beam=int(beam)) if beam else c          # S6 (23 Kas): ışın ayarı dışarıdan (seda varsayılanı 4; scripts/s6_kisa_kelime.py)
        self.kind, self.pad_s, self.beam, self.reset_idle = kind, c["pad"], c["beam"], reset_idle_ms
        self.max_stream_s = max_stream_s       # S7: akış bu yaşı geçince boştaki kelime tamamlamasında tazelenir (None: hiç)
        self.r = sherpa_onnx.OnlineRecognizer.from_transducer(
            tokens=os.path.join(d, "tokens.txt"), encoder=os.path.join(m, "encoder.int8.onnx"), decoder=os.path.join(m, c["dec"]),
            joiner=os.path.join(m, "joiner.int8.onnx"), num_threads=threads, sample_rate=SR, feature_dim=80,
            decoding_method="modified_beam_search" if c["beam"] > 1 else "greedy_search", max_active_paths=max(1, c["beam"]))
        self.tok2id = {}
        for ln in open(os.path.join(d, "tokens.txt"), encoding="utf-8"):
            p = ln.rstrip("\n").rsplit(" ", 1)
            if len(p) == 2: self.tok2id[p[0].replace("▁", " ")] = int(p[1])
        self.fmt = _Fmt(os.path.join(d, c["formatter"]), threads) if c["formatter"] else None
        self.n_err = 0; self.err = None; self.n_resets = 0; self.n_revise = 0; self.n_flush = 0
        self.session_reset()

    # ---- durum
    def session_reset(self):
        self.s = self.r.create_stream(); self.a_in = 0; self.k = 0; self.n_words = 0
        self.s_samples = 0                     # akışa verilen toplam örnek (gerçek + eklenen)
        self.ins = []                          # [(akış örnek konumu, eklenen örnek)] — eklemeler
        self.committed = []                    # tamamlanmış kelimeler (oturum boyu; indeks = sıra)
        self.s_commit = 0                      # bu akışın hipotezinden tamamlanmış sayılan kelime sayısı
        self.n_tok_seen = 0; self.last_emit = 0; self.step_acc = 0.0; self.last_w = ""
        self.utt0 = 0                          # biçimleyici bağlamının başı: son cümle sonu (.?!) flush'ından sonraki ilk kelime
        self.speaking = False; self.last_vad_end = None; self.speech_since_idle = False
        self.s_a0 = 0                          # bu akışın ilk örneğinin gerçek a'sı (restart'tan sonra ≠ 0)
        self.buf = np.zeros(0, np.float32); self.buf_a0 = 0   # S6: son RING_S saniyelik gerçek ses (restart ön payı için)
        self.n_restart = 0; self.n_stream_refresh = 0

    def _ins_sync(self):
        """self.ins'in ikili arama dizinleri (konum, uzunluk, öncekilerin toplamı); self.ins yeniden atanınca baştan, büyüyünce artımlı."""
        if getattr(self, "_ins_ref", None) is not self.ins: self._ins_ref = self.ins; self._ip = []; self._in = []; self._cb = []
        while len(self._ip) < len(self.ins):
            pos, n = self.ins[len(self._ip)]
            self._cb.append(self._cb[-1] + self._in[-1] if self._ip else 0); self._ip.append(pos); self._in.append(n)

    def _a_of(self, t_s):
        """akış zamanı (s) → gerçek ses örneği a (eklenen sessizlikler çıkarılır; eklemenin içine düşen zaman ekleme noktasına).
        S7: ikili aramayla (eskiden her çağrıda bütün eklemeler taranıyordu; 60 dk'lık akışta flush'ı ~150 ms büyütüyordu). Eklemeler
        artan konumda ve örtüşmesiz (konum = ekleme anındaki s_samples) → p'den önceki son eklemeden öncekilerin hepsi tamamen geride."""
        p = int(round(t_s * SR)); self._ins_sync()
        j = bisect.bisect_left(self._ip, p)
        if j == 0: return self.s_a0 + max(0, p)
        k = j - 1; sub = self._cb[k] + min(self._in[k], p - self._ip[k])
        return self.s_a0 + max(0, p - sub)

    def _hyp(self):
        res = self.r.get_result_all(self.s)
        toks, ts = list(res.tokens), list(res.timestamps)
        words, cur, wt = [], "", []
        for i, tk in enumerate(toks):
            if tk.startswith(" ") and cur.strip():
                words.append((cur.strip(), wt)); cur, wt = "", []
            cur += tk; wt.append(i)
        if cur.strip(): words.append((cur.strip(), wt))
        return toks, ts, words                 # words: (metin, token indeksleri); sonuncusu tamamlanmamış sayılır

    def _decode(self):
        t = time.perf_counter(); n = 0
        while self.r.is_ready(self.s): self.r.decode_stream(self.s); n += 1
        return 1000 * (time.perf_counter() - t), n

    def _commit(self, words, upto):
        out = []
        for w, _ in words[self.s_commit:upto]:
            out.append([len(self.committed), w]); self.committed.append(w)
        self.s_commit = max(self.s_commit, upto); self.n_words = len(self.committed)
        if out: self.last_w = out[-1][1]
        return out

    # ---- girişler (Ear API)
    def on_vad(self, ev, a_est):
        if ev == "start": self.speaking = True; self.speech_since_idle = True
        elif ev == "end": self.speaking = False; self.last_vad_end = int(a_est)

    def push(self, pcm, a0=None):
        out = []
        try:
            x = np.asarray(pcm)
            x = (x.astype(np.float32) / 32768.0) if x.dtype == np.int16 else x.astype(np.float32, copy=False)
            if a0 is not None:
                a0 = int(a0)
                if a0 > self.a_in: x = np.concatenate([np.zeros(a0 - self.a_in, np.float32), x])
                elif a0 < self.a_in: x = x[self.a_in - a0:]
            if len(x):
                self.s.accept_waveform(SR, x); self.a_in += len(x); self.s_samples += len(x)
                self.buf = np.concatenate([self.buf, x]); cut = len(self.buf) - RING_S * SR
                if cut > 0: self.buf = self.buf[cut:]; self.buf_a0 += cut
                ms, _ = self._decode(); self.step_acc += ms
            if self.a_in - self.last_emit >= EMIT_MS * SR // 1000:
                out.append(self._chunk())
            if (self.reset_idle is not None and not self.speaking and self.last_vad_end is not None and self.speech_since_idle
                    and self.a_in - self.last_vad_end >= self.reset_idle * SR // 1000):
                toks, ts, words = self._hyp(); wf = self._commit(words, len(words)); self.speech_since_idle = False; self.n_resets += 1
                k = self.k; self.k += 1; dg = {"reset": "idle"}
                if self.max_stream_s and self.a_in - self.s_a0 >= self.max_stream_s * SR:     # S7: uzun akışı boştayken tazele
                    r = self.restart(self.a_in); self.n_stream_refresh += 1; dg["tazele"] = {k_: r.get(k_) for k_ in ("a_from", "decode_ms", "ok")}
                out.append({"asr_chunk": {"k": k, "a_end": self.a_in, "tokens_new": [], "words_final": wf, "partial": "", "step_ms": 0.0},
                            "probe": None, "reset": {"why": "idle", "words_final": wf}, "diag": dg})
        except Exception as e:
            self._fail("push", e); out.append({"diag": {"err": self.err}})
        return out

    def _chunk(self):
        toks, ts, words = self._hyp()
        if len(toks) < self.n_tok_seen: self.n_revise += 1; self.n_tok_seen = len(toks)
        new = [[int(self.tok2id.get(toks[i], 0)), int(round(self._a_of(ts[i]) / FRAME))] for i in range(self.n_tok_seen, len(toks))]
        self.n_tok_seen = len(toks)
        wf = self._commit(words, max(0, len(words) - 1))
        k = self.k; self.k += 1; self.last_emit = self.a_in; st = self.step_acc; self.step_acc = 0.0
        body = {"k": k, "a_end": self.a_in, "tokens_new": new, "words_final": wf,
                "partial": " ".join(w for w, _ in words[self.s_commit:]), "step_ms": round(st, 3)}
        return {"asr_chunk": body, "probe": None, "diag": {"n_tok": len(toks), "n_revise": self.n_revise}}

    def _vnt(self, toks, ts, seg, word_only):
        """seg içindeki son (uygun) token'dan seg sonuna kadar geçen süre (ms). S7: sondan geriye tarama (eskiden bütün token'lar).
        Token zamanları ve _a_of artmayan değil → uygun son token seg'den önceyse daha öncekiler de önce."""
        a_s, a_e = int(seg[0]), int(seg[1])
        for i in range(len(toks) - 1, -1, -1):
            tk = toks[i]
            if not tk.strip() or (word_only and not any(ch.isalnum() for ch in tk)): continue
            a = self._a_of(ts[i])
            if a >= a_s: return 1000.0 * max(0, a_e - a) / SR
            break
        return 1000.0 * max(0, a_e - a_s) / SR

    def flush(self, kind="boundary", seg=None, half=False):
        """Karar anı: akışa pad_s sentetik sessizlik + çözüm. Kuyruk = bu akışta henüz tamamlanmamış bütün kelimeler (sonuncusu dahil).
        half bu kulakta anlamsız (sessizlik zaten gelen sesin hemen arkasına eklenir); kayda yazılır."""
        try:
            t0 = time.perf_counter()
            n = int(self.pad_s * SR); self.ins.append((self.s_samples, n))
            self.s.accept_waveform(SR, np.zeros(n, np.float32)); self.s_samples += n
            ms, nd = self._decode(); self.n_flush += 1
            toks, ts, words = self._hyp()
            tail = [w for w, _ in words[self.s_commit:]]
            t_f = time.perf_counter()
            if self.fmt is not None and tail:
                ctx = list(self.committed[self.utt0:][-40:]) + tail; lab = self.fmt.punct(ctx)[-len(tail):]
                tail = [w + p if not _trail_punct(w) else w for w, p in zip(tail, lab)]
            fmt_ms = 1000 * (time.perf_counter() - t_f)
            words_o = [[len(self.committed) + i, w] for i, w in enumerate(tail)]
            last = words_o[-1][1] if words_o else self.last_w
            if words_o and _trail_punct(last)[-1:] in (".", "?", "!"): self.utt0 = len(self.committed) + len(words_o)
            vnt = self._vnt(toks, ts, seg, False) if seg is not None else 0.0
            vnt_w = self._vnt(toks, ts, seg, True) if seg is not None else None
            body = {"k": max(0, self.k - 1), "kind": kind, "words": words_o, "punct": _trail_punct(last), "voiced_no_token_ms": round(vnt, 1),
                    "clone_ms": 0.0, "ms": round(1000 * (time.perf_counter() - t0), 3)}
            return {"ear_flush": body, "diag": {"vnt_word_ms": vnt_w, "text_tail": " ".join(tail), "ok": True, "half": bool(half),
                                                "pad_ms": round(1000 * n / SR, 1), "decode_ms": round(ms, 3), "n_decode": nd, "fmt_ms": round(fmt_ms, 3)}}
        except Exception as e:
            self._fail("flush", e)
            return {"ear_flush": None, "diag": {"ok": False, "err": self.err}}

    def reset(self, why="explicit"):
        return []

    def restart(self, a_from):
        """S6 (23 Kas gece): araya girme başında akışı yeniden kur, a_from'dan bu yana gerçek sesi (halka tampondan) yeni akışa ver.
        Neden (runs/s6/rapor/akis_tazeleme.json): sorudan ve sistemin konuşmasından sonra uzun süren akışta seda kısa kelimeyi ("dur",
        "sus") hiç yazmıyor (88 s6b'de kaçan 9 durdurmanın 9'u boş flush); aynı ses taze akışta yazılıyor. Ayrıca eski akışta bekleyen
        yankı parçaları ("iyi", "diye") araya girmenin flush'ına karışıyordu. Eski akışın tamamlanmamış kelimeleri YAYIMLANMAZ ama indeksleri
        ayrılır (committed'a eklenir): sıra yöneticisi bunları flush'tan kuyruk olarak tanıyor olabilir (ör. sorunun son kelimesi, b_lo =
        kuyruk + 1); atılsalardı araya girmenin ilk kelimesi o indeksi alıp kuyruk sanılırdı."""
        try:
            toks, ts, words = self._hyp(); drop = [w for w, _ in words[self.s_commit:]]
            self.committed.extend(drop); self.n_words = len(self.committed)
            a_from = max(int(a_from), self.buf_a0, 0); y = self.buf[a_from - self.buf_a0:] if a_from < self.a_in else np.zeros(0, np.float32)
            self.s = self.r.create_stream(); self.s_a0 = self.a_in - len(y); self.s_samples = 0; self.ins = []; self.s_commit = 0; self.n_tok_seen = 0
            ms = 0.0
            if len(y): self.s.accept_waveform(SR, y); self.s_samples = len(y); ms, _ = self._decode()
            self.n_restart += 1
            return {"a_from": int(self.s_a0), "a_in": int(self.a_in), "pre_ms": round(1000 * len(y) / SR, 1), "ayrilan": drop, "decode_ms": round(ms, 3), "ok": True}
        except Exception as e:
            self._fail("restart", e); return {"ok": False, "err": self.err}

    def _fail(self, where, e):
        self.n_err += 1; self.err = f"{where}: {type(e).__name__}: {e}"[:300]
        try:
            self.s = self.r.create_stream(); self.s_samples = 0; self.ins = []; self.s_commit = 0; self.n_tok_seen = 0; self.s_a0 = self.a_in
        except Exception:
            pass

    def warmup(self, secs=3.0, seed=0):
        rng = np.random.default_rng(seed); x = (0.05 * rng.standard_normal(int(secs * SR))).astype(np.float32)
        t = time.perf_counter(); self.push((x * 32767).astype(np.int16)); self.flush("boundary", seg=(0, len(x)))
        if self.fmt is not None: self.fmt.punct(["ısınma", "metni"])
        self.session_reset(); return 1000 * (time.perf_counter() - t)

    def state(self):
        return {"k": self.k, "a_in": self.a_in, "n_words": self.n_words, "n_resets": self.n_resets, "n_err": self.n_err, "err": self.err,
                "n_revise": self.n_revise, "n_flush": self.n_flush, "kind": self.kind, "n_restart": self.n_restart,
                "n_stream_refresh": self.n_stream_refresh}
