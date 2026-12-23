"""S0b canlı ses cihazı (MIMARI §7 S0b, 26 Kas): FileMic'in (ulag_duzenek/filemic.py) gerçek mikrofon + hoparlör karşılığı, aynı arayüzle.

  LiveMic(on_block, player, ...)   PortAudio (sounddevice) çift yönlü akış, cihazda 48 kHz / 10 ms (480 örnek), mono.
      Geri çağırma (PortAudio iş parçacığı) yalnız kopyalar: gelen 480 örneği kuyruğa koyar, giden 480 örneği çıkış FIFO'sundan alır
      (yetmezse sıfır + 'alttan taşma' sayılır). Bütün iş işçi iş parçacığında, FileMic.run ile aynı sırada:
        mikrofon 48 → 16 kHz (soxr akan) → yankı giderici (referans: o bloğun çaldığı ses) → kapı (aç/kapa, bas-konuş; kapalıyken
        sıfır) → hooks → on_block(j, a, blok) → player.render(a, 160) → 16 → 48 kHz → çıkış FIFO'su.
      Saat: a = mikrofon örneği (16 kHz), çıkış indeksi o = a (FileMic gibi tek saat). Gerçek döngü gecikmesi D = giriş gecikmesi +
      çıkış FIFO'su + çıkış gecikmesi; PortAudio zamanlarından kestirilir (d_est_ms) ve yankı gidericiye verilir. Chirp ile ölçümü
      (MIMARI S0b test 83) ayrı betikte.
  Yankı giderici seçenekleri (aec=): 'livekit' (WebRTC AEC3, livekit.rtc.AudioProcessingModule; varsayılan), 'speex', 'webrtc'
      (PipeWire'ın eski eklentisi, ulag/aec.py), 'yok'. LiveKit'in gecikme kestirimi fikri (PortAudio inputBufferAdcTime /
      outputBufferDacTime farkları → APM stream delay) livekit/rtc/media_devices.py'den uyarlandı (Apache-2.0; NOTICE).
  Kayıt (rec_dir verilirse): mic_ham.wav (yankı gidericiden önce), mic.wav (sonra, kapı dahil; sunucuya giden), out.wav (çalınan),
      16 kHz int16, diske akarak. Kullanıcı kayıtları git dışında tutulur (CLAUDE.md §5; MIMARI §0).
P1 modülü: torch içe aktarmaz.
"""
import queue, threading, time, wave
from . import sistem as SI
import numpy as np

SR = 16000; BLOCK = 160; SR_DEV = 48000; BLOCK_DEV = 480


class _WavSink:
    def __init__(self, path):
        self.w = wave.open(path, "wb"); self.w.setnchannels(1); self.w.setsampwidth(2); self.w.setframerate(SR); self.n = 0

    def write(self, x):
        self.w.writeframes(np.asarray(x, np.int16).tobytes()); self.n += len(x)

    def close(self):
        try: self.w.close()
        except Exception: pass


class _LK:
    """LiveKit APM, 16 kHz, 10 ms. far(): o bloğun çalınan sesi; near(): mikrofon bloğu → yankısı giderilmiş blok."""

    def __init__(self, ns=False):
        from livekit import rtc
        self.rtc = rtc
        self.apm = rtc.AudioProcessingModule(echo_cancellation=True, noise_suppression=ns, high_pass_filter=True, auto_gain_control=False)
        self.delay_ms = None

    def set_delay(self, ms):
        ms = int(max(0, min(500, round(ms))))
        if ms != self.delay_ms: self.apm.set_stream_delay_ms(ms); self.delay_ms = ms

    def frame(self, rec, play):
        """ulag/aec.py ile aynı imza: float32 [-1, 1] bloklar."""
        p = np.clip(np.round(play * 32767), -32768, 32767).astype(np.int16)
        r = np.clip(np.round(rec * 32767), -32768, 32767).astype(np.int16)
        self.apm.process_reverse_stream(self.rtc.AudioFrame(p.tobytes(), SR, 1, BLOCK))
        f = self.rtc.AudioFrame(r.tobytes(), SR, 1, BLOCK); self.apm.process_stream(f)
        return np.frombuffer(f.data, dtype=np.int16).astype(np.float32) / 32767.0


