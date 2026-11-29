# ulag

`ulag`, tek bir bilgisayarda internet bağlantısı olmadan çalışan, Türkçe ve çift yönlü (sesten sese) bir sesli asistan sistemidir.
Kullanıcı konuşarak sorar, asistan konuşarak cevap verir. Sistemin odağı, insan sohbetindeki sıra alışverişini doğal biçimde
yönetmektir:

- **Sözü kesmez.** Kullanıcının duraklaması ile konuşmasını bitirmesini birbirinden ayırmaya çalışır; emin olamadığında beklemeyi
  tercih eder.
- **Araya girilebilir.** Asistan konuşurken kullanıcı söze girerse asistan durur ve sırayı bırakır. "hı hı", "evet" gibi kısa onay
  sesleri konuşmayı kesmez.
- **Konuşurken dinler.** Konuşma, kullanıcı konuşurken metne çevrilir; cevap söz bitmeden hazırlanmaya başlar.
- **Bölünen soruyu birleştirir.** Kullanıcı duraklayıp devam ederse iki parça tek soru olarak ele alınır.
- **Kulaklıksız çalışır.** Yankı giderici, hoparlörden çıkan asistan sesini mikrofon sinyalinden ayıklar; asistan kendi sesini
  kullanıcı konuşması sanmaz.

> **Sürüm 0.1.0a0 (alfa).** Programlama arayüzü, komut satırı seçenekleri ve varsayılan ayarlar sonraki sürümlerde değişebilir.

