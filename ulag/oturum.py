"""ulag/oturum.py — sunucu oturum çekirdeği (S10 kod ayrımı, 28 Kas 2026; önceden ulag_duzenek/fakesys.py içindeydi, kod değişmedi).

  TurnHost      P2 çekirdeği, taşımadan bağımsız: Router + TurnInbox(turn.step) + değişmez denetimi + kayıt + 32 ms tik; hata yolunda
                "şüphedeysen sus". Canlı sunucu (ulag.server) ve sanal saat düzeneği (ulag_duzenek.fakesys.Sim) aynı sınıfı kullanır.
  MicSink       alınan audio çerçevelerini diske (mic.wav) akıtır
  PROFILE_CLIENT, vad_cfg, code_hashes, sess_name   istemci profil seçenekleri, hello.cfg, kaydı üreten kodun kimliği, oturum adı
Ayrıntılı notlar ulag_duzenek/fakesys.py başlığında (tarihçe). torch içe aktarmaz.
"""
import dataclasses as dc, hashlib, os, traceback, wave
import numpy as np
from . import events as E, turn as T
from .bus import Router
from .ses import SR, FRAME

A_EST_DEF = ("vad_ort.StreamVAD: start a_est = p ≥ th_on koşusunun ilk penceresinin başı; end a_est = sondaki p < th_off koşusunun ilk "
             "penceresinin başı + pad; a_det (zarf a) = olayı doğuran pencerenin sonu")
O_CLOCK_DEF = "o = a: çıkış indeksi mikrofon indeksiyle aynı geri çağırma sayacı, 16 kHz (R0/R1: D = 0 tanımlı; a↔o eşlemesi S0b'de)"
GT_DEF = {"at62": "gt.a = 62'nin at'ı (çevrimdışı Silero sonu + 30 ms, §5.1 t₀ vekili); a_end = dönüş (mid/between: kesim + duraklama − 20 ms; "
                  "natural: at + dur + 30 ms)",
          "ctc": "gt.a = CTC (user_end: end_ms − 20 ms; hold: kelime sonu); a_end = kesim + duraklama − 20 ms (62 noktası yok)"}


def make_beep(ms=100, f0=600.0, f1=3000.0, amp=0.3, fade_ms=5):
    """Önceden üretilmiş bip: doğrusal chirp, kosinüs fazıyla başlar (ilk örnek = amp, sert başlangıç), sonda 5 ms sönüm.
    Geniş bantlı: özilinti tepesi keskin, eşleşik süzgeçle örnek düzeyinde konum bulunur (metrics.find_onsets)."""
    n = int(SR * ms / 1000); t = np.arange(n) / SR; k = (f1 - f0) / (ms / 1000)
    x = amp * np.cos(2 * np.pi * (f0 * t + 0.5 * k * t * t))
    nf = int(SR * fade_ms / 1000); x[-nf:] *= 0.5 * (1 + np.cos(np.pi * np.arange(nf) / nf))
    return np.round(x * 32767).astype(np.int16)


BEEP = make_beep()


def _sha(path):
    try:
        with open(path, "rb") as f: return hashlib.sha256(f.read()).hexdigest()
    except OSError: return None


def code_hashes():
    """Kaydı üreten kodun kimliği: kayıt ile tekrar farklı turn.py'den ise 84 bunu söyleyebilsin."""
    d = os.path.dirname(os.path.abspath(__file__))
    return {m: (_sha(os.path.join(d, m)) or "")[:16] for m in ("turn.py", "events.py", "oturum.py", "ses.py", "fakesys.py", "filemic.py", "vad_ort.py")}


def vad_cfg(vad, mock, gt_t0="at62"):
    """hello.cfg: a_est'in saati (pad, eşikler, pencere sayıları), model kimliği, o ve gt saatlerinin tanımı (§3.5, §5.1)."""
    path = getattr(vad.m, "path", None)
    return {"vad": {"model": "mock(|x|>0.1→0.9 | 0.05)" if mock or path is None else os.path.basename(path),
                    "sha256": None if mock or path is None else _sha(path), "pad_ms": round(vad.pad * 1000 / SR, 3),
                    "th_on": float(vad.th_on), "th_off": float(vad.th_off), "n_on": int(vad.n_on), "n_off": int(vad.n_off),
                    "hyst": bool(vad.hyst), "win": 512},
            "a_est": A_EST_DEF, "o_clock": O_CLOCK_DEF, "gt_t0": GT_DEF.get(gt_t0, gt_t0)}


