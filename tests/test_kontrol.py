"""S10c: istemcinin denetim soketi ve dinleme kapısı (ses aygıtı gerekmez).  .venv/bin/python tests/test_kontrol.py
Taşıma işletim sisteminin varsayılanı: Linux'ta Unix soketi, Windows'ta yerel TCP + anahtar (S11c; ULAG_SOKET=tcp ile Linux'ta da)."""
import os, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ulag import sistem as SI
SI.anahtar_hazirla(os.environ)
from ulag.client import Kapi, kontrol_sunucu


def gonder(yol, k):
    with SI.baglan(yol, timeout=3) as s:
        s.settimeout(3)
        if SI.tcp_mi(yol):
            s.sendall(f"anahtar {SI.anahtar()}\n".encode()); assert s.recv(64).decode().startswith("tamam")
        s.sendall(k.encode() + b"\n"); return s.recv(256).decode().strip()


def main():
    yol = SI.soket_adresi(os.path.join(tempfile.mkdtemp(), "k.sock")); kapi = Kapi("ac"); bitti = threading.Event(); n = 0
    gelen = []; ek_gelen = []
    def _ek_hata(arg): raise ValueError("bozuk")
    ek = {"isaret": lambda arg: ek_gelen.append(arg) or "123", "olcum": _ek_hata}       # S8: rehberli kayıt aracının ek komutları
    th = threading.Thread(target=kontrol_sunucu, args=(yol, kapi, bitti, lambda m: None, lambda t, k: gelen.append((t, k)) or "yaz", ek), daemon=True)
    th.start()
    for _ in range(50):
        if SI.adres_var(yol): break
        time.sleep(0.02)
    assert gonder(yol, "kapat") == "tamam kapali" and not kapi.acik(); n += 1
    assert gonder(yol, "ac") == "tamam ac" and kapi.acik(); n += 1
    assert gonder(yol, "bas") == "tamam bas" and kapi.acik(); time.sleep(0.8); assert kapi.acik(); n += 1   # basılıyken süre dolmaz
    assert gonder(yol, "birak") == "tamam bas" and not kapi.acik(); n += 1
    assert gonder(yol, "zıpla").startswith("hata"); n += 1
    assert gonder(yol, 'yaz {"text": "yarın hava nasıl?", "kes": false}') == "tamam yaz" and gelen[-1] == ("yarın hava nasıl?", False); n += 1  # S11a
    assert gonder(yol, 'yaz {"text": "dur", "kes": true}') == "tamam yaz" and gelen[-1] == ("dur", True); n += 1
    assert gonder(yol, 'yaz {"text": "  "}').startswith("hata") and gonder(yol, "yaz bozuk").startswith("hata") and len(gelen) == 2; n += 1
    assert gonder(yol, 'isaret {"ad": "k"}') == "tamam 123" and ek_gelen == ['{"ad": "k"}']; n += 1      # S8 ek komut
    assert gonder(yol, "olcum") == "hata olcum: bozuk" and gonder(yol, "cal x").startswith("hata bilinmeyen"); n += 1
    assert gonder(yol, "dur") == "tamam dur"; th.join(2); assert bitti.is_set() and not th.is_alive() and (SI.tcp_mi(yol) or not os.path.exists(yol)); n += 1
    assert [x[1] for x in kapi.log] == ["kapali", "ac", "bas", "bas_birakti"]; n += 1
    print(f"test_kontrol: {n}/{n} geçti ({'TCP' if SI.tcp_mi(yol) else 'Unix soketi'})")


if __name__ == "__main__":
    main()
