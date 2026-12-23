"""ulag/kur.py — kurulum ve sağlık denetimi (S10f, 28 Kas 2026).

  ulag kur [--paket DİZİN | --hf-depo AD] [--llama-kaynak DİZİN|ARŞİV] [--piper-ses DOSYA] [--evet]
      1. ön denetim (Linux x86_64, NVIDIA sürücüsü, gcc, Python bağımlılıkları);
      2. llama.cpp b11972 CUDA kütüphaneleri → <veri>/llama-b11972 (yerel dizin/arşivden ya da GitHub sürüm arşivinden; dosyalar
         sağlama toplamıyla denetlenir);
      3. beyin ara katmanı (ulag/brain_shim.c) gcc ile derlenir → <veri>/llama-b11972/libbrain_shim.so;
      4. model paketi (beyin GGUF + kulak + VAD; manifest.json'lı): yerel dizin ya da HF deposu → <veri>/paket; tam denetim;
      5. Piper sesi (yalnız TTS eklentisi ulag_piper kuruluysa): yerel dosya ya da rhasspy/piper-voices → <veri>/piper;
      6. yollar ayar dosyasına yazılır (ulag/ayar.py); sonunda `ulag denetle`.
  İndirme gereken her adım önce boyutu söyler ve onay ister (--evet: sormadan). İndirilen dosyalar kendi boş dizinine iner ve
  sağlama toplamı tutmadan kullanılmaz.
  ulag denetle            bütün parçaların sağlık denetimi (kod 0 = hepsi tamam)
<veri> = $XDG_DATA_HOME/ulag (yoksa ~/.local/share/ulag).
"""
import argparse, ctypes, hashlib, importlib.util, json, os, platform, shutil, subprocess, sys, tarfile, tempfile, urllib.request, zipfile

from . import ayar, sistem as SI

LLAMA_SURUM = "b11972"
LLAMA_URL = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_SURUM}/llama-{LLAMA_SURUM}-bin-ubuntu-cuda-12.8-x64.tar.gz"
# Ara katman bu sürümün başlıklarıyla derlenir (ulag/_llama_b11972); başka sürümün ikilileri kabul edilmez.
LLAMA_SHA = {
    "libllama.so.0.8.0": "0ef1c3739fe20381603ac92c2d9d70bac765390b13304bef01bfb131aadc52cd",
    "libggml.so.0.28.0": "207cfc7c4b4b957a0e6f330cd2678290eae05508da23d8ed59b4b7fc0a828390",
    "libggml-base.so.0.28.0": "a1a5cec44f183e7de73456e04a7c7e47a0e21d7c0e39d7f4e35a7f3230f00709",
    "libggml-cuda.so": "63518bc56bdd8e003b2e67e2c9be8c6e57f43824adad4a4982d4f1452618a88d",
}
LLAMA_BAG = {"libllama.so": "libllama.so.0", "libllama.so.0": "libllama.so.0.8.0", "libggml.so": "libggml.so.0",
             "libggml.so.0": "libggml.so.0.28.0", "libggml-base.so": "libggml-base.so.0", "libggml-base.so.0": "libggml-base.so.0.28.0"}
