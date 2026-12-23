"""Realtime (ws) araç desteği uçtan uca (S9, 23 Ara 2026): istemci aracı (isik_ac) açılışta tanımlı → session.created tools'ta;
session.update'te bilinmeyen araç → error unsupported_tool; "ışığı aç" → response.function_call_arguments.done (isik_ac, oda) →
conversation.item.create function_call_output → asistan sonucu sesli söyler; yerleşik araç (saat_tarih) sunucuda yürür, istemciye
function_call gelmez. GPU, kurulum, eklenti ve websockets ister. Ses çalmaz.   .venv/bin/python tests/test_ws_arac.py [çıktı dizini]"""
import asyncio, base64, json, os, sys, time
from collections import Counter
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ulag.asistan import Asistan
from ulag.araclar_varsayilan import VARSAYILAN
from ulag.ws_istemci import anahtar_yolu
from ulag import ayar as _ayar

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAKET = os.environ.get("ULAG_PAKET") or _ayar.yol("paket") or _ayar.gelistirme("PAKET", "")
PORT = int(os.environ.get("ULAG_WS_TEST_PORT", "8792")); URI = f"ws://127.0.0.1:{PORT}/v1/realtime"
SESSIZ = base64.b64encode(bytes(960 * 2)).decode()
ISIK = {"type": "function", "name": "isik_ac", "description": "Evdeki bir odanın ışığını açar.",
        "parameters": {"type": "object", "properties": {"oda": {"type": "string", "description": "oda adı (ör. salon, mutfak)"}}, "required": ["oda"]}}


async def senaryo(anahtar):
    from websockets.asyncio.client import connect
    gelen = []; n = 0
    async with connect(URI, additional_headers={"Authorization": f"Bearer {anahtar}"}) as w:
        async def al():
            async for m in w: gelen.append(json.loads(m))
        at = asyncio.create_task(al())

        async def bekle(kosul, s=60):
            t0 = time.monotonic()
            while time.monotonic() - t0 < s and not kosul():
                await w.send(json.dumps({"type": "input_audio_buffer.append", "audio": SESSIZ})); await asyncio.sleep(0.04)
            return kosul()

        async def soyle(t):
            await w.send(json.dumps({"type": "conversation.item.create", "item": {"type": "message", "role": "user",
                                                                                   "content": [{"type": "input_text", "text": t}]}}))
        await bekle(lambda: any(e["type"] == "session.created" for e in gelen), 10)
        await w.send(json.dumps({"type": "session.update", "session": {"type": "realtime", "tools": [ISIK]}}))
        await w.send(json.dumps({"type": "session.update", "session": {"type": "realtime", "tools": [dict(ISIK, name="kapi_ac")]}}))
        await bekle(lambda: any(e["type"] == "error" for e in gelen), 5)
        # 1) istemci aracı
        await soyle("Salonun ışığını açar mısın?")
        assert await bekle(lambda: any(e["type"] == "response.function_call_arguments.done" for e in gelen)), Counter(e["type"] for e in gelen)
        fc = next(e for e in gelen if e["type"] == "response.function_call_arguments.done")
        k0 = len(gelen)
        await w.send(json.dumps({"type": "conversation.item.create", "item": {"type": "function_call_output", "call_id": fc["call_id"],
                                                                               "output": json.dumps({"durum": "açıldı", "oda": "salon"})}}))
        await w.send(json.dumps({"type": "response.create"}))
        assert await bekle(lambda: any(e["type"] == "response.done" and e["response"]["output"] and
                                       e["response"]["output"][0].get("type") == "message" for e in gelen[k0:]))
        cevap1 = next(e for e in gelen[k0:] if e["type"] == "response.done")["response"]["output"][0]["content"][0]["transcript"]
        # 2) yerleşik araç (sunucuda yürür)
        k1 = len(gelen)
        await soyle("Saat kaç?")
        await bekle(lambda: any(e["type"] == "response.done" and "on" in json.dumps(e, ensure_ascii=False) and
                                e["response"]["output"] and e["response"]["output"][0].get("type") == "message" and
                                e["response"]["output"][0]["content"][0]["transcript"].strip() for e in gelen[k1:]))
        await bekle(lambda: False, 1.5); at.cancel()
    say = Counter(e["type"] for e in gelen)
    cr = next(e for e in gelen if e["type"] == "session.created")["session"]
    assert {t["name"] for t in cr["tools"]} >= {"isik_ac", "saat_tarih", "hava_durumu"}, cr["tools"]; n += 1
    hatalar = [e["error"]["code"] for e in gelen if e["type"] == "error"]
    assert hatalar == ["unsupported_tool"] and say["session.updated"] == 1, (hatalar, say); n += 1
    assert fc["name"] == "isik_ac" and "salon" in json.loads(fc["arguments"]).get("oda", "").lower(), fc; n += 1
    assert "açı" in cevap1.lower() and "<tool" not in cevap1, cevap1; n += 1
    tr2 = [e["response"]["output"][0]["content"][0]["transcript"] for e in gelen[k1:] if e["type"] == "response.done"
           and e["response"]["output"] and e["response"]["output"][0].get("type") == "message"]
    assert not any(e["type"] == "response.function_call_arguments.done" for e in gelen[k1:]) and any(t.strip() for t in tr2), tr2; n += 1
    return n, fc, cevap1, tr2


def main():
    cikti = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "runs", "arac", time.strftime("ws_arac_%m%d_%H%M%S"))
    a = Asistan(paket=PAKET or None, mikrofon="ws", port=PORT, cikti=cikti, hafiza=False, araclar=list(VARSAYILAN) + [ISIK])
    a.baslat()
    try: n, fc, c1, tr2 = asyncio.run(senaryo(open(anahtar_yolu(), encoding="utf-8").read().strip()))
    finally: rc = a.durdur()
    Y = [json.loads(l) for l in open(a.cikti + ".araclar.jsonl", encoding="utf-8")] if os.path.exists(a.cikti + ".araclar.jsonl") else []
    assert [y["ad"] for y in Y] == ["saat_tarih"], Y; n += 1                    # istemci aracı sunucuda yürütülmedi
    assert rc == 0, rc; n += 1
    print(json.dumps({"cagri": [fc["name"], fc["arguments"]], "cevap_isik": c1, "cevap_saat": tr2}, ensure_ascii=False))
    print(f"test_ws_arac: {n}/{n} geçti")


if __name__ == "__main__":
    main()
