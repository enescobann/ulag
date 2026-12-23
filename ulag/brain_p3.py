"""ulag/brain_p3.py — P3 beyin süreci (MIMARI §2.2, §3.2): bus'a 'brain' eşi olarak bağlanır, brain_cmd (v1 + S1 v2 uzantısı) alır,
LlamaBrain.execute ile sırayla yürütür, brain_out ve (üretimde) brain_tok yayımlar. torch içe aktarmaz. Komut hatasında da
şemaya uygun brain_out (first_tok = 'ERR …') gider.
  .venv/bin/python -m ulag.brain_p3 --sock /yol/bus.sock [--rows p3_rows.jsonl] [--stats p3.json] [--mock]     (GPU kilidi altında)
Komutlar tek bir işçi iş parçacığında, geliş sırasıyla yürür (beyin durumlu; D3/D7 sıra yöneticisinde). Çıkış olaylarının zarfı
(sess, turn, seg, sys) komutunkinden kopyalanır (S2: sess de; çok oturumlu sunucu bayat çıktıyı oturum adından ayırır);
brain_out.ms beyin içi süredir (kuyrukta bekleme hariç).

S2 eklemeleri (13 Kasım 2026, hat ajanı; PLAN S2 §2.0 b, §2.1, §1.4 K2b):
  brain_out.text / brain_out.eog (gen): bu çağrının cevap metni (Gen.text: artımlı UTF-8 çözücüden sonra, EOG'da boşaltılmış) ve EOG
      bayrağı. Gen nesnesi LlamaBrain.gen'in örnek düzeyinde sarılmasıyla alınır (ulag/brain.py değişmedi).
  Komut süre yan dosyası (--rows, satır tamponlu JSONL; 76'nın p3 satırlarının üst kümesi): her komut için t_send (komut zarfı t),
      t_rx (P3'ün alışı), t0 / t1 (yürütme başı / sonu), t_out (brain_out zarfı t), kuyruk_ms = (t0 − t_rx) / 1e6 (alış → yürütme
      başı), ms (brain_out.ms), last_exec alanları: fork_decode → fork_ms, dec_ms, dec_c_ms, n_part_tok, p_son_np, p_son_p, first_tok;
      gen → ms_sample[], ms_decode[] (token başına), toks[] (kimlikler; K4 şablon sızıntısı sayacı için), tok_texts[], eog, max_tok, new;
      append → dec_ms; commit → append_ms, drop_ms; drop → drop_ms; rebuild → rb_ms, n_ub; ayrıca body = brain_cmd gövdesinin tamamı
      (ısınma ve hijyen komutları dahil P3'ün BÜTÜN komut akışı, P3 sırasıyla; kapı 4 (iii)'ün tekrarı için). Zamanlar CLOCK_MONOTONIC
      ns (bütün süreçlerde aynı saat).
  --mock: bilinen cevaplı sahte beyin (87 validate): her komut tam --mock_cmd_ms (fork_decode'da fork payı --mock_fork_ms, kalanı dec),
      gen token başına tam --mock_tok_ms (örnekleme payı --mock_smp_ms, kalanı decode); sabit cevap metni, MOCK_EOG token'dan sonra EOG.
  --inject_out_ms X (yalnız düzenek; PLAN §1.3 K2 kör değil sınaması (ii)): fork_decode'un brain_out zarf damgasına +X ms eklenir
      (olay damgası kayar, yan dosyanın t1 / t_out'u gerçek kalır).
"""
import argparse, asyncio, json, os, queue, sys, threading, time
from . import events as E, sistem as SI
from .bus import BusClient

MOCK_TOKS = [" Bu", " bir", " deneme", " cevabıdır", ".", " Sahte", " beyin", " kısa", " konuşur", ",", " sonra", " susar", "."]
MOCK_EOG = len(MOCK_TOKS)


def mono(): return SI.simdi_ns()


