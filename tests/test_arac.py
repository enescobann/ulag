"""ulag.arac: şablonun araç parçaları transformers apply_chat_template ile birebir; ayrıştırıcı; zaman çözümü (sessiz, GPU yok)."""
import datetime as dt, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ulag import arac as AR
from ulag.brain import SYS_VOICE_V2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
A = json.load(open(os.path.join(ROOT, "tests", "arac_tanimlari.json"), encoding="utf-8"))   # gece ölçümünün 10 araçlık kümesi (data/arac_s9)
n = 0
# 1) sistem istemi + çağrı + sonuç: şablonla birebir
try:
    from transformers import AutoTokenizer
    from ulag import ayar as _ay
    _q = os.environ.get("ULAG_QWEN_HF") or _ay.gelistirme("QWEN_HF")    # Qwen3.5-4B tokenizer dizini (yoksa bu bölüm atlanır)
    if not _q: raise FileNotFoundError("ULAG_QWEN_HF verilmedi")
    tok = AutoTokenizer.from_pretrained(_q)
except Exception as e:                                   # tokenizer yoksa (ör. kurulu paket) bu bölüm atlanır
    tok = None; print("not: tokenizer yok, şablon karşılaştırması atlandı:", repr(e)[:80])
if tok is not None:
    ms = [{"role": "system", "content": SYS_VOICE_V2}, {"role": "user", "content": "yarın yediye alarm kur"},
          {"role": "assistant", "content": "", "tool_calls": [{"type": "function", "function": {"name": "alarm_kur", "arguments": {"zaman": "yarın sabah yedi"}}}]},
          {"role": "tool", "content": json.dumps({"durum": "kuruldu"}, ensure_ascii=False)}]
    hf = tok.apply_chat_template(ms, tools=A, tokenize=False, add_generation_prompt=True, enable_thinking=False)
    biz = (f"{AR.IM_START}system\n{AR.sistem_istemi(SYS_VOICE_V2, A, kurallar=False)}{AR.IM_END}\n"
           f"{AR.IM_START}user\nyarın yediye alarm kur{AR.IM_END}\n"
           f"{AR.IM_START}assistant\n<think>\n\n</think>\n\n{AR.cagri_metni([{'ad': 'alarm_kur', 'arg': {'zaman': 'yarın sabah yedi'}}])}{AR.IM_END}\n"
           + AR.sonuc_sirasi([json.dumps({"durum": "kuruldu"}, ensure_ascii=False)]) + f"{AR.IM_START}assistant\n<think>\n\n</think>\n\n")
    if hf != biz:
        import difflib; print("\n".join(list(difflib.unified_diff(hf.split("\n"), biz.split("\n"), "hf", "biz", lineterm=""))[:30]))
    assert hf == biz; n += 1
    ms2 = [{"role": "system", "content": SYS_VOICE_V2}, {"role": "user", "content": "x"}]
    hf2 = tok.apply_chat_template(ms2, tools=A, tokenize=False, add_generation_prompt=True, enable_thinking=False)
    assert hf2.startswith(f"{AR.IM_START}system\n{AR.sistem_istemi(SYS_VOICE_V2, A, kurallar=False)}{AR.IM_END}\n"); n += 1
# 2) ayrıştırıcı
uret = ("Tamam, kuruyorum.\n\n<tool_call>\n<function=alarm_kur>\n<parameter=zaman>\nyarın sabah yedi buçuk\n</parameter>\n</function>\n</tool_call>\n"
        "<tool_call>\n<function=zamanlayici_kur>\n<parameter=sure_saniye>\n90\n</parameter>\n</function>\n</tool_call>")
