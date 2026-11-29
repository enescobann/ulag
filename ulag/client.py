"""S0b canlı ses istemcisi (P1; MIMARI §7 S0b, 26 Kas): gerçek mikrofon ve hoparlörle tek oturum.

  .venv/bin/python -m ulag.client --sock S --out DIR [--profile s6] [--aec livekit|livekit_ns|speex|webrtc|yok] [--device AD]
                                  [--kip ac|kapali|bas] [--max_s 0] [--kayit 1]

fakesys.client'ın (dosya mikrofonu) canlı karşılığı: aynı ClientDSP (StreamVAD + 20 ms audio olayları), aynı Player (başlama koruması,
erken duraklatma, kısma; profil seçenekleri fakesys.PROFILE_CLIENT'tan), aynı sunucu iletileri. Fark: FileMic yerine ulag.cihaz.LiveMic
ve klavye denetimi. Sunucu ve sıra yöneticisi değişmez.

Dinlemeyi başlatma (KARARLAR 26 Kas: "aç-kapa ve bas konuş"; uyandırma sözcüğü yok):
  boşluk  aç / kapa (kapalıyken mikrofon sıfır gider; yankı giderici uyarlanmayı sürdürür)
  b       bas-konuş: basılı tutulduğu sürece açık. Uçbirim tuş bırakmayı bildirmez; klavyenin kendini yineleme (autorepeat) akışı
          kesilince bırakılmış sayılır: ilk basışta 650 ms (yineleme gecikmesini örter), sonra her yinelemede 150 ms açık kalır.
          Bedel: kısa bir dokunuş ~650 ms açık tutar. Bırakış sıra yöneticisine ayrı bir "söz bitti" bilgisi olarak gitmez;
          söz sonu bugünkü gibi VAD ve kurallarla (A/B/C) bulunur [MVP sonrası: bırakışı A sınıfı ipucu yapmak].
  q       çık
  Uçbirim yoksa (stdin tty değil) klavye kapalı, kip --kip'teki gibi kalır.
Denetim soketi (S10c; --kontrol YOL, kütüphane ulag.asistan kullanır): Unix soketine satır satır komut: ac | kapat | bas | birak | dur.
  bas / birak gerçek bas-konuştur (bırakış bildirilir; klavyedeki yineleme tahmini gerekmez). Her komuta "tamam <kip>\n" döner.
Çıktı: DIR/<oturum>/client.json (cfg, cihaz, gecikme ve taşma sayıları, oynatma kaydı, kip değişimleri) ve --kayit 1 ise mic_ham.wav,
  mic.wav, out.wav (kullanıcı sesi: git dışında; CLAUDE.md §5).
P1 modülü: torch içe aktarmaz.
"""
import subprocess, argparse, asyncio, json, os, select, sys, termios, threading, time, tty
from collections import Counter
import numpy as np
from . import events as E
from .bus import BusClient
from .ses import SR, Player, ClientDSP
from .cihaz import LiveMic
from .oturum import vad_cfg, code_hashes, PROFILE_CLIENT


class Kapi:
    """Dinleme kapısı: aç/kapa + bas-konuş. acik() ses iş parçacığından çağrılır (kilitsiz okuma yeterli)."""
    BAS_ILK_S = 0.65; BAS_YINELE_S = 0.15

    def __init__(self, kip="ac"):
        self.kip = kip                      # ac | kapali | bas
        self.bas_until = 0.0; self.bas_basladi = None; self.log = []          # log: [monotonic_ns, olay]

    def acik(self):
        if self.kip == "ac": return True
        if self.kip == "bas": return time.monotonic() < self.bas_until
        return False

    def _not(self, ne):
        self.log.append([time.monotonic_ns(), ne])

    def kayit(self, t0_ns):
        """client.json kip_log: [s, olay], s = ses örnek saatine göre (t0_ns = ilk mikrofon örneğinin monotonic anı). 28 Kas düzeltmesi:
        önceden saat Kapi'nin kurulduğu andan sayılıyordu (ısınmadan önce; ses saatinden ~1 s önde)."""
        return [[round((t - t0_ns) / 1e9, 3), ne] for t, ne in self.log]

    def komut(self, k):
        """S10c denetim soketi: ac | kapat | bas | birak. Dönüş: yeni kip ya da None (bilinmeyen komut)."""
        if k == "ac": self.kip = "ac"; self._not("ac")
        elif k == "kapat": self.kip = "kapali"; self._not("kapali")
        elif k == "bas": self.kip = "bas"; self.bas_until = float("inf"); self.bas_basladi = None; self._not("bas")
        elif k == "birak":
            if self.kip == "bas": self.bas_until = time.monotonic(); self._not("bas_birakti")
        else: return None
        return self.kip

    def tus(self, ch):
        now = time.monotonic()
        if ch == " ":
            self.kip = "kapali" if self.kip == "ac" else "ac"; self._not(self.kip); return f"dinleme {'AÇIK' if self.kip == 'ac' else 'KAPALI'}"
        if ch in ("b", "B"):
            yeni = self.kip != "bas" or now >= self.bas_until
            self.kip = "bas"; self.bas_until = now + (self.BAS_ILK_S if yeni else self.BAS_YINELE_S)
            if yeni: self._not("bas"); return "bas-konuş: konuşuyorsun…"
        return None


