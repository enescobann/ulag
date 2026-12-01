"""Yerel olay yolu (MIMARI §2.2–2.3): Unix soketi üzerinde uzunluk önekli msgpack çerçeveleri; asyncio sunucu ve istemci.

Çerçeve: 4 bayt büyük-endian uzunluk + msgpack (events.pack). Bağlantının ilk çerçevesi taşıma el sıkışmasıdır,
olay değildir: {"bus": 1, "peer": ad} → {"bus": 1, "ok": true} | {"bus": 1, "ok": false, "err": ...}.
Temiz kapanışta {"bus": 1, "bye": true} gider. "bus" anahtarı olaylarda yoktur (zarf katı), böylece ayrışır.

- Eş başına tek bağlantı: aynı adla ikinci bağlantı reddedilir. Sunucu, eşin yalnız kendi src'siyle olay
  yayımlamasına izin verir (peer adı = src; ör. 'client', 'brain', 'harness').
- 'audio' (events.LOSSY) kayıplı: sınırlı kuyruk, dolunca EN ESKİ atılır + sayaç. send() hiçbir zaman beklemez,
  herhangi bir iş parçacığından (ses geri çağırması / DSP) çağrılabilir. Tek üretici varsayılır (sayaç kesinliği).
- Diğer bütün olaylar kayıpsız: sınırsız FIFO, yazıcı önce bunları, sonra en çok 16 ses çerçevesini yazar; drain()
  çekişmeyi soğurur. Kayıpsız kuyruğun tepe boyu stats['rq_max'].
- Soket kapanınca on_close(sebep) tam bir kez çağrılır (G24: istemci söner). sebep: 'bye' (karşı taraf temiz kapattı),
  'eof' (karşı taraf öldü / soket kapandı), 'error' (yazma hatası, bozuk çerçeve), 'local' (biz kapattık).
- Tampon yığını (bayatlık): ses kuyruğu (audio_maxlen) + asyncio yazma tamponu (wbuf_high) + çekirdek (sndbuf) +
  karşı tarafın StreamReader'ı (rx_limit × 2). Kayıp yalnız ilk katmanda olur; diğerleri bekletir. Varsayılanlarla 6 s okuma durmasında
  0 çerçeve düşer, ~6 s bayat ses ve aynı sokette arkasındaki denetim olayları (vad 5,5 s) gecikir (görev E ölçümü). "Kulak kayıp mı
  gecikme mi ister" bir tasarım kararıdır (S0b/72'de ölçülür; ses ve denetim için ayrı soket bir seçenek).
- Donmuş eş (SIGSTOP, GIL/sürücü kilidi) soketi açık bırakır: on_close çağrılmaz. G24'ün "1 s olay yok" yarısı bu yolda kurulamaz
  (§2.2'de heartbeat kaldırıldı; sunucu KONUŞ'ta istemciye düzenli olay yollamaz). Canlı tutma iletisi mi, G24'ü yalnız soket
  kapanmasına daraltmak mı: kullanıcı kararı (görev E; MIMARI'ye dokunulmadı).
torch ve numpy içe aktarmaz.
"""
import asyncio, collections, os, socket, stat, struct, sys, threading, time, traceback
from . import events as E
from . import sistem as SI

HDR = struct.Struct(">I")
MAX_FRAME = 16 << 20
BYE = {"bus": 1, "bye": True}


class BusError(ConnectionError):
    pass


def frame(obj):
    b = E.pack(obj)
    return HDR.pack(len(b)) + b


async def read_frame(reader):
    (n,) = HDR.unpack(await reader.readexactly(4))
    if n > MAX_FRAME: raise BusError(f"çerçeve çok büyük: {n} bayt")
    return E.unpack(await reader.readexactly(n))


class DropOldest:
    """Tek üreticili sınırlı kuyruk: dolunca en eskiyi atar, put() asla beklemez (deque(maxlen) atomik).
    dropped = puts − gets − len: her sayacın tek yazanı var; değer sessizken kesin."""

    def __init__(self, maxlen):
        self.maxlen = maxlen; self._q = collections.deque(maxlen=maxlen); self.puts = 0; self.gets = 0

    def put(self, x):
        self.puts += 1; self._q.append(x)

    def get(self):
        try: x = self._q.popleft()
        except IndexError: return None
        self.gets += 1
        return x

    def __len__(self): return len(self._q)

    @property
    def dropped(self): return self.puts - self.gets - len(self._q)


