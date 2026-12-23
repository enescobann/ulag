# ulag

`ulag`, tek bir bilgisayarda internet bağlantısı olmadan çalışan, Türkçe ve çift yönlü (sesten sese) bir sesli asistan sistemidir
(yalnız istendiğinde internete çıkan iki yerleşik araç dışında; aşağıda).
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

> **Sürüm 0.1.0a4 (alfa).** Programlama arayüzü, komut satırı seçenekleri ve varsayılan ayarlar sonraki sürümlerde değişebilir.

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
penceresi 8.192 token'dır (hafıza kapalıyken 4.096); uzun sohbetlerde en eski konuşmalar bağlamdan düşer. Önceki oturumlardan
hatırlananlar hafıza bloğuyla gelir (aşağıda).

Cevap, kullanıcı konuşmasını bitirmeden hazırlanmaya başladığı için gecikmeyi büyük ölçüde sistemin söz sonunda beklediği süre
belirler. RTX 4060 Laptop (8 GB) üzerinde, makinede başka yük yokken, kısa test konuşmalarında söz bitiminden ilk sese kadar
ortanca ~1,05 saniye ölçülmüştür.

## Gereksinimler

| | Gerekli | Denenen |
|---|---|---|
| İşletim sistemi | Linux x86_64 ya da Windows 10/11 x64 | Ubuntu 24.04; Windows 11 (Türkçe) |
| Ekran kartı | NVIDIA, CUDA 12 uyumlu sürücü; beyin için ~3 GB boş kart belleği | RTX 4060 Laptop, 8 GB (daha küçük kartlar denenmedi) |
| Python | 3.10 veya üstü | 3.12 |
| Sistem paketleri | Linux: `gcc` (beyin katmanını derlemek için), `libportaudio2`. Windows: gerekmez | |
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

Windows'ta (PowerShell; C derleyicisi gerekmez, beyin katmanı paketle önceden derlenmiş gelir):

```powershell
py -3.12 -m venv .venv; .venv\Scripts\activate
pip install "ulag[cuda]" ulag-piper
ulag kur
ulag denetle
```

Windows 11'de `pip install` ~740 MB indirdi (en büyükleri cuBLAS 553 MB ve onun bağımlılığı NVRTC 76 MB).

### `ulag kur`

Kurulum aracı, indirme gereken her adımda önce boyutu gösterir ve onay ister (`--evet` ile sormadan devam eder). İndirilen her
dosya SHA-256 sağlama toplamıyla doğrulanır.

