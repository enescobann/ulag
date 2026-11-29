"""S10c: istemcinin denetim soketi ve dinleme kapısı (ses aygıtı gerekmez).  .venv/bin/python tests/test_kontrol.py"""
import os, socket, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ulag.client import Kapi, kontrol_sunucu


def gonder(yol, k):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(3); s.connect(yol); s.sendall(k.encode() + b"\n"); return s.recv(256).decode().strip()


def main():
    yol = os.path.join(tempfile.mkdtemp(), "k.sock"); kapi = Kapi("ac"); bitti = threading.Event(); n = 0
    th = threading.Thread(target=kontrol_sunucu, args=(yol, kapi, bitti, lambda m: None), daemon=True); th.start()
    for _ in range(50):
        if os.path.exists(yol): break
        time.sleep(0.02)
    assert gonder(yol, "kapat") == "tamam kapali" and not kapi.acik(); n += 1
    assert gonder(yol, "ac") == "tamam ac" and kapi.acik(); n += 1
    assert gonder(yol, "bas") == "tamam bas" and kapi.acik(); time.sleep(0.8); assert kapi.acik(); n += 1   # basılıyken süre dolmaz
    assert gonder(yol, "birak") == "tamam bas" and not kapi.acik(); n += 1
    assert gonder(yol, "zıpla").startswith("hata"); n += 1
    assert gonder(yol, "dur") == "tamam dur"; th.join(2); assert bitti.is_set() and not th.is_alive() and not os.path.exists(yol); n += 1
    assert [x[1] for x in kapi.log] == ["kapali", "ac", "bas", "bas_birakti"]; n += 1
    print(f"test_kontrol: {n}/{n} geçti")


if __name__ == "__main__":
    main()