class _Conn:
    """Tek bağlantının iki ucu için ortak: yazıcı görevi (iki kuyruk), okuyucu görevi, kapanış."""

    def __init__(self, reader, writer, peer, on_event, on_close, *, loop, audio_maxlen, validate, src_check, wbuf_high):
        self.r, self.w, self.peer, self.loop = reader, writer, peer, loop
        self.on_event, self.on_close, self.validate, self.src_check = on_event, on_close, validate, src_check
        self.rq = collections.deque(); self.aq = DropOldest(audio_maxlen)
        self._wake = asyncio.Event(); self._rx_gate = asyncio.Event(); self._rx_gate.set()
        self._tid = threading.get_ident(); self._tasks = []
        self.closed = False; self.closing = False; self.reason = None; self.t_closed = None; self.last_rx_ns = SI.simdi_ns()
        self.stats = collections.Counter(); self.gaps = E.GapTracker(); self.errors = collections.deque(maxlen=20)
        if wbuf_high is not None: writer.transport.set_write_buffer_limits(high=wbuf_high)

    def start(self):
        self._tasks = [self.loop.create_task(self._writer()), self.loop.create_task(self._reader())]

    # ---- gönderme (her iş parçacığından)
    def send(self, ev):
        if self.closed: self.stats["tx_after_close"] += 1; return False
        if ev.get("type") in E.LOSSY: self.aq.put(ev)
        else: self.rq.append(ev)
        if threading.get_ident() == self._tid: self._wake.set()
        elif not self._wake.is_set():
            try: self.loop.call_soon_threadsafe(self._wake.set)
            except RuntimeError: return False                        # döngü kapandı
        return True

    async def _writer(self):
        rq, aq, w, st = self.rq, self.aq, self.w, self.stats
        try:
            while True:
                await self._wake.wait(); self._wake.clear()
                while rq or len(aq):
                    st["rq_max"] = max(st["rq_max"], len(rq))
                    buf, nb = [], 0
                    while rq and nb < (1 << 20):
                        ev = rq.popleft(); f = self._frame(ev)
                        if f is None: continue
                        buf.append(f); nb += len(f); st["tx_ctl" if "bus" in ev else "tx_ev"] += 1
                    for _ in range(16):
                        ev = aq.get()
                        if ev is None: break
                        f = self._frame(ev)
                        if f is not None: buf.append(f); nb += len(f); st["tx_audio"] += 1
                    st["tx_bytes"] += nb
                    w.writelines(buf)
                    await w.drain()
        except asyncio.CancelledError:
            raise
        except (ConnectionError, OSError) as e:
            self.errors.append(f"yazma: {e!r}"); self._close("local" if self.closing else "error")
        except Exception as e:                                          # paketlenemeyen olay vb.
            self.errors.append(f"yazma: {e!r}"); traceback.print_exc(); self._close("error")

    def _frame(self, ev):
        """Paketlenemeyen olay bağlantıyı düşürmez: atlanır, sayılır (make() zaten doğrular)."""
        try: return frame(ev)
        except (TypeError, ValueError, OverflowError) as e:
            self.stats["tx_unpackable"] += 1; self.errors.append(f"paket: {e!r}"); return None

    # ---- alma
    async def _reader(self):
        r = self.r
        try:
            while True:
                if not self._rx_gate.is_set(): await self._rx_gate.wait()
                obj = await read_frame(r)
                self.last_rx_ns = SI.simdi_ns()
                if type(obj) is dict and "bus" in obj:
                    if obj.get("bye"): self._close("bye"); return
                    continue
                self._deliver(obj)
        except asyncio.CancelledError:
            raise
        except BusError as e:                                           # bozuk çerçeve uzunluğu
            self.errors.append(f"okuma: {e!r}"); self._close("error")
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            self._close("local" if self.closing else "eof")             # bye'ımıza karşı tarafın kapatması
        except Exception as e:
            self.errors.append(f"okuma: {e!r}"); self._close("error")

    def _deliver(self, ev):
        st = self.stats
        if self.validate:
            errs = E.validate(ev)
            if not errs and self.src_check and ev["src"] != self.peer:
                errs = [f"src: '{self.peer}' bağlantısı src={ev['src']} yayımlayamaz"]
            if errs:
                st["rx_invalid"] += 1; self.errors.append(errs[:3]); return
        elif type(ev) is not dict or "type" not in ev:
            st["rx_invalid"] += 1; return
        st["rx_audio" if ev["type"] in E.LOSSY else "rx_ev"] += 1
        try: self.gaps.observe(ev)
        except Exception: pass                                          # validate=False iken bozuk zarf
        try: self.on_event(ev)
        except Exception:
            st["cb_err"] += 1; traceback.print_exc()

    # ---- kapanış
    def _close(self, reason):
        if self.closed: return
        self.closed = True; self.reason = reason; self.t_closed = SI.simdi_ns()
        cur = asyncio.current_task()
        for t in self._tasks:
            if t is not cur: t.cancel()
        try: self.w.close()
        except Exception: pass
        if self.on_close is not None:
            try: self.on_close(reason)
            except Exception: traceback.print_exc()

    async def flush(self, timeout=2.0):
        """Kuyruklar ve aktarım tamponu boşalana kadar bekle (kapanış, sınama)."""
        t_end = self.loop.time() + timeout
        while not self.closed and (self.rq or len(self.aq) or self.w.transport.get_write_buffer_size()):
            if self.loop.time() > t_end: return False
            await asyncio.sleep(0.002)
        return not self.closed or self.reason in ("bye", "local")

    async def close(self, timeout=1.0):
        """Temiz kapanış: bekleyenleri gönder, bye, kapat."""
        if self.closed: return
        self.closing = True; self.rq.append(BYE); self._wake.set()
        await self.flush(timeout)
        self._close("local")
        try: await asyncio.wait_for(self.w.wait_closed(), timeout)
        except Exception: pass

    def pause_reading(self): self._rx_gate.clear()             # sınama kancası: okumayı durdur (geri basınç)
    def resume_reading(self): self._rx_gate.set()

    def info(self):
        return {"peer": self.peer, "closed": self.closed, "reason": self.reason, "audio_dropped": self.aq.dropped,
                "audio_q": len(self.aq), "rq": len(self.rq), **self.stats, "gaps": self.gaps.report(),
                "errors": [str(e) for e in self.errors]}


