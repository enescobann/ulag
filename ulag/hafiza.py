"""ulag/hafiza.py — oturumlar arası hafıza, M1 (tasarım: hafıza planı §6.1, §6.4; kararlar 9 Ara ve 22 Ara).

Tek kullanıcı, yerel disk, tek dizin. Varsayılan yer: <veri dizini>/hafiza (Linux ~/.local/share/ulag/hafiza, Windows
%LOCALAPPDATA%\\ulag\\hafiza). Değiştirmek için: ULAG_HAFIZA_DIZINI ortam değişkeni ya da ayar.json'da "hafiza_dizini".

  hafiza/
    oturumlar.jsonl                      oturum başına bir satır: id, başlangıç, bitiş, mesaj sayısı, özet (M2 doldurur)
    oturumlar/<id>/mesajlar.json         oturumun bütün dökümü (yalnız metin; ses SAKLANMAZ); 60 gün sonra silinir
    kisilik.jsonl, genel_ozet.md         M2: oturum sonu çıkarımı yazar (kişilik / tercih kayıtları, genel özet)
    degisiklik.jsonl                     hafızaya yapılan her değişiklik (içerik değil: ne, ne zaman)

Kullanım: ulag hafiza goster | sil <id> | sil --hepsi | disa-aktar <dosya>;  Asistan(hafiza=False) ya da `ulag --hafiza kapali`
o oturumda ne okur ne yazar. M1 yalnız kaydeder; okuma (oturum başında blok) M2'de.
"""
import json, os, re, shutil, time

SAKLAMA_GUN = 60                                     # dökümler (karar 9 Ara); özetler ve kayıtlar kullanıcı silene dek kalır
_ID = re.compile(r"^\d{8}-\d{6}(-\d+)?$")


def dizin():
    from . import ayar
    d = os.environ.get("ULAG_HAFIZA_DIZINI") or ayar.oku().get("hafiza_dizini")
    return os.path.abspath(os.path.expanduser(d)) if d else os.path.join(ayar.veri_dizini(), "hafiza")


def _satirlar(yol):
    try:
        with open(yol, encoding="utf-8") as f: return [json.loads(l) for l in f if l.strip()]
    except OSError: return []


def _satirlari_yaz(yol, satirlar):
    with open(yol + ".tmp", "w", encoding="utf-8") as f:
        for s in satirlar: f.write(json.dumps(s, ensure_ascii=False) + "\n")
    os.replace(yol + ".tmp", yol)


def _gunluk(d, islem, **ek):
    with open(os.path.join(d, "degisiklik.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"zaman": time.strftime("%Y-%m-%d %H:%M:%S"), "islem": islem, **ek}, ensure_ascii=False) + "\n")


def bilgi_satiri(d=None):
    d = d or dizin()
    return (f"hafıza açık: konuşmalar {d} dizinine yalnız bu bilgisayarda kaydedilir (dökümler {SAKLAMA_GUN} gün). "
            f"Görmek / silmek: ulag hafiza goster | sil. Kapatmak: --hafiza kapali")


def ilk_bilgilendirme(d=None):
    """İlk açılışta tek satırlık bilgi (KVKK 10. madde: bilgilendirme). Daha önce verildiyse None."""
    d = d or dizin(); bayrak = os.path.join(d, ".bilgilendirildi")
    if os.path.exists(bayrak): return None
    os.makedirs(d, exist_ok=True)
    with open(bayrak, "w", encoding="utf-8") as f: f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n")
    return bilgi_satiri(d)


def kaydet(mesajlar, baslangic, bitis=None, d=None):
    """Oturumun dökümünü kaydet. mesajlar: OpenAI tarzı liste (sistem mesajı ve açık mesajlar atılır). Kullanıcı hiç konuşmadıysa
    kaydedilmez (None). Dönüş: oturum kimliği."""
    d = d or dizin(); bitis = time.time() if bitis is None else bitis
    ms = [{"role": m["role"], "content": m["content"]} for m in mesajlar
          if m.get("role") in ("user", "assistant") and not m.get("acik") and (m.get("content") or "").strip()]
    if not any(m["role"] == "user" for m in ms): return None
    os.makedirs(os.path.join(d, "oturumlar"), exist_ok=True)
    oid = time.strftime("%Y%m%d-%H%M%S", time.localtime(baslangic)); k = 1
    while os.path.exists(os.path.join(d, "oturumlar", oid + ("" if k == 1 else f"-{k}"))): k += 1
    oid += "" if k == 1 else f"-{k}"
    od = os.path.join(d, "oturumlar", oid); os.makedirs(od)
    with open(os.path.join(od, "mesajlar.json"), "w", encoding="utf-8") as f: json.dump(ms, f, ensure_ascii=False, indent=1)
    satir = {"id": oid, "baslangic": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(baslangic)),
             "bitis": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(bitis)), "n_mesaj": len(ms), "ozet": None}
    with open(os.path.join(d, "oturumlar.jsonl"), "a", encoding="utf-8") as f: f.write(json.dumps(satir, ensure_ascii=False) + "\n")
    _gunluk(d, "oturum_ekle", id=oid, n_mesaj=len(ms))
    temizle(d=d)
    return oid