`ulag` bir model değildir. Hazır açık modelleri (konuşma tanıma, dil modeli, konuşma sentezi, ses etkinliği algılama) bir araya
getiren sistemdir; bu depo süreç mimarisini, konuşma sırası yönetimini ve kurulum araçlarını içerir. Kullanılan modeller üçüncü
taraflara aittir ve kendi lisanslarıyla gelir. Her modelin kaynağı ve lisansı Hugging Face'teki model bankasında listelenir:
[`enescobann/ulag-repo`](https://huggingface.co/enescobann/ulag-repo).

## İçindekiler

- [Nasıl çalışır](#nasıl-çalışır)
- [Gereksinimler](#gereksinimler)
- [Kurulum](#kurulum)
- [Kullanım](#kullanım)
- [Yapılandırma](#yapılandırma)
- [Sorun giderme](#sorun-giderme)
- [Kısıtlar](#kısıtlar)
- [Lisans](#lisans)
- [Geliştirme](#geliştirme)

## Nasıl çalışır

Sistem, yerel soketler üzerinden haberleşen dört ayrı süreçten oluşur:

```
 mikrofon ─▶ ┌──────────────┐             ┌──────────────────┐             ┌─────────────────────┐
             │  İstemci     │ ──────────▶ │  Sunucu          │ ──────────▶ │  Beyin              │
 hoparlör ◀─ │              │ ◀────────── │                  │ ◀────────── │                     │
             │ ses g/ç,     │             │ konuşma tanıma,  │             │ dil modeli          │
             │ yankı gider. │             │ sıra yönetimi    │             │ (ekran kartı)       │
             └──────────────┘             └──────────────────┘             └─────────────────────┘
                                                │      ▲
                                                ▼      │
                                          ┌──────────────────┐
                                          │ Ses eklentisi    │
                                          │ (konuşma sentezi)│
                                          └──────────────────┘
```

| Süreç | Görev | Bileşenler | Donanım |
|---|---|---|---|
| İstemci | Mikrofon ve hoparlör, yankı giderme, ses etkinliği algılama | PortAudio, LiveKit (WebRTC AEC3), Silero VAD | İşlemci |
| Sunucu | Akışlı konuşma tanıma, konuşma sırasının yönetimi | seda-v0.2 (sherpa-onnx) | İşlemci |
| Beyin | Cevap üretimi | Qwen3.5-4B (Q4_K_M), llama.cpp (CUDA) | Ekran kartı (~3 GB) |
| Ses eklentisi | Konuşma sentezi | Piper, `tr_TR-dfki-medium` sesi | İşlemci |

Ses giriş-çıkışı ayrı bir süreçte çalıştığı için konuşma tanıma ve dil modelinin yükünden etkilenmez. Ses eklentisi GPL lisanslı
Piper'ı kullandığından ayrı süreçte çalışır ve ayrı paket olarak dağıtılır; çekirdek kütüphane böylece Apache-2.0 kalır.

Sohbet geçmişine asistanın yalnızca kullanıcının gerçekten duyduğu kısmı yazılır; kesilen cevap "…" ile biter. Dil modelinin bağlam
penceresi 4.096 token'dır; uzun sohbetlerde en eski konuşmalar unutulur.

Cevap, kullanıcı konuşmasını bitirmeden hazırlanmaya başladığı için gecikmeyi büyük ölçüde sistemin söz sonunda beklediği süre
belirler. RTX 4060 Laptop (8 GB) üzerinde, makinede başka yük yokken, kısa test konuşmalarında söz bitiminden ilk sese kadar
ortanca ~1,05 saniye ölçülmüştür.

## Gereksinimler

| | Gerekli | Denenen |
|---|---|---|
| İşletim sistemi | Linux x86_64 | Ubuntu 24.04 |
| Ekran kartı | NVIDIA, CUDA 12 uyumlu sürücü; beyin için ~3 GB boş kart belleği | RTX 4060 Laptop, 8 GB (daha küçük kartlar denenmedi) |
| Python | 3.10 veya üstü | 3.12 |
| Sistem paketleri | `gcc` (beyin katmanını derlemek için), `libportaudio2` | |
| Ses aygıtı | PortAudio'nun gördüğü herhangi bir mikrofon ve hoparlör | Dizüstü dahili mikrofon ve hoparlörü |
| Disk | ~4 GB | |

Çalışırken süreçlerin bellek kullanımı: beyin ~3,0 GB, sunucu ~260 MB, ses eklentisi ~290 MB, istemci ~110 MB.

## Kurulum

```bash
sudo apt install gcc libportaudio2
python3 -m venv .venv && . .venv/bin/activate
pip install "ulag[cuda]" ulag-piper
ulag kur
ulag denetle
```

- `ulag`: çekirdek kütüphane ve `ulag` komutu (Apache-2.0).
- `[cuda]`: CUDA 12 çalışma zamanı ve cuBLAS'ı Python paketi olarak kurar (~530 MB). Sistemde CUDA 12 çalışma zamanı kuruluysa
  gerekmez.
- `ulag-piper`: ses eklentisi (GPL-3.0, ayrı paket). Kurulu değilse asistan açılmaz ve nedenini bildirir.

### `ulag kur`

Kurulum aracı, indirme gereken her adımda önce boyutu gösterir ve onay ister (`--evet` ile sormadan devam eder). İndirilen her
dosya SHA-256 sağlama toplamıyla doğrulanır.

| Adım | İşlem | Boyut | Yerel kaynak seçeneği |
|---|---|---|---|
| 1 | llama.cpp b11972 CUDA kütüphanelerini GitHub sürüm arşivinden indirir | kurulumda gösterilir; açıldıktan sonra ~190 MB | `--llama-kaynak DİZİN\|ARŞİV` |
| 2 | llama.cpp ile dil modeli arasındaki küçük C katmanını `gcc` ile derler | | |
| 3 | Model paketini (dil modeli, konuşma tanıma, VAD, `manifest.json`) model bankasından indirir | 2,89 GB | `--paket DİZİN` |
| 4 | Piper sesini (`tr_TR-dfki-medium`) indirir | 63 MB | `--piper-ses DOSYA` |

Dosyalar `~/.local/share/ulag/` altına yerleştirilir ve yollar `~/.config/ulag/ayar.json` dosyasına yazılır. `ulag denetle`
kurulumun her parçasını denetler; her satır ✓ olmalıdır.

## Kullanım

### Komut satırı

```bash
ulag                        # sürekli dinleme (varsayılan)
ulag --kip bas              # bas-konuş: yalnız tuş basılıyken dinler
ulag --kip kapali           # dinleme kapalı başlar, tuşla açılır
ulag cihazlar               # ses aygıtlarını listeler
ulag --cihaz 3              # aygıtı numarayla ya da adın bir parçasıyla seçer (--cihaz "USB")
ulag --kayit 1              # olaylara ek olarak mikrofon ve hoparlör seslerini de kaydeder
ulag --aec yok              # yankı gidericiyi kapatır (kulaklıkla kullanım)
ulag denetle [DİZİN]        # kurulumu ya da yalnız bir model paketini denetler
```

Sistem açıldığında "hazır" yazar. Uçbirimde kullanılan tuşlar:

| Tuş | İşlev |
|---|---|
| `b` (basılı tutulur) | Bas-konuş: basılıyken dinler, bırakılınca dinleme kapanır |
| boşluk | Sürekli dinlemeyi açar / kapatır |
| `q` | Çıkış; bütün süreçler sırayla kapatılır |

### Oturum kayıtları

Her oturum `~/.local/share/ulag/kayitlar/<zaman>/` altına yazılır (`--cikti` ile değiştirilebilir):

| Dosya | İçerik |
|---|---|
| `events.jsonl` | Oturumun zaman damgalı olay kaydı (tanınan kelimeler, asistanın kararları, çalma) |
| `mesajlar.json` | Sohbet geçmişi, OpenAI sohbet mesajı biçiminde |
| ses dosyaları | Yalnız `--kayit 1` ile: mikrofon ve hoparlör sinyalleri |

### Python arayüzü

```python
from ulag.asistan import Asistan

with Asistan(kip="ac") as a:                       # model paketi `ulag kur` ayarından okunur
    for ev in a.olaylar(tur={"decision"}):          # asistanın sıra kararları, canlı
        print(ev["body"]["kind"])
        if ev["body"]["kind"] == "take" and len(a.mesajlar()) >= 6:
            break
    print(a.mesajlar())
```

`Asistan` sistemi ayrı bir alt süreç olarak başlatır.

| Yöntem | İşlev |
|---|---|
| `Asistan(paket=None, kip="ac", cihaz=None, aec="livekit", kayit=False, cikti=None)` | Model paketini hemen denetler; eksik ya da bozuksa `PaketHatasi` verir |
| `baslat()`, `durdur()` | Süreçleri başlatır / temiz biçimde kapatır. Nesne bağlam yöneticisi (`with`) olarak da kullanılabilir |
| `dinleme("ac" \| "kapat")` | Dinlemeyi açar ya da kapatır |
| `bas()`, `birak()` | Bas-konuş |
| `olaylar(tur=None, takip=True)` | `events.jsonl` satırlarını sözlük olarak verir; `takip=True` iken sistem çalıştıkça yenilerini bekler |
| `mesajlar()` | Sohbet geçmişi (`role`, `content`) |
| `calisiyor()`, `bekle()` | Sistemin çalışıp çalışmadığı; çıkışı bekleyip çıkış kodunu döndürür |

Olaylar sözlük olarak verilir; `type` alanı olayın türünü, `body` alanı içeriğini taşır. Örneğin `decision` olayları asistanın
sıra kararlarıdır (`take`: söz alındı, `yield`: kullanıcı araya girdi ve asistan sustu). Olay biçimi alfa sürümler arasında
değişebilir.

`mesajlar()` çıktısı örneği:

```json
[{"role": "system", "content": "Sen Türkçe konuşan bir sesli asistansın. …"},
 {"role": "user", "content": "Kahvaltıda ne yesem?"},
 {"role": "assistant", "content": "Menemen güzel olur, yanına…"}]
```

## Yapılandırma

Yollar önce ortam değişkenlerinden, sonra `$XDG_CONFIG_HOME/ulag/ayar.json` (varsayılan `~/.config/ulag/ayar.json`) dosyasından
okunur. Ayar dosyasını `ulag kur` yazar.

| Anahtar | Ortam değişkeni | Açıklama |
|---|---|---|
| `paket` | `ULAG_PAKET` | Model paketi dizini |
| `llama_dizini` | `ULAG_LLAMA_DIZINI` | llama.cpp b11972 paylaşımlı kütüphaneleri (`libllama.so`, `libggml*.so`) |
| `shim` | `ULAG_SHIM` | Derlenmiş beyin katmanı (`libbrain_shim.so`) |
| `piper_ses` | `ULAG_PIPER_SES` | Piper ses modeli (`.onnx`; yanında aynı adlı `.onnx.json`) |

Model paketi her açılışta sağlama toplamlarıyla denetlenir; `ULAG_PAKET_DENETIM=boyut` yalnız dosya boyutlarını denetler.

## Sorun giderme

| Belirti | Olası neden ve çözüm |
|---|---|
| "mikrofondan ses gelmiyor" uyarısı | Mikrofon işletim sisteminde susturulmuş olabilir. PipeWire'da: `wpctl set-mute @DEFAULT_AUDIO_SOURCE@ 0` |
| "mikrofon kırpılıyor" uyarısı ya da alakasız cevaplar | Mikrofon kazancı çok yüksek; kırpılan ses tanıma doğruluğunu ciddi biçimde düşürür. Sessiz bir odada düzey −30…−40 dBFS civarında olmalıdır. Kazanç artırma (`Mic Boost`) kapatılıp düzey düşürülebilir: `wpctl set-volume @DEFAULT_AUDIO_SOURCE@ 0.5` |
| Asistan kendi sesine cevap veriyor ya da kendini kesiyor | Yankı giderici kapalı olabilir (`--aec yok`). Hoparlör düzeyini düşürün ya da kulaklık kullanın |
| `llama.cpp kütüphaneleri bulunamadı` | `ulag kur` tamamlanmamış ya da `ULAG_LLAMA_DIZINI` yanlış |
| `bs_init başarısız` ya da GPU bulunamadı | NVIDIA sürücüsünü ve CUDA 12 çalışma zamanını denetleyin (`ulag denetle`); gerekirse `pip install "ulag[cuda]"` |
| `TTS eklentisi kurulu değil` | `pip install ulag-piper` |
| `paket bozuk` ya da `sağlama toplamı tutmuyor` | Model paketi eksik ya da değiştirilmiş; `ulag kur` ile yeniden indirin |
| `PortAudio açılamadı` | `sudo apt install libportaudio2`; aygıtı `ulag cihazlar` ile denetleyin |

## Kısıtlar

- **Platform.** Yalnız Linux x86_64 ve NVIDIA ekran kartı desteklenir; Windows ve macOS bu sürümde desteklenmez.
- **Dil.** Yalnız Türkçe.
- **Konuşma tanıma.** Kısa ve seyrek kelimelerde, özel adlarda ve gürültülü ortamda hata yapabilir. Tanıma hataları cevabın
  konusunu kaydırabilir.
- **Cevap kalitesi.** 4 milyar parametreli, 4 bit nicemlenmiş bir dil modeli kullanılır; bilgi hataları ve tutarsız cümleler
  görülebilir. Sistemin bilgisi modelin eğitim verisiyle sınırlıdır.
- **Girdi.** Yalnız ses; metin girdisi bu sürümde yok.
- **Araç çağırma.** Asistan yalnız konuşur; komut yürütme ve dış araç kullanımı yok.
- **Yankı giderme.** Dizüstü bilgisayarın dahili hoparlörü ve mikrofonuyla denenmiştir. Farklı aygıtlarda ve yüksek kazançta
  başarım değişebilir.
- **Oturum süresi.** 1 saate kadar süren oturumlarda denenmiştir; daha uzun oturumlar denenmemiştir.
- **Ses lisansı.** Varsayılan Piper sesi `tr_TR-dfki-medium` CC BY-NC-SA 4.0 lisanslıdır ve ticari kullanıma izin vermez. Ticari
  kullanım için başka bir Piper sesi `ULAG_PIPER_SES` ile verilmelidir.

## Lisans

| Bileşen | Lisans |
|---|---|
| Çekirdek kod (`ulag/`, testler) | Apache-2.0 (`LICENSE`) |
| Ses eklentisi (`ulag_piper/`) | GPL-3.0 (`ulag_piper/LICENSE`); ayrı paket olarak dağıtılır |
| `ulag/_llama_b11972/` | llama.cpp başlık dosyaları, değiştirilmeden; MIT |
| Qwen3.5-4B (dil modeli) | Apache-2.0 |
| seda-v0.2 (konuşma tanıma) | CC BY-SA 4.0 |
| Silero VAD | MIT |
| Piper sesi `tr_TR-dfki-medium` | CC BY-NC-SA 4.0 |

Model lisanslarının ayrıntısı model bankasında ve model paketindeki `manifest.json`'ın `lisanslar` alanında yer alır.

## Geliştirme

```bash
git clone https://github.com/enescobann/ulag && cd ulag
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[cuda]" -e ./ulag_piper
ulag kur && ulag denetle
```

| Dosyalar | İçerik |
|---|---|
| `ulag/asistan.py`, `ulag/__main__.py` | Python arayüzü (`Asistan`) ve `ulag` komutu |
| `ulag/kur.py`, `ulag/ayar.py`, `ulag/paket.py` | Kurulum ve denetim, yol ayarları, model paketi yükleyicisi |
| `ulag/run.py` | Süreç yöneticisi |
| `ulag/client.py`, `ulag/cihaz.py`, `ulag/ses.py`, `ulag/aec.py`, `ulag/vad_ort.py` | İstemci: ses giriş/çıkışı, yankı giderme, ses etkinliği algılama |
| `ulag/server.py`, `ulag/oturum.py`, `ulag/turn.py`, `ulag/ear_sherpa.py`, `ulag/tts.py`, `ulag/norm.py`, `ulag/tts_eklenti.py` | Sunucu: konuşma tanıma, sıra yönetimi, sentez için metin hazırlama |
| `ulag/brain.py`, `ulag/brain_p3.py`, `ulag/brain_shim.c` | Beyin: llama.cpp bağlantısı |
| `ulag/events.py`, `ulag/bus.py`, `ulag/mesajlar.py` | Olay şeması, süreçler arası taşıma, sohbet geçmişi |
| `ulag_piper/` | Ses eklentisi |

Testler pytest gerektirmez:

```bash
python tests/test_ayrim.py         # içe aktarma, ayar katmanı, paket içeriği (GPU ve model gerekmez)
python tests/test_kontrol.py       # istemci denetim soketi ve dinleme kapısı
python tests/test_paket.py         # model paketi yükleyicisi (kurulu model paketi gerekir)
python tests/test_mesajlar.py      # sohbet geçmişi (kurulu model paketi gerekir)
python tests/test_tts_eklenti.py   # ses eklentisinin süreç içi sentezle aynı sesi ürettiği (eklenti ve Piper sesi gerekir)
```
