# Sorun giderme

Önce `ulag denetle` çalıştırın: kurulumun her parçasını denetler, her satır ✓ olmalıdır.

| Belirti | Olası neden ve çözüm |
|---|---|
| "mikrofondan ses gelmiyor" uyarısı | Mikrofon işletim sisteminde susturulmuş olabilir. PipeWire'da: `wpctl set-mute @DEFAULT_AUDIO_SOURCE@ 0` |
| "mikrofon kırpılıyor" uyarısı ya da alakasız cevaplar | Mikrofon kazancı çok yüksek; kırpılan ses tanıma doğruluğunu ciddi biçimde düşürür. Sessiz bir odada düzey −30…−40 dBFS civarında olmalıdır. Kazanç artırma (`Mic Boost`) kapatılıp düzey düşürülebilir: `wpctl set-volume @DEFAULT_AUDIO_SOURCE@ 0.5` |
| Asistan kendi sesine cevap veriyor ya da kendini kesiyor | Yankı giderici kapalı olabilir (`--aec yok`). Hoparlörle kullanımda `ulag gecikme` ile gecikmeyi ölçün: bazı aygıtlarda ses sürücüsü gecikmenin bir kısmını bildirmez (bir dizüstünde 65 ms eksik). Hoparlör düzeyini düşürün ya da kulaklık kullanın |
| `llama.cpp kütüphaneleri bulunamadı` | `ulag kur` tamamlanmamış ya da `ULAG_LLAMA_DIZINI` yanlış |
| `bs_init başarısız` ya da GPU bulunamadı | NVIDIA sürücüsünü ve CUDA 12 çalışma zamanını denetleyin (`ulag denetle`); gerekirse `pip install "ulag[cuda]"` |
| `TTS eklentisi kurulu değil` | `pip install ulag-piper` |
| `paket bozuk` ya da `sağlama toplamı tutmuyor` | Model paketi eksik ya da değiştirilmiş; `ulag kur` ile yeniden indirin |
| `PortAudio açılamadı` | `sudo apt install libportaudio2`; aygıtı `ulag cihazlar` ile denetleyin |
| "beyin ara katmanı eski (dilbilgisi yok); araçlar bu oturumda kapalı" | Yükseltmeden sonra `ulag kur`'u yeniden çalıştırın. Windows'ta bu sürümde beklenen davranış |
| Windows'ta ses kesik geliyor, söz yanlış anlaşılıyor | Aygıt WASAPI dışında bir sürücüyle (MME, DirectSound) açılmış olabilir; bunlar 10 ms'lik bloklarla sürekli taşar. `--cihaz` verilmezse `ulag` WASAPI'nin varsayılan aygıtlarını seçer. Aygıtı elle verirken `ulag cihazlar` çıktısının sürücü sütununda WASAPI yazan adı seçin, ör. `--cihaz "Realtek(R) Audio WASAPI"` |
