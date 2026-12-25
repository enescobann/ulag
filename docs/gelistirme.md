# Geliştirme

```bash
git clone https://github.com/enescobann/ulag && cd ulag
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[cuda]" -e ./ulag_piper setuptools     # setuptools: test_ayrim tekerleği yalıtımsız kurar
ulag kur && ulag denetle
```

## Dosyalar

| Dosyalar | İçerik |
|---|---|
| `ulag/asistan.py`, `ulag/__main__.py` | Python arayüzü (`Asistan`) ve `ulag` komutu |
| `ulag/kur.py`, `ulag/ayar.py`, `ulag/paket.py` | Kurulum ve denetim, yol ayarları, model paketi yükleyicisi |
| `ulag/run.py` | Süreç yöneticisi |
| `ulag/client.py`, `ulag/cihaz.py`, `ulag/ses.py`, `ulag/aec.py`, `ulag/vad_ort.py`, `ulag/metin_istemci.py`, `ulag/ws_istemci.py` | İstemci: ses giriş/çıkışı, yankı giderme, ses etkinliği algılama; tam metin kipinin sessiz istemcisi; WebSocket sunucusu |
| `ulag/server.py`, `ulag/oturum.py`, `ulag/turn.py`, `ulag/ear_sherpa.py`, `ulag/tts.py`, `ulag/norm.py`, `ulag/tts_eklenti.py` | Sunucu: konuşma tanıma, sıra yönetimi, sentez için metin hazırlama |
| `ulag/brain.py`, `ulag/brain_p3.py`, `ulag/brain_shim.c` | Beyin: llama.cpp bağlantısı |
| `ulag/events.py`, `ulag/bus.py`, `ulag/mesajlar.py` | Olay şeması, süreçler arası taşıma, sohbet geçmişi |
| `ulag/arac.py`, `ulag/zaman_tr.py`, `ulag/araclar_varsayilan.py` | Araç kaydı, istem ve çağrı dilbilgisi; Türkçe zaman ve süre çözümleyici; yerleşik araçlar |
| `ulag/hafiza.py`, `ulag/dilbilgisi.py` | Oturumlar arası hafıza; JSON şemasından dilbilgisi (beyin kısıtlı üretir) |
| `ulag_piper/` | Ses eklentisi |
| `docs/`, `mkdocs.yml` | Bu belgeler (MkDocs Material) |

## Testler

Testler pytest gerektirmez:

```bash
python tests/test_ayrim.py         # içe aktarma, ayar katmanı, paket içeriği (GPU ve model gerekmez; venv'de setuptools)
python tests/test_sistem.py        # işletim sistemi katmanı: TCP taşıma ve anahtar, aygıt seçimi (GPU ve model gerekmez)
python tests/test_kontrol.py       # istemci denetim soketi ve dinleme kapısı
python tests/test_metin.py         # yazılı sözün sıra yöneticisindeki kuralları (GPU ve model gerekmez)
python tests/test_metin_kipi.py    # tam metin kipi uçtan uca (kurulum ve GPU gerekir)
python tests/test_ws.py            # WebSocket sunucusu uçtan uca (kurulum, GPU ve [sunucu] eki gerekir)
python tests/test_ws_arac.py       # WebSocket sunucusunda araçlar: function_call olayları ve sonuç (kurulum, GPU, [sunucu])
python tests/test_paket.py         # model paketi yükleyicisi (kurulu model paketi gerekir)
python tests/test_mesajlar.py      # sohbet geçmişi (kurulu model paketi gerekir)
python tests/test_hafiza.py        # hafıza dizini, saklama, silme, çıkarımın uygulanması ve blok (GPU ve model gerekmez)
python tests/test_hafiza_urun.py   # hafıza uçtan uca: çıkarım, blok, unutma (kurulum ve GPU gerekir)
python tests/test_zaman_tr.py      # Türkçe zaman ve süre ifadeleri (GPU ve model gerekmez)
python tests/test_arac.py          # araç kaydı, onay, çağrı metninin seslendirilmemesi (GPU ve model gerekmez)
python tests/test_arac_urun.py     # araç çağırma uçtan uca (kurulum ve GPU gerekir)
python tests/test_arac_varsayilan.py  # yerleşik araçlar uçtan uca (kurulum, GPU ve internet gerekir)
python tests/test_tts_eklenti.py   # ses eklentisinin süreç içi sentezle aynı sesi ürettiği (eklenti ve Piper sesi gerekir)
```

## Belgeleri yerelde görmek

```bash
pip install mkdocs-material
mkdocs serve                       # http://127.0.0.1:8000
```
