"""ulag.zaman_tr: Türkçe zaman ifadesi çözümleyici (sessiz; GPU yok). Şimdi: 2026-12-23 Çarşamba 22:10."""
import datetime as dt, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ulag import zaman_tr as Z

S = dt.datetime(2026, 12, 23, 22, 10)
D = lambda *a: dt.datetime(*a)
VAKALAR = [
    ("yarın sabah yedi buçuk", D(2026, 12, 24, 7, 30), None), ("haftaya pazartesi sabah yedi kırk beş", D(2026, 12, 28, 7, 45), None),
    ("yarın öğlen bir", D(2026, 12, 24, 13, 0), None), ("haftaya pazartesi akşam sekiz", D(2026, 12, 28, 20, 0), None),
    ("perşembe öğlen on iki buçuk", D(2026, 12, 24, 12, 30), None), ("yılbaşı akşamı saat dokuz", D(2026, 12, 31, 21, 0), None),
    ("yarım saat sonra", D(2026, 12, 23, 22, 40), None), ("iki saat sonra", D(2026, 12, 24, 0, 10), None),
    ("kırk beş dakika sonra", D(2026, 12, 23, 22, 55), None), ("cumartesi sabah dokuz", D(2026, 12, 26, 9, 0), None),
    ("sabah beş", D(2026, 12, 24, 5, 0), "alarm"), ("yarın sekize çeyrek var", D(2026, 12, 24, 7, 45), "alarm"),
    ("yarın dokuzu çeyrek geçe", D(2026, 12, 24, 9, 15), "alarm"), ("cuma akşam altı", D(2026, 12, 25, 18, 0), None),
    ("bir de sabah altıya", D(2026, 12, 24, 6, 0), "alarm"), ("25 aralık saat 14:30", D(2026, 12, 25, 14, 30), None),
    ("yarın", D(2026, 12, 24, 0, 0), None), ("cuma sabahı altıyı çeyrek geçeye", D(2026, 12, 25, 6, 15), "alarm"), ("gece on bir", D(2026, 12, 23, 23, 0), None),
]
n = 0
for ifade, bek, tur in VAKALAR:
    r = Z.coz(ifade, S, tur=tur)
    assert r == bek, (ifade, r, bek); n += 1
assert Z.coz("bir şey yap", S) is None; n += 1
assert Z.coz("yarın sabah erken", S, saat_zorunlu=True) is None and Z.coz("yarın", S, saat_zorunlu=True) is None; n += 1
assert Z.coz("yarım saat sonra", S, saat_zorunlu=True) == D(2026, 12, 23, 22, 40); n += 1
for ifade, bek in [("iki dakika otuz saniye", 150), ("on beş dakika", 900), ("yarım saat", 1800), ("bir buçuk saat", 5400),
                   ("kırk beş saniye", 45), ("çeyrek saat", 900), ("90", 90), ("üç dakikalık", 180)]:
    assert Z.sure_coz(ifade) == bek, (ifade, Z.sure_coz(ifade), bek); n += 1
assert Z.sure_coz("biraz") is None; n += 1
assert Z.tarih_mi("yarın") and not Z.tarih_mi("yarın sabah yedi"); n += 1
print(f"test_zaman_tr: {n}/{n} geçti")
