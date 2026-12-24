# ulag

**Türkçe konuşan, sözünüzü kesmeyen, tek bilgisayarda çalışan sesli asistan.**

`ulag`, kullanıcıyla konuşarak sohbet eden, çift yönlü (sesten sese) bir sesli asistan sistemidir. Odağı, insan sohbetindeki sıra
alışverişini doğal biçimde yönetmektir:

- **Sözü kesmez.** Kullanıcının duraklaması ile konuşmasını bitirmesini birbirinden ayırmaya çalışır; emin olamadığında beklemeyi
  tercih eder.
- **Araya girilebilir.** Asistan konuşurken kullanıcı söze girerse asistan durur ve sırayı bırakır. "hı hı", "evet" gibi kısa onay
  sesleri konuşmayı kesmez.
- **Konuşurken dinler.** Konuşma, kullanıcı konuşurken metne çevrilir; cevap söz bitmeden hazırlanmaya başlar.
- **Bölünen soruyu birleştirir.** Kullanıcı duraklayıp devam ederse iki parça tek soru olarak ele alınır.
- **Kulaklıksız çalışır.** Yankı giderici, hoparlörden çıkan asistan sesini mikrofon sinyalinden ayıklar.
- **Hatırlar.** Önceki oturumlardan öğrendiklerini sonraki oturuma taşır ([Hafıza](hafiza.md)).
- **Araç çağırır.** Saat, zamanlayıcı, hesap, Vikipedi, hava durumu; kendi Python işlevleriniz ([Araçlar](araclar.md)).
- **Uygulamalara bağlanır.** OpenAI Realtime API biçiminde WebSocket sunucusu ([Realtime sunucusu](realtime.md)).

Her şey tek bir bilgisayarda çalışır. İnternete yalnız kurulumda (model indirme) ve iki yerleşik araç çağrıldığında
(Vikipedi, hava durumu) çıkılır; ses ve sohbet dökümü dışarı gönderilmez.

!!! note "Alfa sürüm"
    Programlama arayüzü, komut satırı seçenekleri ve varsayılan ayarlar sonraki sürümlerde değişebilir.

## Bu belgeler

| Sayfa | İçerik |
|---|---|
| [Kurulum](kurulum.md) | Gereksinimler, Linux ve Windows kurulumu, `ulag kur`, yükseltme |
| [Komut satırı](kullanim.md) | `ulag` komutları, tuşlar, oturum kayıtları |
| [Python arayüzü](python.md) | `Asistan` sınıfı, metin kipi, olaylar, sohbet geçmişi |
| [Hafıza](hafiza.md) | Oturumlar arası hafıza, çıkarım, unutma, `ulag hafiza` |
| [Araçlar](araclar.md) | Araç tanımlama, yerleşik araçlar, onay, hızlı ve yavaş araç |
| [Realtime sunucusu](realtime.md) | OpenAI Realtime uyumlu WebSocket sunucusu: erişim, olaylar, araçlar, örnek istemci |
| [Mimari](mimari.md) | Süreçler, sıra yönetimi, gecikme |
| [Yapılandırma](yapilandirma.md) | Ayar dosyası ve ortam değişkenleri |
| [Sorun giderme](sorun-giderme.md) | Sık görülen sorunlar |
| [Kısıtlar](kisitlar.md) | Bilinen sınırlar |
| [Lisans](lisans.md) | Kodun ve modellerin lisansları |
| [Geliştirme](gelistirme.md) | Kaynaktan kurulum, dosya haritası, testler |

## Bağlantılar

- Kod: [https://github.com/enescobann/ulag](https://github.com/enescobann/ulag)
- Paket: [pypi.org/project/ulag](https://pypi.org/project/ulag/)
- Model bankası (kullanılan modeller ve lisansları): [enescobann/ulag-repo](https://huggingface.co/enescobann/ulag-repo)
