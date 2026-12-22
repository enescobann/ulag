"""Döngü gecikmesi düzeltmesi (`ulag gecikme`, 22 Ara). Saf sınama: ses aygıtı, GPU ve model gerekmez; hiçbir ses çalınmaz.
  .venv/bin/python tests/test_gecikme.py

1. analiz(): bilinen gecikmeyle yerleştirilmiş chirp'ler (gürültülü) doğru D'yi verir; d_ek = D − kestirim.
2. Yankı yoksa (yalnız gürültü) kaydedilemez sayılır.
3. Makul aralık dışı düzeltme (−50 … 300 ms) kaydedilmez.
4. ayar.d_ek_yaz / d_ek_oku: aygıt çiftine göre yazılır, öteki ayarlar korunur, başka aygıt çifti 0 alır, ULAG_D_EK_MS önceliklidir.
5. Aygıt kimliği: sanal olmayan adlar olduğu gibi kalır ("default" ise PipeWire'ın gerçek aygıtı; wpctl gerektiği için burada sınanmaz).
6. LiveMic: d_ek_ms verilmezse kaynak "ayardan okunacak" (None), verilirse "elle".
"""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np

SONUC = []


def dene(ad, kosul, ayrinti=""):
    SONUC.append(bool(kosul)); print(f"{'✓' if kosul else '✗'} {ad}" + (f" ({ayrinti})" if ayrinti else ""))


def sentetik(D_ms, n=15, gurultu=0.01, yanki=True, seed=0):
    from ulag.gecikme import chirp
    from ulag.ses import SR
    rng = np.random.default_rng(seed); c = chirp(); adim = int(1.5 * SR); konan = [SR + k * adim for k in range(n)]
    x = rng.normal(0, gurultu * 32767, SR * 2 + n * adim)
    if yanki:
        g = int(round(D_ms / 1000 * SR))
        for o in konan: x[o + g: o + g + len(c)] += 0.4 * c
    return np.clip(x, -32768, 32767).astype(np.int16), konan, c


def main():
    from ulag import gecikme as G, ayar
    x, konan, c = sentetik(135.25)
    oz = G.analiz(x, konan, c, d_est_p50=70.0)
    dene("analiz: D bulunur", oz["D_ortanca_ms"] is not None and abs(oz["D_ortanca_ms"] - 135.25) <= 0.1, f"D {oz['D_ortanca_ms']} ms")
    dene("analiz: d_ek = D − kestirim", oz["d_ek_ms"] is not None and abs(oz["d_ek_ms"] - 65.25) <= 0.1, f"d_ek {oz['d_ek_ms']} ms")
    dene("analiz: hepsi güvenilir, oynama ≤ 5 ms, kaydedilebilir", oz["n_guvenilir"] == 15 and oz["oynama_ms"] <= 5 and oz["kaydedilebilir"], str(oz["neden"]))
    x, konan, c = sentetik(135.0, yanki=False)
    oz = G.analiz(x, konan, c, d_est_p50=70.0)
    dene("yankı yok: kaydedilemez", not oz["kaydedilebilir"], "; ".join(oz["neden"])[:90])
    x, konan, c = sentetik(420.0)
    oz = G.analiz(x, konan, c, d_est_p50=70.0)
    dene("aralık dışı düzeltme kaydedilmez", not oz["kaydedilebilir"] and abs(oz["D_ortanca_ms"] - 420.0) <= 0.1, f"d_ek {oz['d_ek_ms']} ms")

    eski = {k: os.environ.get(k) for k in ("XDG_CONFIG_HOME", "ULAG_D_EK_MS")}
    with tempfile.TemporaryDirectory() as d:
        os.environ["XDG_CONFIG_HOME"] = d; os.environ.pop("ULAG_D_EK_MS", None)
        os.makedirs(ayar.ayar_dizini()); json.dump({"paket": "/bir/yol"}, open(ayar.ayar_dosyasi(), "w"))
        dene("kayıt yoksa 0", ayar.d_ek_oku("mik", "hop") == (0.0, None))
        ayar.d_ek_yaz("mik", "hop", 65.204, D_ms=135.25)
        dene("yazılan okunur", ayar.d_ek_oku("mik", "hop") == (65.2, "ayar"), str(ayar.d_ek_oku("mik", "hop")))
        dene("öteki ayarlar korunur", ayar.oku().get("paket") == "/bir/yol")
        dene("başka aygıt çifti 0", ayar.d_ek_oku("kulaklik", "kulaklik") == (0.0, None))
        os.environ["ULAG_D_EK_MS"] = "12.5"
        dene("ULAG_D_EK_MS önceliklidir", ayar.d_ek_oku("mik", "hop") == (12.5, "ortam"))
    for k, v in eski.items():
        if v is None: os.environ.pop(k, None)
        else: os.environ[k] = v

    from ulag.cihaz import LiveMic, aygit_kimligi
    from ulag.ses import Player
    dene("aygıt kimliği: gerçek ad olduğu gibi kalır", aygit_kimligi("USB Mic", "HDMI")[:2] == ("USB Mic", "HDMI"))
    m = LiveMic(lambda *a: None, Player(), aec="yok")
    dene("LiveMic: verilmezse ayardan okunacak", m.d_ek_ms is None and m.d_ek_kaynak is None)
    m = LiveMic(lambda *a: None, Player(), aec="yok", d_ek_ms=40)
    dene("LiveMic: elle verilen", m.d_ek_ms == 40.0 and m.d_ek_kaynak == "elle")

    print(f"test_gecikme: {sum(SONUC)}/{len(SONUC)} geçti")
    return 0 if all(SONUC) else 1


if __name__ == "__main__":
    sys.exit(main())
