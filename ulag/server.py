"""ulag/server.py — P2 sunucu (MIMARI §2.2; PLAN S2 §2.1, §2.0 c/e). Çok oturumlu: bir senaryo = bir oturum (S0a oturum dizini biçimi),
modeller süreç başına bir kez yüklenir.

İçerik (S1 76 c3 düzeninin ürünleşmiş hâli; 76'nın kendisi S1 kanıtı olarak değişmedi, parçalar kopyalanıp uyarlandı):
  kulak iş parçacığı (EarWorker; ulag_duzenek.ear.Ear la3 fp32 L18 + prob, BOŞTA ≥2 s tam sıfırlama, hızlı klon) — ses ve VAD aynı kuyrukta;
      sessizlikte her la3 sınırında flush (s ∈ [150, 3.000] ms; sistem konuşurken ve söz alındıktan sonra o sessizlikte flush yok).
      Oturum başında kulak sıfırlanır (a = 0'dan yeni akış, kelime indeksi 0; Ear.reset() eski akışın ızgarasında kaldığı için
      kullanılmaz: _ear_session_reset).
  yol verme kancası (YieldGate; S2 kararı, varsayılan açık: yield_ms 30, kritik komut fork_decode): 76'nın EarStream.feed sınıf
      yamasının yerine kulağın KENDİ örneğinde _step (ana akış parçası) ve flush (klon) sarılır; bekleme mantığı 76 _patch_yield ile
      aynı: her feed'den önce açık kritik komut varsa en çok yield_ms beklenir, aynı kritik bölüm (ep) için yeniden beklenmez, ısınmada
      yol verilmez; kayıt (k, ana akış mı, başlangıç ns, bekleme ms). Bekleme step_ms'e (ve flush ms'ine) dahil yazılır (76 ile aynı,
      kulak gecikmesi dürüst). Sayaç yürütücü kritik komutu gönderince açılır, o komutun brain_out'u (ERR dahil) gelince kapanır;
      beyin bağlantısı koparsa sıfırlanır. Meşgul bekleme yok (threading.Condition); sanal saat sınaması için clock/sleep verilebilir.
  asyncio döngüsü: bus (BusServer), 32 ms tik (oturumlar arasında sürer), oturum başına TurnHost(turn.step) + Inv + kayıt,
      komut yürütücüsü (brain_cmd → P3; tts_req → TTS işçisi; TTS sonucu → tts_chunk (sıra yöneticisine) + audio_out (istemciye),
      tts_req.last → tts_chunk.last ve audio_out.last), bayat çıktı (önceki oturumun beyin / TTS sonucu) oturum adından ayrılıp sayılır.
  Piper TTSWorker (E 8–11, arena küçültme varsayılan, R1 çıkışı 16 kHz; --mock'ta MockTTS: tam --mock_tts_ms + bilinen baş sessizliği).
Profiller: t0 (T0, PLAN §2.2 G6t), kayit (sinyal kaydı, G6s), s0a (S0a sahte bip; kulak ve beyin yüklenmez, bilinen cevap için).
Sıra yöneticisi: çekirdek ajanının turn.step'i (turn.policy_for(profil, sys_text=istem); T0/kayıt satırları PLAN §2.2) + turn.Inv;
  oturum başına yeni TurnHost (durum oturuma özgü; G0 link{client, up}'ta rebuild).
Kayıtlar (oturum dizini): events.jsonl (audio hariç), session.json, mic.wav, rx.jsonl (P2'nin istemci + beyin + düzenek olaylarını
  alış satırları [src, type, n, t_send, t_rx, a]), ticks.jsonl (PLAN §1.4: tik başına planlanan an, gerçek an, tik olayı t'si, a_now,
  a_now'ı belirleyen çerçevenin a'sı, gönderim ve alış damgası, tik işi). P2 düzeyinde (--out): p2.json, ear_rows.jsonl (kulak parça ve
  flush satırları), tts_rows.jsonl (istek başına kuyruk_ms = submit → sentez başı, sentez ms, ses ms, baş sessizliği), p2.ready.
CLI: python -m ulag.server --sock S --out DIR --profile t0 --n_sessions N [--mock] [--no_warmup] ...  (ulag/run.py başlatır)
"""
import argparse, asyncio, collections, copy, hashlib, json, os, queue, sys, threading, time, traceback
import numpy as np
from . import events as E, turn as T
from . import oturum as FS
from . import sistem as SI
from .bus import BusServer

SR = 16000; MS = 16; TICK_NS = 32_000_000
FLUSH_MAX_MS = 3000; S_MIN_MS = 150
MAX_REPLY = 160; FIRST_TOK = 6; SPEAK_TOK = 8; REBUILD_AT = 2000
from . import ayar as _ayar
PROBE = _ayar.gelistirme("PROBE")                                  # Nemotron kulağının L18 probu (MVP'de yok; geliştirme)
P_CPUS = set(range(0, 8))
WARM_TEXTS = {2: "Merhaba efendim.", 4: "Size nasıl yardımcı olayım?", 8: "Bugün hava çok güzel, dışarı çıkalım mı acaba?",
              16: "Yarın sabah erkenden yola çıkarsak bence öğlene kadar köye varırız ve akşam yemeğine de yetişiriz herhalde."}


def mono(): return SI.simdi_ns()


def psleep(ms):
    """Kesin bekleme (sahte bileşenler, bilinen cevap): ms − 1,5'e kadar uyku, kalanı perf_counter döngüsü."""
    end = time.perf_counter() + ms / 1000
    if ms > 2.0: time.sleep((ms - 1.5) / 1000)
    while time.perf_counter() < end: time.sleep(0)      # GIL'i bırakarak (bus yazıcısı aç kalmasın)


def jdump(obj, path):
    with open(path, "w", encoding="utf-8") as f: json.dump(obj, f, ensure_ascii=False, default=lambda v: v.item() if hasattr(v, "item") else str(v))


def sys_prompt(hafiza=True, araclar=True):
    """S2 sesli asistan istemi: SYS_VOICE_V2 (metin ajanı ekler) varsa o, yoksa S1'in SYS_VOICE'u. (ad, metin, sha256[:16])."""
    from . import paket as _P
    pk = _P.aktif()
    if pk: ist = pk.sistem_istemi; nm, txt = ist["ad"], ist["metin"]                    # S10a: paketin istemi
    else:
        from . import brain as B
        nm = "SYS_VOICE_V2" if hasattr(B, "SYS_VOICE_V2") else "SYS_VOICE"
        txt = getattr(B, nm)
    by = os.environ.get("ULAG_HAFIZA_BLOK_YOLU")                     # hafıza M2 (23 Ara; run.py --hafiza_blok, varsayılan kapalı)
    if hafiza and by and os.path.exists(by):
        blk = open(by, encoding="utf-8").read().strip()
        if blk: nm, txt = nm + "+hafiza", txt + "\n\n" + blk
    ay = os.environ.get("ULAG_ARACLAR_YOLU")                         # S9 araç çağırma (23 Ara; Asistan(araclar=...), run.py --araclar)
    if araclar and ay and os.path.exists(ay):
        from . import arac as A
        tanim, _ = A.zaman_tanimlari(A.yukle(ay))
        if tanim: nm, txt = nm + "+arac", A.sistem_istemi(txt, tanim)
    if pk and txt == pk.sistem_istemi["metin"]: return nm, txt, pk.sistem_istemi["sha256"]
    return nm, txt, hashlib.sha256(txt.encode()).hexdigest()[:16]


