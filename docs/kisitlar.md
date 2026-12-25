# Kısıtlar

- **Platform.** Linux x86_64 ve Windows 10/11 x64, NVIDIA ekran kartıyla. macOS desteklenmez. Gecikme ölçümleri Linux'ta
  yapıldı. Windows'ta kurulum, testler ve kısa bir sesli konuşma bir makinede denendi; gecikmesi ölçülmedi. Windows'ta süreçler yerel
  TCP (yalnız 127.0.0.1, paylaşılan anahtarla) üzerinden konuşur; çekirdek sabitleme ve gerçek zamanlı iş parçacığı önceliği yoktur.
- **Windows'ta hafıza çıkarımı ve araçlar.** Önceden derlenmiş Windows beyin katmanı bu sürümde dilbilgisi desteği taşımıyor:
  çıkarım yapılmaz, araçlar kapalı açılır.
- **Dil.** Yalnız Türkçe.
- **Konuşma tanıma.** Kısa ve seyrek kelimelerde, özel adlarda ve gürültülü ortamda hata yapabilir. Tanıma hataları cevabın
  konusunu kaydırabilir.
- **Cevap kalitesi.** 4 milyar parametreli, 4 bit nicemlenmiş bir dil modeli kullanılır; bilgi hataları ve tutarsız cümleler
  görülebilir. Sistemin bilgisi modelin eğitim verisiyle sınırlıdır.
- **Dış arayüz.** WebSocket sunucusu yalnız bu makineden erişilebilir; ağdaki başka cihazlar (telefon) bağlanamaz. OpenAI Realtime
  protokolünün bir alt kümesi desteklenir ([Realtime sunucusu](realtime.md)).
- **Girdi.** Ses ve yazı. Yazı beyne kullanıcı sözü olarak gider; araç sonuçları şablonun araç sonucu biçimiyle gider.
- **Araç çağırma.** Araçlar oturum açılırken isteme girer; oturum sürerken eklenen araç sonraki açılışta geçerli olur. Kullanıcı
  sözünü bitirmeden araç çağrılmaz. Yalnız tam metin kipinde ve sesli kipte denendi. Yerleşik araçlarda genel web araması yok.
- **Yankı giderme.** Dizüstü bilgisayarın dahili hoparlörü ve mikrofonuyla denenmiştir. Farklı aygıtlarda ve yüksek kazançta
  başarım değişebilir.
- **Oturum süresi.** 1 saate kadar süren oturumlarda denenmiştir; daha uzun oturumlar denenmemiştir.
- **Ses lisansı.** Varsayılan Piper sesi `tr_TR-dfki-medium` CC BY-NC-SA 4.0 lisanslıdır ve ticari kullanıma izin vermez. Ticari
  kullanım için başka bir Piper sesi `ULAG_PIPER_SES` ile verilmelidir.
