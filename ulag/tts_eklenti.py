"""ulag/tts_eklenti.py — S10b (MIMARI §0, KARARLAR 26 Kas): süreçler arası TTS eklenti arayüzü, sunucu tarafı.

Kütüphane TTS motorunu kendi sürecine yüklemez (Piper GPL-3.0; kütüphane GPL olmaz). Eklenti ayrı bir süreçtir, Unix soketi dinler;
EklentiTTS onu başlatır, bağlanır ve bugünkü TTSWorker ile AYNI arayüzü verir: submit(...) / q.put(req), on_chunk(req, out) okuyucu iş
parçacığında, ready, stop(), aff_after, tts (None: motor bu süreçte değil).

Çerçeve: 4 bayt büyük-endian uzunluk + msgpack (ulag.bus ile aynı). İletiler:
  → {"op": "merhaba", "ayar": {...}}          ← {"op": "hazir", "opts": {...}, "aff": {...}} | {"op": "hata", "err": "..."}
  → {"op": "sentez", "id": n, "text", "last", "first"}   ← {"op": "ses", "id": n, "out": {pcm: bytes, sr, words, ...}}
  → {"op": "bosalt"}  (kuyrukta bekleyen, başlamamış istekleri at)   ← {"op": "bosaltildi", "n": k}
  → {"op": "kapat"}   ← soket kapanır
Zaman damgaları perf_counter (Linux'ta CLOCK_MONOTONIC; süreçler arasında ortak): t_start / t_done eklentide alınır.
Eklenti başka bir motor da olabilir: aynı iletileri konuşan her süreç (komut --tts_eklenti ile verilir).
"""
import os, queue, socket, struct, subprocess, sys, threading, time
import numpy as np
from . import events as E
from . import sistem as SI

HDR = struct.Struct(">I")


def gonder(sock, obj, kilit=None):
    b = E.pack(obj); b = HDR.pack(len(b)) + b
    if kilit:
        with kilit: sock.sendall(b)
    else: sock.sendall(b)


def al(sock):
    h = _tam(sock, 4)
    if h is None: return None
    n = HDR.unpack(h)[0]; b = _tam(sock, n)
    return None if b is None else E.unpack(b)


def _tam(sock, n):
    buf = bytearray()
    while len(buf) < n:
        c = sock.recv(n - len(buf))
        if not c: return None
        buf += c
    return bytes(buf)


class EklentiTTS:
    def __init__(self, on_chunk, komut=None, sock_yol=None, ayar=None, log=None, baglan_s=30.0):
        self.on_chunk = on_chunk; self.ayar = ayar or {}; self.tts = None; self.aff_after = None; self.opts = None; self.err = None
        self.sock_yol = sock_yol or SI.soket_adresi(SI.gecici_yol(f"ulag_tts_{os.getpid()}.sock"))   # S11c: Windows'ta yerel TCP
        self.komut = komut or [sys.executable, "-m", "ulag_piper", "--sock", self.sock_yol]
        self.log, self.baglan_s = log, baglan_s
        self.q = _Kuyruk(self); self.ready = threading.Event(); self._bekleyen = {}; self._n = 0; self._kilit = threading.Lock()
        self.p = None; self.s = None; self.th = None

    def start(self, timeout=90):
        SI.adres_birak(self.sock_yol)
        lf = open(self.log, "ab") if self.log else subprocess.DEVNULL
        env = SI.cocuk_ortami(dict(os.environ))     # tek başına kullanımda da anahtar + UTF-8 kipi (Windows sınaması Ö1, Ö6)
        self.p = subprocess.Popen(self.komut, stdout=lf, stderr=subprocess.STDOUT, env=env, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        t_son = time.monotonic() + self.baglan_s
        while True:
            if self.p.poll() is not None: raise RuntimeError(f"TTS eklentisi açılmadan çıktı (rc {self.p.returncode}; günlük {self.log})")
            try:
                self.s = SI.baglan(self.sock_yol); self.s.settimeout(None); break
            except (FileNotFoundError, ConnectionRefusedError, OSError):
                if time.monotonic() > t_son: raise TimeoutError("TTS eklentisine bağlanılamadı")
                time.sleep(0.05)
        gonder(self.s, {"op": "merhaba", "ayar": self.ayar, **({"anahtar": SI.anahtar()} if SI.tcp_mi(self.sock_yol) else {})})
        self.s.settimeout(timeout); r = al(self.s); self.s.settimeout(None)
        if not r or r.get("op") != "hazir": raise RuntimeError(f"TTS eklentisi hazır olmadı: {r}")
        self.opts, self.aff_after = r.get("opts"), r.get("aff")
        self.th = threading.Thread(target=self._oku, name="tts_eklenti", daemon=True); self.th.start(); self.ready.set()
        return self

    def _oku(self):
        while True:
            try: r = al(self.s)
            except OSError: r = None
            if r is None: self.err = "eklenti bağlantısı kapandı"; return
            if r.get("op") != "ses": continue
            req = self._bekleyen.pop(r["id"], None)
            if req is None: continue
            out = r["out"]; out["pcm"] = np.frombuffer(out["pcm"], np.int16)
            out["words"] = [tuple(w) for w in out["words"]]; out["t_req"] = req["t"]; out["kuyruk_ms"] = 1000 * (out["t_start"] - req["t"])
            try: self.on_chunk(req, out)
            except Exception: pass

    def _gonder_istek(self, req):
        self._n += 1; self._bekleyen[self._n] = req
        gonder(self.s, {"op": "sentez", "id": self._n, "text": req["text"], "last": bool(req.get("last", True)),
                        "first": bool(req.get("first", False))}, self._kilit)

    def submit(self, sys, chunk, text, last=False, first=None):
        self.q.put({"sys": sys, "chunk": chunk, "text": text, "last": last, "first": chunk == 0 if first is None else first,
                    "t": time.perf_counter()})

    def bosalt(self):
        """Eklentide başlamamış istekleri at (oturum değişince bayat istekler)."""
        gonder(self.s, {"op": "bosalt"}, self._kilit)

    def stop(self, timeout=10):
        try: gonder(self.s, {"op": "kapat"}, self._kilit)
        except OSError: pass
        try: self.p.wait(timeout)
        except subprocess.TimeoutExpired: self.p.terminate(); self.p.wait(5)
        try: self.s.close()
        except OSError: pass
        if os.path.exists(self.sock_yol): os.unlink(self.sock_yol)


class _Kuyruk:
    """TTSWorker.q ile uyum: sunucu doğrudan q.put(req) yapıyor; get_nowait() bayat istekleri boşaltmak için (yerelde hep boş:
    istekler hemen eklentiye gider; bayatlar eklentide bosalt() ile atılır). put(None) = durdurma (yok sayılır; stop() kullanılır)."""

    def __init__(self, ek): self.ek = ek

    def put(self, req):
        if req is not None: self.ek._gonder_istek(req)

    def get_nowait(self): raise queue.Empty
