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
  t       yazı yaz (S11a): satır yazılır, Enter gönderir, Esc vazgeçer. Yazı canlı sohbeti kesmez: sıra boşalınca söz alınır.
  q       çık
  Uçbirim yoksa (stdin tty değil) klavye kapalı, kip --kip'teki gibi kalır.
Denetim soketi (S10c; --kontrol YOL, kütüphane ulag.asistan kullanır): Unix soketine satır satır komut: ac | kapat | bas | birak | dur |
  yaz {"text": "...", "kes": false} (S11a: yazılı söz; istemci user_text olayını o anki ses saatiyle sunucuya yollar).
  bas / birak gerçek bas-konuştur (bırakış bildirilir; klavyedeki yineleme tahmini gerekmez). Her komuta "tamam <kip>\n" döner.
  Rehberli kayıt aracı (S8, 9 Ara; scripts/s8_oturum.py): cal {"yol", "ad"} (16 kHz wav çıkışa karışır; yankı giderici referans olarak
  görür), enjekte {"yol", "ad"} (16 kHz wav mikrofona eklenir; sahte kullanıcı), isaret {"ad", ...} (ses saatinde işaret; cevap
  "tamam <a>"), olcum (son çağrıdan beri düzey JSON'u), durum (ses saati, kalan çalma / enjekte JSON'u). --sifir_giris: gerçek mikrofon
  yerine sıfır (kuru koşu). Hepsi client.json'a (ek_log, isaretler) yazılır.
Çıktı: DIR/<oturum>/client.json (cfg, cihaz, gecikme ve taşma sayıları, oynatma kaydı, kip değişimleri) ve --kayit 1 ise mic_ham.wav,
  mic.wav, out.wav (kullanıcı sesi: git dışında; CLAUDE.md §5).
P1 modülü: torch içe aktarmaz.
"""
import subprocess, argparse, asyncio, json, os, sys, threading, time      # termios / select / msvcrt: _Tuslar içinde (S11c)
from collections import Counter
import numpy as np
from . import events as E, sistem as SI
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
        self.log.append([SI.simdi_ns(), ne])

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


class _Tuslar:
    """Uçbirimden tek tuş okuma (S11c): Linux'ta termios cbreak + select, Windows'ta msvcrt. oku() en çok 50 ms bekler, karakter ya da
    None döner. Linux'ta baytlar artımlı UTF-8 çözücüden geçer (30 Kas düzeltmesi: tek bayt okuyup çözmek ş/ğ/ü gibi harfleri düşürüyordu)."""

    def __init__(self):
        self.win = os.name == "nt"
        if self.win:
            import msvcrt; self.m = msvcrt
        else:
            import codecs, termios, tty
            self.fd = sys.stdin.fileno(); self.termios = termios; self.eski = termios.tcgetattr(self.fd); tty.setcbreak(self.fd)
            self.dec = codecs.getincrementaldecoder("utf-8")(errors="ignore")

    def oku(self):
        if self.win:
            t = time.monotonic() + 0.05
            while time.monotonic() < t:
                if self.m.kbhit():
                    ch = self.m.getwch()
                    if ch in ("\x00", "\xe0"): self.m.getwch(); return None          # ok / işlev tuşları
                    return ch
                time.sleep(0.005)
            return None
        import select
        while True:
            r, _, _ = select.select([self.fd], [], [], 0.05)
            if not r: return None
            ch = self.dec.decode(os.read(self.fd, 1))
            if ch: return ch                                                    # çok baytlı harf tamamlanana dek oku

    def birak(self):
        if not self.win: self.termios.tcsetattr(self.fd, self.termios.TCSADRAIN, self.eski)


def klavye(kapi, bitti, yaz, metin=None):
    """stdin'i ham kipte okur (ayrı iş parçacığı). 'q' ya da Ctrl-C → bitti. 't' → yazı satırı (S11a; metin(yazı, kes) gönderir)."""
    if not SI.uc_mu(): return
    tus = _Tuslar(); satir = None                                               # satir: None = tuş kipi; str = yazı kipi
    try:
        while not bitti.is_set():
            if satir is not None:
                ch = tus.oku()
                if ch is None: continue
                if ch in ("\r", "\n"):
                    sys.stdout.write("\n"); sys.stdout.flush()
                    if satir.strip() and metin is not None: yaz(f"yazı → {metin(satir.strip(), False)}")
                    satir = None
                elif ch == "\x1b": sys.stdout.write("  (vazgeçildi)\n"); sys.stdout.flush(); satir = None
                elif ch == "\x03": bitti.set(); break
                elif ch in ("\x7f", "\b"):
                    if satir: satir = satir[:-1]; sys.stdout.write("\b \b"); sys.stdout.flush()
                elif ch.isprintable(): satir += ch; sys.stdout.write(ch); sys.stdout.flush()
                continue
            ch = tus.oku()
            if kapi.kip == "bas" and kapi.bas_basladi is not None and time.monotonic() >= kapi.bas_until:
                kapi.bas_basladi = None; kapi._not("bas_birakti"); yaz("bas-konuş: bırakıldı (dinleme kapalı)")
            if ch is None: continue
            if ch in ("q", "Q", "\x03"): bitti.set(); break
            if ch in ("t", "T") and metin is not None:
                satir = ""; sys.stdout.write(f"\r[{time.strftime('%H:%M:%S')}] yaz (Enter gönderir, Esc vazgeçer): "); sys.stdout.flush(); continue
            m = kapi.tus(ch)
            if ch in ("b", "B"): kapi.bas_basladi = kapi.bas_basladi or time.monotonic()
            if m: yaz(m)
    finally:
        tus.birak()


