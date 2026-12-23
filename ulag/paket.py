"""ulag/paket.py — S10a (MIMARI §7 S10, report/mimari/s10/S10_plan.md): paket v1 (köprü `metin`).

Paket bir dizindir: `manifest.json` + parça dosyaları. Manifestte:
  surum (biçim sürümü), kopru ("metin"), parcalar {ad: göreli yol}, dosyalar {göreli yol: {sha256, boyut}},
  ayarlar {profil, politika (o profilin Policy alanları), beyin {n_ctx, ...}}, sistem_istemi {ad, metin, sha256},
  lisanslar [{parca, lisans, kaynak, atif}], uretim {tarih, omni_commit, llama_cpp}.
TTS pakete girmez (eklenti; MIMARI §0).

Yükleyici açıkça hata verir (PaketHatasi): biçim sürümü ya da köprü türü tanınmıyorsa, dosya eksikse, boyut ya da sağlama toplamı
tutmuyorsa, manifestteki politika bugünkü kodun aynı profildeki politikasından farklıysa (paket başka bir kod sürümüyle üretilmiş).

Etkin paket: ULAG_PAKET ortam değişkeni (dizin). Yoksa modüller bugünkü sabit yollarını kullanır (deneyler bozulmaz).
  python -m ulag.paket denetle <dizin>          # tam denetim (sağlama toplamları dahil)
"""
import dataclasses as dc, hashlib, json, os, sys

SURUM = 1
KOPRULER = ("metin",)
PARCA_ADLARI = ("beyin", "kulak")          # zorunlu. beyin: GGUF dosyası; kulak: içinde seda/ olan dizin (ear_sherpa.CFG düzeni)
# isteğe bağlı: vad (silero_vad.onnx; yoksa silero_vad paketinden)
DENETIM = ("tam", "boyut")


class PaketHatasi(Exception):
    pass


def sha256(path, blok=1 << 22):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(blok), b""): h.update(b)
    return h.hexdigest()


ONBELLEK = os.path.join(os.path.expanduser("~"), ".cache", "ulag", "sha256.json")   # gerçek yol → [boyut, mtime_ns, sha256]


def _sha_onbellekli(p, kok):
    """Tam denetim her açılışta 2,9 GB'ı okumasın (17 s): gerçek yolun boyutu ve değişme zamanı önbellektekiyle aynıysa kayıtlı özet.
    Dosya değişirse (boyut ya da mtime) yeniden hesaplanır. Önbellek okunamazsa ya da yazılamazsa her seferinde hesaplanır."""
    gp = os.path.realpath(p); st = os.stat(gp); anahtar = [st.st_size, st.st_mtime_ns]
    try: ob = json.load(open(ONBELLEK, encoding="utf-8"))
    except (OSError, ValueError): ob = {}
    if ob.get(gp, [None])[:2] == anahtar: return ob[gp][2]
    h = sha256(gp); ob[gp] = anahtar + [h]
    try:
        os.makedirs(os.path.dirname(ONBELLEK), exist_ok=True)
        with open(ONBELLEK + ".tmp", "w", encoding="utf-8") as f: json.dump(ob, f)
        os.replace(ONBELLEK + ".tmp", ONBELLEK)
    except OSError: pass
    return h


def dosyalari_listele(kok, rel):
    """Parça yolu dosyaysa kendisi, dizinse altındaki bütün dosyalar (sıralı; bağlantılar izlenir)."""
    p = os.path.join(kok, rel)
    if os.path.isfile(p): return [rel]
    out = []
    for d, _, fs in os.walk(p, followlinks=True):
        out += [os.path.relpath(os.path.join(d, f), kok) for f in fs]
    return sorted(out)


def politika(profil):
    from . import turn as T
    return json.loads(json.dumps(dc.asdict(T.policy_for(profil)), default=str))      # manifestle aynı biçim (demet → liste)