| Adım | İşlem | Boyut | Yerel kaynak seçeneği |
|---|---|---|---|
| 1 | llama.cpp b11972 CUDA kütüphanelerini GitHub sürüm arşivinden indirir | kurulumda gösterilir; açıldıktan sonra ~190 MB | `--llama-kaynak DİZİN\|ARŞİV` |
| 2 | llama.cpp ile dil modeli arasındaki küçük C katmanını `gcc` ile derler (Windows'ta paketle gelen DLL sağlama toplamıyla denetlenip kopyalanır) | | |
| 3 | Model paketini (dil modeli, konuşma tanıma, VAD, `manifest.json`) model bankasından indirir | 2,89 GB | `--paket DİZİN` |
| 4 | Piper sesini (`tr_TR-dfki-medium`) indirir | 63 MB | `--piper-ses DOSYA` |

Dosyalar `~/.local/share/ulag/` (Windows: `%LOCALAPPDATA%\ulag`) altına yerleştirilir ve yollar `~/.config/ulag/ayar.json`
(Windows: `%APPDATA%\ulag\ayar.json`) dosyasına yazılır. `ulag denetle` kurulumun her parçasını denetler; her satır ✓ olmalıdır.

## Kullanım

### Komut satırı

```bash
ulag                        # sürekli dinleme (varsayılan)
ulag --kip bas              # bas-konuş: yalnız tuş basılıyken dinler
ulag --kip kapali           # dinleme kapalı başlar, tuşla açılır
ulag cihazlar               # ses aygıtlarını listeler
ulag gecikme                # hoparlör → mikrofon gecikmesini ölçer ve aygıta göre kaydeder (hoparlörle kullanımda bir kez; ~25 s ses çalar)
ulag --cihaz 3              # aygıtı numarayla ya da adın bir parçasıyla seçer (--cihaz "USB")
ulag --kayit 1              # olaylara ek olarak mikrofon ve hoparlör seslerini de kaydeder
ulag --aec yok              # yankı gidericiyi kapatır (kulaklıkla kullanım)
ulag --metin                # tam metin kipi: ses açılmaz, uçbirimde yazışılır
ulag sunucu                 # OpenAI Realtime uyumlu WebSocket sunucusu (aşağıda; --istemci_araclari ile uygulamanın araçları)
ulag denetle [DİZİN]        # kurulumu ya da yalnız bir model paketini denetler
ulag --hafiza kapali        # bu oturum hafızaya ne yazar ne okur
ulag --araclar kapali       # yerleşik araçlar (saat, zamanlayıcı, hesap, Vikipedi, hava durumu) kapalı
ulag hafiza goster          # hafızadaki oturumlar ve kayıtlar (ayrıca: sil <id>, sil --hepsi, disa-aktar <dosya>, cikar)
```

Sistem açıldığında "hazır" yazar. Uçbirimde kullanılan tuşlar:

| Tuş | İşlev |
|---|---|
| `b` (basılı tutulur) | Bas-konuş: basılıyken dinler, bırakılınca dinleme kapanır |
| boşluk | Sürekli dinlemeyi açar / kapatır |
| `t` | Yazıyla söz: satır yazılır, Enter gönderir, Esc vazgeçer |
| `q` | Çıkış; bütün süreçler sırayla kapatılır |
| Ctrl+C | `q` ile aynı sıralı kapanış (`ulag --metin` ve `ulag sunucu` için de geçerli). İkinci Ctrl+C süreçleri beklemeden kapatır |

### Oturum kayıtları

Her oturum `~/.local/share/ulag/kayitlar/<zaman>/` altına yazılır (`--cikti` ile değiştirilebilir):

| Dosya | İçerik |
|---|---|
| `events.jsonl` | Oturumun zaman damgalı olay kaydı (tanınan kelimeler, asistanın kararları, çalma) |
| `mesajlar.json` | Sohbet geçmişi, OpenAI sohbet mesajı biçiminde |
| ses dosyaları | Yalnız `--kayit 1` ile: mikrofon ve hoparlör sinyalleri |

### Hafıza

Oturumlar arası hafıza varsayılan açıktır ve yalnız bu bilgisayarda tutulur: `~/.local/share/ulag/hafiza/` (Windows'ta
`%LOCALAPPDATA%\ulag\hafiza`). Her oturumun sohbet dökümü (yalnız metin; ses saklanmaz) oturum kapanınca buraya yazılır ve 60 gün sonra
silinir. Beynin bağlamı uzun sohbetlerde kırpılsa da döküm oturumun tamamını içerir.

- **Oturum sonu çıkarımı.** Oturum kapanınca arka planda (`ulag hafiza cikar`, aynı dil modeli ekran kartında) sohbetten kalıcı
  bilgiler (ad, tercihler, süren işler), oturumun özeti ve bir genel özet çıkarılır. Model JSON şemasına bağlı bir dilbilgisiyle üretir.
- **Oturum başı bloğu.** Sonraki oturumda bu bilgiler, genel özet ve son oturumların ham dökümünden bir kesit (varsayılan 800 token)
  sistem istemine eklenir. Bu yüzden bağlam 8.192 token'dır (ekran kartında ~130 MiB fazla). Konuşma sırasında hız değişmez;
  açılış ~1 s uzar.
- **Unutma.** Kullanıcı "bunu unut" derse ilgili bilgi hafızadan silinir ve dökümden de çıkarılır; bu, oturum kapanırken modelsiz ve
  anında yapılır. Dil modeli o oturumun bağlamından bilgiyi silemez; asistan o oturumda konuyu tekrar açmaz.
- **Açılış beklemez.** Kapanıştan hemen sonra yeniden açılınca süren çıkarım durdurulur; o oturum bir sonraki kapanışta çıkarılır
  (bu arada bilgileri blokta yok, ham dökümde var).
- Çıkarımı ve bloğu kapatmak için `Asistan(hafiza_blok=False)`; dökümler yine kaydedilir. Hafızayı tümden kapatmak için `--hafiza kapali`.
- Eski bir kurulumdan yükseltiyorsanız `ulag kur`'u yeniden çalıştırın: beyin ara katmanı dilbilgisi desteğiyle yeniden derlenir.
  Eski ara katmanla çıkarım yapılmaz, dökümler kaydedilmeye devam eder. Windows'un önceden derlenmiş ara katmanında dilbilgisi
  bu sürümde yok.

```bash
ulag hafiza goster                 # oturumlar ve kayıtlar
ulag hafiza sil 20261222-190500    # bir oturumu sil
ulag hafiza sil --hepsi            # her şeyi sil
ulag hafiza disa-aktar hafiza.json # tamamını tek dosyaya yaz
ulag --hafiza kapali               # bu oturum hafızaya ne yazar ne okur
```

Hafızadaki her değişiklik (içerik değil: ne ve ne zaman) `degisiklik.jsonl`'a yazılır.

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

Tam metin kipinde (`ses=False`) mikrofon, hoparlör, konuşma tanıma ve ses sentezi açılmaz; sistem birkaç saniyede hazır olur ve cevaplar
dil modelinin üretim hızında gelir. Sıra yönetimi ve sohbet geçmişi sesli kiptekiyle aynıdır:

```python
from ulag.asistan import Asistan

with Asistan(ses=False) as a:
    print(a.sor("Merhaba! Yarın için kısa bir yapılacaklar listesi önerir misin?"))
```

| Yöntem | İşlev |
|---|---|
| `Asistan(paket=None, kip="ac", cihaz=None, aec="livekit", kayit=False, cikti=None, ses=True, d_ek_ms=None, hafiza=True, hafiza_blok=True, hafiza_ham=800, n_ctx=0, araclar=None)` | Model paketini hemen denetler; eksik ya da bozuksa `PaketHatasi` verir. `ses=False`: tam metin kipi. `d_ek_ms`: döngü gecikmesi düzeltmesi (ms); verilmezse `ulag gecikme` kaydı. `hafiza`: `True` varsayılan dizin, dizin yolu, `False` kapalı. `hafiza_blok`: oturum sonu çıkarımı ve oturum başı bloğu; `hafiza_ham`: bloktaki ham döküm (token). `n_ctx`: bağlam boyu (0: hafıza bloğu ya da araç varsa 8.192, değilse 4.096). `araclar`: araç listesi; `None` yerleşik araçlar, `[]` araçsız (aşağıda) |
| `baslat()`, `durdur()` | Süreçleri başlatır / temiz biçimde kapatır. Nesne bağlam yöneticisi (`with`) olarak da kullanılabilir |
| `dinleme("ac" \| "kapat")` | Dinlemeyi açar ya da kapatır |
| `bas()`, `birak()` | Bas-konuş |
| `sor(metin, zaman_asimi=120)` | Yazılı söz verir ve cevabın metnini döndürür (sesli kipte asistanın gerçekten söylediği kısım) |
| `yaz(metin, kes=False)` | Yazılı söz. Asistan ya da kullanıcı konuşuyorsa bekler, sıra boşalınca söz sonu beklemesi olmadan cevaplanır. `kes=True` asistanın o anki cevabını keser |
| `olaylar(tur=None, takip=True)` | `events.jsonl` satırlarını sözlük olarak verir; `takip=True` iken sistem çalıştıkça yenilerini bekler |
| `mesajlar()` | Sohbet geçmişi (`role`, `content`) |
| `hafiza()`, `unut(kimlik)` | Hafızanın tamamı (sözlük); bir oturumu ya da kaydı siler |
| `arac_ekle(islev)`, `arac_sil(ad)` | Araç ekler / kaldırır (sonraki `baslat()`'ta geçerli); başlangıç kümesi `Asistan(araclar=[...])` |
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

### Araç çağırma

Asistan, Python işlevlerini araç olarak çağırabilir (alarm kurmak, bir servise sormak, mesaj göndermek gibi). Araçlar dışarıdan
tanımlanır; tanım işlevin tür ipuçlarından ve belge metninden çıkarılır:

```python
from ulag.asistan import Asistan
from ulag.arac import arac, Zaman

@arac(gelecek=True)
def alarm_kur(zaman: Zaman, etiket: str = ""):
    """Belirtilen saate alarm kurar.
        zaman: alarmın çalacağı an (ör. 'yarın sabah yedi buçuk')
        etiket: alarmın adı"""
    ...                                   # alarmı kuran kendi kodunuz; dönüş sözlüğü modele sonuç olarak gider

@arac(onay=True)                          # geri alınamaz işlem: yürütmeden önce kullanıcıya sorulur
def mesaj_gonder(kisi: str, metin: str):
    """Bir kişiye kısa mesaj gönderir.
        kisi: alıcının adı
        metin: mesajın metni"""
    ...

with Asistan(ses=False, araclar=[alarm_kur, mesaj_gonder]) as a:
    print(a.sor("Yarın sabah yedi buçuğa alarm kurar mısın?"))
```

- **Yerleşik araçlar.** `Asistan()` ve `ulag` aşağıdaki araçlarla açılır (`araclar=[]` ya da `ulag --araclar kapali` kapatır;
  `araclar=[...]` verilirse yalnız onlar):

  | Araç | Ne yapar | Hız |
  |---|---|---|
  | `saat_tarih` | Bilgisayarın saati ve tarihi | hızlı |
  | `zamanlayici_kur`, `zamanlayicilar`, `zamanlayici_iptal` | Geri sayım; süre dolunca asistan kendiliğinden haber verir. Asistan kapanınca zamanlayıcılar da biter | hızlı |
  | `hesapla` | Aritmetik (yalnız sayılar ve `+ - * / % **`) | hızlı |
  | `vikipedide_ara` | Türkçe Vikipedi'den en uygun maddenin özeti | yavaş (internet) |
  | `hava_durumu` | Open-Meteo'dan şimdiki hava ya da önümüzdeki 7 gün | yavaş (internet) |

  İnternet araçları kullanıcının sorgusunu bu servislere gönderir; dönen metin modele yalnız bilgi olarak verilir. Genel web araması
  (haber, fiyat, döviz) yok. Araç sonuçlarındaki sayılar seslendiricinin okuyacağı biçimde verilir (ör. "on beş sıfır beş").
- **Türler.** `str`, `int`, `float`, `bool`; `Zaman` (ör. "yarın sabah yedi buçuk" → ISO 8601), `Tarih` (gün), `Sure` (ör. "beş dakika"
  → saniye). Türkçe zaman ve süre ifadelerini kod çözer, model değil. OpenAI biçiminde bir tanım sözlüğü ve işlev de verilebilir.
- **Akış.** Dil modeli çağrıyı biçim kuralına (dilbilgisi) bağlı yazar; çağrı seslendirilmez. Cevap yalnız çağrıdan oluşuyorsa asistan
  "Bir saniye." der; yalnız hızlı araçlar çağrıldıysa demez ve sonuç hemen söylenir. Araç, cevap kesilmeden bitip sohbet geçmişine yazıldıktan sonra `Asistan`'ın sürecinde çalışır; kullanıcının araya
  girdiği cevaptaki çağrı yürütülmez. Sonuç modele döner ve asistan onu söyler.
- **Hızlı ve yavaş araç.** `@arac(hizli=True)`: yürütmesi yarım saniyenin altında kalan, ağa çıkmayan araçlar (saat, hesap gibi).
  Dolgu kararı araç çalışmadan önce verildiği için hız araç tanımında bildirilir; işaretsiz araç yavaş sayılır. Hızlı işaretli bir araç
  700 ms'yi aşarsa uyarı yazılır.
- **Onay.** `onay=True` araçta ilk çağrı yürütülmez; asistan kullanıcıya sorar, "evet" gibi bir onaydan sonra yürütülür.
- **Geçmiş.** `mesajlar()` çağrıları OpenAI biçiminde verir: asistan mesajında `tool_calls`, sonuçlar `role: "tool"`.
- `arac_ekle(islev)`, `arac_sil(ad)`: değişiklik bir sonraki `baslat()`'ta geçerli olur.
- Dil modeli araç çağırma için eğitilmedi; Qwen3.5-4B'nin kendi araç şablonu kullanılır. Kendi denemelerimizde tek araçlı isteklerde
  çağrı ~%90–97 doğru, gerek yokken çağrı ~%3.
- Araç çağırma dilbilgisi ister: eski kurulumda `ulag kur` yeniden çalıştırılmalı. Ara katman eskiyse (Windows'un önceden derlenmiş
  ara katmanı bu sürümde böyle) asistan araçsız açılır ve uyarı yazar.

### WebSocket sunucusu (OpenAI Realtime uyumlu)

Başka uygulamalar (tarayıcı sayfası, masaüstü programı, başka bir dilde yazılmış istemci) sisteme OpenAI Realtime API'nin olay biçimiyle
bağlanabilir. Ses istemciden gelir ve istemciye gider; konuşma tanıma, sıra yönetimi ve ses sentezi bu makinede çalışır.

```bash
pip install "ulag[sunucu]"     # websockets (BSD-3, ~0,2 MB)
ulag sunucu                         # ws://127.0.0.1:8790/v1/realtime  (--port ile değiştirilebilir; Ctrl+C kapatır)
```

- **Erişim:** Sunucu yalnız bu makineden gelen bağlantıları kabul eder. İlk açılışta bir erişim anahtarı üretilir ve
  `~/.config/ulag/sunucu_anahtari` dosyasına yalnız sahibinin okuyabileceği izinle yazılır. İstemci anahtarı `Authorization: Bearer <anahtar>`
  başlığıyla ya da tarayıcıda `openai-insecure-api-key.<anahtar>` alt protokolüyle verir. `Origin` başlığı gönderen bağlantılar yalnız
  `localhost` / `127.0.0.1` kaynaklıysa kabul edilir. Aynı anda tek bağlantı açılabilir.
- **Ses biçimi:** 24 kHz, 16 bit, tek kanal PCM (`input_audio_buffer.append`, `response.output_audio.delta`). Ses gerçek zamanlı akar.
  Yankıyı istemci gidermelidir (tarayıcıların yankı gidericisi yeterlidir).
- **Desteklenen olaylar:** `session.update`, `input_audio_buffer.append` / `clear`, `conversation.item.create` (kullanıcının yazılı iletisi;
  kesmeden, sıra boşalınca cevaplanır; ya da araç sonucu `function_call_output`), `response.create` (yok sayılır; cevap kendiliğinden gelir), `conversation.item.truncate`.
  Sunucudan: `session.created` / `updated`, `input_audio_buffer.speech_started` / `speech_stopped`,
  `conversation.item.input_audio_transcription.completed`, `response.created` … `response.output_audio.delta`,
  `response.output_audio_transcript.delta` … `response.done` (`completed` ya da araya girildiyse `cancelled`), `error`.
- **Araçlar:** Yerleşik araçları sunucu kendisi yürütür. Uygulamanın kendi araçları sunucu açılırken JSON dosyasıyla tanımlanır
  (OpenAI Realtime ya da Chat biçimi; `ulag sunucu --istemci_araclari araclar.json`). Bütün araçlar `session.created` içinde `tools`
  olarak listelenir. Asistan uygulamanın bir aracını çağırınca sunucu `response.output_item.added` (`function_call`),
  `response.function_call_arguments.delta` / `.done` ve `response.done` gönderir. Uygulama işi yapıp sonucu
  `conversation.item.create {"type": "function_call_output", "call_id": …, "output": …}` ile verir; asistan sonucu sesli söyler
  (`response.create` gerekmez, gönderilirse yok sayılır). Araçlar açılışta sabittir: `session.update` ile yeni araç eklenemez
  (`error`, `unsupported_tool`). Aynı cevapta hem yerleşik hem uygulama aracı çağrılması sınanmadı.
- **Farklar:** Söz sonunu her zaman bu sistemin sıra yöneticisi bulur (`input_audio_buffer.commit` gerekmez). Asistan konuşurken
  `speech_started` gönderilmez; "hı hı" gibi kısa geri bildirimler cevabı kesmez, gerçek bir araya girmede cevap `cancelled` olarak biter.
  `response.cancel`, talimat ve ses seçimi bu sürümde desteklenmez. OpenAI'nin resmî istemci kütüphaneleriyle uyum sınanmadı.

## Yapılandırma

Yollar önce ortam değişkenlerinden, sonra `$XDG_CONFIG_HOME/ulag/ayar.json` (varsayılan `~/.config/ulag/ayar.json`; Windows'ta
`%APPDATA%\ulag\ayar.json`) dosyasından okunur. Ayar dosyasını `ulag kur` yazar.

| Anahtar | Ortam değişkeni | Açıklama |
|---|---|---|
| `paket` | `ULAG_PAKET` | Model paketi dizini |
| `llama_dizini` | `ULAG_LLAMA_DIZINI` | llama.cpp b11972 paylaşımlı kütüphaneleri (`libllama.so`, `libggml*.so`; Windows'ta `llama.dll`, `ggml*.dll`) |
| `shim` | `ULAG_SHIM` | Derlenmiş beyin katmanı (`libbrain_shim.so`; Windows'ta `brain_shim.dll`) |
| `piper_ses` | `ULAG_PIPER_SES` | Piper ses modeli (`.onnx`; yanında aynı adlı `.onnx.json`) |
| `hafiza_dizini` | `ULAG_HAFIZA_DIZINI` | Oturumlar arası hafızanın dizini |

Model paketi her açılışta sağlama toplamlarıyla denetlenir; `ULAG_PAKET_DENETIM=boyut` yalnız dosya boyutlarını denetler.

## Sorun giderme

| Belirti | Olası neden ve çözüm |
|---|---|
| "mikrofondan ses gelmiyor" uyarısı | Mikrofon işletim sisteminde susturulmuş olabilir. PipeWire'da: `wpctl set-mute @DEFAULT_AUDIO_SOURCE@ 0` |
| "mikrofon kırpılıyor" uyarısı ya da alakasız cevaplar | Mikrofon kazancı çok yüksek; kırpılan ses tanıma doğruluğunu ciddi biçimde düşürür. Sessiz bir odada düzey −30…−40 dBFS civarında olmalıdır. Kazanç artırma (`Mic Boost`) kapatılıp düzey düşürülebilir: `wpctl set-volume @DEFAULT_AUDIO_SOURCE@ 0.5` |
| Asistan kendi sesine cevap veriyor ya da kendini kesiyor | Yankı giderici kapalı olabilir (`--aec yok`). Hoparlörle kullanımda `ulag gecikme` ile gecikmeyi ölçün: bazı aygıtlarda ses sürücüsü gecikmenin bir kısmını bildirmez (bir dizüstünde 65 ms eksik). Hoparlör düzeyini düşürün ya da kulaklık kullanın |
| `llama.cpp kütüphaneleri bulunamadı` | `ulag kur` tamamlanmamış ya da `ULAG_LLAMA_DIZINI` yanlış |
| `bs_init başarısız` ya da GPU bulunamadı | NVIDIA sürücüsünü ve CUDA 12 çalışma zamanını denetleyin (`ulag denetle`); gerekirse `pip install "ulag[cuda]"` |
| `TTS eklentisi kurulu değil` | `pip install ulag-piper` |
| `paket bozuk` ya da `sağlama toplamı tutmuyor` | Model paketi eksik ya da değiştirilmiş; `ulag kur` ile yeniden indirin |
| `PortAudio açılamadı` | `sudo apt install libportaudio2`; aygıtı `ulag cihazlar` ile denetleyin |
| Windows'ta ses kesik geliyor, söz yanlış anlaşılıyor | Aygıt WASAPI dışında bir sürücüyle (MME, DirectSound) açılmış olabilir; bunlar 10 ms'lik bloklarla sürekli taşar. `--cihaz` verilmezse `ulag` WASAPI'nin varsayılan aygıtlarını seçer. Aygıtı elle verirken `ulag cihazlar` çıktısının sürücü sütununda WASAPI yazan adı seçin, ör. `--cihaz "Realtek(R) Audio WASAPI"` |

## Kısıtlar

- **Platform.** Linux x86_64 ve Windows 10/11 x64, NVIDIA ekran kartıyla. macOS desteklenmez. Gecikme ölçümleri Linux'ta
  yapıldı. Windows'ta kurulum, testler ve kısa bir sesli konuşma bir makinede denendi; gecikmesi ölçülmedi. Windows'ta süreçler yerel
  TCP (yalnız 127.0.0.1, paylaşılan anahtarla) üzerinden konuşur; çekirdek sabitleme ve gerçek zamanlı iş parçacığı önceliği yoktur.
- **Dil.** Yalnız Türkçe.
- **Konuşma tanıma.** Kısa ve seyrek kelimelerde, özel adlarda ve gürültülü ortamda hata yapabilir. Tanıma hataları cevabın
  konusunu kaydırabilir.
- **Cevap kalitesi.** 4 milyar parametreli, 4 bit nicemlenmiş bir dil modeli kullanılır; bilgi hataları ve tutarsız cümleler
  görülebilir. Sistemin bilgisi modelin eğitim verisiyle sınırlıdır.
- **Dış arayüz.** WebSocket sunucusu yalnız bu makineden erişilebilir; ağdaki başka cihazlar (telefon) bağlanamaz. OpenAI Realtime
  protokolünün bir alt kümesi desteklenir (yukarıda).
- **Girdi.** Ses ve yazı. Yazı beyne kullanıcı sözü olarak gider; araç sonuçları şablonun araç sonucu biçimiyle gider.
- **Araç çağırma.** Araçlar oturum açılırken isteme girer; oturum sürerken eklenen araç sonraki açılışta geçerli olur. Kullanıcı
  sözünü bitirmeden araç çağrılmaz. Yalnız tam metin kipinde ve sesli kipte denendi. Yerleşik araçlarda genel web araması yok.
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
pip install -e ".[cuda]" -e ./ulag_piper setuptools     # setuptools: test_ayrim tekerleği yalıtımsız kurar
ulag kur && ulag denetle
```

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
