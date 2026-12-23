"""ulag/asistan.py — S10c (MIMARI §7 S10): kütüphanenin tek giriş noktası.

    from ulag.asistan import Asistan
    a = Asistan()                                 # paket: verilmezse `ulag kur`'un ayarı (ulag/ayar.py); denetlenir (PaketHatasi)
    a.baslat()                                    # sunucu + beyin + TTS eklentisi + canlı istemci (ayrı süreçler)
    a.dinleme("kapat"); a.dinleme("ac")           # aç / kapa;  a.bas() ... a.birak()  bas-konuş
    for ev in a.olaylar(): ...                    # sıra yöneticisinin olayları (events.jsonl satırları, sözlük)
    a.mesajlar()                                  # sohbet geçmişi, OpenAI tarzı mesaj listesi (S10e)
    a.hafiza(); a.unut(id)                        # oturumlar arası hafıza (M1: oturum dökümleri; Asistan(hafiza=False) kapatır)
    a.durdur()                                    # temiz kapanış: istemci → sunucu → beyin → eklenti

Bugünkü sistemi değiştirmez: ulag.run'u (ölçüm düzeneğinin de kullandığı yönetici) alt süreç olarak koşturur; süreçlerin kendiliğinden
kapanması, G24 canlılık kuralı ve kayıtlar aynıdır. Kütüphane GPL içermez: Piper ayrı süreçte (ulag_piper, --tts eklenti).
mikrofon: "canli" (varsayılan) ya da "dosya:<senaryo.json>" (dosya mikrofonu; sınama ve kullanıcısız koşu; yalnız kaynak deposunda,
kurulan pakette düzenek modülleri yok). cihaz: sounddevice aygıt adı ya da numarası (canlı; verilmezse sistemin varsayılanı).
S11a (30 Kas): yazılı söz. a.yaz("…") canlı sohbeti kesmez (sıra boşalınca cevaplanır; kes=True çalan cevabı keser).
Tam metin kipi: Asistan(ses=False) mikrofon, hoparlör, kulak ve Piper açmaz; a.sor("…") cevabın metnini döndürür.
"""
import json, os, signal, socket, subprocess, sys, time
from . import sistem as SI

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class AsistanHatasi(RuntimeError):
    pass