class Paket:
    def __init__(self, kok, m):
        self.kok = os.path.abspath(kok); self.m = m

    def yol(self, ad):
        if ad not in self.m["parcalar"]: raise PaketHatasi(f"pakette '{ad}' parçası yok ({self.kok})")
        return os.path.join(self.kok, self.m["parcalar"][ad])

    @property
    def profil(self): return self.m["ayarlar"]["profil"]

    @property
    def sistem_istemi(self): return self.m["sistem_istemi"]

    def ayar(self, *anahtar, varsayilan=None):
        d = self.m["ayarlar"]
        for k in anahtar:
            if not isinstance(d, dict) or k not in d: return varsayilan
            d = d[k]
        return d


def yukle(kok, denetim="tam"):
    if denetim not in DENETIM: raise ValueError(f"denetim {DENETIM} içinden olmalı")
    mp = os.path.join(kok, "manifest.json")
    if not os.path.isfile(mp): raise PaketHatasi(f"manifest yok: {mp}")
    try: m = json.load(open(mp, encoding="utf-8"))
    except json.JSONDecodeError as e: raise PaketHatasi(f"manifest okunamadı: {e}")
    if m.get("surum") != SURUM: raise PaketHatasi(f"paket biçim sürümü {m.get('surum')!r}; bu kod yalnız {SURUM} okur")
    if m.get("kopru") not in KOPRULER: raise PaketHatasi(f"köprü türü {m.get('kopru')!r} desteklenmiyor (v1: {KOPRULER})")
    eksik_parca = [a for a in PARCA_ADLARI if a not in m.get("parcalar", {})]
    if eksik_parca: raise PaketHatasi(f"manifestte parça eksik: {eksik_parca}")
    hatalar = []
    for rel, bilgi in m["dosyalar"].items():
        p = os.path.join(kok, rel)
        if not os.path.isfile(p): hatalar.append(f"eksik: {rel}"); continue
        if os.path.getsize(p) != bilgi["boyut"]: hatalar.append(f"boyut tutmuyor: {rel} ({os.path.getsize(p)} ≠ {bilgi['boyut']})"); continue
        if denetim == "tam" and _sha_onbellekli(p, kok) != bilgi["sha256"]: hatalar.append(f"sağlama toplamı tutmuyor: {rel}")
    for ad, rel in m["parcalar"].items():
        if not any(f == rel or f.startswith(rel.rstrip("/") + "/") for f in m["dosyalar"]):
            hatalar.append(f"'{ad}' parçasının ({rel}) dosya kaydı yok")
    if hatalar: raise PaketHatasi("paket bozuk:\n  " + "\n  ".join(hatalar))
    ist = m.get("sistem_istemi", {})
    if hashlib.sha256(ist.get("metin", "").encode()).hexdigest()[:16] != ist.get("sha256"):
        raise PaketHatasi("sistem istemi sağlama toplamı tutmuyor")
    kod = politika(m["ayarlar"]["profil"]); pk = m["ayarlar"]["politika"]
    farkli = sorted(k for k in set(kod) | set(pk) if k not in ("sys_text", "arac_hizli") and kod.get(k) != pk.get(k))   # oturum ayarları (S9: araçlar)
    if farkli:
        raise PaketHatasi("paketin sıra ayarları bu kod sürümüyle uyuşmuyor (paket başka sürümle üretilmiş; paket_yap ile yeniden üretin): "
                          + ", ".join(f"{k}: paket {pk.get(k)!r} / kod {kod.get(k)!r}" for k in farkli[:12]))
    return Paket(kok, m)


_AKTIF = {}


def aktif():
    """ULAG_PAKET varsa o paket (süreç başına bir kez yüklenir; ULAG_PAKET_DENETIM=tam|boyut, varsayılan tam), yoksa None."""
    kok = os.environ.get("ULAG_PAKET")
    if not kok: return None
    if kok not in _AKTIF: _AKTIF[kok] = yukle(kok, os.environ.get("ULAG_PAKET_DENETIM", "tam"))
    return _AKTIF[kok]


def yol(ad, varsayilan):
    p = aktif()
    return p.yol(ad) if p else varsayilan


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "denetle": sys.exit(__doc__)
    try:
        p = yukle(sys.argv[2], "tam")
    except PaketHatasi as e:
        sys.exit(f"HATA: {e}")
    print(f"paket sağlam: {p.kok} · köprü {p.m['kopru']} · profil {p.profil} · {len(p.m['dosyalar'])} dosya")
