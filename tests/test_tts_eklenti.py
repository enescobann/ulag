"""S10b: Piper eklentisi (ayrı süreç) süreç içi Piper ile bayt bayt aynı sesi veriyor mu; eklentinin getirdiği ek gecikme.
Aynı tohum (ORT), aynı sıra, aynı ayarlar. Eklenen gecikme = eklentide sentez bitişi (t_done) → sunucuda on_chunk.
  .venv/bin/python tests/test_tts_eklenti.py"""
import os, sys, tempfile, threading, time
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

METINLER = ["Merhaba.", "Yarın İstanbul'da hava parçalı bulutlu olacak.", "Saat on dört otuzda toplantın var, unutma.",
            "Bunu senin için hemen araştırabilirim", "Tamam.", "İkinci parça biraz daha uzun bir cümle, virgülle bölünmüş hâlde."]
AYAR = dict(arena_shrink=True, out_sr=16000)
SEED = 1234


def ic():
    import onnxruntime as ort; ort.set_seed(SEED)
    from ulag import tts as TT
    t = TT.PiperTTS(**AYAR)
    return [t.synth(m, last=(i % 2 == 1), first=(i == 0)) for i, m in enumerate(METINLER)]


def eklenti():
    from ulag.tts_eklenti import EklentiTTS
    outs, ev, gec = {}, threading.Event(), []
    def cb(req, out):
        gec.append(1000 * (time.perf_counter() - out["t_done"])); outs[req["chunk"]] = out
        if len(outs) == len(METINLER): ev.set()
    t0 = time.perf_counter()
    ek = EklentiTTS(cb, ayar=dict(AYAR, seed=SEED), log=os.path.join(tempfile.mkdtemp(), "tts_eklenti_test.log")).start(); t_ac = time.perf_counter() - t0
    for i, m in enumerate(METINLER): ek.submit(0, i, m, last=(i % 2 == 1), first=(i == 0))
    assert ev.wait(120), "eklenti cevap vermedi"
    ek.stop()
    return [outs[i] for i in range(len(METINLER))], gec, t_ac


def main():
    a = ic(); b, gec, t_ac = eklenti()
    for i, (x, y) in enumerate(zip(a, b)):
        assert np.array_equal(x["pcm"], y["pcm"]), f"{i}: ses farklı ({len(x['pcm'])} / {len(y['pcm'])})"
        assert [(w, float(s0), float(s1)) for w, s0, s1 in x["words"]] == [(w, float(s0), float(s1)) for w, s0, s1 in y["words"]], f"{i}: kelime zamanları farklı"
        assert x["spoken"] == y["spoken"]
    print(f"test_tts_eklenti: {len(a)}/{len(a)} parça bayt bayt aynı · eklenti açılışı {t_ac:.1f} s · "
          f"ek gecikme (sentez bitişi -> sunucu) ort {np.mean(gec):.2f} ms, en çok {max(gec):.2f} ms")


if __name__ == "__main__":
    main()
