"""ulag/ayar.py — çalışma anı yolları (S10f, 28 Kas 2026): makineye özgü sabit yollar tek yerde.

Her anahtar şu sırayla çözülür:
  1. ortam değişkeni (ULAG_<ANAHTAR>, ör. ULAG_LLAMA_DIZINI);
  2. ayar dosyası: $XDG_CONFIG_HOME/ulag/ayar.json (yoksa ~/.config/ulag/ayar.json); `ulag kur` yazar;
  3. geliştirme varsayılanı (ulag_duzenek/_gelistirme.py; yalnız araştırma deposunda ve yalnız o yol varsa).
Hiçbiri yoksa yol() None döner; çağıran açık bir hata verir ("önce `ulag kur`").

Anahtarlar:
  paket         model paketi dizini (manifest.json'lı; ulag.paket). Kütüphane ve komut satırı kullanır; deney düzeneği yalnız ULAG_PAKET'e bakar.
  llama_dizini  llama.cpp b11972 paylaşımlı kütüphaneleri (libllama.so, libggml*.so; CUDA arka ucu dahil)
  shim          libbrain_shim.so (ulag/brain_shim.c'den derlenir; `ulag kur` derler)
  piper_ses     Piper ses modeli (.onnx; yanında .onnx.json). Yalnız TTS eklentisi (ulag_piper) kullanır.
  sherpa_site   sherpa_onnx'un normal içe aktarımla bulunamadığı geliştirme ortamı için ek site-packages (kurulumda gerekmez)

Yol olmayan tek ayar: aygıta göre döngü gecikmesi düzeltmesi (`ulag gecikme` ölçer ve yazar; d_ek_oku / d_ek_yaz). Ortamda
ULAG_D_EK_MS verilirse her aygıt için o kullanılır.
"""
import json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try: from ulag_duzenek import _gelistirme as _G                                  # yalnız araştırma deposunda (dağıtıma girmez)
except ImportError: _G = None
GELISTIRME = dict(getattr(_G, "YOLLAR", {}))


def gelistirme(ad, varsayilan=None):
    """Geliştirme makinesine özgü bir değer (ulag_duzenek/_gelistirme.py); dosya yoksa varsayılan."""
    return getattr(_G, ad, varsayilan)
ANAHTARLAR = ("paket", "llama_dizini", "shim", "piper_ses", "sherpa_site")


def ayar_dizini():
    """Linux: $XDG_CONFIG_HOME/ulag (yoksa ~/.config/ulag). Windows: %APPDATA%\\ulag (S11c)."""
    if os.name == "nt" and not os.environ.get("XDG_CONFIG_HOME"):
        return os.path.join(os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming"), "ulag")
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"), "ulag")


def veri_dizini():
    """Kurulumun indirdiği / derlediği dosyalar ve canlı kayıtlar: $XDG_DATA_HOME/ulag (yoksa ~/.local/share/ulag).
    Windows: %LOCALAPPDATA%\\ulag (S11c)."""
    if os.name == "nt" and not os.environ.get("XDG_DATA_HOME"):
        return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local"), "ulag")
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"), "ulag")


def ayar_dosyasi():
    return os.path.join(ayar_dizini(), "ayar.json")


def oku():
    try:
        with open(ayar_dosyasi(), encoding="utf-8") as f: d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def yaz(guncel):
    """Ayar dosyasına anahtarları ekler / günceller (öteki anahtarlar korunur). Dönüş: dosya yolu."""
    bilinmeyen = set(guncel) - set(ANAHTARLAR)
    if bilinmeyen: raise KeyError(f"bilinmeyen ayar: {sorted(bilinmeyen)}")
    d = oku(); d.update({k: v for k, v in guncel.items() if v is not None})
    os.makedirs(ayar_dizini(), exist_ok=True); p = ayar_dosyasi()
    with open(p + ".tmp", "w", encoding="utf-8") as f: json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)
    return p


def _aygit_anahtari(giris, cikis):
    return f"{giris} -> {cikis}"


def d_ek_oku(giris, cikis):
    """(ms, nereden): giriş / çıkış aygıt adları için kayıtlı döngü gecikmesi düzeltmesi. Kayıt yoksa (0.0, None)."""
    v = os.environ.get("ULAG_D_EK_MS")
    if v:
        try: return float(v), "ortam"
        except ValueError: pass
    k = (oku().get("gecikme") or {}).get(_aygit_anahtari(giris, cikis))
    if isinstance(k, dict) and isinstance(k.get("d_ek_ms"), (int, float)): return float(k["d_ek_ms"]), "ayar"
    return 0.0, None


def d_ek_yaz(giris, cikis, d_ek_ms, **ek):
    """Aygıt çiftinin düzeltmesini ayar dosyasına yazar (öteki anahtarlar korunur). ek: ölçüm özeti (D, oynama, tarih…)."""
    d = oku(); g = d.get("gecikme") if isinstance(d.get("gecikme"), dict) else {}
    g[_aygit_anahtari(giris, cikis)] = {"d_ek_ms": round(float(d_ek_ms), 2), **ek}; d["gecikme"] = g
    os.makedirs(ayar_dizini(), exist_ok=True); p = ayar_dosyasi()
    with open(p + ".tmp", "w", encoding="utf-8") as f: json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)
    return p


def kaynak(anahtar):
    """(değer, nereden) — nereden: 'ortam' | 'ayar' | 'geliştirme' | None."""
    if anahtar not in ANAHTARLAR: raise KeyError(anahtar)
    v = os.environ.get("ULAG_" + anahtar.upper())
    if v: return v, "ortam"
    v = oku().get(anahtar)
    if v: return v, "ayar"
    v = GELISTIRME.get(anahtar)
    if v and os.path.exists(v): return v, "geliştirme"
    return None, None


def yol(anahtar, varsayilan=None):
    v, _ = kaynak(anahtar)
    return v if v else varsayilan
