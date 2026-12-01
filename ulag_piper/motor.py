"""ulag_piper/motor.py — Piper sentez motoru (GPL-3.0; piper-tts ile aynı süreçte çalışır).

28 Kas 2026 (S10 kod ayrımı): PiperTTS ve _RunOptsSession ulag/tts.py'den buraya taşındı; kod aynı (yalnız tts modülünün yardımcıları
TT. önekiyle çağrılıyor). Böylece Apache-2.0 lisanslı `ulag` paketinde piper-tts'yi içe aktaran kod kalmadı. Parçalayıcı, normalleştirici
ve sabitler (ulag.tts) Apache tarafında; bu modül onları kullanır. Sunucunun süreç içi deney kipi (--tts ic) de bu sınıfı kullanır.
"""
import json, os, time
import numpy as np
from ulag import tts as TT
from ulag.tts import (MODEL, THREADS, GAIN, SR_OUT, TRAIL_MS, HEAD_MS_FIRST, HEAD_MS_NEXT, ARENA_SHRINK, SR_PIPER, SIL_DB)


class _RunOptsSession:
    """InferenceSession sarmalayıcısı: run() verilmezse kendi RunOptions'unu kullanır (PiperVoice.phoneme_ids_to_audio run_options
    geçirmiyor). Diğer öznitelikler asıl oturuma gider."""

    def __init__(self, sess, ro): self._s = sess; self._ro = ro

    def run(self, output_names, input_feed, run_options=None): return self._s.run(output_names, input_feed, run_options or self._ro)

    def __getattr__(self, n): return getattr(self._s, n)


