"""S11b sesli dış arayüz (P1; 30 Kas 2026, s11/S11_plan.md): OpenAI Realtime API uyumlu WebSocket sunucusu.

  .venv/bin/python -m ulag.ws_istemci --sock S --out DIR [--profile s6] [--host 127.0.0.1] [--port 8790] [--kontrol YOL] [--max_s 0]

Canlı istemcinin (ulag.client) yerine geçen "sanal istemci": mikrofon ve hoparlör yerine WebSocket. Sunucu, sıra yöneticisi, kulak ve
TTS değişmez; istemci tarafının VAD'ı, Player'ı (başlama koruması, erken duraklatma, kısma, araya girme) aynısıdır. Yankıyı karşı taraf
giderir (tarayıcının yankı gidericisi). Ses gerçek zamanlı akar: gelen ses 10 ms'lik bloklara, çalınan ses her 40 ms'de bir gönderilir;
karşı tarafın tamponu küçük kaldığı için "çalınan konum" gönderilen konumdur (kesme, duyulan kısım ve kısma burada uygulanır).

Güvenlik (30 Kas kullanıcı kararı: "işleri karmaşıklaştırmayacak en güvenli yöntem"):
  - yalnız 127.0.0.1 (başka cihaz bağlanamaz);
  - erişim anahtarı: ilk açılışta üretilir, ayar dizininde 'sunucu_anahtari' (0600). İstemci 'Authorization: Bearer <anahtar>' ya da
    tarayıcıda alt protokol 'openai-insecure-api-key.<anahtar>' ile verir (OpenAI istemcilerinin api_key alanı);
  - Origin başlığı varsa yalnız localhost / 127.0.0.1 / null kabul edilir (bir web sitesi yerel sunucuya bağlanamaz);
  - aynı anda tek bağlantı.

Protokol (OpenAI Realtime, GA adları; desteklenen alt küme):
  istemciden: session.update (yalnız pcm16 24 kHz; talimat ve ses ayarları yok sayılır, turn_detection hep bizim sıra yöneticimiz),
    input_audio_buffer.append / clear, conversation.item.create (kullanıcı input_text → yazılı söz, kesmeden), response.create (yok
    sayılır: cevap sıra yöneticisinden kendiliğinden gelir), conversation.item.truncate (onaylanır; duyulan kısım zaten gönderilen
    konumdan). Desteklenmeyen: input_audio_buffer.commit (söz sonu sunucuda), response.cancel (bu sürümde yok) → error.
  sunucudan: session.created / updated, input_audio_buffer.speech_started / speech_stopped (asistan konuşurken bildirilmez: "hı hı"
    gibi geri bildirimler cevabı kesmesin; asistan sustuysa bildirilir), conversation.item.added (kullanıcı yazısı),
    conversation.item.input_audio_transcription.completed (kullanıcının tanınan sözü; sohbet geçmişinden), response.created,
    response.output_item.added, response.output_audio.delta, response.output_audio_transcript.delta, response.output_audio.done,
    response.output_audio_transcript.done, response.output_item.done, response.done (completed | cancelled), error.
P1 modülü: torch içe aktarmaz.
"""
import argparse, asyncio, base64, json, os, secrets, sys, threading, time
from collections import Counter, deque
import numpy as np
from . import events as E, sistem as SI
from .bus import BusClient
from .ses import SR, Player, ClientDSP
from .oturum import vad_cfg, code_hashes, PROFILE_CLIENT

BLOCK = 160                                        # 10 ms, 16 kHz
WS_SR = 24000                                      # Realtime pcm16 örnekleme hızı
GONDER_BLOK = 4                                    # çıkış sesi 40 ms'lik parçalarla gönderilir
IZINLI_ORIGIN = ("http://localhost", "https://localhost", "http://127.0.0.1", "https://127.0.0.1", "null")


def anahtar_yolu():
    from . import ayar
    return os.path.join(ayar.ayar_dizini(), "sunucu_anahtari")


