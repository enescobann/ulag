# Araçlar

Asistan, Python işlevlerini araç olarak çağırabilir: alarm kurmak, bir servise sormak, mesaj göndermek gibi. Yerleşik araçlarla
gelir; kendi araçlarınızı da ekleyebilirsiniz.

## Yerleşik araçlar

`Asistan()` ve `ulag` aşağıdaki araçlarla açılır. `Asistan(araclar=[])` ya da `ulag --araclar kapali` kapatır;
`Asistan(araclar=[...])` verilirse yalnız verilenler kullanılır.

| Araç | Ne yapar | Hız |
|---|---|---|
| `saat_tarih` | Bilgisayarın saati ve tarihi | hızlı |
| `zamanlayici_kur`, `zamanlayicilar`, `zamanlayici_iptal` | Geri sayım; süre dolunca asistan kendiliğinden haber verir. Asistan kapanınca zamanlayıcılar da biter | hızlı |
| `hesapla` | Aritmetik (yalnız sayılar ve `+ - * / % **`) | hızlı |
| `vikipedide_ara` | Türkçe Vikipedi'den en uygun maddenin özeti | yavaş (internet) |
| `hava_durumu` | Open-Meteo'dan şimdiki hava ya da önümüzdeki 7 gün (API anahtarı gerekmez) | yavaş (internet) |

İnternet araçları yalnız çağrıldıklarında ağa çıkar ve yalnız sorguyu (aranan konu, şehir adı) bu servislere gönderir; dönen metin
modele bilgi olarak verilir. Genel web araması (haber, fiyat, döviz) yok. Araç sonuçlarındaki sayılar seslendiricinin okuyacağı
biçimde verilir (ör. "on beş sıfır beş").

## Kendi aracınızı eklemek

Araç tanımı işlevin tür ipuçlarından ve belge metninden çıkarılır:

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

Yerleşik araçları kendi araçlarınızla birlikte kullanmak için listeye ekleyin:

```python
from ulag.araclar_varsayilan import VARSAYILAN

Asistan(araclar=[*VARSAYILAN, alarm_kur])
```

### Türler

| Tür | Model ne yazar | İşleve ne gelir |
|---|---|---|
| `str`, `int`, `float`, `bool` | değer | değer |
| `Zaman` | "yarın sabah yedi buçuk" | ISO 8601 zaman |
| `Tarih` | "yarın" | tarih (`YYYY-AA-GG`) |
| `Sure` | "beş dakika" | saniye |

Türkçe zaman ve süre ifadelerini model değil kod çözer. Süsleyici yerine OpenAI biçiminde bir tanım sözlüğü ve işlev de verilebilir.

### Süsleyici seçenekleri

| Seçenek | Etkisi |
|---|---|
| `onay=True` | İlk çağrı yürütülmez; asistan kullanıcıya sorar, "evet" gibi bir onaydan sonra yürütülür |
| `hizli=True` | Hızlı araç: "Bir saniye." dolgusu çalınmaz (aşağıda) |
| `gelecek=True` | `Zaman` argümanında geçmişte kalan saat ertesi güne kayar (alarm gibi) |
| `ad`, `aciklama` | Aracın adı ve açıklaması; verilmezse işlevin adı ve belge metni (argüman satırları dışında) |
| `yan_etki` | `"yazma"` (varsayılan) ya da `"okuma"` (yalnız bilgi okuyan araç) |

## Akış

1. Dil modeli çağrıyı biçim kuralına (dilbilgisi) bağlı yazar; çağrı seslendirilmez.
2. Cevap yalnız çağrıdan oluşuyorsa asistan "Bir saniye." der. Yalnız hızlı araçlar çağrıldıysa demez.
3. Araç, cevap kesilmeden bitip sohbet geçmişine yazıldıktan sonra `Asistan`'ın sürecinde çalışır. Kullanıcının araya girdiği
   cevaptaki çağrı yürütülmez.
4. Sonuç modele döner ve asistan onu söyler.

`mesajlar()` çağrıları OpenAI biçiminde verir: asistan mesajında `tool_calls`, sonuçlar `role: "tool"`.

## Hızlı ve yavaş araç

`@arac(hizli=True)`: yürütmesi yarım saniyenin altında kalan, ağa çıkmayan araçlar (saat, hesap gibi). Dolgu kararı araç
çalışmadan önce verildiği için hız araç tanımında bildirilir; işaretsiz araç yavaş sayılır. Hızlı işaretli bir araç 700 ms'yi aşarsa
uyarı yazılır.

## Doğruluk ve sınırlar

- Dil modeli araç çağırma için ayrıca eğitilmedi; Qwen3.5-4B'nin kendi araç şablonu kullanılır. Kendi denemelerimizde tek araçlı
  isteklerde çağrı ~%90–97 doğru, gerek yokken çağrı ~%3.
- Araçlar oturum açılırken isteme girer: `arac_ekle(islev)` ve `arac_sil(ad)` bir sonraki `baslat()`'ta geçerli olur.
- Kullanıcı sözünü bitirmeden araç çağrılmaz.
- Araç varken bağlam 8.192 token'dır.
- Araç çağırma, beyin katmanının dilbilgisi desteği ister: eski kurulumda `ulag kur` yeniden çalıştırılmalı. Katman eskiyse
  (Windows'un önceden derlenmiş katmanı bu sürümde böyle) asistan araçsız açılır ve uyarı yazar.
- Realtime sunucusunda araçlar: [Realtime sunucusu](realtime.md#araclar).
