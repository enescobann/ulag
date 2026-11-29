# ulag-piper · Piper TTS eklentisi

`ulag` sesli asistanının konuşma sesini üreten eklenti. Ayrı bir süreçte çalışır: sunucu `python -m ulag_piper --sock <yol>` ile
başlatır ve Unix soketiyle konuşur (ileti biçimi `ulag/tts_eklenti.py`). Sentez motoru `ulag_piper/motor.py` (`PiperTTS`).

**Lisans: GPL-3.0** (`LICENSE`). piper-tts GPL-3.0 olduğu ve bu eklenti onunla aynı süreçte çalıştığı için. `ulag` (Apache-2.0)
bu paketi içe aktarmaz; yalnız süreci başlatır.

**Kurulum** (deponun kökünden, `ulag` kurulduktan sonra):

```bash
pip install ./ulag_piper
ulag kur ...        # Piper sesini de indirir (tr_TR-dfki-medium, ~63 MB) ya da --piper-ses ile yerel dosyayı kullanır
```

**Ses:** `tr_TR-dfki-medium` (rhasspy/piper-voices). Sesin lisansı **CC BY-NC-SA 4.0**: ticari olmayan kullanım. Ticari kullanım için
başka bir Piper sesi gerekir (`ULAG_PIPER_SES=<ses.onnx>`).

Eklenti kurulu değilse asistan açılmaz ve nedenini söyler (`ulag denetle` de gösterir).
