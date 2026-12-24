# Realtime sunucusu

Başka uygulamalar (tarayıcı sayfası, masaüstü programı, başka bir dilde yazılmış istemci) sisteme
[OpenAI Realtime API](https://platform.openai.com/docs/guides/realtime)'nin olay biçimiyle bağlanabilir. Ses uygulamadan gelir ve
uygulamaya gider; konuşma tanıma, sıra yönetimi, dil modeli ve ses sentezi bu makinede çalışır.

```bash
pip install "ulag[sunucu]"     # websockets (BSD-3, ~0,2 MB)
ulag sunucu                    # ws://127.0.0.1:8790/v1/realtime  (--port ile değiştirilebilir; Ctrl+C kapatır)
```

## Erişim

- Sunucu yalnız bu makineden gelen bağlantıları kabul eder (`127.0.0.1`).
- İlk açılışta bir erişim anahtarı üretilir ve `~/.config/ulag/sunucu_anahtari` (Windows: `%APPDATA%\ulag\sunucu_anahtari`)
  dosyasına yalnız sahibinin okuyabileceği izinle yazılır.
- İstemci anahtarı `Authorization: Bearer <anahtar>` başlığıyla ya da tarayıcıda `openai-insecure-api-key.<anahtar>` alt
  protokolüyle verir (OpenAI istemcilerinin `api_key` alanı).
- `Origin` başlığı gönderen bağlantılar yalnız `localhost` / `127.0.0.1` kaynaklıysa kabul edilir; böylece bir web sitesi yerel
  sunucuya bağlanamaz.
- Aynı anda tek bağlantı açılabilir.

| Durum | Cevap |
|---|---|
| Anahtar yok ya da yanlış | HTTP 401 |
| İzinsiz `Origin` | HTTP 403 |
| Başka bir bağlantı açık | HTTP 409 |

## Ses

- 24 kHz, 16 bit, tek kanal PCM; base64 ile (`input_audio_buffer.append`, `response.output_audio.delta`).
- Ses gerçek zamanlı akar: uygulama mikrofon sesini geldiği hızda göndermelidir; 2 saniyeden fazla biriken ses atılır. Ses
  gönderilmezse sunucu sessizlik varsayar.
- Yankıyı uygulama gidermelidir (tarayıcıların yankı gidericisi yeterlidir).

## Olaylar

**Uygulamadan sunucuya**

| Olay | Davranış |
|---|---|
| `session.update` | Yalnız `audio/pcm` 24 kHz kabul edilir; talimat ve ses seçimi yok sayılır. Cevap `session.updated` |
| `input_audio_buffer.append` / `clear` | Mikrofon sesi / tamponu boşaltma |
| `conversation.item.create` | Kullanıcının yazılı iletisi (`message`, `role: "user"`, `input_text`): asistanı kesmeden, sıra boşalınca cevaplanır. Ya da araç sonucu (`function_call_output`) |
| `response.create` | Yok sayılır; cevap kendiliğinden gelir |
| `conversation.item.truncate` | Onaylanır (`conversation.item.truncated`); duyulan kısım zaten sunucuda izlenir |
| `input_audio_buffer.commit` | Gerekmez; `error` (`server_turn_detection`) |
| `response.cancel` | Bu sürümde yok; `error` (`unsupported`). Asistanı sesle araya girerek kesin |

**Sunucudan uygulamaya**

| Olay | Ne zaman |
|---|---|
| `session.created`, `session.updated` | Bağlanınca; `session.update`'ten sonra |
| `input_audio_buffer.speech_started` / `speech_stopped` | Kullanıcı konuşmaya başladı / sustu (asistan konuşurken bildirilmez) |
| `conversation.item.added` | Kullanıcının yazılı iletisi ya da araç sonucu eklendi |
| `conversation.item.input_audio_transcription.completed` | Kullanıcının tanınan sözü |
| `response.created` | Cevap başladı (ilk kelimeyle ya da ilk duyulur sesle) |
| `response.output_item.added` / `done` | Cevap öğesi (mesaj ya da `function_call`) |
| `response.output_audio.delta` / `done` | Cevabın sesi, 40 ms'lik parçalar |
| `response.output_audio_transcript.delta` / `done` | Cevabın metni |
| `response.function_call_arguments.delta` / `done` | Uygulamanın aracı çağrıldı (aşağıda) |
| `response.done` | Cevap bitti: `completed`, ya da kullanıcı araya girdiyse `cancelled` |
| `error` | `error.code`: `unsupported_format`, `unknown_event`, `unsupported_tool` … |

## Örnek istemci

Yazılı bir soru gönderir, cevabın metnini yazdırır ve sesini `cevap.wav`'a kaydeder:

```python
import asyncio, base64, json, os, wave
from websockets.asyncio.client import connect

ANAHTAR = open(os.path.expanduser("~/.config/ulag/sunucu_anahtari")).read().strip()

async def main():
    async with connect("ws://127.0.0.1:8790/v1/realtime",
                       additional_headers={"Authorization": f"Bearer {ANAHTAR}"}) as ws:
        await ws.send(json.dumps({"type": "conversation.item.create", "item": {
            "type": "message", "role": "user",
            "content": [{"type": "input_text", "text": "Merhaba! Bana kısaca bir renk söyle."}]}}))
        ses = bytearray()
        async for m in ws:
            ev = json.loads(m)
            if ev["type"] == "response.output_audio_transcript.delta":
                print(ev["delta"], end="", flush=True)
            elif ev["type"] == "response.output_audio.delta":
                ses += base64.b64decode(ev["delta"])
            elif ev["type"] == "response.done":
                break
    with wave.open("cevap.wav", "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(bytes(ses))

asyncio.run(main())
```

## Araçlar

- **Yerleşik araçlar** (saat, zamanlayıcı, hesap, Vikipedi, hava durumu) sunucu tarafında yürütülür; uygulamaya `function_call`
  gitmez. `ulag sunucu --araclar kapali` kapatır.
- **Uygulamanın araçları** sunucu açılırken bir JSON dosyasıyla tanımlanır (OpenAI Realtime ya da Chat biçiminde araç listesi):

  ```bash
  ulag sunucu --istemci_araclari araclar.json
  ```

  ```json
  [{"type": "function", "name": "isik_ac", "description": "Odadaki ışığı açar.",
    "parameters": {"type": "object", "properties": {"oda": {"type": "string", "description": "odanın adı"}},
                   "required": ["oda"]}}]
  ```

- Bütün araçlar `session.created` içinde `tools` olarak listelenir.
- Asistan uygulamanın bir aracını çağırınca sunucu bunu ayrı bir cevap olarak bildirir: `response.created`,
  `response.output_item.added` (`type: "function_call"`, `name`, `call_id`), `response.function_call_arguments.delta` / `.done`
  (`arguments`, JSON metni), `response.output_item.done`, `response.done`.
- Uygulama işi yapıp sonucu gönderir; asistan sonucu sesli söyler (`response.create` gerekmez):

  ```json
  {"type": "conversation.item.create",
   "item": {"type": "function_call_output", "call_id": "<call_id>", "output": "{\"durum\": \"açıldı\"}"}}
  ```

- Bir cevapta birden çok çağrı varsa sonuç, hepsinin çıktısı gelince modele gider.
- Araçlar açılışta sabittir: `session.update` ile yeni araç eklenemez (`error`, `unsupported_tool`).

## OpenAI Realtime'dan farklar

- Söz sonunu her zaman bu sistemin sıra yöneticisi bulur; `turn_detection` ayarı yok sayılır, `input_audio_buffer.commit` gerekmez.
- Asistan konuşurken `speech_started` gönderilmez: "hı hı" gibi kısa geri bildirimler cevabı kesmez, gerçek bir araya girmede cevap
  `cancelled` olarak biter.
- `response.cancel`, talimat (`instructions`) ve ses seçimi bu sürümde desteklenmez.
- Sunucuya yalnız bu makineden bağlanılabilir; ağdaki başka cihazlar (telefon) bağlanamaz.
- OpenAI'nin resmî istemci kütüphaneleriyle uyum sınanmadı. Aynı cevapta hem yerleşik hem uygulama aracı çağrılması sınanmadı.