PIPER_SES = {   # rhasspy/piper-voices, tr_TR-dfki-medium (ses lisansı CC BY-NC-SA 4.0: ticari olmayan kullanım)
    "tr_TR-dfki-medium.onnx": ("https://huggingface.co/rhasspy/piper-voices/resolve/main/tr/tr_TR/dfki/medium/tr_TR-dfki-medium.onnx",
                               "2844717f524ab965d3fe86e60562cbb601d3e456836efcc2196cc3a14112a8fb"),
    "tr_TR-dfki-medium.onnx.json": ("https://huggingface.co/rhasspy/piper-voices/resolve/main/tr/tr_TR/dfki/medium/tr_TR-dfki-medium.onnx.json",
                                    "13ebd7810f1b61b5027583cf3131a0a233b6ea81c38f2200ebc4ff41c3cca039"),
}
# S11c (Windows): llama.cpp'nin aynı sürümünün Windows CUDA arşivi ve önceden çapraz derlenmiş ara katman (ulag/_win/brain_shim.dll).
# Arşiv adı ve sağlama toplamları sürüm sayfasından doğrulanınca doldurulur; boşsa Windows kurulumu açık hata verir.
LLAMA_URL_WIN = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_SURUM}/llama-{LLAMA_SURUM}-bin-win-cuda-12.4-x64.zip"
LLAMA_ZIP_SHA_WIN = "2c8b6e789650f836291e7b1732dc6c11f6b3a1cf86440fc19d14caa2f55237bd"     # GitHub sürüm sayfası (30 Kas doğrulandı)
LLAMA_SHA_WIN = {           # ara katman bu üçünün dışa aktarımlarıyla bağlandı (ulag/_win/DERLEME.txt)
    "llama.dll": "87b392d9692635b5338988d3ac28e4641a273135b074379dbd883097b1e11fe2",
    "ggml.dll": "c378f193512cbc64afe120838f7599ca388662397c80ef63325e4281cd7f6dd8",
    "ggml-base.dll": "cd60f40a7095d2f288a2d3215b733be4c7ee403dfd94fdd96a07202dabe94e26",
    "ggml-cuda.dll": "d65effdcef92dc84a6cc82901ab144b45999c3c1d0e303a711f0c4e0eee42601",
    "libomp.dll": "a12116ba72d1d6820407cf30be23da04ce79d6bb8a71a5ee71759c5a1faa6f1c",
}
SHIM_WIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_win", "brain_shim.dll")
SHIM_WIN_SHA = "e8e8d91c99c2195d32bd4ba6b5d0b52732e2e5f354f08eab4bf815fa99bd22dd"          # scripts/win_shim_derle.py çıktısı
WIN = os.name == "nt"
HF_DEPO = "enescobann/ulag-repo"      # model bankası (yalnız başkalarının modelleri; kart depoda)
PAKET_ALT = "paket"
PY_MODULLER = (("numpy", "numpy"), ("msgpack", "msgpack"), ("onnxruntime", "onnxruntime"), ("sherpa_onnx", "sherpa-onnx"),
               ("tokenizers", "tokenizers"), ("soxr", "soxr"), ("sounddevice", "sounddevice"), ("livekit.rtc", "livekit"))
HERE = os.path.dirname(os.path.abspath(__file__))


class KurulumHatasi(RuntimeError):
    pass


def _sha(p, blok=1 << 22):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(blok), b""): h.update(b)
    return h.hexdigest()


def _mb(n): return f"{n / 1e6:,.0f} MB".replace(",", ".")


def _onay(soru, evet):
    if evet: return True
    if not SI.uc_mu(): raise KurulumHatasi(f"{soru} — etkileşimsiz uçbirim; onay için --evet ver")
    return input(f"{soru} [e/H] ").strip().lower() in ("e", "evet", "y", "yes")


def _boyut_url(url):
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=30)
        return int(r.headers.get("Content-Length") or 0) or None
    except Exception:
        return None


def _indir(url, hedef):
    os.makedirs(os.path.dirname(hedef), exist_ok=True)
    with urllib.request.urlopen(url, timeout=60) as r, open(hedef + ".part", "wb") as f:
        top = int(r.headers.get("Content-Length") or 0); n = 0
        while True:
            b = r.read(1 << 20)
            if not b: break
            f.write(b); n += len(b)
            if top: print(f"\r  {os.path.basename(hedef)}: {100 * n // top}% ({_mb(n)} / {_mb(top)})", end="", flush=True)
    print(); os.replace(hedef + ".part", hedef)
    return hedef


# ------------------------------------------------------------------------------------------------ denetimler
def _gcc():
    return shutil.which("gcc") or shutil.which("cc")