class Asistan:
    def __init__(self, paket=None, profil=None, mikrofon="canli", cikti=None, kip="ac", aec="livekit", tts="eklenti", kayit=False,
                 sure_s=0.0, python=None, klavye=False, cihaz=None, ses=True, port=8790, d_ek_ms=None, hafiza=True, hafiza_blok=True, hafiza_ham=800, n_ctx=0):
        from . import paket as P, ayar
        paket = paket or ayar.yol("paket")                                  # S10f: `ulag kur` ayarı; yoksa paketsiz (geliştirme yolları)
        self.paket = P.yukle(paket) if paket else None                     # erken ve açık hata (bozuk paket başlatılmaz)
        self.cihaz = cihaz; self.d_ek_ms = d_ek_ms                       # d_ek_ms None: `ulag gecikme` kaydı (aygıta göre)
        self.profil = profil or (self.paket.profil if self.paket else "s6")
        if self.paket and self.profil != self.paket.profil:
            raise AsistanHatasi(f"profil {self.profil} paketin profiliyle ({self.paket.profil}) uyuşmuyor")
        if not ses: mikrofon = "metin"                                     # S11a tam metin kipi
        self.mikrofon, self.kip, self.aec, self.tts, self.kayit, self.sure_s = mikrofon, kip, aec, tts, kayit, sure_s
        self.cikti = os.path.abspath(cikti or os.path.join(ayar.veri_dizini(), "kayitlar", time.strftime("%Y%m%d-%H%M%S")))
        self.python = python or sys.executable
        self.port = port                                                   # S11b: mikrofon="ws" (Realtime WebSocket, 127.0.0.1)
        self.kontrol = None; self.p = None; self.klavye = klavye       # klavye=True: uçbirim istemciye geçer (boşluk / b / q)
        from . import hafiza as H                                          # hafıza (M1): True = varsayılan dizin, str = dizin, False = kapalı
        self.hafiza_dizini = (H.dizin() if hafiza is True else os.path.abspath(hafiza)) if hafiza else None
        self.n_ctx = int(n_ctx)                          # 0: kendiliğinden (hafıza bloğu açıksa 8.192, değilse 4.096)
        self.hafiza_blok, self.hafiza_ham = bool(hafiza_blok), int(hafiza_ham)   # M2: çıkarım + blok + ham döküm; 23 Ara kararıyla varsayılan AÇIK

    # ------------------------------------------------------------------ yaşam döngüsü
    def baslat(self, hazir_s=180):
        if self.p is not None: raise AsistanHatasi("zaten başlatıldı")
        if os.path.exists(self.cikti) and os.listdir(self.cikti): raise AsistanHatasi(f"çıktı dizini dolu: {self.cikti}")
        if self.tts == "eklenti" and self.mikrofon not in ("metin",):               # S10f: eksik eklenti sunucuyu yarı yolda düşürmesin
            import importlib.util
            if importlib.util.find_spec("ulag_piper") is None:
                raise AsistanHatasi("TTS eklentisi (ulag_piper) kurulu değil: pip install ./ulag_piper (GPL-3.0; ayrı dağıtım)")
        os.makedirs(os.path.dirname(self.cikti), exist_ok=True)
        cmd = [self.python, "-m", "ulag.run", "--profile", self.profil, "--tts", self.tts, "--out", self.cikti]
        if self.mikrofon == "canli":
            self.kontrol = SI.soket_adresi(SI.gecici_yol(f"ulag_kontrol_{os.getpid()}_{int(time.time())}.sock"))
            cmd += ["--mic", "canli", "--canli_kip", self.kip, "--canli_aec", self.aec, "--canli_kayit", str(int(self.kayit)),
                    "--canli_max_s", str(self.sure_s), "--canli_kontrol", self.kontrol]
            if self.cihaz is not None: cmd += ["--canli_device", str(self.cihaz)]
            if self.d_ek_ms is not None: cmd += ["--canli_d_ek_ms", str(float(self.d_ek_ms))]
        elif self.mikrofon == "ws":                                          # S11b: ses WebSocket'ten (OpenAI Realtime uyumlu)
            import importlib.util
            if importlib.util.find_spec("websockets") is None:
                raise AsistanHatasi("WebSocket sunucusu için websockets gerekli: pip install 'ulag[sunucu]'")
            self.kontrol = SI.soket_adresi(SI.gecici_yol(f"ulag_kontrol_{os.getpid()}_{int(time.time())}.sock"))
            cmd += ["--mic", "ws", "--ws_port", str(self.port), "--canli_max_s", str(self.sure_s), "--canli_kontrol", self.kontrol]
        elif self.mikrofon == "metin":                                       # S11a: ses yok; yazı denetim soketinden
            self.kontrol = SI.soket_adresi(SI.gecici_yol(f"ulag_kontrol_{os.getpid()}_{int(time.time())}.sock"))
            cmd += ["--mic", "metin", "--canli_max_s", str(self.sure_s), "--canli_kontrol", self.kontrol]
        elif self.mikrofon.startswith("dosya:"):
            import importlib.util
            if importlib.util.find_spec("ulag_duzenek.filemic") is None:
                raise AsistanHatasi("dosya mikrofonu yalnız araştırma deposunda var (ölçüm düzeneği); kurulan pakette mikrofon='canli'")
            cmd += ["--mic", "file:" + os.path.abspath(self.mikrofon[6:])]
        else: raise AsistanHatasi(f"mikrofon 'canli', 'metin', 'ws' ya da 'dosya:<senaryo>' olmalı: {self.mikrofon}")
        if self.hafiza_dizini and not self.mikrofon.startswith("dosya:"): cmd += ["--hafiza_dizini", self.hafiza_dizini]   # düzenek yazmaz
        if self.n_ctx: cmd += ["--n_ctx", str(self.n_ctx)]
        if self.hafiza_dizini and not self.mikrofon.startswith("dosya:"):
            cmd += ["--hafiza_blok", str(int(self.hafiza_blok)), "--hafiza_ham", str(self.hafiza_ham)]
        env = SI.cocuk_ortami(dict(os.environ))                            # S11c: paylaşılan anahtar (TCP) + UTF-8 kipi (Windows)
        if self.paket: env["ULAG_PAKET"] = self.paket.kok; env.setdefault("ULAG_PAKET_DENETIM", "tam")
        self._log = open(self.cikti + ".log", "ab")
        io = dict(stdin=None, stdout=None, stderr=None) if self.klavye else dict(stdin=subprocess.DEVNULL, stdout=self._log, stderr=subprocess.STDOUT)
        self.p = subprocess.Popen(cmd, cwd=ROOT, env=env, **SI.cocuk_grubu_kw(self.klavye), **io)   # Windows: hep ayrı grup (Ctrl+C, Y1)
        t_son = time.monotonic() + hazir_s
        hazir = "ws.adres" if self.mikrofon == "ws" else "p2.ready"           # ws: istemcinin kapısı açılınca hazır
        try:
            while not os.path.exists(os.path.join(self.cikti, hazir)):
                if self.p.poll() is not None: raise AsistanHatasi(f"sistem açılmadan çıktı (rc {self.p.returncode}); günlük {self.cikti}.log")
                if time.monotonic() > t_son: raise AsistanHatasi(f"sistem {hazir_s} s'de hazır olmadı; günlük {self.cikti}.log")
                time.sleep(0.1)
        except BaseException:                       # açılışta Ctrl+C ya da zaman aşımı: yarım açılmış süreç ağacı sahipsiz kalmasın (2 Ara)
            self.zorla_durdur(); self._log.close(); raise
        return self

    def calisiyor(self): return self.p is not None and self.p.poll() is None

    def bekle(self, timeout=None):
        """Sistem kendiliğinden bitene dek bekle (dosya mikrofonunda senaryolar bitince). Dönüş: çıkış kodu."""
        return SI.bekle_kesilebilir(self.p, timeout)                       # Ctrl+C Windows'ta da hemen gelsin (Y1)

    def durdur(self, timeout=60):
        """Temiz kapanış: canlıda istemciye 'dur' (sonra süreçler kendiliğinden çıkar). Süre aşılırsa yalnız kendi süreç grubumuza TERM."""
        if self.p is None: return None
        if self.p.poll() is None and self.kontrol:
            try: self._gonder("dur")
            except (OSError, AsistanHatasi): pass       # denetim soketi yoksa da süreç ağacı aşağıda kapatılır (Windows sınaması Ö4)
        try: rc = SI.bekle_kesilebilir(self.p, timeout)
        except subprocess.TimeoutExpired:
            rc = self.zorla_durdur()
        self._log.close()
        return rc

    def zorla_durdur(self):
        """Süreç ağacını kapat ('dur' işe yaramadıysa ya da kullanıcı ikinci kez Ctrl+C'ye bastıysa). Dönüş: çıkış kodu."""
        if self.p is None: return None
        if self.p.poll() is None:
            if self.klavye and not SI.WINDOWS: self.p.terminate()          # Linux klavye kipi: ayrı grup yok
            else: SI.grubu_durdur(self.p)                                  # Windows'ta klavye kipinde de ayrı grup var (cocuk_grubu_kw)
        try: return self.p.wait(15)
        except subprocess.TimeoutExpired: return None

    # ------------------------------------------------------------------ dinleme denetimi (yalnız canlı)
    def _gonder(self, k):
        if not self.kontrol: raise AsistanHatasi("dinleme denetimi yalnız canlı mikrofonda")
        t_son = time.monotonic() + 10
        while not SI.adres_var(self.kontrol):
            if time.monotonic() > t_son or not self.calisiyor(): raise AsistanHatasi("istemcinin denetim soketi yok")
            time.sleep(0.05)
        with SI.baglan(self.kontrol, timeout=5) as s:
            s.settimeout(5)
            if SI.tcp_mi(self.kontrol):
                s.sendall(f"anahtar {SI.anahtar()}\n".encode())
                if not s.recv(64).decode().startswith("tamam"): raise AsistanHatasi("denetim soketi anahtarı reddetti")
            s.sendall(k.encode() + b"\n")
            r = s.recv(256).decode().strip()
        if not r.startswith("tamam"): raise AsistanHatasi(r)
        return r.split(" ", 1)[1]

    def dinleme(self, ne):
        if ne not in ("ac", "kapat"): raise ValueError("dinleme('ac' | 'kapat')")
        return self._gonder(ne)

    def bas(self): return self._gonder("bas")
    def birak(self): return self._gonder("birak")

    def yaz(self, metin, kes=False):
        """S11a: yazılı söz. Varsayılan canlı sohbeti kesmez: asistan konuşuyorsa ya da kullanıcı konuşuyorsa bekler, sıra boşalınca
        söz sonu beklemesi olmadan cevaplanır. kes=True: asistanın çalan cevabı kesilir (kullanıcının sesli sözü hiçbir zaman kesilmez).
        Programdan gelen metin (kanca, komut sonucu) de bu yoldan verilebilir; beyne kullanıcı sözü olarak gider."""
        if not isinstance(metin, str) or not metin.strip(): raise ValueError("yaz(metin): boş olmayan bir metin gerekli")
        return self._gonder("yaz " + json.dumps({"text": metin.strip(), "kes": bool(kes)}, ensure_ascii=False))

    def sor(self, metin, zaman_asimi=120.0):
        """Yazılı söz ve cevabın metni (beklenir). Daha önce bekleyen yazılar varsa onlarla birlikte tek söz olarak cevaplanabilir.
        Sesli kipte de çalışır; dönen metin asistanın gerçekten söylediği (duyulan) kısımdır. Süre aşılırsa AsistanHatasi."""
        n = sum(1 for m in self.mesajlar() if m.get("role") == "assistant")
        self.yaz(metin)
        t_son = time.monotonic() + zaman_asimi
        while time.monotonic() < t_son:
            ms = self.mesajlar(); cev = [m for m in ms if m.get("role") == "assistant"]
            if len(cev) > n and not cev[-1].get("acik"): return cev[-1].get("content", "")
            if not self.calisiyor(): raise AsistanHatasi("sistem kapandı")
            time.sleep(0.05)
        raise AsistanHatasi(f"{zaman_asimi} s içinde cevap gelmedi")

    # ------------------------------------------------------------------ çıktılar
    def mesajlar(self):
        from .mesajlar import oku
        return oku(os.path.join(self.cikti, "mesajlar.json"))

    def hafiza(self):
        """Hafızanın tamamı (sözlük: dizin, oturumlar, kişilik kayıtları, genel özet). Hafıza kapalıysa None."""
        from . import hafiza as H
        return H.goster(self.hafiza_dizini) if self.hafiza_dizini else None

    def unut(self, kimlik):
        """Hafızadan bir oturumu ya da kaydı sil (kimlik: a.hafiza()'daki id). Dönüş: 'oturum' | 'kayit'; yoksa KeyError."""
        from . import hafiza as H
        if not self.hafiza_dizini: raise AsistanHatasi("hafıza kapalı")
        return H.sil(kimlik, self.hafiza_dizini)

    def oturumlar(self):
        if not os.path.isdir(self.cikti): return []
        return sorted(d for d in os.listdir(self.cikti) if os.path.isfile(os.path.join(self.cikti, d, "events.jsonl")))

    def olaylar(self, tur=None, takip=True, aralik=0.05):
        """events.jsonl satırlarını sırayla verir (bütün oturumlar). takip=True: sistem çalıştıkça yeni satırları bekler, durunca biter.
        tur: yalnız bu olay türleri (ör. {"decision", "play"})."""
        konum = {}
        while True:
            yeni = False
            for o in self.oturumlar():
                yol = os.path.join(self.cikti, o, "events.jsonl")
                with open(yol, encoding="utf-8") as f:
                    f.seek(konum.get(yol, 0))
                    while True:
                        ln = f.readline()
                        if not ln or not ln.endswith("\n"): break             # yarım satır: sonra
                        konum[yol] = f.tell(); yeni = True
                        ev = json.loads(ln)
                        if tur is None or ev.get("type") in tur: yield ev
            if not takip or (not yeni and not self.calisiyor()): return
            if not yeni: time.sleep(aralik)

    def __enter__(self): return self.baslat()
    def __exit__(self, *a): self.durdur()
