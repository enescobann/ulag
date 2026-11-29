"""AEC sarmalayıcıları: PipeWire webrtc eklentisi (C shim) ve SpeexDSP (ctypes). 16 kHz mono float32, 10 ms kare.
Kaynak: geçici dizindeki aeclib.py (aec araştırması §4, MIMARI §3.5); S0a'da projeye alındı. torch içe aktarmaz (P1 istemcisinde kullanılır).
libwrtc_shim.so bu dosyanın yanında; kaynağı wrtc_shim.c. Yeniden derleme (indirme gerekmez):
    gcc -O2 -shared -fPIC -o ulag/libwrtc_shim.so ulag/wrtc_shim.c -ldl
WebRTC: sistemdeki /usr/lib/x86_64-linux-gnu/spa-0.2/aec/libspa-aec-webrtc.so (webrtc-audio-processing 0.3.1, eski AEC).
Speex: sistemdeki libspeexdsp.so.1."""
import ctypes as C, os, numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
SPA_WEBRTC = "/usr/lib/x86_64-linux-gnu/spa-0.2/aec/libspa-aec-webrtc.so"
SHIM = os.path.join(HERE, "libwrtc_shim.so")

class WebRTC:
    def __init__(self, rate=16000, shim=SHIM, **kw):
        self.lib = C.CDLL(shim)
        self.lib.wrtc_create.restype = C.c_void_p
        self.lib.wrtc_create.argtypes = [C.c_char_p, C.c_int, C.c_char_p, C.c_char_p]
        self.lib.wrtc_run.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int]
        self.lib.wrtc_latency.restype = C.c_char_p; self.lib.wrtc_latency.argtypes = [C.c_void_p]
        args = {"webrtc.high_pass_filter": "true", "webrtc.noise_suppression": "true", "webrtc.voice_detection": "false",
                "webrtc.extended_filter": "true", "webrtc.delay_agnostic": "true", "webrtc.gain_control": "false"}
        args.update({k.replace("__", "."): ("true" if v else "false") if isinstance(v, bool) else str(v) for k, v in kw.items()})
        keys = ";".join(args.keys()).encode(); vals = ";".join(args.values()).encode()
        self.h = self.lib.wrtc_create(SPA_WEBRTC.encode(), rate, keys, vals)
        assert self.h, "webrtc init basarisiz"
        self.n = rate // 100; self.out = np.zeros(self.n, np.float32)
    def frame(self, rec, play):
        rec = np.ascontiguousarray(rec, np.float32); play = np.ascontiguousarray(play, np.float32); out = np.zeros(self.n, np.float32)
        self.lib.wrtc_run(self.h, rec.ctypes.data, play.ctypes.data, out.ctypes.data, self.n); return out

class Speex:
    def __init__(self, rate=16000, frame=160, tail_ms=200, preprocess=True, denoise=False, echo_suppress=-40, echo_suppress_active=-15):
        L = C.CDLL("libspeexdsp.so.1"); self.L = L
        L.speex_echo_state_init.restype = C.c_void_p; L.speex_echo_state_init.argtypes = [C.c_int, C.c_int]
        L.speex_echo_ctl.argtypes = [C.c_void_p, C.c_int, C.c_void_p]
        L.speex_echo_cancellation.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p]
        L.speex_preprocess_state_init.restype = C.c_void_p; L.speex_preprocess_state_init.argtypes = [C.c_int, C.c_int]
        L.speex_preprocess_ctl.argtypes = [C.c_void_p, C.c_int, C.c_void_p]; L.speex_preprocess_run.argtypes = [C.c_void_p, C.c_void_p]
        self.n = frame; self.st = L.speex_echo_state_init(frame, int(rate * tail_ms / 1000))
        r = C.c_int(rate); L.speex_echo_ctl(self.st, 24, C.byref(r))
        self.pp = None
        if preprocess:
            self.pp = L.speex_preprocess_state_init(frame, rate)
            L.speex_preprocess_ctl(self.pp, 24, C.c_void_p(self.st))        # SET_ECHO_STATE: artik yanki bastirma
            d = C.c_int(1 if denoise else 0); L.speex_preprocess_ctl(self.pp, 0, C.byref(d))
            a = C.c_int(echo_suppress); L.speex_preprocess_ctl(self.pp, 20, C.byref(a))
            b = C.c_int(echo_suppress_active); L.speex_preprocess_ctl(self.pp, 22, C.byref(b))
    def frame(self, rec, play):
        r = np.clip(np.round(rec * 32767), -32768, 32767).astype(np.int16); p = np.clip(np.round(play * 32767), -32768, 32767).astype(np.int16)
        o = np.zeros(self.n, np.int16)
        self.L.speex_echo_cancellation(self.st, r.ctypes.data, p.ctypes.data, o.ctypes.data)
        if self.pp is not None: self.L.speex_preprocess_run(self.pp, o.ctypes.data)
        return o.astype(np.float32) / 32768.0

def run(aec, mic, ref, n=160):
    out = np.zeros_like(mic)
    for i in range(0, len(mic) - n + 1, n): out[i:i + n] = aec.frame(mic[i:i + n], ref[i:i + n])
    return out
