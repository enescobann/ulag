"""ulag — Türkçe çift yönlü sesli asistan.

  ulag [--kip ac|kapali|bas] [--cihaz AD] [--aec livekit] [--kayit 0|1] [--cikti DİZİN] [--paket DİZİN]
        canlı mikrofon ve hoparlörle asistanı açar. Uçbirimde: b basılı tut = bas-konuş, boşluk = sürekli dinlemeyi aç/kapa,
        t = yazıyla söz, q = çık.
  ulag --metin            tam metin kipi: ses açılmaz, uçbirimde yazışılır ('/kes …' cevabı keserek gönderir, '/q' çıkar).
  ulag sunucu [--port 8790]  OpenAI Realtime uyumlu WebSocket sunucusu (yalnız bu makine; ws://127.0.0.1:8790/v1/realtime).
                          Erişim anahtarı ilk açılışta ayar dizinindeki sunucu_anahtari dosyasına yazılır (api_key olarak verilir;
                          Linux ~/.config/ulag, Windows %APPDATA%\\ulag).
  ulag kur [...]          llama.cpp, beyin ara katmanı, model paketi ve Piper sesi (ulag kur --help)
  ulag denetle            bütün parçaların sağlık denetimi
  ulag denetle DİZİN      yalnız model paketini denetle (sağlama toplamları)
  ulag cihazlar           ses aygıtlarını listele (--cihaz için)
  ulag gecikme [--cihaz AD]  hoparlör → mikrofon gecikmesini ölçer, yankı giderici için aygıta göre kaydeder (~25 s ses çalar)
  ulag hafiza goster | sil <id> | sil --hepsi | disa-aktar <dosya>   oturumlar arası hafıza (yerel; dökümler 60 gün;
                          kapatmak için ulag --hafiza kapali)
`python -m ulag ...` aynı işi görür. Kapanış temizdir: istemci → sunucu → beyin → TTS eklentisi kendiliğinden çıkar."""
import argparse, json, os, sys

_SUNUCU_YARDIM = """ulag sunucu — OpenAI Realtime uyumlu WebSocket sunucusu: ws://127.0.0.1:<kapı>/v1/realtime (yalnız bu makine).
Erişim anahtarı {a} dizinindeki sunucu_anahtari dosyasında (ilk açılışta üretilir); istemci api_key olarak verir.
Tarayıcıdan yalnız localhost / 127.0.0.1 kökenli sayfalar bağlanabilir; aynı anda tek bağlantı."""


