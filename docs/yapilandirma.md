# Yapılandırma

Yollar önce ortam değişkenlerinden, sonra `$XDG_CONFIG_HOME/ulag/ayar.json` (varsayılan `~/.config/ulag/ayar.json`; Windows'ta
`%APPDATA%\ulag\ayar.json`) dosyasından okunur. Ayar dosyasını `ulag kur` yazar.

| Anahtar | Ortam değişkeni | Açıklama |
|---|---|---|
| `paket` | `ULAG_PAKET` | Model paketi dizini |
| `llama_dizini` | `ULAG_LLAMA_DIZINI` | llama.cpp b11972 paylaşımlı kütüphaneleri (`libllama.so`, `libggml*.so`; Windows'ta `llama.dll`, `ggml*.dll`) |
| `shim` | `ULAG_SHIM` | Derlenmiş beyin katmanı (`libbrain_shim.so`; Windows'ta `brain_shim.dll`) |
| `piper_ses` | `ULAG_PIPER_SES` | Piper ses modeli (`.onnx`; yanında aynı adlı `.onnx.json`) |
| `hafiza_dizini` | `ULAG_HAFIZA_DIZINI` | Oturumlar arası hafızanın dizini |

Model paketi her açılışta sağlama toplamlarıyla denetlenir; `ULAG_PAKET_DENETIM=boyut` yalnız dosya boyutlarını denetler.

## Dizinler

| Ne | Linux | Windows |
|---|---|---|
| Ayar dosyası, sunucu erişim anahtarı | `~/.config/ulag/` | `%APPDATA%\ulag\` |
| Modeller, kütüphaneler | `~/.local/share/ulag/` | `%LOCALAPPDATA%\ulag\` |
| Oturum kayıtları | `~/.local/share/ulag/kayitlar/` | `%LOCALAPPDATA%\ulag\kayitlar\` |
| Hafıza | `~/.local/share/ulag/hafiza/` | `%LOCALAPPDATA%\ulag\hafiza\` |
