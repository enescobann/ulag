"""P1 Silero VAD: onnxruntime + numpy, torch yok (MIMARI §2.1, §3.5).
Hesap resmî silero_vad 6.2.3 OnnxWrapper.__call__ ile aynı: 16 kHz, 512 örneklik pencere (32 ms); girdi = [önceki pencerenin son
64 örneği (bağlam; ilk pencerede sıfır) | pencere], LSTM durumu (2, 1, 128) pencereden pencereye taşınır; intra_op = inter_op = 1.
Model dosyası: load_silero_vad(onnx=True)'nun yüklediği silero_vad/data/silero_vad.onnx (opset 16). Paket içe AKTARILMAZ
(silero_vad/__init__ torch'u yükler); yol importlib.util.find_spec ile bulunur ya da ULAG_VAD_ONNX ile verilir.
Not: 62_turn_eval.py'nin çevrimdışı uçları JIT modelinden (load_silero_vad(), onnx=False); farkı scripts/s0a_vad_latency.py ölçer.

StreamVAD: herhangi boyutta blok alır; kararlar 32 ms pencere ızgarasında (pencere k = örnek [512k, 512k + 512)) verilir, bu yüzden
olaylar blok bölünmesinden bağımsızdır (160 / 320 / 512 / rastgele blokla birebir aynı; s0a_vad_latency.py sınar).
  start : konuşma dışındayken p ≥ th_on, n_on ardışık pencere (0,5 × 3 = 96 ms). a_est = koşunun ilk penceresinin başı.
  end   : konuşmadayken p < th_off, n_off ardışık pencere (0,35 × 3). a_est = sondaki konuşma dışı koşunun ilk penceresinin başı + pad.
          hyst=True: resmî get_speech_timestamps gibi; koşuyu yalnız p ≥ th_on bozar, th_off ≤ p < th_on koşuyu sürdürür ama bitişi
          yalnız p < th_off olan pencere ilan eder. hyst=True, n_on=1, n_off=5 resmî çevrimdışı bölütlemenin akan karşılığıdır
          (min_silence 100 ms → 5. pencere; min_speech 250 ms süzgeci sonradan uygulanır).
  a_det : olayı doğuran pencerenin bittiği örnek indeksi (= o ana dek işlenen örnek sayısı). Canlıda olay bu örneği taşıyan blok
          gelince çıkar; blok hizası (160'lık blokta 0–8 ms) giriş yolu terimine (§5.2 #2) aittir, burada yoktur.
  voiced_ms : bölüt başından bu yana p ≥ th_on olan pencere sayısı × 32 (start'ta n_on × 32).
Olay gövdesi §2.3 `vad` olayının body'si + a_det: {ev, a_est, a_det, p, voiced_ms}. Zarftaki `a` = a_det.
"""
import os, numpy as np, onnxruntime as ort

SR = 16000; WIN = 512; CTX = 64; WIN_MS = 32

def default_onnx():
    p = os.environ.get("ULAG_VAD_ONNX")
    if p: return p
    from . import paket as _P                                              # S10f: etkin paketin VAD'ı (varsa); silero_vad paketi gerekmez
    pk = _P.aktif()
    if pk and "vad" in pk.m["parcalar"]: return pk.yol("vad")
    import importlib.util
    spec = importlib.util.find_spec("silero_vad")                         # üst düzey paket için çalıştırmaz: torch yüklenmez
    if spec is None or not spec.submodule_search_locations:
        raise FileNotFoundError("silero_vad paketi yok; ULAG_VAD_ONNX ile silero_vad.onnx yolunu verin")
    return os.path.join(list(spec.submodule_search_locations)[0], "data", "silero_vad.onnx")

class SileroOrt:
    """Tek akış Silero: step(512 örnek float32) → p. Bağlam ve durum içeride."""
    def __init__(self, path=None, threads=1):
        so = ort.SessionOptions(); so.intra_op_num_threads = threads; so.inter_op_num_threads = 1
        self.path = path or default_onnx()
        self.sess = ort.InferenceSession(self.path, sess_options=so, providers=["CPUExecutionProvider"])
        self.sr = np.array(SR, dtype=np.int64); self.reset()
    def reset(self):
        self.state = np.zeros((2, 1, 128), np.float32); self.x = np.zeros((1, CTX + WIN), np.float32)
    def step(self, w):
        x = self.x; x[0, CTX:] = w                                            # x[0, :CTX] = önceki pencerenin son 64 örneği
        out, self.state = self.sess.run(None, {"input": x, "state": self.state, "sr": self.sr})
        x[0, :CTX] = x[0, -CTX:]                                              # sonraki pencerenin bağlamı (çakışmayan dilimler)
        return float(out[0, 0])

class StreamVAD:
    def __init__(self, model=None, th_on=0.5, th_off=0.35, n_on=3, n_off=3, pad_ms=0, hyst=False, keep_p=False):
        self.m = model if model is not None else SileroOrt()
        self.th_on, self.th_off, self.n_on, self.n_off, self.hyst, self.keep = th_on, th_off, n_on, n_off, hyst, keep_p
        self.pad = int(round(pad_ms * SR / 1000)); self.reset()
    def reset(self):
        self.m.reset(); self.buf = np.zeros(0, np.float32); self.k = 0; self.p = 0.0; self.ps = []
        self.speaking = False; self.run = 0; self.run0 = None; self.voiced = 0
    @property
    def a(self): return self.k * WIN                                          # işlenen örnek sayısı
    def feed(self, x):
        """Blok besle (float32 [-1, 1] ya da int16); bu blokta doğan olayların listesi."""
        x = np.asarray(x)
        x = x.astype(np.float32) / 32768 if x.dtype == np.int16 else x.astype(np.float32, copy=False)
        b = np.concatenate([self.buf, x]) if len(self.buf) else x
        n = len(b) // WIN; ev = []
        for j in range(n):
            e = self._window(b[j * WIN:(j + 1) * WIN])
            if e is not None: ev.append(e)
        self.buf = b[n * WIN:].copy(); return ev
    def _window(self, w):
        p = self.m.step(w); k = self.k; self.k += 1; self.p = p
        if self.keep: self.ps.append(p)
        if not self.speaking:
            self.run = self.run + 1 if p >= self.th_on else 0
            if self.run < self.n_on: return None
            self.speaking = True; self.voiced = self.run; s0 = (k - self.run + 1) * WIN; self.run = 0; self.run0 = None
            return {"ev": "start", "a_est": s0, "a_det": (k + 1) * WIN, "p": p, "voiced_ms": self.voiced * WIN_MS}
        if p >= self.th_on: self.voiced += 1
        if p < self.th_off:
            if self.run0 is None: self.run0 = k
            if k - self.run0 + 1 >= self.n_off:
                e0 = self.run0 * WIN; self.speaking = False; self.run0 = None; self.run = 0
                return {"ev": "end", "a_est": e0 + self.pad, "a_det": (k + 1) * WIN, "p": p, "voiced_ms": self.voiced * WIN_MS}
        elif p >= self.th_on or not self.hyst: self.run0 = None              # katı kural: p ≥ th_off koşuyu bozar
        return None