def rt_iste(tid, prio=10):
    """RealtimeKit'ten (yetkisiz) iş parçacığına SCHED_RR öncelik iste (26 Kas: yabancı yükte geri çağırma 63 ms gecikti; `ulimit -r` 0).
    rtkit, sürecin RLIMIT_RTTIME'ının sınırı (200 ms) aşmamasını şart koşar. Döner: 'rt<prio>' | 'nice-15' | 'yok: <sebep>'."""
    import os, subprocess
    if os.name == "nt": return _win_oncelik(tid)                           # S11c: Windows'ta rtkit yok
    import resource
    try: resource.setrlimit(resource.RLIMIT_RTTIME, (150_000, 200_000))
    except (ValueError, OSError, AttributeError) as e: return f"yok: RLIMIT_RTTIME {e}"
    base = ["busctl", "--system", "call", "org.freedesktop.RealtimeKit1", "/org/freedesktop/RealtimeKit1", "org.freedesktop.RealtimeKit1"]
    r = subprocess.run(base + ["MakeThreadRealtimeWithPID", "ttu", str(os.getpid()), str(tid), str(prio)], capture_output=True, text=True, timeout=5)
    if r.returncode == 0: return f"rt{prio}"
    r2 = subprocess.run(base + ["MakeThreadHighPriorityWithPID", "tti", str(os.getpid()), str(tid), "-15"], capture_output=True, text=True, timeout=5)
    return "nice-15" if r2.returncode == 0 else f"yok: {r.stderr.strip()[:120]}"


def _win_oncelik(tid):
    """Windows: yalnız çağıran iş parçacığına THREAD_PRIORITY_TIME_CRITICAL. PortAudio'nun geri çağırma iş parçacığına dokunulmaz
    (WASAPI onu kendisi yükseltir)."""
    import threading
    if tid != threading.get_native_id(): return "yok: geri çağırma önceliği PortAudio/WASAPI'de"
    try:
        import ctypes
        k = ctypes.windll.kernel32
        return "win-time-critical" if k.SetThreadPriority(k.GetCurrentThread(), 15) else "yok: SetThreadPriority"
    except Exception as e: return f"yok: {e!r}"[:120]


SANAL_AYGITLAR = {"default", "pipewire", "pulse", "sysdefault"}


def _wpctl_ad(hedef):
    """(node.name, node.description) — PipeWire'ın varsayılan aygıtı; wpctl yoksa (None, None)."""
    import re, shutil, subprocess
    if not shutil.which("wpctl"): return None, None
    try: out = subprocess.run(["wpctl", "inspect", hedef], capture_output=True, text=True, timeout=3).stdout
    except Exception: return None, None
    ad = re.search(r'node\.name = "([^"]+)"', out); ac = re.search(r'node\.description = "([^"]+)"', out)
    return (ad.group(1) if ad else None), (ac.group(1) if ac else None)


def aygit_kimligi(giris, cikis):
    """Gecikme düzeltmesinin anahtarı: PortAudio adı "default" / "pipewire" gibi sanal bir ad ise arkasındaki gerçek aygıt
    (Linux, PipeWire node.name). 22 Ara: PortAudio dizüstü hoparlörüne de Bluetooth kulaklığa da "default" diyor; ham kestirim
    hoparlörde 70, kulaklıkta 317 ms. Dönüş: (giriş, çıkış, okunur açıklama)."""
    g, gd = _wpctl_ad("@DEFAULT_AUDIO_SOURCE@") if giris in SANAL_AYGITLAR else (None, None)
    c, cd = _wpctl_ad("@DEFAULT_AUDIO_SINK@") if cikis in SANAL_AYGITLAR else (None, None)
    return g or giris, c or cikis, f"{gd or giris} → {cd or cikis}"


