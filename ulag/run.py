"""ulag/run.py — S2 teslimi (MIMARI §7 S2; PLAN S2 §2.1): üç süreçli yarı çift yönlü sistem, dosya mikrofonuyla (R1).

  .venv/bin/python -m ulag.run --profile t0 --mic file:data/s2/scn_kisa.json [--part i/N] --out runs/s2/87/<etiket> [--mock] [--no_warmup]

Süreçler (MIMARI §2.2): P2 sunucu (ulag.server; kulak + sıra yöneticisi + yürütücü + Piper), P3 beyin (ulag.brain_p3; LlamaBrain, komut
süre yan dosyası p3_rows.jsonl), P1 istemci (ulag_duzenek.fakesys multi; FileMic + StreamVAD pad 30 + Player + bus; düzenek eşi olarak gt).
Sıra: P2 (dinlemeye başlar, kulak ve Piper ısınır) → P3 (bağlanır, ısınır; bus ısınma sırası) → P2 hazır → P1 senaryoları sırayla koşar →
P1 biter → P2 son oturumu yazıp çıkar → bus kapanınca P3 çıkar. Örnekleyici (1 s: nvidia-smi süreç başına bellek, /proc RSS + CPU,
loadavg) P2 başlamadan açılır (yükleme ve ısınma tepesi dahil). s0a profilinde P3 ve kulak yok (S0a sahte sistemi yeni sunucuda).
Kapanış öldürmeye dayanmaz: süreçler kendiliğinden çıkar. Bir çocuk süre sınırını aşarsa (asılı) yalnız KENDİ çocuğumuza TERM gönderilir
ve run.json'a 'asili' yazılır; dış güvence kilit.sh'nin timeout'u (süreç grubuna TERM).
Çıktı (--out): run.json (argv, profil, senaryo dosyası + sha256, parça, rc'ler, süreler, yük durumu, S1D_YABANCI_GPU), p1/p2/p3.log,
  p2.json, p3.json, p3_rows.jsonl, sampler.jsonl, ear_rows.jsonl, tts_rows.jsonl, p1.json ve oturum dizinleri (S0a biçimi + late_ns.npy,
  ticks.jsonl). Var olan bir run.json'un üzerine yazılmaz (etiket yeniden kullanılamaz; dosya silme yok).
Süre denetimi (PLAN §2.4, ≤45 dk kuralı): senaryoların ses süresi + kuyruk tahmini (senaryo başına --tail_est_s) + yükleme payı
  --max_min'i (42) aşarsa koşu başlamaz (--part ile bölünmeli).
"""
import argparse, hashlib, json, os, signal, subprocess, sys, threading, time
from . import events as E
from . import ayar as _ayar
from . import sistem as SI

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.environ.get("ULAG_PYTHON") or sys.executable          # S10f: alt süreçler aynı yorumlayıcıyla (önceden ROOT/.venv/bin/python)
SR = 16000


def mono(): return SI.simdi_ns()


def jdump(obj, path):
    with open(path, "w", encoding="utf-8") as f: json.dump(obj, f, ensure_ascii=False, indent=1, default=lambda v: v.item() if hasattr(v, "item") else str(v))


def proc_status(pid):
    d = {}
    try:
        for ln in open(f"/proc/{pid}/status"):
            if ln.startswith(("VmRSS", "VmHWM", "Threads")): k, v = ln.split(":", 1); d[k] = v.strip()
        st = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
        d["cpu_s"] = (int(st[11]) + int(st[12])) / os.sysconf("SC_CLK_TCK")
    except (FileNotFoundError, ProcessLookupError, IndexError): return None
    return d


# kilit.sh'nin yabanci() / yabanci_cpu() ölçütü: cwd'si bu dizinlerde olan süreç "bizim" (geliştirme makinesinin ek dizinleri ortamdan değiştirilebilir)
PROJE_DIZINLERI = (os.path.dirname(ROOT),) + tuple(d for d in os.environ.get("ULAG_PROJE_DIZINLERI", _ayar.gelistirme("PROJE_DIZINLERI", "")).split(":") if d)


def _cwd(pid):
    try: return os.readlink(f"/proc/{pid}/cwd")
    except OSError: return ""


def _yuk():
    """Sistem yük ortalaması (Windows'ta yok: None)."""
    return os.getloadavg() if hasattr(os, "getloadavg") else None


def _cpu_ticks():
    """{pid: utime + stime (tik)} bütün süreçler (/proc/<pid>/stat). /proc yoksa (Windows) boş."""
    out = {}
    if not os.path.isdir("/proc"): return out
    for d in os.listdir("/proc"):
        if not d.isdigit(): continue
        try:
            st = open(f"/proc/{d}/stat").read().rsplit(")", 1)[1].split(); out[int(d)] = int(st[11]) + int(st[12])
        except (OSError, IndexError, ValueError): pass
    return out