class PiperTTS:
    """Oturumu çağıran iş parçacığında kurar. synth(metin) → dict(pcm int16 48 kHz, sr, words, ms_*)."""

    def __init__(self, model=MODEL, threads=THREADS, spinning=False, gain=GAIN, out_sr=SR_OUT, trail_ms=TRAIL_MS, lead_ms=None,
                 quality="HQ", norm=True, arena_shrink=ARENA_SHRINK, head_ms_first=HEAD_MS_FIRST, head_ms_next=HEAD_MS_NEXT):
        import onnxruntime as ort
        from piper.voice import PiperVoice
        from piper.config import PiperConfig
        so = ort.SessionOptions(); so.intra_op_num_threads = threads; so.inter_op_num_threads = 1
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        sp = "1" if spinning else "0"
        so.add_session_config_entry("session.intra_op.allow_spinning", sp); so.add_session_config_entry("session.inter_op.allow_spinning", sp)
        self.sess = ort.InferenceSession(model, sess_options=so, providers=["CPUExecutionProvider"])
        self.cfg = json.load(open(model + ".json", encoding="utf-8")); assert self.cfg["audio"]["sample_rate"] == SR_PIPER
        self.arena_shrink = bool(arena_shrink)
        if self.arena_shrink:                                               # S2 varsayılanı (modül belgesi)
            ro = ort.RunOptions(); ro.add_run_config_entry("memory.enable_memory_arena_shrinkage", "cpu:0")
            run_sess = _RunOptsSession(self.sess, ro)
        else: run_sess = self.sess
        self.voice = PiperVoice(config=PiperConfig.from_dict(self.cfg), session=run_sess)
        self.gain, self.out_sr, self.trail_ms, self.lead_ms, self.quality, self.norm = gain, out_sr, trail_ms, lead_ms, quality, norm
        self.head_ms_first, self.head_ms_next = head_ms_first, head_ms_next
        self.opts = {"threads": threads, "spinning": spinning, "gain": gain, "out_sr": out_sr, "trail_ms": trail_ms, "lead_ms": lead_ms,
                     "head_ms_first": head_ms_first, "head_ms_next": head_ms_next, "norm_kip": TT._norm_kip(),
                     "soxr_quality": quality, "normalize_audio": False, "model": os.path.basename(model), "arena_shrink": self.arena_shrink}
        import soxr; self._soxr = soxr

    def warmup(self):
        for t in ("Merhaba.", "Size nasıl yardımcı olabilirim?", "Bugün hava çok güzel, dışarı çıkalım mı acaba?",
                  "Bu cümle biraz daha uzun ve on altı kelimeye yakın bir uzunlukta, ısınma için yazıldı."):
            self.synth(t)

    def _trim(self, y, last, first):
        if not len(y): return y, 0, 0
        thr = np.abs(y).max() * 10 ** (SIL_DB / 20); nz = np.flatnonzero(np.abs(y) > thr)
        if not len(nz): return y, 0, 0
        a, b = 0, len(y)
        if not last and self.trail_ms is not None: b = min(len(y), nz[-1] + 1 + int(self.trail_ms * SR_PIPER / 1000))
        if first and self.lead_ms is not None: a = max(0, nz[0] - int(self.lead_ms * SR_PIPER / 1000))
        return y[a:b], a, len(y) - b

    def synth(self, text, last=True, first=False):
        t0 = time.perf_counter()
        spoken, spans = TT.normalize(text) if self.norm else (text, [])
        t1 = time.perf_counter()
        sents = self.voice.phonemize(spoken); t2 = time.perf_counter()
        aud, wph = [], []
        for ph in sents:
            if not ph: continue
            ids = self.voice.phonemes_to_ids(ph)
            a = self.voice.phoneme_ids_to_audio(ids)
            aud.append(np.clip(np.asarray(a, np.float32).reshape(-1) * self.gain, -1, 1))
            wph.append(TT._word_phone_counts(ph))
        t3 = time.perf_counter()
        y = np.concatenate(aud) if aud else np.zeros(0, np.float32)
        y, cut_lead, cut_trail = self._trim(y, last, first)
        z = self._soxr.resample(y, SR_PIPER, self.out_sr, quality=self.quality) if (self.out_sr != SR_PIPER and len(y)) else y
        pcm = np.clip(np.round(z * 32767), -32767, 32767).astype(np.int16)
        hk = TT.head_cut(pcm, self.out_sr, self.head_ms_first if first else self.head_ms_next)   # §3.4 baş kırpma (varsayılan kapalı)
        if hk: pcm = pcm[hk:]
        t4 = time.perf_counter()
        words = self._words(spoken, aud, wph, cut_lead, len(pcm) + hk)
        if hk: words = [(w, max(0.0, round(s0 - hk, 1)), max(0.0, round(s1 - hk, 1))) for w, s0, s1 in words]
        return {"pcm": pcm, "sr": self.out_sr, "text": text, "spoken": spoken, "norm_spans": spans, "words": words,
                "n_out": int(len(pcm)), "audio_ms": round(1000 * len(pcm) / self.out_sr, 1),
                "trim_ms": {"lead": float(round(1000 * cut_lead / SR_PIPER, 1)), "trail": float(round(1000 * cut_trail / SR_PIPER, 1)),
                            "head": float(round(1000 * hk / self.out_sr, 3))},
                "ms": {"norm": 1000 * (t1 - t0), "phon": 1000 * (t2 - t1), "ort": 1000 * (t3 - t2), "resample": 1000 * (t4 - t3),
                       "total": 1000 * (t4 - t0)}}

    def _words(self, spoken, aud, wph, cut_lead, n_out):
        """Fonem sayısıyla orantılı kelime zamanı TAHMİNİ (48 kHz örnek). Hizalama çıkışı yok (onnx paketi kurulu değil).
        espeak'in kelime sayısı yazılı kelime sayısından farklıysa (ör. kısaltma) karakter sayısıyla orantılıya düşer."""
        ws = spoken.split(); r = self.out_sr / SR_PIPER; out = []; off = 0.0; k = 0
        if sum(len(c) for c in wph) != len(ws):                              # cümle bölmesi espeak'inki; yalnız toplam sayı sınanır
            tot = max(1, sum(len(w) for w in ws)); L = sum(len(a) for a in aud); pos = 0.0
            for w in ws:
                d = L * len(w) / tot
                out.append((w, round(max(0.0, (pos - cut_lead) * r), 1), round(min(n_out, (pos + d - cut_lead) * r), 1))); pos += d
            return [(w, s0, max(s0, s1)) for w, s0, s1 in out]
        for a, cnt in zip(aud, wph):
            tot = max(1, sum(cnt)); pos = off
            for c in cnt:
                if k >= len(ws): break
                d = len(a) * c / tot
                out.append((ws[k], round(max(0.0, (pos - cut_lead) * r), 1), round(min(n_out, (pos + d - cut_lead) * r), 1))); pos += d; k += 1
            off += len(a)
        return [(w, s0, max(s0, s1)) for w, s0, s1 in out]
