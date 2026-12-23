"""Sıra yöneticisi (MIMARI §4.1–4.6, §4.13): saf step(durum, olay) → (durum', komutlar[]). S0a iskeleti + sahte politika.

Saflık: saat, G/Ç, rastgelelik yok. Zaman yalnız olay alanlarından gelir (vad.a_est, tick.a_now: 16 kHz mikrofon örnek indeksi `a`,
§4.1 "Saat"). Zarfın veri olmayan alanları (t, n, v, sess) kararı etkilemez; 84 bunu t sıfırlanmış ve t kaydırılmış iki ek tekrarla,
85 bulanık testi rastgele t/n ile ve "t değişince çıktı aynı mı" denetimiyle sınar. Durum dondurulmuş dataclass; to_dict/from_dict ile
JSON'a kayıpsız serileşir. Politika parametreleri durumun içinde (Policy).
  Farklı politikayla tekrar (84 --set) yalnız İLK FARKLI KARARA KADAR geçerlidir: ondan sonra kayıttaki tts_chunk, playback_pos, local
  politikaya bağlıdır (§8.2 "R0'ın sınırı"); 84 orada keser ve sonrasını "[yaklaşık] — R1'de yeniden koşulmalı" diye işaretler.
Komut = saf sözlük {type, a, o, turn, seg, sys, body}. Sunucu bunu events.make(..., src='turn') ile zarflar; t, n, v, sess orada
eklenir, step onları görmez. Kayıttan tekrar (84) bu yedi alanı bire bir karşılaştırır (canon()).

Dağıtım: HANDLERS[(durum, anahtar)] → işleyici. Anahtar olay türüdür, dört türde alt türüyle: 'vad.start', 'local.refuse',
'playback_pos.idle', 'link.down' … Arama sırası (durum, anahtar) → (durum, tür) → (None, anahtar) → (None, tür) → _yok (durumu
değiştirmez). D8: her (durum, olay) çifti işlenir, istisna yok. Sonraki aşamalar yalnız tabloya satır ekler, step'e dokunmaz.

S0a sahte politikası ("söz bittikten 700 ms sonra bip", §7 S0a 73). Kayıttaki turn_state.reason kodları:
  G1   BOŞTA + vad.start                 turn++, seg = 0                                                   → DİNLE
  G3   DİNLE + vad.end                   s, a_est'ten sayılır; tutulan/hazırlanan ses yoksa hazırla:
                                         tts_req(sys) + decision{prepare}; sys++ (sys_next)                 → SESSİZLİK
  --   * + tts_chunk(sys = prep)         ready = sys (ses istemcide audio_out(hold) ile bekliyor)
  --   SESSİZLİK + tick, prep var ve a_now − a_prep > tts_ms: decision{reprepare} + yeni tts_req (canlılık: TTS cevap vermedi)
  G6f  SESSİZLİK + tick ∧ s ≥ W_A ∧ ready ∧ VAD sessiz
                                         play(sys, policy, o_target = a_now + o_lead) + decision{take}      → KONUŞ
       Sahte G6' ('f' = sahte): §4.6 G6'nın hedefi KONUŞ-ERKEN; sahte politikada KONUŞ-ERKEN yok (E ve T_stop play.policy'de gider,
       sahte istemci kullanmaz). Gerçek G6 → KONUŞ-ERKEN ve G14 S4'te; kayıtta 'G6' kodu o zamana ayrılır.
  G8   SESSİZLİK + vad.start (play'den önce)  seg+1; dal ve tutulan ses korunur                             → DİNLE
  G8r  KONUŞ + local{refuse, guard} (çalan sys) başlama koruması başlatmadı = sessiz iptal (decision{silent_cancel}); ses korunur,
                                         seg+1                                                               → DİNLE
  G8u  KONUŞ + local{refuse, unknown_sys}  istemci sesi tutmuyor: sessiz iptal; ready düşer, yeni ses hazırlanır (VAD etkinse DİNLE)
                                                                                                             → SESSİZLİK | DİNLE
  G23  KONUŞ + playback_pos{idle} (çalan sys)  çalma bitti                                                  → BOŞTA
  G23u aynı, ama çalma sırasında kullanıcı sesi oldu: yeni sıra (turn++, seg = 0); VAD hâlâ etkinse         → DİNLE
       sustuysa s o vad.end'in a_est'inden, yeni ses hazırlanır                                             → SESSİZLİK
  G23t KONUŞ + tick, çalan sys'ten live_ms boyunca ilerleme yok (a_now − max(o_play, son playback_pos.o) > live_ms):
       canlılık — cancel(sys) + decision{silent_cancel}; sonra G23/G23u ile aynı dallanma                    → BOŞTA | DİNLE | SESSİZLİK
  G24  * + link{peer=client, down} (P2: istemci soketi kapandı) — dal, tutulan ve çalan ses düşer; decision{silent_cancel}
       (bir şey hazırlanmış ya da çalıyorduysa)                                                              → BOŞTA
  KONUŞ + vad.start / vad.end            yalnız kaydedilir (vad_on, a_sil, barge); kısma G15 S6'da.
  KONUŞ + playback_pos{play|duck|pause} (çalan sys)  o_seen = o (canlılık sayacı)
  Diğer bütün çiftler: durum aynı kalır (asr_chunk, ear_flush, probe, brain_out S1–S3'te bağlanır; link.up kayıt içindir).
turn_state.signals.s_ms: o andaki konum max(son tikin a_now, olayın a'sı) − a_sil (vad.end'de a = a_det; eski tikin a_now'ı a_det'ten
geride kaldığı için s'yi küçük yazıyordu — görev E bulgusu).
Saat varsayımı: o (çıkış indeksi) ile a (mikrofon indeksi) S0a/R1'de aynı saat (aynı geri çağırma, D = 0); G6f'nin o_target'ı ve
G23t'nin karşılaştırması buna dayanır. a ↔ o eşlemesinin (48 kHz, ölçülen D) tanımı §2.3'te yok; S0b'de (83) tanımlanır ve sınanır.

Değişmezler (§4.13): Inv sınıfı her step'ten sonra (önceki, olay, sonraki, komutlar) dörtlüsünü denetler; canlı sunucu (fakesys),
84 ve 85 aynı sınıfı kullanır. S0a'da anlamlı olanlar: D1, D4, D6, D7 (S0a'da hiç beyin komutu yok), D8, D9; ayrıca geçiş zinciri
(turn_state.from/to), turn/seg/sys tekdüzeliği, o_target ≥ a_now. Canlılık (KONUŞ'tan çıkış, TTS'nin yeniden istenmesi) 85'in bulanık
testinde ayrıca. S2 (t0 / kayit profilleri): D3, D5 (içerikli cevap kısmı), D7 (tam biçimi) etkin; ayrıntı Inv belgesinde.
Bekleyenler (TODO, aşamasıyla):
  D2 seq0 gölge döküm eşitliği ........................ S1 (beyin ara katmanı) / S3 (birleştirme S4)
  D5'in "Efendim?" kısmı .............................. S5'te s5 profilinde (G6c; canlı sentez, önbellek klibi yok); t0–s4'te sözsüz sıra
                                                          yalnız decision{silent}
  D10 bayrağı kapalı öğrenilmiş parça kararı değiştirmez  S1/91, S9 (mekanizma hazır: 84 --assert-identical)
  D11 append/fork öncesi bağlam bütçesi ................ S1/S7
  D6'nın sınıf eşiği (W_sınıf): s5 profilinde (Inv'in kendi sınıf izi); öteki profillerde tek eşik W_A. G27 s5'te yalnız sayım + a_sil
  düzeltmesi (D6 katı: VAD etkinken play yok; PLAN s5 §1).

Sınıf kuralı (§4.5; S2 ilk adımı, 12 Kasım 2026 kullanıcı kararı "koruma bandı δ 0,1", MVP): cls_of(pol, …) saf işlevdir ve A şartını
P_son_p ≥ θ_son + δ olarak uygular (θ_son 0,5 kalır; δ varsayılan 0,1 → A şartı P_son_p ≥ 0,6). θ_son ve δ Policy'nin alanlarıdır;
Policy durumun içinde olduğu için session.json'daki state0 / state_final'a (oturum başlığına) yazılır. Sahte politika (G6f) sınıf
KULLANMAZ: S0a kayıtlarında sınıf kararı yoktur, sınıfları S5'in G-satırları bu işlevle bağlar. Eski kayıtlarda (θ_son / δ alanı yok)
kaydın politikası θ_son 0,5, δ 0'dır (LEGACY_POL). Bunu yalnız KAYIT OKUYAN yükleyici (84) açıkça upgrade_state_dict ile kurar.
State.from_dict yükseltme yapmaz (13 Kasım düzeltmesi, inceleme B5): sözlükte olmayan politika alanı Policy varsayılanını alır (δ 0,1,
güvenli taraf); böylece eksik bir durum / politika sözlüğü koruma bandını sessizce kapatamaz.

S2 (13 Kasım 2026, çekirdek ajanı; PLAN §2.0, §2.2): profiller. Policy.profile satır tablosunu seçer: 's0a' (varsayılan; eski kayıtlar ve
sahte bip — yukarıdaki satırlar aynen), 't0' (yarı çift yönlü taban, MIMARI §7 S2) ve 'kayit' (sinyal kaydı, §2.0 d; sistem söz almaz).
policy_for(profil, **alanlar) profilin varsayılanlarını verir (t0 / kayit: W_A = W_B = W_C = 600, o_lead 0; t0 live_ms 4.000 [tahmin]).
T0 ve kayit satırları (turn_state.reason kodları):
  G0   * + link{client, up}              yeni oturum: dal ve konuşma alanları sıfır (turn / seg / sys_next sürer, tekdüzelik); seq1 açıksa
                                         önce drop(seq1); brain_cmd rebuild(text = pre(pol.sys_text)); after_open = doğru  → BOŞTA
  G1   BOŞTA + vad.start                 turn++, seg = 0                                                   → DİNLE
  G2   BOŞTA / DİNLE / SESSİZLİK + asr_chunk  indeksi ≥ k_seq0 olan tam kelimeler → tek brain_cmd append(seq0); sıranın ilk kelimesinde
                                         USER_OPEN öneki (need_open), aksi hâlde sıranın içinde baştaki boşluk (76 _append)
                                         KONUŞ'ta (§2.0 f) seq0'a yazılmaz: kuyruğun ötesindeki kelimeler w_drop'a sayılır; w_hi ilerler
  G3   DİNLE + vad.end                   s, a_est'ten; hazırlık yok; son flush silinir                       → SESSİZLİK
  G4f  SESSİZLİK + ear_flush{boundary}   (zarf a ≥ a_sil: bu sessizliğin flush'ı) son flush saklanır (k, kelimeler, noktalama)
  G8   SESSİZLİK + vad.start             seg + 1, son flush silinir                                         → DİNLE
  G6t  SESSİZLİK + tick ∧ s ≥ W_A ∧ VAD sessiz ∧ bu sessizlikte karar yok ∧ flush var ∧ sırada ≥1 kelime
                                         decision{take}; brain_cmd fork_decode(parts = [kuyruk_np, nokta (yoksa "."), POST]) (76
                                         _prepare / _check_t0; kuyruk = son flush'ın indeksi ≥ k_seq0 kelimeleri); brain_cmd gen(first_tok,
                                         new); play(sys, policy, o_target = a_now + o_lead) — taahhüt = play (PLAN §1.2)  → KONUŞ
  G6∅  aynı, sırada 0 kelime              decision{silent} (D5); bu sessizlikte bir kez                        aynı
       aynı, s ≥ flush_wait_ms ve flush yok  decision{silent, "flush yok"} (bir kez; şüphedeysen sus)          aynı
  GP   KONUŞ + brain_out(gen, çalan sys) brain_out.text birikir; tts.Chunker(ch1, ch2, ch3) ile DURUMSUZ yeniden kesim (biriken metin baştan
                                         kesilir), yalnız yeni parçalar için tts_req(sys, chunk, text, last); EOG (brain_out.eog; alan
                                         yoksa n_tok < istenen) ya da max_reply token → son parça işaretli (metin boşsa 76'nın "Evet."i;
                                         son parçalar zaten gitmişse boş metinli son-işareti tts_req); pompa: parça − çalınan < ahead ise
                                         gen(min(speak_tok, kalan), new = yanlış) (76 _pump); ilk parça henüz kesilmediyse ve more_tok > 0
                                         ise gen(min(more_tok, kalan)) (akışlı ilk parça; t0'da first_tok = more_tok = 1; duzeltme_s2 B1)
       KONUŞ + playback_pos{play|duck|pause}  o_seen, play_idx = çalan parça; pompa
  G23  KONUŞ + playback_pos{idle} (çalan sys, son parça gitti)  brain_cmd commit(kuyruk + nokta, heard = bütün token); k_seq0
                                         ilerletilir (kuyruk ve w_hi); need_open; çalma sırasında kullanıcı sesi olduysa yeni sıra
                                         (G23u: VAD etkinse DİNLE, sustuysa SESSİZLİK, hazırlıksız)          → BOŞTA | DİNLE | SESSİZLİK
                                         G23u → SESSİZLİK'te (konus_kalan; bütünleştirme 13 Kas) yeni vad.start'a kadar asr_chunk / flush'ın
                                         kesinleştirdiği kelimeler KONUŞ'ta söylenmiştir (kulak son kelimeyi sistem konuşurken 'partial'
                                         tutar): seq0'a ve karar kuyruğuna girmez, w_drop'a sayılır, k_seq0 ilerler → G6∅ (§2.0 f)
  G23t KONUŞ + tick, canlılık (S0a'daki ölçüt)  ┐ iptal yolu: cancel(sys) + decision{silent_cancel} + commit(kuyruk + nokta,
  G8u/G8r KONUŞ + local{refuse} (çalan sys)     │ heard = tamamı çalınmış parçaların token'ı)
  G23e KONUŞ + brain_out ERR (çalan sys; first_tok 'ERR…')  ┘ aynı yol                              → BOŞTA | DİNLE | SESSİZLİK
  G24  * + link{client, down}            seq1 açıksa drop(seq1); çalan / dal varsa decision{silent_cancel}    → BOŞTA
  G25  BOŞTA + tick ∧ seq1 yok ∧ commit'in brain_out'unda n_ctx_used > rebuild_at   brain_cmd rebuild (metinsiz; P3 kendi geçmişinden)
       * + brain_out{emergency}          decision{rebuild, "G26 acil (P3)"} (kayıt)
  G6s  kayit: SESSİZLİK + ear_flush{boundary} (bu sessizliğin) ∧ sırada ≥1 kelime  brain_cmd fork_decode(aynı parçalar) ve AYNI adımda
                                         brain_cmd drop(seq1) (P3 sırayla yürütür; D3; sonraki append drop'tan sonra); söz alma yok
  T0'da başlama koruması istemcide kapalıdır (PLAN §2.0 a ⚠ sözü kesme işareti: kullanıcı karar ile ses arasında dönse de sistem üstüne
  konuşur; MIMARI §8.3'ün T0 tanımı). Sıra yöneticisi bunu bilmez; play'i her profilde aynı kurar.
Şablon sabitleri (T0_POST, T0_USER_OPEN, t0_pre) ulag.brain'in POST / USER_OPEN / pre'siyle aynıdır (85 'chunker' bölümü sınar); burada
kopya olmalarının nedeni turn.py'nin beyin modülünü (ctypes) içe aktarmaması. Parçalayıcı ulag.tts.Chunker'dır; davranışı tts.MD_STARS'a
bağlıdır (S2 varsayılanı açık). T0 kayıtlarının 84 tekrarı ULAG_S1_KIPI=1 ile koşulmamalı (yeniden kesim farklı olur).
Durum alanları JSON'a kayıpsız: to_dict demetleri listeye çevirir, from_dict geri çevirir (84'ün state_final karşılaştırması liste ister).
Eski kayıtlarda olmayan S2 alanları upgrade_state_dict'te varsayılanlarıyla dolar (S0a kodunda hiç kullanılmadıkları için kayıt anı
değerleri varsayılandır; profile = 's0a').
"""
import dataclasses as dc, json, re
from enum import Enum
from . import events as E
from .tts import Chunker                           # T0 parçalayıcısı (GP); turn yalnız sınıfı kullanır (saf, belirlenimci)

SR = 16000
MS = SR // 1000                                    # 16 örnek = 1 ms


class St(str, Enum):
    BOSTA = "BOSTA"; DINLE = "DINLE"; SESSIZLIK = "SESSIZLIK"; KONUS_ERKEN = "KONUS_ERKEN"; KONUS = "KONUS"
    KISIK = "KISIK"; DURAKLADI_ERKEN = "DURAKLADI_ERKEN"; DURAKLADI_GEC = "DURAKLADI_GEC"


assert tuple(s.value for s in St) == E.STATES     # turn_state.from/to şeması bu adları ister


PROFILES = ("s0a", "t0", "kayit", "s3", "s4", "s5", "s6")


@dc.dataclass(frozen=True)
class Policy:
    """Eşikler ms, o_lead örnek. S0a: tek eşik W_A (sahte politika); W_B/W_C, sınıflar S5'te.
    live_ms / tts_ms: canlılık süreleri [tahmin]: KONUŞ'ta çalan sys'ten bu kadar ilerleme (playback_pos) gelmezse G23t; hazırlanan
    sesin tts_chunk'ı bu kadar gelmezse yeniden istenir. Sahte bip 100 ms, konum bildirimi 50 ms'de bir."""
    W_A: int = 700; W_B: int = 700; W_C: int = 700
    E: int = 1500; T_stop: int = 400; duck_db: float = -12.0; ramp_ms: int = 10
    o_lead: int = 1024                             # play.o_target = a_now + o_lead (taşıma payı, 64 ms; §7 S0a 73)
    live_ms: int = 1000; tts_ms: int = 3000
    # §4.5 sınıf A şartı P_son_p ≥ theta_son + delta (cls_of). delta = koruma bandı (S1-D kararı, MVP): aynı metin GPU'da geliş biçimine
    # göre biraz farklı P_son_p verdiği için eşiğin hemen üstündeki noktalar güvenli tarafa (B, +200 ms) itilir. thr()'a GİRMEZ:
    # turn_state.thr şeması (§2.3) değişmez; politika session.json state0'da kayıtlıdır.
    theta_son: float = 0.5; delta: float = 0.1
    # S2 (PLAN §2.2): satır tablosunu seçen profil ve T0 / kayit parametreleri. s0a profili bunların hiçbirini okumaz.
    profile: str = "s0a"
    sys_text: str = ""                             # G0: rebuild(text = pre(sys_text)); 87 SYS_VOICE_V2'yi verir
    max_reply: int = 160; first_tok: int = 6; speak_tok: int = 8; ahead: int = 3     # 76: MAX_REPLY, FIRST_TOK, SPEAK_TOK, pompa 3
    # Akışlı ilk parça (duzeltme_s2, 13 Kasım; inceleme B1): ilk parça henüz kesilmemişken pompanın gen boyu. 0 = kapalı (eski davranış:
    # speak_tok; bu alanı taşımayan kayıtlar böyle tekrarlanır). t0 profilinde 1 (first_tok da 1): sıra yöneticisi her token'ın brain_out'unu
    # görür ve ilk parçayı 76'nın brain_tok beslemesiyle aynı tanecikte keser (MIMARI §5.2 terim 8 "2 kelime"; §4.1 girdi listesi değişmez).
    more_tok: int = 0
    rebuild_at: int = 2000                         # G25 (§4.11 madde 6)
    flush_wait_ms: int = 3000                      # T0: bu kadar sessizlikte flush yoksa decision{silent} (FLUSH_MAX_MS)
    ch1: int = 2; ch2: int = 8; ch3: int = 15      # parçalama 2/8/15 (S1-D kararı; tts.Chunker(first, second, rest))
    max_replay: int = 2                            # S4 (18 Kas; 20 Kas kullanıcı onayı "Evet"): aynı sırada G13a ile en çok bu kadar baştan
                                                   # çalma; sonra cevap düşer, sistem kullanıcı yeniden konuşana dek susar (yankı döngüsü koruması)
    merge_punct: bool = False                      # tts.Chunker(merge_punct): yalnız noktalama parçası komşuya katılır (kullanıcı kararı bekliyor)
    # S5 (21 Kas; report/mimari/s5/PLAN.md §1): sınıf kuralı parametreleri. Yalnız s5 profili okur; öteki profillerde varsayılanda kalır.
    filler_ms: int = 250                           # dolgu biti: ear_flush.voiced_no_token_ms ≥ bu (§4.3 adım 2) [başlangıç]
    filler_g10a_ms: int = 200                      # G10a: dal varken kelimesiz bölütün sesli süresi ≥ bu → sınıf C (decision{filler_upgrade})
    clarify_ms: int = 600                          # D5 istisnası: 0 kelimeli sırada sesli süre ≥ bu → bir kez "Efendim?"
    g10_seg_ms: int = 700                          # G10a / G10b: bölüt bu kadar ms içinde bitmiş olmalı
    g10b_ext_ms: int = 300                         # G10b: kısa öksürük / tıkta s en çok bu kadar uzar (sıfırlanmaz)
    noise_ms: int = 2000                           # G27: token'sız bu kadar süren VAD etkinliği gürültü sayılır (yalnız sayım + a_sil)
    a_off: bool = False                            # A = B yedeği (§7 S5 'Yedek'): A sınıfı kapalı
    veto_weak_C: bool = True                       # zayıf veto (CONT'un VETO_STRONG dışı kalanı) da C; False → yalnız A'yı engeller (B)
    morph_on: bool = True                          # biçimbilim vetosu (MORPH) açık
    prosody_on: bool = False                       # prozodi biti: UYGULANMADI (91 kapısı cevapsız); açılması hata verir
    bc_ladder: bool = False                        # geri bildirim merdiveni / G7: UYGULANMADI (§9.4 soru 2c cevapsız); açılması hata verir
    # S6 (22 Kas; report/mimari/s6/PLAN.md §2): araya girme. Yalnız s6 profili okur.
    g16_wait_ms: int = 300                         # G16: KISIK'ta bölüt bitti, vad_end flush'ı bu kadar gelmezse eldeki kelimelerle karar
    g19_ms: int = 2000                             # G19: bu kadar kısık ve karar yok → unduck
    g20_ms: int = 700                              # G20 / G21: DURAKLADI-GEÇ'te ses bu kadar ms'yi aşarsa iptal (G21), içinde bittiyse devam adayı
    g22_ms: int = 600                              # G22: ses bitti, bu kadar ms içinde kelime yok → resume
    cut_mark: str = "…"                            # G21: kesilen cevabın duyulan önekinden sonra bağlama yazılan işaret (§4.11 madde 5)
    # S9 (23 Ara, kullanıcı: "Hızlı ve yavaş araç farkı ayrılsın"): hızlı araç adları. Cevap yalnız bu araçların çağrısıysa dolgu
    # ("Bir saniye.") söylenmez: boş parça çalınıp hemen commit edilir, sonuç cevabı gecikmesiz gelir. Öteki (yavaş / işaretsiz) araçlar dolgulu.
    arac_hizli: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, "arac_hizli", tuple(self.arac_hizli or ()))     # JSON'dan liste gelir (session.json)
        if self.profile not in PROFILES: raise ValueError(f"bilinmeyen profil {self.profile!r} {PROFILES}")
        if self.prosody_on or self.bc_ladder:      # sessizce yok sayılan bayrak olmasın (S5: ikisi de uygulanmadı)
            raise ValueError("prosody_on / bc_ladder S5'te uygulanmadı (PLAN §1: bayraklar kapalı)")

    def a_threshold(self):
        """A şartının P_son_p eşiği: θ_son + δ (9 ondalığa yuvarlanır: 0,5 + 0,1 kayan noktada tam 0,6 olsun)."""
        return round(self.theta_son + self.delta, 9)

    def play_policy(self):
        return {"E_ms": self.E, "T_stop_ms": self.T_stop, "duck_db": self.duck_db, "ramp_ms": self.ramp_ms}

    def thr(self):
        return {"W_A": self.W_A, "W_B": self.W_B, "W_C": self.W_C, "E": self.E, "T_stop": self.T_stop}