# ---------------------------------------------------------------- P2 çekirdeği
class TurnHost:
    def __init__(self, pol, log, to_client, soon, clock=None, beep=BEEP, mic_sink=None, fake_tts=True, step=None, inv=None, state0=None):
        self.s0 = state0 if state0 is not None else T.State(pol=pol); self.inv = inv if inv is not None else T.Inv(); self.beep = beep
        self.log, self.to_client, self.soon, self.mic_sink = log, to_client, soon, mic_sink
        self.clock = clock or (lambda: None); self._stepfn = step or T.step
        self.inbox = E.TurnInbox(self._step, self.s0, emit=self._emit, wrap=lambda c: T.wrap(c, t=self.clock()))
        self.router = Router()
        self.router.subscribe("*", self.log)                   # kayıt her şeyi görür (gt dahil)
        self.router.subscribe_turn(self.inbox, on_error=lambda ev, e: self.fault(ev, e, "step"))   # yalnız TURN_INPUTS × TURN_SRC (D9)
        self.router.subscribe(sorted(E.S2C), self.to_client)
        if fake_tts: self.router.subscribe(["tts_req"], lambda ev: self.soon(lambda: self._safe(self._tts, ev, "tts")))
        self.frontier = None; self.mic = {}; self.n_ticks = 0; self.step_err = []; self.hellos = 0; self.reconnects = 0

    def _step(self, s, ev):
        s1, cmds = self._stepfn(s, ev); self.inv(s, ev, s1, cmds); return s1, cmds

    def _emit(self, ev):
        self.router.dispatch(ev)

    def _safe(self, fn, ev, where):
        try: return fn(ev)
        except Exception as e: self.fault(ev, e, where)

    def fault(self, ev, exc, where):
        """İstisna kaydı + güvenli durum ('şüphedeysen sus'): çalan ya da tutulan sys'e cancel, durum BOŞTA. Durum step dışında
        değiştiği için bu oturumun R0 tekrarı eşit çıkmaz; oturum zaten err ile başarısız sayılır."""
        self.step_err.append({"where": where, "type": ev.get("type") if isinstance(ev, dict) else None,
                              "src": ev.get("src") if isinstance(ev, dict) else None, "n": ev.get("n") if isinstance(ev, dict) else None,
                              "exc": repr(exc)[:300], "tb": "".join(traceback.format_exception(exc))[-1500:]})
        try:
            s = self.inbox.state
            for k in sorted({getattr(s, "playing", None), getattr(s, "ready", None), getattr(s, "prep", None)} - {None}):
                self.router.dispatch(E.make("cancel", {"sys": k, "reason": f"hata ({where}): şüphedeysen sus"}, src="turn", sys=k,
                                            turn=s.turn, seg=s.seg, a=s.a_now, t=self.clock()))
            if hasattr(s, "fault_reset"): self.inbox.state = s.fault_reset()           # başka step'in durumu (ulag/server.py)
            else: self.inbox.state = dc.replace(s, **T._IDLE, st=T.St.BOSTA, vad_on=False, a_sil=None)
        except Exception as e2:                                 # güvenli duruma geçiş de bozulduysa yalnız kayda
            self.step_err.append({"where": "fault", "exc": repr(e2)[:300], "tb": traceback.format_exc()[-1500:]})

    def link(self, peer, state, reason):
        s = self.inbox.state
        self.router.dispatch(E.make("link", {"peer": peer, "state": state, "reason": reason}, src="turn", a=self.frontier,
                                    turn=s.turn, seg=s.seg, t=self.clock()))

    def on_client(self, ev):
        typ = ev["type"]
        if typ == "audio":
            b = ev["body"]
            if self.mic_sink is not None: self.mic_sink.write(b["a0"], b["pcm"])
            else: self.mic[b["a0"]] = b["pcm"]
            self.frontier = max(self.frontier or 0, b["a0"] + b["n"])
        elif typ == "hello":
            self.hellos += 1
            if self.hellos > 1:                                 # yeniden bağlanma: yeni istemci a = 0'dan başlar
                self.reconnects += 1; self.frontier = None
                if self.mic_sink is not None: self.mic_sink.reset()
                else: self.mic = {}
        self.router.dispatch(ev)
        if typ == "hello": self.link("client", "up", "hello")

    def tick(self):
        if self.frontier is None: return None
        s = self.inbox.state
        ev = E.make("tick", {"a_now": self.frontier}, src="turn", a=self.frontier, turn=s.turn, seg=s.seg, t=self.clock())
        self.n_ticks += 1; self.router.dispatch(ev); return ev

    def _tts(self, req):
        """Sahte TTS: önceden üretilmiş bip → audio_out(hold) istemciye, tts_chunk sıra yöneticisine (hazır)."""
        k = req["body"]["sys"]; s = self.inbox.state
        self.router.dispatch(E.make("audio_out", {"sys": k, "chunk": 0, "sr": SR, "pcm": self.beep.tobytes(), "words": [], "hold": True},
                                    src="tts", sys=k, turn=s.turn, seg=s.seg, t=self.clock()))
        self.router.dispatch(E.make("tts_chunk", {"sys": k, "chunk": 0, "text": "<bip>", "n": int(len(self.beep)), "ms": 0.0, "words": []},
                                    src="tts", sys=k, turn=s.turn, seg=s.seg, t=self.clock()))

    def mic_signal(self):
        """Alınan audio çerçevelerinden mikrofon sinyali (eksik çerçeve sıfır) + eksik çerçeve sayısı (bellekteki kip; Sim, sınama)."""
        if not self.mic: return np.zeros(0, np.int16), 0
        n = max(self.mic) + FRAME; y = np.zeros(n, np.int16); miss = 0
        for a0 in range(0, n, FRAME):
            p = self.mic.get(a0)
            if p is None: miss += 1
            else: y[a0:a0 + len(p) // 2] = np.frombuffer(p, np.int16)
        return y, miss

    def summary(self):
        r = self.router
        return {"state0": self.s0.to_dict(), "state_final": self.inbox.state.to_dict(), "inbox_n": self.inbox.n,
                "inv_viol": dict(self.inv.viol), "inv_ex": self.inv.ex, "router_counts": dict(r.counts), "n_ticks": self.n_ticks,
                "step_err": self.step_err, "router_errors": dict(r.errors), "router_err_ex": r.err_ex, "turn_rejected": dict(r.turn_rejected),
                "hellos": self.hellos, "reconnects": self.reconnects}


class MicSink:
    """Alınan audio çerçevelerini sırayla diske (wav) yazar; boşluk (kayıp çerçeve) sıfırla dolar ve sayılır, geride kalan sayılır.
    Bellek oturum boyuyla büyümez (görev E bulgusu: self.mic sözlüğü ~32 KB/s büyüyordu)."""

    def __init__(self, path):
        self.path = path; self.w = wave.open(path, "wb"); self.w.setnchannels(1); self.w.setsampwidth(2); self.w.setframerate(SR)
        self.next = 0; self.frames = 0; self.missing = 0; self.behind = 0; self.resets = 0

    def write(self, a0, pcm):
        if a0 < self.next: self.behind += 1; return
        if a0 > self.next:
            gap = a0 - self.next; self.w.writeframes(bytes(2 * gap)); self.missing += -(-gap // FRAME)
        self.w.writeframes(pcm); self.next = a0 + len(pcm) // 2; self.frames += 1

    def reset(self):
        """Yeniden bağlanma: yeni istemci a = 0'dan başlar; dosya kapatılır, ikinci parça ayrı dosyaya."""
        self.close(); self.resets += 1; base, ext = os.path.splitext(self.path)
        self.w = wave.open(f"{base}.r{self.resets}{ext}", "wb"); self.w.setnchannels(1); self.w.setsampwidth(2); self.w.setframerate(SR)
        self.next = 0

    def close(self):
        try: self.w.close()
        except Exception: pass



# ---------------------------------------------------------------- S2: senaryo dosyası ve çok senaryolu istemci
PROFILE_CLIENT = {"s0a": dict(play_wait_ms=0, guard=True, dec_wait_ms=None),
                  "t0": dict(play_wait_ms=3000, guard=False, dec_wait_ms=3300),         # PLAN §2.3: bekleme 3.000 [tahmin]; ⚠ koruma kapalı
                  "kayit": dict(play_wait_ms=3000, guard=False, dec_wait_ms=3300),
                  "s3": dict(play_wait_ms=3000, guard=False, dec_wait_ms=3300),
                  "s4": dict(play_wait_ms=3000, guard=True, dec_wait_ms=3300, early=True),
                  "s5": dict(play_wait_ms=3000, guard=True, dec_wait_ms=3300, early=True),
                  "s6": dict(play_wait_ms=3000, guard=True, dec_wait_ms=3300, early=True, barge=True)}       # S5: istemci s4 ile aynı (PLAN §1)      # S4: koruma ve erken duraklatma açık         # S3: T0 ile kıyas için aynı (⚠ koruma kapalı)      # kayıt: söz alma yok; kuyruk son flush'lar için


def sess_name(sid):
    """Senaryo kimliği → oturum adı ve dizin adı (S0a biçimi: 'fl_test-12')."""
    return str(sid).replace(":", "-").replace("/", "_")