def _set_sndbuf(writer, sndbuf):
    if sndbuf:
        writer.get_extra_info("socket").setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, int(sndbuf))


class BusServer:
    """P2 tarafı. on_event(peer, ev), on_peer(peer), on_close(peer, sebep) olay döngüsünde çağrılır.
    send(peer, ev) bağlı değilse False döner (stats['tx_nopeer'])."""

    def __init__(self, path, on_event, *, on_peer=None, on_close=None, audio_maxlen=50, validate=True, src_check=True,
                 rx_limit=1 << 16, sndbuf=None, wbuf_high=None, hello_timeout=2.0):
        self.path, self.on_event, self.on_peer, self.on_close = path, on_event, on_peer, on_close
        self.kw = dict(audio_maxlen=audio_maxlen, validate=validate, src_check=src_check, wbuf_high=wbuf_high)
        self.rx_limit, self.sndbuf, self.hello_timeout = rx_limit, sndbuf, hello_timeout
        self.peers = {}; self.gone = {}; self.stats = collections.Counter(); self._srv = None

    async def start(self):
        if SI.tcp_mi(self.path):                                          # S11c: Windows (ya da ULAG_SOKET=tcp) — yerel TCP + anahtar
            self._anahtar = SI.anahtar()                                  # açılışta sabitlenir
            if not self._anahtar: raise BusError("TCP taşıma için ULAG_SOKET_ANAHTARI gerekli (ulag.run üretir)")
            h, p = SI.tcp_ayir(self.path)
            self._srv = await asyncio.start_server(self._accept, host=h, port=p, limit=self.rx_limit)
            return self
        if os.path.exists(self.path):
            if not stat.S_ISSOCK(os.stat(self.path).st_mode): raise BusError(f"{self.path} soket değil, silinmedi")
            os.unlink(self.path)                                          # bayat soket (çökmüş sunucu)
        self._srv = await asyncio.start_unix_server(self._accept, path=self.path, limit=self.rx_limit)
        os.chmod(self.path, 0o600)
        return self

    async def _accept(self, reader, writer):
        try:
            hello = await asyncio.wait_for(read_frame(reader), self.hello_timeout)
        except Exception:
            self.stats["bad_hello"] += 1; writer.close(); return
        peer = hello.get("peer") if type(hello) is dict and hello.get("bus") == 1 else None
        err = None
        if peer not in E.SRCS: err = f"geçersiz eş adı {peer!r}"
        elif SI.tcp_mi(self.path) and not SI.anahtar_dogru(hello.get("anahtar"), self._anahtar): err = "anahtar yok ya da yanlış"
        elif peer in self.peers: err = f"'{peer}' zaten bağlı (eş başına tek bağlantı)"
        if err:
            self.stats["rejected"] += 1
            try:
                writer.write(frame({"bus": 1, "ok": False, "err": err})); await writer.drain()
            except Exception: pass
            writer.close(); return
        _set_sndbuf(writer, self.sndbuf)
        writer.write(frame({"bus": 1, "ok": True})); await writer.drain()
        loop = asyncio.get_running_loop()
        c = _Conn(reader, writer, peer, lambda ev, p=peer: self.on_event(p, ev), None, loop=loop, **self.kw)
        c.on_close = lambda reason, p=peer, cc=c: self._gone(p, cc, reason)
        self.peers[peer] = c; c.start(); self.stats["accepted"] += 1
        if self.on_peer is not None: self.on_peer(peer)

    def _gone(self, peer, conn, reason):
        if self.peers.get(peer) is conn: del self.peers[peer]
        self.gone[peer] = conn
        if self.on_close is not None: self.on_close(peer, reason)

    def send(self, peer, ev):
        c = self.peers.get(peer)
        if c is None: self.stats["tx_nopeer"] += 1; return False
        return c.send(ev)

    def conn(self, peer): return self.peers.get(peer) or self.gone.get(peer)

    async def flush(self, peer=None, timeout=2.0):
        cs = [self.peers[peer]] if peer else list(self.peers.values())
        return all([await c.flush(timeout) for c in cs if c is not None])

    async def close(self, timeout=1.0):
        if self._srv is not None: self._srv.close()
        for c in list(self.peers.values()): await c.close(timeout)
        if self._srv is not None:
            try: await asyncio.wait_for(self._srv.wait_closed(), timeout)
            except Exception: pass
        SI.adres_birak(self.path)