@dc.dataclass(frozen=True)
class State:
    pol: Policy = dc.field(default_factory=Policy)
    st: St = St.BOSTA
    turn: int = 0                  # kullanıcı sırası no (G1'de artar; birleştirmede değişmez)
    seg: int = 0                   # sıra içindeki VAD bölütü no
    a_now: int | None = None       # son tikin a_now'ı
    vad_on: bool = False           # istemci VAD'ı konuşmada mı (son vad olayı start)
    a_sil: int | None = None       # sessizlik başı = vad.end a_est (s = a_now − a_sil)
    sys_next: int = 0              # sonraki sistem sözcesi no
    prep: int | None = None        # tts_req gönderilmiş, sesi henüz gelmemiş sys
    a_prep: int | None = None      # o tts_req'in a'sı (TTS canlılığı)
    ready: int | None = None       # sesi hazır sys (istemcide hold ile bekliyor)
    playing: int | None = None     # play gönderilmiş sys
    o_play: int | None = None      # onun o_target'ı
    o_seen: int | None = None      # çalan sys için son playback_pos.o (KONUŞ canlılığı)
    barge: bool = False            # çalma sırasında kullanıcı sesi oldu (G23u)
    n: int = 0                     # işlenen olay sayısı
    # ---- S2: T0 / kayit alanları (s0a profili okumaz, hep varsayılanda kalır)
    k_seq0: int = 0                # seq0'a yazılmış son kelime indeksi + 1 (76 seq0_n)
    need_open: bool = False        # sonraki append USER_OPEN ile başlar (commit'ten sonra)
    after_open: bool = True        # seq0 USER_OPEN'la (ya da pre ile) bitiyor: sıranın ilk append'i boşluksuz
    turn_words: int = 0            # bu kullanıcı sırasında seq0'a yazılmış kelime sayısı (commit'te sıfırlanır)
    w_hi: int = 0                  # görülen en büyük kelime indeksi + 1 (asr_chunk.words_final)
    w_drop: int = 0                # KONUŞ'ta gelip seq0'a yazılmayan kelime sayısı (oturum toplamı; §2.0 f)
    fl_k: int | None = None        # bu sessizliğin son flush'ı (G4f): k, zarf a, kelimeler ((i, w), …), noktalama
    fl_a: int | None = None
    fl_words: tuple = ()
    fl_punct: str | None = None
    sil_done: bool = False         # bu sessizlikte T0 kararı verildi (take ya da silent)
    seq1: bool = False             # beyinde seq1 açık (fork_decode gönderildi, drop / commit henüz yok)
    tail_max: int | None = None    # kararın kuyruğundaki en büyük kelime indeksi
    commit_text: str | None = None # G23 commit metni (kuyruk_np + nokta)
    gen_inflight: bool = False     # cevabı bekleyen gen var
    gen_max: int = 0               # o gen'in max_tok'u (EOG yedek kuralı)
    gen_n: int = 0                 # çözülen cevap token'ı (EOG hariç) = commit heard
    text: str = ""                 # biriken cevap metni (brain_out.text)
    n_chunks: int = 0              # gönderilen tts_req sayısı
    chunk_tok: tuple = ()          # parça başına o parçayla biten token sayısı (iptal yolunda heard)
    text_done: bool = False        # EOG ya da max_reply: son parça gönderildi
    play_idx: int = 0              # çalan parça (playback_pos.chunk)
    need_rebuild: bool = False     # G25: commit'ten sonra n_ctx_used > rebuild_at
    n_ctx: int = 0                 # son brain_out.n_ctx_used
    # ---- S3: spekülatif hazırlık (MIMARI §7 S3, §4.3; s3 profili; öteki profiller okumaz, varsayılanda kalır)
    br: int | None = None          # hazırlanan dal (sys): fork_decode + ilk parça + Piper, play'den ÖNCE (karar anı = ilk sınır flush'ı)
    br_a: int | None = None        # dalın kurulduğu a (hazırlık canlılığı: tts_ms içinde hazır olmazsa yeniden hazırlık)
    br_tail: tuple = ()            # dalın kuyruğu ((i, w), …): G5 (sonraki sınır) ve G9 (ana akış) karşılaştırması
    w_hold: tuple = ()             # dal varken ana akışın kesinleştirdiği ve kuyrukla uyuşan, seq0'a YAZILMAYAN kelimeler ((i, w), …)
    # ---- S4: erken pencere (s4 profili)
    e_until: int | None = None     # KONUŞ-ERKEN'in bittiği a (o_play + E; duraklamada uzar)
    pause_a: int | None = None     # istemcinin erken duraklattığı an (local.a)
    o_from: int | None = None      # duraklatılan cevabın pcm konumu (resume)
    tail_ws: tuple = ()            # take anındaki kuyruk ((i, w), …): G12 birleştirmesi, G13a'da dal geri kurulur
    replay_pend: bool = False      # G13a: korunan cevap sonraki G6e'de decision{replay} ile baştan çalınır
    gb_n: int = 0                  # erken pencerede GB sözlüğünden gelen kelime sayısı (G12'yi tetiklemez)
    replay_n: int = 0              # bu kullanıcı sırasında G13a sayısı (max_replay koruması; G1 / G12'de sıfırlanır)
    konus_kalan: bool = False      # G23u → SESSİZLİK (bütünleştirme 13 Kas): yeni vad.start'a kadar kesinleşen kelimeler KONUŞ'ta söylendi
                                   # (kulak son kelimeyi sistem konuşurken 'partial' tutar, ilk flush'ta kesinleştirir); §2.0 f: seq0'a yok
    # ---- S5: sınıf kuralı (s5 profili; öteki profiller okumaz, varsayılanda kalır)
    cls: str | None = None         # şu anki sınıf ('bos' | 'A' | 'B' | 'C'); None = bu sırada henüz sınıflanmadı (G6'da B sayılır)
    cls_tail: tuple = ()           # sınıfın hesaplandığı kuyruk ((i, normal kelime), …): aynı kuyrukta sınıf yalnız yükselir
    cls_sig: tuple = ()            # son sınıflamanın bitleri (punct, veto, morph, filler) — yalnız turn_state.signals için
    p_son_np: float | None = None  # şu anki dalın fork_decode brain_out'u (dal değişince None: yeni dalın değeri gelene dek yalnız B / C)
    p_son_p: float | None = None
    c_latch: int | None = None     # tut biti mandalı: None = yok; sayı = mandalın ufku (bilinen en büyük kelime indeksi). İndeksi bundan büyük
                                   # bir kelime gelene (ya da yeni sıraya) dek sınıf C kalır
    last_w: str | None = None      # bu sırada kullanıcının son kelimesi (kuyruk boşken veto / biçimbilim buna bakar)
    a_sil_g8: int | None = None    # bölüt SESSİZLİK'ten (G8) başladıysa önceki a_sil (G10b / G27 düzeltmesi); G1 / G12 / G8g bölütünde None
    w_hi_g8: int = 0               # bölüt başındaki w_hi (G10: "yeni kelime yok")
    seg_a0: int | None = None      # bölüt başı (vad.start a_est; G10'un ≤700 ms şartı)
    last_tok_a: int | None = None  # token ya da kelime taşıyan son asr_chunk'ın a'sı (G27: "token üretmeden")
    turn_voiced: int = 0           # bu sıradaki sesli süre toplamı ms (vad.end voiced_ms; G27 gürültüsü hariç)
    clarify_sys: int | None = None # "Efendim?" klibinin sys'i (istendi ya da çalıyor); çalma bitince / iptalde None
    clarify_block: bool = False    # bu sözsüz akışta "Efendim?" bir kez kullanıldı; yeni kelimeye dek yenisi yok (D5)
    # ---- S6: araya girme (s6 profili; öteki profiller okumaz, varsayılanda kalır)
    duck_a: int | None = None      # istemcinin kıstığı an (local{duck}.a); G19 süresi buradan
    b_lo: int = 0                  # araya girme kelimelerinin alt indeksi (kısma anında max(k_seq0, kuyruk + 1, w_hi))
    b_words: tuple = ()            # KISIK / DURAKLADI-GEÇ'te gelen kullanıcı kelimeleri ((i, w), …); seq0'a yalnız G21'den sonra yazılır
    bseg_a0: int | None = None     # araya girme bölütünün başı (vad.start a_est ya da duck.a)
    bseg_end: int | None = None    # o bölütün sonu (vad.end a_est); None = ses sürüyor
    b_flushed: bool = False        # bu bölüt sonunun vad_end flush'ı işlendi
    uv_a: int | None = None        # son vad.start a_est (s6 defteri; KONUŞ-ERKEN'de yankı koruması: bu çalmada kullanıcı sesi oldu mu)
    dt_sys: int | None = None      # defter v1 (23 Kas): dt_ch'nin sys'i (son tts_chunk{chunk 0})
    dt_ch: tuple = ()              # parça başına (örnek sayısı, ((kelime, bitiş örneği), …)) — tts_chunk.words (TTS'in orantılı zamanı)
    dt_pos: tuple | None = None    # (sys, öğe içi çalınan örnek, a) — son playback_pos.o_item
    # ---- S11a: yazılı girdi (30 Kas; bütün söz alan profiller)
    txt_q: tuple = ()              # bekleyen yazılı sözler (metin, …): sıra boşalınca tek kullanıcı sözü olarak beklemesiz söz alınır

    def to_dict(self):
        d = _jsonable(dc.asdict(self)); d["st"] = self.st.value; return d

    @classmethod
    def from_dict(cls, d):
        """Yükseltme YAPMAZ: eksik politika alanı Policy varsayılanını alır (δ 0,1); bilinmeyen alan hata verir. Eski kayıt (δ alanından
        önce) için önce upgrade_state_dict (84 öyle yapar). Demet alanları (fl_words, chunk_tok) listeden demete çevrilir."""
        d = dict(d); d["pol"] = Policy(**d["pol"]); d["st"] = St(d["st"])
        for k in TUPLE_FIELDS:
            if k in d: d[k] = _tuplify(d[k])
        return cls(**d)

    def s_smp(self, a_now=None):
        """Sessizlik süresi (örnek); sessizlik yoksa None."""
        a_now = self.a_now if a_now is None else a_now
        return None if self.a_sil is None or a_now is None else a_now - self.a_sil


TUPLE_FIELDS = ("fl_words", "chunk_tok", "br_tail", "w_hold", "tail_ws", "cls_tail", "cls_sig", "b_words", "dt_ch", "dt_pos", "txt_q")


def _jsonable(x):
    """Demetler → liste (iç içe): to_dict çıktısı JSON'dan okunmuş kayıtla bire bir eşit olsun."""
    if isinstance(x, dict): return {k: _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)): return [_jsonable(v) for v in x]
    return x


def _tuplify(x):
    return tuple(_tuplify(v) for v in x) if isinstance(x, (list, tuple)) else x


def initial(**pol):
    return State(pol=Policy(**pol))


PROFILE_DEFAULTS = {"s0a": {}, "t0": dict(W_A=600, W_B=600, W_C=600, o_lead=0, live_ms=4000, first_tok=1, more_tok=1),
                    "kayit": dict(W_A=600, W_B=600, W_C=600, o_lead=0),
                    "s3": dict(W_A=600, W_B=600, W_C=600, o_lead=0, live_ms=4000, first_tok=1, more_tok=1),
                    "s4": dict(W_A=600, W_B=600, W_C=600, o_lead=0, live_ms=4000, first_tok=1, more_tok=1),
                    # S5: kullanıcının temkinli varsayılanı A 1000 / B 1200 / C 1500 (11 Kas kararı; kendiliğinden değiştirilmez)
                    "s5": dict(W_A=1000, W_B=1200, W_C=1500, o_lead=0, live_ms=4000, first_tok=1, more_tok=1),
                    "s6": dict(W_A=1000, W_B=1200, W_C=1500, o_lead=0, live_ms=4000, first_tok=1, more_tok=1)}     # S6 = s5 + araya girme


def policy_for(profile, **kw):
    """Profilin varsayılanlarıyla Policy (açık verilen alan önceliklidir). t0: W 600 (MIMARI §7 S2), o_lead 0 (bekleyen play sesi gelince
    sıradaki blokta başlar), live_ms 4.000 [tahmin: istemcinin play_wait_ms'i 3.000 + pay; ilk parça gelmeden canlılık iptali olmasın]."""
    return Policy(profile=profile, **{**PROFILE_DEFAULTS[profile], **kw})


# Politika alanı eklendiğinde eski kayıtların KAYDEDİLDİKLERİ değer (alan yokken davranış buydu). S2 ilk adımı: θ_son / δ eklendi;
# δ'dan önceki kayıtlarda bant yoktu (δ = 0). Yeni alanın varsayılanı (Policy) yalnız yeni oturumlar içindir.
LEGACY_POL = {"theta_son": 0.5, "delta": 0.0}
_S2_POL_FIELDS = ("profile", "sys_text", "max_reply", "first_tok", "speak_tok", "ahead", "rebuild_at", "flush_wait_ms", "ch1", "ch2", "ch3",
                  "merge_punct", "more_tok",
                  "filler_ms", "filler_g10a_ms", "clarify_ms", "g10_seg_ms", "g10b_ext_ms", "noise_ms", "a_off", "veto_weak_C", "morph_on",
                  "prosody_on", "bc_ladder",                                                                  # S5 (21 Kas)
                  "g16_wait_ms", "g19_ms", "g20_ms", "g22_ms", "cut_mark")                                    # S6 (22 Kas)
_S2_STATE_FIELDS = ("k_seq0", "need_open", "after_open", "turn_words", "w_hi", "w_drop", "fl_k", "fl_a", "fl_words", "fl_punct", "sil_done",
                    "seq1", "tail_max", "commit_text", "gen_inflight", "gen_max", "gen_n", "text", "n_chunks", "chunk_tok", "text_done",
                    "play_idx", "need_rebuild", "n_ctx", "konus_kalan",
                    "br", "br_a", "br_tail", "w_hold",             # S3 (18 Kas): dal alanları; eski kayıtlarda hep varsayılan
                    "e_until", "pause_a", "o_from", "tail_ws", "replay_pend", "gb_n", "replay_n",   # S4 (18 Kas)
                    "cls", "cls_tail", "cls_sig", "p_son_np", "p_son_p", "c_latch", "last_w", "a_sil_g8", "w_hi_g8", "seg_a0", "last_tok_a",
                    "turn_voiced", "clarify_sys", "clarify_block",                                    # S5 (21 Kas)
                    "duck_a", "b_lo", "b_words", "bseg_a0", "bseg_end", "b_flushed", "uv_a",          # S6 (22 Kas)
                    "dt_sys", "dt_ch", "dt_pos",                                                     # S6 defter v1 (23 Kas)
                    "txt_q")                                                                          # S11a yazılı girdi (30 Kas)
POL_S2 = {k: getattr(Policy(), k) for k in _S2_POL_FIELDS}
STATE_S2 = {k: _jsonable(getattr(State(), k)) for k in _S2_STATE_FIELDS}
assert set(_S2_POL_FIELDS) <= {f.name for f in dc.fields(Policy)} and set(_S2_STATE_FIELDS) <= {f.name for f in dc.fields(State)}


def is_legacy_pol(pol):
    """Kayıttaki politika sözlüğü S2'den (θ_son / δ alanlarından) önceki kodla mı yazıldı? Ölçüt: LEGACY_POL alanlarının HİÇBİRİ yok.
    Bugünkü kod (to_dict) hepsini yazar; bir kısmı eksik sözlük eski kayıt sayılmaz (yükseltilmez, from_dict varsayılanı alır)."""
    return not any(k in (pol or {}) for k in LEGACY_POL)


def upgrade_state_dict(d):
    """Kayıttaki durum sözlüğünü (session.json state0 / state_final) bugünkü Policy alanlarına tamamlar. YALNIZ eski kayıtta
    (is_legacy_pol): eksik alanlar LEGACY_POL'deki kayıt anı değeriyle dolar (δ 0). Diğer sözlükler aynen döner. Var olan alanlara
    dokunulmaz; kopya döner (girdiyi değiştirmez). Yalnız kayıt okuyan yükleyici çağırır (84: state0 ve state_final); from_dict çağırmaz.
    S2 (çekirdek): S2'de eklenen politika alanları (POL_S2: profile 's0a', T0 parametreleri) ve durum alanları (STATE_S2) kayıtta yoksa
    varsayılanlarıyla dolar. Kayıt anı değeri budur: o kod bu alanları hiç okumuyordu (s0a), tekrarda da varsayılanda kalırlar."""
    d = dict(d); pol = dict(d.get("pol") or {})
    if is_legacy_pol(pol):
        for k, v in LEGACY_POL.items(): pol.setdefault(k, v)
    for k, v in POL_S2.items(): pol.setdefault(k, v)
    d["pol"] = pol
    for k, v in STATE_S2.items(): d.setdefault(k, v)
    return d


def cls_of(pol, n_words, punct, p_son_p, veto=False, morph=False, filler=False, hold=False, gate_ok=True):
    """§4.5 sınıf kuralı (karar anında, flush metniyle). Saf; 'bos' | 'A' | 'B' | 'C'.
      bos: bu sırada 0 kelime.
      C  : veto ∨ biçimbilim ∨ dolgu ∨ prozodi-tut.
      A  : nokta ∧ ¬(C bitleri) ∧ P_son_p ≥ θ_son + δ (pol.a_threshold()) ∧ gate_ok (S1/91 simetrik kapısını geçen ek sinyal; yoksa True).
      B  : geri kalan: nokta yok ∨ P_son_p < θ_son + δ ∨ P_son_p bilinmiyor (None: beyin hatası → güvenli taraf) ∨ ¬gate_ok.
    punct: flush metni cümle sonu noktalamasıyla bitiyor mu (bool). Eşik sınırı dahil: P_son_p = θ_son + δ → A."""
    if not n_words: return "bos"
    if veto or morph or filler or hold: return "C"
    if punct and p_son_p is not None and p_son_p >= pol.a_threshold() and gate_ok: return "A"
    return "B"


# ---------------------------------------------------------------- komutlar
def _cmd(s, type, body, a=None, o=None, sys=None):
    return {"type": type, "a": a, "o": o, "turn": s.turn, "seg": s.seg, "sys": sys, "body": body}


def _ts(s0, s1, reason, a, sig_extra=None):
    """turn_state (§2.3, her geçişte). S0a'da sınıf sinyalleri yok (None); s_ms sessizlik varsa, o anki konumdan:
    max(son tikin a_now, olayın a'sı) − a_sil. T0'ın G6t'si n_words ve punct'ı da yazar (sig_extra; sınıf S5'te)."""
    pos = max([x for x in (s1.a_now, a) if x is not None], default=None)
    sm = s1.s_smp(pos) if pos is not None else None
    sig = {k: None for k in ("s_ms", "cls", "p_son_np", "p_son_p", "punct", "veto", "morph", "filler", "probe", "n_words")}
    sig["s_ms"] = None if sm is None else sm / MS
    if sig_extra: sig.update(sig_extra)
    return _cmd(s1, "turn_state", {"from": s0.st.value, "to": s1.st.value, "reason": reason, "signals": sig, "thr": s1.pol.thr()}, a=a)


def _go(s0, s1, reason, a, cmds=(), sig_extra=None):
    """Geçiş: durum değiştiyse turn_state ekle."""
    out = list(cmds)
    if s1.st != s0.st: out.append(_ts(s0, s1, reason, a, sig_extra))
    return s1, out


def _prepare(s, a, kind="prepare", why="sahte: bip"):
    """Sahte hazırlık: önceden üretilmiş bip için tts_req (sahte TTS hemen tts_chunk + audio_out(hold) döndürür)."""
    k = s.sys_next; s = dc.replace(s, prep=k, a_prep=a, sys_next=k + 1)
    return s, [_cmd(s, "decision", {"kind": kind, "why": why}, a=a, sys=k),
               _cmd(s, "tts_req", {"sys": k, "chunk": 0, "text": "<bip>"}, a=a, sys=k)]


_IDLE = dict(prep=None, a_prep=None, ready=None, playing=None, o_play=None, o_seen=None, barge=False)


# ---------------------------------------------------------------- işleyiciler (s, ev) → (s', komutlar)
def _yok(s, ev):
    return s, []


def _tick(s, ev):
    return dc.replace(s, a_now=ev["body"]["a_now"]), []


def _vad_flag(s, ev):
    """Durum değiştirmeyen vad: yalnız VAD bayrağı (tekrarlanan start, BOŞTA'da end …)."""
    return dc.replace(s, vad_on=ev["body"]["ev"] == "start"), []


def _g1(s, ev):                                    # BOŞTA + vad.start
    s1 = dc.replace(s, st=St.DINLE, turn=s.turn + 1, seg=0, vad_on=True, a_sil=None, barge=False)
    return _go(s, s1, "G1", ev["a"])


def _g3(s, ev):                                    # DİNLE + vad.end
    s1 = dc.replace(s, st=St.SESSIZLIK, vad_on=False, a_sil=ev["body"]["a_est"]); cmds = []
    if s1.ready is None and s1.prep is None: s1, cmds = _prepare(s1, ev["a"])
    return _go(s, s1, "G3", ev["a"], cmds)


def _g8(s, ev):                                    # SESSİZLİK + vad.start (play'den önce)
    s1 = dc.replace(s, st=St.DINLE, seg=s.seg + 1, vad_on=True, a_sil=None)
    return _go(s, s1, "G8", ev["a"])


def _tts_chunk(s, ev):
    k = ev["body"]["sys"]
    if k != s.prep: return s, []                    # bayat ya da bilinmeyen sys
    return dc.replace(s, prep=None, a_prep=None, ready=k), []


def _g6(s, ev):                                    # SESSİZLİK + tick
    a_now = ev["body"]["a_now"]; s = dc.replace(s, a_now=a_now); cmds = []
    if s.prep is not None and (s.a_prep is None or a_now - s.a_prep > s.pol.tts_ms * MS):     # TTS canlılığı
        s, cmds = _prepare(dc.replace(s, prep=None), a_now, "reprepare", f"canlılık: sys {s.prep} için tts_chunk {s.pol.tts_ms} ms gelmedi")
    sm = s.s_smp()
    if s.ready is None or s.vad_on or sm is None or sm * 1000 < s.pol.W_A * SR: return s, cmds
    k = s.ready; o_t = a_now + s.pol.o_lead
    s1 = dc.replace(s, st=St.KONUS, playing=k, o_play=o_t, o_seen=None, ready=None, barge=False)
    cmds += [_cmd(s1, "decision", {"kind": "take", "why": f"s={sm} örnek ≥ W_A={s.pol.W_A} ms"}, a=a_now, sys=k),
             _cmd(s1, "play", {"sys": k, "policy": s.pol.play_policy(), "o_target": o_t}, a=a_now, o=o_t, sys=k)]
    return _go(s, s1, "G6f", a_now, cmds)


def _konus_vad(s, ev):                             # KONUŞ + vad.*: kaydet (G15 KISIK S6'da)
    b = ev["body"]
    if b["ev"] == "start": return dc.replace(s, vad_on=True, barge=True), []
    return dc.replace(s, vad_on=False, a_sil=b["a_est"] if s.barge else s.a_sil), []


def _konus_pos(s, ev):                             # KONUŞ + playback_pos{play|duck|pause}: canlılık sayacı
    if s.playing is None or ev["body"]["sys"] != s.playing: return s, []
    return dc.replace(s, o_seen=ev["body"]["o_played"]), []


