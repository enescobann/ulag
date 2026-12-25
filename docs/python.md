# Python arayüzü

`Asistan`, sistemi ayrı alt süreçler olarak başlatır ve yönetir. Model paketi `ulag kur`'un yazdığı ayardan okunur.

## Sesli kip

```python
from ulag.asistan import Asistan

with Asistan(kip="ac") as a:
    for ev in a.olaylar(tur={"decision"}):          # asistanın sıra kararları, canlı
        print(ev["body"]["kind"])
        if ev["body"]["kind"] == "take" and len(a.mesajlar()) >= 6:
            break
    print(a.mesajlar())
```

## Metin kipi

Tam metin kipinde (`ses=False`) mikrofon, hoparlör, konuşma tanıma ve ses sentezi açılmaz; sistem birkaç saniyede hazır olur ve
cevaplar dil modelinin üretim hızında gelir. Sıra yönetimi ve sohbet geçmişi sesli kiptekiyle aynıdır:

```python
from ulag.asistan import Asistan

with Asistan(ses=False) as a:
    print(a.sor("Merhaba! Yarın için kısa bir yapılacaklar listesi önerir misin?"))
```

## `Asistan`

```python
Asistan(paket=None, kip="ac", cihaz=None, aec="livekit", kayit=False, cikti=None, ses=True, d_ek_ms=None,
        hafiza=True, hafiza_blok=True, hafiza_ham=800, n_ctx=0, araclar=None)
```

| Parametre | Anlamı |
|---|---|
| `paket` | Model paketi dizini; verilmezse `ulag kur` ayarı. Hemen denetlenir; eksik ya da bozuksa `PaketHatasi` |
| `kip` | `"ac"` sürekli dinleme, `"bas"` bas-konuş, `"kapali"` kapalı başlar |
| `cihaz` | Ses aygıtı (numara ya da adın bir parçası) |
| `aec` | Yankı giderici: `"livekit"` (varsayılan), `"livekit_ns"`, `"speex"` ya da `"yok"` (kulaklıkla) |
| `kayit`, `cikti` | Ses kaydı; oturum kayıt dizini |
| `ses` | `False`: tam metin kipi |
| `d_ek_ms` | Döngü gecikmesi düzeltmesi (ms); verilmezse `ulag gecikme` kaydı |
| `hafiza` | `True` varsayılan dizin, dizin yolu ya da `False` (kapalı). Bkz. [Hafıza](hafiza.md) |
| `hafiza_blok`, `hafiza_ham` | Oturum sonu çıkarımı ve oturum başı bloğu; bloktaki ham döküm (token) |
| `n_ctx` | Bağlam boyu; `0`: hafıza bloğu ya da araç varsa 8.192, değilse 4.096 |
| `araclar` | `None` yerleşik araçlar, `[]` araçsız, liste verilirse yalnız onlar. Bkz. [Araçlar](araclar.md) |

| Yöntem | İşlev |
|---|---|
| `baslat()`, `durdur()` | Süreçleri başlatır / temiz biçimde kapatır. Nesne bağlam yöneticisi (`with`) olarak da kullanılabilir |
| `dinleme("ac" \| "kapat")` | Dinlemeyi açar ya da kapatır |
| `bas()`, `birak()` | Bas-konuş |
| `sor(metin, zaman_asimi=120)` | Yazılı söz verir ve cevabın metnini döndürür (sesli kipte asistanın gerçekten söylediği kısım) |
| `yaz(metin, kes=False)` | Yazılı söz. Asistan ya da kullanıcı konuşuyorsa bekler, sıra boşalınca söz sonu beklemesi olmadan cevaplanır. `kes=True` asistanın o anki cevabını keser |
| `olaylar(tur=None, takip=True)` | `events.jsonl` satırlarını sözlük olarak verir; `takip=True` iken sistem çalıştıkça yenilerini bekler |
| `mesajlar()` | Sohbet geçmişi (`role`, `content`) |
| `hafiza()`, `unut(kimlik)` | Hafızanın tamamı (sözlük); bir oturumu ya da kaydı siler |
| `arac_ekle(islev)`, `arac_sil(ad)` | Araç ekler / kaldırır (sonraki `baslat()`'ta geçerli) |
| `calisiyor()`, `bekle()` | Sistemin çalışıp çalışmadığı; çıkışı bekleyip çıkış kodunu döndürür |

## Olaylar

Olaylar sözlük olarak verilir; `type` alanı olayın türünü, `body` alanı içeriğini taşır. Örneğin `decision` olayları asistanın sıra
kararlarıdır (`take`: söz alındı, `yield`: kullanıcı araya girdi ve asistan sustu). Olay biçimi alfa sürümler arasında değişebilir.

## Sohbet geçmişi

`mesajlar()` OpenAI sohbet mesajı biçimini kullanır. Asistanın mesajına yalnız kullanıcının gerçekten duyduğu kısım yazılır; kesilen
cevap "…" ile biter.

```json
[{"role": "system", "content": "Sen Türkçe konuşan bir sesli asistansın. …"},
 {"role": "user", "content": "Kahvaltıda ne yesem?"},
 {"role": "assistant", "content": "Menemen güzel olur, yanına…"}]
```

Araç çağrıları da aynı biçimdedir: asistan mesajında `tool_calls`, sonuçlar `role: "tool"`.
