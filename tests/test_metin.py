"""S11a: yazılı girdi (user_text) sıra yöneticisinde. Saf sınama: GPU, model ve ses gerekmez.  .venv/bin/python tests/test_metin.py

Kural (30 Kas kullanıcı kararı): yazı canlı sesli sohbeti kesmez. Kuyruğa girer; sıra boşalınca bekleyen yazılar tek kullanıcı sözü olarak,
söz sonu beklemesi olmadan alınır. kes=true çalan cevabı keser (sonraki tikte söz). Kullanıcının sesli sözü hiçbir zaman kesilmez.
"""
import dataclasses as dc, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ulag import events as E, turn as T

St = T.St
A0 = 160_000


def ev(tip, body, src, a): return E.make(tip, body, src=src, a=a, t=0)
def yazi(metin, a, kes=None): return ev("user_text", {"text": metin, **({} if kes is None else {"kes": kes})}, "client", a)
def tik(a): return ev("tick", {"a_now": a}, "turn", a)


IHLAL = []


def adim(s, e, inv):
    """Bir adım + değişmez denetimi (turn.Inv). Senaryolar durumu elle kurduğu için her adıma o adımın başlangıç durumundan izlenen yeni
    bir Inv verilir (Inv izini ilk çağrıdaki durumdan kurar)."""
    s1, c = T.step(s, e); v = T.Inv(); v(s, e, s1, c)
    if v.viol: IHLAL.append((s.pol.profile, e["type"], dict(v.viol), v.ex[:2]))
    return s1, c


def kararlar(c): return [(x["body"]["kind"], x["body"]["why"][:6]) for x in c if x["type"] == "decision"]
def oplar(c): return [x["body"]["op"] for x in c if x["type"] == "brain_cmd"]


def konus(pol, **kw):
    """Cevap çalıyor: sys 0, metni bitti (son parça gönderildi), seq1 açık."""
    return T.State(pol=pol, st=St.KONUS, turn=1, playing=0, sys_next=1, seq1=True, text_done=True, commit_text=T.T0_USER_OPEN + "merhaba.",
                   o_play=A0, o_seen=A0, gen_n=5, n_chunks=1, chunk_tok=(5,), play_idx=1, after_open=False, **kw)