def aygit_sec(sd, device, windows=None):
    """Windows'ta aygıt verilmemişse varsayılan giriş/çıkışın WASAPI karşılığı (Windows sınaması Ö8, 1 Ara 2026): sounddevice'ın
    varsayılanı MME; 10 ms blok / 20 ms gecikmeyle sürekli taşıyordu (oturum başına yüzlerce taşma, kesik ses, yanlış tanıma).
    WASAPI'de aynı ayarlarla 97 s'de taşma 0. Seçilen aygıtların ikisi de WASAPI ise 48 kHz'i Windows'un dönüştürmesine izin verilir
    (auto_convert; aygıtın doğal hızı 44,1 kHz olabilir). Dönüş: (device, extra_settings, api_adi). Linux'ta dokunulmaz."""
    from .sistem import WINDOWS
    if not (WINDOWS if windows is None else windows): return device, None, None
    try: apis = list(sd.query_hostapis())
    except Exception: return device, None, None
    wi = next((i for i, h in enumerate(apis) if "WASAPI" in h["name"]), None)
    if wi is None: return device, None, None
    if device is None:
        gi, co = apis[wi].get("default_input_device", -1), apis[wi].get("default_output_device", -1)
        if gi is not None and co is not None and gi >= 0 and co >= 0: device = (gi, co)
        else: return None, None, None
    try:
        ii = sd.query_devices(device[0] if isinstance(device, (tuple, list)) else device, "input")
        oo = sd.query_devices(device[1] if isinstance(device, (tuple, list)) else device, "output")
    except Exception: return device, None, None
    if ii.get("hostapi") != wi or oo.get("hostapi") != wi: return device, None, apis[ii.get("hostapi", 0)]["name"] if apis else None
    try: ek = sd.WasapiSettings(auto_convert=True)
    except Exception: ek = None
    return device, ek, apis[wi]["name"]


def make_aec(kind):
    if kind in (None, "", "yok"): return None
    if kind == "livekit": return _LK(ns=False)
    if kind == "livekit_ns": return _LK(ns=True)
    from . import aec as A
    if kind == "speex": return A.Speex(rate=SR, frame=BLOCK, tail_ms=300)
    if kind == "webrtc": return A.WebRTC(rate=SR)
    raise ValueError(f"bilinmeyen yankı giderici: {kind}")


