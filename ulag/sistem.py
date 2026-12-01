"""İşletim sistemi katmanı (S11c, 30 Kas 2026; s11/S11_plan.md): Linux ve Windows farkları tek yerde.

Süreçler arası taşıma (veri yolu, istemci denetim soketi, TTS eklentisi):
  - Linux: Unix soketi (dosya yolu, 0600). Bugünkü davranış; ölçümler bununla yapıldı.
  - Windows (ya da ULAG_SOKET=tcp ile Linux'ta sınama): "tcp:127.0.0.1:<kapı>". Yalnız yerel adres; dosya izni olmadığı için
    bağlanan taraf ilk iletide paylaşılan anahtarı (ULAG_SOKET_ANAHTARI; ulag.run üretir, çocuk süreçlere ortamla geçer) verir.
Süreç grubu, çekirdek sabitleme, /proc: Windows'ta karşılığı olmayanlar sessizce atlanır (ölçüm düzeneği Linux'ta kalır).
P1 modülü: torch ve numpy içe aktarmaz.
"""
import os, secrets, signal, socket, subprocess, sys, time

WINDOWS = os.name == "nt"
TCP_ON = "tcp:"
# Olay saati (ns; süreçler arası ortak). Linux: CLOCK_MONOTONIC (ölçümler bununla). Windows: time.monotonic_ns ~15,6 ms adımlı
# (Windows sınaması Ö9: islem_ms ve geç geri çağırma tanıları hep 16/31/47 ms); perf_counter_ns (QueryPerformanceCounter) sistem
# genelinde ortak ve µs altı. İki saatin başlangıcı farklı: bütün olay zamanları bu tek işlevden alınır.
simdi_ns = time.perf_counter_ns if WINDOWS else time.monotonic_ns


def tcp_kip():
    return WINDOWS or os.environ.get("ULAG_SOKET") == "tcp"


def tcp_mi(adres):
    return isinstance(adres, str) and adres.startswith(TCP_ON)


def tcp_ayir(adres):
    _, h, p = adres.split(":"); return h, int(p)


def bos_kapi():
    """Boş bir yerel TCP kapısı (bağlanıp bırakılır; yerelde yarış penceresi çok küçük)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try: s.bind(("127.0.0.1", 0)); return s.getsockname()[1]
    finally: s.close()


def soket_adresi(unix_yolu):
    """Linux'ta verilen Unix soketi yolu; Windows'ta (ya da ULAG_SOKET=tcp) boş bir yerel TCP kapısı."""
    return f"{TCP_ON}127.0.0.1:{bos_kapi()}" if tcp_kip() else unix_yolu


def gecici_yol(ad):
    """Unix soketi için kısa geçici yol (AF_UNIX en çok 107 bayt)."""
    import tempfile
    return os.path.join("/tmp" if os.path.isdir("/tmp") else tempfile.gettempdir(), ad)


def anahtar():
    return os.environ.get("ULAG_SOKET_ANAHTARI", "")


def anahtar_hazirla(env):
    """ulag.run: çocuk süreçlerin ortamına paylaşılan anahtar (TCP taşımada el sıkışma)."""
    if not env.get("ULAG_SOKET_ANAHTARI"): env["ULAG_SOKET_ANAHTARI"] = secrets.token_hex(16)
    os.environ.setdefault("ULAG_SOKET_ANAHTARI", env["ULAG_SOKET_ANAHTARI"])
    return env


def cocuk_ortami(env):
    """Çocuk süreç ortamı: paylaşılan anahtar + PYTHONUTF8=1. Türkçe Windows'ta varsayılan kod sayfası cp1254; UTF-8 kipi olmadan
    Piper sesinin JSON'u ve Türkçe harfli günlükler yanlış okunur/yazılır (Windows sınaması Ö1, 1 Ara 2026)."""
    env.setdefault("PYTHONUTF8", "1")
    return anahtar_hazirla(env)


def cikti_utf8():
    """Ekran çıktısı boruya yönlendirilince de UTF-8 (Windows'ta borunun kodlaması cp1254; '→' gibi harfler çöküyordu)."""
    for akis in (sys.stdout, sys.stderr):
        try: akis.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError): pass


def uc_mu(akis=None):
    """Akış gerçek bir uçbirim mi? Windows'ta NUL aygıtı (subprocess.DEVNULL) isatty() için True döner; orada konsol kipi sorulur
    (Windows sınaması Ö2)."""
    akis = sys.stdin if akis is None else akis
    try:
        if not akis.isatty(): return False
    except (AttributeError, ValueError, OSError): return False
    if not WINDOWS: return True
    import ctypes, msvcrt
    try: return bool(ctypes.windll.kernel32.GetConsoleMode(msvcrt.get_osfhandle(akis.fileno()), ctypes.byref(ctypes.c_ulong())))
    except (OSError, ValueError): return False