def _g8r(s, ev):                                   # KONUŞ + local{refuse}
    b = ev["body"]
    if s.playing is None or b["sys"] != s.playing: return s, []
    k = s.playing; why = f"local.refuse/{b['reason']}"
    if b["reason"] == "unknown_sys":               # istemci sesi tutmuyor: aynı sys'i yeniden çalmak boşuna, yeniden hazırla
        base = dc.replace(s, **_IDLE)
        if s.vad_on:
            s1 = dc.replace(base, st=St.DINLE, seg=s.seg + 1, a_sil=None)
            return _go(s, s1, "G8u", ev["a"], [_cmd(s1, "decision", {"kind": "silent_cancel", "why": why}, a=ev["a"], sys=k)])
        s1 = dc.replace(base, st=St.SESSIZLIK); d = _cmd(s1, "decision", {"kind": "silent_cancel", "why": why}, a=ev["a"], sys=k)
        s1, cmds = _prepare(s1, ev["a"])
        return _go(s, s1, "G8u", ev["a"], [d] + cmds)
    s1 = dc.replace(s, st=St.DINLE, seg=s.seg + 1, ready=k, playing=None, o_play=None, o_seen=None, barge=False, a_sil=None)
    return _go(s, s1, "G8r", ev["a"], [_cmd(s1, "decision", {"kind": "silent_cancel", "why": why}, a=ev["a"], sys=k)])


def _after_play(s, a, reason, extra=()):
    """Çalma bitti (G23, G23u) ya da canlılıkla bırakıldı (G23t): BOŞTA, ya da araya girme olduysa yeni sıra.
    extra: [(tür, body, sys)] — yeni durumun turn/seg'iyle kurulur (zarf değişmezi)."""
    base = dc.replace(s, **_IDLE); r2 = reason if reason != "G23" else "G23u"
    mk = lambda s1: [_cmd(s1, t, b, a=a, sys=k) for t, b, k in extra]      # noqa: E731
    if not s.barge:
        s1 = dc.replace(base, st=St.BOSTA, a_sil=None); return _go(s, s1, reason, a, mk(s1))
    nt = dc.replace(base, turn=s.turn + 1, seg=0)
    if s.vad_on:
        s1 = dc.replace(nt, st=St.DINLE, a_sil=None); return _go(s, s1, r2, a, mk(s1))
    s1 = dc.replace(nt, st=St.SESSIZLIK); s1, c2 = _prepare(s1, a)
    return _go(s, s1, r2, a, mk(s1) + c2)


def _g23(s, ev):                                   # KONUŞ + playback_pos{idle}
    if s.playing is None or ev["body"]["sys"] != s.playing: return s, []
    return _after_play(s, ev["a"], "G23")


def _g23t(s, ev):                                  # KONUŞ + tick: canlılık
    a_now = ev["body"]["a_now"]; s = dc.replace(s, a_now=a_now)
    last = max([x for x in (s.o_play, s.o_seen) if x is not None], default=None)
    if s.playing is not None and last is not None and a_now - last <= s.pol.live_ms * MS: return s, []
    k = s.playing; why = f"canlılık: sys {k} için {s.pol.live_ms} ms playback_pos yok (son o={last})"
    extra = [] if k is None else [("cancel", {"sys": k, "reason": "canlılık"}, k), ("decision", {"kind": "silent_cancel", "why": why}, k)]
    return _after_play(s, a_now, "G23t", extra)


def _g24(s, ev):                                   # * + link{down}: istemci gitti
    b = ev["body"]
    if b["peer"] != "client" or b["state"] != "down": return s, []
    k = next((x for x in (s.playing, s.ready, s.prep) if x is not None), None)
    s1 = dc.replace(s, **_IDLE, st=St.BOSTA, vad_on=False, a_sil=None)
    cmds = [] if k is None else [_cmd(s1, "decision", {"kind": "silent_cancel", "why": f"G24: istemci bağlantısı koptu ({b['reason']})"},
                                      a=ev["a"], sys=k)]
    return _go(s, s1, "G24", ev["a"], cmds)


# ================================================================ S2: T0 ve kayit profilleri (PLAN §2.0, §2.2)
T0_POST = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"     # = ulag.brain.POST (enable_thinking=False üretim istemi)
T0_USER_OPEN = "<|im_start|>user\n"                                          # = ulag.brain.USER_OPEN


def t0_pre(sys_text):
    """= ulag.brain.pre(sys_text): sistem istemi + açık kullanıcı sırası (seq0'ın oturum başı içeriği, G0)."""
    return f"<|im_start|>system\n{sys_text}<|im_end|>\n<|im_start|>user\n"


def _strip_p(w):
    """76 strip_p: sondaki alfasayısal olmayanları ayır → (gövde, noktalama)."""
    k = len(w)
    while k > 0 and not w[k - 1].isalnum(): k -= 1
    return w[:k], w[k:]


def _bc(op, seq, **kw):
    """brain_cmd gövdesi (76 Driver.cmd biçimi): n_tok = gen'de max_tok, değilse 0; logit_pos None."""
    return {"op": op, "seq": seq, "n_tok": kw.get("max_tok", 0) if op == "gen" else 0, "logit_pos": None, **kw}


ARAC_AC, ARAC_YANIT = "<tool_call>", "<tool_response>"          # S9 (arac/PLAN §3): tek belirteç; araçsız istemde model üretmez
ARAC_DOLGU = "Bir saniye."                                         # cevap yalnız araç çağrısıysa söylenen (D5: içerikli sıra)


def gorunur(text):
    """Seslendirilecek kısım: <tool_call>'dan öncesi (çağrı gövdesi seslendirilmez; commit'te geçmişe girer). Araçsız metin aynen."""
    i = text.find(ARAC_AC)
    return text if i < 0 else text[:i].rstrip()


_FN = re.compile(r"<function=([^>\s]+)>")


def _bos_parca(text, hizli=()):
    """Metin boş bittiyse tek parça: araç çağrısı varsa ARAC_DOLGU (bütün çağrılar hızlı araçsa boş parça: dolgu yok), yoksa "Evet."."""
    if ARAC_AC in text:
        ad = _FN.findall(text)
        if ad and all(x in hizli for x in ad): return [{"chunk": 0, "text": "", "n_words": 0, "last": True, "why": "arac_hizli"}]
        return [{"chunk": 0, "text": ARAC_DOLGU, "n_words": 2, "last": True, "why": "arac"}]
    return [{"chunk": 0, "text": "Evet.", "n_words": 1, "last": True, "why": "empty"}]


def recut(text, pol, final=False):
    """Durumsuz yeniden kesim (PLAN §2.0 b): biriken metin tts.Chunker ile baştan kesilir. final: EOG / max_reply (feed + finish).
    Artımlı Chunker.feed'le aynı parçaları verdiği 85 'chunker' bölümünde S1 cevaplarında token token sınanır."""
    kw = {"merge_punct": True} if pol.merge_punct else {}             # seçenek kapalıyken eski imzayla (S1 kipi Chunker'ı da çalışsın)
    c = Chunker(first=pol.ch1, second=pol.ch2, rest=pol.ch3, **kw); out = c.feed(text)
    return out + c.finish() if final else out


def chunker_cfg():
    """Yeniden kesimi etkileyen ulag.tts modül ayarları (ortamdan, yüklenirken okunur). T0 kayıtlarının session.json'ına 'chunker' olarak
    yazılırsa 84 tekrarda aynı ayarı denetler (farklıysa oturum hatası)."""
    from . import tts as TT
    return {"md_stars": bool(getattr(TT, "MD_STARS", None)), "norm_v0": bool(getattr(TT, "NORM_V0", None)), "s1_kipi": bool(getattr(TT, "S1_KIPI", None))}


def _t0_tail(s):
    """Kararın kuyruğu: son flush'ın indeksi ≥ k_seq0 kelimeleri (76 _check_t0: seq0'a yazılmış ana akış kelimeleri hariç)."""
    return [(int(i), w) for i, w in s.fl_words if int(i) >= s.k_seq0]


def _t0_parts(s, ws):
    """76 _prepare: son kelimenin noktalaması ayrılır; kuyruk_np sıranın başındaysa USER_OPEN, sıranın içindeyse baştaki boşlukla.
    Döner (kuyruk_np, nokta, kuyruktaki kelime sayısı). nokta = flush noktalaması ya da son kelimeninki; .?! ile bitmiyorsa "."."""
    words = [w for _, w in ws]; punct = s.fl_punct or ""
    if words:
        last, p2 = _strip_p(words[-1]); words = words[:-1] + ([last] if last else []); punct = punct or p2
    if words: tail_np = (T0_USER_OPEN if s.need_open else ("" if s.after_open else " ")) + " ".join(words)
    else: tail_np = ""
    pn = punct if punct and punct[-1] in ".?!" else "."
    return tail_np, pn, len(words)


def _sil_reset(**kw):
    """Yeni sessizlik / konuşma bölütü: son flush ve karar bayrağı silinir (konus_kalan da: yeni bölüt KONUŞ'tan kalma değil)."""
    return dict(fl_k=None, fl_a=None, fl_words=(), fl_punct=None, sil_done=False, konus_kalan=False, **kw)


_REPLY0 = dict(playing=None, o_play=None, o_seen=None, tail_max=None, commit_text=None, gen_inflight=False, gen_max=0, gen_n=0, text="",
               n_chunks=0, chunk_tok=(), text_done=False, play_idx=0)


def _t0_g0(s, ev):                                 # * + link{client, up}: yeni oturum
    b = ev["body"]
    if b["peer"] != "client" or b["state"] != "up": return s, []
    keep = {k: getattr(s, k) for k in ("pol", "turn", "seg", "sys_next", "n")}
    s1 = State(**keep, st=St.BOSTA)
    cmds = [_cmd(s1, "brain_cmd", _bc("drop", 1), a=ev["a"])] if s.seq1 else []
    cmds.append(_cmd(s1, "brain_cmd", _bc("rebuild", 0, text=t0_pre(s.pol.sys_text)), a=ev["a"]))
    return _go(s, s1, "G0", ev["a"], cmds)


def _t0_g1(s, ev):                                 # BOŞTA + vad.start
    # turn_words = 0: yeni kullanıcı sırası (tanım gereği; duzeltme_s2, 85 fuzz_t0 D5). Olağan akışta BOŞTA'da zaten 0'dır (G0, G23 ve iptal
    # yolu _t0_after sıfırlar); yalnız G24 (link down) eski sıranın sayısını bırakıyordu ve link up (G0) gelmeden gelen bir vad.start'ta
    # yeni sıra, cevabı iptal edilmiş eski sıranın kelimeleriyle söz alabiliyordu (Inv D5). Kayıtlı oturumların son durumu değişmez.
    s1 = dc.replace(s, st=St.DINLE, turn=s.turn + 1, seg=0, vad_on=True, a_sil=None, barge=False, turn_words=0, replay_n=0, **_sil_reset())
    return _go(s, s1, "G1", ev["a"])


def _t0_g3(s, ev):                                 # DİNLE + vad.end: hazırlık yok
    s1 = dc.replace(s, st=St.SESSIZLIK, vad_on=False, a_sil=ev["body"]["a_est"], **_sil_reset())
    return _go(s, s1, "G3", ev["a"])


def _t0_g8(s, ev):                                 # SESSİZLİK + vad.start
    s1 = dc.replace(s, st=St.DINLE, seg=s.seg + 1, vad_on=True, a_sil=None, **_sil_reset())
    return _go(s, s1, "G8", ev["a"])


def _t0_g2(s, ev):                                 # * + asr_chunk: tam kelimeler seq0'a (KONUŞ'ta yazılmaz)
    wf = sorted({int(i): w for i, w in reversed(ev["body"]["words_final"])}.items())    # indeks başına ilk geliş
    hi0 = s.w_hi; s = dc.replace(s, w_hi=max([s.w_hi] + [i + 1 for i, _ in wf]))
    if s.st == St.KONUS:                           # §2.0 f: kuyruğun ötesindeki yeni kelimeler sayılır, yazılmaz
        lo = max(s.k_seq0, hi0, -1 if s.tail_max is None else s.tail_max + 1)
        n = sum(1 for i, _ in wf if i >= lo)
        return (dc.replace(s, w_drop=s.w_drop + n) if n else s), []
    if s.konus_kalan and s.st != St.KONUS:         # G23u → SESSİZLİK, yeni vad.start yok: KONUŞ'ta söylenmiş kelime (§2.0 f); yazılmaz
        n = sum(1 for i, _ in wf if i >= max(s.k_seq0, hi0))
        k1 = max(s.k_seq0, s.w_hi)
        return (dc.replace(s, w_drop=s.w_drop + n, k_seq0=k1) if (n or k1 != s.k_seq0) else s), []
    pend = [(i, w) for i, w in wf if i >= s.k_seq0]
    if not pend: return s, []
    txt = " ".join(w for _, w in pend)
    if s.need_open: txt = T0_USER_OPEN + txt
    elif not s.after_open: txt = " " + txt
    s1 = dc.replace(s, need_open=False, after_open=False, turn_words=s.turn_words + len(pend), k_seq0=pend[-1][0] + 1)
    return s1, [_cmd(s1, "brain_cmd", _bc("append", 0, text=txt), a=ev["a"])]


def _t0_g4f(s, ev):                                # SESSİZLİK + ear_flush{boundary}: bu sessizliğin son flush'ı saklanır
    b = ev["body"]
    if b["kind"] not in ("boundary", "mid") or s.a_sil is None or ev["a"] is None or ev["a"] < s.a_sil: return s, []
    fw = [[int(i), w] for i, w in b["words"]]
    s1 = dc.replace(s, fl_k=b["k"], fl_a=ev["a"], fl_words=_tuplify(fw), fl_punct=b["punct"])
    if s.konus_kalan:                              # KONUŞ'tan kalan sessizlik: flush'ın kesinleştirdiği kelimeler KONUŞ'ta söylendi (§2.0 f)
        n = sum(1 for i, _ in fw if i >= s.k_seq0)
        if n: s1 = dc.replace(s1, w_drop=s.w_drop + n, k_seq0=max(i for i, _ in fw) + 1)
    return s1, []


def _t0_g6(s, ev):                                 # SESSİZLİK + tick: T0 kararı (G6t / G6∅)
    a_now = ev["body"]["a_now"]; s = dc.replace(s, a_now=a_now)
    sm = s.s_smp()
    if s.sil_done or s.vad_on or sm is None or sm * 1000 < s.pol.W_A * SR: return s, []
    if s.fl_k is None:                             # bu sessizlikte flush yok: bekle; flush_wait_ms'de bir kez sus
        if sm * 1000 < s.pol.flush_wait_ms * SR: return s, []
        s1 = dc.replace(s, sil_done=True)
        return s1, [_cmd(s1, "decision", {"kind": "silent", "why": f"t0: s={sm} örnek, flush yok (≥{s.pol.flush_wait_ms} ms)"}, a=a_now)]
    ws = _t0_tail(s); tail_np, pn, nw = _t0_parts(s, ws)
    if s.turn_words + nw == 0:                     # G6∅ (D5): sözsüz sıraya içerikli cevap yok
        s1 = dc.replace(s, sil_done=True)
        why = "t0: sırada kelime yok (D5)" + ("; KONUŞ'ta söylenen kelimeler dinlenmez (§2.0 f)" if s.konus_kalan else "")
        return s1, [_cmd(s1, "decision", {"kind": "silent", "why": why}, a=a_now)]
    k = s.sys_next; o_t = a_now + s.pol.o_lead
    pre = [_cmd(s, "brain_cmd", _bc("drop", 1), a=a_now)] if s.seq1 else []          # savunma: açık seq1 önce kapanır (D3)
    s1 = dc.replace(s, st=St.KONUS, sys_next=k + 1, sil_done=True, seq1=True, barge=False, **_REPLY0)
    s1 = dc.replace(s1, playing=k, o_play=o_t, tail_max=max(i for i, _ in ws) if ws else None, commit_text=tail_np + pn,
                    gen_inflight=True, gen_max=s.pol.first_tok)
    cmds = pre + [_cmd(s1, "decision", {"kind": "take", "why": f"t0: s={sm} örnek ≥ W_A={s.pol.W_A} ms"}, a=a_now, sys=k),
            _cmd(s1, "brain_cmd", _bc("fork_decode", 1, parts=[tail_np, pn, T0_POST]), a=a_now, sys=k),
            _cmd(s1, "brain_cmd", _bc("gen", 1, max_tok=s.pol.first_tok, new=True), a=a_now, sys=k),
            _cmd(s1, "play", {"sys": k, "policy": s.pol.play_policy(), "o_target": o_t}, a=a_now, o=o_t, sys=k)]
    fp = s.fl_punct or ""
    return _go(s, s1, "G6t", a_now, cmds, {"n_words": s.turn_words + nw, "punct": bool(fp) and fp[-1] in ".?!"})


def t0_take_due(s, a_now):
    """--yield_pre (S1-2 araştırması, 17 Kas): bu durumda a_now'lı bir tik T0 kararı (G6t, take) üretir mi. Saf ve yan etkisiz; satır
    tablosunun SESSİZLİK + tick satırıyla (_t0_g6) aynı yolu çağırır, sonucu atar. Yalnız t0 profili. P2 bunu bir tik önceden sorar ve
    karar decode'u + ilk parça boyunca kulağı bekletir (decode ve gen'in kulakla çakışması: S2 izlerinde >30 ms decode'ların 43/43'ü)."""
    if s.pol.profile != "t0" or s.st != St.SESSIZLIK: return False
    _, cmds = _t0_g6(s, {"body": {"a_now": a_now}})
    return any(c["type"] == "decision" and c["body"].get("kind") == "take" for c in cmds)


def _t0_pump(s, a):
    """76 _pump: üretim çalmanın en çok `ahead` parça önünde; gen(min(speak_tok, kalan), new = yanlış). İlk parça henüz kesilmediyse ve
    more_tok > 0 ise gen(min(more_tok, kalan)): akışlı ilk parça (B1; 76 ilk parçayı brain_tok'la token token kesiyordu)."""
    if s.playing is None or s.text_done or s.gen_inflight or not s.seq1 or s.n_chunks >= s.play_idx + s.pol.ahead: return s, []
    if s.st in (St.DURAKLADI_ERKEN, St.DURAKLADI_GEC): return s, []   # S4 / S6: duraklatılmışken üretim durur (T0 / S3'te bu durum yok)
    n = min(s.pol.more_tok if (s.pol.more_tok > 0 and s.n_chunks == 0) else s.pol.speak_tok, s.pol.max_reply - s.gen_n)
    if n <= 0: return s, []
    s1 = dc.replace(s, gen_inflight=True, gen_max=n)
    return s1, [_cmd(s1, "brain_cmd", _bc("gen", 1, max_tok=n, new=False), a=a, sys=s.playing)]


def _bout_err(b):
    return isinstance(b.get("first_tok"), str) and b["first_tok"].startswith("ERR")


def _t0_bout_any(s, ev):                           # brain_out (çalan cevaba ait olmayan): bağlam derinliği, G25 bayrağı, G26 kaydı
    b = ev["body"]; s1 = dc.replace(s, n_ctx=b["n_ctx_used"])
    if b["op"] == "commit" and b["n_ctx_used"] > s.pol.rebuild_at: s1 = dc.replace(s1, need_rebuild=True)
    if b.get("emergency"): return s1, [_cmd(s1, "decision", {"kind": "rebuild", "why": f"G26 acil (P3), op {b['op']}"}, a=ev["a"], sys=ev["sys"])]
    return s1, []


def _t0_gp(s, ev):                                 # KONUŞ + brain_out
    b = ev["body"]
    if s.playing is None or ev["sys"] != s.playing or b["op"] not in ("fork_decode", "gen"): return _t0_bout_any(s, ev)
    s, c0 = _t0_bout_any(s, ev)
    if _bout_err(b): return _t0_abort(s, ev["a"], f"beyin hatası: {b['op']} {str(b['first_tok'])[:80]}", "G23e", c0)
    if b["op"] == "fork_decode": return s, c0
    if s.text_done: return dc.replace(s, gen_inflight=False), c0              # son parça gitmiş: fazladan gen çıktısı yok sayılır
    eog = b.get("eog")
    if eog is None: eog = b["n_tok"] < s.gen_max            # yedek: istenenden az token = EOG (EOG son konumdaysa ayırt edilemez)
    n_dec = max(0, b["n_tok"] - int(bool(eog)))
    text = s.text + (b.get("text") or ""); gen_n = s.gen_n + n_dec
    done = bool(eog) or gen_n >= s.pol.max_reply
    ch = recut(gorunur(text), s.pol, final=done); new = [dict(c) for c in ch[s.n_chunks:]]
    if done:
        if not ch: new = _bos_parca(text, s.pol.arac_hizli)                                                              # 76 _finish_text
        elif not new: new = [{"chunk": s.n_chunks, "text": "", "n_words": 0, "last": True, "why": "son_isaret"}]
        new[-1]["last"] = True
    s1 = dc.replace(s, gen_inflight=False, text=text, gen_n=gen_n, text_done=done, n_chunks=s.n_chunks + len(new),
                    chunk_tok=s.chunk_tok + (gen_n,) * len(new))
    cmds = c0 + [_cmd(s1, "tts_req", {"sys": s.playing, "chunk": s.n_chunks + j, "text": c["text"], "last": bool(c["last"])}, a=ev["a"],
                      sys=s.playing) for j, c in enumerate(new)]
    s2, c2 = _t0_pump(s1, ev["a"])
    return s2, cmds + c2


def _t0_pos(s, ev):                                # KONUŞ + playback_pos{play|duck|pause}
    b = ev["body"]
    if s.playing is None or b["sys"] != s.playing: return s, []
    s1 = dc.replace(s, o_seen=b["o_played"], play_idx=s.play_idx if b["chunk"] is None else max(s.play_idx, b["chunk"]))
    return _t0_pump(s1, ev["a"])


def _t0_after(s, a, reason, cmds_fn):
    """Cevap bitti (G23) ya da iptal edildi: k_seq0 ilerler, sıra kapanır; araya girme olduysa yeni sıra (hazırlıksız).
    cmds_fn(s1) → komutlar (yeni durumun turn/seg'iyle; zarf değişmezi)."""
    k0 = max([s.k_seq0, s.w_hi] + ([] if s.tail_max is None else [s.tail_max + 1]))
    base = dc.replace(s, **_REPLY0, seq1=False, k_seq0=k0, need_open=True, after_open=True, turn_words=0, barge=False,
                      br=None, br_a=None, br_tail=(), w_hold=(), **_S4_0, **_S6_0)  # s3 dalı / s4 / s6 alanları (T0 / kayit'te hep boş; savunma)
    if s.clarify_sys is not None and s.playing == s.clarify_sys:                     # S5 "Efendim?" (D5 istisnası): seq0'a hiçbir şey yazılmadı
        base = dc.replace(base, need_open=s.need_open, after_open=s.after_open)     # (commit yok); kullanıcı sırası açık kalır
    if not s.barge:
        s1 = dc.replace(base, st=St.BOSTA, a_sil=None, **_sil_reset()); return _go(s, s1, reason, a, cmds_fn(s1))
    r2 = "G23u" if reason == "G23" else reason; nt = dc.replace(base, turn=s.turn + 1, seg=0, **_sil_reset())
    if s.vad_on:
        s1 = dc.replace(nt, st=St.DINLE, a_sil=None); return _go(s, s1, r2, a, cmds_fn(s1))
    s1 = dc.replace(nt, st=St.SESSIZLIK, konus_kalan=True); return _go(s, s1, r2, a, cmds_fn(s1))   # §2.0 f: yeni vad.start'a dek kelime yok