class LiveMic:
    """FileMic arayüzü: on_block, player, hooks, a_now(), start(), stop(), done, err, late_stats(), n_out.
    gate(): True = dinleme açık (kapalıyken mikrofon bloğu yankı gidericiden SONRA sıfırlanır; AEC uyarlanmayı sürdürür).
    max_s > 0: o kadar saniye sonra kendiliğinden durur. jitter_blocks: çıkış FIFO'sunun başlangıç dolgusu (10 ms'lik blok)."""

    def __init__(self, on_block, player, device=None, aec="livekit", hooks=(), gate=None, rec_dir=None, max_s=0.0,
                 jitter_blocks=3, latency=("low", 0.02), warm_blocks=100, inject=None, rt=True, sifir_giris=False, d_ek_ms=None):
        # 26 Kas varsayılanları (runs/s0b/cihaz_*; S0b_ilerleme.md): rtkit'siz "low" + 2 blokta PortAudio → ALSA → PipeWire yolu ara sıra
        # 20–63 ms takılıyor (yüksüz 2, tam yükte 13–15 taşma / 10 dk). Çıkış 50 ms + 4 blok yüksüzde temizdi ama yabancı yükte yine
        # taştı. rtkit (geri çağırma RR 15, işçi RR 10): 12 çekirdek dolu iken "low" + 2 blokta 0 taşma, geri çağırma ≤11,4 ms.
        # Tam yükte (t72d) rtkit + 2 blok: PortAudio taşması 0, ama FIFO bir kez 3,75 ms kısa kaldı (işçi en çok 12,3 ms; GIL'i normal
        # öncelikli bus iş parçacığı tutuyor olabilir) → tampon 3 blok (+10 ms).
        # t72e (3 blok, çıkış "low" ≈ 10 ms): bir PortAudio taşması 15,5 ms'lik tek gecikmede (çıkış payı ~1 periyot) → çıkış 20 ms.
        self.on_block, self.player, self.hooks = on_block, player, list(hooks)
        self.device, self.latency, self.max_s = device, latency, float(max_s)
        self.aec_kind = aec or "yok"; self.aec = make_aec(aec)
        self.gate = gate or (lambda: True)
        self.jitter = int(jitter_blocks)
        self.inq = queue.SimpleQueue()
        self.out_fifo = np.zeros(self.jitter * BLOCK_DEV, np.float32); self.out_lock = threading.Lock()
        self.j = 0; self.n_out = 0; self.done = threading.Event(); self.err = None; self._stop = threading.Event()
        self.stats = {"cb": 0, "in_overflow": 0, "out_underflow": 0, "fifo_underrun": 0, "status_flags": 0, "gate_off_blocks": 0}
        self.ham_kirpik = 0                 # 28 Kas: ardışık kırpılmış ham blok (kazanç aşırı yüksek; ilk canlı denemede Mic Boost +36 dB, %27 kırpık)
        self.ham_sessiz = 0                 # 28 Kas: ardışık tam sessiz ham mikrofon bloğu (işletim sisteminde susturulmuş mikrofon uyarısı)
        self.proc_ns = []; self.d_est = []; self.cb_gap_ns = []; self._last_cb = None; self.underruns = []
        self.fifo_min = 1 << 30; self.fifo_n = 0; self.fifo_iz = []; self.uyanma_ns = []
        self.olaylar = []                  # [geri çağırma sırası, aralık ms, tür]: 15 ms'yi aşan geri çağırma aralıkları ve PortAudio durum bayrakları
        self.rec = None
        if rec_dir:
            import os
            self.rec = {k: _WavSink(os.path.join(rec_dir, f"{k}.wav")) for k in ("mic_ham", "mic", "out")}
        self.stream = None; self.dev_info = None; self.t_start = None
        # Isınma (26 Kas ilk denemesi: akış açılırken PortAudio girişten önce ~5 çıkış bloğu istiyor → ilk 0,75 s'de çıkış FIFO'su boşalıyor,
        # her boşalma çıkış zaman çizgisini kaydırır). Oturum saati, warm_blocks blok kararlı çalıştıktan VE go() çağrıldıktan sonra başlar;
        # o zamana kadar mikrofon atılır, çıkışa sessizlik gider. ready: ısınma bitti (istemci hello'yu bundan sonra yollar).
        self.warm_blocks = int(warm_blocks); self.ready = threading.Event(); self._go = threading.Event(); self.t0_ns = None
        self.warm_underruns = None
        # Düzenek (72 / 76-R2 testleri, kullanıcısız): inject = int16 16 kHz sinyal, yankı gidericiden SONRA mikrofon bloğuna eklenir
        # (kullanıcı sesi yerine). Sistemin cevabı gerçek cihazdan çalar; cihaz zamanlaması ve yük gerçek, akustik yol yok.
        self.inject = None if inject is None else np.asarray(inject, np.int16)
        self.rt = rt; self.cb_tid = None; self.rt_durum = {}
        # Rehberli kayıt aracı (S8, 9 Ara; denetim soketinden, varsayılan davranış değişmez):
        #   cal(pcm, ad)      → sinyal çıkışa karıştırılır (yankı giderici referans olarak görür, out.wav'a girer)
        #   enjekte(pcm, ad)  → sinyal mikrofon bloğuna eklenir (yankı gidericiden sonra; sahte kullanıcı)
        #   ek_log: [tür, ad, a0, a1] (a = örnek, ses saati); olcum_al(): son çağrıdan beri düzey özeti
        #   sifir_giris: gerçek mikrofon yerine sıfır (kuru koşuda odanın sesi kaydedilmez)
        self.sifir_giris = bool(sifir_giris); self.ek_lock = threading.Lock()
        #   d_ek_ms: PortAudio'nun bildirmediği döngü gecikmesi (chirp ölçümü − kestirim; 22 Ara dizüstü: 135 − 70 = 65 ms). d_est'e eklenir.
        #   None: aygıt açılınca ayardan (`ulag gecikme` aygıt çiftine göre yazar; yoksa 0). Sayı: elle verilen değer.
        self.d_ek_ms = None if d_ek_ms is None else float(d_ek_ms); self.d_ek_kaynak = None if d_ek_ms is None else "elle"
        self.ek_cal = []; self.ek_enj = []; self.ek_log = []
        self._olc_sifirla()

    def _olc_sifirla(self):
        self.olc = {"blok": 0, "ham_tepe": 0.0, "ham_kare": 0.0, "kirpik_blok": 0, "giden_tepe": 0, "giden_kare": 0.0,
                    "taşma0": {k: self.stats[k] for k in ("in_overflow", "out_underflow", "fifo_underrun")}}

    def olcum_al(self):
        """Son çağrıdan beri: ham mikrofon tepe / RMS (dBFS), kırpılan blok, sunucuya giden sesin tepe / RMS'i, taşma artışları."""
        with self.ek_lock:
            o = self.olc; n = max(o["blok"], 1)
            db = lambda x: round(20 * np.log10(max(x, 1e-9)), 1)
            r = {"sure_s": round(o["blok"] * BLOCK / SR, 2), "ham_tepe_db": db(o["ham_tepe"]), "ham_rms_db": db(np.sqrt(o["ham_kare"] / (n * BLOCK))),
                 "kirpik_blok": o["kirpik_blok"], "giden_tepe_db": db(o["giden_tepe"] / 32768), "giden_rms_db": db(np.sqrt(o["giden_kare"] / (n * BLOCK)) / 32768),
                 "tasma": {k: max(0, self.stats[k] - v) for k, v in o["taşma0"].items()}}
            self._olc_sifirla()
        return r

    def cal(self, pcm, ad=""):
        with self.ek_lock: self.ek_cal.append({"ad": ad, "pcm": np.asarray(pcm, np.int16), "i": 0, "a0": None})

    def enjekte(self, pcm, ad=""):
        with self.ek_lock: self.ek_enj.append({"ad": ad, "pcm": np.asarray(pcm, np.int16), "i": 0, "a0": None})

    def ek_kalan(self):
        with self.ek_lock:
            return {"cal": int(sum(len(q["pcm"]) - q["i"] for q in self.ek_cal)), "enjekte": int(sum(len(q["pcm"]) - q["i"] for q in self.ek_enj))}

    def _ek_karistir(self, kuyruk, tur, a, x):
        """Kuyruğun başındaki öğeden bu bloğa düşen kısmı x'e (int32) ekler; biten öğe ek_log'a yazılır. Öğeler sırayla çalar."""
        i = 0
        while kuyruk and i < len(x):
            q = kuyruk[0]
            if q["a0"] is None: q["a0"] = a + i
            m = min(len(x) - i, len(q["pcm"]) - q["i"])
            x[i:i + m] += q["pcm"][q["i"]:q["i"] + m]; q["i"] += m; i += m
            if q["i"] >= len(q["pcm"]):
                kuyruk.pop(0); self.ek_log.append([tur, q["ad"], int(q["a0"]), int(a + i)])

    # ------------------------------------------------------------- PortAudio geri çağırması (yalnız kopya)
    def _cb(self, indata, outdata, frames, tinfo, status):
        now = SI.simdi_ns()
        if self.cb_tid is None: self.cb_tid = threading.get_native_id()
        if self._last_cb is not None:
            g = now - self._last_cb; self.cb_gap_ns.append(g)
            if g > 15_000_000 and len(self.olaylar) < 500: self.olaylar.append([self.stats["cb"], round(g / 1e6, 2), "gec_cb"])
        self._last_cb = now; self.stats["cb"] += 1
        if status:
            self.stats["status_flags"] += 1
            if len(self.olaylar) < 500: self.olaylar.append([self.stats["cb"], 0, str(status).replace("\n", " ")])
            if status.input_overflow: self.stats["in_overflow"] += 1
            if status.output_underflow: self.stats["out_underflow"] += 1
        try:
            d_in = float(tinfo.currentTime - tinfo.inputBufferAdcTime); d_out = float(tinfo.outputBufferDacTime - tinfo.currentTime)
        except Exception:
            d_in = d_out = 0.0
        self.inq.put((indata[:, 0].copy(), d_in, d_out, now))
        with self.out_lock:
            n = len(self.out_fifo)
            if self.ready.is_set():                                  # tanı (26 Kas t72f): FIFO derinliği ve dakika başı en küçüğü
                self.fifo_min = min(self.fifo_min, n); self.fifo_n += 1
                if self.fifo_n % 6000 == 0: self.fifo_iz.append([self.stats["cb"], int(self.fifo_min), self.inq.qsize()]); self.fifo_min = 1 << 30
            if self._stop.is_set() or self.done.is_set(): n = max(n, 0); outdata[:min(n, frames), 0] = self.out_fifo[:frames]; outdata[min(n, frames):, 0] = 0.0; self.out_fifo = self.out_fifo[frames:]; return   # kapanış: sayılmaz
            if n >= frames: outdata[:, 0] = self.out_fifo[:frames]; self.out_fifo = self.out_fifo[frames:]
            else:
                outdata[:n, 0] = self.out_fifo; outdata[n:, 0] = 0.0; self.out_fifo = self.out_fifo[:0]; self.stats["fifo_underrun"] += 1
                self.underruns.append([self.stats["cb"], int(frames - n)])     # [geri çağırma sırası, eksik örnek (48 kHz)]
                if len(self.olaylar) < 500: self.olaylar.append([self.stats["cb"], self.inq.qsize(), "fifo_bos_kuyruk"])

    # ------------------------------------------------------------- işçi
    def a_now(self):
        return self.j * BLOCK

    def d_est_ms(self):
        """Son kestirim: giriş + çıkış FIFO'su + çıkış gecikmesi (ms). Akış açılmadan önce: sounddevice'ın bildirdiği gecikmeler."""
        if self.d_est: return float(self.d_est[-1])
        if self.stream is not None:
            li, lo = self.stream.latency; return (li + lo) * 1000 + self.jitter * 10.0
        return None

    def run(self):
        import soxr
        down = soxr.ResampleStream(SR_DEV, SR, 1, dtype="float32", quality="HQ")
        up = soxr.ResampleStream(SR, SR_DEV, 1, dtype="float32", quality="HQ")
        acc = np.zeros(0, np.float32); ref = np.zeros(BLOCK, np.float32); j = 0; warm = 0
        if self.rt: self.rt_durum["isci"] = rt_iste(threading.get_native_id(), 10)
        t_end = None
        try:
            while not self._stop.is_set():
                try: x48, d_in, d_out, t_cb = self.inq.get(timeout=1.0)
                except queue.Empty: raise RuntimeError("ses cihazından 1 s veri gelmedi (cihaz durdu ya da kayboldu)")
                if t_end is None and self.max_s > 0 and self.t0_ns is not None: t_end = time.monotonic() + self.max_s
                uy = SI.simdi_ns() - t_cb                              # geri çağırmadan işçinin uyanmasına
                if self.ready.is_set():
                    self.uyanma_ns.append(uy)
                    if uy > 10_000_000 and len(self.olaylar) < 500: self.olaylar.append([self.stats["cb"], round(uy / 1e6, 2), "isci_gec_uyandi"])
                acc = np.concatenate([acc, down.resample_chunk(x48)])
                while len(acc) >= BLOCK and not self._stop.is_set():
                    t0 = SI.simdi_ns()
                    raw = acc[:BLOCK]; acc = acc[BLOCK:]
                    if self.sifir_giris: raw = np.zeros(BLOCK, np.float32)
                    if not self._go.is_set() or warm < self.warm_blocks:      # ısınma: saat işlemez
                        warm += 1
                        if self.rt and "cb" not in self.rt_durum and self.cb_tid is not None:
                            self.rt_durum["cb"] = rt_iste(self.cb_tid, 15)        # geri çağırma işçiden yüksek
                        if warm >= self.warm_blocks and not self.ready.is_set():
                            self.warm_underruns = list(self.underruns); self.underruns = []; self.olaylar = []
                            for k in ("fifo_underrun", "in_overflow", "out_underflow", "status_flags"): self.stats["warm_" + k] = self.stats[k]; self.stats[k] = 0
                            self.ready.set()
                        if self.aec is not None: self.aec.frame(raw, np.zeros(BLOCK, np.float32))
                        with self.out_lock: self.out_fifo = np.concatenate([self.out_fifo, up.resample_chunk(np.zeros(BLOCK, np.float32)).astype(np.float32)])
                        continue
                    if self.t0_ns is None:
                        self.t0_ns = t0 - int(d_in * 1e9); self.cb_gap_ns = []; self.d_est = []      # blok 0'ın yakalandığı an (yaklaşık)
                        # 26 Kas t72g tanısı: ısınmada FIFO hedef derinliğinin ~2 bloğunu kaybediyor (soxr açılış gecikmesi + ilk geri
                        # çağırmalar); canlıya geçerken hedefe (jitter blok) tamamlanır. Isınmada çalan zaten sessizlik.
                        with self.out_lock:
                            eksik = self.jitter * BLOCK_DEV - len(self.out_fifo)
                            if eksik > 0: self.out_fifo = np.concatenate([np.zeros(eksik, np.float32), self.out_fifo])
                            self.stats["fifo_tamamlama"] = int(max(eksik, 0))
                    a = j * BLOCK
                    with self.out_lock: fifo_ms = len(self.out_fifo) / SR_DEV * 1000     # bu bloğun çıkışı bu kadar sonra çalınır
                    d = (d_in + d_out) * 1000 + fifo_ms + self.d_ek_ms; self.d_est.append(round(d, 2))
                    if self.aec is not None:
                        if hasattr(self.aec, "set_delay") and j % 50 == 0:     # AEC3'e ipucu: son 0,5 s'nin ortancası (kendi kestirimi de var)
                            self.aec.set_delay(float(np.median(self.d_est[-50:])))
                        y = self.aec.frame(raw, ref)
                    else: y = raw
                    blk = np.clip(np.round(y * 32767), -32768, 32767).astype(np.int16)
                    if self.inject is not None and a < len(self.inject):
                        xi = self.inject[a:a + BLOCK]; blk = np.clip(blk.astype(np.int32) + np.pad(xi, (0, BLOCK - len(xi))), -32768, 32767).astype(np.int16)
                    if self.ek_enj:
                        with self.ek_lock:
                            x = blk.astype(np.int32); self._ek_karistir(self.ek_enj, "enjekte", a, x); blk = np.clip(x, -32768, 32767).astype(np.int16)
                    tepe = float(np.max(np.abs(raw)))
                    self.ham_sessiz = self.ham_sessiz + 1 if tepe < 1e-4 else 0     # < −80 dBFS
                    self.ham_kirpik = self.ham_kirpik + 1 if tepe >= 0.99 else 0
                    if not self.gate(): blk = np.zeros(BLOCK, np.int16); self.stats["gate_off_blocks"] += 1
                    self.j = j
                    for h in self.hooks: h(j, a)
                    self.on_block(j, a, blk)
                    o = self.player.render(a, BLOCK); self.n_out = a + BLOCK
                    if self.ek_cal:
                        with self.ek_lock:
                            x = o.astype(np.int32); self._ek_karistir(self.ek_cal, "cal", a, x); o = np.clip(x, -32768, 32767).astype(np.int16)
                    with self.ek_lock:
                        oc = self.olc; oc["blok"] += 1; oc["ham_tepe"] = max(oc["ham_tepe"], tepe); oc["ham_kare"] += float(np.dot(raw, raw))
                        oc["kirpik_blok"] += int(tepe >= 0.99); g = blk.astype(np.float64)
                        oc["giden_tepe"] = max(oc["giden_tepe"], int(np.max(np.abs(g)))); oc["giden_kare"] += float(np.dot(g, g))
                    ref = o.astype(np.float32) / 32768.0
                    y48 = up.resample_chunk(ref)
                    with self.out_lock: self.out_fifo = np.concatenate([self.out_fifo, y48.astype(np.float32)])
                    if self.rec is not None:
                        self.rec["mic_ham"].write(np.clip(np.round(raw * 32767), -32768, 32767)); self.rec["mic"].write(blk); self.rec["out"].write(o)
                    dtp = SI.simdi_ns() - t0; self.proc_ns.append(dtp)
                    if dtp > 15_000_000 and len(self.olaylar) < 500: self.olaylar.append([self.stats["cb"], round(dtp / 1e6, 2), "isci_yavas"])
                    j += 1; self.j = j
                if t_end is not None and time.monotonic() >= t_end: break
        except Exception:
            import traceback; self.err = traceback.format_exc()
        finally:
            self.done.set()

    def start(self):
        import sounddevice as sd
        aygit, ek, api = aygit_sec(sd, self.device); geri = None
        try:
            self.stream = sd.Stream(samplerate=SR_DEV, blocksize=BLOCK_DEV, channels=1, dtype="float32", device=aygit,
                                    latency=self.latency, callback=self._cb, extra_settings=ek)
        except Exception as e:
            if aygit is self.device and ek is None: raise
            geri = f"{api}: {e}"                      # WASAPI açılamadı: sounddevice'ın varsayılanına dön (ve bunu kaydet)
            self.stream = sd.Stream(samplerate=SR_DEV, blocksize=BLOCK_DEV, channels=1, dtype="float32", device=self.device,
                                    latency=self.latency, callback=self._cb)
        di = sd.query_devices(self.stream.device[0]); do = sd.query_devices(self.stream.device[1])
        try: api = sd.query_hostapis(di["hostapi"])["name"]
        except Exception: pass
        self.dev_info = {"in": di["name"], "out": do["name"], "api": api, "latency_s": list(self.stream.latency), "sr": SR_DEV,
                         "block": BLOCK_DEV, "jitter_blocks": self.jitter, "aec": self.aec_kind, "rt": self.rt_durum}
        if geri: self.dev_info["wasapi_hatasi"] = geri
        if self.d_ek_ms is None:
            from . import ayar
            g, c, _ = aygit_kimligi(di["name"], do["name"])
            self.d_ek_ms, self.d_ek_kaynak = ayar.d_ek_oku(g, c)
        self.dev_info.update(d_ek_ms=self.d_ek_ms, d_ek_kaynak=self.d_ek_kaynak)
        th = threading.Thread(target=self.run, name="livemic", daemon=True); th.start()
        self.stream.start(); self.t_start = time.time()
        return th

    def go(self):
        """Oturum saatini başlat (istemci hello'yu yolladıktan sonra). Isınma bitmemişse bitince başlar."""
        self._go.set()

    def stop(self, why="durduruldu"):
        if not self.done.is_set() and why != "kullanıcı": self.err = self.err or why
        self._stop.set()

    def close(self):
        """Akışı ve kayıtları kapat (done'dan sonra)."""
        if self.stream is not None:
            try: self.stream.stop(); self.stream.close()
            except Exception: pass
        if self.rec is not None:
            for w in self.rec.values(): w.close()

    def late_stats(self):
        """FileMic.late_stats'ın canlı karşılığı: blok işleme süresi, geri çağırma aralığı, taşmalar, D kestirimi."""
        def pct(v, scale):
            v = np.asarray(v, float) / scale
            if not len(v): return None
            return {"n": int(len(v)), "p50": round(float(np.percentile(v, 50)), 3), "p99": round(float(np.percentile(v, 99)), 3),
                    "max": round(float(v.max()), 3)}
        d = np.asarray(self.d_est, float)
        return {"olaylar": self.olaylar, "fifo_iz": self.fifo_iz, "uyanma_ms": pct(self.uyanma_ns, 1e6), "islem_ms": pct(self.proc_ns, 1e6), "underruns": self.underruns[:200], "isinma_underruns": self.warm_underruns, "cb_aralik_ms": pct(self.cb_gap_ns, 1e6), **self.stats,
                "d_est_ms": None if not len(d) else {"p50": round(float(np.median(d)), 2), "min": round(float(d.min()), 2),
                                                     "max": round(float(d.max()), 2), "oynama_p99_p1": round(float(np.percentile(d, 99) - np.percentile(d, 1)), 2)},
                "cihaz": self.dev_info, "rt": self.rt_durum}
