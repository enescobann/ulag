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
    # 7) M2: çıkarım istemi, uygulama, blok
    with tempfile.TemporaryDirectory() as d:
        t1 = time.mktime((2026, 12, 1, 10, 0, 0, 0, 0, -1)); t2 = time.mktime((2026, 12, 5, 10, 0, 0, 0, 0, -1))
        o1 = H.kaydet([m("user", "Ankara'da yaşıyorum, kahveyi şekersiz içerim"), m("assistant", "Anladım.")], t1, d=d, simdi=t1)
        ist = H.cikarim_istemi(o1, d)
        assert ist[0]["role"] == "system" and "Kullanıcı: Ankara'da yaşıyorum" in ist[1]["content"] and "(yok)" in ist[1]["content"]; n += 1
        say = H.uygula(o1, json.dumps({"kayitlar": [{"islem": "ekle", "id": "", "tur": "tercih", "anahtar": "kahve", "deger": "şekersiz içiyor"},
                                                    {"islem": "ekle", "id": "", "tur": "kisilik", "anahtar": "şehir", "deger": "Ankara'da yaşıyor"},
                                                    {"islem": "guncelle", "id": "h99", "tur": "tercih", "anahtar": "x", "deger": "y"},
                                                    {"islem": "ekle", "id": "", "tur": "tercih", "anahtar": " ", "deger": "boş anahtar"}],
                                       "son_is_ozeti": "Kahve ve şehir konuşuldu.", "genel_ozet": "Ankara'da yaşayan biri."}), d)
        assert say == {"ekle": 2, "guncelle": 0, "sil": 0, "atla": 2}, say; n += 1
        h = H.goster(d); assert [k["id"] for k in h["kisilik"]] == ["h1", "h2"] and h["oturumlar"][0]["ozet"] == "Kahve ve şehir konuşuldu."; n += 1
        assert "[tercih] kahve: şekersiz içiyor" in H.cikarim_istemi(o1, d)[1]["content"]; n += 1          # sonraki çıkarım eski kayıtları görür
        o2 = H.kaydet([m("user", "İzmir'e taşındım. Kahve konusunu unut.")], t2, d=d, simdi=t2)
        assert H.dokum(o2, d) == [] and H.bekleyenler(d) == [o2]; n += 1          # 23 Ara: unutma isteği kapanışta (kaydet) dökümden çıkar
        say = H.uygula(o2, {"kayitlar": [{"islem": "guncelle", "id": "h2", "tur": "kisilik", "anahtar": "şehir", "deger": "İzmir'de yaşıyor"},
                                         {"islem": "sil", "id": "h1", "tur": "tercih", "anahtar": "kahve", "deger": ""},
                                         {"islem": "ekle", "id": "", "tur": "kisilik", "anahtar": "Şehir", "deger": "İzmir"}],
                            "son_is_ozeti": "Taşınma konuşuldu.", "genel_ozet": ""}, d)
        assert say == {"ekle": 0, "guncelle": 2, "sil": 1, "atla": 0}, say; n += 1   # 'ekle' güncellemeye döner (unutma isteği kaydet'te silindi)
        h = H.goster(d); assert h["kisilik"] == [dict(h["kisilik"][0], deger="İzmir")] and h["genel_ozet"] == "Ankara'da yaşayan biri."; n += 1   # boş genel özet eskisini korur
        assert [json.loads(l)["id"] for l in open(os.path.join(d, "onceki", "kisilik.jsonl"), encoding="utf-8")] == ["h1", "h2"]; n += 1   # bir adım geri
        b = H.blok(d, simdi=t2 + 3 * 86400)
        assert b.startswith(H.BLOK_BASLIK) and "Genel: Ankara'da yaşayan biri." in b and "- şehir: İzmir" in b and "kahve" not in b.split("Son oturum")[0], b; n += 1
        assert "Son oturum (3 gün önce, 5 Aralık): Taşınma konuşuldu." in b and "Kahve konusunu unut" not in b and H.dokum(o2, d) == [], b; n += 1
        assert H.blok(os.path.join(d, "bos")) == ""; n += 1
        try: H.uygula(o2, "{bozuk", d); raise AssertionError("bozuk JSON kabul edildi")
        except ValueError: n += 1
    # 8) M2 v3 biçimi (bilgiler + unutulanlar; eşleştirme kodda)
    with tempfile.TemporaryDirectory() as d:
        t1 = time.mktime((2026, 12, 1, 10, 0, 0, 0, 0, -1))
        o1 = H.kaydet([m("user", "x")], t1, d=d, simdi=t1)
        say = H.uygula(o1, {"bilgiler": [{"tur": "tercih", "anahtar": "çorba", "deger": "en sevdiği mercimek çorbası"},
                                         {"tur": "kisi", "anahtar": "ablası", "deger": "Pınar"},
                                         {"tur": "kisilik", "anahtar": "maaş", "deger": "maaşı düşük"}, {"tur": "yok", "anahtar": "a", "deger": "b"}],
                            "unutulanlar": [], "son_is_ozeti": "s", "genel_ozet": "g"}, d)
        assert say == {"ekle": 3, "guncelle": 0, "sil": 0, "atla": 1}, say; n += 1
        say = H.uygula(o1, {"bilgiler": [{"tur": "tercih", "anahtar": "Çorba", "deger": "ezogelin seviyor"},
                                         {"tur": "kisi", "anahtar": "ablası", "deger": "Pınar"},          # değişmemiş: dokunulmaz
                                         {"tur": "is_okul", "anahtar": "iş", "deger": "maaşı hakkında konuştu"}],   # unutulanı içeriyor: atla
                            "unutulanlar": ["maaş", "x"], "son_is_ozeti": "", "genel_ozet": ""}, d)
        h = H.goster(d)
        assert say == {"ekle": 0, "guncelle": 1, "sil": 1, "atla": 1}, say; n += 1
        assert [(k["anahtar"], k["deger"]) for k in h["kisilik"]] == [("çorba", "ezogelin seviyor"), ("ablası", "Pınar")], h["kisilik"]; n += 1
        H.uygula(o1, {"bilgiler": [{"tur": "is_okul", "anahtar": "doçentlik davetlisi", "deger": "başvurusu reddedildi"}], "unutulanlar": [],
                      "son_is_ozeti": "", "genel_ozet": "Akademisyen. Doçentlik başvurusu reddedildi."}, d)
        say = H.uygula(o1, {"bilgiler": [], "unutulanlar": ["Doçentlik başvurusunun reddedilmesi"], "son_is_ozeti": "", "genel_ozet": ""}, d)
        h = H.goster(d)          # kökle eşleşme (v3 hatası: tam ifade anahtarda aranıyordu) + özet cümlesi süzülür
        assert say["sil"] == 1 and "doçent" not in json.dumps(h, ensure_ascii=False).lower() and h["genel_ozet"] == "Akademisyen.", h; n += 1
    with tempfile.TemporaryDirectory() as d:          # unutulan konu dökümden de silinir; ham döküm bütçesi
        t1 = time.mktime((2026, 12, 1, 10, 0, 0, 0, 0, -1)); t2 = time.mktime((2026, 12, 3, 10, 0, 0, 0, 0, -1))
        o1 = H.kaydet([m("user", "Doçentlik başvurum reddedildi."), m("assistant", "Üzüldüm."), m("user", "Kahveyi şekersiz içerim.")], t1, d=d, simdi=t1)
        o2 = H.kaydet([m("user", "Doçentlik başvurusu reddi konusunu unut."), m("assistant", "Tamam.")], t2, d=d, simdi=t2)
        assert [x["content"] for x in H.dokum(o1, d)] == ["Üzüldüm.", "Kahveyi şekersiz içerim."] and H.dokum(o2, d) == []; n += 1   # kapanışta, modelsiz
        say = H.uygula(o2, {"bilgiler": [], "unutulanlar": ["doçentlik başvurusunun reddi"], "son_is_ozeti": "Unutma istendi.", "genel_ozet": ""}, d)
        assert "dokum_sil" not in say and [x["content"] for x in H.dokum(o1, d)] == ["Üzüldüm.", "Kahveyi şekersiz içerim."], (say, H.dokum(o1, d)); n += 1
        b = H.blok(d, simdi=t2 + 86400, ham_butce=500)
        assert "Önceki konuşmalardan" in b and "şekersiz" in b and "doçent" not in b.lower() and "Son oturumun son mesajları" not in b, b; n += 1
    with tempfile.TemporaryDirectory() as d:          # M2 ürüne bağlama (23 Ara): bekleyenler, kilit, blok_hazirla, sistem istemi
        t1 = time.mktime((2026, 12, 1, 10, 0, 0, 0, 0, -1))
        o1 = H.kaydet([m("user", "Ben Ayşe, öğretmenim."), m("assistant", "Merhaba.")], t1, d=d, simdi=t1)
        assert H.bekleyenler(d) == [o1]; n += 1
        H.uygula(o1, {"bilgiler": [{"tur": "is_okul", "anahtar": "meslek", "deger": "öğretmen"}], "unutulanlar": [], "son_is_ozeti": "Tanıştı.",
                      "genel_ozet": "Ayşe, öğretmen."}, d)
        assert H.bekleyenler(d) == [] and not H.cikarim_suruyor(d); n += 1
        with open(os.path.join(d, H.KILIT), "w") as f: f.write(str(os.getpid()))
        assert H.cikarim_suruyor(d); n += 1
        with open(os.path.join(d, H.KILIT), "w") as f: f.write("999999999")
        assert not H.cikarim_suruyor(d); n += 1
        blk, bilgi = H.blok_hazirla(d)
        assert "öğretmen" in blk and bilgi.get("bekleyen") == 0 and "durdurulan_cikarim" not in bilgi, (blk, bilgi); n += 1
        with open(os.path.join(d, H.KILIT), "w") as f: f.write(str(os.getpid()))   # kilitteki pid çıkarım süreci değilse dokunulmaz
        assert H.cikarimi_durdur(d) is None and H.cikarim_suruyor(d); n += 1
        import subprocess
        c = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "ulag", "hafiza", "cikar"])
        with open(os.path.join(d, H.KILIT), "w") as f: f.write(str(c.pid))
        t0 = time.time(); blk, bilgi = H.blok_hazirla(d)                          # açılış beklemez: süren çıkarım durdurulur
        assert bilgi.get("durdurulan_cikarim") == c.pid and c.wait(2) is not None and time.time() - t0 < 2, bilgi; n += 1
        from ulag import server as SV
        nm0, t0_, h0 = SV.sys_prompt()
        by = os.path.join(d, "blok.txt"); open(by, "w", encoding="utf-8").write(blk)
        os.environ["ULAG_HAFIZA_BLOK_YOLU"] = by
        try: nm1, t1_, h1 = SV.sys_prompt()
        finally: del os.environ["ULAG_HAFIZA_BLOK_YOLU"]
        assert nm1 == nm0 + "+hafiza" and t1_ == t0_ + "\n\n" + blk.strip() and h1 != h0 and SV.sys_prompt() == (nm0, t0_, h0); n += 1
        os.environ["ULAG_HAFIZA_BLOK_YOLU"] = by                                  # G25 eşiği için blok olmadan istem
        try: assert SV.sys_prompt(hafiza=False) == (nm0, t0_, h0); n += 1
        finally: del os.environ["ULAG_HAFIZA_BLOK_YOLU"]
    with tempfile.TemporaryDirectory() as d:          # dilbilgisi olmayan eski ara katman (Windows DLL'i): çıkarım yok, unutma var, bekleyen kalmaz
        t1 = time.mktime((2026, 12, 1, 10, 0, 0, 0, 0, -1))
        o1 = H.kaydet([m("user", "Maaşım düşük."), m("assistant", "Anladım."), m("user", "Bunu unut."), m("assistant", "Tamam."),
                       m("user", "Kahveyi şekersiz içerim.")], t1, d=d, simdi=t1)
        from ulag import brain as BR
        assert H.bekleyenler(d) == [o1] and [x["content"] for x in H.dokum(o1, d)] == ["Kahveyi şekersiz içerim."], H.dokum(o1, d); n += 1  # unutma kapanışta, çıkarımsız
        assert H.unutmayi_uygula(o1, d).get("dokum_sil") is None and H.bekleyenler(d) == [o1]; n += 1     # tekrar: silinecek şey yok, bekleyen kalır
        class _Eski: pass
        eski_yukle = BR._load_lib; BR._load_lib = lambda: _Eski()
        try: r = H.cikar_bekleyenler(d)
        finally: BR._load_lib = eski_yukle
        assert r and r[0].get("not") and H.bekleyenler(d) == [] and [x["content"] for x in H.dokum(o1, d)] == ["Kahveyi şekersiz içerim."], (r, H.dokum(o1, d)); n += 1
    from ulag import dilbilgisi as DB                  # JSON şeması → GBNF: bütün zorunlu alanlar sırayla, tür kökü enum
    g = DB.sema_gbnf(H.CIKARIM_SEMASI)
    assert g.startswith("k-bilgiler-oge-tur ::= ") and 'root ::= "{" ws "\\"bilgiler\\""' in g and '"\\"is_okul\\""' in g, g[:300]; n += 1
    print(f"test_hafiza: {n}/{n} geçti")


if __name__ == "__main__":
    main()