def anahtar_al(yol=None):
    """Erişim anahtarı: yoksa üretilir (yalnız sahibi okur, 0600)."""
    yol = yol or anahtar_yolu()
    if not os.path.exists(yol):
        os.makedirs(os.path.dirname(yol), exist_ok=True)
        fd = os.open(yol, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f: f.write(secrets.token_urlsafe(32) + "\n")
    return open(yol, encoding="utf-8").read().strip()


def origin_izinli(o):
    if o is None: return True
    o = o.strip().lower()
    return o == "null" or any(o == p or o.startswith(p + ":") for p in IZINLI_ORIGIN if p != "null")


class Kimlik:
    def __init__(self): self.n = Counter()
    def __call__(self, on): self.n[on] += 1; return f"{on}_{self.n[on]:04d}"


async def run_ws(sock, out, profile="s6", host="127.0.0.1", port=8790, kontrol=None, max_s=0.0, sess=None, anahtar=None, araclar_yol=None):
    import soxr
    from websockets.asyncio.server import serve
    from websockets.datastructures import Headers
    from websockets.http11 import Response
    from .vad_ort import StreamVAD
    loop = asyncio.get_running_loop()
    sess = sess or time.strftime("ws-%Y%m%d-%H%M%S"); E.set_session(sess)
    d = os.path.join(out, sess); os.makedirs(d, exist_ok=True)
    anahtar = anahtar or anahtar_al()
    opts = dict(PROFILE_CLIENT.get(profile, PROFILE_CLIENT["s6"]))
    guard, early, barge = opts.get("guard", True), opts.get("early", False), opts.get("barge", False)
    play_wait_ms = opts.get("play_wait_ms", 3000)
    vad = StreamVAD(pad_ms=30); cfg = vad_cfg(vad, False, "yok")
    cfg.update(profile=profile, play_wait_ms=float(play_wait_ms), guard=bool(guard), mic="ws", aec="istemci", kip="ws")
    if early: cfg.update(early=True)
    if barge: cfg.update(barge=True)
    bitti = threading.Event(); srv_gone = []; cnt = Counter(); wlog = open(os.path.join(d, "ws.jsonl"), "w", encoding="utf-8")
    kid = Kimlik(); st = {"ws": None, "q": None, "kelime": {}, "resp": None, "in_n": 0, "out_n": 0, "gec": 0, "blok": 0, "baglanti": 0, "red": Counter()}
    giris = deque(); giris_kilit = threading.Lock(); giris_bekleyen = [0]
    yazilar = []; kilit = threading.RLock()                        # cevap durumu (st["resp"]) ve çıkış örnekleyicisi

    def kayit(yon, ev):
        t = ev.get("type"); cnt[f"{yon}:{t}"] += 1
        if t not in ("input_audio_buffer.append", "response.output_audio.delta"):
            wlog.write(json.dumps({"t_ns": SI.simdi_ns(), "yon": yon, **{k: v for k, v in ev.items() if k != "audio" and k != "delta"}},
                                  ensure_ascii=False) + "\n")

    def ws_gonder(ev):
        """Herhangi bir iş parçacığından: olayı bağlı istemciye (yoksa atılır)."""
        ev.setdefault("event_id", kid("event")); kayit("gid", ev)
        q = st.get("q")
        if st["ws"] is None or q is None: return
        m = json.dumps(ev, ensure_ascii=False)
        try: loop.call_soon_threadsafe(q.put_nowait, m)          # tek yazıcı: sıra korunur
        except RuntimeError: pass

    # ---------------------------------------------------------------- cevap yaşam döngüsü (sunucunun play / cancel / çalma bitişi)
    def cevap_basla(k):
        with kilit: _cevap_basla(k)

    def _cevap_basla(k):
        if st["resp"] is not None: _cevap_bitir("cancelled")
        r = {"sys": k, "id": kid("resp"), "item": kid("item"), "metin": [], "out": [], "basladi": False, "bek": []}
        st["resp"] = r; onceki = st["kelime"].pop(k, [])
        for t in onceki: _metin_ekle(r, t)                  # play'den önce gelen (tutulan) parçaların kelimeleri
        st["kelime"].clear()

    def _duyur_basla(r):
        """response.created / output_item.added ilk kelime ya da ilk duyulur sesle gider (S9, 23 Ara): hızlı araç çağrısının boş parçası
        (dolgusuz) istemciye içi boş bir cevap olarak görünmesin. O ana dek biriken sessizlik ardından gönderilir."""
        if r["basladi"]: return
        r["basladi"] = True
        ws_gonder({"type": "response.created", "response": {"id": r["id"], "object": "realtime.response", "status": "in_progress", "output": []}})
        ws_gonder({"type": "response.output_item.added", "response_id": r["id"], "output_index": 0,
                   "item": {"id": r["item"], "object": "realtime.item", "type": "message", "role": "assistant", "status": "in_progress", "content": []}})
        for x in r.pop("bek", []): ses_gonder(r, x)

    def _metin_ekle(r, t):
        _duyur_basla(r)
        r["metin"].append(t)
        ws_gonder({"type": "response.output_audio_transcript.delta", "response_id": r["id"], "item_id": r["item"],
                   "output_index": 0, "content_index": 0, "delta": t + " "})

    def cevap_bitir(durum):
        with kilit: _cevap_bitir(durum)

    def _cevap_bitir(durum):
        r = st["resp"]
        if r is None: return
        st["resp"] = None
        if r["out"]: ses_gonder(r, np.concatenate(r["out"]), son=True); r["out"] = []
        if not r["basladi"]: return                         # ses de kelime de gelmedi (boş parça): istemciye cevap yok
        tr = " ".join(r["metin"]).strip()
        ws_gonder({"type": "response.output_audio.done", "response_id": r["id"], "item_id": r["item"], "output_index": 0, "content_index": 0})
        ws_gonder({"type": "response.output_audio_transcript.done", "response_id": r["id"], "item_id": r["item"], "output_index": 0,
                   "content_index": 0, "transcript": tr})
        item = {"id": r["item"], "object": "realtime.item", "type": "message", "role": "assistant", "status": "completed" if durum == "completed" else "incomplete",
                "content": [{"type": "output_audio", "transcript": tr}]}
        ws_gonder({"type": "response.output_item.done", "response_id": r["id"], "output_index": 0, "item": item})
        ws_gonder({"type": "response.done", "response": {"id": r["id"], "object": "realtime.response", "status": durum, "output": [item]}})
        if durum == "cancelled" and vad.speaking:      # asistan sustu ve kullanıcı konuşuyor: şimdi bildir
            ws_gonder({"type": "input_audio_buffer.speech_started", "audio_start_ms": int(dsp.a / 16), "item_id": kid("item")})

    out_rs = soxr.ResampleStream(SR, WS_SR, 1, dtype="int16")

    def ses_gonder(r, x16, son=False):
        if not r["basladi"]:
            if not np.any(x16): r["bek"].append(x16); return
            _duyur_basla(r)
        y = out_rs.resample_chunk(x16.astype(np.int16), last=False)
        if len(y):
            st["out_n"] += len(y)
            ws_gonder({"type": "response.output_audio.delta", "response_id": r["id"], "item_id": r["item"], "output_index": 0,
                       "content_index": 0, "delta": base64.b64encode(y.astype("<i2").tobytes()).decode()})

    # ---------------------------------------------------------------- sunucu (bus) olayları
    def on_srv(ev):
        typ = ev["type"]; b = ev["body"]; cnt[f"srv:{typ}"] += 1
        if typ == "audio_out":
            player.hold(b["sys"], b["chunk"], b["pcm"], last=b.get("last"))
            t = " ".join(w for w, _, _ in (b.get("words") or []))
            with kilit:
                r = st["resp"]
                if t and r is not None and r["sys"] == b["sys"]: _metin_ekle(r, t)
                elif t: st["kelime"].setdefault(b["sys"], []).append(t)
        elif typ == "play":
            pol_ = b.get("policy") or {}
            player.play(b["sys"], b["o_target"], E_ms=pol_.get("E_ms", 0), T_stop_ms=pol_.get("T_stop_ms", 0) if barge else 0,
                        duck_db=pol_.get("duck_db", -12.0))
            cevap_basla(b["sys"])
        elif typ == "cancel":                           # önce cevap kapanır: Player.cancel'ın yaydığı idle 'completed' sayılmasın
            with kilit:
                r = st["resp"]
                if r is not None and r["sys"] == b["sys"] and not b.get("keep"): _cevap_bitir("cancelled")
            player.cancel(b["sys"], keep=bool(b.get("keep")))
        elif typ == "resume": player.resume(b["sys"], b["o_from"])
        elif typ == "unduck": player.unduck(b["sys"])

    def on_close(reason):
        if reason != "local": srv_gone.append(reason); bitti.set()

    def bus_gonder(ev):
        """İstemci olayları sunucuya; VAD ve çalma bitişi WebSocket'e de yansır."""
        t = ev["type"]
        if t == "vad":
            r = st["resp"]
            if r is None:                               # asistan konuşmuyorken
                nm = "input_audio_buffer.speech_started" if ev["body"]["ev"] == "start" else "input_audio_buffer.speech_stopped"
                ws_gonder({"type": nm, ("audio_start_ms" if ev["body"]["ev"] == "start" else "audio_end_ms"): int(ev["body"]["a_est"] / 16),
                           "item_id": kid("item")})
        elif t == "playback_pos" and ev["body"].get("state") == "idle":
            r = st["resp"]
            if r is not None and ev["body"].get("sys") == r["sys"]: cevap_bitir("completed")
        elif t == "local" and ev["body"].get("kind") == "refuse":
            r = st["resp"]
            if r is not None and ev["body"].get("sys") == r["sys"]: cevap_bitir("cancelled")
        return cli.send(ev)

    cli = await BusClient(sock, "client", on_srv, on_close=on_close).connect(wait_s=20)
    dsp = ClientDSP(bus_gonder, vad)
    player = Player(emit=bus_gonder, guard=(lambda: vad.speaking) if guard else None, a_of=lambda: dsp.a, play_wait=int(round(play_wait_ms * 16)),
                    early=(lambda: vad.speaking) if early else None,
                    barge=(lambda: (vad.speaking, next((v["a_est"] for v in reversed(dsp.vad_log) if v["ev"] == "start"), None))) if barge else None)
    for _ in range(5): vad.m.step(np.zeros(512, np.float32))
    vad.reset()
    t0 = SI.simdi_ns() + 20_000_000
    cli.send(E.make("hello", {"ver": 1, "sr_dev": WS_SR, "sr_in": SR, "sr_out": SR, "block_ms": 10, "D_ms": 0.0, "t_sample": t0, "cfg": cfg}))

    def metin(t, kes=False, arac=False):
        a = int(dsp.a); body = {"text": t, **({"kes": True} if kes else {}), **({"arac": True} if arac else {})}
        cli.send(E.make("user_text", body, src="client", a=a)); yazilar.append({"a": a, "t_ns": SI.simdi_ns(), **body})
        return "yaz"

    def saat():
        """Gerçek zamanlı 10 ms bloklar: WebSocket'ten gelen ses (yoksa sıfır) → VAD + sunucu; Player → WebSocket."""
        z = np.zeros(BLOCK, np.int16); j = 0; t_bas = SI.simdi_ns(); son = t_bas + int(max_s * 1e9) if max_s else None
        while not bitti.is_set():
            hedef = t_bas + (j + 1) * 10_000_000; now = SI.simdi_ns()
            if hedef > now: time.sleep((hedef - now) / 1e9)
            elif now - hedef > 50_000_000: st["gec"] += 1
            with giris_kilit:
                if giris_bekleyen[0] >= BLOCK:
                    parca = []; n = 0
                    while n < BLOCK:
                        x = giris[0]; al = min(BLOCK - n, len(x)); parca.append(x[:al]); n += al
                        if al == len(x): giris.popleft()
                        else: giris[0] = x[al:]
                    giris_bekleyen[0] -= BLOCK; blk = np.concatenate(parca)
                else: blk = z
            a = j * BLOCK; dsp.block(j, a, blk); o = player.render(a, BLOCK); j += 1; st["blok"] = j
            with kilit:
                r = st["resp"]
                if r is not None:
                    r["out"].append(o)
                    if len(r["out"]) >= GONDER_BLOK: ses_gonder(r, np.concatenate(r["out"])); r["out"] = []
            if son is not None and SI.simdi_ns() >= son: bitti.set()

    in_rs = {"rs": soxr.ResampleStream(WS_SR, SR, 1, dtype="int16")}

    def giris_ekle(b64):
        x = np.frombuffer(base64.b64decode(b64), dtype="<i2")
        y = in_rs["rs"].resample_chunk(x.astype(np.int16), last=False)
        if len(y):
            with giris_kilit:
                giris.append(y.astype(np.int16)); giris_bekleyen[0] += len(y); st["in_n"] += len(y)
                while giris_bekleyen[0] > SR * 2:          # 2 s'den fazla birikirse en eskisi atılır (karşı taraf gerçek zamandan hızlı yolluyor)
                    x0 = giris.popleft(); giris_bekleyen[0] -= len(x0); st["red"]["giris_tasma"] += 1

    def giris_temizle():
        with giris_kilit: giris.clear(); giris_bekleyen[0] = 0

    # S9 (23 Ara): araçlar. Açılışta tanımlıdır (istem oturum başında kurulur); session.update'teki tools yalnız bunların alt kümesi olabilir.
    # Yerleşik araçları (saat, zamanlayıcı…) Asistan yürütür; "istemci" araçlarını uygulama yürütür: response.function_call_arguments.done
    # → conversation.item.create {type: function_call_output, call_id, output} (+ response.create, yok sayılır).
    from .arac import yukle as _yukle
    ARAC = _yukle(araclar_yol) if araclar_yol and os.path.exists(araclar_yol) else []
    IST = {t["function"]["name"] for t in ARAC if (t.get("ulag") or {}).get("istemci")}
    rt_araclar = [{"type": "function", "name": t["function"]["name"], "description": t["function"].get("description", ""),
                   "parameters": t["function"].get("parameters", {})} for t in ARAC]
    bekleyen = {}                                                  # call_id → {"grup": n, "ad"}; grup = commit edilen asistan mesajı
    ciktilar = {}                                                  # grup → {call_id: output}
    oturum = {"id": kid("sess"), "object": "realtime.session", "type": "realtime", "model": "ulag",
              "output_modalities": ["audio"], "instructions": "",
              "audio": {"input": {"format": {"type": "audio/pcm", "rate": WS_SR}, "turn_detection": {"type": "server_vad"}},
                        "output": {"format": {"type": "audio/pcm", "rate": WS_SR}, "voice": "tr_TR-dfki-medium"}},
              "tools": rt_araclar, "tool_choice": "auto"}

    def hata(kod, mesaj, olay=None):
        ws_gonder({"type": "error", "error": {"type": "invalid_request_error", "code": kod, "message": mesaj, **({"event_id": olay} if olay else {})}})

    def istemci_olayi(ev):
        t = ev.get("type", ""); kayit("gel", ev); eid = ev.get("event_id")
        if t == "input_audio_buffer.append": giris_ekle(ev.get("audio", ""))
        elif t == "input_audio_buffer.clear": giris_temizle(); ws_gonder({"type": "input_audio_buffer.cleared"})
        elif t == "session.update" and (ev.get("session") or {}).get("tools") is not None and \
                {x.get("name") for x in ev["session"]["tools"]} - {x["name"] for x in rt_araclar}:
            yeni = sorted({x.get("name") for x in ev["session"]["tools"]} - {x["name"] for x in rt_araclar})
            hata("unsupported_tool", f"araçlar sunucu açılışında tanımlanmalı (ulag sunucu --istemci_araclari): {', '.join(map(str, yeni))}", eid)
        elif t == "session.update":
            s = ev.get("session") or {}; fm = (((s.get("audio") or {}).get("input") or {}).get("format") or {})
            if fm and (fm.get("type") not in (None, "audio/pcm") or fm.get("rate") not in (None, WS_SR)):
                return hata("unsupported_format", "yalnız audio/pcm 24000 Hz desteklenir", eid)
            if s.get("input_audio_format") not in (None, "pcm16"): return hata("unsupported_format", "yalnız pcm16 desteklenir", eid)
            ws_gonder({"type": "session.updated", "session": oturum})
        elif t == "conversation.item.create":
            it = ev.get("item") or {}
            if it.get("type") == "function_call_output":
                cid = it.get("call_id")
                if cid not in bekleyen: hata("unknown_call_id", f"bekleyen araç çağrısı yok: {cid}", eid); return
                iid = it.get("id") or kid("item"); g = bekleyen.pop(cid)["grup"]; ciktilar.setdefault(g, {})[cid] = str(it.get("output", ""))
                ws_gonder({"type": "conversation.item.added", "previous_item_id": None,
                           "item": {"id": iid, "object": "realtime.item", "type": "function_call_output", "call_id": cid,
                                    "output": str(it.get("output", ""))}})
                if not any(v["grup"] == g for v in bekleyen.values()):           # mesajın bütün çağrıları cevaplandı → beyne tek söz
                    o = ciktilar.pop(g)
                    metin("\n".join("<tool_response>\n" + o[c] + "\n</tool_response>" for c in o), arac=True)
                return
            if it.get("type") == "message" and it.get("role") == "user":
                txt = " ".join(c.get("text", "") for c in it.get("content") or [] if c.get("type") in ("input_text", "text")).strip()
                if not txt: return hata("empty_text", "kullanıcı iletisinde input_text yok", eid)
                iid = it.get("id") or kid("item"); metin(txt)
                ws_gonder({"type": "conversation.item.added", "previous_item_id": None,
                           "item": {"id": iid, "object": "realtime.item", "type": "message", "role": "user", "status": "completed",
                                    "content": [{"type": "input_text", "text": txt}]}})
            else: hata("unsupported_item", "yalnız kullanıcının yazılı iletisi (message/user/input_text) desteklenir", eid)
        elif t == "response.create": pass                  # cevap sıra yöneticisinden kendiliğinden gelir
        elif t == "conversation.item.truncate":
            ws_gonder({"type": "conversation.item.truncated", "item_id": ev.get("item_id"), "content_index": ev.get("content_index", 0),
                       "audio_end_ms": ev.get("audio_end_ms", 0)})
        elif t == "input_audio_buffer.commit": hata("server_turn_detection", "söz sonu sunucuda bulunur; commit gerekmez", eid)
        elif t == "response.cancel": hata("unsupported", "response.cancel bu sürümde yok (sesle araya girin ya da kesen yazı gönderin)", eid)
        else: hata("unknown_event", f"desteklenmeyen olay: {t}", eid)

    # ---------------------------------------------------------------- WebSocket sunucusu
    def kimlik_denetle(conn, req):
        h = req.headers
        if not origin_izinli(h.get("Origin")): st["red"]["origin"] += 1; return conn.respond(403, "origin izinli değil\n")
        tok = None; au = h.get("Authorization") or ""
        if au.lower().startswith("bearer "): tok = au[7:].strip()
        for p in (h.get("Sec-WebSocket-Protocol") or "").split(","):
            p = p.strip()
            if p.startswith("openai-insecure-api-key."): tok = p[len("openai-insecure-api-key."):]
        if not tok or not secrets.compare_digest(tok, anahtar): st["red"]["anahtar"] += 1; return conn.respond(401, "erişim anahtarı yok ya da yanlış\n")
        if st["ws"] is not None: st["red"]["mesgul"] += 1; return conn.respond(409, "başka bir bağlantı açık (tek bağlantı)\n")
        return None

    def alt_protokol(conn, istenen):
        return "realtime" if "realtime" in istenen else None

    async def baglanti(ws):
        if st["ws"] is not None: await ws.close(1013, "meşgul"); return
        q = asyncio.Queue(); st["q"] = q; st["ws"] = ws; st["baglanti"] += 1; giris_temizle()
        in_rs["rs"] = soxr.ResampleStream(WS_SR, SR, 1, dtype="int16")

        async def yazici():
            while True:
                m = await q.get()
                if m is None: return
                try: await ws.send(m)
                except Exception: return
        wt = asyncio.ensure_future(yazici())
        ws_gonder({"type": "session.created", "session": oturum})
        try:
            async for m in ws:
                if isinstance(m, bytes): hata("binary", "ikili ileti desteklenmez (JSON metni)"); continue
                try: ev = json.loads(m)
                except ValueError: hata("bad_json", "JSON çözülemedi"); continue
                istemci_olayi(ev)
        except Exception: pass
        finally:
            st["ws"] = None; st["q"] = None; giris_temizle(); q.put_nowait(None)
            try: await asyncio.wait_for(wt, 2)
            except Exception: wt.cancel()

    async def dokum_izle():
        """Kullanıcının tanınan sözleri → conversation.item.input_audio_transcription.completed. Kaynak sohbet geçmişi (mesajlar.json;
        beyin her commit'te yazar): kullanıcı satırı kapanınca (acik değil) bildirilir; yazılı sözler (kendi gönderdiklerimiz) atlanır."""
        from .mesajlar import oku
        yol = os.path.join(out, "mesajlar.json"); n_bildirilen = 0; yazili = Counter()
        while not bitti.is_set():
            await asyncio.sleep(0.2)
            ms = [m for m in oku(yol) if m.get("role") == "user" and not m.get("acik")]
            for m in ms[n_bildirilen:]:
                txt = (m.get("content") or "").strip(); n_bildirilen += 1
                ys = [y["text"] for y in yazilar]
                if txt and (yazili[txt] < ys.count(txt)): yazili[txt] += 1; continue          # yazılı söz: döküm değil
                if txt and st["ws"] is not None:
                    ws_gonder({"type": "conversation.item.input_audio_transcription.completed", "item_id": kid("item"),
                               "content_index": 0, "transcript": txt})

    async def cagri_izle():
        """Commit edilen (cevap kesilmeden biten) asistan mesajındaki istemci araç çağrıları → Realtime function_call olayları."""
        from .mesajlar import oku
        yol = os.path.join(out, "mesajlar_tum.json"); i0 = 0; grup = 0
        while not bitti.is_set():
            await asyncio.sleep(0.05)
            tum = oku(yol)
            if len(tum) < i0: i0 = len(tum)
            for m in tum[i0:]:
                cs = [c for c in (m.get("tool_calls") or []) if m.get("role") == "assistant" and c["function"]["name"] in IST]
                if not cs: continue
                grup += 1; rid = kid("resp"); items = []
                ws_gonder({"type": "response.created", "response": {"id": rid, "object": "realtime.response", "status": "in_progress", "output": []}})
                for j, c in enumerate(cs):
                    iid = kid("item"); f = c["function"]; bekleyen[c["id"]] = {"grup": grup, "ad": f["name"]}
                    item = {"id": iid, "object": "realtime.item", "type": "function_call", "status": "completed", "name": f["name"],
                            "call_id": c["id"], "arguments": f["arguments"]}
                    ws_gonder({"type": "response.output_item.added", "response_id": rid, "output_index": j, "item": dict(item, status="in_progress", arguments="")})
                    ws_gonder({"type": "response.function_call_arguments.delta", "response_id": rid, "item_id": iid, "output_index": j,
                               "call_id": c["id"], "delta": f["arguments"]})
                    ws_gonder({"type": "response.function_call_arguments.done", "response_id": rid, "item_id": iid, "output_index": j,
                               "call_id": c["id"], "name": f["name"], "arguments": f["arguments"]})
                    ws_gonder({"type": "response.output_item.done", "response_id": rid, "output_index": j, "item": item}); items.append(item)
                ws_gonder({"type": "response.done", "response": {"id": rid, "object": "realtime.response", "status": "completed", "output": items}})
            i0 = len(tum)

    th = threading.Thread(target=saat, name="saat", daemon=True); th.start()
    dt = asyncio.ensure_future(dokum_izle()); ct = asyncio.ensure_future(cagri_izle())
    if kontrol:
        from .client import Kapi, kontrol_sunucu
        threading.Thread(target=kontrol_sunucu, args=(kontrol, Kapi("kapali"), bitti, lambda m: None, metin), daemon=True).start()
    async with serve(baglanti, host, port, process_request=kimlik_denetle, select_subprotocol=alt_protokol, max_size=2 ** 22,
                     ping_interval=20, ping_timeout=20) as srv:
        adres = f"ws://{host}:{port}/v1/realtime"
        open(os.path.join(out, "ws.adres"), "w", encoding="utf-8").write(adres + "\n")
        print(f"hazır · {adres} · erişim anahtarı: {anahtar_yolu()}", flush=True)
        while not bitti.is_set(): await asyncio.sleep(0.05)              # Y1: yürütücüde bekleyen iş parçacığı kesilince çıkışı kilitliyordu
        srv.close()
    dt.cancel(); ct.cancel()
    await loop.run_in_executor(None, th.join, 2)
    if not cli.closed: await cli.flush()
    await cli.close(); wlog.close()
    C = {"sess": E.SESSION, "err": None, "srv_gone": srv_gone, "t_sample": t0, "cfg": cfg, "code": code_hashes(), "kip": "ws",
         "adres": f"ws://{host}:{port}/v1/realtime", "n_out": st["blok"] * BLOCK, "sure_s": round(st["blok"] * BLOCK / SR, 2), "gec_blok": st["gec"],
         "giris_ornek_16k": st["in_n"], "cikis_ornek_24k": st["out_n"], "baglanti": st["baglanti"], "red": dict(st["red"]), "yazilar": yazilar,
         "olay_sayilari": dict(cnt), "player": player.stats, "vad": dsp.vad_log, "bus": cli.info(),
         "placements": [{k: v for k, v in it.items() if k not in ("pcm", "chunks")} for it in player.log]}
    json.dump(C, open(os.path.join(d, "client.json"), "w", encoding="utf-8"), ensure_ascii=False, default=lambda v: v.item() if hasattr(v, "item") else str(v))
    json.dump({"profile": profile, "n": 1, "sessions": [{"k": 0, "id": sess, "sess": sess, "err": None, "srv_gone": srv_gone,
                                                          "n_out": C["n_out"], "player": player.stats}]},
              open(os.path.join(out, "p1.json"), "w", encoding="utf-8"), ensure_ascii=False, default=str)
    return C


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--sock", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--profile", default="s6", choices=list(E.PROFILES)); ap.add_argument("--sess", default=None)
    ap.add_argument("--host", default="127.0.0.1", choices=["127.0.0.1", "localhost"], help="yalnız bu makine (S11b kararı)")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--kontrol", default=None, help="denetim soketi yolu (yaz {json} | dur)")
    ap.add_argument("--max_s", type=float, default=0.0)
    ap.add_argument("--araclar", default=None, help="S9: araç tanımları (Realtime tools ve istemci araçlarının function_call olayları)")
    a = ap.parse_args(argv)
    C = asyncio.run(run_ws(a.sock, a.out, profile=a.profile, host=a.host, port=a.port, kontrol=a.kontrol, max_s=a.max_s, sess=a.sess, araclar_yol=a.araclar))
    return 0 if not C["srv_gone"] else 1


if __name__ == "__main__":
    sys.exit(main())
