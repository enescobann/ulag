"""ulag/gecikme.py — döngü gecikmesi ölçümü ve düzeltmesi (`ulag gecikme`; 22 Ara 2026, S0b test 83'ün kütüphane hâli).

Yankı giderici, hoparlöre giden sesin mikrofona kaç ms sonra döndüğünü (D) bilmek ister. LiveMic bunu PortAudio'nun bildirdiği
giriş / çıkış gecikmeleri ile çıkış kuyruğundan kestirir (d_est). Bazı aygıtlarda PortAudio gecikmenin bir kısmını bildirmez
(22 Ara, dizüstü hoparlör + dahili mikrofon: ölçülen 135 ms, kestirim 70 ms). Bu modül bilinen anlarda kısa bir tarama sesi
(chirp) çalar, mikrofonun ham kaydında çapraz ilintiyle bulur ve farkı (d_ek = D − d_est) aygıt çiftine göre ayar dosyasına yazar.
LiveMic açılışta bu değeri okur ve kestirime ekler (ulag.ayar.d_ek_oku).

Hoparlörden ses çalar; hoparlör sesi mikrofona ulaşmalı ve oda sessiz olmalı (~25 s).
"""
import os, tempfile, time
import numpy as np
from .ses import SR, Player, load_wav
from .cihaz import LiveMic, BLOCK

TEPE_ESIK = 8.0             # ilinti tepesi / ortanca: bunun altı güvenilmez (yankı duyulmadı ya da gürültü)
OYNAMA_ESIK_MS = 5.0        # S0b kapısı: güvenilir ölçümlerin p1–p99 aralığı
D_ARA_MS = 500              # D en çok bu kadar aranır


def chirp(ms=100, f0=300.0, f1=6000.0, amp=0.3):
    """Hann pencereli doğrusal tarama, int16, 16 kHz."""
    n = int(SR * ms / 1000); t = np.arange(n) / SR; k = (f1 - f0) / (ms / 1000)
    y = np.sin(2 * np.pi * (f0 * t + 0.5 * k * t * t)) * np.hanning(n) * amp
    return np.round(y * 32767).astype(np.int16)


def analiz(mic_ham, konan, c, d_est_p50=None, n_istenen=None):
    """mic_ham: 16 kHz int16 ham mikrofon (yankı gidericiden önce); konan: çıkış zaman çizgisinde chirp'lerin başladığı örnekler;
    c: chirp. Dönüş: özet sözlüğü (D ortanca, oynama, güvenilir sayısı, önerilen d_ek_ms ve kaydedilebilir mi)."""
    x = np.asarray(mic_ham, np.float64); cf = np.asarray(c, np.float64)[::-1]; sonuc = []
    for o in konan:
        seg = x[o: o + int(D_ARA_MS / 1000 * SR) + len(c)]
        if len(seg) < 2 * len(c): continue
        r = np.convolve(seg, cf, mode="valid"); i = int(np.argmax(np.abs(r)))
        tepe = float(np.abs(r[i])); taban = float(np.median(np.abs(r)) + 1e-9)
        sonuc.append({"o": int(o), "D_ms": round(i / SR * 1000, 3), "tepe_oran": round(tepe / taban, 1)})
    D = np.array([s["D_ms"] for s in sonuc if s["tepe_oran"] >= TEPE_ESIK])
    n_ist = n_istenen or len(konan)
    oz = {"n_konan": len(konan), "n_guvenilir": int(len(D)),
          "D_ortanca_ms": round(float(np.median(D)), 2) if len(D) else None,
          "oynama_ms": round(float(np.percentile(D, 99) - np.percentile(D, 1)), 2) if len(D) > 1 else None,
          "d_est_p50_ms": d_est_p50, "chirpler": sonuc}
    oz["d_ek_ms"] = round(oz["D_ortanca_ms"] - d_est_p50, 2) if oz["D_ortanca_ms"] is not None and d_est_p50 is not None else None
    neden = []
    if len(D) < max(5, int(0.6 * n_ist)): neden.append(f"güvenilir ölçüm az ({len(D)}/{n_ist}): hoparlör sesi mikrofona ulaşmıyor ya da oda gürültülü")
    if oz["oynama_ms"] is not None and oz["oynama_ms"] > OYNAMA_ESIK_MS: neden.append(f"oynama {oz['oynama_ms']} ms > {OYNAMA_ESIK_MS} ms")
    if oz["D_ortanca_ms"] is None: neden.append("yankı bulunamadı")
    elif d_est_p50 is None: neden.append("PortAudio kestirimi yok")
    if oz["d_ek_ms"] is not None and not -50.0 <= oz["d_ek_ms"] <= 300.0: neden.append(f"düzeltme makul aralığın dışında ({oz['d_ek_ms']} ms)")
    oz["kaydedilebilir"] = not neden; oz["neden"] = neden
    return oz