class Sampler(threading.Thread):
    """76 Sampler'ı: 1 s'de bir nvidia-smi süreç başına bellek + kart toplamı; /proc RSS ve CPU; loadavg.
    duzeltme_s2 (IO-02): kilit.sh yabancı süreci yalnız ozel koşu BAŞLAMADAN denetliyor. Örnekleyici koşu boyunca da denetler:
    her satırda nvidia-smi süreçlerinden bizim olmayanlar (yab_gpu; cwd'si proje dizininde olsa da sayılır: zamanlama için yabancı yüktür,
    proje sürecinin ozel sırasında GPU'da olması zaten kural dışı), 3 s'de bir /proc'tan bu projeye ait olmayan (cwd) ve son pencerede
    >%100 CPU kullanan süreçler (yab_cpu; kilit.sh yabanci_cpu ölçütü). Özet run.json 'yabanci_kosu_ici'ye yazılır; 87 analyze bunu
    başlangıçtaki S1D_YABANCI_GPU ile VEYA'lar. Örnekleyici koşunun ana sürecinde (P1/P2/P3 değil) çalışır."""

    def __init__(self, pids, path, period=1.0, gpu=True, cpu_every=3):
        super().__init__(daemon=True); self.pids, self.path, self.period, self.gpu = pids, path, period, gpu
        self.stop = threading.Event(); self.n = 0; self.cpu_every = cpu_every
        self.yab = {"n_satir": 0, "n_gpu_satir": 0, "n_cpu_satir": 0, "ornek": [], "pid_gpu": {}, "pid_cpu": {}}

    def _own(self): return {int(p) for p in self.pids.values() if p} | {os.getpid()}

    def yabanci_ozet(self):
        y = self.yab
        return {"var": bool(y["n_gpu_satir"] or y["n_cpu_satir"]), "n_satir": y["n_satir"], "n_gpu_satir": y["n_gpu_satir"],
                "n_cpu_satir": y["n_cpu_satir"], "pid_gpu": y["pid_gpu"], "pid_cpu": y["pid_cpu"], "ornek": y["ornek"][:5],
                "olcut": "GPU: nvidia-smi süreci ∉ {p1, p2, p3, run}; CPU: 3 s penceresinde >%100 ve cwd proje dışı (kilit.sh yabanci_cpu)"}

    def run(self):
        f = open(self.path, "w", buffering=1, encoding="utf-8"); t_next = time.monotonic(); clk = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100; prev = None; k = 0
        while not self.stop.is_set():
            row = {"t": mono()}; own = self._own(); yg = {}; yc = {}
            if self.gpu:
                try:
                    q = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                                       capture_output=True, text=True, timeout=5).stdout
                    row["apps"] = {int(p): int(m) for p, m in (ln.split(",") for ln in q.strip().splitlines() if ln.strip())}
                    yg = {p: m for p, m in row["apps"].items() if p not in own}
                    q = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu,clocks.sm", "--format=csv,noheader,nounits"],
                                       capture_output=True, text=True, timeout=5).stdout
                    row["gpu"] = [float(x) for x in q.strip().split(",")]
                except Exception as e: row["smi_err"] = repr(e)[:200]
            if "tts" not in self.pids and self.pids.get("p2"):            # S10b: TTS eklentisi P2'nin çocuğu (ulag_piper); örnekleyiciye eklenir
                try:
                    for c in open(f"/proc/{self.pids['p2']}/task/{self.pids['p2']}/children").read().split():
                        if b"ulag_piper" in open(f"/proc/{c}/cmdline", "rb").read(): self.pids["tts"] = int(c)
                except OSError: pass
            row["proc"] = {kk: proc_status(p) for kk, p in list(self.pids.items())}; row["load"] = _yuk()
            if k % self.cpu_every == 0:
                try:
                    cur = (time.monotonic(), _cpu_ticks())
                    if prev is not None:
                        dt = max(1e-3, cur[0] - prev[0])
                        for p, tk in cur[1].items():
                            if p in own or p not in prev[1]: continue
                            pc = 100.0 * (tk - prev[1][p]) / clk / dt
                            if pc > 100.0 and not _cwd(p).startswith(PROJE_DIZINLERI): yc[p] = round(pc, 1)
                    prev = cur
                except Exception as e: row["cpu_scan_err"] = repr(e)[:200]
            k += 1; self.yab["n_satir"] += 1
            if yg or yc:
                row["yab_gpu"] = yg; row["yab_cpu"] = yc; self.yab["n_gpu_satir"] += bool(yg); self.yab["n_cpu_satir"] += bool(yc)
                for p in yg: self.yab["pid_gpu"].setdefault(str(p), {"cwd": _cwd(p)[:120], "ilk_t": row["t"]})
                for p in yc:
                    try: cm = open(f"/proc/{p}/cmdline", "rb").read().replace(b"\0", b" ").decode(errors="replace")[:100]
                    except OSError: cm = ""
                    self.yab["pid_cpu"].setdefault(str(p), {"cwd": _cwd(p)[:120], "cmd": cm, "ilk_t": row["t"], "cpu_pct": yc[p]})
                if len(self.yab["ornek"]) < 5: self.yab["ornek"].append({"t": row["t"], "gpu": yg, "cpu": yc})
            f.write(json.dumps(row) + "\n"); self.n += 1
            t_next += self.period; time.sleep(max(0.0, t_next - time.monotonic()))
        f.close()


