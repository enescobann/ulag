"""Piper TTS eklentisi süreci: python -m ulag_piper --sock <yol>. İleti biçimi ulag/tts_eklenti.py'de.
Sentez ulag_piper.motor.PiperTTS ile yapılır (28 Kas: motor bu pakete taşındı); iş parçacığı E-çekirdeklere sabitlenir."""
import argparse, os, queue, socket, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ulag.tts_eklenti import gonder, al
from ulag import sistem as SI


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--sock", required=True); a = ap.parse_args()
    beklenen = SI.anahtar(); srv = SI.dinle(a.sock, 1)                                       # Linux: Unix soketi; Windows: yerel TCP + anahtar (S11c)
    c, _ = srv.accept(); srv.close(); SI.adres_birak(a.sock)
    m = al(c)
    if not m or m.get("op") != "merhaba": return
    if SI.tcp_mi(a.sock) and not SI.anahtar_dogru(m.get("anahtar"), beklenen): gonder(c, {"op": "hata", "err": "anahtar yanlış"}); return
    ay = dict(m.get("ayar") or {})
    seed = ay.pop("seed", None); cpus = ay.pop("cpus", None)
    q = queue.Queue(); kilit = threading.Lock(); hazir = {}

    def isci():
        try:
            from ulag import tts as TT
            if seed is not None and seed >= 0:
                import onnxruntime as ort; ort.set_seed(int(seed))       # oturum kurulmadan önce (server.py ile aynı sıra)
            if cpus is None or cpus: SI.cekirdek_sabitle(cpus if cpus else TT.CPUS)
            from ulag_piper.motor import PiperTTS
            t = PiperTTS(**ay); hazir["opts"] = t.opts; hazir["aff"] = {str(k): list(v) for k, v in TT.thread_affinities().items()}
        except Exception as e:
            hazir["err"] = repr(e); hazir["ev"].set(); return
        hazir["ev"].set()
        while True:
            r = q.get()
            if r is None: return
            t_start = time.perf_counter()
            try: out = t.synth(r["text"], last=r["last"], first=r["first"])
            except Exception as e: out = {"error": repr(e), "pcm": b"", "words": [], "sr": 0, "n_out": 0}
            out["t_start"] = t_start; out["t_done"] = time.perf_counter()
            if hasattr(out.get("pcm"), "tobytes"): out["pcm"] = out["pcm"].tobytes()
            out["words"] = [[w, float(s0), float(s1)] for w, s0, s1 in out["words"]]
            out.pop("norm_spans", None)
            try: gonder(c, {"op": "ses", "id": r["id"], "out": out}, kilit)
            except OSError: return

    hazir["ev"] = threading.Event(); th = threading.Thread(target=isci, name="tts", daemon=True); th.start(); hazir["ev"].wait()
    if "err" in hazir: gonder(c, {"op": "hata", "err": hazir["err"]}); return
    gonder(c, {"op": "hazir", "opts": hazir["opts"], "aff": hazir["aff"]}, kilit)
    while True:
        r = al(c)
        if r is None or r.get("op") == "kapat": break
        if r["op"] == "sentez": q.put(r)
        elif r["op"] == "bosalt":
            n = 0
            while True:
                try: q.get_nowait(); n += 1
                except queue.Empty: break
            gonder(c, {"op": "bosaltildi", "n": n}, kilit)
    q.put(None); th.join(10)


if __name__ == "__main__":
    main()