class MockBrain:
    """Bilinen cevaplı sahte beyin. Süreler uyku ile (time.sleep; ölçülen değer yazılır, enjekte değer değil)."""
    engine = "mock"

    def __init__(self, cmd_ms=25.0, fork_ms=5.0, tok_ms=10.0, smp_ms=2.0, eog_at=MOCK_EOG):
        self.cmd_ms, self.fork_ms, self.tok_ms, self.smp_ms, self.eog_at = cmd_ms, fork_ms, tok_ms, smp_ms, eog_at
        self.n0 = 0; self.ans = 0; self.open1 = False; self.last_exec = {}; self.cfg = {"mock": True, "cmd_ms": cmd_ms, "fork_ms": fork_ms,
                                                                                         "tok_ms": tok_ms, "smp_ms": smp_ms, "eog_at": eog_at}
        self._s2_last_gen = None

    def warmup(self, *a, **k): return 0.0

    @staticmethod
    def _sleep(ms):
        """Kesin bekleme (bilinen cevap): ms − 1,5'e kadar uyku, kalanı perf_counter ile döngü (time.sleep tek başına çağrı başına ~0,1–0,3 ms
        fazla uyuyor; 12 uykulu gen'de ~3 ms birikiyordu). Ölçülen süre döner."""
        t = time.perf_counter(); end = t + ms / 1000
        if ms > 2.0: time.sleep((ms - 1.5) / 1000)
        while time.perf_counter() < end: time.sleep(0)      # GIL'i bırakarak (bus yazıcısı aç kalmasın)
        return 1000 * (time.perf_counter() - t)

    def n_used(self, seq=0): return self.n0

    def execute(self, b, sys=0, on_tok=None, emit=None):
        op = b["op"]; seq = b["seq"]; t0 = time.perf_counter()
        body = {"op": op, "seq": seq, "n_tok": 0, "ms": 0.0, "p_son_np": None, "p_son_p": None, "first_tok": None, "n_ctx_used": 0}
        if op == "gen":
            n = b.get("max_tok") or b.get("n_tok") or 1
            if b.get("new", True): self.ans = 0
            smp, dec, toks, eog = [], [], [], False
            for i in range(n):
                s = self._sleep(self.smp_ms)
                if self.ans >= self.eog_at:                      # EOG örneklendi (decode edilmez; brain.gen ile aynı)
                    smp.append(s); dec.append(0.0); toks.append(-1); eog = True; break
                d = self._sleep(self.tok_ms - self.smp_ms); smp.append(s); dec.append(d)
                txt = MOCK_TOKS[self.ans]; toks.append(1000 + self.ans); self.ans += 1; self.n0 += 1
                if emit is not None: emit("brain_tok", {"sys": sys, "seq": seq, "i": i, "text": txt})
            body.update(n_tok=len(toks), first_tok=toks[0] if toks else None)
            g = type("G", (), {})(); g.text = "".join(MOCK_TOKS[t - 1000] for t in toks if t >= 1000); g.eog = eog; g.toks = toks
            self._s2_last_gen = g
            self.last_exec = {"sample_ms": smp, "decode_ms": dec, "eog": eog, "n_dec": len(toks) - int(eog)}
        elif op in ("fork_decode", "decode_multi"):
            f = self._sleep(self.fork_ms) if op == "fork_decode" else 0.0
            d = self._sleep(self.cmd_ms - (self.fork_ms if op == "fork_decode" else 0.0))
            if op == "fork_decode": self.open1 = True
            body.update(p_son_np=0.5, p_son_p=0.6, first_tok=1, n_tok=4)
            self.last_exec = {"fork_ms": f, "dec_ms": d, "dec_c_ms": d, "n_tok": 4}
        else:
            ms = self._sleep(self.cmd_ms if op in ("append", "commit", "rebuild") else 1.0)
            if op in ("drop", "commit"): self.open1 = False
            if op in ("append", "commit"): self.n0 += 10
            if op == "rebuild": self.n0 = 150
            self.last_exec = {"append": {"dec_ms": ms}, "commit": {"append_ms": ms, "drop_ms": 0.0}, "drop": {"drop_ms": ms},
                              "rebuild": {"ms": ms, "ubatch_ms": [ms]}}.get(op, {})
        body["ms"] = 1000 * (time.perf_counter() - t0); body["n_ctx_used"] = self.n0
        return [("brain_out", body)]

    def close(self): pass


