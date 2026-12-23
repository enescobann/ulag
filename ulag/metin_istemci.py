"""S11a tam metin kipi istemcisi (P1; 30 Kas 2026, s11/S11_plan.md): ses aygıtı açmadan sohbet.

  .venv/bin/python -m ulag.metin_istemci --sock S --out DIR [--profile s6] [--kontrol YOL] [--max_s 0]

Canlı istemcinin (ulag.client) sessiz karşılığı. Sunucu ve sıra yöneticisi değişmez; sunucu bu kipte kulaksız (--ear yok) ve sessiz,
anlık sahte seslendiriciyle (--tts sessiz) açılır (ulag.run --mic metin bunu ayarlar). Bu istemci:
  - gerçek zamanlı 10 ms'lik SIFIR mikrofon blokları üretir (ses saati a ilerler; VAD hiç konuşma görmez),
  - gelen cevap parçalarını aynı Player'la "çalar" (playback_pos olayları canlıdakiyle aynı; parçalar çok kısa olduğu için cevap dil
    modelinin üretim hızında akar), kelimelerini uçbirime / günlüğe yazar,
  - yazılı sözleri user_text olarak yollar: uçbirimden satır satır (Enter gönderir) ya da denetim soketinden (yaz {json}).
Uçbirimde: boş satır yok sayılır; '/kes <metin>' çalan cevabı keserek gönderir; '/q' ya da Ctrl-D çıkar.
P1 modülü: torch içe aktarmaz.
"""
import argparse, asyncio, json, os, sys, threading, time
from collections import Counter
import numpy as np
from . import events as E, sistem as SI
from .bus import BusClient
from .ses import SR, Player, ClientDSP
from .oturum import vad_cfg, code_hashes
from .client import Kapi, kontrol_sunucu

BLOCK = 160                                        # 10 ms