def klavye(kapi, bitti, yaz):
    """stdin'i ham kipte okur (ayrı iş parçacığı). 'q' ya da Ctrl-C → bitti."""
    if not sys.stdin.isatty(): return
    fd = sys.stdin.fileno(); eski = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        while not bitti.is_set():
            r, _, _ = select.select([fd], [], [], 0.05)
            if kapi.kip == "bas" and kapi.bas_basladi is not None and time.monotonic() >= kapi.bas_until:
                kapi.bas_basladi = None; kapi._not("bas_birakti"); yaz("bas-konuş: bırakıldı (dinleme kapalı)")
            if not r: continue
            ch = os.read(fd, 1).decode(errors="ignore")
            if ch in ("q", "Q", "\x03"): bitti.set(); break
            m = kapi.tus(ch)
            if ch in ("b", "B"): kapi.bas_basladi = kapi.bas_basladi or time.monotonic()
            if m: yaz(m)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, eski)


def kontrol_sunucu(yol, kapi, bitti, yaz):
    """S10c: denetim soketi (ayrı iş parçacığı). Satır başına bir komut; 'dur' → bitti. Bağlantılar sırayla kabul edilir."""
    import socket
    if os.path.exists(yol): os.unlink(yol)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.bind(yol); s.listen(4); s.settimeout(0.2)
    try:
        while not bitti.is_set():
            try: c, _ = s.accept()
            except socket.timeout: continue
            with c:
                c.settimeout(0.2); buf = b""
                while not bitti.is_set():
                    try: b = c.recv(256)
                    except socket.timeout: continue
                    if not b: break
                    buf += b
                    while b"\n" in buf:
                        ln, buf = buf.split(b"\n", 1); k = ln.decode(errors="ignore").strip()
                        if k == "dur": bitti.set(); c.sendall(b"tamam dur\n"); break
                        r = kapi.komut(k)
                        c.sendall((f"tamam {r}" if r else f"hata bilinmeyen komut: {k}").encode() + b"\n")
                        if r: yaz(f"denetim: {k} → {r}")
    finally:
        s.close()
        if os.path.exists(yol): os.unlink(yol)