class BusClient:
    """P1 (ya da beyin, düzenek) tarafı. on_event(ev), on_close(sebep) olay döngüsünde çağrılır.
    send(ev) her iş parçacığından, beklemeden. last_rx_ns: son çerçevenin alınış anı (G24 '1 s olay yok' bekçisi için)."""

    def __init__(self, path, peer, on_event, *, on_close=None, audio_maxlen=50, validate=True, rx_limit=1 << 16,
                 sndbuf=None, wbuf_high=None):
        self.path, self.peer, self.on_event, self.on_close = path, peer, on_event, on_close
        self.kw = dict(audio_maxlen=audio_maxlen, validate=validate, src_check=False, wbuf_high=wbuf_high)
        self.rx_limit, self.sndbuf = rx_limit, sndbuf; self.c = None

    async def connect(self, timeout=2.0, wait_s=0.0):
        """wait_s > 0: soket dosyası belirene kadar o kadar dene (sunucu açılırken)."""
        t_end = time.monotonic() + wait_s
        while True:
            try:
                if SI.tcp_mi(self.path):
                    h, p = SI.tcp_ayir(self.path); r, w = await asyncio.open_connection(h, p, limit=self.rx_limit)
                else: r, w = await asyncio.open_unix_connection(self.path, limit=self.rx_limit)
                break
            except (FileNotFoundError, ConnectionRefusedError):
                if time.monotonic() >= t_end: raise
                await asyncio.sleep(0.01)
        _set_sndbuf(w, self.sndbuf)
        w.write(frame({"bus": 1, "peer": self.peer, **({"anahtar": SI.anahtar()} if SI.tcp_mi(self.path) else {})})); await w.drain()
        ack = await asyncio.wait_for(read_frame(r), timeout)
        if type(ack) is not dict or not ack.get("ok"):
            w.close(); raise BusError(ack.get("err") if type(ack) is dict else "el sıkışma başarısız")
        self.c = _Conn(r, w, self.peer, self.on_event, self._closed, loop=asyncio.get_running_loop(), **self.kw)
        self.c.start()
        return self

    def _closed(self, reason):
        if self.on_close is not None: self.on_close(reason)

    def send(self, ev):
        return self.c.send(ev) if self.c is not None else False

    async def flush(self, timeout=2.0): return await self.c.flush(timeout)
    async def close(self, timeout=1.0):
        if self.c is not None: await self.c.close(timeout)

    @property
    def closed(self): return self.c is None or self.c.closed
    @property
    def reason(self): return None if self.c is None else self.c.reason
    @property
    def last_rx_ns(self): return None if self.c is None else self.c.last_rx_ns
    @property
    def audio_dropped(self): return 0 if self.c is None else self.c.aq.dropped
    def info(self): return {} if self.c is None else self.c.info()

    async def __aenter__(self): return await self.connect()
    async def __aexit__(self, *a): await self.close()