def _capture_gen(brain):
    """LlamaBrain.gen'i örnek düzeyinde sar: son Gen nesnesi brain._s2_last_gen (text, eog, toks). Sınıf ve modül değişmez."""
    if getattr(brain, "engine", None) == "mock": return
    orig = brain.gen
    def gen(*a, **k):
        g = orig(*a, **k); brain._s2_last_gen = g; return g
    brain.gen = gen


def _row(i, ev, t_rx, t0, t1, t_out, body, le, err, toks_txt, g):
    b = ev["body"]; op = b["op"]
    r = {"i": i, "sess": ev["sess"], "op": op, "seq": b["seq"], "sys": ev["sys"], "turn": ev["turn"], "n_ev": ev["n"], "t_send": ev["t"],
         "t_rx": t_rx, "t0": t0, "t1": t1, "t_out": t_out, "kuyruk_ms": (t0 - t_rx) / 1e6, "ms": body.get("ms"), "n_tok": body.get("n_tok"),
         "n_ctx": body.get("n_ctx_used"), "emergency": bool(body.get("emergency")), "err": err,
         "body": b}                                     # S2 (ölçüm isteği 02:06): komut gövdesinin tamamı (kapı 4 (iii) tekrarı, ısınma dahil)
    if op == "gen":
        r.update(ms_sample=[float(x) for x in le.get("sample_ms") or []], ms_decode=[float(x) for x in le.get("decode_ms") or []],
                 eog=bool(le.get("eog")), n_dec=le.get("n_dec"), max_tok=b.get("max_tok"), new=b.get("new"), tok_texts=toks_txt,
                 toks=[int(t) for t in (getattr(g, "toks", None) or [])])
    elif op in ("fork_decode", "decode_multi"):
        r.update(fork_ms=le.get("fork_ms"), dec_ms=le.get("dec_ms"), dec_c_ms=le.get("dec_c_ms"), n_part_tok=le.get("n_tok"),
                 p_son_np=body.get("p_son_np"), p_son_p=body.get("p_son_p"), first_tok=body.get("first_tok"),
                 parts=b.get("parts"))
    elif op == "append": r.update(dec_ms=le.get("dec_ms"), text=b.get("text"))
    elif op == "commit": r.update(append_ms=le.get("append_ms"), drop_ms=le.get("drop_ms"), text=b.get("text"), heard=b.get("heard"))
    elif op == "drop": r.update(drop_ms=le.get("drop_ms"))
    elif op == "rebuild": r.update(rb_ms=le.get("ms"), n_ub=len(le.get("ubatch_ms") or []))
    return r