async def run_client(sock, out, profile="s6", aec="livekit", device=None, kip="ac", max_s=0.0, kayit=True, sess=None, pad_ms=30, enjekte=None, kontrol=None):
    from .vad_ort import StreamVAD
    loop = asyncio.get_running_loop()
    sess = sess or time.strftime("canli-%Y%m%d-%H%M%S"); E.set_session(sess)
    d = os.path.join(out, sess); os.makedirs(d, exist_ok=True)
    opts = dict(PROFILE_CLIENT.get(profile, PROFILE_CLIENT["s6"]))
    guard, early, barge = opts.get("guard", True), opts.get("early", False), opts.get("barge", False)
    play_wait_ms = opts.get("play_wait_ms", 3000)
    vad = StreamVAD(pad_ms=pad_ms); cfg = vad_cfg(vad, False, "yok")
    cfg.update(profile=profile, play_wait_ms=float(play_wait_ms), guard=bool(guard), mic="canli", aec=aec, kip=kip)
    if early: cfg.update(early=True)
    if barge: cfg.update(barge=True)
    rx = []; plays = []; cnt = Counter(); srv_gone = []; player = None; mic = None
    bitti = threading.Event()

    def yaz(m):
        sys.stdout.write(f"\r[{time.strftime('%H:%M:%S')}] {m}\n"); sys.stdout.flush()

    def on_srv(ev):
        t_rx = time.monotonic_ns(); typ = ev["type"]; cnt[typ] += 1; rx.append([typ, ev["n"], ev["t"], t_rx])
        if typ == "audio_out": player.hold(ev["body"]["sys"], ev["body"]["chunk"], ev["body"]["pcm"], last=ev["body"].get("last"))
        elif typ == "play":
            b = ev["body"]; pol_ = b.get("policy") or {}
            slack = player.play(b["sys"], b["o_target"], E_ms=pol_.get("E_ms", 0), T_stop_ms=pol_.get("T_stop_ms", 0) if barge else 0,
                                duck_db=pol_.get("duck_db", -12.0))
            plays.append({"sys": b["sys"], "o_target": b["o_target"], "slack": slack, "t_rx": t_rx, "a_rx": dsp.a})
        elif typ == "cancel": player.cancel(ev["body"]["sys"], keep=bool(ev["body"].get("keep")))
        elif typ == "resume": player.resume(ev["body"]["sys"], ev["body"]["o_from"])
        elif typ == "unduck": player.unduck(ev["body"]["sys"])

    def on_close(reason):
        if reason != "local":
            srv_gone.append(reason)
            if player is not None:
                for k in list(player.held): player.cancel(k)
            if mic is not None: mic.stop(f"sunucu bağlantısı koptu ({reason})")
            bitti.set()

    cli = await BusClient(sock, "client", on_srv, on_close=on_close).connect(wait_s=20)
    dsp = ClientDSP(cli.send, vad)
    player = Player(emit=cli.send, guard=(lambda: vad.speaking) if guard else None, a_of=lambda: dsp.a, play_wait=int(round(play_wait_ms * 16)),
                    early=(lambda: vad.speaking) if early else None,
                    barge=(lambda: (vad.speaking, next((v["a_est"] for v in reversed(dsp.vad_log) if v["ev"] == "start"), None))) if barge else None)
    for _ in range(5): vad.m.step(np.zeros(512, np.float32))     # VAD ısınması (ilk ONNX çağrısı ~20 ms: 26 Kas duman 2'de FIFO boşalttı)
    vad.reset()
    kapi = Kapi(kip)
    inj = None
    if enjekte:                                                    # düzenek: kullanıcısız tam yük (72 / 76-R2)
        from .ses import load_wav
        inj, sr_ = load_wav(enjekte); assert sr_ == SR, f"{enjekte}: 16 kHz bekleniyor"; cfg.update(mic=f"canli+enjekte:{os.path.basename(enjekte)}")
    mic = LiveMic(dsp.block, player, device=device, aec=aec, gate=kapi.acik, rec_dir=d if kayit else None, max_s=max_s, inject=inj)
    mic.start()
    if not await loop.run_in_executor(None, mic.ready.wait, 10):
        mic.stop("ısınma 10 s'de bitmedi"); raise RuntimeError(f"ses cihazı ısınmadı: {mic.err}")
    D_ms = mic.d_est_ms() or 0.0
    cfg.update(cihaz=json.dumps(mic.dev_info, ensure_ascii=False))      # ısınma boşalmaları client.json'da (late.isinma_underruns)
    t0 = time.monotonic_ns() + 20_000_000
    cli.send(E.make("hello", {"ver": 1, "sr_dev": 48000, "sr_in": SR, "sr_out": SR, "block_ms": 10, "D_ms": float(D_ms), "t_sample": t0, "cfg": cfg}))
    mic.go()
    th = threading.Thread(target=klavye, args=(kapi, bitti, yaz), daemon=True); th.start()
    if kontrol: threading.Thread(target=kontrol_sunucu, args=(kontrol, kapi, bitti, yaz), daemon=True).start()
    yaz(f"hazır · cihaz {mic.dev_info['in']} / {mic.dev_info['out']} · yankı giderici {aec} · kip {kip}")
    yaz("tuşlar: b basılı tut = bas-konuş (bırakınca dinleme kapanır) · boşluk = sürekli dinlemeyi aç/kapa · q = çık")
    for k, ad in (("@DEFAULT_AUDIO_SOURCE@", "mikrofon"), ("@DEFAULT_AUDIO_SINK@", "hoparlör")):   # 28 Kas: ilk canlı denemede mikrofon susturulmuştu
        try: v = subprocess.run(["wpctl", "get-volume", k], capture_output=True, text=True, timeout=2).stdout.strip()
        except (OSError, subprocess.SubprocessError): continue
        if "MUTED" in v or v.endswith(" 0.00"):
            yaz(f"UYARI: {ad} işletim sisteminde kapalı ({v}). Aç: wpctl set-mute {k} 0; wpctl set-volume {k} 0.6")

    def bekle():
        uyarildi = False; kirpik_uyarildi = False
        while not bitti.is_set() and not mic.done.is_set():
            time.sleep(0.05)
            if mic.ham_sessiz >= 300 and not uyarildi:                    # 3 s tam sessizlik: mikrofon büyük olasılıkla susturulmuş
                uyarildi = True
                yaz("UYARI: mikrofondan 3 s'dir hiç ses gelmiyor; işletim sisteminde susturulmuş olabilir. Başka bir uçbirimde: "
                    "wpctl set-mute @DEFAULT_AUDIO_SOURCE@ 0; wpctl set-volume @DEFAULT_AUDIO_SOURCE@ 0.6")
            elif mic.ham_sessiz == 0 and uyarildi:
                uyarildi = False; yaz("mikrofondan ses geliyor")
            if mic.ham_kirpik >= 200 and not kirpik_uyarildi:              # 2 s kesintisiz kırpılma: kazanç aşırı yüksek, kulak gürültü duyar
                kirpik_uyarildi = True
                yaz("UYARI: mikrofon 2 s'dir kırpılıyor (kazanç çok yüksek; kulak konuşmayı gürültüden ayıramaz). Başka bir uçbirimde: "
                    "amixer -c 1 sset 'Mic Boost' 0; wpctl set-volume @DEFAULT_AUDIO_SOURCE@ 0.5")
    await loop.run_in_executor(None, bekle)
    mic.stop("kullanıcı"); await loop.run_in_executor(None, mic.done.wait, 5); mic.close()
    if not cli.closed: await cli.flush()
    await cli.close(); bitti.set()
    C = {"sess": E.SESSION, "err": mic.err, "srv_gone": srv_gone, "t_sample": t0, "t0_ns_gercek": mic.t0_ns, "cfg": cfg, "code": code_hashes(),
         "n_out": int(mic.n_out), "sure_s": round(mic.n_out / SR, 2), "late": mic.late_stats(), "kip_log": kapi.kayit(mic.t0_ns or t0), "kip_log_saat": "s, ilk mikrofon örneğinden (t0_ns_gercek)",
         "plays": plays, "placements": [{k: v for k, v in it.items() if k not in ("pcm", "chunks")} for it in player.log], "player": player.stats,
         "vad": dsp.vad_log, "audio_frames": dsp.frames, "audio_dropped": cli.audio_dropped, "rx_counts": dict(cnt),
         "bus": cli.info(), "rx": {"cols": ["type", "n", "t_send", "t_rx"], "rows": rx}, "kayit": bool(kayit)}
    json.dump(C, open(os.path.join(d, "client.json"), "w"), ensure_ascii=False, default=lambda v: v.item() if hasattr(v, "item") else str(v))
    json.dump({"profile": profile, "n": 1, "sessions": [{"k": 0, "id": sess, "sess": sess, "err": mic.err, "srv_gone": srv_gone,
                                                          "n_out": int(mic.n_out), "late": C["late"], "player": player.stats}]},
              open(os.path.join(out, "p1.json"), "w"), ensure_ascii=False, default=str)
    return C