def _commit_cmd(s1, s, heard, a):
    return _cmd(s1, "brain_cmd", _bc("commit", 0, text=s.commit_text or "", heard=int(heard)), a=a, sys=s.playing)


def _t0_abort(s, a, why, reason, pre=()):
    """İptal yolu (canlılık, local{refuse}, beyin hatası): cancel + decision{silent_cancel} + commit (heard = tamamı çalınmış parçalar)."""
    k = s.playing; heard = s.chunk_tok[s.play_idx - 1] if 0 < s.play_idx <= len(s.chunk_tok) else 0
    def mk(s1):
        out = [dict(c, turn=s1.turn, seg=s1.seg) for c in pre]      # önceden kurulmuş komutlar (G26 kaydı) yeni durumun zarfıyla
        if k is not None: out += [_cmd(s1, "cancel", {"sys": k, "reason": why[:200]}, a=a, sys=k),
                                  _cmd(s1, "decision", {"kind": "silent_cancel", "why": why[:200]}, a=a, sys=k)]
        if s.seq1: out.append(_commit_cmd(s1, s, heard, a))
        return out
    return _t0_after(s, a, reason, mk)


def _t0_g23(s, ev):                                # KONUŞ + playback_pos{idle}: son parça çalındı
    if s.playing is None or ev["body"]["sys"] != s.playing or not s.text_done: return s, []
    return _t0_after(s, ev["a"], "G23", lambda s1: [_commit_cmd(s1, s, s.gen_n, ev["a"])] if s.seq1 else [])


def _t0_g23t(s, ev):                               # KONUŞ + tick: canlılık
    a_now = ev["body"]["a_now"]; s = dc.replace(s, a_now=a_now)
    last = max([x for x in (s.o_play, s.o_seen) if x is not None], default=None)
    if s.playing is not None and last is not None and a_now - last <= s.pol.live_ms * MS: return s, []
    return _t0_abort(s, a_now, f"canlılık: sys {s.playing} için {s.pol.live_ms} ms playback_pos yok (son o={last})", "G23t")


def _t0_refuse(s, ev):                             # KONUŞ + local{refuse} (çalan sys)
    b = ev["body"]
    if s.playing is None or b["sys"] != s.playing: return s, []
    return _t0_abort(s, ev["a"], f"local.refuse/{b['reason']}", "G8u" if b["reason"] == "unknown_sys" else "G8r")


def _t0_g24(s, ev):                                # * + link{down}
    b = ev["body"]
    if b["peer"] != "client" or b["state"] != "down": return s, []
    k = s.playing
    s1 = dc.replace(s, **_REPLY0, **_sil_reset(), st=St.BOSTA, vad_on=False, a_sil=None, barge=False, seq1=False)
    cmds = [] if k is None else [_cmd(s1, "decision", {"kind": "silent_cancel", "why": f"G24: istemci bağlantısı koptu ({b['reason']})"},
                                      a=ev["a"], sys=k)]
    if s.seq1: cmds.append(_cmd(s1, "brain_cmd", _bc("drop", 1), a=ev["a"], sys=k))
    return _go(s, s1, "G24", ev["a"], cmds)


def _t0_g25(s, ev):                                # BOŞTA + tick: bağlam kırpma (seq1 yokken)
    s = dc.replace(s, a_now=ev["body"]["a_now"])
    if not s.need_rebuild or s.seq1: return s, []
    s1 = dc.replace(s, need_rebuild=False)
    return s1, [_cmd(s1, "brain_cmd", _bc("rebuild", 0), a=ev["a"])]


def _kayit_g6s(s, ev):                             # kayit: SESSİZLİK + ear_flush{boundary} → fork_decode + drop (aynı adım)
    s1, _ = _t0_g4f(s, ev)
    if s1 is s: return s, []                       # bu sessizliğin flush'ı değil
    ws = _t0_tail(s1); tail_np, pn, nw = _t0_parts(s1, ws)
    if s1.turn_words + nw == 0: return s1, []
    pre = [_cmd(s1, "brain_cmd", _bc("drop", 1), a=ev["a"])] if s1.seq1 else []      # savunma (D3)
    s2 = dc.replace(s1, seq1=False)
    return s2, pre + [_cmd(s2, "brain_cmd", _bc("fork_decode", 1, parts=[tail_np, pn, T0_POST]), a=ev["a"]),
                      _cmd(s2, "brain_cmd", _bc("drop", 1), a=ev["a"])]


# ================================================================ S3: hazırla ama konuşma (MIMARI §7 S3, §4.3, §4.6 G4/G5/G8/G9/G10)
# Karar kuralı T0'ınkiyle AYNI (s ≥ W_A, VAD sessiz, bu sessizlikte flush, sırada ≥1 kelime); fark yalnız boru hattında: cevabın ilk parçası
# ilk sınır flush'ında (b0, s ≥150 ms) hazırlanır (fork_decode + ilk parça + Piper → istemcide audio_out(hold)), play tikte ve ses
# hazırsa gider. Hazır değilse play hazır olduğu ilk tike kalır (s ≥ W_A şartı sürer). Sınıflar (S5) ve KONUŞ-ERKEN (S4) yok.
#   G4h  SESSİZLİK + ear_flush{boundary}, dal yok, sırada ≥1 kelime   decision{prepare}; fork_decode(kuyruk, nokta, POST); gen(first_tok, new)
#   G5h  SESSİZLİK + ear_flush{boundary}, dal var                       kuyruk (indeks + kelime) aynıysa dal kalır; değiştiyse cancel(eski sys,
#                                                                        sesi istendiyse) + drop(seq1) + decision{reprepare} + yeni dal
#   GPh  (dal) + brain_out                                              metin birikir; ilk parça kesilince tts_req(chunk 0) (prep); ilk parça
#                                                                        kesilene dek akışlı gen; DİNLE'de üretim duraklar (G8)
#   --   * + tts_chunk(dal, chunk 0)                                    ready = dal (ses istemcide tutuluyor)
#   G6h  SESSİZLİK + tick ∧ T0'ın G6t şartları ∧ ready                  decision{take} + play(dal) → KONUŞ; sonra T0 pompası
#        dal hazır değilse beklenir; dal tts_ms içinde hazır olmazsa decision{reprepare} (canlılık)
#        dal yoksa (G9 sonrası, flush gelmeden): şartlar tutuyorsa tikte hazırlanır (G4t)
#   G8   SESSİZLİK + vad.start                                          T0 G8; dal ve tutulan ses korunur, üretim duraklar → DİNLE
#   G9   DİNLE / SESSİZLİK + asr_chunk, dal var                         kuyruk dışı yeni kelime ya da kuyrukla uyuşmayan kelime: cancel(dal,
#                                                                        sesi istendiyse) + drop(seq1) + decision{silent_cancel}; bekletilen
#                                                                        kelimeler (w_hold) + yenileri seq0'a (birleştirme)
#        uyuşan kelimeler seq0'a YAZILMAZ (w_hold): kuyrukta zaten var, take'ten sonra G23 commit'iyle girer
#   G10  DİNLE + vad.end, dal var, yeni kelime yok                      T0 G3 (s yeni a_est'ten: karar kuralı T0'ınki); dal kalır, ilk parça
#                                                                        kesilmediyse üretim sürer
#   KONUŞ satırları T0'ınkiler (GP, G23, G23t, refuse, G23e). G0 / G24 dalı da düşürür.
_BR0 = dict(br=None, br_a=None, br_tail=(), prep=None, a_prep=None, ready=None)
_S4_0 = dict(e_until=None, pause_a=None, o_from=None, tail_ws=(), replay_pend=False)
_S6_0 = dict(duck_a=None, b_lo=0, b_words=(), bseg_a0=None, bseg_end=None, b_flushed=False)


def _nw(w):
    """Kelime karşılaştırma biçimi (G5 / G9): sondaki noktalama atılır, küçük harf."""
    return _strip_p(w)[0].lower()


def _s3_tail(s):
    """Dalın kuyruğu: bekletilen ana akış kelimeleri (w_hold; seq0'a yazılmadı) ∪ son flush'ın indeksi ≥ k_seq0 kelimeleri (aynı indekste
    flush'ınki). 18 Kas düzeltmesi: flush yalnız henüz kesinleşmemiş kelimeleri taşıyor; yalnız ona bakınca ana akışın kesinleştirdiği kuyruk
    kelimeleri hem G5 karşılaştırmasında 'değişti' sayılıyor hem yeni dalda kayboluyordu (seq0'a hiç girmiyordu)."""
    t = {int(i): w for i, w in s.w_hold if int(i) >= s.k_seq0}
    t.update({int(i): w for i, w in _t0_tail(s)})
    return sorted(t.items())


def _s3_tail_same(a, b):
    return [(int(i), _nw(w)) for i, w in a] == [(int(i), _nw(w)) for i, w in b]


def _s3_kill(s, s1, a, kind, why):
    """Dalı düşüren komutlar (yeni durumun zarfıyla): sesi istendiyse cancel(dal), decision{kind}, seq1 açıksa drop(seq1)."""
    k = s.br; out = []
    if k is not None and (s.prep is not None or s.ready is not None or s.n_chunks > 0):
        out.append(_cmd(s1, "cancel", {"sys": k, "reason": why[:200]}, a=a, sys=k))
    if k is not None: out.append(_cmd(s1, "decision", {"kind": kind, "why": why[:200]}, a=a, sys=k))
    if s.seq1: out.append(_cmd(s1, "brain_cmd", _bc("drop", 1), a=a, sys=k))
    return out


def _s3_prepare(s, a, kind, why):
    """Dal kur (varsa eskisini düşürerek). Kuyruk = son flush'ın indeksi ≥ k_seq0 kelimeleri (w_hold'dakiler dahil: seq0'a yazılmadılar).
    Sırada kelime yoksa dal kurulmaz (G6∅ T0'daki gibi tikte decision{silent} verir)."""
    if s.fl_k is None: return s, []
    ws = _s3_tail(s); tail_np, pn, nw = _t0_parts(s, ws)
    if s.turn_words + nw == 0:                     # kurulacak içerik yok: varsa eski dal düşer (G6∅ tikte decision{silent} verir)
        if s.br is None: return s, []
        s1 = dc.replace(s, **_REPLY0, **_BR0, seq1=False)
        return s1, _s3_kill(s, s1, a, "silent_cancel", f"{why}; kuyruk boş, dal {s.br} düştü")
    k = s.sys_next
    s1 = dc.replace(s, **{**_REPLY0, **_BR0, **dict(seq1=True, sys_next=k + 1, br=k, br_a=a, br_tail=_tuplify([[i, w] for i, w in ws]),
                    tail_max=max(i for i, _ in ws) if ws else None, commit_text=tail_np + pn, gen_inflight=True, gen_max=s.pol.first_tok)})
    old = _s3_kill(s, s1, a, "reprepare", f"{why}; eski dal {s.br}") if s.br is not None else \
        ([_cmd(s1, "brain_cmd", _bc("drop", 1), a=a)] if s.seq1 else [])
    return s1, old + [_cmd(s1, "decision", {"kind": kind, "why": why[:200]}, a=a, sys=k),
                      _cmd(s1, "brain_cmd", _bc("fork_decode", 1, parts=[tail_np, pn, T0_POST]), a=a, sys=k),
                      _cmd(s1, "brain_cmd", _bc("gen", 1, max_tok=s.pol.first_tok, new=True), a=a, sys=k)]


def _s3_pump(s, a):
    """Play'den önce üretim yalnız ilk parça kesilene dek (akışlı: more_tok); DİNLE'de durur (G8 'üretim duraklar')."""
    if s.br is None or s.playing is not None or s.text_done or s.gen_inflight or not s.seq1 or s.n_chunks > 0 or s.st == St.DINLE:
        return s, []
    n = min(s.pol.more_tok if s.pol.more_tok > 0 else s.pol.speak_tok, s.pol.max_reply - s.gen_n)
    if n <= 0: return s, []
    s1 = dc.replace(s, gen_inflight=True, gen_max=n)
    return s1, [_cmd(s1, "brain_cmd", _bc("gen", 1, max_tok=n, new=False), a=a, sys=s.br)]


def _s3_g4(s, ev):                                 # SESSİZLİK + ear_flush{boundary}: G4h (karar anı) / G5h (sonraki sınır)
    s1, _ = _t0_g4f(s, ev)
    if s1 is s or s1.sil_done: return s1, []
    if s1.br is None: return _s3_prepare(s1, ev["a"], "prepare", "s3: karar anı (ara flush'ı)" if ev["body"]["kind"] == "mid" else "s3: karar anı (sınır flush'ı)")
    if _s3_tail_same(_s3_tail(s1), s1.br_tail): return s1, []
    return _s3_prepare(s1, ev["a"], "reprepare", "s3 G5: kuyruk değişti")


def _s3_g2(s, ev):                                 # * + asr_chunk: dal varken G9 / bekletme, yoksa T0 G2
    if s.br is None or s.st == St.KONUS: return _t0_g2(s, ev)
    wf = sorted({int(i): w for i, w in reversed(ev["body"]["words_final"])}.items())
    s = dc.replace(s, w_hi=max([s.w_hi] + [i + 1 for i, _ in wf]))
    held = {i for i, _ in s.w_hold}; tail = {int(i): w for i, w in s.br_tail}
    pend = [(i, w) for i, w in wf if i >= s.k_seq0 and i not in held]
    if not pend: return s, []
    bad = [(i, w) for i, w in pend if i not in tail or _nw(tail[i]) != _nw(w)]
    if not bad: return dc.replace(s, w_hold=s.w_hold + _tuplify([[i, w] for i, w in pend])), []
    why = f"s3 G9: {'yeni kelime' if bad[0][0] not in tail else 'kuyrukla uyuşmazlık'} (i={bad[0][0]})"
    allw = sorted({**{int(i): w for i, w in s.w_hold}, **dict(pend)}.items())
    txt = " ".join(w for _, w in allw)
    if s.need_open: txt = T0_USER_OPEN + txt
    elif not s.after_open: txt = " " + txt
    s1 = dc.replace(s, **_REPLY0, **_BR0, seq1=False, w_hold=(), need_open=False, after_open=False,
                    turn_words=s.turn_words + len(allw), k_seq0=allw[-1][0] + 1)
    return s1, _s3_kill(s, s1, ev["a"], "silent_cancel", why) + [_cmd(s1, "brain_cmd", _bc("append", 0, text=txt), a=ev["a"])]


def _s3_bout(s, ev):                               # (dal) + brain_out: GPh
    b = ev["body"]
    if s.br is None or s.playing is not None or ev["sys"] != s.br or b["op"] not in ("fork_decode", "gen"): return _t0_bout_any(s, ev)
    s, c0 = _t0_bout_any(s, ev)
    if _bout_err(b):
        s1 = dc.replace(s, **_REPLY0, **_BR0, seq1=False)
        return s1, c0 + _s3_kill(s, s1, ev["a"], "silent_cancel", f"s3: beyin hatası {b['op']} {str(b['first_tok'])[:80]}")
    if b["op"] == "fork_decode": return s, c0
    if s.text_done: return dc.replace(s, gen_inflight=False), c0
    eog = b.get("eog")
    if eog is None: eog = b["n_tok"] < s.gen_max
    n_dec = max(0, b["n_tok"] - int(bool(eog)))
    text = s.text + (b.get("text") or ""); gen_n = s.gen_n + n_dec
    done = bool(eog) or gen_n >= s.pol.max_reply
    ch = recut(gorunur(text), s.pol, final=done); new = [dict(c) for c in ch[s.n_chunks:]]
    if done:
        if not ch: new = _bos_parca(text, s.pol.arac_hizli)
        elif not new: new = [{"chunk": s.n_chunks, "text": "", "n_words": 0, "last": True, "why": "son_isaret"}]
        new[-1]["last"] = True
    s1 = dc.replace(s, gen_inflight=False, text=text, gen_n=gen_n, text_done=done, n_chunks=s.n_chunks + len(new),
                    chunk_tok=s.chunk_tok + (gen_n,) * len(new))
    if s.n_chunks == 0 and new: s1 = dc.replace(s1, prep=s.br, a_prep=ev["a"])
    cmds = c0 + [_cmd(s1, "tts_req", {"sys": s.br, "chunk": s.n_chunks + j, "text": c["text"], "last": bool(c["last"])}, a=ev["a"],
                      sys=s.br) for j, c in enumerate(new)]
    s2, c2 = _s3_pump(s1, ev["a"])
    return s2, cmds + c2


def _s3_tts_chunk(s, ev):                          # * + tts_chunk: dalın ilk parçası istemcide tutuluyor
    b = ev["body"]
    if s.br is None or b["sys"] != s.br or b.get("chunk", 0) != 0 or s.ready == s.br: return s, []
    return dc.replace(s, prep=None, a_prep=None, ready=s.br), []


def _s3_g6(s, ev, W=None):                         # SESSİZLİK + tick: G6h (take) / G6∅ / canlılık / G4t
    """W: söz alma eşiği ms (S5: sınıfın W'si). None = pol.W_A (s3 / s4; davranış ve why metni S5 öncesiyle bit düzeyinde aynı)."""
    a_now = ev["body"]["a_now"]; s = dc.replace(s, a_now=a_now)
    w = s.pol.W_A if W is None else W
    if s.br is not None and s.ready != s.br and (s.br_a is None or a_now - s.br_a > s.pol.tts_ms * MS) and s.fl_k is not None:
        return _s3_prepare(s, a_now, "reprepare", f"s3: canlılık, dal {s.br} {s.pol.tts_ms} ms'de hazır olmadı")
    sm = s.s_smp()
    if s.sil_done or s.vad_on or sm is None or sm * 1000 < w * SR: return s, []
    if s.fl_k is None:
        if sm * 1000 < s.pol.flush_wait_ms * SR: return s, []
        s1 = dc.replace(s, **_REPLY0, **_BR0, seq1=False, sil_done=True)
        return s1, _s3_kill(s, s1, a_now, "silent_cancel", "s3: flush yok") + \
            [_cmd(s1, "decision", {"kind": "silent", "why": f"s3: s={sm} örnek, flush yok (≥{s.pol.flush_wait_ms} ms)"}, a=a_now)]
    ws = _s3_tail(s); _, _, nw = _t0_parts(s, ws)
    if s.br is not None: nw = len(s.br_tail)          # D5: söylenecek olan dalın içeriği (dalın kuyruğu)
    if s.turn_words + nw == 0:
        s1 = dc.replace(s, **_REPLY0, **_BR0, seq1=False, sil_done=True)
        why = "s3: sırada kelime yok (D5)" + ("; KONUŞ'ta söylenen kelimeler dinlenmez (§2.0 f)" if s.konus_kalan else "")
        return s1, _s3_kill(s, s1, a_now, "silent_cancel", why) + [_cmd(s1, "decision", {"kind": "silent", "why": why}, a=a_now)]
    if s.br is None: return _s3_prepare(s, a_now, "prepare", "s3 G4t: tikte hazırlık (dal yoktu)")
    if s.ready != s.br: return s, []
    k = s.br; o_t = a_now + s.pol.o_lead
    s1 = dc.replace(s, st=St.KONUS, sil_done=True, barge=False, playing=k, o_play=o_t, w_hold=(), **_BR0)
    wtxt = f"W_A={s.pol.W_A}" if W is None else f"W={W}"
    cmds = [_cmd(s1, "decision", {"kind": "take", "why": f"s3: s={sm} örnek ≥ {wtxt} ms, hazır"}, a=a_now, sys=k),
            _cmd(s1, "play", {"sys": k, "policy": s.pol.play_policy(), "o_target": o_t}, a=a_now, o=o_t, sys=k)]
    s2, c2 = _t0_pump(s1, a_now)
    fp = s.fl_punct or ""
    s3_, out = _go(s, s2, "G6h", a_now, cmds + c2, {"n_words": s.turn_words + nw, "punct": bool(fp) and fp[-1] in ".?!"})
    return s3_, out


def _s3_g3(s, ev):                                 # DİNLE + vad.end: T0 G3; dal varsa G10 (dal kalır, ilk parça üretimi sürer)
    s1, cmds = _t0_g3(s, ev)
    s2, c2 = _s3_pump(s1, ev["a"])
    return s2, cmds + c2


def _s3_g24(s, ev):                                # * + link{down}: T0 G24 + dal düşer
    s1, cmds = _t0_g24(s, ev)
    if s1 is s or s.br is None: return s1, cmds
    s2 = dc.replace(s1, **_BR0, w_hold=())
    extra = [_cmd(s2, "decision", {"kind": "silent_cancel", "why": f"G24: istemci bağlantısı koptu, dal {s.br}"}, a=ev["a"], sys=s.br)]
    return s2, extra + cmds


def s3_take_due(s, a_now):
    """--yield_pre'nin s3 karşılığı: bu durumda a_now'lı tik take üretir mi (saf)."""
    if s.pol.profile != "s3" or s.st != St.SESSIZLIK: return False
    _, cmds = _s3_g6(s, {"body": {"a_now": a_now}})
    return any(c["type"] == "decision" and c["body"].get("kind") == "take" for c in cmds)


# ================================================================ S4: erken pencere, onarım ve birleştirme (MIMARI §7 S4, §4.6 G6, G11–G14, §4.10)
# s4 = s3 + KONUŞ-ERKEN. Play'den sonraki E ms (policy.E) boyunca istemci, kullanıcı sesi başlayınca sunucuyu beklemeden duraklatır ve
# local{pause, early} yollar (istemci yarısı ulag_duzenek/filemic.py Player, fakesys PROFILE_CLIENT['s4']: koruma ve erken duraklatma açık).
#   G6e  SESSİZLİK + tick (S3'ün G6h şartları)             take (ya da G13a'dan sonra replay) + play → KONUŞ-ERKEN; e_until = o_play + E
#   G11  KONUŞ-ERKEN (ve geç gelirse KONUŞ) + local{pause, early}   → DURAKLADI-ERKEN; pause_a, o_from (pcm konumu); pompa durur
#   G12  KONUŞ-ERKEN / DURAKLADI-ERKEN + asr_chunk'ta kuyruk dışı, GB sözlüğünde olmayan ≥1 yeni tam kelime
#        cancel(sys) + drop(seq1) + decision{merge}; kırıntı seq0'a YAZILMAZ; kuyruk + bekletilen + yeni kelimeler tek append → DİNLE
#   G13a DURAKLADI-ERKEN + vad.end, sesli süre ≥150 ms (yeni kelime yok ya da yalnız GB)   cancel(sys, keep) (çalma durur, tutulan
#        ses ve seq1 korunur); dal geri gelir (br = sys, ready); s yeni a_est'ten; sonraki G6e decision{replay} ile baştan çalar → SESSİZLİK
#   G13b DURAKLADI-ERKEN + vad.end, sesli süre <150 ms     resume(sys, o_from); e_until duraklama kadar uzar → KONUŞ-ERKEN
#   G14  KONUŞ-ERKEN + tick, a_now ≥ e_until               → KONUŞ (T0 / S3 satırları; araya girme S6'da)
#   G8g  KONUŞ-ERKEN + local{refuse, guard} (başlama koruması)   çalma hiç başlamadı: dal ve tutulan ses korunur → DİNLE (seg + 1)
#   DURAKLADI-ERKEN + tick: duraklama live_ms'i aşarsa iptal yolu (T0 _t0_abort, G23t).
#   KONUŞ-ERKEN'de kuyruk indeksindeki ana akış kelimeleri w_hold'a (birleştirmede kullanılır); KONUŞ'ta T0'daki gibi (w_drop).
GB_WORDS = frozenset(_nw(w) for w in ("hı hı", "hıhı", "hı", "hm", "mm", "he", "hee", "evet", "tamam", "aynen", "anladım", "doğru",
                                       "peki", "öyle", "tabii"))