def _nvidia():
    if not shutil.which("nvidia-smi"): return None
    try:
        q = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                           capture_output=True, text=True, timeout=10).stdout.strip()
        return q.splitlines()[0] if q else None
    except Exception:
        return None


def _modul_var(ad):
    try:
        if importlib.util.find_spec(ad) is not None: return True
    except (ImportError, ValueError): return False
    if ad == "sherpa_onnx":                      # geliştirme ortamı: ayrı site-packages (ulag/ayar.py sherpa_site; ear_sherpa da oradan yükler)
        site = ayar.yol("sherpa_site")
        return bool(site) and os.path.isdir(os.path.join(site, "sherpa_onnx"))
    return False


def _llama_tamam(d):
    if WIN: return bool(d) and bool(LLAMA_SHA_WIN) and all(os.path.isfile(os.path.join(d, f)) for f in LLAMA_SHA_WIN)
    return bool(d) and all(os.path.isfile(os.path.join(d, f)) for f in list(LLAMA_SHA) + ["libllama.so"])


def _llama_kopyala_win(kaynak, hedef):
    """Windows: zip (ya da dizin) → llama.dll, ggml*.dll, LICENSE düz olarak; sağlama toplamları denetlenir."""
    istenen = lambda b: b in LLAMA_SHA_WIN or (b.startswith("ggml-cpu-") and b.endswith(".dll")) or b.startswith("LICENSE")
    tmp = hedef + ".yeni"; shutil.rmtree(tmp, ignore_errors=True); os.makedirs(tmp)
    if os.path.isdir(kaynak):
        for b in os.listdir(kaynak):
            if istenen(b) and os.path.isfile(os.path.join(kaynak, b)): shutil.copy2(os.path.join(kaynak, b), os.path.join(tmp, b))
    else:
        with zipfile.ZipFile(kaynak) as z:
            for m in z.infolist():
                b = os.path.basename(m.filename)
                if m.is_dir() or not istenen(b): continue
                with z.open(m) as src, open(os.path.join(tmp, b), "wb") as dst: shutil.copyfileobj(src, dst)
    hatalar = [f"eksik: {b}" if not os.path.isfile(os.path.join(tmp, b)) else f"sağlama toplamı tutmuyor: {b}"
               for b, h in LLAMA_SHA_WIN.items() if not os.path.isfile(os.path.join(tmp, b)) or _sha(os.path.join(tmp, b)) != h]
    if hatalar: raise KurulumHatasi(f"llama.cpp {LLAMA_SURUM} Windows dosyaları beklenenden farklı ({kaynak}):\n  " + "\n  ".join(hatalar))
    if os.path.isdir(hedef): shutil.rmtree(hedef)
    os.replace(tmp, hedef)


# ------------------------------------------------------------------------------------------------ adımlar
def _llama_kopyala(kaynak, hedef):
    """Gerekli kütüphaneleri (libllama, libggml*, LICENSE) kaynaktan (dizin ya da .tar.gz) hedefe düz olarak alır; bağlantıları yeniden
    kurar; sağlama toplamlarını denetler."""
    istenen = lambda b: (b.startswith(("libllama.so", "libggml")) and ".so" in b) or b == "LICENSE"
    tmp = hedef + ".yeni"; shutil.rmtree(tmp, ignore_errors=True); os.makedirs(tmp)
    if os.path.isdir(kaynak):
        for b in os.listdir(kaynak):
            p = os.path.join(kaynak, b)
            if istenen(b) and not os.path.islink(p) and os.path.isfile(p): shutil.copy2(p, os.path.join(tmp, b))
    else:
        with tarfile.open(kaynak) as t:
            for m in t.getmembers():
                b = os.path.basename(m.name)
                if not m.isfile() or not istenen(b): continue
                with t.extractfile(m) as src, open(os.path.join(tmp, b), "wb") as dst: shutil.copyfileobj(src, dst)
    for ad, hedef_ad in LLAMA_BAG.items():
        p = os.path.join(tmp, ad)
        if not os.path.lexists(p): os.symlink(hedef_ad, p)
    hatalar = []
    for b, h in LLAMA_SHA.items():
        p = os.path.join(tmp, b)
        if not os.path.isfile(p): hatalar.append(f"eksik: {b}")
        elif _sha(p) != h: hatalar.append(f"sağlama toplamı tutmuyor: {b}")
    if hatalar:
        raise KurulumHatasi(f"llama.cpp {LLAMA_SURUM} dosyaları beklenenden farklı ({kaynak}):\n  " + "\n  ".join(hatalar))
    if os.path.isdir(hedef): shutil.rmtree(hedef)
    os.replace(tmp, hedef)


