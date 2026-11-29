"""ulag/mesajlar.py — S10e (KARARLAR 28 Kas): sohbet geçmişini OpenAI tarzı mesaj listesi olarak vermek.

  [{"role": "system", "content": ...}, {"role": "user", "content": ...}, {"role": "assistant", "content": ...}, ...]

Kaynak beynin seq0'ıdır (MIMARI §3.2): seq0 yalnız kullanıcının KESİN kelimelerini ve asistan cevabının KULLANICININ DUYDUĞU kısmını
taşır (commit: kuyruk + POST_HIST + duyulan token'lar [+ kesme işareti] + END_HIST). Yani bu liste sistemin gerçekten yaşadığı sohbettir;
söylenmeyen hazırlıklar (seq1) ve kesilen cevabın duyulmayan kısmı yoktur. Araya girilip kesilen cevap kesme işaretiyle ("…") biter.
Son mesaj kapanmamışsa (kullanıcı hâlâ konuşuyor ya da sıra açık) "acik": True taşır; OpenAI biçiminde ek alan olarak kalır.

Saf fonksiyon (beyin gerektirmez): bol(seq0 metni). Beyin tarafı: LlamaBrain.mesajlar() (brain.py) ve brain_p3 --mesajlar <yol>.
"""
import json, os, re

IM_START, IM_END = "<|im_start|>", "<|im_end|>"
_THINK = re.compile(r"^<think>.*?</think>\s*", re.S)
ROLLER = ("system", "user", "assistant")


def bol(metin):
    """ChatML metni (Qwen şablonu) → mesaj listesi. Bilinmeyen roller olduğu gibi geçer. Boş açık mesaj (yalnız rol başlığı) atılır."""
    out = []
    for parca in metin.split(IM_START)[1:]:
        bas, _, govde = parca.partition("\n")
        rol = bas.strip(); kapali = IM_END in govde
        icerik = govde.split(IM_END, 1)[0]
        if rol == "assistant": icerik = _THINK.sub("", icerik)
        icerik = icerik.strip()
        if not kapali and not icerik: continue
        m = {"role": rol, "content": icerik}
        if not kapali: m["acik"] = True
        out.append(m)
    return out


def yaz(mesajlar, yol):
    """Anlık görüntüyü atomik yaz (okuyan yarım dosya görmez)."""
    with open(yol + ".tmp", "w", encoding="utf-8") as f: json.dump(mesajlar, f, ensure_ascii=False, indent=1)
    os.replace(yol + ".tmp", yol)


def oku(yol):
    try: return json.load(open(yol, encoding="utf-8"))
    except (OSError, ValueError): return []