def run(sock, warmup=True, rows_path=None, mock=False, mock_kw=None, inject_out_ms=0.0, stats_path=None, lazy_last=False, mesaj_yol=None,
        araclar_yol=None, **kw):
    t_load = time.perf_counter()
    if mock: brain = MockBrain(**(mock_kw or {}))
    else:
        from .brain import LlamaBrain
        brain = LlamaBrain(**kw)
    load_s = time.perf_counter() - t_load
    _capture_gen(brain)
    wu = brain.warmup() if warmup else 0.0
    if lazy_last and not mock: brain.lazy_last = True       # G3 kararı (18 Kas): ısınmadan SONRA açılır (ısınma eski yolla)
    n_arac = 0
    if araclar_yol and not mock:                            # S9 (arac/PLAN §3): araç farkında üretim; tanımlar Asistan(araclar=...)'dan
        from . import arac as A
        tanim, tur = A.zaman_tanimlari(A.yukle(araclar_yol)); n_arac = len(tanim)
        if tanim: brain.araclari_kur(A.cagri_dilbilgisi(tanim, tur, coklu=False))
    q = queue.Queue(); stats = {"n_cmd": 0, "errors": [], "warmup_ms": wu, "load_s": load_s, "engine": getattr(brain, "engine", "?"),
                                "cfg": getattr(brain, "cfg", {}), "pid": os.getpid(), "mock": mock, "inject_out_ms": inject_out_ms,
                                "rows": rows_path, "lazy_last": bool(lazy_last), "n_arac": n_arac}
    rf = open(rows_path, "w", buffering=1, encoding="utf-8") if rows_path else None
    mq = None
    if mesaj_yol and hasattr(brain, "mesajlar"):          # S10e: commit / rebuild sonrası geçmişin anlık görüntüsü (arka iş parçacığında;
        from . import mesajlar as MS                       # komut döngüsünü bekletmez; token kopyası komut iş parçacığında alınır)
        mq = queue.Queue(); tum = []
        tum_yol = os.path.splitext(mesaj_yol)[0] + "_tum.json"      # bütün oturum (kapalı mesajlar); hafıza M1 bunu kaydeder
        def mesaj_isci():
            son = None                                     # işlenmiş ama dosyaya yazılmamış son görüntü
            def dosyala(ms):
                MS.yaz(ms, mesaj_yol); MS.yaz([m for m in ms if m.get("role") == "system"][:1] + tum, tum_yol)
            while True:                                    # her görüntü sırayla işlenir: yeniden kurmadan önceki görüntü atlanırsa
                t = mq.get()                               # birleştirme sıra kaybeder; kapanışta (None) bekleyen de yazılır
                try:
                    if t is None:
                        if son is not None: dosyala(son)
                        return
                    son = brain.mesajlar(t); tum[:] = MS.birlestir(tum, son)
                    if mq.empty(): dosyala(son); son = None        # dosyalar yalnız en son görüntüyle (birikmişse aradakiler yazılmaz)
                except Exception as e5: stats["errors"].append(f"mesajlar: {e5!r}"[:300])
                if t is None: return
        mth = threading.Thread(target=mesaj_isci, name="mesajlar", daemon=True); mth.start()
    inj = int(round(inject_out_ms * 1e6))

    async def main():
        loop = asyncio.get_running_loop(); done = asyncio.Event()
        def on_event(ev):
            if ev.get("type") == "brain_cmd": q.put((mono(), ev))
        def on_close(reason):
            q.put(None); loop.call_soon_threadsafe(done.set)
        cli = BusClient(sock, "brain", on_event, on_close=on_close)
        await cli.connect(wait_s=60)
        def worker():
            i = 0
            while True:
                it = q.get()
                if it is None: break
                t_rx, ev = it; b = ev["body"]
                env = dict(sess=ev["sess"], turn=ev["turn"], seg=ev["seg"], sys=ev["sys"])
                toks_txt = []
                def emit(typ, body):
                    if typ == "brain_tok": toks_txt.append(body.get("text", ""))
                    cli.send(E.make(typ, body, **env))
                t0 = mono(); err = None; brain._s2_last_gen = None
                try:
                    res = brain.execute(b, sys=ev["sys"] or 0, emit=emit)
                    stats["n_cmd"] += 1
                except Exception as e:                      # komut hatası süreci düşürmez; sıra yöneticisi hatayı brain_out'tan görür
                    err = f"{b.get('op')}: {e!r}"[:300]; stats["errors"].append(err)
                    # S1 gözden geçirme: hata durumunda da şemaya uygun bir brain_out gider (first_tok = 'ERR …'); fork_decode hatada
                    # çatalı kendisi geri alır (brain.fork_decode), açık çatal kalmaz
                    try: nu = max(0, brain.n_used(0))
                    except Exception: nu = 0
                    res = [("brain_out", {"op": b["op"], "seq": b["seq"], "n_tok": 0, "ms": 0.0, "p_son_np": None, "p_son_p": None,
                                          "first_tok": "ERR " + err[:200], "n_ctx_used": nu})]
                t1 = mono(); g = getattr(brain, "_s2_last_gen", None); le = getattr(brain, "last_exec", {}) or {}
                t_out = None
                for typ, body in res:
                    if typ == "brain_out" and b["op"] == "gen" and err is None and g is not None:
                        body["text"] = g.text; body["eog"] = bool(g.eog)
                    t_ev = None
                    if typ == "brain_out" and inj and b["op"] == "fork_decode": t_ev = mono() + inj
                    try:
                        ev_out = E.make(typ, body, t=t_ev, **env); cli.send(ev_out)
                        if typ == "brain_out": t_out = ev_out["t"]
                    except Exception as e2:
                        stats["errors"].append(f"brain_out gönderilemedi: {e2!r}"[:300])
                lz = None
                if getattr(brain, "lazy", None):               # G3 kararı (18 Kas): son token'ın decode'u brain_out GİTTİKTEN sonra
                    try: lz = brain.finish_lazy()
                    except Exception as e4: stats["errors"].append(f"finish_lazy: {e4!r}"[:300])
                if mq is not None and b["op"] in ("commit", "rebuild") and err is None: mq.put(list(brain.seq_toks[0]))
                if rf is not None:
                    try:
                        row = _row(i, ev, t_rx, t0, t1, t_out, res[-1][1], le, err, toks_txt, g)
                        if lz is not None: row["lazy_dec_ms"] = lz; row["t_lazy_end"] = mono()
                        rf.write(json.dumps(row, ensure_ascii=False) + "\n")
                    except Exception as e3: stats["errors"].append(f"satır yazılamadı: {e3!r}"[:300])
                i += 1
            loop.call_soon_threadsafe(done.set)
        th = threading.Thread(target=worker, name="p3worker", daemon=True); th.start()
        await done.wait()
        await loop.run_in_executor(None, th.join, 60)              # süren komut bitsin
        try: await cli.close()
        except Exception: pass
    asyncio.run(main())
    if mq is not None: mq.put(None); mth.join(10)
    if rf is not None: rf.close()
    try: brain.close()
    except Exception: pass
    if stats_path:
        with open(stats_path, "w", encoding="utf-8") as f: json.dump(stats, f, ensure_ascii=False, default=str)
    return stats


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--sock", required=True); ap.add_argument("--no_warmup", action="store_true")
    ap.add_argument("--rows", default=None, help="komut süre yan dosyası (JSONL)"); ap.add_argument("--stats", default=None)
    ap.add_argument("--mock", action="store_true"); ap.add_argument("--mock_cmd_ms", type=float, default=25.0)
    ap.add_argument("--mock_fork_ms", type=float, default=5.0); ap.add_argument("--mock_tok_ms", type=float, default=10.0)
    ap.add_argument("--mock_smp_ms", type=float, default=2.0); ap.add_argument("--inject_out_ms", type=float, default=0.0)
    ap.add_argument("--cpus", default="", help="süreç çekirdekleri (ör. 0-7)")
    ap.add_argument("--lazy_last", type=int, default=0, choices=[0, 1], help="G3 kararı: gen'in son token'ını decode etmeden yayımla")
    ap.add_argument("--n_ctx", type=int, default=0, help="beyin bağlam boyu (0: LlamaBrain varsayılanı 4.096; hafıza bloğu için 8.192, 23 Ara)")
    ap.add_argument("--araclar", default=None, help="S9: araç tanımları (JSON listesi, OpenAI biçimi); verilirse araç farkında üretim")
    ap.add_argument("--mesajlar", default=None, help="S10e: sohbet geçmişi (OpenAI tarzı mesaj listesi) anlık görüntüsü, JSON")
    a = ap.parse_args()
    if a.cpus:
        lo, _, hi = a.cpus.partition("-")
        from . import sistem as SI; SI.cekirdek_sabitle(range(int(lo), int(hi or lo) + 1))
    st = run(a.sock, warmup=not a.no_warmup, rows_path=a.rows, mock=a.mock, stats_path=a.stats, inject_out_ms=a.inject_out_ms, lazy_last=bool(a.lazy_last), mesaj_yol=a.mesajlar, araclar_yol=a.araclar,
             **({"n_ctx": a.n_ctx} if a.n_ctx and not a.mock else {}),
             mock_kw=dict(cmd_ms=a.mock_cmd_ms, fork_ms=a.mock_fork_ms, tok_ms=a.mock_tok_ms, smp_ms=a.mock_smp_ms))
    print("P3 bitti", json.dumps({k: v for k, v in st.items() if k != "cfg"}, ensure_ascii=False, default=str), flush=True)