# ===================================================================================================  yol verme kancası
class YieldGate:
    """76 _patch_yield'in bekleme mantığı, açık çağrılı. open()/close() yürütücü (döngü iş parçacığı), wait() kulak iş parçacığı.
    clock (ns) ve sleep verilirse sanal saatle yoklamalı bekler (76 ile aynı 0,3 ms adım; sınama), yoksa Condition.wait."""

    def __init__(self, ms, clock=None, sleep=None, poll_s=0.0003):
        self.lim = int(round(ms * 1e6)); self.n = 0; self.ep = 0; self.done_ep = -1; self.rec = []
        self.clock = clock or mono; self.sleep = sleep; self.poll_s = poll_s; self.cv = threading.Condition(); self.enabled = True
        self.hold_until = 0; self.rec_pre = []; self.n_hold = 0; self.n_release = 0     # --yield_pre (17 Kas): öngörülü bekletme

    def hold(self, until_ns):
        """--yield_pre: kulak until_ns'e (ya da release'e) kadar yeni iş BAŞLATMAZ (karar decode'u + ilk parça; P2 tikinden)."""
        with self.cv: self.hold_until = int(until_ns); self.n_hold += 1; self.cv.notify_all()

    def release(self):
        with self.cv:
            if self.hold_until: self.n_release += 1
            self.hold_until = 0; self.cv.notify_all()

    def held(self): return self.hold_until > 0 and self.clock() < self.hold_until

    def open(self):
        with self.cv: self.n += 1; self.ep += 1

    def close(self):
        with self.cv:
            self.n = max(0, self.n - 1); self.cv.notify_all()

    def reset(self):
        with self.cv: self.n = 0; self.cv.notify_all()

    def wait(self, k, main):
        """Feed'den önce. Döner: bekleme ms (bekleme yoksa 0.0)."""
        if not self.enabled: return 0.0
        if self.held():                                             # --yield_pre: hold süresi tavan; release ya da süre dolunca biter
            t = self.clock()
            if self.sleep is not None:
                while self.held(): self.sleep(self.poll_s)
            else:
                with self.cv:
                    while self.held(): self.cv.wait(max(self.hold_until - self.clock(), 0) / 1e9)
            self.done_ep = self.ep                                  # hold içinde açılıp kapanan kritik komutlar için yeniden beklenmez
            w = (self.clock() - t) / 1e6; self.rec_pre.append((k, main, t, w))
            return w
        if self.lim <= 0: return 0.0
        if not (self.n > 0 and self.ep != self.done_ep): return 0.0
        t = self.clock(); end = t + self.lim
        if self.sleep is not None:
            while self.n > 0 and self.clock() < end: self.sleep(self.poll_s)
        else:
            with self.cv:
                while self.n > 0:
                    rem = end - self.clock()
                    if rem <= 0: break
                    self.cv.wait(rem / 1e9)
        self.done_ep = self.ep                                      # bekleme sırasında açılan kritik komut için yeniden beklenmez
        w = (self.clock() - t) / 1e6; self.rec.append((k, main, t, w))
        return w


def install_gate(ear, gate):
    """Gerçek kulağın ÖRNEĞİNDE _step ve flush'ı sar (sınıf ve modül değişmez; ısınmadan sonra çağrılır). k: 76 ile aynı (ana akışta
    üretilecek parçanın k'si, klonda son parçanın k'si = ear.k − 1). Bekleme ms'i step_ms'e / flush ms'ine eklenir (76: bekleme feed'in
    içinde, ölçülen bölgede)."""
    o_step, o_flush = ear._step, ear.flush
    def _step(j, mel, a_need, mel_dt):
        w = gate.wait(ear.k, True); r = o_step(j, mel, a_need, mel_dt)
        if w and r is not None and r.get("asr_chunk"): r["asr_chunk"]["step_ms"] = round(r["asr_chunk"]["step_ms"] + w, 3); r["diag"]["yield_ms"] = w
        return r
    def flush(kind="boundary", seg=None, half=False):
        w = gate.wait(ear.k - 1, False); r = o_flush(kind, seg, half=half)
        if w and r.get("ear_flush"): r["ear_flush"]["ms"] = round(r["ear_flush"]["ms"] + w, 3); r["diag"]["yield_ms"] = w
        return r
    ear._step = _step; ear.flush = flush


def _ear_session_reset(ear):
    """Yeni oturum: a = 0'dan yeni akış, kelime indeksi 0, yaşam döngüsü temiz (Ear.reset() eski akışın ızgarasından devam ettiği için
    çok oturumda kullanılmaz). Gerçek Ear ve MockEar2 için."""
    if hasattr(ear, "session_reset"): return ear.session_reset()
    ear.a_in = 0; ear._new_stream(0, n_final=0); ear.wm.last_w = ""; ear.k = 0; ear.n_words = 0
    ear.speaking = False; ear.last_vad_end = None; ear.speech_since_reset = False


class MockEar2:
    """76 MockEar'ın uyarlaması (bilinen cevaplı, CPU): parça sınırları gerçek kulakla aynı formülde (ilk 4.040, sonra 5.120 örnek); her
    parçada tam step_ms uyur; VAD konuşmadayken parça başına bir kelime üretir; flush ~18,6 ms (klon 0,6 + sıfır parça 18). Yol verme
    kancası bu sınıfta doğrudan çağrılır (gate)."""

    def __init__(self, step_ms=20.0, gate=None):
        self.step_ms, self.gate = step_ms, gate; self.session_reset(); self.n_resets = 0

    def session_reset(self):
        self.a_in = 0; self.j = 0; self.k = 0; self.speaking = False; self.n_final = 0; self.pending = None; self.last_end = None

    def _need(self, j): return 4040 + 5120 * j

    def on_vad(self, ev, a_est):
        self.speaking = ev == "start"
        if ev == "end": self.last_end = a_est

    def warmup(self): return 0.0

    def push(self, pcm, a0=None):
        x = np.asarray(pcm); self.a_in = max(self.a_in, (a0 or 0) + len(x)); out = []
        while self.a_in >= self._need(self.j):
            w = self.gate.wait(self.k, True) if self.gate is not None else 0.0
            t = time.perf_counter(); psleep(self.step_ms); step = 1000 * (time.perf_counter() - t) + w
            wf = []
            if self.speaking:
                if self.pending is not None: wf.append([self.n_final, self.pending]); self.n_final += 1
                self.pending = f"kelime{self.n_final}"
            body = {"k": self.k, "a_end": self._need(self.j), "tokens_new": [], "words_final": wf, "partial": self.pending or "",
                    "step_ms": round(step, 3)}
            out.append({"asr_chunk": body, "probe": {"k": self.k, "p": 0.5, "layer": 18}, "diag": {"j": self.j, "mel_ms": 0.0, "yield_ms": w}})
            self.j += 1; self.k += 1
        return out

    def flush(self, kind="boundary", seg=None, half=False):
        w = self.gate.wait(self.k - 1, False) if self.gate is not None else 0.0
        t0 = time.perf_counter(); psleep(0.6); t1 = time.perf_counter(); psleep(18.0); t2 = time.perf_counter()
        words = [[self.n_final, (self.pending or "son") + "."]] if self.pending else []
        return {"ear_flush": {"k": max(0, self.k - 1), "kind": kind, "words": words, "punct": "." if words else "", "voiced_no_token_ms": 0.0,
                              "clone_ms": round(1000 * (t1 - t0), 3), "ms": round(1000 * (t2 - t1) + w, 3)}, "diag": {"ok": True, "yield_ms": w}}

    def state(self): return {"k": self.k, "n_words": self.n_final}


