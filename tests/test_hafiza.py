"""Hafıza M1 (report/mimari/hafiza/PLAN.md §6.1, §6.4): döküm birleştirme (yeniden kurmada düşen sıralar), oturum kaydı, saklama süresi,
silme, dışa aktarma, komut satırı. Sessiz; GPU ve model gerekmez; geçici dizinde.  .venv/bin/python tests/test_hafiza.py"""
import contextlib, io, json, os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ulag import hafiza as H, mesajlar as MS


def m(r, c, acik=False): return dict({"role": r, "content": c}, **({"acik": True} if acik else {}))


def main():
    n = 0
    S = m("system", "sis")
    # 1) birleştirme: düz büyüme, yeniden kurma (önek düşer), açık mesaj alınmaz, tekrar eden sözler
    a = MS.birlestir([], [S, m("user", "a"), m("assistant", "b"), m("user", "c", True)])
    assert a == [m("user", "a"), m("assistant", "b")], a; n += 1
    a = MS.birlestir(a, [S, m("user", "a"), m("assistant", "b"), m("user", "c"), m("assistant", "d")])
    assert [x["content"] for x in a] == list("abcd"), a; n += 1
    a = MS.birlestir(a, [S, m("user", "c"), m("assistant", "d"), m("user", "e"), m("assistant", "f")])      # yeniden kurma
    assert [x["content"] for x in a] == list("abcdef"), a; n += 1
    t = [m("user", "evet"), m("assistant", "tamam"), m("user", "evet"), m("assistant", "tamam")]
    a = MS.birlestir(t, [S, m("user", "evet"), m("assistant", "tamam"), m("user", "evet"), m("assistant", "tamam"), m("user", "x"), m("assistant", "y")])
    assert [x["content"] for x in a] == ["evet", "tamam", "evet", "tamam", "x", "y"], a; n += 1
    assert MS.birlestir(a, []) == a and MS.birlestir(a, [S]) == []; n += 1     # boş görüntü değiştirmez; yalnız sistem = sıfırlama (ısınma)

    with tempfile.TemporaryDirectory() as d:
        # 2) kayıt: kullanıcı konuşmadıysa yok; sistem / açık / boş mesaj atılır
        assert H.kaydet([S, m("assistant", "merhaba")], time.time(), d=d) is None; n += 1
        t0 = time.mktime((2026, 12, 22, 14, 10, 0, 0, 0, -1))
        oid = H.kaydet([S, m("user", "kahveyi şekersiz içerim"), m("assistant", "not ettim"), m("user", "", False), m("user", "x", True)], t0, t0 + 60, d=d)
        assert oid == "20261222-141000" and H.dokum(oid, d) == [m("user", "kahveyi şekersiz içerim"), m("assistant", "not ettim")]; n += 1
        oid2 = H.kaydet([m("user", "a")], t0, d=d); assert oid2 == "20261222-141000-2", oid2; n += 1     # aynı saniye
        h = H.goster(d); assert [o["id"] for o in h["oturumlar"]] == [oid, oid2] and h["oturumlar"][0]["n_mesaj"] == 2; n += 1
        # 3) saklama: 60 günden eski döküm silinir, satır kalır (işaretli)
        assert H.temizle(simdi=t0 + 59 * 86400, d=d) == []; n += 1
        assert H.temizle(simdi=t0 + 61 * 86400, d=d) == [oid, oid2]; n += 1
        h = H.goster(d); assert all(o.get("dokum_silindi") for o in h["oturumlar"]) and not os.listdir(os.path.join(d, "oturumlar")); n += 1
        # 4) silme: oturum, kişilik kaydı, olmayan kimlik, yol kaçışı
        oid3 = H.kaydet([m("user", "b")], time.time(), d=d)
        with open(os.path.join(d, "kisilik.jsonl"), "w", encoding="utf-8") as f: f.write(json.dumps({"id": "h1", "tur": "tercih", "anahtar": "kahve", "deger": "şekersiz"}) + "\n")
        assert H.sil(oid3, d) == "oturum" and H.sil("h1", d) == "kayit"; n += 1
        for k in ("yok", "../../etc", oid3):
            try: H.sil(k, d); raise AssertionError(k)
            except KeyError: pass
        n += 1
        # 5) dışa aktarma ve 'beni unut'
        oid4 = H.kaydet([m("user", "c"), m("assistant", "d")], time.time(), d=d)
        x = os.path.join(d, "..", os.path.basename(d) + "_disa.json"); H.disa_aktar(x, d)
        j = json.load(open(x, encoding="utf-8")); os.remove(x)
        assert j["dokumler"][oid4] == [m("user", "c"), m("assistant", "d")] and len(j["oturumlar"]) == 3; n += 1
        assert H.ilk_bilgilendirme(d) and H.ilk_bilgilendirme(d) is None; n += 1                          # bilgi satırı bir kez
        assert H.hepsini_sil(d) > 0 and H.goster(d)["oturumlar"] == [] and H.ilk_bilgilendirme(d) is None; n += 1
        assert [json.loads(l)["islem"] for l in open(os.path.join(d, "degisiklik.jsonl"), encoding="utf-8")] == ["hepsini_sil"]; n += 1
        # 6) komut satırı (dizin ortamdan)
        os.environ["ULAG_HAFIZA_DIZINI"] = d
        H.kaydet([m("user", "merhaba"), m("assistant", "selam")], t0, d=d)
        o = io.StringIO()
        with contextlib.redirect_stdout(o): rc = H.main(["goster"])
        assert rc == 0 and "20261222-141000" in o.getvalue() and d in o.getvalue(), o.getvalue(); n += 1
        o = io.StringIO()
        with contextlib.redirect_stdout(o): rc = H.main(["goster", "--dokum", "20261222-141000"])
        assert rc == 0 and "sen: merhaba" in o.getvalue(); n += 1
        with contextlib.redirect_stdout(io.StringIO()): assert H.main(["sil", "yok"]) == 1 and H.main(["sil", "--hepsi", "--evet"]) == 0
        assert H.goster(d)["oturumlar"] == []; n += 1
    print(f"test_hafiza: {n}/{n} geçti")


if __name__ == "__main__":
    main()
