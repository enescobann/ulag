"""S10 kod ayrımı ve ayar katmanı (GPU, ses aygıtı ve model gerekmez).  .venv/bin/python tests/test_ayrim.py

1. Çekirdek modüller deney düzeneği paketi (ulag_duzenek) engellenmişken içe aktarılır; hiçbiri torch, piper ya da düzenek
   modülü yüklemez (kurulan pakette bu modüller yok).
2. Yeni çekirdek modüller eski adlarla da erişilebilir (deney betikleri bozulmaz): filemic.Player is ses.Player, fakesys.TurnHost is
   oturum.TurnHost, tts.PiperTTS → ulag_piper.motor.PiperTTS.
3. ulag/ayar.py çözüm sırası: ortam değişkeni > ayar dosyası > geliştirme varsayılanı (ulag_duzenek/_gelistirme.py; yalnız yol varsa) > None.
   Temiz yayın deposunda (düzenek modülleri yok) 2. maddenin eski ad denetimleri atlanır.
4. Kurulan pakette dosya listesi: düzenek modülleri yok, ara katman kaynağı ve başlıklar var (tekerlek yerelde, indirmesiz kurulur).
"""
import glob, json, os, subprocess, sys, tempfile, zipfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

CEKIRDEK = ["ulag", "ulag.ayar", "ulag.paket", "ulag.events", "ulag.bus", "ulag.turn", "ulag.tts", "ulag.norm", "ulag.ses", "ulag.oturum",
            "ulag.vad_ort", "ulag.aec", "ulag.cihaz", "ulag.client", "ulag.server", "ulag.brain", "ulag.brain_p3", "ulag.ear_sherpa",
            "ulag.tts_eklenti", "ulag.mesajlar", "ulag.asistan", "ulag.run", "ulag.kur", "ulag.__main__"]


# Araştırma deposunda durup dağıtıma girmeyen modüller: ayrı paket ulag_duzenek/ (22 Ara ad kararı; temiz yayın deposunda hiç yok).
DUZENEK = {"fakesys", "filemic", "metrics", "brain_hf", "ear", "prosody", "_gelistirme"}


def duzenek():
    d = os.path.join(ROOT, "ulag_duzenek")
    if os.path.isdir(d):                                                       # ayrım klasörle: çekirdekte düzenek modülü yok
        assert {os.path.splitext(f)[0] for f in os.listdir(d) if f.endswith(".py")} - {"__init__"} == DUZENEK, os.listdir(d)
    assert not [m for m in DUZENEK if os.path.exists(os.path.join(ROOT, "ulag", m + ".py"))], "çekirdekte düzenek modülü"
    return sorted(DUZENEK)


def main():
    n = 0
    D = duzenek()
    arastirma = os.path.isdir(os.path.join(ROOT, "ulag_duzenek"))            # araştırma deposu mu, temiz yayın deposu mu
    kod = ("import sys\nsys.modules['ulag_duzenek'] = None\n" + "import importlib\n"
           + "".join(f"importlib.import_module({m!r})\n" for m in CEKIRDEK)
           + "bad = sorted(k for k in sys.modules if k.split('.')[0] in ('torch', 'piper', 'ulag_piper', 'transformers', 'librosa'))\n"
           + "print('YUKLENEN:', bad)\n")
    r = subprocess.run([sys.executable, "-c", kod], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    assert "YUKLENEN: []" in r.stdout, r.stdout; n += 1

    from ulag import ses, oturum, tts
    if arastirma:
        from ulag_duzenek import filemic, fakesys
        assert filemic.Player is ses.Player and filemic.ClientDSP is ses.ClientDSP and filemic.load_wav is ses.load_wav; n += 1
        assert fakesys.TurnHost is oturum.TurnHost and fakesys.MicSink is oturum.MicSink and fakesys.PROFILE_CLIENT is oturum.PROFILE_CLIENT; n += 1
    from ulag_piper import motor
    assert tts.PiperTTS is motor.PiperTTS and tts._RunOptsSession is motor._RunOptsSession; n += 1
    try: tts.yok_boyle_bir_sey; raise AssertionError("AttributeError bekleniyordu")
    except AttributeError: n += 1
    ch = oturum.code_hashes(); assert all(len(ch.get(m, "")) == 16 for m in ("oturum.py", "ses.py", "turn.py", "events.py", "vad_ort.py")); n += 1

    from ulag import ayar
    eski = {k: os.environ.get(k) for k in ["XDG_CONFIG_HOME"] + ["ULAG_" + x.upper() for x in ayar.ANAHTARLAR]}
    try:
        os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()
        for x in ayar.ANAHTARLAR: os.environ.pop("ULAG_" + x.upper(), None)       # kullanıcının ortamı sınamayı etkilemesin
        gel = ayar.GELISTIRME.get("llama_dizini")
        assert ayar.kaynak("llama_dizini") == ((gel, "geliştirme") if gel and os.path.exists(gel) else (None, None)); n += 1
        ayar.yaz({"llama_dizini": "/ayar/yolu"}); assert ayar.kaynak("llama_dizini") == ("/ayar/yolu", "ayar"); n += 1
        os.environ["ULAG_LLAMA_DIZINI"] = "/ortam/yolu"; assert ayar.yol("llama_dizini") == "/ortam/yolu"; n += 1
        ayar.yaz({"piper_ses": "/s.onnx"}); assert ayar.oku() == {"llama_dizini": "/ayar/yolu", "piper_ses": "/s.onnx"}; n += 1
        try: ayar.yaz({"bilinmeyen": 1}); raise AssertionError("KeyError bekleniyordu")
        except KeyError: n += 1
        os.environ.pop("ULAG_LLAMA_DIZINI"); ayar.GELISTIRME_YEDEK = dict(ayar.GELISTIRME)
        ayar.GELISTIRME["sherpa_site"] = "/var/olmayan/yol"; assert ayar.kaynak("sherpa_site") == (None, None); n += 1
        ayar.GELISTIRME.update(ayar.GELISTIRME_YEDEK)
    finally:
        for k, v in eski.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v

    out = tempfile.mkdtemp()
    r = subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", "--no-index", "-q", "-w", out, ROOT],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    whl = glob.glob(os.path.join(out, "*.whl")); assert len(whl) == 1, whl
    adlar = set(zipfile.ZipFile(whl[0]).namelist())
    assert not [a for a in adlar if a.startswith("ulag/") and os.path.splitext(os.path.basename(a))[0] in D], sorted(adlar)
    assert not [a for a in adlar if a.endswith(".so") or a.startswith(("ulag_piper/", "ulag_duzenek/"))], sorted(adlar)
    for g in ("ulag/brain_shim.c", "ulag/_llama_b11972/llama.h", "ulag/_llama_b11972/LICENSE", "ulag/asistan.py", "ulag/kur.py",
              "ulag/oturum.py", "ulag/ses.py"):
        assert g in adlar, g
    ep = [a for a in adlar if a.endswith("entry_points.txt")]; assert ep and "ulag = ulag.__main__:main" in zipfile.ZipFile(whl[0]).read(ep[0]).decode(); n += 1
    print(f"test_ayrim: {n}/{n} geçti ({len(adlar)} dosyalık tekerlek; düzenek modülleri: {', '.join(D)})")


if __name__ == "__main__":
    main()