P_CPUS = tuple(range(0, 8)); P1_CPUS = (6, 7)                      # MIMARI §2.2 / PLAN §2.1: P2 ve P3 P-çekirdekleri, P1 6–7


def _maske(cpus):
    """duzeltme_s2 (B8 kaydının ortaya çıkardığı ek bulgu): çocuk süreç exec'ten ÖNCE bu maskeyle başlar. Böylece içe aktarma anında kurulan
    iş parçacıkları (numpy'nin OpenBLAS havuzu, 11 iş parçacığı) da maskeyi miras alır. Eskiden P2 / P3 / P1 kendi ana iş parçacıklarını
    main() içinde sabitliyordu, ama numpy modül düzeyinde daha önce içe aktarıldığı için 11 OpenBLAS iş parçacığı 0–11'de kalıyordu (P2'nin
    p2.json warm.tts_thread_affinity kaydı). S1 76'da ana süreç kendini 6–7'ye sabitlediği için çocuklar kısıtlı maskeyle başlıyordu.
    TTS iş parçacığı kendini sonradan 8–11'e taşır (iş parçacığı maskesi süreç maskesinden bağımsız ayarlanabilir; 76'da da böyleydi)."""
    def f():
        try: os.sched_setaffinity(0, set(cpus))
        except OSError: pass
    return f


def _maske_kw(cpus):
    """Popen için: Linux'ta exec'ten önce çekirdek maskesi (preexec_fn); Windows'ta preexec_fn yok, maske uygulanmaz (S11c)."""
    return {"preexec_fn": _maske(cpus)} if (cpus and not SI.WINDOWS) else {}


def scn_load(spec, part=""):
    """'file:<yol>' ya da yol → (senaryo dosyası sözlüğü, seçilen senaryolar, yol, sha256)."""
    from ulag_duzenek.fakesys import scn_part
    p = spec[5:] if spec.startswith("file:") else spec
    raw = open(p, "rb").read(); S = json.loads(raw)
    return S, scn_part(S["senaryolar"], part), p, hashlib.sha256(raw).hexdigest()


def scn_seconds(sc):
    """Senaryonun ses süresi (s): 61 öğesi meta n'inden, wav başlığından ya da senaryodaki 'n'den."""
    k = sc["kaynak"]
    if sc.get("sohbet"): return float(sc["sohbet"]["sure_s"])          # S7 92: tek oturumlu sohbet (x sohbet süresine uzatılır)
    if k.get("n") is not None: return int(k["n"]) / SR
    if (sc.get("meta") or {}).get("dur_s") is not None: return float(sc["meta"]["dur_s"])
    if k["tur"] == "pause_set_dir":
        return json.load(open(os.path.join(k["dir"], f"pause_{k['set']}.json"), encoding="utf-8"))[int(k["i"])]["n"] / SR
    if k["tur"] == "pause_set":
        from ulag_duzenek.filemic import item_meta
        return item_meta(k["set"], int(k["i"]))["n"] / SR
    import wave
    with wave.open(k["yol"]) as w: return (w.getnframes() - int(k.get("a0") or 0)) / w.getframerate()


def estimate_min(scns, tail_est_s=4.0, load_min=2.5, gap_s=1.0):
    audio = sum(scn_seconds(sc) for sc in scns)
    return (audio + len(scns) * (tail_est_s + gap_s)) / 60 + load_min, audio


def _wait_file(path, timeout, proc, out):
    t_end = time.time() + timeout
    while not os.path.exists(path):
        if proc.poll() is not None or os.path.exists(os.path.join(out, "p2.failed")):
            raise RuntimeError(f"P2 düştü (rc {proc.poll()}); bkz. {out}/p2.log")
        if time.time() > t_end: raise TimeoutError(path)
        time.sleep(0.2)


