"""S11c: işletim sistemi katmanı (ulag/sistem.py) ve TCP taşıma. GPU ve model gerekmez.  .venv/bin/python tests/test_sistem.py
Linux'ta Unix soketi yolu bugünkü gibi kalır; TCP yolu (Windows'un yolu) burada ULAG_SOKET=tcp karşılığıyla sınanır: veri yolu ve denetim
soketi doğru anahtarla bağlanır, yanlış ya da eksik anahtar reddedilir."""
import asyncio, os, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["ULAG_SOKET_ANAHTARI"] = "dogru-anahtar"
from ulag import sistem as SI, events as E
from ulag.bus import BusServer, BusClient, BusError
from ulag.client import Kapi, kontrol_sunucu


async def bus_dene(adres, anahtar):
    gelen = []
    srv = await BusServer(adres, lambda p, ev: gelen.append((p, ev["type"])), validate=False).start()
    eski = os.environ["ULAG_SOKET_ANAHTARI"]; os.environ["ULAG_SOKET_ANAHTARI"] = anahtar
    try:
        cli = await BusClient(adres, "client", lambda ev: None, validate=False).connect(wait_s=2)
        cli.send(E.make("xrun", {"dir": "in", "count": 1}, src="client")); await cli.flush(); await asyncio.sleep(0.1); await cli.close()
        ok = ("client", "xrun") in gelen
    except BusError: ok = False
    finally:
        os.environ["ULAG_SOKET_ANAHTARI"] = eski; await srv.close()
    return ok


def denetim_dene(adres, satirlar, once_sert=False):
    bitti = threading.Event(); kapi = Kapi("ac")
    th = threading.Thread(target=kontrol_sunucu, args=(adres, kapi, bitti, lambda m: None), daemon=True); th.start()
    for _ in range(100):
        if SI.adres_var(adres): break
        time.sleep(0.02)
    if once_sert:                                   # Windows Ö3: yanlış anahtar + cevabı okumadan sert kapanış (RST)
        import socket, struct
        for _ in range(3):
            k = SI.baglan(adres, timeout=3); k.sendall(b"anahtar yanlis\nac\nac\n")
            k.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)); k.close()
        time.sleep(0.3)
        assert th.is_alive(), "denetim iş parçacığı öldü"
    cevap = []
    with SI.baglan(adres, timeout=3) as s:
        for ln in satirlar: s.sendall(ln.encode() + b"\n"); cevap.append(s.recv(256).decode().strip())
    bitti.set(); th.join(2)
    return cevap


class _SahteSD:
    """Windows'taki sounddevice'ın taklidi (Ö8): 0 MME, 1 WASAPI; aygıt 2/3 MME giriş/çıkış, 9/8 WASAPI giriş/çıkış."""
    class WasapiSettings:
        def __init__(self, auto_convert=False): self.auto_convert = auto_convert
    def __init__(self, wasapi=True): self.wasapi = wasapi
    def query_hostapis(self, i=None):
        h = [{"name": "MME", "default_input_device": 2, "default_output_device": 3}]
        if self.wasapi: h.append({"name": "Windows WASAPI", "default_input_device": 9, "default_output_device": 8})
        return h if i is None else h[i]
    def query_devices(self, d, kind=None):
        return {"hostapi": 1 if d in (8, 9) else 0, "name": f"aygit{d}"}


def aygit_dene():
    from ulag.cihaz import aygit_sec
    sd = _SahteSD()
    d, ek, api = aygit_sec(sd, None, windows=True)
    assert d == (9, 8) and ek.auto_convert and api == "Windows WASAPI", (d, ek, api)      # verilmemiş → WASAPI varsayılanları
    d, ek, api = aygit_sec(sd, 9, windows=True)
    assert d == 9 and ek.auto_convert                                                   # WASAPI aygıtı verilmiş → dönüştürme izni
    d, ek, api = aygit_sec(sd, 2, windows=True)
    assert d == 2 and ek is None and api == "MME"                                       # kullanıcı MME seçtiyse dokunulmaz
    assert aygit_sec(_SahteSD(wasapi=False), None, windows=True)[:2] == (None, None)    # WASAPI yok → eski davranış
    assert aygit_sec(sd, None, windows=False) == (None, None, None)                     # Linux → dokunulmaz
    return True


def main():
    n = 0
    assert SI.tcp_mi("tcp:127.0.0.1:5000") and not SI.tcp_mi("/tmp/x.sock") and SI.tcp_ayir("tcp:127.0.0.1:5000") == ("127.0.0.1", 5000); n += 1
    assert SI.kitaplik_adi("llama") == ("llama.dll" if SI.WINDOWS else "libllama.so"); n += 1
    assert SI.anahtar_dogru("dogru-anahtar") and not SI.anahtar_dogru("yanlis") and not SI.anahtar_dogru(None); n += 1
    tcp = f"tcp:127.0.0.1:{SI.bos_kapi()}"
    assert asyncio.run(bus_dene(tcp, "dogru-anahtar")); n += 1                      # TCP + doğru anahtar
    tcp = f"tcp:127.0.0.1:{SI.bos_kapi()}"
    assert not asyncio.run(bus_dene(tcp, "yanlis")); n += 1                         # TCP + yanlış anahtar reddedilir
    if not SI.WINDOWS:
        unix = os.path.join(tempfile.mkdtemp(), "b.sock")
        assert asyncio.run(bus_dene(unix, "")); n += 1                              # Unix soketi: anahtar gerekmez (dosya izni 0600)
        assert not os.path.exists(unix); n += 1
    tcp = f"tcp:127.0.0.1:{SI.bos_kapi()}"
    assert denetim_dene(tcp, ["anahtar dogru-anahtar", "kapat"]) == ["tamam anahtar", "tamam kapali"]; n += 1
    tcp = f"tcp:127.0.0.1:{SI.bos_kapi()}"
    assert denetim_dene(tcp, ["kapat"]) == ["hata anahtar"]; n += 1                  # anahtarsız komut reddedilir
    tcp = f"tcp:127.0.0.1:{SI.bos_kapi()}"
    assert denetim_dene(tcp, ["anahtar dogru-anahtar", "kapat"], once_sert=True) == ["tamam anahtar", "tamam kapali"]; n += 1
    assert aygit_dene(); n += 1                                                       # Windows aygıt seçimi (sahte sounddevice)
    import subprocess
    r = subprocess.run([sys.executable, "-c", "from ulag import sistem as SI; print(SI.uc_mu())"], stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    assert r.stdout.strip() == "False", r; n += 1                                     # DEVNULL uçbirim sayılmaz (Windows Ö2)
    env = SI.cocuk_ortami({}); assert env["PYTHONUTF8"] == "1" and env["ULAG_SOKET_ANAHTARI"]; n += 1
    print(f"test_sistem: {n}/{n} geçti ({'Windows' if SI.WINDOWS else 'Linux'})")


if __name__ == "__main__":
    main()