def temizle(gun=SAKLAMA_GUN, simdi=None, d=None):
    """Saklama süresi geçen dökümleri sil (oturum satırı ve özeti kalır; 'dokum_silindi' işaretlenir). Dönüş: silinen kimlikler."""
    d = d or dizin(); simdi = time.time() if simdi is None else simdi
    od = os.path.join(d, "oturumlar"); silinen = []
    if not os.path.isdir(od): return silinen
    for ad in sorted(os.listdir(od)):
        if not _ID.match(ad): continue
        t = time.mktime(time.strptime(ad[:15], "%Y%m%d-%H%M%S"))
        if simdi - t > gun * 86400:
            shutil.rmtree(os.path.join(od, ad)); silinen.append(ad)
    if silinen:
        yol = os.path.join(d, "oturumlar.jsonl")
        _satirlari_yaz(yol, [dict(s, dokum_silindi=True) if s.get("id") in silinen else s for s in _satirlar(yol)])
        _gunluk(d, "saklama_suresi", silinen=silinen)
    return silinen


def goster(d=None):
    """Hafızanın tamamı (sözlük): dizin, oturumlar, kişilik kayıtları, genel özet."""
    d = d or dizin()
    oz = os.path.join(d, "genel_ozet.md")
    return {"dizin": d, "oturumlar": _satirlar(os.path.join(d, "oturumlar.jsonl")), "kisilik": _satirlar(os.path.join(d, "kisilik.jsonl")),
            "genel_ozet": open(oz, encoding="utf-8").read().strip() if os.path.exists(oz) else ""}


def dokum(oid, d=None):
    d = d or dizin()
    if not _ID.match(oid or ""): raise KeyError(oid)
    try: return json.load(open(os.path.join(d, "oturumlar", oid, "mesajlar.json"), encoding="utf-8"))
    except OSError: raise KeyError(oid)


def sil(kimlik, d=None):
    """Bir oturumu (dökümü ve satırı) ya da bir kişilik kaydını sil. Dönüş: ne silindi ('oturum' | 'kayit'); yoksa KeyError."""
    d = d or dizin()
    if _ID.match(kimlik or ""):
        yol = os.path.join(d, "oturumlar.jsonl"); S = _satirlar(yol)
        if not any(s.get("id") == kimlik for s in S) and not os.path.isdir(os.path.join(d, "oturumlar", kimlik)): raise KeyError(kimlik)
        if os.path.isdir(os.path.join(d, "oturumlar", kimlik)): shutil.rmtree(os.path.join(d, "oturumlar", kimlik))
        _satirlari_yaz(yol, [s for s in S if s.get("id") != kimlik]); _gunluk(d, "oturum_sil", id=kimlik)
        return "oturum"
    yol = os.path.join(d, "kisilik.jsonl"); K = _satirlar(yol)
    if not any(k.get("id") == kimlik for k in K): raise KeyError(kimlik)
    _satirlari_yaz(yol, [k for k in K if k.get("id") != kimlik]); _gunluk(d, "kayit_sil", id=kimlik)
    return "kayit"