c, once = AR.ayristir(uret, A)
assert once == "Tamam, kuruyorum." and c == [{"ad": "alarm_kur", "arg": {"zaman": "yarın sabah yedi buçuk"}}, {"ad": "zamanlayici_kur", "arg": {"sure_saniye": 90}}], c; n += 1
assert AR.ayristir("<tool_call>\n<function=alarm_kur>\n<parameter=zaman>\nyarın", A)[0] == []; n += 1          # kapanmamış çağrı atlanır
assert AR.ayristir("Merhaba!", A) == ([], "Merhaba!"); n += 1
# 3) zaman/süre tanımları ve çözüm
A2, tur = AR.zaman_tanimlari(A)
assert tur[("alarm_kur", "zaman")] == "zaman" and tur[("zamanlayici_kur", "sure_saniye")] == "sure" and tur[("hava_durumu", "tarih")] == "tarih"; n += 1
assert A2[1]["function"]["parameters"]["properties"]["sure_saniye"]["type"] == "string" and A[1]["function"]["parameters"]["properties"]["sure_saniye"]["type"] == "integer"; n += 1
S = dt.datetime(2026, 12, 23, 22, 10)
assert AR.zaman_coz({"ad": "alarm_kur", "arg": {"zaman": "yarın sabah yedi buçuk"}}, tur, S)["arg"]["zaman"] == "2026-12-24T07:30"; n += 1
assert AR.zaman_coz({"ad": "zamanlayici_kur", "arg": {"sure_saniye": "iki dakika otuz saniye"}}, tur, S)["arg"]["sure_saniye"] == 150; n += 1
assert AR.zaman_coz({"ad": "hava_durumu", "arg": {"tarih": "cumartesi"}}, tur, S)["arg"]["tarih"] == "2026-12-26"; n += 1
try: AR.zaman_coz({"ad": "alarm_kur", "arg": {"zaman": "bir ara"}}, tur, S); raise AssertionError("çözülemeyen zaman kabul edildi")
except AR.ZamanCozulemedi: n += 1
# 4) modüler kayıt (23 Ara): işlevden tanım, yürütme, kurallar; ölçülen 10 araçlık kümede istem metni değişmedi
@AR.arac(gelecek=True)
def alarm_kur(zaman: AR.Zaman, etiket: str = ""):
    """Belirtilen zamanda çalacak bir alarm kurar.
        zaman: alarmın çalacağı an
        etiket: alarmın adı"""
    return {"kuruldu": zaman, "etiket": etiket}
@AR.arac(onay=True, kural="Mesajı göndermeden önce kime ne yazılacağını söyle.")
def mesaj_gonder(kisi: str, metin: str): return {"gonderildi": True}
K = AR.AracKaydi([alarm_kur, mesaj_gonder])
t = K.tanimlar()[0]
assert t["function"]["parameters"] == {"type": "object", "properties": {"zaman": {"type": "string", "format": "date-time", "description": "alarmın çalacağı an"},
       "etiket": {"type": "string", "description": "alarmın adı"}}, "required": ["zaman"]} and t["ulag"] == {"yan_etki": "yazma", "zaman": "gelecek", "hiz": "yavas"}, t; n += 1
assert K.yurut({"ad": "alarm_kur", "arg": {"zaman": "yedi buçuk"}}, S) == {"kuruldu": "2026-12-24T07:30", "etiket": ""}; n += 1   # geçmiş saat → yarın
assert "hata" in K.yurut({"ad": "alarm_kur", "arg": {"zaman": "bir ara"}}, S) and "hata" in K.yurut({"ad": "yok", "arg": {}}) \
       and "eksik" in K.yurut({"ad": "mesaj_gonder", "arg": {"kisi": "Ali"}})["hata"]; n += 1
