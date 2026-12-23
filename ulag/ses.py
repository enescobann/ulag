"""ulag/ses.py — çekirdek ses yolu (S10 kod ayrımı, 28 Kas 2026; önceden ulag_duzenek/filemic.py içindeydi, kod değişmedi).

  SR / BLOCK / FRAME             16 kHz, 10 ms blok (160 örnek), 20 ms audio çerçevesi (320 örnek)
  load_wav / write_wav           16 kHz int16 mono G/Ç
  Player                         çıkış zaman çizgisi (tutma, örnek hizalı çalma, başlama koruması, kısma/duraklatma); canlı istemci
                                 (ulag.client) ve dosya mikrofonu düzeneği (ulag_duzenek.filemic) aynı sınıfı kullanır
  ClientDSP                      blok → StreamVAD → vad olayları + 20 ms audio olayları
Ayrıntılı davranış notları ulag_duzenek/filemic.py başlığında (tarihçe). torch içe aktarmaz.
"""
import threading, time, wave
import numpy as np
from . import events as E

SR = 16000; BLOCK = 160; FRAME = 320


# ---------------------------------------------------------------- G/Ç
def load_wav(path):
    with wave.open(path, "rb") as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1: raise ValueError(f"{path}: 16 bit mono bekleniyor")
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).copy(), w.getframerate()