KE, DE = St.KONUS_ERKEN, St.DURAKLADI_ERKEN


def _s4_g6(s, ev, W=None):                         # SESSİZLİK + tick: S3 G6h → KONUŞ-ERKEN (G6e); replay_pend ise decision{replay}
    s1, cmds = _s3_g6(s, ev, W)
    if s1.st != St.KONUS: return s1, cmds
    rp = s.replay_pend
    s2 = dc.replace(s1, st=KE, e_until=s1.o_play + s.pol.E * MS, tail_ws=s.br_tail, replay_pend=False, pause_a=None, o_from=None,
                    w_hold=s.w_hold)
    out = []
    for c in cmds:
        if c["type"] == "turn_state": c = dict(c, body={**c["body"], "to": KE.value, "reason": "G6e"})
        elif c["type"] == "decision" and c["body"]["kind"] == "take" and rp:
            c = dict(c, body={"kind": "replay", "why": "s4 G13a: korunan cevap baştan (" + c["body"]["why"] + ")"})
        out.append(c)
    return s2, out


def _s4_g14(s, ev):                                # KONUŞ-ERKEN + tick: canlılık (T0 G23t) ya da pencere bitti (G14)
    s1, c = _t0_g23t(s, ev)
    if c or s1.st != KE: return s1, c
    if s1.e_until is not None and s1.a_now is not None and s1.a_now >= s1.e_until:
        return _go(s, dc.replace(s1, st=St.KONUS), "G14", ev["a"])
    return s1, []


def _s4_g11(s, ev):                                # KONUŞ-ERKEN / KONUŞ + local{pause, early} (çalan sys)
    b = ev["body"]
    if s.playing is None or b.get("sys") != s.playing or b.get("reason") != "early": return s, []
    s1 = dc.replace(s, st=DE, pause_a=b.get("a") if b.get("a") is not None else ev["a"], o_from=b.get("o"), vad_on=True)
    return _go(s, s1, "G11", ev["a"])


def _s4_merge(s, ev, new, why):
    """G12: cevap atılır; kuyruk (take anındaki), bekletilen ve yeni kelimeler seq0'a tek append (indeks sırası, aynı indekste ana akış
    kelimesi). Kırıntı (çalınan cevap) yazılmaz. → DİNLE (aynı turn, seg + 1)."""
    k = s.playing; words = {int(i): w for i, w in s.tail_ws}
    words.update({int(i): w for i, w in s.w_hold}); words.update(dict(new))
    allw = sorted((i, w) for i, w in words.items() if i >= s.k_seq0)
    txt = " ".join(w for _, w in allw)
    if allw:
        if s.need_open: txt = T0_USER_OPEN + txt
        elif not s.after_open: txt = " " + txt
    s1 = dc.replace(s, **_REPLY0, **_BR0, **_S4_0, seq1=False, w_hold=(), st=St.DINLE, seg=s.seg + 1, vad_on=True, a_sil=None, replay_n=0,
                    sil_done=False, **({"need_open": False, "after_open": False, "turn_words": s.turn_words + len(allw), "k_seq0": allw[-1][0] + 1}
                                       if allw else {}))
    s1 = dc.replace(s1, **{k_: v for k_, v in _sil_reset().items() if k_ != "sil_done"})
    cmds = [_cmd(s1, "cancel", {"sys": k, "reason": why[:200]}, a=ev["a"], sys=k),
            _cmd(s1, "decision", {"kind": "merge", "why": why[:200]}, a=ev["a"], sys=k)]
    if s.seq1: cmds.append(_cmd(s1, "brain_cmd", _bc("drop", 1), a=ev["a"], sys=k))
    if allw: cmds.append(_cmd(s1, "brain_cmd", _bc("append", 0, text=txt), a=ev["a"]))
    return _go(s, s1, "G12", ev["a"], cmds)


def _s4_g2(s, ev):                                 # * + asr_chunk: KONUŞ-ERKEN / DURAKLADI-ERKEN'de G12 ya da bekletme; değilse S3
    if s.st in (KE, DE) and s.playing is None:       # savunma (olağan akışta yok): KONUŞ'taki gibi sayılır, yazılmaz
        s1, c = _t0_g2(dc.replace(s, st=St.KONUS), ev); return dc.replace(s1, st=s.st), c
    if s.st not in (KE, DE) or s.playing is None:
        if s.replay_pend and s.br is not None:      # G13a'dan sonra: kuyruk dışı GB kelimeleri ("evet, tamam") korunan dalı düşürmez
            tail = {int(i) for i, _ in s.br_tail}
            wf = [[i, w] for i, w in ev["body"]["words_final"]]
            gb = [x for x in wf if int(x[0]) not in tail and int(x[0]) >= s.k_seq0 and _nw(x[1]) in GB_WORDS]
            if gb:
                s = dc.replace(s, gb_n=s.gb_n + len(gb), w_hi=max([s.w_hi] + [int(i) + 1 for i, _ in gb]))
                ev = dict(ev, body={**ev["body"], "words_final": [x for x in wf if x not in gb]})
        return _s3_g2(s, ev)
    wf = sorted({int(i): w for i, w in reversed(ev["body"]["words_final"])}.items())
    s = dc.replace(s, w_hi=max([s.w_hi] + [i + 1 for i, _ in wf]))
    tail = {int(i): w for i, w in s.tail_ws}; held = {int(i) for i, _ in s.w_hold}
    pend = [(i, w) for i, w in wf if i >= s.k_seq0 and i not in held]
    if not pend: return s, []
    new = [(i, w) for i, w in pend if i not in tail]
    hold = [(i, w) for i, w in pend if i in tail]
    if any(_nw(w) not in GB_WORDS for _, w in new):
        return _s4_merge(s, ev, pend, f"s4 G12: yeni kelime (i={next(i for i, w in new if _nw(w) not in GB_WORDS)})")
    s1 = dc.replace(s, w_hold=s.w_hold + _tuplify([[i, w] for i, w in hold]), gb_n=s.gb_n + len(new))
    return s1, []


def _s4_g13(s, ev):                                # DURAKLADI-ERKEN + vad.end: G13a (≥150 ms) / G13b (<150 ms)
    b = ev["body"]; k = s.playing
    if k is None: return dc.replace(s, vad_on=False), []
    if (b.get("voiced_ms") or 0) >= 150 and s.replay_n >= s.pol.max_replay:   # döngü koruması: T0 iptal yolu → BOŞTA (yeni vad.start'a dek)
        return _t0_abort(dc.replace(s, vad_on=False), ev["a"], f"s4: {s.replay_n} baştan çalmadan sonra yine kelimesiz ses "
                         f"(max_replay {s.pol.max_replay}); şüphedeysen sus", "G13x")
    if (b.get("voiced_ms") or 0) >= 150:
        s1 = dc.replace(s, st=St.SESSIZLIK, replay_n=s.replay_n + 1, vad_on=False, a_sil=b["a_est"], playing=None, o_play=None, o_seen=None, br=k, br_a=ev["a"],
                        br_tail=s.tail_ws, ready=k, prep=None, replay_pend=True, pause_a=None, o_from=None, e_until=None, play_idx=0,
                        **_sil_reset())
        cmds = [_cmd(s1, "cancel", {"sys": k, "reason": f"s4 G13a: {b.get('voiced_ms')} ms sesli, yeni kelime yok", "keep": True}, a=ev["a"], sys=k)]
        s2, c2 = _s3_pump(s1, ev["a"])
        return _go(s, s2, "G13a", ev["a"], cmds + c2)
    dur = (ev["a"] - s.pause_a) if (s.pause_a is not None and ev["a"] is not None) else 0
    s1 = dc.replace(s, st=KE, vad_on=False, e_until=(s.e_until or 0) + max(0, dur), pause_a=None)
    cmds = [_cmd(s1, "resume", {"sys": k, "o_from": int(s.o_from or 0)}, a=ev["a"], sys=k)]
    s2, c2 = _t0_pump(s1, ev["a"])
    return _go(s, s2, "G13b", ev["a"], cmds + c2)


def _s4_de_tick(s, ev):                            # DURAKLADI-ERKEN + tick: duraklama canlılığı
    a_now = ev["body"]["a_now"]; s = dc.replace(s, a_now=a_now)
    if s.pause_a is not None and a_now - s.pause_a <= s.pol.live_ms * MS: return s, []
    return _t0_abort(s, a_now, f"s4: duraklama {s.pol.live_ms} ms'yi aştı (karar yok)", "G23t")


def _s4_refuse(s, ev):                             # KONUŞ-ERKEN + local{refuse}: koruma (guard) → dal korunur (G8g); öteki T0 iptal yolu
    b = ev["body"]
    if s.playing is None or b["sys"] != s.playing: return s, []
    if b.get("reason") != "guard": return _t0_refuse(s, ev)
    k = s.playing
    s1 = dc.replace(s, st=St.DINLE, seg=s.seg + 1, vad_on=True, a_sil=None, playing=None, o_play=None, o_seen=None, br=k, br_a=ev["a"],
                    br_tail=s.tail_ws, ready=k, prep=None, replay_pend=False, e_until=None, play_idx=0, **_sil_reset())
    return _go(s, s1, "G8g", ev["a"], [_cmd(s1, "decision", {"kind": "silent_cancel", "why": "s4 G8g: başlama koruması (dal korunur)"},
                                            a=ev["a"], sys=k)])


def _s4_vad(s, ev):                                # KONUŞ-ERKEN / DURAKLADI-ERKEN + vad.start: yalnız bayrak (duraklatma istemcide)
    return dc.replace(s, vad_on=ev["body"]["ev"] == "start"), []


def _s4_g4(s, ev):                                 # SESSİZLİK + ear_flush: S3 G4h / G5h; G13a'dan sonra kuyruk dışı GB kelimeleri yok sayılır
    if s.replay_pend and s.br is not None:
        s1, _ = _t0_g4f(s, ev)
        if s1 is s or s1.sil_done: return s1, []
        tail = {int(i) for i, _ in s1.br_tail}; ws = _s3_tail(s1)
        core = [(i, w) for i, w in ws if i in tail]; extra = [w for i, w in ws if i not in tail]
        # 24 Kas (S7 D5): erken duraklamadaki kulak yeniden kurulumu (S6, 23 Kas kararı 6) kesinleşmemiş kuyruk kelimelerini yayımlamadan
        # ayırır; flush'ta GÖRÜNMEYEN kuyruk kelimesi "değişti" sayılmaz. Eskiden sayılıyordu: yeni dal boş kuyrukla hazırlanıyor, kullanıcının
        # son kelimesi beyne hiç ulaşmıyordu (s7_92 koşularında 6 vaka). Aynı indekste farklı kelime ya da GB dışı yeni kelime yine "değişti".
        bt = {int(i): _nw(w) for i, w in s1.br_tail}
        if all(_nw(w) in GB_WORDS for w in extra) and all(bt.get(int(i)) == _nw(w) for i, w in core): return s1, []
        s1 = dc.replace(s1, replay_pend=False)
        return _s3_prepare(s1, ev["a"], "reprepare", "s4: G13a'dan sonra kuyruk değişti")
    return _s3_g4(s, ev)


def s4_take_due(s, a_now):
    if s.pol.profile != "s4" or s.st != St.SESSIZLIK: return False
    _, cmds = _s4_g6(s, {"body": {"a_now": a_now}})
    return any(c["type"] == "decision" and c["body"].get("kind") in ("take", "replay") for c in cmds)


# ================================================================ S5: sıra kuralı (MIMARI §4.5, §4.3 adım 2 / 6, §4.6 G4–G6, G8, G10a/b, G27; D5, D6)
# s5 = s4 + sınıf kuralı (report/mimari/s5/PLAN.md §1). Söz alma eşiği sınıfın W'si: A 1000 / B 1200 / C 1500 (temkinli varsayılan, kullanıcı
# kararı); boş sıra W_B'ye dek bekler. Sınıf (s5_cls, saf):
#   bos : bu sırada 0 kelime            C : veto ∨ biçimbilim ∨ dolgu ∨ tut mandalı (c_latch)
#   A   : nokta ∧ P_son_p ≥ θ_son + δ ∧ C bitleri yok ∧ zayıf veto yok (a_off iken A = B)          B : geri kalan (P_son_p yoksa da B)
# Sınıf her kabul edilen flush'ta (G4h / G5h), dalın fork_decode brain_out'unda (P_son geldi) ve her tikte (karar öncesi) yeniden hesaplanır:
# kuyruk (indeks + normal kelime) aynıysa YALNIZ YÜKSELİR (C → B → A; nokta sonradan gelirse B → A, nokta kaybolursa A kalır); kuyruk
# değişince ya da yeni bir tut biti (veto / biçimbilim / dolgu, G10a) gelince sıfırdan (A → C inebilir). Tut bitleri mandallanır: indeksi
# mandalın ufkundan büyük bir kelime gelene (ya da yeni sıraya) dek sınıf C. Dal değişince P_son_* silinir (yeni dalın değeri gelene dek B/C).
#   G6e   SESSİZLİK + tick ∧ s ≥ W_sınıf ∧ hazır (S4 G6e; G13a'dan sonra W := max(W_sınıf, W_B)); turn_state.signals'a cls, P_son, bitler
#   G10a  DİNLE + vad.end, dal var, bölüt SESSİZLİK'ten (G8) başladı, yeni kelime yok, bölüt ≤ g10_seg_ms, sesli 200–700 ms
#         → sınıf C (mandal), decision{filler_upgrade}; s yeni a_est'ten (en erken W_C)
#   G10b  aynı, sesli < 200 ms (öksürük, tık) → a_sil = min(a_est, önceki a_sil + 300 ms): s sıfırlanmaz, en çok 300 ms uzar; sınıf kalır
#   G27   DİNLE + vad.end, sesli ≥ noise_ms (2 s) ve bölütte token yok → decision{noise} (sayım); bölüt G8'den başladıysa a_sil eski değerine
#         döner (s gürültüden etkilenmez); sesli süre turn_voiced'a sayılmaz. D6 katı kalır (VAD etkinken play yok).
#   G6c   "Efendim?" (D5 istisnası): 0 kelime, flush var, dal yok, turn_voiced ≥ clarify_ms (600), s ≥ W_A → bir kez decision{clarify} +
#         tts_req(Efendim?, last); ses hazırsa s ≥ W_B'de play → KONUŞ-ERKEN (seq0'a yazılmaz, commit yok). clarify_block yeni kelimeye dek
#         ikinci klibi engeller. Klip tts_ms'de gelmezse cancel + decision{silent}. Kelime gelirse çalmamış klip düşer (cancel).
#         Klip çalarken: G12 (kelime) birleştirir; G13b sürdürür; G13a yerine iptal (G13c; klip baştan çalınmaz); koruma (guard) → DİNLE.
# Prozodi biti, geri bildirim merdiveni ve G7 YOK (bayraklar kapalı; açılması Policy'de hata).
VETO_STRONG = frozenset({"ve", "ama", "çünkü", "şey", "hani", "ııı", "ıı", "eee"})
CONT = frozenset({"ve", "ama", "fakat", "ancak", "bir", "için", "ile", "yani", "şey", "hani", "işte", "ki", "da", "de", "bu", "şu", "o", "çok",
                  "gibi", "kadar", "olarak", "daha", "en", "her", "veya", "ya", "çünkü", "eğer", "sonra", "önce", "göre", "karşı", "rağmen",
                  "dolayı", "üzere", "tabii", "mesela"})       # = scripts/s1d_esd_common.CONT (MIMARI §9c'nin S1-D kopyası; turn scripts'i almaz)
VETO_WEAK = CONT - VETO_STRONG
MORPH = re.compile(r"(ıp|ip|up|üp|yıp|yip|yup|yüp|arak|erek|yarak|yerek|ınca|ince|unca|ünce|yınca|yince|yunca|yünce|ken|dığında|diğinde|duğunda|"
                   r"düğünde|tığında|tiğinde|tuğunda|tüğünde|sa|se|ysa|yse|madan|meden|dıkça|dikçe|dukça|dükçe|tıkça|tikçe|tukça|tükçe)$")   # = s5_sinif_r0
CLARIFY_TEXT = "Efendim?"
_RANK = {"C": 0, "B": 1, "A": 2}


def s5_word(w):
    """= s1d_esd_common.last_word tek kelimede: küçük harf; harf, boşluk ve kesme işareti dışı atılır; son parça ('' olabilir)."""
    return ("".join(c for c in (w or "").lower() if c.isalpha() or c in " 'çğıöşü").split() or [""])[-1]


def s5_cls(s, flush_sig=None):
    """§4.5 sınıfı, S5 durumundan (saf; R0 betikleri de çağırır). s: State (pol, fl_words / fl_punct / w_hold / k_seq0, turn_words, last_w,
    p_son_p, c_latch). flush_sig: {"vnt": voiced_no_token_ms} (bu adımın flush'ı; yoksa dolgu biti yok).
    Döner dict(cls, punct, veto, veto_weak, morph, filler, hold, n_words, lw):
      punct      _t0_parts kuralı: flush noktalaması, yoksa kuyruğun son kelimesine yapışık noktalama; .?! ile bitiyorsa doğru
      lw         kuyruğun (w_hold ∪ flush, indeks ≥ k_seq0) harfli son kelimesi; kuyruk boşsa last_w (s5_word biçiminde)
      veto       lw ∈ VETO_STRONG, ya da veto_weak_C iken lw ∈ VETO_WEAK      veto_weak  lw ∈ VETO_WEAK (veto_weak_C kapalıysa yalnız A'yı engeller)
      morph      morph_on ∧ |lw| > 3 ∧ MORPH                                    filler     vnt ≥ filler_ms
      hold       tut mandalı (c_latch) var
    cls = cls_of(pol, n_words, punct ∧ ¬veto_weak, p_son_p, veto, morph, filler, hold); a_off iken A → B. p_son_p None → B / C."""
    pol = s.pol; ws = _s3_tail(s); _, _, nw = _t0_parts(s, ws)
    fp = s.fl_punct or (_strip_p(ws[-1][1])[1] if ws else "")
    punct = bool(fp) and fp[-1] in ".?!"
    lw = next((x for x in (s5_word(w) for _, w in reversed(ws)) if x), "") if ws else s5_word(s.last_w)
    vw = lw in VETO_WEAK; veto = lw in VETO_STRONG or (vw and pol.veto_weak_C)
    morph = bool(pol.morph_on and len(lw) > 3 and MORPH.search(lw))
    vnt = (flush_sig or {}).get("vnt"); filler = vnt is not None and vnt >= pol.filler_ms
    hold = s.c_latch is not None; n = s.turn_words + nw
    c = cls_of(pol, n, punct and not vw, s.p_son_p, veto=veto, morph=morph, filler=filler, hold=hold)
    if c == "A" and pol.a_off: c = "B"
    return {"cls": c, "punct": punct, "veto": veto, "veto_weak": vw, "morph": morph, "filler": filler, "hold": hold, "n_words": n, "lw": lw}


def _s5_horizon(s):
    """Tut mandalının ufku: bilinen en büyük kelime indeksi (ana akış w_hi, seq0, flush, bekletilen kelimeler ve dalın kuyruğu)."""
    return max([s.w_hi - 1, s.k_seq0 - 1] + [int(i) for i, _ in s.fl_words] + [int(i) for i, _ in s.w_hold] + [int(i) for i, _ in s.br_tail])


def _s5_release(s, idx):
    """Mandalın ufkundan büyük indeksli kelime = yeni kelime: mandal düşer."""
    if s.c_latch is not None and any(int(i) > s.c_latch for i in idx): return dc.replace(s, c_latch=None)
    return s


def _s5_reclass(s, vnt=None):
    """Sınıfı yeniden hesapla (§4.3 adım 6, G5): aynı kuyrukta yalnız yükselir; kuyruk değişince ya da yeni tut biti gelince sıfırdan."""
    sig = s5_cls(s, {"vnt": vnt})
    tail = _tuplify([[int(i), _nw(w)] for i, w in _s3_tail(s)])
    new_bit = sig["veto"] or sig["morph"] or sig["filler"]
    latch = s.c_latch if (s.c_latch is not None or not new_bit) else _s5_horizon(s)
    c = sig["cls"]
    fresh = s.cls not in _RANK or c not in _RANK or tail != s.cls_tail or (new_bit and s.c_latch is None)
    if not fresh and _RANK[s.cls] > _RANK[c]: c = s.cls
    fil = sig["filler"] or (not fresh and len(s.cls_sig) == 4 and bool(s.cls_sig[3]))
    return dc.replace(s, cls=c, cls_tail=tail, c_latch=latch, cls_sig=(sig["punct"], sig["veto"], sig["morph"], fil))


def _s5_brsync(s0, s1):
    """Dal değiştiyse (yeni dal, düşen dal) P_son geçersiz. Take (dal → çalan) ve G13a / G8g (çalan → dal) aynı cevaptır, silinmez."""
    if s1.br != s0.br and not (s0.br is not None and s1.playing == s0.br) and not (s0.playing is not None and s1.br == s0.playing) \
            and (s1.p_son_np is not None or s1.p_son_p is not None):
        return dc.replace(s1, p_son_np=None, p_son_p=None)
    return s1


def _s5_words_cmd(cmds):
    """Bu adımda o sıradan kelime seq0'a ya da çatala girdi mi (Inv D5'in ölçütüyle aynı: kelimeli append ya da kuyruklu fork_decode)."""
    for c in cmds:
        if c["type"] != "brain_cmd": continue
        b = c["body"]
        if b["op"] == "append" and (b.get("text") or "").replace(T0_USER_OPEN, "").strip(): return True
        if b["op"] in ("fork_decode", "fork") and (b.get("parts") or [""])[0].replace(T0_USER_OPEN, "").strip(): return True
    return False


def _s5_post(s0, ev, s1, cmds):
    """Her s5 adımından sonra ortak defter (HANDLERS_S5'in sarmalayıcısı; yalnız S5 alanları ve "Efendim?" temizliği):
    yeni sıra → sınıf alanları sıfır; dal değişti → P_son silinir; DİNLE'ye giriş → bölüt başı (a_sil_g8, w_hi_g8, seg_a0); kelime geldi →
    clarify_block açılır, çalmamış klip düşer (cancel + decision{silent_cancel}); klip çalması bitti → clarify_sys None; link.down → bekleyen
    klip unutulur (istemci gitti)."""
    if s1 is s0 and not cmds: return s1, cmds
    kev = key(ev); ch = {}; out = list(cmds)
    if s1.turn != s0.turn:
        ch.update(cls=None, cls_tail=(), cls_sig=(), p_son_np=None, p_son_p=None, c_latch=None, last_w=None, turn_voiced=0)
    s1 = _s5_brsync(s0, s1)
    if s1.st == St.DINLE and s0.st != St.DINLE:
        ch.update(a_sil_g8=s0.a_sil if (s0.st == St.SESSIZLIK and kev == "vad.start") else None, w_hi_g8=s1.w_hi,
                  seg_a0=ev["body"]["a_est"] if kev == "vad.start" else ev["a"])
    k = s1.clarify_sys
    if k is not None and s0.clarify_sys == k and s0.playing == k and s1.playing != k:
        ch["clarify_sys"] = None; k = None                        # klip çalındı ya da kesildi
    if _s5_words_cmd(cmds):
        ch["clarify_block"] = False
        if k is not None and s1.playing != k:
            ch.update(clarify_sys=None)
            if s1.prep == k: ch.update(prep=None, a_prep=None)
            if s1.ready == k: ch.update(ready=None)
            why = "s5: kelime geldi, çalmamış 'Efendim?' düştü"
            out += [_cmd(s1, "cancel", {"sys": k, "reason": why}, a=ev["a"], sys=k),
                    _cmd(s1, "decision", {"kind": "silent_cancel", "why": why}, a=ev["a"], sys=k)]
            k = None
    if kev == "link.down" and k is not None and s1.st == St.BOSTA and s1.playing != k:
        ch.update(clarify_sys=None)
        if s1.prep == k: ch.update(prep=None, a_prep=None)
        if s1.ready == k: ch.update(ready=None)
    return (dc.replace(s1, **ch) if ch else s1), out