def hepsini_sil(d=None):
    """'Beni unut': hafıza dizinindeki her şey silinir (dizin kalır, değişiklik günlüğüne tek satır). Dönüş: silinen öğe sayısı."""
    d = d or dizin()
    if not os.path.isdir(d): return 0
    n = 0
    for ad in os.listdir(d):
        if ad == ".bilgilendirildi": continue
        p = os.path.join(d, ad)
        shutil.rmtree(p) if os.path.isdir(p) else os.remove(p); n += 1
    _gunluk(d, "hepsini_sil", n=n)
    return n


def disa_aktar(yol, d=None):
    """Hafızanın tamamı (dökümler dahil) tek JSON dosyasına. Dönüş: yol."""
    d = d or dizin(); h = goster(d)
    h["dokumler"] = {}
    for s in h["oturumlar"]:
        try: h["dokumler"][s["id"]] = dokum(s["id"], d)
        except KeyError: pass
    h["disa_aktarma"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(yol, "w", encoding="utf-8") as f: json.dump(h, f, ensure_ascii=False, indent=1)
    return yol


def main(argv):
    """ulag hafiza goster [--dokum <id>] | sil <id> | sil --hepsi [--evet] | disa-aktar <dosya>"""
    import argparse
    ap = argparse.ArgumentParser(prog="ulag hafiza", description="Oturumlar arası hafıza: göster, sil, dışa aktar. Dizin: " + dizin())
    alt = ap.add_subparsers(dest="is_", required=True)
    g = alt.add_parser("goster", help="hafızadaki oturumlar, kayıtlar ve genel özet"); g.add_argument("--dokum", help="bir oturumun dökümü")
    g.add_argument("--json", action="store_true")
    s = alt.add_parser("sil", help="bir oturumu ya da kaydı sil; --hepsi: her şeyi sil (beni unut)")
    s.add_argument("kimlik", nargs="?"); s.add_argument("--hepsi", action="store_true"); s.add_argument("--evet", action="store_true")
    x = alt.add_parser("disa-aktar", help="hafızanın tamamını tek JSON dosyasına yaz"); x.add_argument("dosya")
    a = ap.parse_args(argv)
    if a.is_ == "goster":
        if a.dokum:
            try: ms = dokum(a.dokum)
            except KeyError: print(f"HATA: böyle bir oturum yok: {a.dokum}"); return 1
            for m in ms: print(("sen: " if m["role"] == "user" else "asistan: ") + m["content"])
            return 0
        h = goster()
        if a.json: print(json.dumps(h, ensure_ascii=False, indent=1)); return 0
        print(f"hafıza dizini: {h['dizin']}")
        print(f"genel özet: {h['genel_ozet'] or '(yok)'}")
        print(f"kişilik / tercih kayıtları: {len(h['kisilik'])}")
        for k in h["kisilik"]: print(f"  {k.get('id')}  [{k.get('tur')}] {k.get('anahtar')}: {k.get('deger')}")
        print(f"oturumlar: {len(h['oturumlar'])}")
        for o in h["oturumlar"]:
            print(f"  {o['id']}  {o['baslangic']}  {o['n_mesaj']} mesaj" + ("  (döküm saklama süresi dolunca silindi)" if o.get("dokum_silindi") else "")
                  + (f"  · {o['ozet']}" if o.get("ozet") else ""))
        return 0
    if a.is_ == "sil":
        if a.hepsi:
            if not a.evet:
                try: c = input(f"{dizin()} içindeki bütün hafıza silinecek. Emin misin? [e/H] ").strip().lower()
                except EOFError: c = ""
                if c not in ("e", "evet"): print("vazgeçildi"); return 1
            print(f"silindi: {hepsini_sil()} öğe"); return 0
        if not a.kimlik: print("HATA: silinecek oturum ya da kayıt kimliği gerekli (ulag hafiza goster) ya da --hepsi"); return 1
        try: print(f"silindi: {sil(a.kimlik)} {a.kimlik}"); return 0
        except KeyError: print(f"HATA: böyle bir oturum ya da kayıt yok: {a.kimlik}"); return 1
    print(f"yazıldı: {disa_aktar(a.dosya)}"); return 0