K.sil("alarm_kur"); assert K.adlar() == ["mesaj_gonder"]; K.ekle(A[0]); assert K.yurut({"ad": "alarm_kur", "arg": {"zaman": "yedi"}})["hata"].startswith("bu aracın"); n += 1
km = AR.kurallar_metni(K.tanimlar(), "x")
assert "hatirla aracı" not in km and km.endswith("- Mesajı göndermeden önce kime ne yazılacağını söyle."); n += 1
assert AR.kurallar_metni(A, "x") == AR.ARAC_KURALLARI.format(eylemler="x") and "ulag" not in AR.sistem_istemi("s", K.tanimlar()); n += 1
assert [AR.onay_cevabi_mi(x) for x in ("evet gönder", "hayır yapma", "bilmiyorum", "tamam olur")] == [True, False, None, True]; n += 1
# 5) sıra yöneticisi: çağrı seslendirilmez, yalnız çağrıysa dolgu; araç sonucu şablon biçimiyle
from ulag import turn as TU, mesajlar as MS
assert TU.gorunur("Tamam, kuruyorum.\n\n<tool_call>\n<function=alarm_kur>") == "Tamam, kuruyorum." and TU.gorunur("Merhaba.") == "Merhaba."; n += 1
assert TU._bos_parca("<tool_call>\n…")[0]["text"] == TU.ARAC_DOLGU and TU._bos_parca("")[0]["text"] == "Evet."; n += 1
s0 = TU.initial(profile="s6")
y = '<tool_response>\n{"kuruldu": "x"}\n</tool_response>'
tail, pn, _ = TU._txt_parts(TU.dc.replace(s0, need_open=True), (y,))
assert tail + pn == TU.T0_USER_OPEN + y and pn == "</tool_response>"; n += 1
t = "<|im_start|>system\nS<|im_end|>\n<|im_start|>user\nalarm<|im_end|>\n<|im_start|>assistant\nTamam.\n\n" + AR.cagri_metni([{"ad": "alarm_kur", "arg": {"zaman": "yedi"}}]) + \
    "<|im_end|>\n<|im_start|>user\n" + y + "<|im_end|>\n<|im_start|>assistant\nKurdum.<|im_end|>\n"
m = MS.bol(t)
assert m[2]["content"] == "Tamam." and m[2]["tool_calls"][0]["function"] == {"name": "alarm_kur", "arguments": '{"zaman": "yedi"}'} \
       and m[3] == {"role": "tool", "tool_call_id": m[2]["tool_calls"][0]["id"], "content": '{"kuruldu": "x"}'} and m[4]["content"] == "Kurdum."; n += 1
# 6) hızlı / yavaş araç (23 Ara): yalnız hızlı araç çağrısında dolgu yok (boş ilk parça); işaretsiz araç yavaş
assert TU._bos_parca("<tool_call>\n<function=saat_tarih>\n</function>\n</tool_call>", ("saat_tarih",))[0]["text"] == ""; n += 1
assert TU._bos_parca("<tool_call>\n<function=saat_tarih>\n</function>\n</tool_call>\n<tool_call>\n<function=hava_durumu>", ("saat_tarih",))[0]["text"] == TU.ARAC_DOLGU; n += 1
assert TU.Policy(profile="s6", arac_hizli=["a"]).arac_hizli == ("a",); n += 1


def _saat():
    """Saati verir."""


def _hava(sehir: str):
    """Hava durumu.
        sehir: şehir"""


KH = AR.AracKaydi([AR.arac(hizli=True)(_saat), _hava])
assert [t["ulag"]["hiz"] for t in KH.tanimlar()] == ["hizli", "yavas"], KH.tanimlar(); n += 1
# 7) varsayılan araçlar (23 Ara): gerçek, ağsız olanlar burada sınanır (ağ ve GPU: test_arac_varsayilan)
from ulag import araclar_varsayilan as V
KV = AR.AracKaydi(V.VARSAYILAN)
hz = {t["function"]["name"] for t in KV.tanimlar() if (t.get("ulag") or {}).get("hiz") == "hizli"}
assert hz == {"saat_tarih", "zamanlayici_kur", "zamanlayicilar", "zamanlayici_iptal", "hesapla"}, hz; n += 1
assert KV.yurut({"ad": "hesapla", "arg": {"ifade": "12*37"}})["sonuc"] == 444 and "hata" in KV.yurut({"ad": "hesapla", "arg": {"ifade": "open('x')"}}); n += 1
assert KV.yurut({"ad": "zamanlayici_kur", "arg": {"sure": "iki dakika"}})["sure"] == "2 dakika" and V.ZAMANLAYICI.iptal() == 1; n += 1
# 8) Realtime istemci aracı (23 Ara): Realtime biçimli tanım; yürütücüsüz araç yalnız ws kipinde istemcinin
KR = AR.AracKaydi(V.VARSAYILAN + [{"type": "function", "name": "isik_ac", "description": "Işığı açar",
                                   "parameters": {"type": "object", "properties": {"oda": {"type": "string"}}}}])
assert KR.istemci_mi("isik_ac", True) and not KR.istemci_mi("isik_ac") and not KR.istemci_mi("saat_tarih", True); n += 1
print(f"test_arac: {n}/{n} geçti")