def run(a):
    out = os.path.abspath(a.out); os.makedirs(out, exist_ok=True)
    if os.path.exists(os.path.join(out, "run.json")) or os.path.exists(os.path.join(out, "p2.ready")):
        raise SystemExit(f"{out} kullanılmış (run.json / p2.ready var); yeni bir etiket ver (dosya silinmez)")
    canli = a.mic.startswith("canli")                    # S0b (26 Kas): canlı mikrofon, tek oturum, P1 = ulag.client (uçbirime bağlı)
    metin = a.mic == "metin"                             # S11a (30 Kas): tam metin kipi, tek oturum, P1 = ulag.metin_istemci; kulak yok, sessiz TTS
    if metin: canli = True; a.ear = "yok"; a.tts = "sessiz"
    ws = a.mic == "ws"                                   # S11b (30 Kas): OpenAI Realtime uyumlu WebSocket, P1 = ulag.ws_istemci (yalnız 127.0.0.1)
    if ws: canli = True
    if canli:
        S, scns, scn_path, scn_sha = {"ad": "canli"}, [{"id": "canli"}], None, None
        est, audio = 0.0, float(a.canli_max_s or 0)
    else:
        S, scns, scn_path, scn_sha = scn_load(a.mic, a.part)
        if not scns: raise SystemExit("seçilen parçada senaryo yok")
        est, audio = estimate_min(scns, a.tail_est_s)
    meta = {"argv": sys.argv, "profile": a.profile, "scn": scn_path, "scn_sha256": scn_sha, "scn_ad": S.get("ad"), "part": a.part,
            "n_sessions": len(scns), "ids": [sc["id"] for sc in scns], "audio_s": audio, "est_min": est, "mock": a.mock,
            "t_start": time.strftime("%Y-%m-%d %H:%M:%S"), "loadavg_start": _yuk(), "yabanci": os.environ.get("S1D_YABANCI_GPU"),
            "env_s1_kipi": os.environ.get("ULAG_S1_KIPI")}
    try: meta["governor"] = open("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor").read().strip()
    except OSError: pass
    try: meta["ps_start"] = subprocess.run(["ps", "-eo", "pid,pcpu,rss,comm", "--sort=-pcpu"], capture_output=True, text=True).stdout.splitlines()[:12]
    except OSError: meta["ps_start"] = None                       # Windows: ps yok
    if not canli and est > a.max_min:
        meta["refused"] = f"süre tahmini {est:.1f} dk > {a.max_min} dk: --part ile böl"; jdump(meta, os.path.join(out, "run.json"))
        raise SystemExit(meta["refused"])
    sock = SI.soket_adresi(os.path.join(out, "bus.sock"))              # S11c: Windows'ta yerel TCP + paylaşılan anahtar
    if not SI.tcp_mi(sock) and len(os.fsencode(sock)) > 100: sock = SI.gecici_yol(f"ulag_bus_{os.getpid()}.sock")     # 28 Kas: AF_UNIX yolu en çok 107 bayt (uzun --out dizini)
    env = SI.cocuk_ortami(dict(os.environ, HF_HUB_OFFLINE="1", PYTHONUNBUFFERED="1")); env_cpu = dict(env, CUDA_VISIBLE_DEVICES="")
    env_p2 = env_cpu if (a.mock or a.profile == "s0a") else env
    if getattr(a, "hafiza_dizini", "") and getattr(a, "hafiza_blok", 0):  # hafıza M2: bekleyen çıkarım + blok sistem istemine (23 Ara: varsayılan açık)
        try:
            from . import hafiza as H
            blk, hb = H.blok_hazirla(a.hafiza_dizini, ham_butce=getattr(a, "hafiza_ham", 0), python=PY)
            by = os.path.join(out, "hafiza_blok.txt")
            with open(by, "w", encoding="utf-8") as f: f.write(blk)
            env_p2 = dict(env_p2, ULAG_HAFIZA_BLOK_YOLU=by); meta["hafiza_blok"] = dict(hb, n_karakter=len(blk))
        except Exception as e: meta["hafiza_blok"] = {"hata": repr(e)[:300]}
    if getattr(a, "araclar", ""):                                          # S9 araç çağırma (23 Ara, bayrak; Asistan(araclar=...))
        env_p2 = dict(env_p2, ULAG_ARACLAR_YOLU=os.path.abspath(a.araclar)); meta["araclar"] = os.path.abspath(a.araclar)
    p2_args = [PY, "-m", "ulag.server", "--sock", sock, "--out", out, "--profile", a.profile, "--n_sessions", str(len(scns)),
               "--yield_ms", str(a.yield_ms), "--yield_ops", a.yield_ops, "--piper_shrink", str(a.piper_shrink), "--out_sr", str(a.out_sr)]
    if a.W is not None: p2_args += ["--W", str(a.W)]
    if a.o_lead is not None: p2_args += ["--o_lead", str(a.o_lead)]
    for k in ("head_ms_first", "head_ms_next"):                   # §3.4 baş kırpma seçeneği (verilmezse kapalı; bütünleştirme)
        if getattr(a, k, None) is not None: p2_args += [f"--{k}", str(getattr(a, k))]
    if getattr(a, "merge_punct", 0): p2_args += ["--merge_punct", "1"]
    if getattr(a, "ch1", None): p2_args += ["--ch1", str(a.ch1)]
    a.ara_ms = E.ara_varsayilan(a.profile, getattr(a, "ara_ms", None))       # S3b (20 Kas varsayılan): s3 / s4 → 128, tabanlar → 0
    p2_args += ["--ara_ms", str(a.ara_ms)]
    a.yield_pre = E.yield_pre_varsayilan(a.profile, getattr(a, "yield_pre", None), a.yield_ms)   # 21 Kas varsayılan: t0 → 1, öteki → 0
    p2_args += ["--yield_pre", str(a.yield_pre)]
    if a.yield_pre: p2_args += ["--yield_pre_ms", str(a.yield_pre_ms), "--yield_pre_hor", str(a.yield_pre_hor)]
    if getattr(a, "piper_seed", None) is not None: p2_args += ["--piper_seed", str(a.piper_seed)]
    p2_args += ["--tts", a.tts]                                                                    # S10b   # B6 (verilmezse sunucunun varsayılanı)
    meta["secenekler"] = {"head_ms_first": a.head_ms_first, "head_ms_next": a.head_ms_next, "merge_punct": a.merge_punct,
                          "yield_ms": a.yield_ms, "piper_shrink": a.piper_shrink, "yield_pre": getattr(a, "yield_pre", 0), "ch1": getattr(a, "ch1", None), "p3_lazy": getattr(a, "p3_lazy", 0),
                          "ara_ms": getattr(a, "ara_ms", 0)}
    if a.mock: p2_args += ["--mock", "--mock_ear_ms", str(a.mock_ear_ms), "--mock_tts_ms", str(a.mock_tts_ms), "--mock_tts_lead_ms",
                           str(a.mock_tts_lead_ms)] + (["--mock_tts_delay", a.mock_tts_delay] if a.mock_tts_delay else [])
    if a.no_warmup: p2_args.append("--no_warmup")
    p2_args += ["--ear", getattr(a, "ear", "seda"), "--ear_threads", str(getattr(a, "ear_threads", 1))]
    if getattr(a, "ear_beam", None): p2_args += ["--ear_beam", str(a.ear_beam)]   # 22 Kas: varsayılan seda; kulak her koşuda açıkça geçilir
    if getattr(a, "ear_restart_ms", None) is not None: p2_args += ["--ear_restart_ms", str(a.ear_restart_ms)]   # 23 Kas: S6 akış tazeleme
    if getattr(a, "ear_restart_erken", None) is not None: p2_args += ["--ear_restart_erken", str(a.ear_restart_erken)]
    if getattr(a, "ear_max_stream_s", None) is not None: p2_args += ["--ear_max_stream_s", str(a.ear_max_stream_s)]   # S7 (23 Kas)   # 23 Kas: erken duraklamada da
    p3_args = [PY, "-m", "ulag.brain_p3", "--sock", sock, "--rows", os.path.join(out, "p3_rows.jsonl"), "--stats", os.path.join(out, "p3.json"),
               "--cpus", "0-7", "--mesajlar", os.path.join(out, "mesajlar.json")]                    # S10e
    if a.mock: p3_args += ["--mock", "--mock_cmd_ms", str(a.mock_cmd_ms), "--mock_fork_ms", str(a.mock_fork_ms), "--mock_tok_ms",
                           str(a.mock_tok_ms), "--mock_smp_ms", str(a.mock_smp_ms)]
    if a.inject_out_ms: p3_args += ["--inject_out_ms", str(a.inject_out_ms)]
    if getattr(a, "p3_lazy", 0): p3_args += ["--lazy_last", "1"]            # G3 kararı (18 Kas): son token decode'dan önce yayımlanır
    if a.no_warmup: p3_args.append("--no_warmup")
    if not getattr(a, "n_ctx", 0) and ((getattr(a, "hafiza_dizini", "") and getattr(a, "hafiza_blok", 0)) or getattr(a, "araclar", "")) and not a.mock:
        a.n_ctx = 8192                                                     # 23 Ara kararı (hafıza bloğu; araç bloğu ~1.700 belirteç)
    if getattr(a, "araclar", "") and not a.mock: p3_args += ["--araclar", os.path.abspath(a.araclar)]
    if getattr(a, "n_ctx", 0): p3_args += ["--n_ctx", str(a.n_ctx)]; meta["secenekler"]["n_ctx"] = a.n_ctx   # 23 Ara: hafıza bloğu için
    p1_args = [PY, "-m", "ulag_duzenek.fakesys", "multi", "--sock", sock, "--scn", scn_path, "--out", out, "--profile", a.profile,
               "--gap_s", str(a.gap_s)] + (["--part", a.part] if a.part else []) + (["--mock"] if a.mock_vad else [])
    if a.inject_late: p1_args += ["--inject_late", a.inject_late]
    if getattr(a, "echo", ""): p1_args += ["--echo", a.echo]                # S4: R1 yankı benzetimi
    aec = getattr(a, "aec", "")
    if not aec and getattr(a, "echo", ""): aec = "speex_isinmis"           # 20 Kas kullanıcı kararı: yankı benzetiminde düzenek standardı ısıtılmış Speex
    if aec and aec != "yok": p1_args += ["--aec", aec]                       # S4: istemci yankı gidericisi ("yok" = bilerek kapalı)
    meta["secenekler"].update(echo=getattr(a, "echo", "") or None, aec=(aec if aec and aec != "yok" else None))
    if ws:
        p1_args = [PY, "-m", "ulag.ws_istemci", "--sock", sock, "--out", out, "--profile", a.profile, "--max_s", str(a.canli_max_s),
                   "--port", str(a.ws_port)]
        if getattr(a, "araclar", ""): p1_args += ["--araclar", os.path.abspath(a.araclar)]          # S9: Realtime araç olayları (23 Ara)
        if a.canli_kontrol: p1_args += ["--kontrol", a.canli_kontrol]
        meta["secenekler"].update(ws={"port": a.ws_port, "max_s": a.canli_max_s})
    elif metin:
        p1_args = [PY, "-m", "ulag.metin_istemci", "--sock", sock, "--out", out, "--profile", a.profile, "--max_s", str(a.canli_max_s)]
        if a.canli_kontrol: p1_args += ["--kontrol", a.canli_kontrol]
        meta["secenekler"].update(metin={"max_s": a.canli_max_s})
    elif canli:
        p1_args = [PY, "-m", "ulag.client", "--sock", sock, "--out", out, "--profile", a.profile, "--aec", a.canli_aec,
                   "--kip", a.canli_kip, "--max_s", str(a.canli_max_s), "--kayit", str(a.canli_kayit)]
        if a.canli_device: p1_args += ["--device", a.canli_device]
        if a.canli_enjekte: p1_args += ["--enjekte", os.path.abspath(a.canli_enjekte)]
        if a.canli_sifir_giris: p1_args += ["--sifir_giris", "1"]                              # S8 kuru koşu: odanın sesi yok
        if a.canli_d_ek_ms is not None: p1_args += ["--d_ek_ms", str(a.canli_d_ek_ms)]        # S0b 83: ölçülen − kestirilen D (yoksa istemci ayardan okur)
        if a.canli_kontrol: p1_args += ["--kontrol", a.canli_kontrol]                       # S10c: kütüphane denetim soketi
        meta["secenekler"].update(canli={"aec": a.canli_aec, "kip": a.canli_kip, "device": a.canli_device, "max_s": a.canli_max_s, "kayit": a.canli_kayit})
    logs = {k: open(os.path.join(out, f"{k}.log"), "w", encoding="utf-8") for k in ("p1", "p2", "p3")}
    t0 = time.time(); procs = {}; rc = {}; pids = {}; asili = []
    if threading.current_thread() is threading.main_thread():               # TERM (ör. ikinci Ctrl+C, Linux klavye kipi): aşağıdaki finally
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))             # çocukları da kapatsın, sahipsiz kalmasınlar (2 Ara)
    meta["maske_baslangic"] = {"p2": list(P_CPUS), "p3": list(P_CPUS), "p1": list(P1_CPUS) if a.profile != "s0a" else None}
    p2 = subprocess.Popen(p2_args, cwd=ROOT, env=env_p2, stdout=logs["p2"], stderr=subprocess.STDOUT, **_maske_kw(P_CPUS)); procs["p2"] = p2; pids["p2"] = p2.pid
    sampler = Sampler(dict(pids), os.path.join(out, "sampler.jsonl"), gpu=not (a.mock or a.profile == "s0a")); sampler.start()
    try:
        _wait_file(os.path.join(out, "p2.listening"), 900, p2, out)
        if a.profile != "s0a":
            p3 = subprocess.Popen(p3_args, cwd=ROOT, env=env_cpu if a.mock else env, stdout=logs["p3"], stderr=subprocess.STDOUT, **_maske_kw(P_CPUS))
            procs["p3"] = p3; pids["p3"] = p3.pid; sampler.pids["p3"] = p3.pid
        _wait_file(os.path.join(out, "p2.ready"), 900, p2, out)
        meta["t_ready_s"] = time.time() - t0; time.sleep(0.5)
        p1 = subprocess.Popen(p1_args, cwd=ROOT, env=env_cpu, stdout=None if canli else logs["p1"], stderr=logs["p1"] if canli else subprocess.STDOUT,
                              **_maske_kw(P1_CPUS if a.profile != "s0a" else None))     # s0a: P1 eskisi gibi sabitlenmez (fakesys)
        procs["p1"] = p1; pids["p1"] = p1.pid; sampler.pids["p1"] = p1.pid
        lim = (a.canli_max_s + 120 if a.canli_max_s else None) if canli else audio + len(scns) * 20 + 120
        for k, tmo in (("p1", lim), ("p2", 180), ("p3", 120)):
            if k not in procs: continue
            try: rc[k] = procs[k].wait(timeout=tmo)
            except subprocess.TimeoutExpired: asili.append(k); rc[k] = None
            if k == "p1" and rc.get("p1") not in (0, None) and procs["p2"].poll() is None:
                time.sleep(5)                                      # P1 hata verdi: P2 eksik oturumu bekler; asılı kalırsa aşağıda TERM
    finally:
        sampler.stop.set(); sampler.join(10)
        for k, p in procs.items():
            if p.poll() is None:
                asili.append(k); p.terminate()                     # yalnız kendi çocuğumuz (dış güvence kilit.sh timeout'u)
                try: p.wait(15)
                except Exception: pass
        for f in logs.values(): f.close()
    meta.update(rc=rc, pids=pids, wall_s=time.time() - t0, loadavg_end=_yuk(), asili=sorted(set(asili)),
                yabanci_kosu_ici=sampler.yabanci_ozet())                   # IO-02 (duzeltme_s2): koşu içinde başlayan yabancı yük
    for nm in ("p2.json", "p3.json", "p1.json"):
        pth = os.path.join(out, nm)
        if os.path.exists(pth):
            try:
                d = json.load(open(pth, encoding="utf-8"))
                if nm == "p2.json": meta["p2"] = {k: d.get(k) for k in ("n_errors", "n_sessions_done", "n_stale", "s1d_opts", "prompt", "turn_impl", "warm")}
                elif nm == "p3.json": meta["p3"] = {k: d.get(k) for k in ("n_cmd", "errors", "engine", "load_s", "warmup_ms")}
                else: meta["p1"] = {"n": len(d.get("sessions", [])), "err": [s["sess"] for s in d.get("sessions", []) if s.get("err")]}
            except Exception as e: meta[f"{nm}_okunamadi"] = repr(e)
    meta["ok"] = (not asili and all(v == 0 for v in rc.values()) and (meta.get("p2") or {}).get("n_errors") == 0
                  and not (meta.get("p1") or {}).get("err") and (meta.get("p2") or {}).get("n_sessions_done") == len(scns))
    if getattr(a, "hafiza_dizini", ""):                                    # hafıza M1: oturumun bütün dökümü hafıza dizinine
        try:
            from . import hafiza as H, mesajlar as MS
            ms = MS.oku(os.path.join(out, "mesajlar_tum.json")) or MS.oku(os.path.join(out, "mesajlar.json"))
            meta["hafiza"] = {"dizin": a.hafiza_dizini, "oturum": H.kaydet(ms, t0, d=a.hafiza_dizini)}
            if getattr(a, "hafiza_blok", 0): meta["hafiza"]["cikarim_pid"] = H.arka_planda_cikar(a.hafiza_dizini, python=PY)
        except Exception as e: meta["hafiza"] = {"hata": repr(e)[:300]}
    jdump(meta, os.path.join(out, "run.json"))
    return meta