class Router:
    """Sunucu içi tür → abone dağıtımı. Sıra yöneticisi yalnız subscribe_turn(TurnInbox) ile bağlanır; gt ona ulaşmaz (D9).
    subscribe('*', cb) kaydedici/ölçüt içindir (gt dahil her şeyi görür).
    Yalıtım (görev E): her abone kendi try/except'inde; birinin istisnası (ör. kaydedicide ENOSPC) ötekileri ve sıra yöneticisini
    durdurmaz, abone adıyla errors'a sayılır (ilk örnekler err_ex). Sıra yöneticisine giriş (tür, src) beyaz listesinden geçer
    (events.TURN_SRC): src='harness' ya da türe yabancı src step'e gitmez, turn_rejected'a sayılır. step'teki istisna
    subscribe_turn(on_error=...) ile sahibine (TurnHost: kayıt + 'şüphedeysen sus' güvenli durumu) iletilir."""

    def __init__(self):
        self._subs = collections.defaultdict(list); self._all = []; self.counts = collections.Counter()
        self.errors = collections.Counter(); self.err_ex = []; self.turn_rejected = collections.Counter()

    @staticmethod
    def _is_turn(cb):
        return isinstance(cb, E.TurnInbox) or isinstance(getattr(cb, "__self__", None), E.TurnInbox)

    def subscribe(self, types, cb):
        if self._is_turn(cb): raise E.GtLeak("sıra yöneticisi yalnız subscribe_turn() ile bağlanır (D9)")
        if types == "*": self._all.append(cb); return
        for t in types:
            if t not in E.TYPES: raise ValueError(f"bilinmeyen tür {t!r}")
            self._subs[t].append(cb)

    def subscribe_turn(self, inbox, on_error=None):
        """on_error(ev, exc): step (ya da zarflama) istisnası; verilmezse errors['turn']'a sayılır ve akış sürer."""
        if not isinstance(inbox, E.TurnInbox): raise TypeError("TurnInbox bekleniyor")
        def turn_in(ev, inbox=inbox):
            if not E.turn_src_ok(ev):
                self.turn_rejected[f"{ev.get('type')}/{ev.get('src')}"] += 1; return
            try: inbox.push(ev)
            except Exception as e:
                if on_error is None: self._err("turn", e)
                else: on_error(ev, e)
        turn_in.__name__ = "turn"
        for t in E.TURN_INPUTS: self._subs[t].append(turn_in)

    def _err(self, name, e):
        self.errors[name] += 1
        if len(self.err_ex) < 10: self.err_ex.append(f"{name}: {traceback.format_exc()[-1200:]}")

    def dispatch(self, ev):
        t = ev["type"]; self.counts[t] += 1
        for cb in self._all + self._subs.get(t, []):
            try: cb(ev)
            except Exception as e: self._err(getattr(cb, "__name__", repr(cb))[:40], e)
