"""S10e: seq0 → OpenAI tarzı mesaj listesi. (1) saf ayrıştırıcı, şablon sabitleriyle kurulan metinde; (2) gerçek tokenizer'la
(LlamaBrain vocab_only: yalnız sözlük, GPU gerekmez) token → metin → mesaj gidiş-dönüşü.  .venv/bin/python tests/test_mesajlar.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ulag import ayar as _ayar
if not os.environ.get("ULAG_PAKET") and _ayar.yol("paket"): os.environ["ULAG_PAKET"] = _ayar.yol("paket")   # `ulag kur` paketi (Windows T4)
from ulag import brain as B, mesajlar as M


def gecmis():
    return (B.pre(B.SYS) + "yarın hava nasıl olacak" + "?" + B.POST_HIST + "Yarın parçalı bulutlu." + B.END_HIST
            + f"{B.IM_START}user\n" + "peki ya" + B.POST_HIST + "Hafta sonu" + "…" + B.END_HIST
            + f"{B.IM_START}user\n" + "bir de şunu sor")


BEKLENEN = [{"role": "system", "content": B.SYS}, {"role": "user", "content": "yarın hava nasıl olacak?"},
            {"role": "assistant", "content": "Yarın parçalı bulutlu."}, {"role": "user", "content": "peki ya"},
            {"role": "assistant", "content": "Hafta sonu…"}, {"role": "user", "content": "bir de şunu sor", "acik": True}]


def main():
    n = 0
    assert M.bol(gecmis()) == BEKLENEN, M.bol(gecmis()); n += 1
    assert M.bol(B.pre(B.SYS)) == BEKLENEN[:1], M.bol(B.pre(B.SYS)); n += 1               # boş açık kullanıcı mesajı atılır
    assert M.bol(B.pre(B.SYS) + "x" + B.POST) == BEKLENEN[:1] + [{"role": "user", "content": "x"}]; n += 1   # boş üretim istemi (düşünme bloğu) atılır
    assert M.bol("") == []; n += 1
    b = B.LlamaBrain(vocab_only=True)
    toks = b.tokenize(gecmis())
    assert b.mesajlar(toks) == BEKLENEN, b.mesajlar(toks); n += 1
    print(f"test_mesajlar: {n}/{n} geçti")


if __name__ == "__main__":
    main()