def _cihazlar():
    try: import sounddevice as sd
    except Exception as e: print(f"HATA: sounddevice/PortAudio açılamadı: {e}"); return 1
    from .cihaz import aygit_sec
    gi, go = sd.default.device
    sec = aygit_sec(sd, None)[0]
    if isinstance(sec, (tuple, list)): gi, go = sec                 # Windows: WASAPI'nin varsayılanları (ulag bunları açar)
    apis = [h["name"] for h in sd.query_hostapis()]
    gen = max((len(a) for a in apis), default=8)
    for i, d in enumerate(sd.query_devices()):
        yon = ("giriş " if d["max_input_channels"] else "") + ("çıkış" if d["max_output_channels"] else "")
        im = ("*" if i == gi else " ") + ("*" if i == go else " ")
        print(f"{im} {i:3d}  {d['name'][:50]:50s}  {apis[d['hostapi']]:{gen}s}  {yon:12s} {int(d['default_samplerate'])} Hz")
    print("(* varsayılan olarak açılacak giriş / çıkış; --cihaz numara ya da ad alır. Windows'ta WASAPI sürücüsü önerilir)")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    from .sistem import cikti_utf8
    cikti_utf8()                                    # Windows'ta boruya yönlendirilen çıktı da UTF-8 (sınama Ö1)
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
    if argv[:1] == ["hafiza"]:
        from .hafiza import main as hafiza_main
        return hafiza_main(argv[1:])
    if argv[:1] == ["gecikme"]:
        from .gecikme import main as gecikme_main
        return gecikme_main(argv[1:])
    sunucu = argv[:1] == ["sunucu"]
    if sunucu: argv = argv[1:]
    from . import ayar as _ayar
    ap = argparse.ArgumentParser(prog="ulag sunucu" if sunucu else "ulag", formatter_class=argparse.RawDescriptionHelpFormatter,
                                 description=_SUNUCU_YARDIM.format(a=_ayar.ayar_dizini()) if sunucu else __doc__)
    ap.add_argument("--paket", default=None, help="model paketi dizini (varsayılan: ULAG_PAKET, sonra `ulag kur` ayarı)")
    ap.add_argument("--cikti", default=None, help=f"kayıt dizini (varsayılan {os.path.join(_ayar.veri_dizini(), 'kayitlar', '<zaman>')})")
    if sunucu:                                      # sunucuda ses istemcinin; yerel ses seçenekleri yok (Windows sınaması, 1 Ara)
        ap.add_argument("--port", type=int, default=8790, help="WebSocket kapısı (yalnız 127.0.0.1; varsayılan 8790)")
    else:
        ap.add_argument("--kip", default="ac", choices=["ac", "kapali", "bas"],
                        help="açılıştaki dinleme kipi: ac = sürekli dinle, kapali = dinleme kapalı, bas = bas-konuş")
        ap.add_argument("--cihaz", default=None, help="ses aygıtı (numara ya da ad; ulag cihazlar)")
        ap.add_argument("--aec", default="livekit", choices=["livekit", "livekit_ns", "speex", "yok"], help="yankı giderici (varsayılan livekit)")
        ap.add_argument("--kayit", type=int, default=0, choices=[0, 1], help="1: mikrofon ve hoparlör seslerini de kaydet")
        ap.add_argument("--metin", action="store_true", help="tam metin kipi: mikrofon, hoparlör, kulak ve Piper açılmaz; uçbirimde yazışılır")
    ap.add_argument("--hafiza", default="ac", choices=["ac", "kapali"], help="oturumlar arası hafıza (varsayılan ac; kapali: bu oturum ne okur ne yazar)")
    ap.add_argument("--araclar", default="ac", choices=["ac", "kapali"],
                    help="yerleşik araçlar: saat, zamanlayıcı, hesap, Vikipedi, hava durumu (varsayılan ac; ağ araçları sorguyu dış servise gönderir)")
    if sunucu:
        ap.add_argument("--istemci_araclari", default=None, help="Realtime uygulamasının araçları (JSON listesi, OpenAI biçimi): uygulama "
                        "yürütür (response.function_call_arguments.done → conversation.item.create function_call_output)")
    ap.set_defaults(kip="ac", cihaz=None, aec="livekit", kayit=0, metin=False, port=8790)
    a = ap.parse_args(argv)
    from .asistan import Asistan, AsistanHatasi
    from .paket import PaketHatasi
    araclar = [] if a.araclar == "kapali" else None
    if sunucu and getattr(a, "istemci_araclari", None):
        from .arac import yukle
        from .araclar_varsayilan import VARSAYILAN
        araclar = (list(VARSAYILAN) if araclar is None else []) + yukle(a.istemci_araclari)
    try:
        s = Asistan(araclar=araclar, paket=a.paket or os.environ.get("ULAG_PAKET"), kip=a.kip, aec=a.aec, cikti=a.cikti, kayit=bool(a.kayit),
                    klavye=True, cihaz=a.cihaz, ses=not a.metin, mikrofon="ws" if sunucu else "canli", port=a.port, hafiza=a.hafiza == "ac")
        if s.paket is None:
            from . import ayar
            if not ayar.yol("llama_dizini"):
                print("HATA: kurulum yok. Önce: ulag kur  (ayrıntı: ulag denetle)"); return 1
        if s.hafiza_dizini:
            from .hafiza import ilk_bilgilendirme
            b = ilk_bilgilendirme(s.hafiza_dizini)
            if b: print(b, flush=True)
        print(f"açılıyor… (modeller yükleniyor; kayıtlar {s.cikti})", flush=True)
        s.baslat()                                  # Ctrl+C açılışta gelirse baslat yarım açılan süreçleri kapatır
    except (AsistanHatasi, PaketHatasi) as e:
        print(f"HATA: {e}"); return 1
    except KeyboardInterrupt:
        print("\naçılış iptal edildi", flush=True); return 130
    try: rc = s.bekle()
    except KeyboardInterrupt:                                              # Y1: düzenli kapanış ('q' ile aynı yol: denetim soketine 'dur')
        print("\nkapatılıyor… (zorla kapatmak için yeniden Ctrl+C)", flush=True)
        try: rc = s.durdur()
        except KeyboardInterrupt:
            print("zorla kapatılıyor…", flush=True); rc = s.zorla_durdur()
    print(json.dumps({"rc": rc, "mesaj_sayisi": len(s.mesajlar()), "kayitlar": s.cikti}, ensure_ascii=False))
    return rc if isinstance(rc, int) and 0 <= rc < 256 else 1           # zorla kapanışta rc 0xC000013A gibi olabilir


if __name__ == "__main__":
    sys.exit(main())