def olc(cihaz=None, n=15, aralik_s=1.5, seviye=0.3, kayit_dizini=None):
    """Chirp'leri çalar ve ölçer. LiveMic düzeltmesiz (d_ek_ms=0) açılır ki kestirim ham kalsın. Dönüş: analiz() özeti + aygıt bilgisi."""
    c = chirp(amp=seviye); player = Player(); konan = []; step = int(aralik_s * SR)

    def hook(j, a_):
        k = len(konan)
        if k < n and a_ >= SR + k * step:                    # ilk chirp 1 s'de
            sid = 1000 + k; player.hold(sid, 0, c.tobytes()); player.play(sid, a_ + 2 * BLOCK); konan.append(a_ + 2 * BLOCK)
    d = kayit_dizini or tempfile.mkdtemp(prefix="ulag_gecikme_")
    mic = LiveMic(lambda j, a_, b: None, player, device=cihaz, aec="yok", hooks=[hook], rec_dir=d, max_s=1.0 + n * aralik_s + 1.5, d_ek_ms=0.0)
    mic.start()
    if not mic.ready.wait(10): mic.stop("ısınma 10 s'de bitmedi"); raise RuntimeError(f"ses aygıtı ısınmadı: {mic.err}")
    mic.go(); mic.done.wait(); mic.close()
    if mic.err: raise RuntimeError(f"ses aygıtı hatası: {mic.err}")
    x, sr_ = load_wav(os.path.join(d, "mic_ham.wav")); assert sr_ == SR
    de = (mic.late_stats().get("d_est_ms") or {}).get("p50")
    oz = analiz(x, konan, c, d_est_p50=de, n_istenen=n)
    from .cihaz import aygit_kimligi
    g, c_, ac = aygit_kimligi(mic.dev_info["in"], mic.dev_info["out"])
    oz.update(giris=g, cikis=c_, aygit=ac, api=mic.dev_info.get("api"), kayit_dizini=d)
    return oz


def main(argv=None):
    import argparse, json
    from . import ayar
    ap = argparse.ArgumentParser(prog="ulag gecikme", description=__doc__.split("\n\n")[1] + "\n\nHoparlörden ~25 s kısa sesler çalar; oda sessiz olmalı.",
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cihaz", default=None, help="ses aygıtı (numara ya da ad; ulag cihazlar)")
    ap.add_argument("--n", type=int, default=15, help="chirp sayısı (varsayılan 15)")
    ap.add_argument("--seviye", type=float, default=0.3, help="chirp genliği 0–1 (varsayılan 0,3)")
    ap.add_argument("--kaydetme", action="store_true", help="yalnız ölç, ayar dosyasına yazma")
    ap.add_argument("--json", action="store_true", help="özeti JSON olarak yaz")
    a = ap.parse_args(argv)
    cihaz = int(a.cihaz) if a.cihaz and a.cihaz.isdigit() else a.cihaz
    print(f"ölçülüyor: hoparlörden {a.n} kısa ses çalınacak (~{int(2.5 + a.n * 1.5)} s); oda sessiz olmalı…", flush=True)
    try: oz = olc(cihaz=cihaz, n=a.n, seviye=a.seviye)
    except Exception as e: print(f"HATA: {e}"); return 1
    if a.json: print(json.dumps({k: v for k, v in oz.items() if k != "chirpler"}, ensure_ascii=False))
    print(f"aygıt: {oz['aygit']}")
    print(f"ölçülen D {oz['D_ortanca_ms']} ms (oynama {oz['oynama_ms']} ms, {oz['n_guvenilir']}/{oz['n_konan']} güvenilir) · "
          f"PortAudio kestirimi {oz['d_est_p50_ms']} ms · düzeltme {oz['d_ek_ms']} ms")
    if not oz["kaydedilebilir"]:
        print("kaydedilmedi: " + "; ".join(oz["neden"])); return 2
    if a.kaydetme: print("kaydedilmedi (--kaydetme)"); return 0
    p = ayar.d_ek_yaz(oz["giris"], oz["cikis"], oz["d_ek_ms"], aygit=oz["aygit"], D_ms=oz["D_ortanca_ms"], oynama_ms=oz["oynama_ms"],
                      tarih=time.strftime("%Y-%m-%d %H:%M"))
    print(f"kaydedildi: {p} (bu aygıt çiftiyle açılan her oturum düzeltmeyi kendiliğinden kullanır)")
    return 0