def llama_kur(veri, kaynak=None, evet=False):
    hedef = os.path.join(veri, f"llama-{LLAMA_SURUM}")
    if WIN:
        if not LLAMA_URL_WIN or not LLAMA_SHA_WIN: raise KurulumHatasi("bu sürümde Windows llama.cpp arşivi tanımlı değil")
        if kaynak is None and _llama_tamam(hedef) and all(_sha(os.path.join(hedef, b)) == h for b, h in LLAMA_SHA_WIN.items()):
            print(f"✓ llama.cpp {LLAMA_SURUM} zaten kurulu: {hedef}"); return hedef
        if kaynak is None:
            n = _boyut_url(LLAMA_URL_WIN)
            if not _onay(f"llama.cpp {LLAMA_SURUM} Windows CUDA arşivi indirilecek ({_mb(n) if n else 'boyut bilinmiyor'}; {LLAMA_URL_WIN})", evet):
                raise KurulumHatasi("llama.cpp indirmesi onaylanmadı (yerel kopya için --llama-kaynak)")
            ind = tempfile.mkdtemp(prefix="indirme_llama_", dir=veri)
            kaynak = _indir(LLAMA_URL_WIN, os.path.join(ind, os.path.basename(LLAMA_URL_WIN)))
        if os.path.isfile(kaynak) and _sha(kaynak) != LLAMA_ZIP_SHA_WIN:
            raise KurulumHatasi(f"llama.cpp Windows arşivinin sağlama toplamı tutmuyor (kullanılmadı: {kaynak})")
        _llama_kopyala_win(kaynak, hedef)
        print(f"✓ llama.cpp {LLAMA_SURUM} kütüphaneleri: {hedef}")
        return hedef
    if kaynak is None and _llama_tamam(hedef) and all(_sha(os.path.join(hedef, b)) == h for b, h in LLAMA_SHA.items()):
        print(f"✓ llama.cpp {LLAMA_SURUM} zaten kurulu: {hedef}"); return hedef
    if kaynak is None:
        n = _boyut_url(LLAMA_URL)
        if not _onay(f"llama.cpp {LLAMA_SURUM} CUDA arşivi indirilecek ({_mb(n) if n else 'boyut bilinmiyor'}; {LLAMA_URL})", evet):
            raise KurulumHatasi("llama.cpp indirmesi onaylanmadı (yerel kopya için --llama-kaynak)")
        ind = tempfile.mkdtemp(prefix="indirme_llama_", dir=veri)            # indirilen dosya kendi boş dizininde
        kaynak = _indir(LLAMA_URL, os.path.join(ind, os.path.basename(LLAMA_URL)))
    _llama_kopyala(kaynak, hedef)
    print(f"✓ llama.cpp {LLAMA_SURUM} kütüphaneleri: {hedef}")
    return hedef