def anahtar_dogru(gelen, beklenen=None):
    """beklenen: sunucunun açılışta sabitlediği anahtar (verilmezse ortamdan)."""
    a = anahtar() if beklenen is None else beklenen
    return bool(a) and isinstance(gelen, str) and secrets.compare_digest(gelen, a)


# ---------------------------------------------------------------- eşzamanlı (iş parçacıklı) soketler: denetim soketi, TTS eklentisi
def dinle(adres, backlog=4):
    if tcp_mi(adres):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if not WINDOWS: s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(tcp_ayir(adres)); s.listen(backlog); return s
    if os.path.exists(adres): os.unlink(adres)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.bind(adres); os.chmod(adres, 0o600); s.listen(backlog); return s


def baglan(adres, timeout=None):
    if tcp_mi(adres):
        s = socket.create_connection(tcp_ayir(adres), timeout=timeout)
    else:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        if timeout is not None: s.settimeout(timeout)
        try: s.connect(adres)
        except OSError: s.close(); raise
    return s


def adres_birak(adres):
    if not tcp_mi(adres):
        try: os.unlink(adres)
        except FileNotFoundError: pass


def adres_var(adres):
    """Dinleyen var mı (Unix: dosya; TCP: bağlanılabiliyor mu)."""
    if not tcp_mi(adres): return os.path.exists(adres)
    try: baglan(adres, timeout=0.2).close(); return True
    except OSError: return False


# ---------------------------------------------------------------- süreçler
def yeni_grup_kw():
    """Popen için: kendi süreç grubunda başlat (durdururken bütün ağacı birlikte kapatmak için)."""
    return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {"start_new_session": True}


def cocuk_grubu_kw(klavye):
    """Asistan'ın ulag.run sürecini başlatırken (Windows Ctrl+C düzeltmesi, 1 Ara 2026).
    Windows'ta HER ZAMAN ayrı süreç grubu: CREATE_NEW_PROCESS_GROUP alt ağaçta Ctrl+C'yi yok saydırır (öznitelik çocuklara geçer), ama konsol
    paylaşılır (klavye ve ekran çalışır). Böylece Ctrl+C yalnız ana sürece gider; ana süreç düzenli kapanışı (denetim soketine 'dur') yönetir.
    Eskiden klavye kipinde grup yoktu: Ctrl+C bütün süreçlere aynı anda gidiyordu, ws_istemci takılıyordu (RAPOR_WINDOWS.md Y1).
    Linux klavye kipinde süreç uçbirimin ön plan grubunda kalır (ayrı grup klavyeyi okuyamazdı); orada Ctrl+C'yi yok sayma ayarı verilir
    (exec'ten geçer, Python yok sayılan SIGINT'e dokunmaz). Böylece iki sistemde de Ctrl+C'yi yalnız ana süreç işler (2 Ara: Linux'ta da
    bütün süreçler aynı anda KeyboardInterrupt alıyor, run.json / client.json yazılmıyordu)."""
    return yeni_grup_kw() if (WINDOWS or not klavye) else {"preexec_fn": _sigint_yoksay}


def _sigint_yoksay():
    signal.signal(signal.SIGINT, signal.SIG_IGN)


def bekle_kesilebilir(p, timeout=None, adim=0.25):
    """Popen.wait, ama Ctrl+C'yi hemen işler: Windows'ta uzun/zaman aşımsız WaitForSingleObject bitene dek KeyboardInterrupt gelmez.
    timeout dolarsa subprocess.TimeoutExpired."""
    son = None if timeout is None else time.monotonic() + timeout
    while True:
        kalan = adim if son is None else max(0.0, min(adim, son - time.monotonic()))
        try: return p.wait(kalan)
        except subprocess.TimeoutExpired:
            if son is not None and time.monotonic() >= son: raise subprocess.TimeoutExpired(p.args, timeout)


def grubu_durdur(p):
    """Süreç ağacına kibar durdurma: Linux'ta gruba SIGTERM; Windows'ta CTRL_BREAK, sonra taskkill /T (ağaç)."""
    if WINDOWS:
        try: p.send_signal(signal.CTRL_BREAK_EVENT)
        except (OSError, ValueError): pass
        try: p.wait(10); return
        except subprocess.TimeoutExpired: pass
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
    else:
        os.killpg(p.pid, signal.SIGTERM)


def cekirdek_sabitle(cpus):
    """Çağıran iş parçacığını / süreci çekirdeklere sabitle (Linux). Karşılığı yoksa False."""
    if not hasattr(os, "sched_setaffinity") or not cpus: return False
    try: os.sched_setaffinity(0, set(cpus)); return True
    except OSError: return False


def cekirdekler():
    return sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else list(range(os.cpu_count() or 1))


def kitaplik_adi(kok):
    """Paylaşılan kitaplık dosya adı: 'llama' → libllama.so (Linux) | llama.dll (Windows)."""
    return f"{kok}.dll" if WINDOWS else f"lib{kok}.so"