class EarWorker(threading.Thread):
    """Kulak iş parçacığı (76 EarWorker'ın uyarlaması): ses ve VAD aynı kuyrukta (geliş sırası); karar anı flush'ı sınırdan hemen sonra
    bu iş parçacığında. Öğeler oturum kimliği taşır; eski oturumun öğesi atlanır (sayılır). ('reset', sid) yeni oturumu başlatır;
    ('mark', fn) kuyruğun o noktaya kadar işlendiğini bildirir (oturum kapanışı)."""

    def __init__(self, make_ear, post, warm, gate=None, ara_ms=0, restart_ms=0):
        super().__init__(name="ear", daemon=True)
        self.restart_ms = int(restart_ms or 0)    # S6: KISIK'a girişte akışı bölüt başından bu kadar önceden yeniden kur (0 = kapalı)
        self.make_ear, self.post, self.warm, self.gate = make_ear, post, warm, gate
        self.ara_ms = int(ara_ms or 0); self.ara_done = -1; self.bnd_done = -1   # S3b: sessizliğin ara_ms'sinde bir ara flush (0 = kapalı)
        self.q = queue.SimpleQueue(); self.ready = threading.Event(); self.err = None; self.ear = None; self.sid = None
        self.speaking = False; self.seg_start = None; self.sil = None; self.sil_id = 0; self.taken = -1; self.sys_speaking = False
        self.barge = False                        # S6: sıra KISIK / DURAKLADI-GEÇ'te (araya girme bölütü sonunda hemen vad_end flush'ı)
        self.warm_ms = None; self.n_items = 0; self.n_stale = 0; self.tid = None; self.gate_installed = False
        self.err_items = collections.Counter()    # duzeltme_s2 (B5): oturum başına işlenirken istisna veren öğe sayısı (yutulmasın)

    def run(self):
        self.tid = threading.get_native_id()
        try:
            self.ear = self.make_ear()
            self.warm_ms = self.ear.warmup() if self.warm else 0.0
            if self.gate is not None and not isinstance(self.ear, MockEar2) and getattr(self.ear, "gpu", True): install_gate(self.ear, self.gate)   # ısınmadan sonra; işlemci kulağına yol verme yok
            self.gate_installed = self.gate is not None
        except Exception:
            self.err = traceback.format_exc(); self.ready.set(); return
        self.ready.set()
        while True:
            it = self.q.get()
            if it is None: break
            try: self._item(it)
            except Exception:
                self.err = (self.err or "") + traceback.format_exc()[-2000:]
                self.err_items[it[1] if len(it) > 1 and isinstance(it[1], str) else "?"] += 1

    def _item(self, it):
        kind = it[0]
        if kind == "mark": it[1](); return
        if kind == "reset":
            self.sid = it[1]; _ear_session_reset(self.ear)
            self.speaking = False; self.seg_start = None; self.sil = None; self.sil_id = 0; self.taken = -1; self.sys_speaking = False
            self.ara_done = -1; self.bnd_done = -1; self.barge = False
            return
        if it[1] != self.sid: self.n_stale += 1; return
        if kind == "restart":                     # S6 G15 sonrası (Session._on_ts): taze akış, bölüt başı − restart_ms ön payı
            if not hasattr(self.ear, "restart") or self.seg_start is None: return
            t0 = mono(); d = self.ear.restart(self.seg_start - self.restart_ms * MS); t1 = mono(); self.n_items += 1
            self.post([{"restart": dict(d, seg_start=int(self.seg_start), wall_ms=(t1 - t0) / 1e6), "meta": {"t0": t0, "t1": t1}}], it[1])
            return
        if kind == "vad":
            _, sid, ev, a_est = it
            self.ear.on_vad(ev, a_est)
            if ev == "start": self.speaking = True; self.seg_start = a_est; self.sil = None
            else:
                self.speaking = False; self.sil_id += 1
                self.sil = (self.sil_id, self.seg_start if self.seg_start is not None else max(0, a_est - SR), a_est)
                if self.barge:                    # S6 G16 / G20: araya girme bölütü bitti → hemen flush (la3 / parça sınırını beklemez)
                    tf0 = mono(); fl = self.ear.flush("vad_end", seg=(self.sil[1], self.sil[2])); tf1 = mono()
                    fl.update(wall_ms=(tf1 - tf0) / 1e6, sil_id=self.sil[0], s_ms=0.0, t_done=tf1, a=int(a_est))
                    self.n_items += 1
                    self.post([{"ara": True, "vad_end": True, "flush": fl, "meta": {"t_send": None, "t_rx": None, "t0": tf0, "t1": tf1, "t2": mono()}}], sid)
            return
        _, sid, a0, pcm, t_send, t_rx = it
        t0 = mono(); outs = self.ear.push(np.frombuffer(pcm, np.int16), a0); t1 = mono()
        res = []
        for o in outs:
            ac = o.get("asr_chunk"); fl = None
            if (ac is not None and "reset" not in o and self.sil is not None and not self.speaking and self.taken != self.sil[0]
                    and not self.sys_speaking):
                s = ac["a_end"] - self.sil[2]
                if S_MIN_MS * MS <= s <= FLUSH_MAX_MS * MS:
                    tf0 = mono(); fl = self.ear.flush("boundary", seg=(self.sil[1], self.sil[2])); tf1 = mono()
                    fl.update(wall_ms=(tf1 - tf0) / 1e6, sil_id=self.sil[0], s_ms=s / MS, t_done=tf1); self.bnd_done = self.sil[0]
            o["flush"] = fl
            o["meta"] = {"t_send": t_send, "t_rx": t_rx, "t0": t0, "t1": t1, "t2": mono()}
            res.append(o)
        # S3b (MIMARI §7 S3): sessizliğin ara_ms'sinde, bu sessizlikte sınır flush'ı henüz yoksa, parça fazından bağımsız ara flush
        # (klon + yarım parça + sıfır parça; doğruluğu scripts/s3b_araflush.py: 128 ms → söz sonu %96,3, cümle ortası %90,5).
        if (self.ara_ms and self.sil is not None and not self.speaking and not self.sys_speaking and self.taken != self.sil[0]
                and self.ara_done != self.sil[0] and self.bnd_done != self.sil[0]):
            a_now = getattr(self.ear, "a_in", None); s = (a_now - self.sil[2]) if a_now is not None else None
            if s is not None and self.ara_ms * MS <= s <= FLUSH_MAX_MS * MS:
                tf0 = mono(); fl = self.ear.flush("mid", seg=(self.sil[1], self.sil[2]), half=True); tf1 = mono()
                fl.update(wall_ms=(tf1 - tf0) / 1e6, sil_id=self.sil[0], s_ms=s / MS, t_done=tf1, a=int(a_now)); self.ara_done = self.sil[0]
                res.append({"ara": True, "flush": fl, "meta": {"t_send": t_send, "t_rx": t_rx, "t0": t0, "t1": t1, "t2": mono()}})
        if not res: return
        self.n_items += len(res)
        self.post(res, sid)