def shim_derle(llama_dizini):
    if WIN:                                                   # S11c: Windows'ta derleyici beklenmez; önceden derlenmiş DLL
        if not os.path.isfile(SHIM_WIN): raise KurulumHatasi(f"önceden derlenmiş ara katman pakette yok: {SHIM_WIN}")
        if SHIM_WIN_SHA and _sha(SHIM_WIN) != SHIM_WIN_SHA: raise KurulumHatasi("ara katman DLL'inin sağlama toplamı tutmuyor")
        cikti = os.path.join(llama_dizini, "brain_shim.dll"); shutil.copy2(SHIM_WIN, cikti)
        print(f"✓ beyin ara katmanı (önceden derlenmiş): {cikti}"); return cikti
    cc = _gcc()
    if not cc: raise KurulumHatasi("C derleyicisi yok (beyin ara katmanı için gcc gerekir): sudo apt install gcc")
    cikti = os.path.join(llama_dizini, "libbrain_shim.so")
    cmd = [cc, "-O2", "-std=c11", "-D_POSIX_C_SOURCE=199309L", "-fPIC", "-shared", "-Wall", "-Wno-unused-parameter",
           "-I", os.path.join(HERE, f"_llama_{LLAMA_SURUM}"), os.path.join(HERE, "brain_shim.c"), "-o", cikti,
           "-L", llama_dizini, "-lllama", "-lggml", "-lggml-base", "-Wl,-rpath,$ORIGIN", "-lm"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0: raise KurulumHatasi("ara katman derlenemedi:\n" + r.stderr[-3000:])
    print(f"✓ beyin ara katmanı derlendi: {cikti}")
    return cikti


def paket_kur(veri, paket=None, hf_depo=None, evet=False):
    from . import paket as P
    if paket:
        p = P.yukle(paket, "tam"); print(f"✓ model paketi (yerel): {p.kok}"); return p.kok
    depo = hf_depo or HF_DEPO
    if not depo:
        raise KurulumHatasi("model paketinin HF deposu henüz yayımlanmadı; yerel paket dizinini --paket DİZİN ile ver "
                            "(ya da --hf-depo KULLANICI/AD)")
    hedef = os.path.join(veri, PAKET_ALT)
    try: return P.yukle(hedef, "tam").kok if os.path.isfile(os.path.join(hedef, "manifest.json")) else _paket_indir(depo, hedef, evet)
    except P.PaketHatasi: return _paket_indir(depo, hedef, evet)


def _paket_indir(depo, hedef, evet):
    from . import paket as P
    try: from huggingface_hub import HfApi, snapshot_download
    except ImportError: raise KurulumHatasi("huggingface_hub kurulu değil: pip install huggingface_hub")
    bilgi = HfApi().model_info(depo, files_metadata=True)
    top = sum((s.size or 0) for s in bilgi.siblings)
    if not _onay(f"model paketi indirilecek: {depo} ({_mb(top)})", evet): raise KurulumHatasi("paket indirmesi onaylanmadı")
    snapshot_download(depo, local_dir=hedef)
    p = P.yukle(hedef, "tam"); print(f"✓ model paketi: {p.kok}")
    return p.kok


def piper_kur(veri, ses=None, evet=False):
    if not _modul_var("ulag_piper"):
        print("✗ TTS eklentisi (ulag_piper) kurulu değil; Piper sesi atlandı (önce: pip install ./ulag_piper, sonra ulag kur yeniden)"); return None
    if ses:
        if not os.path.isfile(ses) or not os.path.isfile(ses + ".json"): raise KurulumHatasi(f"Piper sesi ya da .json'u yok: {ses}")
        print(f"✓ Piper sesi (yerel): {ses}"); return os.path.abspath(ses)
    d = os.path.join(veri, "piper"); hedef = os.path.join(d, "tr_TR-dfki-medium.onnx")
    if all(os.path.isfile(os.path.join(d, f)) and _sha(os.path.join(d, f)) == h for f, (_, h) in PIPER_SES.items()):
        print(f"✓ Piper sesi zaten kurulu: {hedef}"); return hedef
    n = sum(_boyut_url(u) or 0 for u, _ in PIPER_SES.values())
    if not _onay(f"Piper sesi tr_TR-dfki-medium indirilecek ({_mb(n) if n else '~63 MB'}; lisans CC BY-NC-SA 4.0, ticari değil)", evet):
        raise KurulumHatasi("Piper sesi indirmesi onaylanmadı (yerel dosya için --piper-ses)")
    ind = tempfile.mkdtemp(prefix="indirme_piper_", dir=veri)
    for f, (u, h) in PIPER_SES.items():
        p = _indir(u, os.path.join(ind, f))
        if _sha(p) != h: raise KurulumHatasi(f"indirilen {f} sağlama toplamı tutmuyor (kullanılmadı: {p})")
    os.makedirs(d, exist_ok=True)
    for f in PIPER_SES: os.replace(os.path.join(ind, f), os.path.join(d, f))
    os.rmdir(ind)
    print(f"✓ Piper sesi: {hedef}")
    return hedef


def kur(a):
    veri = ayar.veri_dizini(); os.makedirs(veri, exist_ok=True)
    print(f"kurulum dizini: {veri}")
    if platform.system() not in ("Linux", "Windows") or platform.machine() not in ("x86_64", "AMD64"):
        raise KurulumHatasi(f"yalnız Linux ve Windows x86_64 destekleniyor (bu makine {platform.system()} {platform.machine()})")
    gpu = _nvidia()
    print(f"{'✓' if gpu else '✗'} NVIDIA: {gpu or 'nvidia-smi bulunamadı (beyin CUDA ister; sürücüyü kurun)'}")
    eksik = [pip for mod, pip in PY_MODULLER if not _modul_var(mod)]
    if eksik: raise KurulumHatasi(f"Python bağımlılıkları eksik: {', '.join(eksik)} (pip install ile paketi bağımlılıklarıyla kurun)")
    ll = llama_kur(veri, a.llama_kaynak, a.evet)
    shim = shim_derle(ll)
    pk = paket_kur(veri, a.paket, a.hf_depo, a.evet)
    ses = piper_kur(veri, a.piper_ses, a.evet)
    p = ayar.yaz({"llama_dizini": ll, "shim": shim, "paket": pk, "piper_ses": ses})
    print(f"✓ ayarlar yazıldı: {p}\n")
    return denetle()


# ------------------------------------------------------------------------------------------------ sağlık denetimi
def denetle(paket_tam=True):
    """Her satır: ✓ / ✗ / · (isteğe bağlı). Dönüş: 0 = zorunlu parçaların hepsi tamam, 1 = eksik var."""
    kotu = 0

    def satir(ok, ad, ayrinti, zorunlu=True):
        nonlocal kotu
        if not ok and zorunlu: kotu += 1
        print(f"{'✓' if ok else ('✗' if zorunlu else '·')} {ad}: {ayrinti}")

    satir(sys.version_info >= (3, 10), "Python", sys.version.split()[0] + f" ({sys.executable})")
    for mod, pip in PY_MODULLER:
        satir(_modul_var(mod), f"modül {mod}", "var" if _modul_var(mod) else f"yok → pip install {pip}")
    try:
        import sounddevice as sd
        gi, go = sd.default.device
        ad = lambda i: sd.query_devices(i)["name"] if i is not None and i >= 0 else "yok"
        satir(True, "ses aygıtları", f"giriş: {ad(gi)} · çıkış: {ad(go)}")
        from .cihaz import aygit_kimligi
        dek, kay = ayar.d_ek_oku(*aygit_kimligi(ad(gi), ad(go))[:2])
        satir(kay is not None, "gecikme düzeltmesi", f"{dek:+.1f} ms ({kay})" if kay else "ölçülmedi → ulag gecikme (hoparlörle kullanımda önerilir)", zorunlu=False)
    except Exception as e:
        satir(False, "ses aygıtları", f"PortAudio açılamadı ({e})" + ("" if WIN else "; sudo apt install libportaudio2"))
    gpu = _nvidia(); satir(bool(gpu), "NVIDIA", gpu or "nvidia-smi yok")
    from . import brain as B
    rt = os.path.join("cuda_runtime", "bin", "cudart64_12.dll") if WIN else "cuda_runtime/lib/libcudart.so.12"
    nv = [d for d in B._nv_dizinleri() if os.path.exists(os.path.join(d, rt))]
    import ctypes.util
    sistem_cuda = None if nv else ctypes.util.find_library("cudart")
    satir(bool(nv or sistem_cuda), "CUDA 12 çalışma zamanı", nv[0] if nv else (sistem_cuda or 'yok → pip install "ulag[cuda]"'))
    ll, kay = ayar.kaynak("llama_dizini")
    satir(_llama_tamam(ll), f"llama.cpp {LLAMA_SURUM}", f"{ll} ({kay})" if ll else "yok → ulag kur")
    sh, kay = ayar.kaynak("shim")
    shim_ok = bool(sh) and os.path.isfile(sh)
    if shim_ok and _llama_tamam(ll):
        try:
            B.BACKEND_DIR, B.LIB_PATH = ll, sh; B._load_lib(); ayr = f"{sh} ({kay}); yüklendi"
        except Exception as e: shim_ok = False; ayr = f"{sh}: yüklenemedi ({str(e)[:200]})"
    else: ayr = f"{sh} ({kay})" if sh else "yok → ulag kur"
    satir(shim_ok, "beyin ara katmanı", ayr)
    pk, kay = ayar.kaynak("paket")
    if pk:
        from . import paket as P
        try: p = P.yukle(pk, "tam" if paket_tam else "boyut"); satir(True, "model paketi", f"{p.kok} ({kay}) · profil {p.profil} · {len(p.m['dosyalar'])} dosya")
        except P.PaketHatasi as e: satir(False, "model paketi", f"{pk}: {e}")
    else: satir(False, "model paketi", "yok → ulag kur --paket DİZİN")
    eklenti = _modul_var("ulag_piper") and _modul_var("piper")
    satir(eklenti, "TTS eklentisi (ulag_piper + piper-tts)", "var" if eklenti else "yok → pip install ./ulag_piper (GPL-3.0; ayrı dağıtım)")
    if eklenti:
        ses, kay = ayar.kaynak("piper_ses")
        satir(bool(ses) and os.path.isfile(ses) and os.path.isfile(ses + ".json"), "Piper sesi", f"{ses} ({kay})" if ses else "yok → ulag kur")
    if shutil.which("wpctl"):
        for ad, hedef in (("mikrofon", "@DEFAULT_AUDIO_SOURCE@"), ("hoparlör", "@DEFAULT_AUDIO_SINK@")):
            try:
                v = subprocess.run(["wpctl", "get-volume", hedef], capture_output=True, text=True, timeout=5).stdout.strip()
                sessiz = "MUTED" in v or v.endswith(" 0.00")
                satir(not sessiz, f"{ad} düzeyi", v + (f" → wpctl set-mute {hedef} 0" if sessiz else ""), zorunlu=False)
            except Exception: pass
    print("\nsonuç: " + ("hazır (python -m ulag ya da ulag ile başlat)" if not kotu else f"{kotu} zorunlu parça eksik"))
    return 0 if not kotu else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ulag kur", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--paket", help="yerel model paketi dizini (manifest.json'lı)")
    ap.add_argument("--hf-depo", help="model paketinin HF deposu (KULLANICI/AD)")
    ap.add_argument("--llama-kaynak", help=f"llama.cpp {LLAMA_SURUM} CUDA ikilileri: yerel dizin ya da sürüm arşivi (.tar.gz)")
    ap.add_argument("--piper-ses", help="yerel Piper ses dosyası (.onnx; yanında .onnx.json)")
    ap.add_argument("--evet", action="store_true", help="indirmeler için sormadan onay ver")
    a = ap.parse_args(argv)
    try: return kur(a)
    except KurulumHatasi as e:
        print(f"HATA: {e}"); return 1
