"""S11b: OpenAI Realtime uyumlu WebSocket sunucusu uçtan uca (Asistan(mikrofon="ws")): erişim denetimi (anahtarsız / yanlış anahtar /
yabancı Origin / ikinci bağlantı reddedilir), session.created / updated, desteklenmeyen olayda error, yazılı ileti → sesli cevap
(response.created … response.output_audio.delta … response.done completed, döküm), istemci sessizlik gönderirken kendiliğinden söz yok.
Ses kaydı gerekmez. GPU, kurulum, eklenti ve websockets ister.  .venv/bin/python tests/test_ws.py [çıktı dizini]"""
import asyncio, base64, json, os, sys, time
from collections import Counter
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ulag.asistan import Asistan
from ulag.ws_istemci import anahtar_yolu, origin_izinli
from ulag import ayar as _ayar

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAKET = os.environ.get("ULAG_PAKET") or _ayar.yol("paket") or _ayar.gelistirme("PAKET", "")
PORT = int(os.environ.get("ULAG_WS_TEST_PORT", "8791")); URI = f"ws://127.0.0.1:{PORT}/v1/realtime"
SESSIZ = base64.b64encode(bytes(960 * 2)).decode()                  # 40 ms, 24 kHz pcm16


async def baglan_dene(**kw):
    from websockets.asyncio.client import connect
    from websockets.exceptions import InvalidStatus
    try:
        async with connect(URI, **kw) as w: await w.recv(); return 101
    except InvalidStatus as e: return e.response.status_code


async def senaryo(anahtar, n):
    from websockets.asyncio.client import connect
    H = {"Authorization": f"Bearer {anahtar}"}
    assert await baglan_dene() == 401; n += 1
    assert await baglan_dene(additional_headers={"Authorization": "Bearer yanlis"}) == 401; n += 1
    assert await baglan_dene(additional_headers=H, origin="https://kotu.example") == 403; n += 1
    gelen = []
    async with connect(URI, subprotocols=["realtime", f"openai-insecure-api-key.{anahtar}"]) as w:   # tarayıcı biçimi (alt protokol)
        assert await baglan_dene(additional_headers=H) == 409; n += 1

        async def al():
            async for m in w: gelen.append(json.loads(m))
        at = asyncio.create_task(al())
        await w.send(json.dumps({"type": "session.update", "session": {"type": "realtime"}}))
        await w.send(json.dumps({"type": "input_audio_buffer.commit"}))
        for _ in range(50):                                          # 2 s sessizlik: kendiliğinden söz alınmamalı
            await w.send(json.dumps({"type": "input_audio_buffer.append", "audio": SESSIZ})); await asyncio.sleep(0.04)
        assert not any(e["type"] == "response.created" for e in gelen), "sessizliğe cevap"; n += 1
        await w.send(json.dumps({"type": "conversation.item.create", "item": {"type": "message", "role": "user",
                                                                               "content": [{"type": "input_text", "text": "Merhaba! Bana kısaca bir renk söyle."}]}}))
        t0 = time.monotonic()
        while time.monotonic() - t0 < 40 and not any(e["type"] == "response.done" for e in gelen):
            await w.send(json.dumps({"type": "input_audio_buffer.append", "audio": SESSIZ})); await asyncio.sleep(0.04)
        await asyncio.sleep(0.3); at.cancel()
    say = Counter(e["type"] for e in gelen)
    assert say["session.created"] == 1 and say["session.updated"] == 1, say; n += 1
    assert [e["error"]["code"] for e in gelen if e["type"] == "error"] == ["server_turn_detection"], gelen; n += 1
    assert say["conversation.item.added"] == 1 and say["response.created"] == 1 and say["response.output_audio.delta"] > 10, say; n += 1
    d = next(e for e in gelen if e["type"] == "response.done")["response"]
    tr = d["output"][0]["content"][0]["transcript"]
    assert d["status"] == "completed" and tr.strip(), d; n += 1
    sira = [e["type"] for e in gelen if e["type"].startswith("response.")]
    assert sira[0] == "response.created" and sira[-1] == "response.done", sira[:3] + sira[-3:]; n += 1
    return n, tr


def main():
    cikti = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "runs", "s11", time.strftime("ws_%H%M%S"))
    n = 0
    assert origin_izinli(None) and origin_izinli("http://localhost:3000") and origin_izinli("null"); n += 1
    assert not origin_izinli("https://kotu.example") and not origin_izinli("http://localhost.kotu.com"); n += 1
    a = Asistan(paket=PAKET or None, mikrofon="ws", port=PORT, cikti=cikti, hafiza=False); t0 = time.monotonic(); a.baslat(); t_hazir = time.monotonic() - t0
    try:
        yol = anahtar_yolu()
        if os.name == "nt": assert os.path.getsize(yol) > 20                      # Windows: chmod etkisiz; profil ACL'si korur (T6)
        else: assert oct(os.stat(yol).st_mode & 0o777) == "0o600", oct(os.stat(yol).st_mode)
        n += 1
        n, tr = asyncio.run(senaryo(open(yol, encoding="utf-8").read().strip(), n))
    finally:
        rc = a.durdur()
    assert rc == 0, rc; n += 1
    print(f"test_ws: {n}/{n} geçti · hazır {t_hazir:.1f} s · cevap: {tr[:60]}")


if __name__ == "__main__":
    main()