def build_parser():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="t0", choices=list(E.PROFILES)); ap.add_argument("--mic", required=True, help="file:<senaryo.json> | canli (S0b) | metin (S11a: ses yok) | ws (S11b: Realtime WebSocket)")
    ap.add_argument("--ws_port", type=int, default=8790, help="S11b: WebSocket kapısı (yalnız 127.0.0.1)")
    ap.add_argument("--canli_aec", default="livekit", choices=["livekit", "livekit_ns", "speex", "webrtc", "yok"])
    ap.add_argument("--canli_kip", default="ac", choices=["ac", "kapali", "bas"]); ap.add_argument("--canli_device", default="")
    ap.add_argument("--canli_max_s", type=float, default=0.0, help="canlı oturumun en uzun süresi (0 = q'ya basılana dek)")
    ap.add_argument("--canli_enjekte", default="", help="düzenek: 16 kHz wav mikrofona eklenir (kullanıcısız tam yük testi)")
    ap.add_argument("--canli_kontrol", default="", help="S10c: istemcinin denetim soketi (ulag.asistan)")
    ap.add_argument("--hafiza_blok", type=int, default=1, help="hafıza M2: kapanışta arka planda çıkarım, açılışta hafıza bloğu sistem istemine (0 kapalı; 23 Ara: varsayılan açık, --hafiza_dizini verilince etkin)")
    ap.add_argument("--n_ctx", type=int, default=0, help="beyin bağlam boyu (0: hafıza bloğu etkinse 8.192, değilse 4.096)")
    ap.add_argument("--hafiza_ham", type=int, default=800, help="hafıza M2: blokta son oturumların ham dökümü, belirteç bütçesi (23 Ara: 800; 0 = son birkaç mesaj)")
    ap.add_argument("--araclar", default="", help="S9: araç tanımları (JSON, OpenAI biçimi); verilirse araç çağırma açık (yürütücü Asistan; 23 Ara)")
    ap.add_argument("--hafiza_dizini", default="", help="hafıza M1: kapanışta oturumun dökümü bu hafıza dizinine kaydedilir (boş: kaydedilmez; ölçüm düzeneği)")
    ap.add_argument("--canli_d_ek_ms", type=float, default=None, help="S0b 83: döngü gecikmesi düzeltmesi (ms; chirp ölçümü − PortAudio kestirimi). Verilmezse `ulag gecikme` kaydı")
    ap.add_argument("--canli_sifir_giris", type=int, default=0, choices=[0, 1], help="S8 kuru koşu: gerçek mikrofon yerine sıfır (oda sesi kaydedilmez)")
    ap.add_argument("--canli_kayit", type=int, default=1, choices=[0, 1], help="mic_ham/mic/out.wav kaydı (kullanıcı sesi; git dışı)")
    ap.add_argument("--part", default=""); ap.add_argument("--out", required=True)
    ap.add_argument("--mock", action="store_true", help="sahte kulak / beyin / TTS (87 validate)"); ap.add_argument("--mock_vad", action="store_true")
    ap.add_argument("--ear", default="seda", choices=["nemotron", "seda", "mihuai"]); ap.add_argument("--ear_threads", type=int, default=1); ap.add_argument("--ear_beam", type=int, default=None)
    ap.add_argument("--ear_max_stream_s", type=float, default=None, help="S7: kulak akışının en uzun yaşı (s), boşta tazelenir (verilmezse sunucu varsayılanı 600; 0 = hiç)")
    ap.add_argument("--ear_restart_erken", type=int, default=None, help="S6: erken duraklamada da akış tazeleme (verilmezse sunucu varsayılanı 1)")
    ap.add_argument("--ear_restart_ms", type=int, default=None, help="S6 kulak akışı tazeleme ön payı (verilmezse sunucu varsayılanı 600)")
    ap.add_argument("--no_warmup", action="store_true"); ap.add_argument("--W", type=int, default=None); ap.add_argument("--o_lead", type=int, default=None)
    s1k = os.environ.get("ULAG_S1_KIPI") == "1"
    ap.add_argument("--yield_ms", type=float, default=0.0 if s1k else 30.0); ap.add_argument("--yield_ops", default="fork_decode")
    ap.add_argument("--yield_pre", type=int, default=None, choices=[0, 1], help="öngörülü yol verme (S1-2; 21 Kas varsayılan: t0'da 1, öteki 0)")
    ap.add_argument("--yield_pre_ms", type=float, default=200.0); ap.add_argument("--yield_pre_hor", type=int, default=640)
    ap.add_argument("--ch1", type=int, default=None, help="ilk parça kelime sayısı (S3 kapısı: 2 ve 4)")
    ap.add_argument("--echo", default="", help="S4: R1 yankı benzetimi 'ser_db,rt60_s' (ör. 30,0.3); boş = kapalı")
    ap.add_argument("--aec", default="", help="S4: istemci yankı gidericisi (speex | speex_isinmis | yok); boş: --echo varsa speex_isinmis, yoksa kapalı")
    ap.add_argument("--ara_ms", type=int, default=None, help="S3b: sessizliğin bu ms'sinde ara flush (0 = kapalı). Verilmezse s3 / s4 → 128, öteki profiller → 0")
    ap.add_argument("--p3_lazy", type=int, default=0, choices=[0, 1], help="G3 kararı: P3 gen'in son token'ını decode etmeden yayımlar")
    ap.add_argument("--piper_shrink", type=int, default=0 if s1k else 1, choices=[0, 1]); ap.add_argument("--out_sr", type=int, default=16000)
    ap.add_argument("--tts", default="eklenti", choices=["ic", "eklenti", "sessiz"], help="S10b: Piper ayrı süreç (eklenti, 28 Kas varsayılan) ya da süreç içi (ic)")
    ap.add_argument("--max_min", type=float, default=42.0); ap.add_argument("--tail_est_s", type=float, default=4.0)
    ap.add_argument("--gap_s", type=float, default=1.0)
    ap.add_argument("--mock_ear_ms", type=float, default=20.0); ap.add_argument("--mock_tts_ms", type=float, default=80.0)
    ap.add_argument("--mock_tts_lead_ms", type=float, default=50.0); ap.add_argument("--mock_tts_delay", default="")
    ap.add_argument("--mock_cmd_ms", type=float, default=25.0); ap.add_argument("--mock_fork_ms", type=float, default=5.0)
    ap.add_argument("--mock_tok_ms", type=float, default=10.0); ap.add_argument("--mock_smp_ms", type=float, default=2.0)
    ap.add_argument("--inject_out_ms", type=float, default=0.0, help="düzenek: P3 fork_decode brain_out damgasına +ms (K2 kör değil ii)")
    ap.add_argument("--inject_late", default="", help="düzenek: P1 FileMic'te 'oturum_sırası:örnek:ms' (o örneğin bloğunda ek bekleme; K2 kör değil i)")
    # bütünleştirme (13 Kasım): kullanıcı kararını bekleyen seçenekler; varsayılanlar KAPALI
    ap.add_argument("--head_ms_first", type=float, default=None, help="PLAN §3.4 ilk parça baş kırpma ms (öneri 10; verilmezse kapalı)")
    ap.add_argument("--head_ms_next", type=float, default=None, help="PLAN §3.4 sonraki parçaların baş sınırı ms (öneri 60; verilmezse kapalı)")
    ap.add_argument("--merge_punct", type=int, default=0, choices=[0, 1], help="yalnız noktalama söyleyen parça komşuya katılır (varsayılan 0)")
    ap.add_argument("--piper_seed", type=int, default=None, help="duzeltme_s2 (B6): P2'nin Piper ORT tohumu (verilmezse ulag.server varsayılanı 1234)")
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    m = run(a)
    print(json.dumps({k: m.get(k) for k in ("ok", "rc", "asili", "wall_s", "n_sessions", "p2", "p1")}, ensure_ascii=False, default=str))
    return 0 if m.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
