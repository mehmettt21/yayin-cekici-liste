# 📺 Yayın Çekici — Kişisel IPTV & VOD Sistemi

Otomatik toplanan, saatte bir kendini tazeleyen **Türkçe canlı TV + film + dizi** listeleri.
Tek motor: GitHub Actions (bütçeli, paralel, çökerse bile önceki veriyi koruyan tur altyapısı).

---

## 🔗 KULLANIM ADRESLERİ (hepsi ~1 dk içinde tazelenir)

| Ne | Link |
|---|---|
| ⭐ **HEPSİ (canlı + film + dizi, tek link)** | `https://mehmettt21.github.io/yayin-cekici-liste/hepsi.m3u` |
| 🇹🇷 TR canlı + VOD (Xtream m3u_plus) | `https://mehmettt21.github.io/yayin-cekici-liste/get.php?username=yayin&password=cekici6703&type=m3u_plus` |
| 🌍 TÜM kanallar (+ VOD) | `https://mehmettt21.github.io/yayin-cekici-liste/tum.m3u` |
| 📡 NTVSTREAM (897+ kanal) | `https://mehmettt21.github.io/yayin-cekici-liste/ntv.m3u` |
| 🎬 Filmler (TR dublaj) | `https://mehmettt21.github.io/yayin-cekici-liste/filmler.m3u` |
| 📺 Diziler (TR dublaj) | `https://mehmettt21.github.io/yayin-cekici-liste/diziler.m3u` |
| 🎬 HD Film (hdfc) | `https://mehmettt21.github.io/yayin-cekici-liste/hd.m3u` |
| 🎛️ Web arayüzü (özel/anahtarlı) | `https://mehmettt21.github.io/yayin-cekici-liste/#ghp_…` |

## 🔑 XTREAM GİRİŞ (kullanıcı adı / şifre soran uygulamalar için)

```
Sunucu (Playlist URL modu): https://mehmettt21.github.io/yayin-cekici-liste/get.php?username=yayin&password=cekici6703&type=m3u_plus
Kullanıcı adı: yayin
Şifre:        cekici6703
Bağlantı:     25 eşzamanlı
```

## 📱 HIZLI KURULUM

1. **TiviMate / IPTV Smarters / XCIPTV** → "Playlist URL (M3U)" → yukarıdaki ⭐ HEPSİ linkini yapıştır. Bitmiş.
2. **Xtream/Kullanıcı-adı** isteyen uygulamalar → yukarıdaki kullanıcı/şifre bilgisi.
3. **Tarayıcıda izlemek** → web arayüzünü aç, kanala dokun (oynatıcı sayfa içinde çalışır).

## 🛠️ KAYNAK YÖNETİMİ (web arayüzünden)

- **Ekle**: kaynak linkini yaz → "Ekle" → kaynak anında kaydedilir + sadece o kaynak taranır (~1-2 dk).
- **Sil**: "Sil" → kaynak kaydı düşer + temizlik turu (~7 sn) kanallarını tüm listelerden çıkarır.
- **Şimdi Tazele**: tüm kaynakları paralel tarar (saatlik cron zaten otomatik yapar).
- İlk işlemde GitHub anahtarı (ghp_, ☑repo + ☑workflow) istenir; cihazda saklanır, bir daha sorulmaz.

## ⚙️ GÜVENİLİRLİK TASARIMI

- **Paralel tur**: her kaynak kendi süreç + süre bütçesiyle; biri asılı kalsa diğerleri etkilenmez.
- **Anında-drain**: işini bitirip takılan süreçlerin hazır sonucu kuyruktan kurtarılır.
- **Taşıma koruması**: o turda çekilemeyen kaynağın eski kanalları listelerde kalır — liste asla boşalmaz.
- **TR-sıfır koruması**: kanal sayısı 0'a düşerse çıktılar eski sürümde bırakılır.
- **Tek-motor ilkesi**: yayın yalnızca GitHub Actions'tan gelir (yerel bot kapalı — çift-yazma yarışı olamaz).

## 📁 DEPO YAPISI

| Dosya | Görev |
|---|---|
| `actions_tur.py` | Tur orkestrasyonu (hızlı/tam/silme turları, bütçeler, taşıma) |
| `yayin_cekici.py` | Evrensel çekici: M3U / Xtream / Stremio / mHub / sayfa kazıma |
| `ntv_fetcher.py` | ntv.cx özel (API + önbellek + devre kesici) |
| `beyaz_fetcher.py` | beyazelma78 embed (maç + kanal) |
| `hd_fetcher.py` / `vod_fetcher.py` | Film/dizi katalogları + TMDB zenginleştirme |
| `github_yayinci.py` | hepsi/get.php üretimi, kaynak sayaçları, repoya yayım |
| `pages/index.html` | Web arayüzü (5 liste modu + kaynak yönetimi + oynatıcı) |
| `cikti/kaynak_durum.json` | Kaynak başına güncel kanal sayıları (arayüz gösterir) |
