# Kurulum

## Gereksinimler

| | Gerekli | Denenen |
|---|---|---|
| İşletim sistemi | Linux x86_64 ya da Windows 10/11 x64 | Ubuntu 24.04; Windows 11 (Türkçe) |
| Ekran kartı | NVIDIA, CUDA 12 uyumlu sürücü; beyin için ~3 GB boş kart belleği | RTX 4060 Laptop, 8 GB (daha küçük kartlar denenmedi) |
| Python | 3.10 veya üstü | 3.12 |
| Sistem paketleri | Linux: `gcc` (beyin katmanını derlemek için), `libportaudio2`. Windows: gerekmez | |
| Ses aygıtı | PortAudio'nun gördüğü herhangi bir mikrofon ve hoparlör | Dizüstü dahili mikrofon ve hoparlörü |
| Disk | ~4 GB | |

Çalışırken süreçlerin bellek kullanımı: beyin ~3,0 GB, sunucu ~260 MB, ses eklentisi ~290 MB, istemci ~110 MB.

## Linux

```bash
sudo apt install gcc libportaudio2
python3 -m venv .venv && . .venv/bin/activate
pip install "ulag[cuda]" ulag-piper
ulag kur
ulag denetle
```

- `ulag`: çekirdek kütüphane ve `ulag` komutu (Apache-2.0).
- `[cuda]`: CUDA 12 çalışma zamanı ve cuBLAS'ı Python paketi olarak kurar (~530 MB). Sistemde CUDA 12 çalışma zamanı kuruluysa
  gerekmez.
- `ulag-piper`: ses eklentisi (GPL-3.0, ayrı paket). Kurulu değilse asistan açılmaz ve nedenini bildirir.

## Windows

PowerShell'de (C derleyicisi gerekmez; beyin katmanı paketle önceden derlenmiş gelir):

```powershell
py -3.12 -m venv .venv; .venv\Scripts\activate
pip install "ulag[cuda]" ulag-piper
ulag kur
ulag denetle
```

Windows 11'de `pip install` ~740 MB indirdi (en büyükleri cuBLAS 553 MB ve onun bağımlılığı NVRTC 76 MB).

!!! warning "Windows'ta hafıza çıkarımı ve araçlar"
    Windows için önceden derlenmiş beyin katmanı bu sürümde dilbilgisi desteği taşımıyor. Windows'ta oturum sonu hafıza
    çıkarımı yapılmaz (dökümler yine kaydedilir) ve araçlar kapalı açılır; asistan bunu uyarıyla bildirir.

## `ulag kur`

Kurulum aracı, indirme gereken her adımda önce boyutu gösterir ve onay ister (`--evet` ile sormadan devam eder). İndirilen her
dosya SHA-256 sağlama toplamıyla doğrulanır.

| Adım | İşlem | Boyut | Yerel kaynak seçeneği |
|---|---|---|---|
| 1 | llama.cpp b11972 CUDA kütüphanelerini GitHub sürüm arşivinden indirir | kurulumda gösterilir; açıldıktan sonra ~190 MB | `--llama-kaynak DİZİN\|ARŞİV` |
| 2 | llama.cpp ile dil modeli arasındaki küçük C katmanını `gcc` ile derler (Windows'ta paketle gelen DLL sağlama toplamıyla denetlenip kopyalanır) | | |
| 3 | Model paketini (dil modeli, konuşma tanıma, VAD, `manifest.json`) model bankasından indirir | 2,89 GB | `--paket DİZİN` |
| 4 | Piper sesini (`tr_TR-dfki-medium`) indirir | 63 MB | `--piper-ses DOSYA` |

Dosyalar `~/.local/share/ulag/` (Windows: `%LOCALAPPDATA%\ulag`) altına yerleştirilir ve yollar `~/.config/ulag/ayar.json`
(Windows: `%APPDATA%\ulag\ayar.json`) dosyasına yazılır. `ulag denetle` kurulumun her parçasını denetler; her satır ✓ olmalıdır.

## Yükseltme

```bash
pip install -U "ulag[cuda]" ulag-piper
ulag kur
```

0.1.0a3 ve sonrasında hafıza çıkarımı ve araç çağırma, beyin katmanının dilbilgisi desteğiyle yeniden derlenmesini ister; bu yüzden
yükseltmeden sonra `ulag kur` yeniden çalıştırılmalıdır. Eski katmanla asistan yine açılır, ama çıkarım atlanır ve araçlar kapalı
kalır.

## Hoparlörle kullanım

Kulaklıksız kullanıyorsanız bir kez `ulag gecikme` çalıştırın (~25 saniye ses çalar). Hoparlörden mikrofona gecikmeyi ölçer ve aygıta
göre kaydeder; bazı ses sürücüleri gecikmenin bir kısmını bildirmediği için yankı giderici bu düzeltme olmadan zorlanabilir.
