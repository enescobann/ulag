"""ulag — Türkçe çift yönlü sesli asistan.

  ulag [--kip ac|kapali|bas] [--cihaz AD] [--aec livekit] [--kayit 0|1] [--cikti DİZİN] [--paket DİZİN]
        canlı mikrofon ve hoparlörle asistanı açar. Uçbirimde: b basılı tut = bas-konuş, boşluk = sürekli dinlemeyi aç/kapa, q = çık.
  ulag kur [...]          llama.cpp, beyin ara katmanı, model paketi ve Piper sesi (ulag kur --help)
  ulag denetle            bütün parçaların sağlık denetimi
  ulag denetle DİZİN      yalnız model paketini denetle (sağlama toplamları)
  ulag cihazlar           ses aygıtlarını listele (--cihaz için)
`python -m ulag ...` aynı işi görür. Kapanış temizdir: istemci → sunucu → beyin → TTS eklentisi kendiliğinden çıkar."""
import argparse, json, os, sys


def _cihazlar():
    try: import sounddevice as sd
    except Exception as e: print(f"HATA: sounddevice/PortAudio açılamadı: {e}"); return 1
    gi, go = sd.default.device
    for i, d in enumerate(sd.query_devices()):
        yon = ("giriş " if d["max_input_channels"] else "") + ("çıkış" if d["max_output_channels"] else "")
        im = ("*" if i == gi else " ") + ("*" if i == go else " ")
        print(f"{im} {i:3d}  {d['name'][:60]:60s}  {yon:12s} {int(d['default_samplerate'])} Hz")
    print("(* varsayılan giriş / çıkış; --cihaz numara ya da ad alır)")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["kur"]:
        from .kur import main as kur_main
        return kur_main(argv[1:])
    if argv[:1] == ["denetle"]:
        if len(argv) == 1:
            from .kur import denetle
            return denetle()
        from .paket import yukle, PaketHatasi
        try: p = yukle(argv[1], "tam")
        except PaketHatasi as e: print(f"HATA: {e}"); return 1
        print(f"paket sağlam: {p.kok} · köprü {p.m['kopru']} · profil {p.profil} · {len(p.m['dosyalar'])} dosya"); return 0
    if argv[:1] == ["cihazlar"]:
        return _cihazlar()
    ap = argparse.ArgumentParser(prog="ulag", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--paket", default=None, help="model paketi dizini (varsayılan: ULAG_PAKET, sonra `ulag kur` ayarı)")
    ap.add_argument("--kip", default="ac", choices=["ac", "kapali", "bas"],
                    help="açılıştaki dinleme kipi: ac = sürekli dinle, kapali = dinleme kapalı, bas = bas-konuş")
    ap.add_argument("--cihaz", default=None, help="ses aygıtı (numara ya da ad; ulag cihazlar)")
    ap.add_argument("--aec", default="livekit", choices=["livekit", "livekit_ns", "speex", "yok"], help="yankı giderici (varsayılan livekit)")
    ap.add_argument("--cikti", default=None, help="kayıt dizini (varsayılan ~/.local/share/ulag/kayitlar/<zaman>)")
    ap.add_argument("--kayit", type=int, default=0, choices=[0, 1], help="1: mikrofon ve hoparlör seslerini de kaydet")
    a = ap.parse_args(argv)
    from .asistan import Asistan, AsistanHatasi
    from .paket import PaketHatasi
    try:
        s = Asistan(paket=a.paket or os.environ.get("ULAG_PAKET"), kip=a.kip, aec=a.aec, cikti=a.cikti, kayit=bool(a.kayit),
                    klavye=True, cihaz=a.cihaz)
        if s.paket is None:
            from . import ayar
            if not ayar.yol("llama_dizini"):
                print("HATA: kurulum yok. Önce: ulag kur --paket <model paketi dizini>  (ayrıntı: ulag denetle)"); return 1
        print(f"açılıyor… (modeller yükleniyor; kayıtlar {s.cikti})", flush=True)
        s.baslat()
    except (AsistanHatasi, PaketHatasi) as e:
        print(f"HATA: {e}"); return 1
    try: rc = s.bekle()
    except KeyboardInterrupt: rc = s.durdur()
    print(json.dumps({"rc": rc, "mesaj_sayisi": len(s.mesajlar()), "kayitlar": s.cikti}, ensure_ascii=False))
    return rc or 0


if __name__ == "__main__":
    sys.exit(main())