def main(argv=None):
    # 26 Kas 72 testi: 10 dk tam yükte 13 çıkış taşması + 1 FIFO boşalması, geri çağırma aralığı en çok 32 ms. Ses geri çağırması
    # Python'da GIL'i bekliyor; varsayılan geçiş aralığı 5 ms. 1 ms'ye indirilir (--gil_ms ile değiştirilebilir).
    ap0 = argparse.ArgumentParser(add_help=False); ap0.add_argument("--gil_ms", type=float, default=1.0)
    g, _ = ap0.parse_known_args(argv); sys.setswitchinterval(g.gil_ms / 1000)
    ap = argparse.ArgumentParser(); ap.add_argument("--gil_ms", type=float, default=1.0)
    ap.add_argument("--sock", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--profile", default="s6", choices=list(E.PROFILES))
    ap.add_argument("--aec", default="livekit", choices=["livekit", "livekit_ns", "speex", "webrtc", "yok"])
    ap.add_argument("--device", default=None, help="sounddevice aygıt adı ya da numarası (verilmezse varsayılan)")
    ap.add_argument("--kip", default="ac", choices=["ac", "kapali", "bas"])
    ap.add_argument("--max_s", type=float, default=0.0); ap.add_argument("--kayit", type=int, default=1, choices=[0, 1])
    ap.add_argument("--sess", default=None); ap.add_argument("--enjekte", default=None, help="düzenek: 16 kHz wav, mikrofona eklenir")
    ap.add_argument("--kontrol", default=None, help="S10c: denetim soketi yolu (ac | kapat | bas | birak | dur)")
    a = ap.parse_args(argv)
    dev = int(a.device) if a.device and a.device.isdigit() else a.device
    C = asyncio.run(run_client(a.sock, a.out, profile=a.profile, aec=a.aec, device=dev, kip=a.kip, max_s=a.max_s, kayit=bool(a.kayit), sess=a.sess, enjekte=a.enjekte, kontrol=a.kontrol))
    print(json.dumps({"sess": C["sess"], "err": C["err"], "sure_s": C["sure_s"], "late": {k: C["late"].get(k) for k in ("islem_ms", "fifo_underrun", "in_overflow", "out_underflow")}}, ensure_ascii=False, default=str))
    return 0 if not C["err"] else 1


if __name__ == "__main__":
    sys.exit(main())