def write_wav(path, x, sr=SR):
    x = np.asarray(x)
    if x.dtype != np.int16: x = np.clip(np.round(x * 32767), -32768, 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(x.tobytes())


# ---------------------------------------------------------------- çıkış zaman çizgisi
class Player:
    """İş parçacığı güvenli: hold/play/cancel ağ iş parçacığından, render ses iş parçacığından. emit(ev) olayları yollar (playback_pos,
    local); olaylar kilit DIŞINDA yayımlanır. Konum olayları: başlangıçta state='play' (o = ilk örnek), çalarken her pos_every örnekte
    bir 'play' (o = çizilen sınır), bitişte state='idle' (o = son sesli örnekten sonraki indeks). body.o_played = zarf o'su (aynı zaman
    çizgisi). Tamamlanan ya da iptal edilen sys'in sesi bırakılır (sunucu tamamlanmış sys'i yeniden çalmaz; reddedilen tutulur).
    S2 eklemeleri (PLAN §2.3; hepsi seçenekle, varsayılanlar S0a davranışını bire bir korur):
      play_wait (örnek): > 0 ise sesi henüz tutulmayan sys için gelen play 'bekleyen' çizelgeye girer; ilk parça gelince
          max(o_target, sıradaki blok)'ta başlar. play'in alındığı sınırdan play_wait örnek içinde parça gelmezse bugünkü gibi
          local{refuse, unknown_sys}. 0 = S0a (hemen refuse).
      son parça (hold(..., last=)): bir sys'in herhangi bir parçası last alanıyla (True/False) geldiyse o sys 'son parçayı bilen' kipe
          geçer: tampon boşalınca çalma bitmez, ALTTAN TAŞMA sayılır (log: underruns = [[başlangıç örneği, süre örnek], ...]) ve
          idle yalnız last=True parçası da çalınıp bitince gelir (o = son sesli örnekten sonraki indeks; son parça boş geldiyse taşmanın
          başı, beklenen süre tail_wait). last alanı hiç gelmeyen sys'te S0a davranışı (tampon boşalınca idle).
      guard=None: başlama koruması kapalı (T0 profili; ⚠ sözü kesme, PLAN §2.0 a).
    S4 eklemeleri (18 Kas; seçenekle, varsayılanda yol aynı):
      early (çağrılabilir → bool, istemci VAD'ı konuşmada mı): play'in E_ms'i boyunca (o − o_start < E) VAD konuşmadaysa çalan öğe
          10 ms (RAMP) rampayla duraklatılır, local{pause, early, a, o = o_from (pcm konumu)} ve playback_pos{pause} gider (G11, seviye
          tetikli: başlarken VAD zaten etkinse ilk blokta). resume(sys, o_from): rampayla o_from'dan sürer (G13b).
      cancel(sys, keep=True): çalma durur, tutulan ses KORUNUR (G13a); sonraki play baştan çalar.
      log satırı ayrıca: o_play_rx (play alındığında sıradaki örnek), o_rx0 (ilk parça alındığında sıradaki örnek; PLAN §1.4 T_çıkış'ın
          o_rx'i), rx = [[parça, alındığı sınır, örnek sayısı, last], ...].
    S6 eklemeleri (22 Kas; MIMARI §4.6 G15–G17, §4.9; seçenekle, varsayılanda yol aynı):
      barge (çağrılabilir → (VAD konuşmada mı, o bölütün a_est başı)): erken pencereden sonra (o − o_start ≥ E) VAD başında çalan öğe
          10 ms rampayla duck_db'ye (−12 dB) kısılır, local{duck, vad} (G15). Kısıkken bölütün sesli süresi (a_now − a_est başı) ≥ T_stop
          olunca rampayla duraklatılır, local{pause, t_stop, o = o_from} (G17). Bölüt T_stop'tan kısa biterse yerelde geri açılmaz:
          sunucunun unduck / cancel'ı beklenir, UNDUCK_TO (450 ms) içinde gelmezse istemci kendisi açar, local{unduck, timeout} (G16).
          Aynı bölütte yeniden kısma yok (sunucu açtıysa ya da duraklatıldıysa).
      unduck(sys): rampayla 0 dB. resume (S4) sesi de açar."""

    RAMP = 160                                     # 10 ms (S4 erken duraklatma / devam rampası; S6 kısma rampası)
    UNDUCK_TO = 7200                               # S6 G16: yerel geri açma zaman aşımı 450 ms

    def __init__(self, emit=None, guard=None, pos_every=800, a_of=None, play_wait=0, early=None, barge=None):
        self.emit, self.guard, self.pos_every = emit, guard, pos_every
        self.early = early
        self.barge = barge
        self.a_of = a_of or (lambda: None)         # olay zarfının a'sı (son işlenen mikrofon örneği)
        self.play_wait = int(play_wait)
        self.held = {}; self.sched = []; self.active = []; self.pending = {}; self.o_next = 0
        self.starts = []                           # S6 (88 tepkili enjeksiyon): başlayan öğeler sırayla [(sys, o_start)]
        self.lock = threading.Lock(); self.log = []
        self.stats = {"late": 0, "refused": 0, "unknown_sys": 0, "played": 0, "cancelled": 0, "appended_while_active": 0,
                      "pending": 0, "pending_expired": 0, "underrun": 0, "underrun_smp": 0, "early_pause": 0, "resume": 0, "kept": 0,
                      "duck": 0, "t_stop_pause": 0, "unduck_srv": 0, "unduck_timeout": 0}

    def hold(self, sys, chunk, pcm, last=None):
        """Parça ekle: sys başına bitişik tampon burada (ağ iş parçacığında) kurulur; render yalnız dilimler. last: audio_out.last
        (None = alan yok, S0a)."""
        x = np.frombuffer(pcm, np.int16)
        with self.lock: h = self.held.get(sys)
        if h is None: buf, offs, rx = x, [(chunk, 0)], []
        else: buf, offs, rx = np.concatenate([h["pcm"], x]), h["chunks"] + [(chunk, len(h["pcm"]))], h["rx"]
        with self.lock:
            aware = (h is not None and h["aware"]) or last is not None
            last_rx = (h is not None and h["last_rx"]) or bool(last)
            rx = rx + [[int(chunk), int(self.o_next), int(len(x)), last]]
            self.held[sys] = {"pcm": buf, "chunks": offs, "aware": aware, "last_rx": last_rx, "rx": rx}
            for it in self.active:
                if it["sys"] == sys:
                    it.update(pcm=buf, chunks=offs, aware=aware, last_rx=last_rx, rx=rx); self.stats["appended_while_active"] += 1
            it = self.pending.pop(sys, None)
            if it is not None:                      # bekleyen play: ilk parça geldi → çizelgeye (render max(o_target, o)'da başlatır)
                it.update(o_rx0=int(self.o_next), wait_smp=int(self.o_next - it["o_play_rx"])); self.sched.append(it)

    def play(self, sys, o_target, E_ms=0, T_stop_ms=0, duck_db=-12.0):
        """play iletisi. Döner: gevşeklik (o_target − sıradaki çizilecek örnek; <0 geç); sys tutulmuyorsa: play_wait > 0 ise bekleyen
        çizelgeye girer (gevşeklik döner), değilse None + local{refuse, unknown_sys}."""
        with self.lock:
            slack = o_target - self.o_next
            if sys not in self.held:
                if self.play_wait > 0:
                    self.pending[sys] = {"sys": sys, "o_target": o_target, "slack": slack, "late": slack < 0, "o_play_rx": int(self.o_next),
                                         "deadline": int(self.o_next + self.play_wait), "pending": True, "E": int(round(E_ms * 16)) if self.early else 0,
                                         **self._barge_cfg(E_ms, T_stop_ms, duck_db)}
                    self.stats["pending"] += 1
                    return slack
                self.stats["unknown_sys"] += 1; ev = self._local_refuse(sys, o_target, "unknown_sys")
            else:
                h = self.held[sys]
                self.sched.append({"sys": sys, "o_target": o_target, "slack": slack, "late": slack < 0, "o_play_rx": int(self.o_next),
                                   "o_rx0": int(h["rx"][0][1]) if h.get("rx") else None, "E": int(round(E_ms * 16)) if self.early else 0,
                                   **self._barge_cfg(E_ms, T_stop_ms, duck_db)})
                return slack
        self._send([ev]); return None

    def _barge_cfg(self, E_ms, T_stop_ms, duck_db):
        """S6: play'in policy'sinden kısma / T_stop ayarı (barge kapalıyken boş: öğe sözlüğü eskisiyle aynı)."""
        if self.barge is None or not T_stop_ms: return {}
        return {"Eb": int(round(E_ms * 16)), "T": int(round(T_stop_ms * 16)), "gd": float(10 ** (duck_db / 20))}

    def resume(self, sys, o_from):
        """S4 G13b: duraklatılmış öğe o_from'dan (pcm konumu) rampayla sürer. Duraklatılmış öğe yoksa yok sayılır. S6 (G20 / G22): ses de açılır."""
        with self.lock:
            for it in self.active:
                if it["sys"] == sys and it.get("paused"):
                    it["done"] = int(max(0, min(o_from, len(it["pcm"])))); it["paused"] = False; it["ramp_in"] = self.RAMP
                    it.setdefault("resumes", []).append([int(self.o_next), int(o_from)]); self.stats["resume"] += 1
                    if it.get("ducked"):
                        it["ducked"] = False; it["g"] = it["g_tgt"] = 1.0; it["seg_done"] = it.get("seg"); it.pop("ud_dl", None)

    def unduck(self, sys):
        """S6 (G16 / G19): sunucu kararı, rampayla 0 dB. Aynı VAD bölütünde yeniden kısma yok."""
        with self.lock:
            for it in self.active:
                if it["sys"] == sys and it.get("ducked"):
                    it["ducked"] = False; it["g_tgt"] = 1.0; it["seg_done"] = it.get("seg"); it.pop("ud_dl", None)
                    it.setdefault("unducks", []).append([int(self.o_next), "srv"]); self.stats["unduck_srv"] += 1

    def cancel(self, sys, keep=False):
        """Tutulan ya da çalan sesi at (§2.3 cancel). Çalıyorsa o anki sınırda idle bildirilir. keep (S4 G13a): tutulan ses korunur."""
        out = []
        with self.lock:
            self.sched = [q for q in self.sched if q["sys"] != sys]
            pend = self.pending.pop(sys, None)
            if pend is not None: pend["cancelled"] = True; self.log.append(pend)
            for it in [q for q in self.active if q["sys"] == sys]:
                self.active.remove(it); it["o_end"] = self.o_next; it["cancelled"] = True; it.pop("pcm", None)
                if it.get("ur") is not None: it["ur_open"] = [it["ur"], self.o_next - it["ur"]]
                self.log.append(it); out.append(self._pos_ev(it, "idle", self.o_next))
            had = (self.held.get(sys) is not None) if keep else (self.held.pop(sys, None) is not None)
            if keep: self.stats["kept"] += 1
            elif had or out or pend is not None: self.stats["cancelled"] += 1
        self._send(out)

    def busy(self):
        with self.lock: return bool(self.sched or self.active or self.pending)

    def _send(self, evs):
        if self.emit is not None:
            for ev in evs: self.emit(ev)

    def _local_refuse(self, sys, o, reason):
        if self.emit is None: return None
        return E.make("local", {"kind": "refuse", "reason": reason, "sys": sys, "a": self.a_of(), "o": o}, a=self.a_of(), o=o, sys=sys)

    def _pos_ev(self, it, state, o):
        if self.emit is None: return None
        ch = it.get("chunks") or [(0, 0)]; k = max(0, min(it["done"], len(it.get("pcm", ())) - 1)) if state != "idle" else None
        c = ch[-1][0] if k is None else next(c for c, off in reversed(ch) if off <= k)
        body = {"sys": it["sys"], "chunk": c, "o_played": o, "dac_t": None, "state": state}
        if state != "idle": body["o_item"] = int(it["done"])            # S6 defter v1 (23 Kas): öğe içi konum
        return E.make("playback_pos", body,
                      a=self.a_of(), o=o, sys=it["sys"])

    def _gain(self, it, m):
        """S6: öğenin kazancı (m örnek). 1,0'da ve hedefte None (eski tamsayı yolu birebir); değişirken örnek başına 1 / RAMP adımla."""
        g0 = it.get("g", 1.0); gt = it.get("g_tgt", 1.0)
        if g0 == gt: return None if g0 == 1.0 else g0
        d = 1.0 / self.RAMP; v = g0 + np.sign(gt - g0) * d * np.arange(1, m + 1)
        v = np.minimum(v, gt) if gt > g0 else np.maximum(v, gt); it["g"] = float(v[-1])
        return v

    def _barge_step(self, it, o, k0, pend):
        """S6 G15 / G17 / G16 (istemci yarısı), kilit altında, çalan (duraklatılmamış) öğe için, erken pencereden sonra."""
        sp, a0 = self.barge(); a_now = self.a_of()
        if sp and a0 is not None and a0 != it.get("seg_done"):
            if not it.get("ducked"):                      # G15: kıs
                it["ducked"] = True; it["g_tgt"] = it["gd"]; it["seg"] = a0; it.pop("ud_dl", None); self.stats["duck"] += 1
                it.setdefault("ducks", []).append([int(o), int(a0)])
                if self.emit is not None:
                    pend.append(E.make("local", {"kind": "duck", "reason": "vad", "sys": it["sys"], "a": a_now, "o": int(o)}, a=a_now, o=int(o), sys=it["sys"]))
                pend.append(self._pos_ev(it, "duck", o)); return
            if it.get("seg") != a0: it["seg"] = a0; it.pop("ud_dl", None)          # kısıkken yeni bölüt
            else: it.pop("ud_dl", None)
            if a_now is not None and a_now - a0 >= it["T"]:                          # G17: sesli süre ≥ T_stop → duraklat
                it["ramp_out"] = self.RAMP; o_from = min(len(it["pcm"]), k0 + self.RAMP); it["seg_done"] = a0; self.stats["t_stop_pause"] += 1
                it.setdefault("pauses", []).append([int(o), int(o_from), "t_stop"])
                if self.emit is not None:
                    pend.append(E.make("local", {"kind": "pause", "reason": "t_stop", "sys": it["sys"], "a": a_now, "o": int(o_from)},
                                       a=a_now, o=int(o), sys=it["sys"]))
                pend.append(self._pos_ev(it, "pause", o))
        elif it.get("ducked") and not sp:                # G16: bölüt kısa bitti; sunucuyu bekle, 450 ms'de kendin aç
            dl = it.setdefault("ud_dl", o + self.UNDUCK_TO)
            if o >= dl:
                it["ducked"] = False; it["g_tgt"] = 1.0; it["seg_done"] = it.get("seg"); it.pop("ud_dl", None); self.stats["unduck_timeout"] += 1
                it.setdefault("unducks", []).append([int(o), "timeout"])
                if self.emit is not None:
                    pend.append(E.make("local", {"kind": "unduck", "reason": "timeout", "sys": it["sys"], "a": a_now, "o": int(o)}, a=a_now, o=int(o), sys=it["sys"]))

    def render(self, o, n):
        """Çıkış örnekleri [o, o + n) (int16). Ardışık çağrılmalı (o = o_next)."""
        out = np.zeros(n, np.int32); pend = []
        with self.lock:
            assert o == self.o_next, (o, self.o_next)
            for k in [k for k, q in self.pending.items() if q["deadline"] <= o]:     # bekleyen play'in süresi doldu: S0a'daki gibi refuse
                q = self.pending.pop(k); q["expired"] = True; self.log.append(q)
                self.stats["pending_expired"] += 1; self.stats["unknown_sys"] += 1
                pend.append(self._local_refuse(q["sys"], q["o_target"], "unknown_sys"))
            for it in [q for q in self.sched if max(q["o_target"], o) < o + n]:
                self.sched.remove(it)
                if self.guard is not None and self.guard():
                    self.stats["refused"] += 1; it["refused"] = True; self.log.append(it)
                    pend.append(self._local_refuse(it["sys"], it["o_target"], "guard")); continue
                h = self.held[it["sys"]]
                it.update(o_start=max(it["o_target"], o), pcm=h["pcm"], chunks=h["chunks"], aware=h["aware"], last_rx=h["last_rx"],
                          rx=h["rx"], done=0, next_pos=self.pos_every, ur=None, underruns=[])
                self.stats["late"] += it["late"]; self.stats["played"] += 1; self.starts.append((it["sys"], int(it["o_start"])))
                self.active.append(it); pend.append(self._pos_ev(it, "play", it["o_start"]))
            for it in list(self.active):
                if it.get("paused"): continue                # S4: duraklatılmış öğe çıkış vermez
                i0 = max(it["o_start"], o) - o; k0 = it["done"]; m = max(0, min(n - i0, len(it["pcm"]) - k0))
                if (self.early is not None and it.get("E") and it.get("ramp_out") is None and o + i0 - it["o_start"] < it["E"]
                        and self.early()):                   # S4 G11: erken pencerede kullanıcı sesi → yerel duraklatma (rampa)
                    it["ramp_out"] = self.RAMP; o_from = min(len(it["pcm"]), k0 + self.RAMP); self.stats["early_pause"] += 1
                    it.setdefault("pauses", []).append([int(o + i0), int(o_from)])
                    pend.append(E.make("local", {"kind": "pause", "reason": "early", "sys": it["sys"], "a": self.a_of(), "o": int(o_from)},
                                       a=self.a_of(), o=int(o + i0), sys=it["sys"]) if self.emit is not None else None)
                    pend.append(self._pos_ev(it, "pause", o + i0))
                if it.get("T") and it.get("ramp_out") is None and o + i0 - it["o_start"] >= it["Eb"]:
                    self._barge_step(it, o + i0, k0, pend)
                if it.get("ramp_out") is not None and m > 0:
                    mr = min(m, it["ramp_out"]); g = np.linspace(it["ramp_out"] / self.RAMP, (it["ramp_out"] - mr) / self.RAMP, mr, endpoint=False)
                    g = g * it.get("g", 1.0)                 # S6: kısıkken duraklatma rampası kısık sesten iner
                    out[i0:i0 + mr] += (it["pcm"][k0:k0 + mr] * g).astype(np.int32); it["done"] += mr; it["ramp_out"] -= mr
                    if it["ramp_out"] <= 0: it["ramp_out"] = None; it["paused"] = True
                    continue
                if it.get("ramp_in") and m > 0:
                    mr = min(m, it["ramp_in"]); g = np.linspace((self.RAMP - it["ramp_in"]) / self.RAMP, (self.RAMP - it["ramp_in"] + mr) / self.RAMP, mr, endpoint=False)
                    out[i0:i0 + mr] += (it["pcm"][k0:k0 + mr] * g).astype(np.int32); it["done"] += mr; it["ramp_in"] -= mr
                    i0 += mr; k0 = it["done"]; m -= mr
                if m > 0:
                    if it["ur"] is not None:              # alttan taşmadan dönüş: süre = dönüş örneği − taşma başı
                        d = o + i0 - it["ur"]; it["underruns"].append([int(it["ur"]), int(d)])
                        self.stats["underrun"] += 1; self.stats["underrun_smp"] += int(d); it["ur"] = None
                    gv = self._gain(it, m)
                    if gv is None: out[i0:i0 + m] += it["pcm"][k0:k0 + m]
                    else: out[i0:i0 + m] += (it["pcm"][k0:k0 + m] * gv).astype(np.int32)
                    it["done"] += m
                if it["done"] >= len(it["pcm"]):
                    if it["aware"] and not it["last_rx"]:   # tampon bitti ama son parça gelmedi: alttan taşma (çalma sürer, sessiz)
                        if it["ur"] is None: it["ur"] = o + i0 + m
                        continue
                    if it["ur"] is not None: it["o_end"] = int(it["ur"]); it["tail_wait"] = int(o - it["ur"])   # son parça boş geldi
                    else: it["o_end"] = o + i0 + m        # S0a'da o_start + len(pcm) ile aynı (taşma yoksa)
                    self.active.remove(it); pend.append(self._pos_ev(it, "idle", it["o_end"]))
                    del it["pcm"]; self.held.pop(it["sys"], None); self.log.append(it)
                elif it["done"] >= it["next_pos"]:
                    it["next_pos"] += self.pos_every; pend.append(self._pos_ev(it, "play", o + n))
            self.o_next = o + n
        self._send([e for e in pend if e is not None])
        return np.clip(out, -32768, 32767).astype(np.int16)


# ---------------------------------------------------------------- istemci DSP yolu
class ClientDSP:
    """Blok → StreamVAD → vad olayları; 20 ms'lik audio çerçeveleri. send(ev) beklemez (bus.BusClient.send)."""

    def __init__(self, send, vad, frame=FRAME):
        self.send, self.vad, self.frame = send, vad, frame
        self.buf = []; self.nbuf = 0; self.a0 = 0; self.a = 0; self.vad_log = []; self.frames = 0

    def block(self, j, a, x):
        assert a == self.a, (a, self.a)
        for e in self.vad.feed(x):
            body = {"ev": e["ev"], "a_est": int(e["a_est"]), "p": float(e["p"]), "voiced_ms": int(e["voiced_ms"])}
            self.vad_log.append({**body, "a_det": int(e["a_det"])})
            self.send(E.make("vad", body, a=int(e["a_det"])))
        self.buf.append(x); self.nbuf += len(x); self.a = a + len(x)
        while self.nbuf >= self.frame:
            b = np.concatenate(self.buf); fr, rest = b[:self.frame], b[self.frame:]
            self.send(E.make("audio", {"a0": self.a0, "n": self.frame, "pcm": fr.astype(np.int16).tobytes()}, a=self.a0))
            self.a0 += self.frame; self.frames += 1; self.buf = [rest] if len(rest) else []; self.nbuf = len(rest)