def kontrol_sunucu(yol, kapi, bitti, yaz, metin=None, ek=None):
    """S10c: denetim soketi (ayrı iş parçacığı). Satır başına bir komut; 'dur' → bitti. Bağlantılar sırayla kabul edilir.
    S11a: 'yaz {json}' → metin(text, kes) (yazılı söz)."""
    import socket
    s = SI.dinle(yol); s.settimeout(0.2); beklenen = SI.anahtar()           # anahtar açılışta sabitlenir

    def baglanti(c):
        """Tek bağlantı. Dönünce bağlantı kapanır. Yanlış anahtar → hemen kapanır (S11c Windows sınaması Ö3)."""
        c.settimeout(0.2); buf = b""; yetkili = not SI.tcp_mi(yol)          # S11c: TCP'de ilk satır "anahtar <a>"
        while not bitti.is_set():
            try: b = c.recv(256)
            except socket.timeout: continue
            if not b: return
            buf += b
            if len(buf) > 65536: return                                     # satırsız sel: bağlantıyı kapat
            while b"\n" in buf:
                ln, buf = buf.split(b"\n", 1); k = ln.decode(errors="ignore").strip()
                if not yetkili:
                    if k.startswith("anahtar ") and SI.anahtar_dogru(k[8:].strip(), beklenen): yetkili = True; c.sendall(b"tamam anahtar\n"); continue
                    c.sendall(b"hata anahtar\n"); return
                if k == "dur": bitti.set(); c.sendall(b"tamam dur\n"); return
                if k.startswith("yaz ") or k == "yaz":
                    try:
                        y = json.loads(k[4:]); t = str(y.get("text") or "").strip()
                        if not t or metin is None: raise ValueError("boş yazı" if metin is not None else "yazı desteklenmiyor")
                        c.sendall(f"tamam {metin(t, bool(y.get('kes')), **({'arac': True} if y.get('arac') else {}))}\n".encode())
                    except (ValueError, AttributeError, TypeError) as e:
                        c.sendall(f"hata yaz: {e}\n".encode())
                    continue
                ad, _, arg = k.partition(" ")
                if ek and ad in ek:                                         # S8 rehberli kayıt aracı (cal / enjekte / isaret / olcum / durum)
                    try: c.sendall(f"tamam {ek[ad](arg)}\n".encode())
                    except Exception as e: c.sendall(f"hata {ad}: {e}\n".encode())
                    continue
                r = kapi.komut(k)
                c.sendall((f"tamam {r}" if r else f"hata bilinmeyen komut: {k}").encode() + b"\n")
                if r: yaz(f"denetim: {k} → {r}")

    try:
        while not bitti.is_set():
            try: c, _ = s.accept()
            except socket.timeout: continue
            except OSError:
                if bitti.is_set(): break
                time.sleep(0.05); continue
            with c:
                try: baglanti(c)
                except OSError: pass                    # karşı taraf sert kapattı (Windows: WinError 10053/10054); dinleme sürer
    finally:
        s.close(); SI.adres_birak(yol)


