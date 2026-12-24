# Mimari

`ulag` bir model değildir; hazır açık modelleri (konuşma tanıma, dil modeli, konuşma sentezi, ses etkinliği algılama) bir araya
getiren bir sistemdir. Bu bölüm parçaların nasıl birlikte çalıştığını anlatır.

## Süreçler

Sistem, yerel soketler üzerinden haberleşen dört ayrı süreçten oluşur:

```mermaid
flowchart LR
    M([mikrofon]) --> I
    I --> H([hoparlör])
    I["İstemci<br/>ses giriş/çıkışı, yankı giderme"] <--> S["Sunucu<br/>konuşma tanıma, sıra yönetimi"]
    S <--> B["Beyin<br/>dil modeli (ekran kartı)"]
    S <--> T["Ses eklentisi<br/>konuşma sentezi"]
```

| Süreç | Görev | Bileşenler | Donanım |
|---|---|---|---|
| İstemci | Mikrofon ve hoparlör, yankı giderme, ses etkinliği algılama | PortAudio, LiveKit (WebRTC AEC3), Silero VAD | İşlemci |
| Sunucu | Akışlı konuşma tanıma, konuşma sırasının yönetimi | [seda-v0.2](https://huggingface.co/atasoglu/seda-v0.2) (sherpa-onnx) | İşlemci |
| Beyin | Cevap üretimi | Qwen3.5-4B (Q4_K_M), llama.cpp (CUDA) | Ekran kartı (~3 GB) |
| Ses eklentisi | Konuşma sentezi | Piper, `tr_TR-dfki-medium` sesi | İşlemci |

- Ses giriş-çıkışı ayrı bir süreçte çalıştığı için konuşma tanıma ve dil modelinin yükünden etkilenmez.
- Ses eklentisi GPL lisanslı Piper'ı kullandığından ayrı süreçte çalışır ve ayrı paket (`ulag-piper`) olarak dağıtılır; çekirdek
  kütüphane böylece Apache-2.0 kalır.
- [Realtime sunucusu](realtime.md) kipinde istemcinin yerini, sesi mikrofon ve hoparlör yerine WebSocket'ten alıp veren bir istemci
  alır; sunucu, beyin ve ses eklentisi aynıdır.
- Araçlar `Asistan`'ın kendi sürecinde yürütülür. Oturum sonu hafıza çıkarımı ayrı bir arka plan sürecinde yapılır.

## Konuşma sırası

Sıra yöneticisi, kullanıcının sözünün bitip bitmediğine ve asistanın ne zaman konuşacağına karar verir. Temel kural:
**sözü kesmek, geç cevap vermekten pahalıdır.**

### Söz sonu

Kullanıcı sustuğunda sıra yöneticisi o ana kadar söylenenleri üç sınıftan birine koyar ve sınıfın bekleme süresi kadar sessizlik
olursa söz alır:

| Sınıf | Ne zaman | Bekleme |
|---|---|---|
| A: bitti gibi | Söz tamamlanmış görünüyor (dil modelinin söz sonu değerlendirmesi, noktalama) | 1.000 ms |
| B: belirsiz | Ne bitmiş ne devam edecek gibi | 1.200 ms |
| C: devam ipucu | Söz "ve", "ama", "şey" gibi bir devam sözcüğüyle bitiyor ya da kelimesiz bir dolgu sesi var | 1.500 ms |

Bu temkinli bir varsayılandır: insanlar arasında söz alma genellikle daha hızlıdır, ama yanlış anda söz almak kullanıcının
sözünü keser.

### Cevabın önceden hazırlanması

Cevap, bekleme süresinin dolmasını beklemeden hazırlanır: kullanıcı susar susmaz dil modeli cevaba başlar, ilk parçası seslendirilir
ve istemcide hazır tutulur. Bekleme dolunca hazır ses hemen çalar. Kullanıcı bu arada konuşmaya devam ederse hazırlanan cevap atılır
ve iki parça tek soru olarak ele alınır.

### Araya girme

Asistan konuşurken kullanıcı konuşmaya başlarsa asistanın sesi kısılır. Söz gerçek bir araya girmeyse asistan susar ve sırayı
bırakır; "hı hı", "evet", "tamam" gibi kısa bir geri bildirimse ses eski düzeyine döner ve asistan devam eder.

### Sohbet geçmişi

Sohbet geçmişine asistanın yalnız kullanıcının gerçekten duyduğu kısmı yazılır; kesilen cevap "…" ile biter. Böylece asistan
söyleyemediği şeyi söylemiş saymaz.

## Bağlam ve hafıza

Dil modelinin bağlam penceresi 8.192 token'dır (hafıza ve araçlar kapalıyken 4.096); uzun sohbetlerde en eski konuşmalar bağlamdan
düşer. Önceki oturumlardan hatırlananlar oturum başında hafıza bloğuyla gelir ([Hafıza](hafiza.md)).

## Gecikme

Cevap, kullanıcı konuşmasını bitirmeden hazırlanmaya başladığı için gecikmeyi büyük ölçüde söz sonundaki bekleme süresi belirler.
RTX 4060 Laptop (8 GB) üzerinde, makinede başka yük yokken, kısa test konuşmalarında söz bitiminden asistanın ilk sesine kadar
ortanca ~1,05 saniye ölçülmüştür.
