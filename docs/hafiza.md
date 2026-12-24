# Hafıza

Oturumlar arası hafıza varsayılan açıktır ve yalnız bu bilgisayarda tutulur: `~/.local/share/ulag/hafiza/` (Windows'ta
`%LOCALAPPDATA%\ulag\hafiza`).

## Nasıl çalışır

- **Oturum dökümü.** Her oturumun sohbet dökümü (yalnız metin; ses saklanmaz) oturum kapanınca hafıza dizinine yazılır ve 60 gün
  sonra silinir. Beynin bağlamı uzun sohbetlerde kırpılsa da döküm oturumun tamamını içerir.
- **Oturum sonu çıkarımı.** Oturum kapanınca arka planda (`ulag hafiza cikar`, aynı dil modeli ekran kartında) sohbetten kalıcı
  bilgiler (ad, tercihler, süren işler), oturumun özeti ve bir genel özet çıkarılır. Model, JSON şemasından üretilen bir dilbilgisine
  bağlı ürettiği için çıktı her zaman geçerli JSON'dur.
- **Oturum başı bloğu.** Sonraki oturumda bu bilgiler, genel özet ve son oturumların ham dökümünden bir kesit (varsayılan 800 token)
  sistem istemine eklenir. Bu yüzden bağlam 8.192 token'dır (ekran kartında ~130 MiB fazla). Konuşma sırasında hız değişmez;
  açılış ~1 s uzar.
- **Unutma.** Kullanıcı "bunu unut" derse ilgili bilgi hafızadan silinir ve dökümden de çıkarılır; bu, oturum kapanırken modelsiz ve
  anında yapılır. Dil modeli o oturumun bağlamından bilgiyi silemez; asistan o oturumda konuyu tekrar açmaz.
- **Açılış beklemez.** Kapanıştan hemen sonra yeniden açılınca süren çıkarım durdurulur; o oturum bir sonraki kapanışta çıkarılır
  (bu arada bilgileri blokta yok, ham dökümde var).

## Komutlar

```bash
ulag hafiza goster                 # oturumlar ve kayıtlar
ulag hafiza sil 20261222-190500    # bir oturumu sil
ulag hafiza sil --hepsi            # her şeyi sil
ulag hafiza disa-aktar hafiza.json # tamamını tek dosyaya yaz
ulag hafiza cikar                  # bekleyen oturumların çıkarımını şimdi yap
ulag --hafiza kapali               # bu oturum hafızaya ne yazar ne okur
```

Hafızadaki her değişiklik (içerik değil: ne ve ne zaman) `degisiklik.jsonl`'a yazılır.

## Python'dan

```python
from ulag.asistan import Asistan

a = Asistan(hafiza=True)              # varsayılan dizin; bir dizin yolu ya da False da verilebilir
print(a.hafiza())                     # hafızanın tamamı (sözlük)
a.unut("20261222-190500")             # bir oturumu ya da kaydı siler
```

| Ayar | Etkisi |
|---|---|
| `Asistan(hafiza=False)`, `ulag --hafiza kapali` | Hafıza tümden kapalı: döküm yazılmaz, blok eklenmez |
| `Asistan(hafiza_blok=False)` | Çıkarım ve oturum başı bloğu kapalı; dökümler yine kaydedilir |
| `Asistan(hafiza_ham=N)` | Bloktaki ham döküm kesitinin boyu (token) |
| `ULAG_HAFIZA_DIZINI` | Hafıza dizini |

## Eski kurulum ve Windows

Çıkarım, beyin katmanının dilbilgisi desteğiyle derlenmiş olmasını ister. Eski bir kurulumdan yükseltiyorsanız `ulag kur`'u yeniden
çalıştırın. Eski katmanla çıkarım yapılmaz, dökümler kaydedilmeye devam eder. Windows'un önceden derlenmiş katmanında dilbilgisi bu
sürümde yok.