async def run_client(sock, out, profile="s6", aec="livekit", device=None, kip="ac", max_s=0.0, kayit=True, sess=None, pad_ms=30, enjekte=None, kontrol=None,
                     sifir_giris=False, d_ek_ms=None):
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
        t_rx = SI.simdi_ns(); typ = ev["type"]; cnt[typ] += 1; rx.append([typ, ev["n"], ev["t"], t_rx])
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
    if sifir_giris: cfg.update(mic="canli+sifir_giris")
    mic = LiveMic(dsp.block, player, device=device, aec=aec, gate=kapi.acik, rec_dir=d if kayit else None, max_s=max_s, inject=inj,
                  sifir_giris=sifir_giris, d_ek_ms=d_ek_ms)
    mic.start()
    if not await loop.run_in_executor(None, mic.ready.wait, 10):
        mic.stop("ısınma 10 s'de bitmedi"); raise RuntimeError(f"ses cihazı ısınmadı: {mic.err}")
    D_ms = mic.d_est_ms() or 0.0
    if mic.d_ek_ms: cfg.update(d_ek_ms=float(mic.d_ek_ms))               # elle ya da `ulag gecikme` kaydından (kaynağı cihaz'da)
    cfg.update(cihaz=json.dumps(mic.dev_info, ensure_ascii=False))      # ısınma boşalmaları client.json'da (late.isinma_underruns)
    t0 = SI.simdi_ns() + 20_000_000
    cli.send(E.make("hello", {"ver": 1, "sr_dev": 48000, "sr_in": SR, "sr_out": SR, "block_ms": 10, "D_ms": float(D_ms), "t_sample": t0, "cfg": cfg}))
    mic.go()
    yazilar = []                                                   # S11a: gönderilen yazılı sözler (client.json)

    def metin(t, kes=False, arac=False):
        """Yazılı söz → user_text (a = o anki ses saati). Sıra yöneticisi kuyruğa alır; sıra boşalınca söz alır (kes: çalan cevabı keser)."""
        a = int(dsp.a); body = {"text": t, **({"kes": True} if kes else {}), **({"arac": True} if arac else {})}
        cli.send(E.make("user_text", body, src="client", a=a)); yazilar.append({"a": a, "t_ns": SI.simdi_ns(), **body})
        return "yaz"

    isaretler = []                                                 # S8: [a, {ad, ...}]

    def _wav(arg):
        from .ses import load_wav
        y = json.loads(arg); x, sr_ = load_wav(y["yol"])
        if sr_ != SR: raise ValueError(f"{y['yol']}: 16 kHz bekleniyor ({sr_})")
        return x, str(y.get("ad") or os.path.basename(y["yol"]))

    def _cal(arg): x, ad = _wav(arg); mic.cal(x, ad); return f"cal {len(x)}"
    def _enjekte(arg): x, ad = _wav(arg); mic.enjekte(x, ad); return f"enjekte {len(x)}"
    def _isaret(arg):
        y = json.loads(arg) if arg.strip() else {}
        if not isinstance(y, dict): raise ValueError("isaret {json nesnesi}")
        a = int(dsp.a); isaretler.append([a, y]); return str(a)
    def _olcum(arg):
        r = mic.olcum_al(); r["vad_konusma"] = bool(vad.speaking); return json.dumps(r, ensure_ascii=False)
    def _durum(arg): return json.dumps({"a": int(dsp.a), "sistem_konusuyor": bool(player.active), "vad_konusma": bool(vad.speaking), **mic.ek_kalan()})
    ek = {"cal": _cal, "enjekte": _enjekte, "isaret": _isaret, "olcum": _olcum, "durum": _durum}

    th = threading.Thread(target=klavye, args=(kapi, bitti, yaz, metin), daemon=True); th.start()
    if kontrol: threading.Thread(target=kontrol_sunucu, args=(kontrol, kapi, bitti, yaz, metin, ek), daemon=True).start()
    yaz(f"hazır · cihaz {mic.dev_info['in']} / {mic.dev_info['out']}{' (' + mic.dev_info['api'] + ')' if mic.dev_info.get('api') else ''}"
        f"{' · WASAPI açılamadı: ' + mic.dev_info['wasapi_hatasi'][:80] if mic.dev_info.get('wasapi_hatasi') else ''} · yankı giderici {aec} · kip {kip}")
    yaz("tuşlar: b basılı tut = bas-konuş (bırakınca dinleme kapanır) · boşluk = sürekli dinlemeyi aç/kapa · t = yazı yaz · q = çık")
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
         "bus": cli.info(), "yazilar": yazilar, "isaretler": isaretler, "ek_log": mic.ek_log, "rx": {"cols": ["type", "n", "t_send", "t_rx"], "rows": rx}, "kayit": bool(kayit)}
    json.dump(C, open(os.path.join(d, "client.json"), "w", encoding="utf-8"), ensure_ascii=False, default=lambda v: v.item() if hasattr(v, "item") else str(v))
    json.dump({"profile": profile, "n": 1, "sessions": [{"k": 0, "id": sess, "sess": sess, "err": mic.err, "srv_gone": srv_gone,
                                                          "n_out": int(mic.n_out), "late": C["late"], "player": player.stats}]},
              open(os.path.join(out, "p1.json"), "w", encoding="utf-8"), ensure_ascii=False, default=str)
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
    ap.add_argument("--sifir_giris", type=int, default=0, choices=[0, 1], help="S8 kuru koşu: gerçek mikrofon yerine sıfır")
    ap.add_argument("--d_ek_ms", type=float, default=None, help="S0b 83: PortAudio'nun bildirmediği döngü gecikmesi (ms; chirp ölçümü − kestirim). Verilmezse `ulag gecikme` kaydı")
    ap.add_argument("--kontrol", default=None, help="S10c: denetim soketi yolu (ac | kapat | bas | birak | dur | yaz {json})")
    a = ap.parse_args(argv)
    dev = int(a.device) if a.device and a.device.isdigit() else a.device
    C = asyncio.run(run_client(a.sock, a.out, profile=a.profile, aec=a.aec, device=dev, kip=a.kip, max_s=a.max_s, kayit=bool(a.kayit), sess=a.sess, enjekte=a.enjekte, kontrol=a.kontrol,
                               sifir_giris=bool(a.sifir_giris), d_ek_ms=a.d_ek_ms))
    print(json.dumps({"sess": C["sess"], "err": C["err"], "sure_s": C["sure_s"], "late": {k: C["late"].get(k) for k in ("islem_ms", "fifo_underrun", "in_overflow", "out_underflow")}}, ensure_ascii=False, default=str))
    return 0 if not C["err"] else 1


if __name__ == "__main__":
    sys.exit(main())