# ===================================================================================================  TTS
class MockTTS:
    """Sahte Piper (düzenek, 87 validate): her istek tam ms uyur (+ isteğe bağlı parça gecikmesi), ses = lead_ms sıfır + kosinüs ton
    (ilk sesli örnek tam lead'de; genlik 0,3), süre kelime / 2,06 s, 16 kHz. delay_chunk = {parça no: ek ms} (çalma sürekliliği sınaması).
    TTSWorker ile aynı arayüz: q'ya istek, on_chunk(req, out) TTS iş parçacığında."""

    def __init__(self, on_chunk, ms=80.0, lead_ms=50.0, out_sr=SR, delay_chunk=None, wps=2.06, ton=True):
        self.on_chunk, self.ms, self.lead_ms, self.sr, self.delay, self.wps = on_chunk, ms, lead_ms, out_sr, delay_chunk or {}, wps
        self.ton = ton                            # S11a tam metin kipi (--tts sessiz): ton yok, sıfır ses; kelimeler 'words'te (istemci yazar)
        self.q = queue.Queue(); self.aff_after = None; self.tts = None; self.th = threading.Thread(target=self._run, name="tts", daemon=True)

    def start(self): self.th.start(); return self

    def _run(self):
        while True:
            req = self.q.get()
            if req is None: break
            t_start = time.perf_counter(); d = self.ms + float(self.delay.get(req["chunk"], 0.0)); psleep(d)
            nw = len(req["text"].split()); n_lead = int(round(self.lead_ms * self.sr / 1000)); n = int(self.sr * nw / self.wps)
            if not self.ton: n = max(n, self.sr // 100)       # sessiz kip: kelimesiz parça (ör. yalnız satır sonu) da ≥10 ms çalınır (çalma olayı gelsin)
            y = np.zeros(n_lead + n, np.int16)
            if n and self.ton: y[n_lead:] = np.round(0.3 * 32767 * np.cos(2 * np.pi * 440 * np.arange(n) / self.sr)).astype(np.int16)
            t_done = time.perf_counter()
            ws = req["text"].split()                  # kelime zamanları örnek cinsinden (Piper eklentisiyle aynı): eşit paylı
            wl = [] if self.ton or not ws else [(w, float(n_lead + n * i // len(ws)), float(n_lead + n * (i + 1) // len(ws))) for i, w in enumerate(ws)]
            out = {"pcm": y, "sr": self.sr, "text": req["text"], "spoken": req["text"], "words": wl, "n_out": int(len(y)),
                   "audio_ms": round(1000 * len(y) / self.sr, 1), "trim_ms": {}, "ms": {"total": 1000 * (t_done - t_start)},
                   "t_req": req["t"], "t_start": t_start, "kuyruk_ms": 1000 * (t_start - req["t"]), "t_done": t_done}
            try: self.on_chunk(req, out)
            except Exception: traceback.print_exc()

    def stop(self, timeout=5): self.q.put(None); self.th.join(timeout)


def _lead_smp(y, thr=327.67):
    """−40 dBFS (int16 tam ölçeğe göre; PLAN §1.2 o_on tanımı) aşan ilk örneğin indeksi (yoksa None)."""
    nz = np.flatnonzero(np.abs(np.asarray(y, np.int32)) > thr)
    return int(nz[0]) if len(nz) else None


# ===================================================================================================  oturum
class Session:
    def __init__(self, srv, hello):
        self.srv = srv; self.name = hello["sess"]; self.dir = os.path.join(srv.out, FS.sess_name(self.name)); os.makedirs(self.dir, exist_ok=True)
        self.t_hello = hello["t"]; self.cfg = (hello.get("body") or {}).get("cfg"); self.hello = hello.get("body")
        self.log = E.JsonlWriter(os.path.join(self.dir, "events.jsonl")); self.mic = FS.MicSink(os.path.join(self.dir, "mic.wav"))
        self.rxf = open(os.path.join(self.dir, "rx.jsonl"), "w", buffering=1, encoding="utf-8"); self.tkf = open(os.path.join(self.dir, "ticks.jsonl"), "w", buffering=1, encoding="utf-8")
        self.n_rx = 0; self.n_ticks = 0; self.tick_late = []; self.frame = None; self.closed = False; self.err = None
        self.tts_rows = []; self.n_stale_brain = 0; self.n_stale_tts = 0; self.words_while_speaking = 0; self.ear_chunks = 0; self.ear_flushes = 0
        self.n_pre = 0; self.n_pre_bosa = 0                                  # --yield_pre: bekletme sayısı, kararsız kalkan
        self.st = T.St.BOSTA; self.t_open = mono()
        pr = srv.profile; pol = srv.policy()
        self.host = FS.TurnHost(pol, self.log.write, to_client=lambda ev: srv.srv.send("client", ev), soon=srv.loop.call_soon,
                                mic_sink=self.mic, fake_tts=(pr == "s0a"))
        r = self.host.router
        if pr != "s0a":
            r.subscribe(["brain_cmd"], srv.exec_brain); r.subscribe(["tts_req"], srv.exec_tts)
        r.subscribe(["turn_state"], self._on_ts)

    def _on_ts(self, ev):
        """Kulağa sistem durumunu bildir: KONUŞ'ta flush yok ve söz alınan sessizlikte yeniden flush yok (76 ear_taken / ear_speak_end)."""
        to = ev["body"]["to"]; fr = ev["body"]["from"]; self.st = T.St(to); w = self.srv.ear_w
        if w is None: return
        spk = ("KONUS", "KISIK", "DURAKLADI_GEC")                 # S6: kısık / geç duraklamada da sistem sırada (sınır flush'ı yok)
        if to == "KONUS" and fr not in spk: w.taken = w.sil_id
        if to in spk: w.sys_speaking = True
        elif fr in spk: w.sys_speaking = False
        w.barge = to in ("KISIK", "DURAKLADI_GEC")
        if to == "KISIK" and fr == "KONUS" and w.restart_ms: w.q.put(("restart", self.name))
        elif (to == "DURAKLADI_ERKEN" and fr == "KONUS_ERKEN" and w.restart_ms and self.srv.profile == "s6"
              and getattr(self.srv.a, "ear_restart_erken", 1)): w.q.put(("restart", self.name))   # 23 Kas kararı 6: erken penceredeki duraklamada da

    def rx(self, ev, t_rx):
        self.rxf.write(json.dumps([ev["src"], ev["type"], ev["n"], ev["t"], t_rx, ev["a"]]) + "\n"); self.n_rx += 1

    def summary(self):
        lt = np.asarray(self.tick_late, float) / 1e6
        ew = self.srv.ear_w; n_ear_err = ew.err_items.get(self.name, 0) if ew is not None else 0
        err = self.err if not n_ear_err else (self.err or "") + f"kulak: {n_ear_err} öğe istisna verdi (ear_err, p2.json); "   # B5
        S = {"sess": self.name, "err": err, "ear_err_items": n_ear_err, **self.host.summary(), "hello": self.hello, "cfg": self.cfg, "code": code_hashes(),
             "profile": self.srv.profile, "turn_impl": self.srv.turn_impl, "prompt": {"name": self.srv.prompt[0], "sha16": self.srv.prompt[2]},
             "s1d_opts": self.srv.s1d_opts(), "mock": bool(self.srv.a.mock),
             "mic_frames": self.mic.frames, "mic_missing_frames": self.mic.missing, "mic_behind_frames": self.mic.behind,
             "jsonl_lines": self.log.n, "jsonl_skipped": dict(self.log.skipped),
             "tick_late_ms": {"n": int(len(lt)), **({"p50": float(np.percentile(lt, 50)), "p99": float(np.percentile(lt, 99)), "max": float(lt.max())} if len(lt) else {})},
             "rx": {"cols": ["src", "type", "n", "t_send", "t_rx", "a"], "file": "rx.jsonl", "n": self.n_rx},
             "ticks": {"file": "ticks.jsonl", "n": self.n_ticks,
                       "cols": "k, t_plan, t_act, t_ev (tik olayının zarf t'si), a_now, fr_a (a_now'ı belirleyen çerçevenin sonu), fr_t_send, fr_t_rx, work_ms"},
             "tts": self.tts_rows, "n_stale_brain": self.n_stale_brain, "n_stale_tts": self.n_stale_tts,
             "words_while_speaking": self.words_while_speaking, "ear_chunks": self.ear_chunks, "ear_flushes": self.ear_flushes,
             "ear_ara": getattr(self, "ear_ara", 0),
             "yield_pre": {"n_pre": self.n_pre, "n_bosa": self.n_pre_bosa} if self.srv.pre_on else None,
             "w_drop": getattr(self.host.inbox.state, "w_drop", None),                    # §2.0 f: KONUŞ'ta seq0'a yazılmayan kelime (turn)
             "chunker": T.chunker_cfg() if hasattr(T, "chunker_cfg") else None,            # 84: T0 yeniden kesiminin tts ayarı
             "wall_s": (mono() - self.t_open) / 1e9}
        return S

    def close(self):
        if self.closed: return
        self.closed = True
        try: jdump(self.summary(), os.path.join(self.dir, "session.json"))
        except Exception: self.srv.errors.append(traceback.format_exc()[-1500:])
        for f in (self.log, self.mic):
            try: f.close()
            except Exception: pass
        self.rxf.close(); self.tkf.close()


def code_hashes():
    d = os.path.dirname(os.path.abspath(__file__)); out = {}
    for m in ("turn.py", "events.py", "oturum.py", "ses.py", "fakesys.py", "filemic.py", "vad_ort.py", "server.py", "brain_p3.py", "tts.py", "ear.py", "brain.py"):
        try: out[m] = hashlib.sha256(open(os.path.join(d, m), "rb").read()).hexdigest()[:16]
        except OSError: out[m] = ""
    return out


# ===================================================================================================  sunucu
class Server:
    def __init__(self, a):
        self.a = a; self.profile = a.profile; self.out = a.out; os.makedirs(self.out, exist_ok=True)
        self.turn_impl = "turn.py"; self.prompt = sys_prompt() if self.profile != "s0a" else ("-", "", "")
        self.ear_w = None; self.tts_w = None; self.srv = None; self.loop = None; self.sess = None; self.n_done = 0
        self.errors = []; self.warm = {}; self.bq = collections.deque(); self.open1 = False; self.n_stale = collections.Counter()
        self.gate = YieldGate(a.yield_ms) if (a.yield_ms and self.profile != "s0a") else None
        self.pre_on = bool(getattr(a, "yield_pre", 0)) and self.gate is not None and self.profile == "t0"; self.pre_sys = None
        if getattr(a, "yield_pre", 0) and not self.pre_on: self.errors.append("yield_pre istendi ama etkin değil (yield_ms 0 ya da profil t0 değil)")
        self.yield_ops = set(x for x in (a.yield_ops or "").split(",") if x)
        self.earf = open(os.path.join(self.out, "ear_rows.jsonl"), "w", buffering=1, encoding="utf-8")
        self.ttsf = open(os.path.join(self.out, "tts_rows.jsonl"), "w", buffering=1, encoding="utf-8")
        self.warm_futs = collections.deque(); self.tick_late_all = []; self.hygiene = []
        self.t_hello = None; self.t_ready_ns = None       # bütünleştirme: RSS eğimi çapası (76 tanımı: ilk istemci hello'su; s2_izler bilgi)

    def policy(self):
        """Oturumun politikası: s0a → S0a sahte bip (W 700, o_lead 1024); t0 / kayit → turn.policy_for (çekirdek: W 600, o_lead 0, t0
        live_ms 4.000) + sys_text = sesli asistan istemi. --W / --o_lead açıkça verilirse onlar."""
        a = self.a; kw = {}
        if a.W is not None: kw.update(W_A=a.W, W_B=a.W, W_C=a.W)
        if a.o_lead is not None: kw["o_lead"] = a.o_lead
        if getattr(a, "merge_punct", 0) and self.profile != "s0a": kw["merge_punct"] = True   # seçenek (bütünleştirme); varsayılan kapalı
        if getattr(a, "ch1", None) and self.profile != "s0a": kw["ch1"] = int(a.ch1)      # S3 kapısı: ilk parça 2 / 4 kelime (varsayılan 2)
        ay = os.environ.get("ULAG_ARACLAR_YOLU")                          # S9: hızlı araçlar dolgusuz (23 Ara)
        if ay and os.path.exists(ay) and self.profile != "s0a":
            from . import arac as A
            hz = tuple(sorted(t["function"]["name"] for t in A.yukle(ay) if (t.get("ulag") or {}).get("hiz") == "hizli"))
            if hz: kw["arac_hizli"] = hz
        if self.profile == "s0a":
            kw.setdefault("W_A", 700); kw.setdefault("W_B", 700); kw.setdefault("W_C", 700); kw.setdefault("o_lead", 1024)
            return T.Policy(**kw)
        if getattr(self, "blok_tok", 0): kw["rebuild_at"] = REBUILD_AT + self.blok_tok   # hafıza bloğu geçmiş bütçesinden yemesin (23 Ara)
        return T.policy_for(self.profile, sys_text=self.prompt[1], **kw)

    def s1d_opts(self):
        TT = sys.modules.get("ulag.tts")
        return {"yield_ms": self.a.yield_ms if self.gate is not None else 0, "yield_ops": self.a.yield_ops, "piper_shrink": self.a.piper_shrink,
                "md_stars": bool(getattr(TT, "MD_STARS", None)) if TT else None, "s1_kipi": bool(getattr(TT, "S1_KIPI", None)) if TT else None,
                "yield_active": self.gate is not None, "out_sr": self.a.out_sr, "W_cli": self.a.W, "o_lead_cli": self.a.o_lead,
                "head_ms_first": getattr(self.a, "head_ms_first", None), "head_ms_next": getattr(self.a, "head_ms_next", None),
                "merge_punct": bool(getattr(self.a, "merge_punct", 0)), "piper_seed": getattr(self.a, "piper_seed", None),
                "ara_ms": getattr(self.a, "ara_ms", 0), "ear": getattr(self.a, "ear", "nemotron"), "ear_beam": getattr(self.a, "ear_beam", None), "ear_restart_ms": getattr(self.a, "ear_restart_ms", 0), "ear_restart_erken": getattr(self.a, "ear_restart_erken", 1), "ear_max_stream_s": getattr(self.a, "ear_max_stream_s", 600),
                "piper_opts": getattr(getattr(self.tts_w, "tts", None), "opts", None) or getattr(self.tts_w, "opts", None),
                "tts_kip": getattr(self.a, "tts", "ic")}

    # ---- bileşenler
    def make_ear(self):
        if self.a.mock: return MockEar2(step_ms=self.a.mock_ear_ms, gate=self.gate)
        if getattr(self.a, "ear", "nemotron") != "nemotron":       # S10f (28 Kas): seda yolunda torch yüklenmez (kurulumda torch gerekmez)       # kulak taraması canlı denemesi (22 Kas): işlemcide sherpa-onnx kulağı
            from . import ear_sherpa as ES
            return ES.SherpaEar(self.a.ear, threads=self.a.ear_threads, reset_idle_ms=2000, beam=getattr(self.a, "ear_beam", None),
                                max_stream_s=(getattr(self.a, "ear_max_stream_s", 600) or None))
        import torch
        torch.set_num_threads(1)
        from ulag_duzenek import ear as EA
        m = EA.EarModel(device="cuda")
        return EA.Ear(m, probe_path=PROBE, hidden_layer=18, clone_mode="fast", reset_idle_ms=2000)

    def _tts_cb(self, req, out):
        out["t_done_ns"] = mono()
        try: self.loop.call_soon_threadsafe(self._tts_done, req, out)
        except RuntimeError: pass

    def tts_put(self, sys_, chunk, text, last, sess, t_ev):
        if self.pre_on and chunk == 0 and self.gate.hold_until: self.gate.release()     # --yield_pre: ilk parça seslendirmeye gitti
        self.tts_w.q.put({"sys": int(sys_), "chunk": int(chunk), "text": text, "last": bool(last), "first": chunk == 0,
                          "t": time.perf_counter(), "t_ns": mono(), "sess": sess, "t_ev": t_ev})

    # ---- yürütücü
    def exec_brain(self, ev):
        b = ev["body"]; crit = self.gate is not None and b["op"] in self.yield_ops
        self.bq.append({"op": b["op"], "sess": ev["sess"], "crit": crit, "t": ev["t"]})
        if crit: self.gate.open()
        if b["op"] in ("fork", "fork_decode"): self.open1 = True
        elif b["op"] in ("drop", "commit"): self.open1 = False
        if self.srv is None or not self.srv.send("brain", ev): self.errors.append(f"beyin eşi yok: {b['op']}")

    def on_brain(self, ev, t_rx):
        s = self.sess; cur = s is not None and not s.closed and ev["sess"] == s.name
        if cur: s.rx(ev, t_rx)
        if ev["type"] == "brain_out":
            head = self.bq.popleft() if self.bq else None
            if head is not None:
                if head["crit"]: self.gate.close()
                if head["op"] != ev["body"]["op"]: self.errors.append(f"beyin sıra kayması: bekl {head['op']} geldi {ev['body']['op']}")
                if head["sess"] == "isinma" and self.warm_futs:
                    f = self.warm_futs.popleft()
                    if not f.done(): f.set_result(ev["body"])
                    return
            else: self.errors.append("beklenmeyen brain_out")
            if head is not None and head["sess"] in ("isinma", "hijyen"): self.n_stale[f"{head['sess']}_out"] += 1; return
            fe = ev["body"].get("first_tok")
            if isinstance(fe, str) and fe.startswith("ERR"): self.errors.append(f"P3 ERR: {fe[:200]}")
        if cur: s.host.router.dispatch(ev)
        elif ev["sess"] in ("isinma", "hijyen"): return
        else:
            self.n_stale[ev["type"]] += 1
            if s is not None and ev["sess"] == s.name: s.n_stale_brain += 1

    def exec_tts(self, ev):
        b = ev["body"]
        if self.tts_w is None: self.errors.append("TTS işçisi yok"); return
        self.tts_put(b["sys"], b["chunk"], b["text"], b.get("last", False), ev["sess"], ev["t"])

    def _tts_done(self, req, out):
        from .tts import event_bodies
        s = self.sess; cur = s is not None and not s.closed and req.get("sess") == s.name
        row = {"sess": req.get("sess"), "sys": req["sys"], "chunk": req["chunk"], "last": req["last"], "text": req["text"],
               "t_req_ns": req.get("t_ns"), "t_ev": req.get("t_ev"), "t_done_ns": out.get("t_done_ns"), "err": out.get("error"), "stale": not cur}
        if "error" not in out:
            ks = out.get("kuyruk_ms")
            if ks is None and out.get("_t_start_hat") is not None: ks = 1000 * (out["_t_start_hat"] - req["t"])
            ld = _lead_smp(out["pcm"])
            row.update(ms=out["ms"]["total"], kuyruk_ms=ks, kuyruk_src="tts.py" if "kuyruk_ms" in out else "server", n_out=int(out["n_out"]),
                       sr=int(out["sr"]), audio_ms=out.get("audio_ms"), spoken=out.get("spoken"), trim=out.get("trim_ms"),
                       lead_ms=None if ld is None else 1000 * ld / out["sr"], first_ms=1000 * (out["t_done"] - req["t"]))
        if cur and "error" not in out:
            tc, ao = event_bodies(req, out, hold=True); tc["last"] = bool(req["last"]); ao["last"] = bool(req["last"])
            e1 = E.make("tts_chunk", tc, src="tts", sys=req["sys"], turn=s.host.inbox.state.turn, seg=s.host.inbox.state.seg)
            s.host.router.dispatch(e1)
            e2 = E.make("audio_out", ao, src="tts", sys=req["sys"], turn=s.host.inbox.state.turn, seg=s.host.inbox.state.seg)
            s.host.router.dispatch(e2); row.update(t_tc=e1["t"], t_ao=e2["t"])
            s.tts_rows.append({k: v for k, v in row.items() if k not in ("text", "spoken")})
        elif not cur:
            self.n_stale["tts"] += 1
            if s is not None and req.get("sess") == s.name: s.n_stale_tts += 1
        elif cur: s.err = (s.err or "") + f"tts hata: {out.get('error')}; "
        self.ttsf.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

    # ---- kulak çıktıları (döngüde)
    def on_ear(self, res, sid):
        s = self.sess
        if s is None or s.closed or sid != s.name: self.n_stale["ear"] += len(res); return
        for o in res:
            if o.get("restart") is not None:                          # S6: kulak akışı araya girme başında tazelendi
                r = o["restart"]; s.ear_restarts = getattr(s, "ear_restarts", 0) + 1
                self.earf.write(json.dumps({"sess": sid, "restart": True, **r}, ensure_ascii=False) + "\n")
                if not r.get("ok"): self.errors.append(f"kulak restart: {r.get('err')}")
                continue
            if o.get("ara"):                                          # S3b ara flush'ı (asr_chunk'sız)
                fl = o["flush"]; ef = fl.get("ear_flush")
                self.earf.write(json.dumps({"sess": sid, "flush": True, "kind": "vad_end" if o.get("vad_end") else "mid", "k": ef["k"] if ef else None, "sil_id": fl["sil_id"],
                                            "s_ms": fl["s_ms"], "wall_ms": fl["wall_ms"], "clone_ms": ef["clone_ms"] if ef else None,
                                            "ms": ef["ms"] if ef else None, "yield_ms": (fl.get("diag") or {}).get("yield_ms", 0.0),
                                            "ok": (fl.get("diag") or {}).get("ok"), "half": (fl.get("diag") or {}).get("half"),
                                            "n_words": len(ef["words"]) if ef else None, "t_done": fl["t_done"]}) + "\n")
                s.ear_flushes += 1; s.ear_ara = getattr(s, "ear_ara", 0) + 1
                if ef is not None: s.host.router.dispatch(E.make("ear_flush", ef, src="ear", a=fl["a"]))
                continue
            ac = o.get("asr_chunk")
            if ac is None: self.errors.append(f"kulak: {o.get('diag')}"); continue
            m = o["meta"]; d = o.get("diag") or {}
            row = {"sess": sid, "k": ac["k"], "a_end": ac["a_end"], "step": ac["step_ms"], "yield_ms": d.get("yield_ms", 0.0), "reset": "reset" in o,
                   "t_send": m["t_send"], "t_rx": m["t_rx"], "t0": m["t0"], "t1": m["t1"], "t2": m["t2"], "t_loop": mono(), "n_wf": len(ac["words_final"])}
            if d.get("tazele"): row["tazele"] = d["tazele"]        # S7 (24 Kas): 10 dk'lık akış tazelemesi kayda
            self.earf.write(json.dumps(row) + "\n"); s.ear_chunks += 1
            if s.st == T.St.KONUS: s.words_while_speaking += len(ac["words_final"])
            s.host.router.dispatch(E.make("asr_chunk", ac, src="ear", a=ac["a_end"]))
            if o.get("probe"): s.host.router.dispatch(E.make("probe", o["probe"], src="ear", a=ac["a_end"]))
            fl = o.get("flush")
            if fl is not None:
                ef = fl.get("ear_flush")
                self.earf.write(json.dumps({"sess": sid, "flush": True, "k": ac["k"], "sil_id": fl["sil_id"], "s_ms": fl["s_ms"], "wall_ms": fl["wall_ms"],
                                            "clone_ms": ef["clone_ms"] if ef else None, "ms": ef["ms"] if ef else None,
                                            "yield_ms": (fl.get("diag") or {}).get("yield_ms", 0.0), "ok": (fl.get("diag") or {}).get("ok"),
                                            "n_words": len(ef["words"]) if ef else None, "t_done": fl["t_done"]}) + "\n")
                s.ear_flushes += 1
                if ef is not None: s.host.router.dispatch(E.make("ear_flush", ef, src="ear", a=ac["a_end"]))

    # ---- bus
    def on_event(self, peer, ev):
        t_rx = mono()
        try:
            if peer == "brain": self.on_brain(ev, t_rx); return
            typ = ev["type"]
            if typ == "hello": self._open_session(ev)
            s = self.sess
            if s is None or s.closed: self.n_stale[f"client_{typ}"] += 1; return
            if typ == "audio":
                b = ev["body"]; s.frame = (b["a0"] + b["n"], ev["t"], t_rx)
                if self.ear_w is not None: self.ear_w.q.put(("audio", s.name, b["a0"], b["pcm"], ev["t"], t_rx))
            else:
                s.rx(ev, t_rx)
                if typ == "vad" and self.ear_w is not None: self.ear_w.q.put(("vad", s.name, ev["body"]["ev"], ev["body"]["a_est"]))
            s.host.on_client(ev)
        except Exception as e:
            self.errors.append(traceback.format_exc()[-1500:])
            if self.sess is not None and not self.sess.closed: self.sess.host.fault(ev, e, "on_event")

    def _open_session(self, hello):
        if self.sess is not None and not self.sess.closed:
            self.errors.append(f"önceki oturum kapanmadan hello: {self.sess.name}"); self.sess.close()
        E.set_session(hello["sess"])
        if self.t_hello is None: self.t_hello = hello["t"]          # ilk istemci hello'su (CLOCK_MONOTONIC ns; sampler'la aynı saat)
        if self.tts_w is not None:                                  # önceki oturumdan kuyrukta kalan TTS istekleri bayat: at
            while True:
                try: r = self.tts_w.q.get_nowait()
                except queue.Empty: break
                if r is None: self.tts_w.q.put(None); break
                self.n_stale["tts_dropped_queued"] += 1
            if hasattr(self.tts_w, "bosalt"): self.tts_w.bosalt()     # S10b: eklentide bekleyen istekler (sayısı eklentide; bayat sonuçlar zaten ayrılıyor)
        self.sess = Session(self, hello)
        if self.ear_w is not None: self.ear_w.q.put(("reset", self.sess.name))

    def on_close(self, peer, reason):
        if peer == "client":
            s = self.sess
            if s is None or s.closed: return
            try: s.host.link("client", "down", reason)
            except Exception: self.errors.append(traceback.format_exc()[-800:])
            asyncio.ensure_future(self._finish_session(s))
        elif peer == "brain" and not self.done.is_set():
            self.errors.append(f"beyin bağlantısı koptu: {reason}")
            if self.gate is not None: self.gate.reset()
            self.brain_gone.set()

    async def _finish_session(self, s):
        """Oturum kapanışı: kulak kuyruğu o noktaya kadar işlensin (en çok 5 s), açık çatal kaldıysa yürütücü P3'e drop yollar (hijyen;
        oturum kaydına girmez), sonra session.json."""
        if self.ear_w is not None:
            fut = self.loop.create_future()
            self.ear_w.q.put(("mark", lambda: self.loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result(True))))
            try: await asyncio.wait_for(fut, 5.0)
            except asyncio.TimeoutError: self.errors.append(f"{s.name}: kulak kuyruğu 5 s'de boşalmadı")
        await asyncio.sleep(0.05)
        if self.open1 and self.profile != "s0a":
            ev = E.make("brain_cmd", {"op": "drop", "seq": 1, "n_tok": 0, "logit_pos": None}, src="turn", sess="hijyen")
            self.bq.append({"op": "drop", "sess": "hijyen", "crit": False, "t": ev["t"]}); self.open1 = False
            self.srv.send("brain", ev); self.hygiene.append({"after": s.name, "op": "drop"})
        s.close(); self.n_done += 1
        if self.a.n_sessions and self.n_done >= self.a.n_sessions: self.done.set()

    # ---- tik
    async def ticker(self):
        t_next = mono(); k = 0
        while not self.done.is_set():
            t_next += TICK_NS; dt = t_next - mono()
            if dt > 0: await asyncio.sleep(dt / 1e9)
            if self.done.is_set(): break
            now = mono(); late = now - t_next; self.tick_late_all.append(late / 1e6); k += 1
            s = self.sess
            if s is None or s.closed or s.host.frontier is None: continue
            try: ev = s.host.tick()
            except Exception as e: s.host.fault(None, e, "tick"); ev = None
            if self.pre_on and ev is not None: self._yield_pre(s, ev)
            w = (mono() - now) / 1e6; s.tick_late.append(late); s.n_ticks += 1; fr = s.frame or (None, None, None)
            s.tkf.write(json.dumps([k, t_next, now, ev["t"] if ev else None, ev["body"]["a_now"] if ev else None, fr[0], fr[1], fr[2], round(w, 4)]) + "\n")

    def _yield_pre(self, s, ev):
        """--yield_pre (S1-2 araştırması, 17 Kas; 21 Kas'tan beri t0'da varsayılan açık): bir sonraki tikte T0 kararı geliyorsa (turn.t0_take_due, a_now +
        ufuk) kulak, karar decode'u ve ilk parça bitene dek (ilk tts_req; en çok yield_pre_ms) yeni iş başlatmaz. Karar gelmeyen tikte
        bekletme kalkar. T0'da sistem konuşurken kulak çıktısı seq0'a yazılmaz (§2.0 f); bekletme T0 cevabına bedel getirmez."""
        st = s.host.inbox.state
        try: due = T.t0_take_due(st, ev["body"]["a_now"] + self.a.yield_pre_hor)
        except Exception: self.errors.append("yield_pre: " + traceback.format_exc()[-500:]); due = False
        if due:
            if not self.gate.held(): s.n_pre += 1
            self.gate.hold(mono() + int(self.a.yield_pre_ms * 1e6)); self.pre_sys = st.sys_next
        elif self.gate.hold_until and st.st != T.St.KONUS:
            self.gate.release(); s.n_pre_bosa += 1

    # ---- ısınma
    async def bcmd(self, body, timeout=120):
        b = {"n_tok": body.get("max_tok", 0) if body["op"] == "gen" else 0, "logit_pos": None, **body}
        ev = E.make("brain_cmd", b, src="turn", sess="isinma"); fut = self.loop.create_future(); self.warm_futs.append(fut)
        self.bq.append({"op": b["op"], "sess": "isinma", "crit": False, "t": ev["t"]})
        if b["op"] in ("fork", "fork_decode"): self.open1 = True
        elif b["op"] in ("drop", "commit", "rebuild"): self.open1 = False if b["op"] != "rebuild" else self.open1
        self.srv.send("brain", ev)
        return await asyncio.wait_for(fut, timeout)

    async def warm_turn(self):
        """Bus üzerinden P3'le tek sentetik tam sıra (76 warm_turn ile aynı desen); seq0 sonunda yalnız sistem istemi."""
        from .brain import pre, POST
        S = self.prompt[1]; t0 = time.perf_counter(); steps = []
        for body in ({"op": "append", "seq": 0, "text": pre(S) + "merhaba bugün hava"}, {"op": "fork_decode", "seq": 1, "parts": [" nasıl olacak", "?", POST]},
                     {"op": "gen", "seq": 1, "max_tok": 4, "new": True}, {"op": "drop", "seq": 1}, {"op": "append", "seq": 0, "text": " yarın sabah"},
                     {"op": "fork_decode", "seq": 1, "parts": [" erkenden", ".", POST]}, {"op": "gen", "seq": 1, "max_tok": FIRST_TOK, "new": True},
                     {"op": "gen", "seq": 1, "max_tok": SPEAK_TOK, "new": False}, {"op": "commit", "seq": 0, "text": " erkenden.", "heard": 4},
                     {"op": "rebuild", "seq": 0, "text": pre(S)}):
            ts = time.perf_counter(); b = await self.bcmd(body)
            steps.append({"op": body["op"], "ms": 1000 * (time.perf_counter() - ts), "brain_ms": b["ms"], "err": str(b.get("first_tok")).startswith("ERR"),
                          "n_tok": b.get("n_tok")})
        return {"ms": 1000 * (time.perf_counter() - t0), "steps": steps}

    async def main(self):
        a = self.a; self.loop = asyncio.get_running_loop(); self.done = asyncio.Event(); self.brain_gone = asyncio.Event()
        brain_up = asyncio.Event(); E.set_session("p2-acilis"); warm = not a.no_warmup; t_all = time.perf_counter()
        if self.profile != "s0a":
            t = time.perf_counter()
        if self.profile != "s0a" and getattr(a, "ear", "seda") == "yok":    # S11a tam metin kipi: kulak yok (mikrofon da yok)
            self.warm["ear_load_and_warm_s"] = 0.0; self.warm["ear_warm_ms"] = None
        elif self.profile != "s0a":
            self.ear_w = EarWorker(self.make_ear, lambda res, sid: self.loop.call_soon_threadsafe(self.on_ear, res, sid), warm, gate=self.gate,
                                   ara_ms=getattr(self.a, "ara_ms", 0) if self.profile != "s0a" else 0,
                                   restart_ms=getattr(self.a, "ear_restart_ms", 0))
            self.ear_w.start(); await self.loop.run_in_executor(None, self.ear_w.ready.wait)
            if self.ear_w.err: raise RuntimeError("kulak açılamadı:\n" + self.ear_w.err)
            self.warm["ear_load_and_warm_s"] = time.perf_counter() - t; self.warm["ear_warm_ms"] = self.ear_w.warm_ms
        if self.profile != "s0a":
            t = time.perf_counter()
            if getattr(a, "tts", "") == "sessiz":                # S11a tam metin kipi: anlık, sessiz sahte seslendirici (kelimeler words'te)
                self.tts_w = MockTTS(self._tts_cb, ms=0.0, lead_ms=0.0, out_sr=a.out_sr, wps=200.0, ton=False).start()
            elif a.mock:
                dl = {int(k): float(v) for k, v in (x.split(":") for x in a.mock_tts_delay.split(",") if x)} if a.mock_tts_delay else {}
                self.tts_w = MockTTS(self._tts_cb, ms=a.mock_tts_ms, lead_ms=a.mock_tts_lead_ms, out_sr=a.out_sr, delay_chunk=dl).start()
            else:
                from . import tts as TT
                if a.piper_seed is not None and a.piper_seed >= 0:   # duzeltme_s2 (B6): ORT rastgele çekirdekleri oturum KURULURKEN tohumlanır;
                    import onnxruntime as ort                       # bu yüzden PiperTTS'ten önce (Adım0 yöntemi; süreç içi sonradan tohum etkisiz)
                    ort.set_seed(int(a.piper_seed))
                hk = {k: getattr(a, k) for k in ("head_ms_first", "head_ms_next") if getattr(a, k, None) is not None}   # §3.4 kırpma (varsayılan kapalı)
                if a.tts == "eklenti":                             # S10b: Piper ayrı süreçte (ulag_piper); motor bu süreçte yüklenmez
                    from .tts_eklenti import EklentiTTS
                    ay = dict(arena_shrink=bool(a.piper_shrink), out_sr=a.out_sr, seed=a.piper_seed, **hk)
                    self.tts_w = EklentiTTS(self._tts_cb, ayar=ay, log=os.path.join(self.out, "tts_eklenti.log")).start()
                else:
                    self.tts_w = TT.TTSWorker(self._tts_cb, warm=False, arena_shrink=bool(a.piper_shrink), out_sr=a.out_sr, **hk).start()
                if self.tts_w.tts is not None:                     # kuyruk_ms tts.py'de yoksa sentez başını burada damgala (örnek düzeyi)
                    o_syn = self.tts_w.tts.synth
                    def synth(*k, **kw):
                        t_s = time.perf_counter(); r = o_syn(*k, **kw); r["_t_start_hat"] = t_s; return r
                    self.tts_w.tts.synth = synth
            self.warm["tts_load_s"] = time.perf_counter() - t
            # duzeltme_s2 (B8): TTS iş parçacığının (ve ORT iş parçacıklarının) maskesi kayda (76 warm['tts_thread_affinity'] gibi)
            self.warm["tts_thread_affinity"] = getattr(self.tts_w, "aff_after", None); self.warm["p2_mask"] = SI.cekirdekler()
            if warm:
                ws = {}
                for nw, txt in WARM_TEXTS.items():
                    fut = self.loop.create_future(); cb0 = self.tts_w.on_chunk
                    self.tts_w.on_chunk = lambda req, out, fut=fut: self.loop.call_soon_threadsafe(lambda: fut.done() or fut.set_result(out))
                    self.tts_put(0, 0, txt, True, "isinma", None)
                    o = await asyncio.wait_for(fut, 60); ws[nw] = {"ms": round(o["ms"]["total"], 2)}; self.tts_w.on_chunk = cb0
                self.warm["piper_warm"] = ws
        self.srv = await BusServer(a.sock, self.on_event, on_peer=lambda p: brain_up.set() if p == "brain" else None, on_close=self.on_close).start()
        open(os.path.join(self.out, "p2.listening"), "w", encoding="utf-8").write(str(os.getpid()))
        if self.profile != "s0a":
            await asyncio.wait_for(brain_up.wait(), 600)
            if warm: self.warm["bus_turn"] = await self.warm_turn()
            else:
                from .brain import pre
                await self.bcmd({"op": "rebuild", "seq": 0, "text": pre(self.prompt[1])})
        if self.profile != "s0a" and ("+hafiza" in self.prompt[0] or "+arac" in self.prompt[0]):   # araç bloğu da (S9, 23 Ara)      # hafıza bloğunun belirteç boyu: G25 eşiği (2.000) sistem istemini
            from .brain import pre                                            # de sayıyor; blok eşiği doldurunca her sıra boşa rebuild oluyordu
            base = sys_prompt(hafiza=False, araclar=False)[1]                                # (hiz_olc K2: 40 sırada 18, sıra başı ~0,9 s). Blok kapalıyken bu yol yok.
            n0 = (await self.bcmd({"op": "rebuild", "seq": 0, "text": pre(base)}))["n_tok"]     # ~50 ms; seq0 oturum açılışında (G0) zaten
            st = (self.warm.get("bus_turn") or {}).get("steps") or []                         # tam istemle yeniden kurulur
            n1 = st[-1]["n_tok"] if st and st[-1]["op"] == "rebuild" and st[-1].get("n_tok") else \
                (await self.bcmd({"op": "rebuild", "seq": 0, "text": pre(self.prompt[1])}))["n_tok"]
            self.blok_tok = max(0, n1 - n0); self.warm["blok_tok"] = self.blok_tok
        self.warm["total_s"] = time.perf_counter() - t_all
        tk = asyncio.create_task(self.ticker())
        self.t_ready_ns = mono(); open(os.path.join(self.out, "p2.ready"), "w", encoding="utf-8").write(str(os.getpid()))
        done_t = asyncio.create_task(self.done.wait()); gone_t = asyncio.create_task(self.brain_gone.wait())
        await asyncio.wait([done_t, gone_t], return_when=asyncio.FIRST_COMPLETED)
        self.done.set(); tk.cancel()
        try:                                                          # B8: koşu sonunda maskeler hâlâ tutuyor mu
            from .tts import thread_affinities; self.aff_end = thread_affinities()
        except Exception as e: self.aff_end = repr(e)
        if self.ear_w is not None and self.ear_w.err and not any(str(x).startswith("kulak iş parçacığı") for x in self.errors):
            self.errors.append("kulak iş parçacığı istisnası (B5): " + self.ear_w.err[-1500:])
        if self.sess is not None and not self.sess.closed: self.sess.err = (self.sess.err or "") + "sunucu kapanırken açıktı"; self.sess.close()
        if self.ear_w is not None:
            self.ear_w.q.put(None); await self.loop.run_in_executor(None, self.ear_w.join, 30)
        if self.tts_w is not None: self.tts_w.stop()
        await self.srv.close(); self.earf.close(); self.ttsf.close()
        lt = np.asarray(self.tick_late_all, float)
        jdump({"profile": self.profile, "turn_impl": self.turn_impl, "prompt": {"name": self.prompt[0], "sha16": self.prompt[2]}, "mock": a.mock,
               "argv": sys.argv, "pid": os.getpid(), "t_hello": self.t_hello, "t_ready_ns": self.t_ready_ns,
               "warm": self.warm, "errors": self.errors[:100], "n_errors": len(self.errors),
               "n_sessions_done": self.n_done, "n_stale": dict(self.n_stale), "hygiene": self.hygiene, "s1d_opts": self.s1d_opts(),
               "ear_err": self.ear_w.err if self.ear_w else None, "ear_stale_items": self.ear_w.n_stale if self.ear_w else 0,
               "ear_err_items": dict(self.ear_w.err_items) if self.ear_w else {}, "thread_affinity_end": getattr(self, "aff_end", None),
               "ear_yield": list(self.gate.rec) if self.gate else [], "yield_hook": {"installed": bool(self.ear_w and self.ear_w.gate_installed),
               "ms": self.a.yield_ms, "ops": sorted(self.yield_ops), "n_open": self.gate.ep if self.gate else 0},
               "yield_pre": {"on": self.pre_on, "ms": getattr(self.a, "yield_pre_ms", None), "hor": getattr(self.a, "yield_pre_hor", None),
                             "n_hold": self.gate.n_hold if self.gate else 0, "n_release": self.gate.n_release if self.gate else 0,
                             "rec": list(self.gate.rec_pre) if self.gate else []}, "tick_late_ms": {"n": int(len(lt)), **({"p50": float(np.percentile(lt, 50)),
               "p99": float(np.percentile(lt, 99)), "max": float(lt.max())} if len(lt) else {})}, "code": code_hashes(),
               "bus": {p: (c.info() if c else None) for p, c in (("brain", self.srv.conn("brain")),)}}, os.path.join(self.out, "p2.json"))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--sock", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--profile", default="t0", choices=list(E.PROFILES)); ap.add_argument("--n_sessions", type=int, default=0)
    ap.add_argument("--W", type=int, default=None, help="söz alma eşiği ms (verilmezse profilin varsayılanı: t0/kayit 600, s0a 700)")
    ap.add_argument("--o_lead", type=int, default=None, help="play.o_target = a_now + o_lead (verilmezse profilin varsayılanı)")
    ap.add_argument("--mock", action="store_true"); ap.add_argument("--no_warmup", action="store_true")
    ap.add_argument("--ear", default="seda", choices=["nemotron", "seda", "mihuai", "yok"], help="kulak; 22 Kas kullanıcı kararı: varsayılan seda (işlemcide, ulag/ear_sherpa.py), nemotron yedek; yok = tam metin kipi (S11a)")
    ap.add_argument("--ear_threads", type=int, default=1)
    ap.add_argument("--ear_restart_erken", type=int, default=1, help="S6: erken penceredeki duraklamada (DURAKLADI_ERKEN) da akışı tazele (1; 0 = yalnız KISIK; 23 Kas)")
    ap.add_argument("--ear_restart_ms", type=int, default=600, help="S6: KISIK'a girişte işlemci kulağının akışını bölüt başından bu kadar ms önceden yeniden kur (0 = kapalı; 23 Kas)")
    ap.add_argument("--ear_max_stream_s", type=float, default=600, help="S7: işlemci kulağının akışı bu yaşı (s) geçince boştaki kelime tamamlamasında tazelenir (0 = hiç). Varsayılan 600: 23 Kas kullanıcı kararı (sigorta; uzun akışta karar anı süresi büyüyor)")
    ap.add_argument("--ear_beam", type=int, default=None, help="işlemci kulağının ışın genişliği (verilmezse ear_sherpa.CFG: seda 4 [23 Kas], mihuai 4); 1 = açgözlü")
    ap.add_argument("--yield_pre", type=int, default=None, choices=[0, 1], help="öngörülü yol verme (S1-2; 21 Kas varsayılan: t0'da 1, öteki 0)")
    ap.add_argument("--ch1", type=int, default=None, help="ilk parça kelime sayısı (verilmezse politikanın 2'si; S3 kapısı 2 ve 4)")
    ap.add_argument("--ara_ms", type=int, default=None, help="S3b: sessizliğin bu ms'sinde ara flush (0 = kapalı). Verilmezse E.ara_varsayilan: s3 / s4 → 128, öteki → 0")
    ap.add_argument("--yield_pre_ms", type=float, default=200.0, help="bekletme tavanı ms (karar decode'u + ilk parça)")
    ap.add_argument("--yield_pre_hor", type=int, default=640, help="öngörü ufku, örnek (87 T0 izlerinde 640 → 333/333 isabet, 0 kaçan)")
    ap.add_argument("--mock_ear_ms", type=float, default=20.0); ap.add_argument("--mock_tts_ms", type=float, default=80.0)
    ap.add_argument("--mock_tts_lead_ms", type=float, default=50.0); ap.add_argument("--mock_tts_delay", default="", help="parça:ms,… (MockTTS ek gecikme)")
    s1k = os.environ.get("ULAG_S1_KIPI") == "1"
    ap.add_argument("--yield_ms", type=float, default=0.0 if s1k else 30.0); ap.add_argument("--yield_ops", default="fork_decode")
    ap.add_argument("--piper_shrink", type=int, default=0 if s1k else 1, choices=[0, 1]); ap.add_argument("--out_sr", type=int, default=SR)
    ap.add_argument("--tts", default="eklenti", choices=["ic", "eklenti", "sessiz"], help="S10b: eklenti = Piper ayrı süreçte (ulag_piper; 28 Kas varsayılan); ic = bu süreçte (eski deneyler)")
    ap.add_argument("--cpus", default="0-7")
    # bütünleştirme (13 Kasım): kullanıcı kararını bekleyen seçenekler, varsayılanları KAPALI (davranış değişmez)
    ap.add_argument("--head_ms_first", type=float, default=None, help="PLAN §3.4 ilk parça baş kırpma (öneri 10; verilmezse kapalı)")
    ap.add_argument("--head_ms_next", type=float, default=None, help="PLAN §3.4 sonraki parçaların baş sınırı (öneri 60; verilmezse kapalı)")
    ap.add_argument("--merge_punct", type=int, default=0, choices=[0, 1], help="yalnız noktalama söyleyen parça komşuya katılır (varsayılan 0)")
    ap.add_argument("--piper_seed", type=int, default=-1 if s1k else 1234,
                    help="duzeltme_s2 (B6): Piper ORT tohumu, PiperTTS kurulmadan önce (taze P2 sürecinde aynı çağrı dizisi → aynı ses); <0 kapalı")
    a = ap.parse_args(argv)
    a.ara_ms = E.ara_varsayilan(a.profile, a.ara_ms)
    a.yield_pre = E.yield_pre_varsayilan(a.profile, a.yield_pre, a.yield_ms)
    if a.cpus:
        lo, _, hi = a.cpus.partition("-"); SI.cekirdek_sabitle(range(int(lo), int(hi or lo) + 1))
    srv = Server(a)
    try: asyncio.run(srv.main())
    except Exception:
        traceback.print_exc(); open(os.path.join(a.out, "p2.failed"), "w", encoding="utf-8").write(traceback.format_exc()); sys.exit(1)


if __name__ == "__main__":
    main()