def _s5_wrap(h):
    def f(s, ev):
        s1, cmds = h(s, ev)
        return _s5_post(s, ev, s1, cmds)
    f.__name__ = f"s5[{getattr(h, '__name__', 'h')}]"; f.inner = h
    return f


def _s5_g2(s, ev):                                 # * + asr_chunk: S4 G2 / G9 / G12; son kelime, mandal, last_tok_a
    s1, cmds = _s4_g2(s, ev)
    b = ev["body"]; wf = [(int(i), w) for i, w in b["words_final"]]
    if (b.get("tokens_new") or wf) and ev["a"] is not None: s1 = dc.replace(s1, last_tok_a=ev["a"])
    user = (s.st in (St.BOSTA, St.DINLE, St.SESSIZLIK) and not s.konus_kalan) or (s.st in (KE, DE) and s1.st == St.DINLE)
    if user and wf:
        i, w = max(wf)
        if i + 1 >= s.w_hi: s1 = dc.replace(s1, last_w=w)
        s1 = _s5_release(s1, [i for i, _ in wf])
    return s1, cmds


def _s5_g4(s, ev):                                 # SESSİZLİK + ear_flush: S4 G4h / G5h + sınıf (dolgu biti bu flush'tan)
    s1, cmds = _s4_g4(s, ev)
    if s1 is s or s1.sil_done: return s1, cmds
    s1 = _s5_release(_s5_brsync(s, s1), [i for i, _ in ev["body"]["words"]])
    return _s5_reclass(s1, vnt=ev["body"].get("voiced_no_token_ms")), cmds


def _s5_bout(s, ev):                               # (dal) + brain_out: S3 GPh; dalın fork_decode'u P_son'u getirir → sınıf (yalnız yükselir)
    s1, cmds = _s3_bout(s, ev)
    b = ev["body"]
    if b["op"] == "fork_decode" and s.br is not None and ev["sys"] == s.br and s.playing is None and s1.br == s.br and not _bout_err(b):
        s1 = dc.replace(s1, p_son_np=b.get("p_son_np"), p_son_p=b.get("p_son_p"))
        if s1.st == St.SESSIZLIK and s1.fl_k is not None and not s1.sil_done: s1 = _s5_reclass(s1)
    return s1, cmds


def _s5_tts_chunk(s, ev):                          # * + tts_chunk: "Efendim?" klibi istemcide tutuluyor; değilse S3
    b = ev["body"]; k = s.clarify_sys
    if k is not None and b["sys"] == k and b.get("chunk", 0) == 0 and s.prep == k and s.playing != k:
        return dc.replace(s, prep=None, a_prep=None, ready=k), []
    return _s3_tts_chunk(s, ev)


def _s5_g3(s, ev):                                 # DİNLE + vad.end: S3 G3 / G10 + G10a / G10b / G27 (§4.6)
    b = ev["body"]; P = s.pol; v = b.get("voiced_ms") or 0
    no_new = s.w_hi == s.w_hi_g8
    seg = None if s.seg_a0 is None else (b["a_est"] - s.seg_a0) / MS
    s1, cmds = _s3_g3(s, ev); cmds = list(cmds)
    if v >= P.noise_ms and no_new and (s.last_tok_a is None or s.seg_a0 is None or s.last_tok_a < s.seg_a0):      # G27
        if s.a_sil_g8 is not None: s1 = dc.replace(s1, a_sil=s.a_sil_g8)
        cmds.append(_cmd(s1, "decision", {"kind": "noise", "why": f"s5 G27: {v} ms sesli, token yok (gürültü; s etkilenmez)"}, a=ev["a"]))
        return s1, cmds
    s1 = dc.replace(s1, turn_voiced=s.turn_voiced + v)
    if s.br is None or not no_new or s.a_sil_g8 is None or (seg is not None and seg > P.g10_seg_ms): return s1, cmds
    if P.filler_g10a_ms <= v <= P.g10_seg_ms:                                                                     # G10a
        bits = tuple(s.cls_sig[:3]) if len(s.cls_sig) == 4 else (None, None, None)
        s1 = dc.replace(s1, cls="C", c_latch=s.c_latch if s.c_latch is not None else _s5_horizon(s), cls_sig=bits + (True,))
        cmds.append(_cmd(s1, "decision", {"kind": "filler_upgrade", "why": f"s5 G10a: dal {s.br}, {v} ms sesli, yeni kelime yok → C"},
                         a=ev["a"], sys=s.br))
    elif v < P.filler_g10a_ms:                                                                                     # G10b
        s1 = dc.replace(s1, a_sil=min(b["a_est"], s.a_sil_g8 + P.g10b_ext_ms * MS))
    return s1, cmds


def _s5_clarify(s, a_now, sm):
    """G6c ("Efendim?", D5 istisnası). None → uygulanmaz (S4 G6'ya düşer); değilse (s', komutlar)."""
    P = s.pol; k = s.clarify_sys
    if s.sil_done or sm is None or s.fl_k is None or s.br is not None or s.playing is not None: return None
    ws = _s3_tail(s); _, _, nw = _t0_parts(s, ws)
    if s.turn_words + nw: return None
    if k is None:
        if s.vad_on or s.clarify_block or s.turn_voiced < P.clarify_ms or sm * 1000 < P.W_A * SR: return None
        k = s.sys_next
        s1 = dc.replace(s, sys_next=k + 1, clarify_sys=k, clarify_block=True, prep=k, a_prep=a_now, ready=None)
        why = f"s5 D5: 0 kelime, sesli {s.turn_voiced} ms ≥ {P.clarify_ms}, s={sm} örnek ≥ W_A={P.W_A} ms; W_B'de çalınır"
        return s1, [_cmd(s1, "decision", {"kind": "clarify", "why": why}, a=a_now, sys=k),
                    _cmd(s1, "tts_req", {"sys": k, "chunk": 0, "text": CLARIFY_TEXT, "last": True}, a=a_now, sys=k)]
    if s.vad_on: return s, []
    if s.ready != k:
        if s.prep == k and s.a_prep is not None and a_now - s.a_prep <= P.tts_ms * MS: return s, []
        s1 = dc.replace(s, clarify_sys=None, sil_done=True, **({"prep": None, "a_prep": None} if s.prep == k else {}))
        why = f"s5: 'Efendim?' klibi {P.tts_ms} ms'de gelmedi (şüphedeysen sus)"
        return s1, [_cmd(s1, "cancel", {"sys": k, "reason": why}, a=a_now, sys=k), _cmd(s1, "decision", {"kind": "silent", "why": why}, a=a_now)]
    if sm * 1000 < P.W_B * SR: return s, []
    o_t = a_now + P.o_lead
    pre = [_cmd(s, "brain_cmd", _bc("drop", 1), a=a_now)] if s.seq1 else []
    s1 = dc.replace(s, **{**_REPLY0, **_S4_0, **dict(st=KE, sil_done=True, barge=False, playing=k, o_play=o_t, ready=None, prep=None,
                    a_prep=None, seq1=False, text_done=True, n_chunks=1, chunk_tok=(0,), w_hold=(), cls="bos", e_until=o_t + P.E * MS)})
    cmds = pre + [_cmd(s1, "play", {"sys": k, "policy": P.play_policy(), "o_target": o_t}, a=a_now, o=o_t, sys=k)]
    return _go(s, s1, "G6c", a_now, cmds, {"cls": "bos", "n_words": 0})


def _s5_g6(s, ev):                                 # SESSİZLİK + tick: G6c ("Efendim?") ya da S4 G6e, eşik W_sınıf
    a_now = ev["body"]["a_now"]; s = dc.replace(s, a_now=a_now); P = s.pol
    r = _s5_clarify(s, a_now, s.s_smp())
    if r is not None: return r
    if s.fl_k is not None and not s.sil_done: s = _s5_reclass(s)
    c = s.cls or "B"
    W = P.W_B if c == "bos" else {"A": P.W_A, "B": P.W_B, "C": P.W_C}[c]
    if s.replay_pend: W = max(W, P.W_B)            # G13a: W := max(W_sınıf, W_B) (§4.6)
    s1, cmds = _s4_g6(s, ev, W)
    if not any(x["type"] == "play" for x in cmds): return s1, cmds
    bits = s.cls_sig if len(s.cls_sig) == 4 else (None, None, None, None)
    sig = {"cls": c, "p_son_np": s.p_son_np, "p_son_p": s.p_son_p, "punct": bits[0], "veto": bits[1], "morph": bits[2], "filler": bits[3]}
    out = []
    for x in cmds:
        if x["type"] == "turn_state": x = dict(x, body={**x["body"], "signals": {**x["body"]["signals"], **sig}})
        elif x["type"] == "decision" and x["body"]["kind"] in ("take", "replay"):
            x = dict(x, body={**x["body"], "why": f"s5 sınıf {c} (W {W} ms): " + (x["body"].get("why") or "")})
        out.append(x)
    return s1, out


def _s5_g13(s, ev):                                # DURAKLADI-ERKEN + vad.end: "Efendim?" çalarken G13a yerine iptal (G13c); değilse S4
    if s.playing is not None and s.playing == s.clarify_sys and (ev["body"].get("voiced_ms") or 0) >= 150:
        return _t0_abort(dc.replace(s, vad_on=False), ev["a"], f"s5: 'Efendim?' sırasında {ev['body'].get('voiced_ms')} ms kelimesiz ses; "
                         "klip baştan çalınmaz", "G13c")
    return _s4_g13(s, ev)


def _s5_refuse(s, ev):                             # KONUŞ-ERKEN + local{refuse}: "Efendim?" başlama korumasıyla başlamadı → DİNLE (klip düşer)
    b = ev["body"]
    if s.playing is None or b["sys"] != s.playing or b.get("reason") != "guard" or s.playing != s.clarify_sys: return _s4_refuse(s, ev)
    k = s.playing; why = "s5 G8g: başlama koruması, 'Efendim?' düştü"
    s1 = dc.replace(s, **_REPLY0, **_S4_0, st=St.DINLE, seg=s.seg + 1, vad_on=True, a_sil=None, **_sil_reset())
    return _go(s, s1, "G8g", ev["a"], [_cmd(s1, "cancel", {"sys": k, "reason": why}, a=ev["a"], sys=k),
                                       _cmd(s1, "decision", {"kind": "silent_cancel", "why": why}, a=ev["a"], sys=k)])


# ================================================================ S6: araya girme ve kullanıcının geri bildirimi (MIMARI §7 S6, §4.6 G15–G22, §4.9)
# s6 = s5 + KISIK / DURAKLADI-GEÇ (report/mimari/s6/PLAN.md §2). Erken pencereden sonra (KONUŞ) istemci, kullanıcı sesi başlayınca sunucuyu
# beklemeden kısar (local{duck}); sesli süre T_stop'u aşarsa duraklatır (local{pause, t_stop}). Kelime kararını sunucu verir:
#   G15  KONUŞ + local{duck} (çalan sys)            → KISIK; araya girme kelimeleri (indeks ≥ b_lo) b_words'e bekletilir, seq0'a yazılmaz
#   G18  KISIK / DURAKLADI-GEÇ + durdurma sözcüğü (asr_chunk.words_final ya da flush) → G21 yolu
#   G16  KISIK + ear_flush{vad_end} (bölüt T_stop'tan kısa bitti) ya da g16_wait_ms'de flush gelmedi: GB dışı ≥1 kelime → G21 yolu;
#        yoksa unduck → KONUŞ (GB kelimeleri bağlama yazılmaz, w_drop)
#   G16t KISIK + local{unduck, timeout}             istemci 450 ms'de sunucu kararı görmedi, kendisi açtı → KONUŞ (kayıt)
#   G17  KISIK + local{pause, t_stop}               → DURAKLADI-GEÇ (pause_a, o_from); üretim durur
#   G19  KISIK + tick, g19_ms kısık ve karar yok    unduck → KONUŞ
#   G20  DURAKLADI-GEÇ + ear_flush{vad_end}, ses ≤ g20_ms, kelime yok ya da hepsi GB → resume(o_from) → KONUŞ
#   G22  DURAKLADI-GEÇ + tick, ses bitti, g22_ms içinde kelime yok (flush gelmedi) → resume → KONUŞ
#   G21  DURAKLADI-GEÇ + GB dışı ≥1 kelime ∨ ses > g20_ms ∨ durdurma sözcüğü: cancel(sys) + decision{yield} + commit(kuyruk + nokta, heard =
#        tamamı çalınmış parçaların token'ı, cut = "…"); yeni kullanıcı sırası (turn + 1): bekletilen kelimeler append(USER_OPEN + …) →
#        DİNLE (ses sürüyorsa) ya da SESSİZLİK (a_sil = bölüt sonu; oradan S5 kuralı)
#   KISIK / DURAKLADI-GEÇ + playback_pos{idle} (cevap bu arada bitti): G23 commit'i + bekletilen kelimeler yeni sıraya (G23b)
# Durdurma sözcükleri (G18): dur, sus, bekle, bir saniye, bi saniye, hayır, yok, dinle, pardon. Yankı-metin süzgeci kapalı (§4.12).
# 22 Ara: "GB dışı kelime" kararları s6_kes'ten: tek, araya girme sözcüğü olmayan kelime GB sayılır; akan çıktıda tek kelime flush'ı bekler.
KI, DG = St.KISIK, St.DURAKLADI_GEC
STOP_WORDS = frozenset(_nw(w) for w in ("dur", "sus", "bekle", "hayır", "yok", "dinle", "pardon"))
STOP_PAIRS = frozenset({("bir", "saniye"), ("bi", "saniye")})


def s6_stop(words):
    """Kelime listesinde (sıralı, ham) durdurma sözcüğü ya da ikilisi var mı (G18)."""
    n = [_nw(w) for w in words]
    return any(w in STOP_WORDS for w in n) or any((a, b) in STOP_PAIRS for a, b in zip(n, n[1:]))


def s6_non_gb(words):
    """GB sözlüğü dışında, boş olmayan kelime var mı (G16 / G21)."""
    return any(_nw(w) and _nw(w) not in GB_WORDS for w in words)


# 22 Ara (S8 sınav 2: GB'de sürdürme 12/15; kayıplar "anladım"→"olmadım", "hı hı"→"ya", ara çıktı "anladı."): sistem konuşurken söylenen
# TEK kelime, durdurma / araya girme sözcüğü değilse GB sayılır (kulak kısa onayları sık yanlış yazıyor). Süre sınırı zaten var: KISIK'ta
# bölüt T_stop'tan, DURAKLADI-GEÇ'te g20_ms'den uzunsa bu yola hiç gelinmez (G21 ses kuralı). Akan çıktıda tek kelime için flush beklenir.
ARAYA_WORDS = STOP_WORDS | frozenset(_nw(w) for w in ("ama", "neden", "niye", "nasıl", "ne", "yeter", "kes", "hop", "dakika", "saniye"))


def s6_kes(words):
    """Bekletilen kelimeler cevabı kesmeli mi (G16 / G18 / G21): durdurma sözcüğü, ya da GB dışı kelime — tek ve araya girme sözcüğü
    olmayan bir kelime hariç (22 Ara)."""
    if s6_stop(words): return True
    dolu = [w for w in words if _nw(w)]; dis = [w for w in dolu if _nw(w) not in GB_WORDS]
    if not dis: return False
    if len(dolu) == 1 and _nw(dis[0]) not in ARAYA_WORDS: return False
    return True


def _s6_heard(s):
    """Defter v0, parça düzeyi (PLAN §2.4): tamamı çalınmış parçaların (play_idx'ten öncekiler) token sayısı."""
    return s.chunk_tok[s.play_idx - 1] if 0 < s.play_idx <= len(s.chunk_tok) else 0


def _s6_heard_v1(s, a):
    """Defter v1 (23 Kas; 89 ölçümü runs/s6/rapor/defter.json: v0 ±1 kelimede %27,5, v1 %98,2): duyulan konum (DURAKLADI-GEÇ'te o_from, değilse
    son playback_pos.o_item + o andan bu yana geçen örnek) → (tamamı çalınmış parça sayısı f, o anki parçada bitişi konumdan önce olan kelimeler).
    Döner (heard token, heard_txt) ya da bilgi eksikse None (v0'a düşülür)."""
    k = s.playing
    if k is None or s.dt_sys != k or not s.dt_ch: return None
    if s.st == St.DURAKLADI_GEC and s.o_from is not None: pos = int(s.o_from)
    elif s.dt_pos is not None and s.dt_pos[0] == k and a is not None and s.dt_pos[2] is not None:
        pos = int(s.dt_pos[1]) + max(0, int(a) - int(s.dt_pos[2]))
    else: return None
    cum = 0; f = 0
    for n, _ in s.dt_ch:
        if cum + n > pos: break
        cum += n; f += 1
    if f > len(s.chunk_tok): return None
    tok = s.chunk_tok[f - 1] if f > 0 else 0
    txt = " ".join(w for w, e in s.dt_ch[f][1] if e <= pos - cum) if f < len(s.dt_ch) else ""
    return tok, txt


def _s6_add(s, ev_words):
    """Araya girme kelimelerini (indeks ≥ b_lo) b_words'e kat (indeks başına son geliş; flush kesinleştirir)."""
    d = {int(i): w for i, w in s.b_words}
    for i, w in ev_words:
        if int(i) >= s.b_lo: d[int(i)] = w
    return dc.replace(s, b_words=_tuplify([[i, w] for i, w in sorted(d.items())]))


def _s6_g15(s, ev):                                # KONUŞ + local{duck} (çalan sys)
    b = ev["body"]
    if s.playing is None or b.get("sys") != s.playing: return s, []
    a = b.get("a") if b.get("a") is not None else ev["a"]
    lo = max([s.k_seq0, s.w_hi] + ([] if s.tail_max is None else [s.tail_max + 1]))
    a0 = s.bseg_a0 if (s.vad_on and s.bseg_a0 is not None and s.bseg_a0 <= (a if a is not None else s.bseg_a0)) else a
    s1 = dc.replace(s, st=KI, duck_a=a, b_lo=lo, b_words=(), bseg_a0=a0, bseg_end=None, b_flushed=False, vad_on=True, barge=True)
    return _go(s, s1, "G15", ev["a"])


def _s6_konus_vad(s, ev):                          # KONUŞ + vad.*: T0 kaydı + araya girme bölütünün başı (G15'in bseg_a0'ı; kısma bundan sonra gelir)
    s1, c = _konus_vad(s, ev)
    return dc.replace(s1, bseg_a0=ev["body"]["a_est"] if ev["body"]["ev"] == "start" else None), c


def _s6_g2(s, ev):                                 # * + asr_chunk: KONUŞ-ERKEN'de VAD konuşma görmediyse kuyruk dışı kelimeler yankı (G12 yok); değilse S5
    """23 Kas (88 bulgusu): seda yankı artığından kelime çıkarıyor ('bu', 'iyi', 'ya'), istemci VAD'ı sessizken; S4 G12 bunları kullanıcı
    sözü sayıp cevabı erken pencerede iptal ediyordu (220 oturumun 27'si). Kural: bu çalmada (uv_a ≥ o_play) vad.start yoksa ve VAD sessizse kuyruk
    dışı kelime kullanıcıya ait sayılmaz: w_drop'a sayılır, w_hi ilerler (T0 KONUŞ kuralı, §2.0 f). Kuyruk kelimeleri S4'teki gibi bekletilir."""
    user = s.vad_on or (s.uv_a is not None and s.o_play is not None and s.uv_a >= s.o_play)
    if s.st != KE or s.playing is None or user: return _s5_g2(s, ev)
    tail = {int(i) for i, _ in s.tail_ws}; wf = [[i, w] for i, w in ev["body"]["words_final"]]
    echo = [x for x in wf if int(x[0]) not in tail and int(x[0]) >= max(s.k_seq0, s.w_hi)]
    if not echo: return _s5_g2(s, ev)
    s = dc.replace(s, w_drop=s.w_drop + len(echo), w_hi=max([s.w_hi] + [int(i) + 1 for i, _ in echo]))
    return _s5_g2(s, dict(ev, body={**ev["body"], "words_final": [x for x in wf if x not in echo]}))


def _s6_vad(s, ev):                                # KISIK / DURAKLADI-GEÇ + vad.*: bölüt sınırları
    b = ev["body"]
    if b["ev"] == "start": return dc.replace(s, vad_on=True, barge=True, bseg_a0=b["a_est"], bseg_end=None, b_flushed=False), []
    return dc.replace(s, vad_on=False, bseg_end=b["a_est"], a_sil=b["a_est"]), []


def _s6_unduck(s, a, reason, why):
    """KISIK → KONUŞ: sesi geri aç (G16 / G19). Bekletilen (GB) kelimeler bağlama yazılmaz (w_drop), k_seq0 ilerlemez (G23 commit'i kuyruğu
    yazar; T0 KONUŞ kuralı: KONUŞ'ta söylenen kelime dinlenmez, §2.0 f)."""
    if s.playing is None: return _t0_abort(s, a, why + " (çalan sys yok)", reason)        # savunma (olağan akışta yok)
    k = s.playing
    s1 = dc.replace(s, st=St.KONUS, w_drop=s.w_drop + len(s.b_words), **_S6_0)
    cmds = [_cmd(s1, "unduck", {"sys": k}, a=a, sys=k), _cmd(s1, "decision", {"kind": "resume", "why": why[:200]}, a=a, sys=k)]
    s2, c2 = _t0_pump(s1, a)
    return _go(s, s2, reason, a, cmds + c2)


def _s6_resume(s, a, reason, why):
    """DURAKLADI-GEÇ → KONUŞ: kaldığı yerden (G20 / G22)."""
    if s.playing is None: return _t0_abort(s, a, why + " (çalan sys yok)", reason)        # savunma (olağan akışta yok)
    k = s.playing
    s1 = dc.replace(s, st=St.KONUS, w_drop=s.w_drop + len(s.b_words), pause_a=None, **_S6_0)
    cmds = [_cmd(s1, "resume", {"sys": k, "o_from": int(s.o_from or 0)}, a=a, sys=k),
            _cmd(s1, "decision", {"kind": "resume", "why": why[:200]}, a=a, sys=k)]
    s2, c2 = _t0_pump(s1, a)
    return _go(s, s2, reason, a, cmds + c2)


def _s6_newturn_words(s1, words, a):
    """Yeni kullanıcı sırasının bekletilen kelimeleri: tek append(USER_OPEN + …). Döner (s', komutlar)."""
    ws = [(int(i), w) for i, w in words if int(i) >= s1.k_seq0]
    if not ws: return s1, []
    txt = (T0_USER_OPEN if s1.need_open else ("" if s1.after_open else " ")) + " ".join(w for _, w in ws)
    s2 = dc.replace(s1, need_open=False, after_open=False, turn_words=s1.turn_words + len(ws), k_seq0=ws[-1][0] + 1,
                    w_hi=max(s1.w_hi, ws[-1][0] + 1))
    return s2, [_cmd(s2, "brain_cmd", _bc("append", 0, text=txt), a=a)]