async def run_metin(sock, out, profile="s6", kontrol=None, max_s=0.0, sess=None, uc=None):
    from .vad_ort import StreamVAD
    loop = asyncio.get_running_loop()
    sess = sess or time.strftime("metin-%Y%m%d-%H%M%S"); E.set_session(sess)
    d = os.path.join(out, sess); os.makedirs(d, exist_ok=True)
    uc = SI.uc_mu() if uc is None else uc
    vad = StreamVAD(); cfg = vad_cfg(vad, False, "yok")
    cfg.update(profile=profile, play_wait_ms=3000.0, guard=False, mic="metin", kip="metin")
    cnt = Counter(); srv_gone = []; bitti = threading.Event(); yazilar = []; cevap = {"sys": None}; kilit = threading.Lock()

    def yaz(m):
        with kilit: sys.stdout.write(m + "\n"); sys.stdout.flush()

    def on_srv(ev):
        typ = ev["type"]; cnt[typ] += 1; b = ev["body"]
        if typ == "audio_out":
            player.hold(b["sys"], b["chunk"], b["pcm"], last=b.get("last"))
            parca = " ".join(w for w, _, _ in (b.get("words") or []))
            with kilit:
                if cevap["sys"] != b["sys"]: sys.stdout.write("asistan: "); cevap["sys"] = b["sys"]
                sys.stdout.write(parca + ("\n" if b.get("last") else " ")); sys.stdout.flush()
        elif typ == "play": player.play(b["sys"], b["o_target"], E_ms=0, T_stop_ms=0, duck_db=0.0)
        elif typ == "cancel":
            player.cancel(b["sys"], keep=bool(b.get("keep")))
            if cevap["sys"] == b["sys"]: yaz("…"); cevap["sys"] = None
        elif typ == "resume": player.resume(b["sys"], b["o_from"])
        elif typ == "unduck": player.unduck(b["sys"])

    def on_close(reason):
        if reason != "local": srv_gone.append(reason); bitti.set()

    cli = await BusClient(sock, "client", on_srv, on_close=on_close).connect(wait_s=20)
    dsp = ClientDSP(cli.send, vad)
    player = Player(emit=cli.send, guard=None, a_of=lambda: dsp.a, play_wait=3000 * 16, pos_every=BLOCK)   # parçalar ~10 ms: her blokta konum
    for _ in range(5): vad.m.step(np.zeros(512, np.float32))
    vad.reset()
    t0 = SI.simdi_ns() + 20_000_000
    cli.send(E.make("hello", {"ver": 1, "sr_dev": SR, "sr_in": SR, "sr_out": SR, "block_ms": 10, "D_ms": 0.0, "t_sample": t0, "cfg": cfg}))

    def metin(t, kes=False, arac=False):
        a = int(dsp.a); body = {"text": t, **({"kes": True} if kes else {}), **({"arac": True} if arac else {})}
        cli.send(E.make("user_text", body, src="client", a=a)); yazilar.append({"a": a, "t_ns": SI.simdi_ns(), **body})
        return "yaz"

    stat = {"blok": 0, "gec": 0}

    def saat():
        """Gerçek zamanlı sıfır mikrofon + sanal çalma (10 ms blok)."""
        z = np.zeros(BLOCK, np.int16); j = 0; t_bas = SI.simdi_ns(); son = t_bas + int(max_s * 1e9) if max_s else None
        while not bitti.is_set():
            hedef = t_bas + (j + 1) * 10_000_000; now = SI.simdi_ns()
            if hedef > now: time.sleep((hedef - now) / 1e9)
            elif now - hedef > 50_000_000: stat["gec"] += 1
            a = j * BLOCK; dsp.block(j, a, z); player.render(a, BLOCK); j += 1; stat["blok"] = j
            if son is not None and SI.simdi_ns() >= son: bitti.set()

    def uc_okur():
        """Uçbirim: satır satır yazı (Enter gönderir); '/kes …' keserek; '/q' ya da EOF çıkar."""
        while not bitti.is_set():
            try: ln = sys.stdin.readline()
            except (OSError, ValueError): break
            if not ln: bitti.set(); break
            t = ln.strip()
            if not t: continue
            if t in ("/q", "/çık", "/cik"): bitti.set(); break
            if t.startswith("/kes "): metin(t[5:].strip(), True)
            else: metin(t, False)

    th = threading.Thread(target=saat, name="saat", daemon=True); th.start()
    if kontrol: threading.Thread(target=kontrol_sunucu, args=(kontrol, Kapi("kapali"), bitti, lambda m: None, metin), daemon=True).start()
    if uc:
        yaz("hazır · tam metin kipi (ses yok) · yaz ve Enter'a bas · '/kes …' cevabı keserek gönderir · '/q' çıkar")
        threading.Thread(target=uc_okur, name="uc", daemon=True).start()
    while not bitti.is_set(): await asyncio.sleep(0.05)                  # Y1: yürütücüde bekleyen iş parçacığı kesilince çıkışı kilitliyordu
    await loop.run_in_executor(None, th.join, 2)
    if not cli.closed: await cli.flush()
    await cli.close()
    C = {"sess": E.SESSION, "err": None, "srv_gone": srv_gone, "t_sample": t0, "cfg": cfg, "code": code_hashes(), "kip": "metin",
         "n_out": stat["blok"] * BLOCK, "sure_s": round(stat["blok"] * BLOCK / SR, 2), "gec_blok": stat["gec"], "yazilar": yazilar,
         "placements": [{k: v for k, v in it.items() if k not in ("pcm", "chunks")} for it in player.log], "player": player.stats,
         "rx_counts": dict(cnt), "bus": cli.info()}
    json.dump(C, open(os.path.join(d, "client.json"), "w", encoding="utf-8"), ensure_ascii=False, default=lambda v: v.item() if hasattr(v, "item") else str(v))
    json.dump({"profile": profile, "n": 1, "sessions": [{"k": 0, "id": sess, "sess": sess, "err": None, "srv_gone": srv_gone,
                                                          "n_out": C["n_out"], "player": player.stats}]},
              open(os.path.join(out, "p1.json"), "w", encoding="utf-8"), ensure_ascii=False, default=str)
    return C


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--sock", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--profile", default="s6", choices=list(E.PROFILES)); ap.add_argument("--sess", default=None)
    ap.add_argument("--kontrol", default=None, help="denetim soketi yolu (yaz {json} | dur)")
    ap.add_argument("--max_s", type=float, default=0.0)
    a = ap.parse_args(argv)
    C = asyncio.run(run_metin(a.sock, a.out, profile=a.profile, kontrol=a.kontrol, max_s=a.max_s, sess=a.sess))
    return 0 if not C["srv_gone"] else 1


if __name__ == "__main__":
    sys.exit(main())