def main():
    n = 0
    for prof in ("s6", "s5", "t0"):
        pol = T.policy_for(prof); inv = None; s0 = T.State(pol=pol)

        # 1) BOŞTA: hemen söz (aynı adımda take + fork_decode + gen + play), söz sonu beklemesi yok
        s, c = adim(s0, yazi("  Yarın   hava nasıl olacak? ", A0), inv)
        fd = [x for x in c if x["type"] == "brain_cmd" and x["body"]["op"] == "fork_decode"]
        assert s.st == St.KONUS and kararlar(c) == [("take", "metin:")] and oplar(c) == ["fork_decode", "gen"], (prof, c)
        assert fd[0]["body"]["parts"] == ["Yarın hava nasıl olacak", "?", T.T0_POST] and s.turn == 1 and s.txt_q == (), (prof, fd)
        assert any(x["type"] == "play" for x in c) and s.commit_text == "Yarın hava nasıl olacak?"; n += 1

        # 2) Kullanıcı konuşuyor (DİNLE): yazı bekler; kararı verilmemiş SESSİZLİK'te de bekler; karar verilince alınır
        s = dc.replace(s0, st=St.DINLE, vad_on=True, turn=1, after_open=False)
        s, c = adim(s, yazi("not: toplantı üçte", A0), inv)
        assert s.st == St.DINLE and not c and s.txt_q == ("not: toplantı üçte",); n += 1
        s = dc.replace(s, st=St.SESSIZLIK, vad_on=False, a_sil=A0, sil_done=False, cls="C" if prof != "t0" else None)
        s, c = adim(s, tik(A0 + 16 * 200), inv)
        assert s.st == St.SESSIZLIK and not any(x["type"] == "play" for x in c), (prof, c); n += 1
        s = dc.replace(s, sil_done=True)
        s, c = adim(s, tik(A0 + 16 * 3000), inv)
        fd = [x for x in c if x["type"] == "brain_cmd" and x["body"]["op"] == "fork_decode"]
        assert s.st == St.KONUS and fd[0]["body"]["parts"][0] == " not: toplantı üçte" and s.turn == 1, (prof, c); n += 1   # aynı sıraya

        # 3) Asistan konuşurken (kes yok): kesilmez; cevap bitince BOŞTA'da alınır
        s = konus(pol)
        s, c = adim(s, yazi("komut bitti: dosya kaydedildi", A0 + 100), inv)
        assert s.st == St.KONUS and not c and len(s.txt_q) == 1; n += 1
        s, c = adim(s, ev("playback_pos", {"sys": 0, "chunk": 0, "o_played": 0, "dac_t": None, "state": "idle"}, "client", A0 + 200), inv)
        assert s.st == St.BOSTA and oplar(c) == ["commit"] and s.txt_q, (prof, c); n += 1
        s, c = adim(s, tik(A0 + 300), inv)
        assert s.st == St.KONUS and kararlar(c) == [("take", "metin:")] and s.turn == 2, (prof, c); n += 1

        # 4) kes=true: cevap kesilir (cancel + yield + commit duyulan kısım); söz sonraki tikte
        s = konus(pol)
        s, c = adim(s, yazi("dur, başka bir şey soracağım", A0 + 100, kes=True), inv)
        assert s.st == St.BOSTA and [x["type"] for x in c if x["type"] in ("cancel",)] == ["cancel"] and ("yield", "metin:") in kararlar(c)
        assert oplar(c) == ["commit"] and s.txt_q == ("dur, başka bir şey soracağım",); n += 1
        s, c = adim(s, tik(A0 + 200), inv)
        assert s.st == St.KONUS and kararlar(c) == [("take", "metin:")]; n += 1

        # 5) kes=true ama kullanıcı o an sesli: kullanıcının sözü kesilmez, asistan da yazı yüzünden kesilmez (ses kendi kuralıyla)
        s = konus(pol, vad_on=True)
        s, c = adim(s, yazi("acil", A0 + 100, kes=True), inv)
        assert s.st == St.KONUS and not any(x["type"] == "cancel" for x in c) and s.txt_q == ("acil",); n += 1

        # 6) birden çok yazı tek sözde; yalnız noktalama yok sayılır
        s = dc.replace(s0, st=St.DINLE, vad_on=True)
        for m in ("birinci.", "...", "ikinci"): s, c = adim(s, yazi(m, A0), inv)
        assert s.txt_q == ("birinci.", "ikinci"); n += 1
        s = dc.replace(s, st=St.BOSTA, vad_on=False)
        s, c = adim(s, tik(A0 + 50), inv)
        fd = [x for x in c if x["type"] == "brain_cmd" and x["body"]["op"] == "fork_decode"]
        assert fd[0]["body"]["parts"][:2] == ["birinci. ikinci", "."]; n += 1

        # 7) bekleyen bağlam kırpma (G25) önce; yazı sonraki tikte
        s = dc.replace(s0, need_rebuild=True, txt_q=("selam",))
        s, c = adim(s, tik(A0), inv)
        assert oplar(c) == ["rebuild"] and s.st == St.BOSTA and s.txt_q == ("selam",)
        s, c = adim(s, tik(A0 + 160), inv)
        assert s.st == St.KONUS; n += 1

        # 8) durum JSON gidiş-dönüşü (txt_q demet) ve eski kayıt yükseltmesi (txt_q yoksa boş)
        s = dc.replace(s0, txt_q=("a", "b"))
        assert T.State.from_dict(s.to_dict()) == s
        d = s0.to_dict(); d.pop("txt_q"); assert T.upgrade_state_dict(d)["txt_q"] == []; n += 1

        assert not IHLAL, IHLAL[:3]; n += 1

    # 9) kayit ve s0a profilleri yazıyı yok sayar
    for prof in ("kayit", "s0a"):
        s, c = T.step(T.State(pol=T.policy_for(prof)), yazi("merhaba", A0))
        assert not c and s.txt_q == (); n += 1
    print(f"test_metin: {n}/{n} geçti")


if __name__ == "__main__":
    main()