def _s6_yield(s, a, why, reason="G21"):
    """G21 (G16 / G18 de buraya): cevap kesilir; duyulan önek + "…" bağlama; bekletilen kelimeler yeni sıra."""
    k = s.playing; words = s.b_words; heard = _s6_heard(s); clar = s.clarify_sys is not None and k == s.clarify_sys
    v1 = _s6_heard_v1(s, a); htxt = None
    if v1 is not None: heard, htxt = v1
    lo = s.b_lo
    s0 = dc.replace(s, k_seq0=min(s.k_seq0, lo) if words else s.k_seq0, w_hi=lo if words else s.w_hi)   # _t0_after k_seq0'ı w_hi'ye taşır
    s0 = dc.replace(s0, barge=True)
    def mk(s1):
        out = [] if k is None else [_cmd(s1, "cancel", {"sys": k, "reason": why[:200]}, a=a, sys=k),
                                    _cmd(s1, "decision", {"kind": "yield", "why": why[:200]}, a=a, sys=k)]
        if s.seq1 and not clar:
            ex = {"heard_txt": htxt} if htxt else {}
            out.append(_cmd(s1, "brain_cmd", _bc("commit", 0, text=s.commit_text or "", heard=int(heard), cut=s.pol.cut_mark, **ex), a=a, sys=k))
        return out
    s1, cmds = _t0_after(s0, a, reason, mk)
    s1 = dc.replace(s1, k_seq0=max(s1.k_seq0, lo), konus_kalan=False, **_S6_0)
    if s1.st == St.SESSIZLIK and s.bseg_end is not None: s1 = dc.replace(s1, a_sil=s.bseg_end)
    s2, c2 = _s6_newturn_words(s1, words, a)
    return s2, cmds + c2


def _s6_words(s, ev):                              # KISIK / DURAKLADI-GEÇ + asr_chunk: bekletme, G18, (DURAKLADI-GEÇ) G21
    b = ev["body"]; wf = [(int(i), w) for i, w in b["words_final"]]
    s = dc.replace(s, w_hi=max([s.w_hi] + [i + 1 for i, _ in wf]))
    if b.get("tokens_new") or wf: s = dc.replace(s, last_tok_a=ev["a"])
    s1 = _s6_add(s, wf); ws = [w for _, w in s1.b_words]
    if s6_stop(ws): return _s6_yield(s1, ev["a"], f"s6 G18: durdurma sözcüğü ({' '.join(ws)[:80]})", "G18")
    if s.st == DG and s6_kes(ws): return _s6_yield(s1, ev["a"], f"s6 G21: GB dışı kelime ({' '.join(ws)[:80]})")
    return s1, []


def _s6_flush(s, ev):                              # KISIK / DURAKLADI-GEÇ + ear_flush{vad_end}: G16 / G18 / G20 / G21
    b = ev["body"]
    if b["kind"] != "vad_end" or s.bseg_end is None or s.b_flushed: return s, []
    s1 = dc.replace(_s6_add(s, [(int(i), w) for i, w in b["words"]]), b_flushed=True); ws = [w for _, w in s1.b_words]
    if s6_stop(ws): return _s6_yield(s1, ev["a"], f"s6 G18: durdurma sözcüğü ({' '.join(ws)[:80]})", "G18")
    if s6_kes(ws):
        return _s6_yield(s1, ev["a"], f"s6 {'G16' if s.st == KI else 'G21'}: GB dışı kelime ({' '.join(ws)[:80]})", "G16" if s.st == KI else "G21")
    why = "kelime yok" if not ws else (f"yalnız GB ({' '.join(ws)[:60]})" if not s6_non_gb(ws) else f"tek kelime, GB sayıldı ({' '.join(ws)[:60]})")
    if s.st == KI: return _s6_unduck(s1, ev["a"], "G16", f"s6 G16: kısa bölüt, {why}")
    return _s6_resume(s1, ev["a"], "G20", f"s6 G20: {why}")


def _s6_ki_tick(s, ev):                            # KISIK + tick: canlılık (T0 G23t), G16 yedeği (flush gelmedi), G19
    s1, c = _t0_g23t(s, ev)
    if c or s1.st != KI: return s1, c
    a = s1.a_now; P = s1.pol; ws = [w for _, w in s1.b_words]
    if not s1.vad_on and s1.bseg_end is not None and not s1.b_flushed and a - s1.bseg_end >= P.g16_wait_ms * MS:
        if s6_kes(ws): return _s6_yield(s1, a, f"s6 G16: flush {P.g16_wait_ms} ms'de gelmedi, GB dışı kelime", "G16")
        return _s6_unduck(s1, a, "G16", f"s6 G16: flush {P.g16_wait_ms} ms'de gelmedi, kelime yok ya da yalnız GB")
    if s1.duck_a is not None and a - s1.duck_a >= P.g19_ms * MS:
        return _s6_unduck(s1, a, "G19", f"s6 G19: {P.g19_ms} ms kısık, karar yok")
    return s1, []


def _s6_g17(s, ev):                                # KISIK + local{pause, t_stop} (çalan sys)
    b = ev["body"]
    if s.playing is None or b.get("sys") != s.playing or b.get("reason") != "t_stop": return s, []
    s1 = dc.replace(s, st=DG, pause_a=b.get("a") if b.get("a") is not None else ev["a"], o_from=b.get("o"))
    return _go(s, s1, "G17", ev["a"])


def _s6_g16t(s, ev):                               # KISIK + local{unduck, timeout}: istemci kendisi açtı
    b = ev["body"]
    if s.playing is None or b.get("sys") != s.playing: return s, []
    s1 = dc.replace(s, st=St.KONUS, w_drop=s.w_drop + len(s.b_words), **_S6_0)
    return _go(s, s1, "G16t", ev["a"], [_cmd(s1, "decision", {"kind": "resume", "why": "s6 G16t: istemci zaman aşımıyla sesi açtı"},
                                             a=ev["a"], sys=s.playing)])


def _s6_dg_tick(s, ev):                            # DURAKLADI-GEÇ + tick: G21 (ses > g20_ms), G22, duraklama canlılığı
    a = ev["body"]["a_now"]; s = dc.replace(s, a_now=a); P = s.pol
    if s.vad_on and s.bseg_a0 is not None and a - s.bseg_a0 > P.g20_ms * MS:
        return _s6_yield(s, a, f"s6 G21: ses {P.g20_ms} ms'yi aştı")
    if not s.vad_on and s.bseg_end is not None and not s.b_flushed and a - s.bseg_end >= P.g22_ms * MS:
        ws = [w for _, w in s.b_words]
        if s6_kes(ws): return _s6_yield(s, a, "s6 G21: flush gelmedi, GB dışı kelime")
        return _s6_resume(s, a, "G22", f"s6 G22: ses bitti, {P.g22_ms} ms kelime yok")
    ref = s.pause_a if s.pause_a is not None else max([x for x in (s.o_play, s.o_seen, s.duck_a) if x is not None], default=None)
    if ref is None or a - ref > P.live_ms * MS:
        return _t0_abort(s, a, f"s6: duraklama {P.live_ms} ms'yi aştı (karar yok)", "G23t")
    return s, []


def _s6_idle(s, ev):                               # KISIK / DURAKLADI-GEÇ + playback_pos{idle}: cevap bitti (G23b)
    if s.playing is None or ev["body"]["sys"] != s.playing or not s.text_done: return s, []
    words = s.b_words; lo = s.b_lo
    s0 = dc.replace(s, k_seq0=min(s.k_seq0, lo) if words else s.k_seq0, w_hi=lo if words else s.w_hi, barge=s.barge or bool(words))
    s1, cmds = _t0_after(s0, ev["a"], "G23", lambda s1: [_commit_cmd(s1, s, s.gen_n, ev["a"])] if s.seq1 else [])
    s1 = dc.replace(s1, k_seq0=max(s1.k_seq0, lo), konus_kalan=False, **_S6_0)
    if s1.st == St.SESSIZLIK and s.bseg_end is not None: s1 = dc.replace(s1, a_sil=s.bseg_end)
    s2, c2 = _s6_newturn_words(s1, words, ev["a"])
    return s2, cmds + c2


def _s6_g24(s, ev):                                # * + link{down}: S3 G24 + S6 alanları
    s1, c = _s3_g24(s, ev)
    return (dc.replace(s1, **_S6_0) if s1 is not s else s1), c


# ---------------------------------------------------------------- S11a: yazılı girdi (30 Kas 2026; s11/S11_plan.md)
# Kullanıcı kararı: yazı (insan ya da program: kanca, komut sonucu) canlı sesli sohbeti KESMEZ. user_text kuyruğa girer; sıra boşalınca
# (BOŞTA, ya da kararı verilmiş bir SESSİZLİK; ses yok, açık dal / seq1 / bekleyen bağlam kırpma yok) bekleyen bütün yazılar TEK kullanıcı
# sözü olarak, söz sonu beklemesi olmadan alınır (yazı bitmiş sözdür; W_A/B/C sese özgü). kes=true: çalan cevap kesilir (decision{yield},
# duyulan kısım commit), sonra aynı yol. Kullanıcının sesli sözü hiçbir zaman kesilmez. Sesli kayıtların tekrarı değişmez (txt_q hep boş).
_TXT_KONUS = (St.KONUS, St.KONUS_ERKEN, St.KISIK, St.DURAKLADI_ERKEN, St.DURAKLADI_GEC)
_TXT_P = ".?!"


def txt_hazir(s):
    """Bekleyen yazı şimdi alınabilir mi (saf)."""
    if not s.txt_q or s.vad_on or s.seq1 or s.br is not None or s.need_rebuild or s.clarify_sys is not None: return False
    if s.playing is not None or s.prep is not None or s.ready is not None: return False
    return s.st == St.BOSTA or (s.st == St.SESSIZLIK and s.sil_done)


def _txt_parts(s, texts):
    """Yazılar → (kuyruk_np, nokta, kelime sayısı): sonundaki noktalama ayrılır (.?! yoksa "."); başlık USER_OPEN / boşluk G2'deki gibi.
    S9: araç sonucu (<tool_response> blokları, user_text arac=true) olduğu gibi; 'nokta' kapanış etiketi (şablon biçimi)."""
    if texts and texts[0].startswith(ARAC_YANIT):
        t = "\n".join(texts); kap = "</tool_response>"
        body, pn = (t[:-len(kap)], kap) if t.endswith(kap) else (t[:-1], t[-1:])
        return (T0_USER_OPEN if s.need_open else ("" if s.after_open else "\n")) + body, pn, len(body.split())
    t = " ".join(texts).strip(); k = len(t)
    while k > 0 and not t[k - 1].isalnum(): k -= 1
    body, p = t[:k], t[k:].strip()
    pn = next((c for c in reversed(p) if c in _TXT_P), ".")
    tail_np = (T0_USER_OPEN if s.need_open else ("" if s.after_open else " ")) + body
    return tail_np, pn, len(body.split())


def _txt_take(s, a):
    """Bekleyen yazılarla söz al (G6t'nin aynısı; kuyruk = yazı, karar beklemesiz). BOŞTA'dan yeni kullanıcı sırası açılır."""
    tail_np, pn, nw = _txt_parts(s, s.txt_q)
    if s.st == St.BOSTA: s = dc.replace(s, turn=s.turn + 1, seg=0, a_sil=None, **_sil_reset())
    k = s.sys_next; o_t = a + s.pol.o_lead
    s1 = dc.replace(s, st=St.KONUS, sys_next=k + 1, sil_done=True, seq1=True, barge=False, txt_q=(), turn_words=s.turn_words + nw,
                    need_open=False, after_open=False, **_REPLY0)
    s1 = dc.replace(s1, playing=k, o_play=o_t, tail_max=None, commit_text=tail_np + pn, gen_inflight=True, gen_max=s.pol.first_tok)
    cmds = [_cmd(s1, "decision", {"kind": "take", "why": f"metin: {nw} kelime yazılı söz (söz sonu beklemesi yok)"}, a=a, sys=k),
            _cmd(s1, "brain_cmd", _bc("fork_decode", 1, parts=[tail_np, pn, T0_POST]), a=a, sys=k),
            _cmd(s1, "brain_cmd", _bc("gen", 1, max_tok=s.pol.first_tok, new=True), a=a, sys=k),
            _cmd(s1, "play", {"sys": k, "policy": s.pol.play_policy(), "o_target": o_t}, a=a, o=o_t, sys=k)]
    return _go(s, s1, "G28m", a, cmds, {"n_words": s.turn_words + nw, "punct": True})


def _txt_kes(s, a):
    """kes=true ve cevap çalıyor: iptal yolu (cancel + decision{yield} + commit, heard = tamamı çalınmış parçalar)."""
    k = s.playing; heard = s.chunk_tok[s.play_idx - 1] if 0 < s.play_idx <= len(s.chunk_tok) else 0; htxt = None
    why = "metin: yazılı söz cevabı kesti (kes=true)"; clar = s.clarify_sys is not None and k == s.clarify_sys
    s6 = s.pol.profile == "s6"
    if s6:                                         # sesli araya girmeyle (G21) aynı: defter v1 duyulan konum + "…" işareti
        v1 = _s6_heard_v1(s, a)
        if v1 is not None: heard, htxt = v1
    def mk(s1):
        out = [_cmd(s1, "cancel", {"sys": k, "reason": why}, a=a, sys=k), _cmd(s1, "decision", {"kind": "yield", "why": why}, a=a, sys=k)]
        if s.seq1 and not clar:
            if s6: out.append(_cmd(s1, "brain_cmd", _bc("commit", 0, text=s.commit_text or "", heard=int(heard), cut=s.pol.cut_mark,
                                                       **({"heard_txt": htxt} if htxt else {})), a=a, sys=k))
            else: out.append(_commit_cmd(s1, s, heard, a))
        return out
    s1, cmds = _t0_after(s, a, "G28k", mk)
    return dc.replace(s1, txt_q=s.txt_q), cmds


def _user_text(s, ev):                             # * + user_text: kuyruğa; kes=true ise çalan cevap kesilir; hazırsa hemen söz
    b = ev["body"]; a = ev["a"]
    t = str(b.get("text") or "").strip() if b.get("arac") else " ".join(str(b.get("text") or "").split())   # S9: araç sonucu biçimiyle
    if not any(ch.isalnum() for ch in t) or s.pol.profile in ("s0a", "kayit"): return s, []   # D5: yalnız noktalama içerikli söz değil
    s1 = dc.replace(s, txt_q=s.txt_q + (t,)); cmds = []
    if a is None: return s1, []
    if b.get("kes") and s1.st in _TXT_KONUS and s1.playing is not None and not s1.vad_on:
        return _txt_kes(s1, a)                     # söz sonraki tikte (BOŞTA + tick): bir adımda tek durum geçişi (Inv chain)
    if txt_hazir(s1): return _txt_take(s1, a)
    return s1, cmds


def _txt_wrap(h):
    """BOŞTA / SESSİZLİK + tick: önce asıl satır (G25, G6…); o bir şey yapmadıysa ve yazı hazırsa söz al."""
    def f(s, ev):
        s1, c = h(s, ev)
        if c or s1.st != s.st or not txt_hazir(s1): return s1, c
        return _txt_take(s1, ev["body"]["a_now"])
    f.__name__ = f"txt[{getattr(h, '__name__', 'h')}]"; return f


B, D, S_, K = St.BOSTA, St.DINLE, St.SESSIZLIK, St.KONUS
HANDLERS = {
    (None, "tick"): _tick,
    (None, "vad"): _vad_flag,
    (None, "tts_chunk"): _tts_chunk,
    (None, "link.down"): _g24,
    (B, "vad.start"): _g1,
    (D, "vad.end"): _g3,
    (S_, "vad.start"): _g8,
    (S_, "tick"): _g6,
    (K, "vad"): _konus_vad,
    (K, "tick"): _g23t,
    (K, "local.refuse"): _g8r,
    (K, "playback_pos.idle"): _g23,
    (K, "playback_pos"): _konus_pos,
    # S1–S6'nın satırları buraya: (D, 'asr_chunk') G2, (S_, 'ear_flush') G4/G5, (St.KONUS_ERKEN, 'vad.start') G11, …
}
HANDLERS_T0 = {
    (None, "tick"): _tick,
    (None, "vad"): _vad_flag,
    (None, "link.up"): _t0_g0,
    (None, "link.down"): _t0_g24,
    (None, "asr_chunk"): _t0_g2,
    (None, "brain_out"): _t0_bout_any,
    (B, "vad.start"): _t0_g1,
    (B, "tick"): _t0_g25,
    (D, "vad.end"): _t0_g3,
    (S_, "vad.start"): _t0_g8,
    (S_, "ear_flush"): _t0_g4f,
    (S_, "tick"): _t0_g6,
    (K, "vad"): _konus_vad,
    (K, "tick"): _t0_g23t,
    (K, "brain_out"): _t0_gp,
    (K, "local.refuse"): _t0_refuse,
    (K, "playback_pos.idle"): _t0_g23,
    (K, "playback_pos"): _t0_pos,
}
HANDLERS_KAYIT = {k: v for k, v in HANDLERS_T0.items() if k[0] != K and k != (S_, "tick")}
HANDLERS_KAYIT[(S_, "tick")] = _tick                # kayit: söz alma yok
HANDLERS_KAYIT[(S_, "ear_flush")] = _kayit_g6s
HANDLERS_S3 = dict(HANDLERS_T0)                     # S3: T0'ın KONUŞ satırları aynen; dal satırları eklenir / değişir
HANDLERS_S3.update({(None, "link.down"): _s3_g24, (None, "asr_chunk"): _s3_g2, (None, "brain_out"): _s3_bout,
                    (None, "tts_chunk"): _s3_tts_chunk, (D, "vad.end"): _s3_g3, (S_, "ear_flush"): _s3_g4, (S_, "tick"): _s3_g6})
HANDLERS_S4 = dict(HANDLERS_S3)                     # S4: S3 + erken pencere (KONUŞ-ERKEN satırları T0 KONUŞ satırlarını izler)
HANDLERS_S4.update({(None, "asr_chunk"): _s4_g2, (S_, "tick"): _s4_g6, (S_, "ear_flush"): _s4_g4,
                    (KE, "vad"): _s4_vad, (KE, "tick"): _s4_g14, (KE, "brain_out"): _t0_gp, (KE, "local.pause"): _s4_g11,
                    (KE, "local.refuse"): _s4_refuse, (KE, "playback_pos.idle"): _t0_g23, (KE, "playback_pos"): _t0_pos,
                    (K, "local.pause"): _s4_g11,
                    (DE, "vad.start"): _s4_vad, (DE, "vad.end"): _s4_g13, (DE, "tick"): _s4_de_tick, (DE, "brain_out"): _t0_gp,
                    (DE, "playback_pos"): _t0_pos, (DE, "playback_pos.idle"): _t0_g23})
HANDLERS_S5 = dict(HANDLERS_S4)                     # S5: S4 + sınıf kuralı; her satır _s5_post defteriyle sarılır (_s5_wrap)
HANDLERS_S5.update({(None, "asr_chunk"): _s5_g2, (None, "brain_out"): _s5_bout, (None, "tts_chunk"): _s5_tts_chunk, (D, "vad.end"): _s5_g3,
                    (S_, "ear_flush"): _s5_g4, (S_, "tick"): _s5_g6, (DE, "vad.end"): _s5_g13, (KE, "local.refuse"): _s5_refuse})
for H_ in (HANDLERS_T0, HANDLERS_S3, HANDLERS_S4, HANDLERS_S5):   # S11a: yazılı girdi (kayit / s0a hariç)
    H_[(None, "user_text")] = _user_text
    for k_ in ((B, "tick"), (S_, "tick")): H_[k_] = _txt_wrap(H_[k_])
HANDLERS_S6 = {k_: getattr(v, "inner", v) for k_, v in HANDLERS_S5.items()}   # S6: S5 (sarmalayıcısız) + KISIK / DURAKLADI-GEÇ satırları
HANDLERS_S5 = {k_: _s5_wrap(v) for k_, v in HANDLERS_S5.items()}
HANDLERS_S6.update({(None, "link.down"): _s6_g24, (K, "local.duck"): _s6_g15, (K, "vad"): _s6_konus_vad,
                    (None, "asr_chunk"): _s6_g2,
                    (KI, "vad"): _s6_vad, (KI, "asr_chunk"): _s6_words, (KI, "ear_flush"): _s6_flush, (KI, "tick"): _s6_ki_tick,
                    (KI, "local.pause"): _s6_g17, (KI, "local.unduck"): _s6_g16t, (KI, "brain_out"): _t0_gp, (KI, "local.refuse"): _t0_refuse,
                    (KI, "playback_pos"): _t0_pos, (KI, "playback_pos.idle"): _s6_idle,
                    (DG, "vad"): _s6_vad, (DG, "asr_chunk"): _s6_words, (DG, "ear_flush"): _s6_flush, (DG, "tick"): _s6_dg_tick,
                    (DG, "brain_out"): _t0_gp, (DG, "playback_pos"): _t0_pos, (DG, "playback_pos.idle"): _s6_idle})
def _s6_wrap(h):
    """s6 defteri: her vad.start'ın a_est'i uv_a'ya (son kullanıcı sesi başı; _s6_g2'nin yankı koruması)."""
    def f(s, ev):
        s1, c = h(s, ev)
        if ev["type"] == "vad" and ev["body"]["ev"] == "start": s1 = dc.replace(s1, uv_a=ev["body"]["a_est"])
        elif ev["type"] == "tts_chunk":            # defter v1: parça uzunluğu ve TTS kelime bitişleri (sys başına, sırayla)
            b = ev["body"]; ent = (int(b["n"]), tuple((str(w), int(e)) for w, _, e in (b.get("words") or [])))
            if b["chunk"] == 0: s1 = dc.replace(s1, dt_sys=b["sys"], dt_ch=(ent,))
            elif b["sys"] == s1.dt_sys and b["chunk"] == len(s1.dt_ch): s1 = dc.replace(s1, dt_ch=s1.dt_ch + (ent,))
        elif ev["type"] == "playback_pos" and ev["body"].get("o_item") is not None and ev["body"].get("sys") is not None and ev.get("a") is not None:
            s1 = dc.replace(s1, dt_pos=(ev["body"]["sys"], int(ev["body"]["o_item"]), ev["a"]))
        return s1, c
    f.__name__ = f"s6[{getattr(h, '__name__', 'h')}]"; return f


HANDLERS_S6 = {k_: _s5_wrap(_s6_wrap(v)) for k_, v in HANDLERS_S6.items()}
TABLES = {"s0a": HANDLERS, "t0": HANDLERS_T0, "kayit": HANDLERS_KAYIT, "s3": HANDLERS_S3, "s4": HANDLERS_S4, "s5": HANDLERS_S5, "s6": HANDLERS_S6}


def key(ev):
    t = ev["type"]; b = ev["body"]
    if t == "vad": return f"vad.{b['ev']}"
    if t == "local": return f"local.{b['kind']}"
    if t == "playback_pos": return f"playback_pos.{b['state']}"
    if t == "link": return f"link.{b['state']}"
    return t


def handler(st, ev, profile="s0a"):
    k, t = key(ev), ev["type"]; H = TABLES[profile]
    return H.get((st, k)) or H.get((st, t)) or H.get((None, k)) or H.get((None, t)) or _yok


def step(s, ev):
    """Saf geçiş. gt ve src='harness' (D9), beyaz liste dışı tür ya da türe yabancı src istisna verir (events.turn_guard); geçerli
    her girdi işlenir (D8). Satır tablosu s.pol.profile ile seçilir (TABLES)."""
    E.turn_guard(ev)
    s1, cmds = handler(s.st, ev, s.pol.profile)(s, ev)
    return dc.replace(s1, n=s.n + 1), cmds


# ---------------------------------------------------------------- tekrar ve karşılaştırma
CANON_KEYS = ("type", "a", "o", "turn", "seg", "sys", "body")


def canon(x):
    """Komutun (ya da kayıttaki komut olayının) karşılaştırma biçimi: yedi alan, sıralı anahtarlı JSON. bytes → {"$bytes": n}."""
    return json.dumps({k: x[k] for k in CANON_KEYS}, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                      default=lambda v: {E.ELIDED: len(v)} if isinstance(v, (bytes, bytearray)) else str(v))


