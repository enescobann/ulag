# Komut satırı

## Komutlar

```bash
ulag                        # sürekli dinleme (varsayılan)
ulag --kip bas              # bas-konuş: yalnız tuş basılıyken dinler
ulag --kip kapali           # dinleme kapalı başlar, tuşla açılır
ulag --metin                # tam metin kipi: ses açılmaz, uçbirimde yazışılır
ulag cihazlar               # ses aygıtlarını listeler
ulag --cihaz 3              # aygıtı numarayla ya da adın bir parçasıyla seçer (--cihaz "USB")
ulag gecikme                # hoparlör → mikrofon gecikmesini ölçer ve aygıta göre kaydeder (~25 s ses çalar)
ulag --aec yok              # yankı gidericiyi kapatır (kulaklıkla kullanım)
ulag --kayit 1              # olaylara ek olarak mikrofon ve hoparlör seslerini de kaydeder
ulag --hafiza kapali        # bu oturum hafızaya ne yazar ne okur
ulag --araclar kapali       # yerleşik araçlar kapalı
ulag hafiza goster          # hafızadaki oturumlar ve kayıtlar (ayrıntı: Hafıza)
ulag sunucu                 # OpenAI Realtime uyumlu WebSocket sunucusu (ayrıntı: Realtime sunucusu)
ulag kur                    # kurulum (ayrıntı: Kurulum)
ulag denetle [DİZİN]        # kurulumu ya da yalnız bir model paketini denetler
```

Bütün seçenekler: `ulag --help`, `ulag sunucu --help`, `ulag hafiza --help`.

## Tuşlar

Sistem açıldığında "hazır" yazar. Uçbirimde kullanılan tuşlar:

| Tuş | İşlev |
|---|---|
| `b` (basılı tutulur) | Bas-konuş: basılıyken dinler, bırakılınca dinleme kapanır |
| boşluk | Sürekli dinlemeyi açar / kapatır |
| `t` | Yazıyla söz: satır yazılır, Enter gönderir, Esc vazgeçer |
| `q` | Çıkış; bütün süreçler sırayla kapatılır |
| Ctrl+C | `q` ile aynı sıralı kapanış (`ulag --metin` ve `ulag sunucu` için de geçerli). İkinci Ctrl+C süreçleri beklemeden kapatır |

## Oturum kayıtları

Her oturum `~/.local/share/ulag/kayitlar/<zaman>/` altına yazılır (`--cikti` ile değiştirilebilir):

| Dosya | İçerik |
|---|---|
| `events.jsonl` | Oturumun zaman damgalı olay kaydı (tanınan kelimeler, asistanın kararları, çalma) |
| `mesajlar.json` | Sohbet geçmişi, OpenAI sohbet mesajı biçiminde |
| ses dosyaları | Yalnız `--kayit 1` ile: mikrofon ve hoparlör sinyalleri |
