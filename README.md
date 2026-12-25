# ulag

**Türkçe konuşan, sözünüzü kesmeyen, tek bilgisayarda çalışan sesli asistan.**

`ulag` ile konuşarak sohbet edersiniz: siz konuşurken dinler, sözünüz bitince cevap verir, siz araya girince susar. Konuşma tanıma,
dil modeli ve ses sentezi bilgisayarınızda çalışır; ses ve sohbet dışarı gönderilmez.

[Belgeler](https://enescobann.github.io/ulag/) · [Kurulum](https://enescobann.github.io/ulag/kurulum/) · [Python arayüzü](https://enescobann.github.io/ulag/python/) ·
[Realtime sunucusu](https://enescobann.github.io/ulag/realtime/) · [Model bankası](https://huggingface.co/enescobann/ulag-repo)

## Neler yapar

- **Sözü kesmez.** Düşünmek için duraklamanızla sözünüzü bitirmenizi ayırmaya çalışır; emin olamadığında bekler.
- **Araya girilebilir.** Asistan konuşurken söze girerseniz susar. "hı hı", "evet" gibi kısa onaylar konuşmayı kesmez.
- **Konuşurken dinler.** Sözünüz metne siz konuşurken çevrilir; cevap söz bitmeden hazırlanmaya başlar.
- **Kulaklıksız çalışır.** Yankı giderici, asistanın hoparlörden gelen sesini kullanıcı sözü sanmaz.
- **Hatırlar.** Önceki sohbetlerden öğrendiklerini sonraki oturuma taşır; hafıza yalnız bu bilgisayarda tutulur.
- **İş yapar.** Saati söyler, zamanlayıcı kurar, hesap yapar, Vikipedi'ye ve hava durumuna bakar; kendi Python işlevlerinizi araç
  olarak ekleyebilirsiniz.
- **Uygulamalara bağlanır.** OpenAI Realtime API biçiminde WebSocket sunucusu olarak da çalışır.

## Hızlı başlangıç

Linux, NVIDIA ekran kartı (~3 GB boş bellek), Python 3.10+:

```bash
sudo apt install gcc libportaudio2
python3 -m venv .venv && . .venv/bin/activate
pip install "ulag[cuda]" ulag-piper
ulag kur        # modelleri indirir (~3 GB; önce boyutu gösterip onay ister)
ulag            # konuşmaya başlayın
```

Windows ve ayrıntılar: [Kurulum](https://enescobann.github.io/ulag/kurulum/).

Python'dan:

```python
from ulag.asistan import Asistan

with Asistan(ses=False) as a:                     # yazıyla; sesli kip için ses=False'ı kaldırın
    print(a.sor("Yarın için kısa bir yapılacaklar listesi önerir misin?"))
```

## Nasıl çalışır

`ulag` bir model değil, hazır açık modelleri bir araya getiren bir sistemdir: konuşma tanıma
[seda-v0.2](https://huggingface.co/atasoglu/seda-v0.2), dil modeli Qwen3.5-4B (llama.cpp, ekran kartında), ses sentezi Piper.
Bu depo süreç mimarisini, konuşma sırası yönetimini ve kurulum araçlarını içerir. RTX 4060 Laptop üzerinde sözün bitiminden
asistanın ilk sesine ortanca ~1,05 saniye ölçüldü. Ayrıntı: [Mimari](https://enescobann.github.io/ulag/mimari/).

> **Alfa sürüm.** Programlama arayüzü, komut satırı seçenekleri ve varsayılan ayarlar sonraki sürümlerde değişebilir.
> Yalnız Türkçe; Linux ve Windows, NVIDIA ekran kartıyla. Bilinen sınırlar: [Kısıtlar](https://enescobann.github.io/ulag/kisitlar/).

## Lisans

Çekirdek kod Apache-2.0. Ses eklentisi `ulag-piper` GPL-3.0 (ayrı paket). Modeller kendi lisanslarıyla gelir; varsayılan Piper sesi
ticari kullanıma izin vermez. Ayrıntı: [Lisans](https://enescobann.github.io/ulag/lisans/).