def wrap(cmd, t=None, sess=None):
    """Komut → şemalı olay (src='turn'). Canlı sunucu ve sanal saat (fakesys) bunu kullanır."""
    return E.make(cmd["type"], cmd["body"], src="turn", a=cmd["a"], o=cmd["o"], turn=cmd["turn"], seg=cmd["seg"], sys=cmd["sys"],
                  t=t, sess=sess)


# ---------------------------------------------------------------- değişmezler (§4.13)
class Inv:
    """Her step'ten sonra çağrılır: inv(s0, ev, s1, cmds). İhlaller self.viol (Counter) ve ilk örnekler self.ex'te.
    Durumludur (D4 için iptal edilmiş sys kümesi; S2: seq1'in açık olup olmadığı, D5 sayacı, sys başına parça sırası — komutlardan,
    sıra yöneticisinin kendi durum alanlarından BAĞIMSIZ izlenir); bir oturum = bir Inv. Profil s0.pol.profile'dan.
    Ortak: geçiş zinciri, turn/seg/sys tekdüzeliği, zarf, D1 (play yalnız SESSİZLİK + tick; backchannel yok), D4, o_target ≥ a_now,
    politika step'te değişmez ('pol').
    s0a  : D7'nin S0a biçimi (hiç beyin komutu yok); D6 play anında s ≥ W_A, VAD sessiz, sys hazır (ready).
    t0   : D3 (fork_decode açık seq1 varken yok; gen yalnız seq1 açıkken), D7 (rebuild yalnız yeni durum BOŞTA iken ve seq1 kapalıyken;
           DİNLE / SESSİZLİK'ten yalnız G0 = link.up), D5 (play'den önce o sıradan kelime: son play'den beri kelimeli append ya da bu
           adımın kuyruğu dolu; decision{silent} ile play aynı adımda yok), D6 (s ≥ W_A, VAD sessiz, sys = yeni ayrılan), 'T0' (take ⇔ play;
           ikisi de varsa aynı adımda fork_decode ve gen(new) var), 'T0f' (KONUŞ'ta seq0'a append yok, §2.0 f), 'tts' (tts_req yalnız
           çalan cevabın sys'i için, parça no'ları 0'dan ardışık, son parçadan ve commit / cancel'dan sonra parça yok), 'state' (komutların
           seq1'i durumun seq1 alanıyla tutarlı).
    kayit: D3, D7, 'kayit' (take / play / tts_req yok; fork_decode'lu adım seq1 kapalı biter: fork_decode ile drop aynı adımda), 'state'.
    s3 / s4: D5 (play'den önce kelime ya da kuyruklu çatal), D6 (play hazır dalın), 'S3' / 'S4' (take [+ replay] ⇔ play; S4 play → KONUŞ-ERKEN).
    s5   : s4'ün bütün denetimleri + SINIFA DUYARLI D6 ve D5'in "Efendim?" istisnası (PLAN §1). Inv sınıfı kendi izinden kurar (sıra
           yöneticisinin cls / c_latch alanlarını okumaz):
             tut kanıtı  kabul edilen flush'ta (SESSİZLİK, a ≥ a_sil, karar yok) voiced_no_token_ms ≥ filler_ms ya da kuyruğun son kelimesi
                         veto / biçimbilim (VETO_STRONG, veto_weak_C iken VETO_WEAK, MORPH); G8'le başlamış bölütün vad.end'inde dal varken
                         yeni kelime yok, bölüt ≤ g10_seg_ms, sesli filler_g10a_ms…g10_seg_ms (G10a). Kanıt, ufkundan büyük indeksli bir
                         kelime (asr_chunk / flush) ya da yeni sıra gelene dek sürer.
             A izni      çalınan sys'in fork_decode brain_out'unda P_son_p ≥ θ_son + δ VE o dalın ömründe kabul edilen bir flush'ta nokta
                         (flush noktalaması ya da kuyruğun son kelimesinin) VE a_off kapalı.
             gereken W   "Efendim?" klibi → W_B; tut kanıtı → W_C; A izni → W_A; yoksa W_B; daha önce çalınmış sys (G13a baştan çalma) → en az W_B.
           D5: "Efendim?" (tts_req metni CLARIFY_TEXT olan sys) 0 kelimeli akışta çalınabilir, ama kelimeli append / kuyruklu çatal gelene
           dek yalnız bir kez."""

    def __init__(self, keep=20):
        from collections import Counter
        self.viol = Counter(); self.ex = []; self.keep = keep; self.cancelled = set(); self.n = 0
        self.seq1 = None; self.words = None; self.next_chunk = {}; self.closed = set()
        self.fork_tail = False                     # s3: son fork_decode'un kuyruğunda kelime vardı (D5; dal play'den önceki adımda kurulur)
        # s5: sınıf izi (Inv'in kendi kanıtı; bkz. belge)
        self.hold = None; self.a_ok = {}; self.punct = {}; self.played = set(); self.clar = set(); self.clar_used = False; self.g8 = None

    def _bad(self, code, msg):
        self.viol[code] += 1
        if len(self.ex) < self.keep: self.ex.append(f"{code}: {msg}")

    def __call__(self, s0, ev, s1, cmds):
        self.n += 1; bad = self._bad; t = ev["type"]
        if not isinstance(s1, State) or not isinstance(s1.st, St): bad("state", f"durum biçimi bozuk: {type(s1)}"); return
        if s1.n != s0.n + 1: bad("state", "n bir artmadı")
        if s1.pol != s0.pol: bad("pol", "politika step içinde değişti")
        prof = s0.pol.profile
        if self.seq1 is None:                      # ilk çağrı: izleme durumu başlangıç durumundan (oturum ortasından başlayan Inv için)
            self.seq1 = s0.seq1; self.words = s0.turn_words; self.fork_tail = bool(s0.br_tail)
            if s0.playing is not None:
                self.next_chunk[s0.playing] = s0.n_chunks
                if s0.text_done: self.closed.add(s0.playing)
            elif s0.br is not None:                # s3: play'den önceki dal
                self.next_chunk[s0.br] = s0.n_chunks
                if s0.text_done: self.closed.add(s0.br)
            if prof in ("s5", "s6"):                       # oturum ortasından başlayan Inv: başlangıç durumunun sınıfı kabul edilir
                self.hold = s0.c_latch
                if s0.cls == "A" and s0.br is not None: self.a_ok[s0.br] = self.punct[s0.br] = True
                if s0.playing is not None: self.played.add(s0.playing)
                if s0.clarify_sys is not None: self.clar.add(s0.clarify_sys)
        if prof in ("s5", "s6"): self._s5_track(s0, ev, s1, cmds)
        # geçiş zinciri: durum değiştiyse tam bir turn_state, from/to doğru; değişmediyse hiç
        ts = [c for c in cmds if c["type"] == "turn_state"]
        if s1.st != s0.st:
            if len(ts) != 1 or ts[0]["body"]["from"] != s0.st.value or ts[0]["body"]["to"] != s1.st.value:
                bad("chain", f"{s0.st.value}→{s1.st.value} ama turn_state={[(c['body']['from'], c['body']['to']) for c in ts]}")
        elif ts: bad("chain", f"durum değişmedi ({s0.st.value}) ama turn_state var")
        # tekdüzelik
        if s1.turn < s0.turn or s1.turn > s0.turn + 1: bad("mono", f"turn {s0.turn}→{s1.turn}")
        if s1.turn == s0.turn + 1 and s1.seg != 0: bad("mono", "yeni sırada seg 0 değil")
        if s1.turn == s0.turn and s1.seg < s0.seg: bad("mono", f"seg geriledi {s0.seg}→{s1.seg}")
        if s1.sys_next < s0.sys_next: bad("mono", "sys_next geriledi")
        a_now = ev["body"].get("a_now") if t == "tick" else None
        typ = [c["type"] for c in cmds]
        takes = [c for c in cmds if c["type"] == "decision" and c["body"]["kind"] == "take"]
        txt = any(str(c["body"].get("why", "")).startswith("metin:") for c in takes)   # S11a yazılı söz: W ve SESSİZLİK şartı yok
        plays = [c for c in cmds if c["type"] == "play"]
        ops = [c["body"]["op"] for c in cmds if c["type"] == "brain_cmd"]
        tail_words = False
        for c in cmds:
            if c["type"] not in E.TURN_OUTPUTS: bad("out", f"çıktı türü değil: {c['type']}")
            if c["turn"] != s1.turn or c["seg"] != s1.seg: bad("env", f"{c['type']} zarfı turn/seg ≠ yeni durum")
            if c["type"] == "backchannel": bad("D1", "backchannel yalnız G7'de (S5); S0a/S2'de yok")
            if c["type"] == "cancel" and not c["body"].get("keep"): self.cancelled.add(c["body"]["sys"]); self.closed.add(c["body"]["sys"])
            if c["type"] == "cancel" and c["body"].get("keep") and (prof not in ("s4", "s5", "s6") or s0.st != St.DURAKLADI_ERKEN):
                bad("S4", f"cancel(keep) yalnız s4 G13a'da (DURAKLADI-ERKEN), {s0.st.value}")
            if c["type"] == "resume" and (prof not in ("s4", "s5", "s6") or c["body"]["sys"] != s0.playing
                                          or s0.st not in ((St.DURAKLADI_ERKEN, St.DURAKLADI_GEC) if prof == "s6" else (St.DURAKLADI_ERKEN,))):
                bad("S4", f"resume yalnız DURAKLADI-ERKEN'de (s6: ve DURAKLADI-GEÇ'te) çalan sys'e ({s0.st.value}, sys {c['body']['sys']}, playing {s0.playing})")
            if c["type"] == "unduck" and (prof != "s6" or s0.st != St.KISIK or c["body"]["sys"] != s0.playing):
                bad("S6", f"unduck yalnız s6 KISIK'ta çalan sys'e ({prof}, {s0.st.value}, sys {c['body']['sys']}, playing {s0.playing})")
            if c["type"] in ("play", "resume") and c["body"]["sys"] in self.cancelled: bad("D4", f"iptal edilmiş sys {c['body']['sys']} için {c['type']}")
            if c["type"] == "brain_cmd":
                op = c["body"]["op"]
                if prof == "s0a": bad("D7", "S0a'da beyin komutu yok (rebuild dahil)"); continue
                if op in ("fork_decode", "fork"):
                    if self.seq1: bad("D3", f"seq1 açıkken {op} (önceki çatal drop / commit ile kapanmadı)")
                    self.seq1 = True
                    parts = c["body"].get("parts") or []
                    if parts and parts[0].replace(T0_USER_OPEN, "").strip(): tail_words = True; self.clar_used = False
                    self.fork_tail = bool(parts and parts[0].replace(T0_USER_OPEN, "").strip())
                elif op in ("drop", "commit"):
                    self.seq1 = False
                    if op == "commit" and c["sys"] is not None: self.closed.add(c["sys"])
                elif op == "gen":
                    if not self.seq1: bad("D3", "seq1 yokken gen")
                elif op == "rebuild":
                    if self.seq1: bad("D7", "seq1 açıkken rebuild")
                    if s1.st != St.BOSTA: bad("D7", f"rebuild, yeni durum {s1.st.value} (yalnız BOŞTA)")
                    if s0.st in (St.DINLE, St.SESSIZLIK) and key(ev) != "link.up": bad("D7", f"{s0.st.value}'te rebuild (G0 dışında)")
                elif op == "append":
                    if prof in ("t0", "s3") and (s0.st == St.KONUS or s1.st == St.KONUS): bad("T0f", "KONUŞ'ta seq0'a append (§2.0 f)")
                    if prof in ("s4", "s5", "s6") and s0.st in (St.KONUS, St.KONUS_ERKEN, St.DURAKLADI_ERKEN) and s1.st != St.DINLE:
                        bad("T0f", f"{prof}: {s0.st.value}'ta seq0'a append yalnız G12 birleştirmesinde")
                    if prof == "s6" and s0.st in (St.KISIK, St.DURAKLADI_GEC) and (s1.turn != s0.turn + 1 or s1.st not in (St.DINLE, St.SESSIZLIK)):
                        bad("S6", f"s6: {s0.st.value}'ta seq0'a append yalnız G21 / G23b'den sonra yeni sırada")
                    if prof == "s6" and s0.st in (St.KISIK, St.DURAKLADI_GEC) and not any(
                            x["type"] == "cancel" or (x["type"] == "brain_cmd" and x["body"]["op"] == "commit") for x in cmds) and s0.seq1:
                        bad("S6", "s6: yeni sıranın append'i commit / cancel olmadan")
                    if (c["body"].get("text") or "").replace(T0_USER_OPEN, "").strip(): self.words += 1; self.clar_used = False
            if c["type"] == "tts_req" and prof != "s0a":                    # s0a: sahte bip hazırlığı (G3) tts_req'i serbest
                k = c["body"]["sys"]
                if prof == "kayit": bad("kayit", "kayit profilinde tts_req")
                else:
                    if prof in ("s5", "s6") and c["body"].get("text") == CLARIFY_TEXT and k in (s0.clarify_sys, s1.clarify_sys): self.clar.add(k)
                    if k not in (s0.playing, s1.playing) and not (prof in ("s3", "s4", "s5", "s6") and k in (s0.br, s1.br)) \
                            and not (prof in ("s5", "s6") and k in self.clar):
                        bad("tts", f"tts_req sys={k} çalan cevap ya da dal değil (playing={s0.playing}, br={s0.br})")
                    if k in self.closed: bad("tts", f"kapanmış sys {k} için tts_req")
                    exp = self.next_chunk.get(k, 0)
                    if c["body"]["chunk"] != exp: bad("tts", f"sys {k} parça {c['body']['chunk']} ≠ beklenen {exp}")
                    self.next_chunk[k] = c["body"]["chunk"] + 1
                    if c["body"].get("last"): self.closed.add(k)
            if c["type"] == "play" and txt:                # S11a: yazılı söz (BOŞTA / kararı verilmiş SESSİZLİK; tick ya da user_text)
                k = c["body"]["sys"]
                if s0.st not in (St.BOSTA, St.SESSIZLIK) or t not in ("tick", "user_text"):
                    bad("D1", f"metin play {s0.st.value} + {t} üzerinde (yalnız BOŞTA / SESSİZLİK)")
                if s0.vad_on: bad("D6", "metin play kullanıcı sesliyken")
                if s0.st == St.SESSIZLIK and not s0.sil_done: bad("D6", "metin play kararı verilmemiş sessizlikte (kullanıcının sırası)")
                if k != s0.sys_next: bad("D6", f"metin play sys={k} yeni ayrılan değil (sys_next={s0.sys_next})")
                if not tail_words: bad("D5", "metin play'inde yazı yok")
                self.words = 0; self.played.add(k)
                if k >= s1.sys_next: bad("mono", "play sys ayrılmamış")
            elif c["type"] == "play":
                k = c["body"]["sys"]
                if s0.st != St.SESSIZLIK or t != "tick": bad("D1", f"play {s0.st.value} + {t} üzerinde (yalnız G6: SESSİZLİK + tick)")
                sm = s0.s_smp(a_now) if a_now is not None else None
                if prof in ("s5", "s6"):                   # sınıfa duyarlı D6 (Inv'in kendi izi)
                    wn, wr = self._s5_need(s0.pol, k)
                    if sm is None or sm * 1000 < wr * SR: bad("D6", f"s5 play sys={k} s={sm} < {wn}={wr} ms")
                    self.played.add(k)
                elif sm is None or sm * 1000 < s0.pol.W_A * SR: bad("D6", f"play s={sm} < W_A={s0.pol.W_A} ms")
                if s0.vad_on: bad("D6", "play kullanıcı sesliyken")
                if prof == "s0a":
                    if s0.ready != k: bad("D6", f"play sys={k} hazır değil (ready={s0.ready})")
                elif prof == "t0":
                    if k != s0.sys_next: bad("D6", f"T0 play sys={k} yeni ayrılan değil (sys_next={s0.sys_next})")
                    if self.words == 0 and not tail_words: bad("D5", "o sıradan kelime yokken play (içerikli cevap)")
                    self.words = 0
                elif prof in ("s5", "s6") and k in self.clar:     # "Efendim?" (D5 istisnası): hazır klip, sözsüz akışta bir kez
                    if k != s0.clarify_sys or s0.ready != k: bad("D6", f"s5 'Efendim?' play sys={k} hazır klip değil (ready={s0.ready})")
                    if self.clar_used: bad("D5", "s5: aynı sözsüz akışta ikinci 'Efendim?'")
                    self.clar_used = True; self.words = 0
                elif prof in ("s3", "s4", "s5", "s6"):
                    if k != s0.br or s0.ready != k: bad("D6", f"S3 play sys={k} hazır dal değil (br={s0.br}, ready={s0.ready})")
                    if self.words == 0 and not self.fork_tail: bad("D5", "o sıradan kelime yokken play (içerikli cevap)")
                    self.words = 0
                else: bad("kayit", "kayit profilinde play")
                if k >= s1.sys_next: bad("mono", "play sys ayrılmamış")
                if a_now is not None and c["body"].get("o_target", a_now) < a_now: bad("o_target", "o_target geçmişte")
        if prof == "t0":
            if len(takes) != len(plays) or len(plays) > 1: bad("T0", f"take {len(takes)} / play {len(plays)} (T0: karar anında ikisi birlikte)")
            if plays and ("fork_decode" not in ops or not any(c["type"] == "brain_cmd" and c["body"]["op"] == "gen" and c["body"].get("new")
                                                              for c in cmds)):
                bad("T0", "play ile aynı adımda fork_decode + gen(new) yok")
            if plays and any(c["type"] == "decision" and c["body"]["kind"] == "silent" for c in cmds): bad("D5", "decision{silent} ile play aynı adımda")
        if txt and prof in ("s3", "s4", "s5", "s6"):     # S11a: T0 biçimi (karar anında fork_decode + gen(new) + play, KONUŞ)
            if len(takes) != 1 or len(plays) != 1: bad("S11", f"metin: take {len(takes)} / play {len(plays)}")
            if s1.st != St.KONUS: bad("S11", f"metin play sonrası durum {s1.st.value} (KONUŞ olmalı)")
            if "fork_decode" not in ops: bad("S11", "metin play adımında fork_decode yok")
        elif prof in ("s4", "s5", "s6"):
            reps = [c for c in cmds if c["type"] == "decision" and c["body"]["kind"] == "replay"]
            ncl = sum(1 for c in plays if prof in ("s5", "s6") and c["body"]["sys"] in self.clar)
            if len(takes) + len(reps) + ncl != len(plays) or len(plays) > 1:
                bad("S4", f"take {len(takes)} + replay {len(reps)} + Efendim {ncl} / play {len(plays)}")
            if plays and s1.st != St.KONUS_ERKEN: bad("S4", f"play sonrası durum {s1.st.value} (KONUŞ-ERKEN olmalı)")
            if plays and any(c["type"] == "decision" and c["body"]["kind"] == "silent" for c in cmds): bad("D5", "decision{silent} ile play aynı adımda")
            if plays and "fork_decode" in ops: bad("S4", "play adımında fork_decode")
        if prof == "s3" and not txt:
            if len(takes) != len(plays) or len(plays) > 1: bad("S3", f"take {len(takes)} / play {len(plays)} (S3: take ⇔ play, aynı adımda)")
            if plays and any(c["type"] == "decision" and c["body"]["kind"] == "silent" for c in cmds): bad("D5", "decision{silent} ile play aynı adımda")
            if plays and "fork_decode" in ops: bad("S3", "play adımında fork_decode (S3'te dal play'den önce kurulur)")
        if prof == "kayit":
            if takes or plays: bad("kayit", "kayit profilinde söz alma")
            if self.seq1 and "fork_decode" in ops: bad("kayit", "fork_decode'lu adım seq1 açık bitti (fork_decode + drop aynı adımda olmalı)")
        if prof != "s0a" and self.seq1 != s1.seq1: bad("state", f"komutlara göre seq1={self.seq1}, durum alanı {s1.seq1}")

    def _s5_need(self, pol, k):
        """s5 D6: sys k'nin play'i için gereken W (ad, ms), Inv'in kendi izinden."""
        if k in self.clar: return "W_B (Efendim?)", pol.W_B
        if self.hold is not None: nm, w = "W_C (tut kanıtı)", pol.W_C
        elif self.a_ok.get(k) and self.punct.get(k) and not pol.a_off: nm, w = "W_A", pol.W_A
        else: nm, w = "W_B", pol.W_B
        if k in self.played and w < pol.W_B: nm, w = "W_B (baştan çalma)", pol.W_B
        return nm, w

    def _s5_track(self, s0, ev, s1, cmds):
        """s5 sınıf izi (tut kanıtı, A izni, G10a bölütü). Komutlardan değil, girdilerden ve durumun girdi alanlarından (a_sil, k_seq0,
        w_hold, br …) kurulur; sıra yöneticisinin sınıf alanlarını (cls, c_latch) okumaz."""
        P = s0.pol; kev = key(ev); b = ev["body"]
        if s1.turn != s0.turn: self.hold = None
        idx = []
        if kev == "asr_chunk": idx = [int(i) for i, _ in b["words_final"]]
        elif kev == "ear_flush": idx = [int(i) for i, _ in b["words"]]
        if self.hold is not None and any(i > self.hold for i in idx): self.hold = None
        def latch(s):                              # ufuk: sıra yöneticisininkiyle aynı tanım (_s5_horizon; kelime sayımı, karar değil)
            if self.hold is None: self.hold = _s5_horizon(s)
        if kev == "ear_flush" and s0.st == St.SESSIZLIK and b["kind"] in ("boundary", "mid") and ev["a"] is not None and s0.a_sil is not None \
                and ev["a"] >= s0.a_sil and not s0.sil_done:
            t = {int(i): w for i, w in s1.w_hold if int(i) >= s1.k_seq0}
            t.update({int(i): w for i, w in b["words"] if int(i) >= s1.k_seq0})
            tail = [w for _, w in sorted(t.items())]
            fp = b["punct"] or (_strip_p(tail[-1])[1] if tail else "")
            if s1.br is not None and fp and fp[-1] in ".?!": self.punct[s1.br] = True
            lw = next((x for x in (s5_word(w) for w in reversed(tail)) if x), "")
            hold = (b.get("voiced_no_token_ms") or 0) >= P.filler_ms
            if tail and not s0.konus_kalan:
                hold = hold or lw in VETO_STRONG or (P.veto_weak_C and lw in VETO_WEAK) or (P.morph_on and len(lw) > 3 and bool(MORPH.search(lw)))
            if hold: latch(s1)
        if kev == "brain_out" and b["op"] == "fork_decode" and s0.br is not None and ev["sys"] == s0.br and s0.playing is None \
                and not _bout_err(b):
            self.a_ok[s0.br] = b.get("p_son_p") is not None and b["p_son_p"] >= P.a_threshold()
        if kev == "local.refuse": self.played.discard(b.get("sys"))       # başlamadı (G8g): sonraki play baştan çalma değil
        if kev == "vad.start" and s0.st == St.SESSIZLIK and s1.st == St.DINLE and s0.a_sil is not None:
            self.g8 = (b["a_est"], s1.w_hi)
        elif s1.st == St.DINLE and s0.st != St.DINLE: self.g8 = None
        if kev == "vad.end" and s0.st == St.DINLE and self.g8 is not None:
            v = b.get("voiced_ms") or 0
            if s0.br is not None and s0.w_hi == self.g8[1] and (b["a_est"] - self.g8[0]) <= P.g10_seg_ms * MS \
                    and P.filler_g10a_ms <= v <= P.g10_seg_ms and v < P.noise_ms:
                latch(s0)
            self.g8 = None
