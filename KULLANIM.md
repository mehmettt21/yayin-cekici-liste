# Yayın Çekici — Kullanım

## 🎯 SABİT LİSTE ADRESLERİ (GitHub CDN — asla değişmez)
**TÜM kanallar** (ülke filtresiz, her kaynaktan): `https://raw.githubusercontent.com/mehmettt21/yayin-cekici-liste/main/tum.m3u`
Bot her tazelemede listeyi GitHub'a pushlar. **Liste SADECE TÜRKİYE yayınlarından oluşur** (🇹🇷 filtresi: geil Turkey + panel "| TR |" grupları + TVVOO cfg-tr Türkçe paketi):
```
https://raw.githubusercontent.com/mehmettt21/yayin-cekici-liste/main/liste.m3u   ← uzantılı, TÜM programlar direkt indirir
https://raw.githubusercontent.com/mehmettt21/yayin-cekici-liste/main/get.php?username=yayin&password=cekici6703&type=m3u_plus
```
- `liste.m3u` **.m3u uzantılıdır** — "M3U linki girince direkt indiren" uygulamaların (eski Tizen app'leri, siptv, VLC vb.) tam istediği form; `get.php` Xtream-form'u (kullanıcı+şifre gömülü). İkisi de AYNI içerik: TR kanallar, m3u_plus formatı, kategorili.
- Tüm IPTV uygulamalarında bir kez ekle — sonsuza kadar aynı kalır, içerik botla saatlik tazelenir.
- JSON: `…/main/yayinlar.json` · Güncellik: `…/main/guncellik.json` · raw CDN ~5 dk cache.
- Push modülü: `github_yayinci.py` (bot'a bağlı; token `/tmp/gh_token` veya `GH_TOKEN` — GitHub'dan tek tık iptal edilebilir).

## 🔑 XTREAM GİRİŞİ (kullanıcı adı / şifre / sunucu formatı)
IPTV uygulaması **Kullanıcı adı + Şifre + Sunucu** soruyorsa şunu gir:
| Alan | Değer |
|---|---|
| **Sunucu / Server URL** | `https://raw.githubusercontent.com/mehmettt21/yayin-cekici-liste/main` |
| **Kullanıcı adı (any/username)** | `yayin` |
| **Şifre (any/password)** | `cekici6703` |
| **Max bağlantı** | `25` (az önce yükseltildi) |
## ⚠️ "Yayınlar görünmüyor" — ÇÖZÜM
Xtream **girişi** statik CDN'de çalışır ama **kategori/kanal listeleme** çağrıları (`action=get_live_streams`) dinamiktir — GitHub raw bu sorguları ayrıştıramaz; bu yüzden **Xtream giriş modunda** bazı uygulamalar boş liste görür. Çözüm: uygulamada **"M3U URL / Playlist URL ile giriş"** seçeneğini kullan:
- **IPTV Smarters / XCIPTV:** açılışta "Login with Playlist URL" (veya "+ Add Playlist" → M3U URL) → yukarıdaki get.php adresini yapıştır
- **TiviMate:** Add playlist → M3U → get.php adresi
- **Smart IPTV (siptv):** siptv.app/my-list → bu get.php adresini yükle
- **VLC:** Akış → Ağ → get.php adresi
- Bu modda kanallar **kategorili** gelir (group-title), 996+ kanal listelenir ✓ — test edildi.
- Not: "Xtream API login" modu yalnızca bizim sunucu canlıyken (tünel üzerinden) tam çalışır; CDN'de giriş yanıtını (auth=1, max bağlantı 25) döner ama listeleme için playlist modu şart.

- Statik `get.php` + `player_api.php` CDN'de yayınlanır (bot saatlik tazeler): `…/main/get.php?username=yayin&password=cekici6703&type=m3u_plus` → tam liste (996+ kanal, direkt stream URL'leriyle).
- Uygulama sadece **playlist URL** soruyorsa yukarıdaki get.php adresini olduğu gibi yapıştır.
- Sunucudaki **tam Xtream API** (`player_api.php?action=…`, kategoriler, `/live/u/p/ID.m3u8` redirect) `yayin_cekici.py` içinde hazır; tünel üzerinden erişilebilir olduğunda aynı kullanıcı adı/şifre orada da çalışır.

Site(ler)deki **tüm yayın linklerini player açmadan otomatik** toplar, **M3U + TXT** üretir ve indirme seçeneği sunar.

## 1) `yayin_cekici.html` — sadece HTML, çift tık yeter

Kurulum/sunucu yok: **`yayin_cekici.html` dosyasını indir, Chrome/Edge ile çift tıkla** (file:// olarak açılır). Tarama doğrudan tarayıcıda yapılır.

- Site adres(ler)ini yaz (örn. `http://92.5.19.59:1907`) → **Taramayı Başlat**
- Bitince **⬇ M3U İNDİR** / **⬇ TXT İNDİR** / **⬇ JSON İNDİR** / **📋 Kopyala** butonları aktifleşir
- Son tarama tarayıcıya kaydedilir: sayfayı kapatıp açsan da indirme butonları hazır gelir
- Bu panel CORS başlığını açık gönderdiği için tarayıcıdan **direkt** çeker; CORS'u kapalı sitelerde **proxy yarışı** devreye girer: 5 genel proxy'ye paralel istek atılır, en hızlısı kazanıp önbelleğe alınır (şifreli istekler asla proxy'den geçirilmez)
- Not: Arena içi önizlemede ağ erişimi kısıtlıdır — gerçek kullanım için dosyayı indirip bilgisayarında aç. En temiz sonuç dosyayı yerelde açmaktır.
- Tarayıcı CORS/oturum kısıtları yüzünden girişli tarama her sitede çalışmayabilir; inatçı siteler için Python sürümünü kullan.

### "HTTPS uyarısı" ve çözümleri
Sayfa HTTPS'ten açılırsa (Arena önizlemesi, bulut disk, vs.) tarayıcı; HTTP sitelere direkt isteği **karışık içerik** kuralıyla bloklar. Üç çözüm:
1. **Dosyayı indir + çift tıkla** → `file://` olur; bu panel gibi CORS'u açık sitelere direkt bağlanır, proxy hiç gerekmez.
2. **Özel relay** → sayfadaki *Özel relay* alanına **kendi proxy adresini** yaz (hedef siteyi değil! — yanlışlıkla hedef yazılırsa uygulama bunu algılayıp site listesine taşır ve relay'i sıfırlar). `{url}` yer tutucusu kullan (`https://x.workers.dev/?url={url}`) ya da sadece adresi yaz, `?url=` otomatik eklenir. Kaydolur, sonraki açılışlarda hatırlanır.
   - **relay.py (yanında verilir, kurulumsuz):** aynı Wi-Fi'daki bir bilgisayarda `python relay.py` çalıştır → telefon HTML dosyasında relay alanına `http://<bilgisayar-ip>:8899/?url={url}` yaz. Telefon→PC→hedef site akışı; hızlı ve sınırsız.
   - **Kalıcı açık internet relay'i** istersen Cloudflare Workers'a (workers.dev → Create Worker) bunu yapıştır ve yayına al:
   ```js
   export default {
     async fetch(req) {
       const u = new URL(req.url).searchParams.get('url');
       if (!u) return new Response('url param gerekli', { status: 400 });
       const r = await fetch(u, { headers: { 'User-Agent': 'Mozilla/5.0' } });
       const h = new Headers(r.headers);
       h.set('Access-Control-Allow-Origin', '*');
       return new Response(r.body, { status: r.status, headers: h });
     }
   }
   ```
3. **Python web arayüzü** (`python yayin_cekici.py`) → tarama **sunucu tarafında** yapılır; HTTPS/HTTP/CORS hiç fark etmez, çerezli girişler de çalışır.

## 2) `yayin_cekici.py` — Python sürümü (daha güçlü tarama, kurulum gerektirmez)

### Web arayüzüyle (indirme butonlu)
```
python yayin_cekici.py
```
Tarayıcıda `http://127.0.0.1:8099` açılır. Site adres(ler)ini her satıra bir tane yaz, kullanıcı adı/şifre gerekirse gir, **Taramayı Başlat** de. Bitince:
- ⬇ **M3U İNDİR** → `yayinlar.m3u`
- ⬇ **TXT İNDİR** → `yayinlar.txt`

Port değiştirmek için: `python yayin_cekici.py --port 8888`

### Komut satırıyla (tek komut, dosya üretir)
```
python yayin_cekici.py http://92.5.19.59:1907
python yayin_cekici.py http://site1 http://site2 -u KULLANICI -p SIFRE
```
Çıktılar `cikti/yayinlar.m3u` ve `cikti/yayinlar.txt` olarak kaydedilir.

## Otomatik bulma yöntemleri (sırayla dener)
0. **Stremio eklenti manifesti** → `.../manifest.json` (veya `stremio://`) adresi görülünce addon API zinciri yürütülür: manifest → catalog → her kanal için stream → `.m3u8` linkleri (TVVOO, Vavoo tabanlı addonlar ve tüm Stremio TV addonları desteklenir; arama gerektiren kataloglar atlanır, genre seçenekli kataloglar boşsa tür tür denenir).
0b. **mHub Addon Protocol v2** (GEIL.TO gibi mHub siteleri) → `/mhub-addon.json` görülünce: depo → addonlar → katalog (`nextCursor` sayfalama takip edilir) → her öğe için `/resolve?url=...` → gerçek `.m3u8`. Ülke etiketleri (`tags`) grup olur (`GEIL.TO Live TV | Turkey`), `ids.tvg` EPG kimliği olarak yazılır. SPA rotalı adresler (`#/channels`) otomatik temizlenir — sadece kök adres yeter.
1. **Doğrudan liste** → 30+ yaygın yolda M3U / JSON / XSPF-XML / TXT liste arar (`/`, `/index.m3u`, `/playlist.m3u`, `/get.php`, `/channels.json`, `/api/channels`…). (Bu panelde liste `/` adresinde zaten açık — 313 kanal direkt geldi.)
2. **Xtream Codes API** → `player_api.php` ile oturum açıp tüm canlı yayınları kategori gruplarıyla çeker (çoğu "benzer panel" bu API'yi kullanır).
3. **Otomatik giriş + tarama** → JSON/form login denemeleri yapar, başarılıysa kanal sayfalarını kendi gezer; sayfalama (`?page=N`), `<video>/<iframe>/<embed>` gömüleri ve `data-*` niteliklerini de tarar.
4. **Anonim tarama** → giriş gerektirmeyen sitelerde sayfaları gezer ve yayın linklerini toplar.

## Desteklenen formatlar
- **Girdi:** site adresleri · M3U/M3U8 içeriği · TXT ("Ad | link", "Ad,link", "Ad;link") · JSON (name+url yapıları, Xtream dahil) · XSPF/XML çalma listesi — hepsi **doğrudan kutuya yapıştırılabilir**, otomatik algılanır
- **Yakalanan akışlar:** HLS `.m3u8`, DASH `.mpd`, `.mp4` `.mkv` `.webm` `.m4v` `.mov` `.ts` `.flv` `.mp3` `.aac` + `rtmp` `rtsp` `udp` `rtp` `mms` protokolleri + protokol-bağımsız (`//cdn/...`) linkler
- **Çıktı:** `yayinlar.m3u` (VLC, IPTV Smarters, TiviMate vb. açar) + `yayinlar.txt` (gruplu düz metin) + `yayinlar.json` (`{"olusturma","toplam","gruplar","kaynaklar","kanallar":[{"ad","grup","tvg","url"}]}` şeması — uygulamalarla entegrasyon için)
- **Kalite filtresi (HTML sürümde onay kutusu):** aynı kanalın 4K/FHD/HEVC/HD/SD kopyalarını teke düşürür

## 🤖 Bot ajanı: otomatik yenileme (sunucu modunda çalışır)
- **`bot_ajans.py`** arka planda çalışır: `bot_siteler.txt` içindeki siteleri **ayarlanan aralıkla** (şu an her saatte) yeniden tarar, tokenlar eskimiş olsa bile `cikti/yayinlar.m3u/.txt/.json` dosyalarını taze tutar. **Aktif kaynaklar (TÜMÜ):** `https://geil.to` + `http://92.5.19.59:1907` (313 kanallık panel) + `https://tvvoo.stremio-italia.eu/cfg-tr/manifest.json` (TVVOO Stremio eklentisi) — üçü tek listede birleştirilip GitHub CDN'e pushlanır.
- Site eklemek/çıkarmak: `bot_siteler.txt` düzenle (# satırları yorumdur), bot sonraki turda otomatik uygular.
- Aralık/limit: `BOT_ARALIK=3600 BOT_LIMIT=500 python bot_ajans.py`
- Kayıtlar: `cikti/bot_gunluk.txt` (tüm tarama günlükleri) + `cikti/bot_gecmis.json` (son 30 tur özeti).
- Sunucu arayüzü sayfa açılışında **"🤖 Son otomatik güncelleme: … — N kanal hazır"** gösterir; indirme butonları dosya varsa hemen aktiftir.

## 🛡 Tünel bekçisi: tek adres, kendini onaran
- **`tunel_bekcisi.py`** → `mux.py` (9000) + cloudflared tüneli yönetir: tünel düşerse otomatik yeniden kurar, güncel adresi `cikti/tunel_adresleri.txt`'ye yazar.
- Tek adres hem **arayüz** (`/`) hem **relay** (`/relay/?key=...&url={url}`) servis eder.
- ⚠️ trycloudflare hızlı tüneller geçicidir; bekçi yeniden kurduğunda **adres değişir** (dosyadan oku). Sabit adres isteyen: Cloudflare hesabıyla kalıcı tünel kurar (ücretsiz).

## 📱 Telefon uygulaması (APK tarzında, kurulum yok)
Tünel adresini telefon Chrome'da aç: **`https://<tünel-adresi>.trycloudflare.com`**
- **📲 Yükle** butonuna bas (veya Chrome menüsü → *Uygulamayı yükle / Ana ekrana ekle*) → ana ekrana ikonlu, tam ekran açılan **uygulama** olur (Chrome WebAPK — derlemesiz APK deneyimi).
- **Gerçek APK istersen:** paketteki `android/` klasörü hazır Android Studio projesidir (WebView arayüz + **ExoPlayer** oynatıcı); `Build → Build APK` ile derlenir → `android/README.md`.
- **Kanallar:** arama, ülke/grup filtreleri, ⭐ favoriler, dokun→izle (HLS oynatıcı yerleşik) + **🔗 M3U linki yapıştır → İndir**: herhangi bir M3U/playlist adresini kutuya yapıştır, uygulama relay üzerinden indirip kanalları anında listeye ekler (kalıcı saklanır; Ayarlar→Sıfırla temizler).
- **İndir:** bot durumu + M3U/TXT/JSON indirme + "Şimdi Tara".
- **Kumanda sekmesi → 🤖 Bot yönetimi:** botun sürekli tarayacağı siteleri buradan ekle/sil (her satıra bir adres → *💾 Kaydet*); *⚡ Şimdi Tazele* botu ANINDA tetikler. Aynı bölüm `/kumanda` sayfasında da vardır.
- **Ayarlar:** 5 tema (Gece/OLED/Orman/Mor/Gündüz), 4 yazı tipi (Sistem/Yuvarlak/Serif/Mono), yazı boyutu, kart yoğunluğu, TV modu — hepsi kaydedilir.
- Uygulama 1.5 sn'de bir **telefon hedefli kumanda komutlarını** dinler: `/kumanda` sayfasından uzaktan yönetilebilir.

## 🎛 Kumanda — kumanda tarzı uzaktan erişim
`https://<tünel-adresi>/kumanda` — gerçek kumanda görünümü:
- Hedef seç: **📺 TV** (TV'deki uygulamayı yönetir) veya **📱 Telefon**.
- D-pad (▲▼◀▶ + OK), Geri, CH±, ses, sayı tuşları (kanala numarayla git), Çal/Dur, Durdur, Kapat.
- Aşağıda **sunucu kumandası**: "⚡ Şimdi Tara" botu anında tetikler; durum satırı botun son güncellemesini gösterir.
- Komutlar sunucudaki kuyruğa gider, cihazlar 1.5 sn'de bir çeker (key ile korunur).

## 📺 Samsung TV (2019 ve öncesi Tizen) — WGT paketi + tarayıcı yolu
- **En kolay:** TV'nin internet tarayıcısına `https://<tünel-adresi>/tv` yaz → tam ekran TV arayüzü: **sol kategoriler menüsü (ülke/grup) + sağ kanal ızgarası**, ok tuşlarıyla gezinme, OK izle, sayılarla kanal. 2014 ve öncesi Orsay TV'lerde de budur (WGT kurulamaz).
- **Sağlam player:** yayın düşerse 2 kez yeniden bağlanır; kapalı kanalda otomatik olarak sonraki kanala geçer; canlı listede kanal biterse döngüsel devam eder.
- **WGT paketi:** `YayinCekiciTV.wgt` (hazır) + `samsung_wgt/` klasörü. Tizen Studio ile: TV'de Apps → kumandadan 1-2-3-4-5 → Developer Mode ON; Tizen Studio Device Manager + Samsung sertifikası (DUID) → projeyi import → Run/Package. Adım adım anlatım: `samsung_wgt/OKU.md`.
- WGT kurulumunda uygulama ilk açılışta **sunucu adresini sorar** (tünel adresi girilir, bir kez hatırlanır).
- TV uygulaması da `/kumanda`'ya dinler (hedef: 📺 TV) — kanal değiştirme, gezinme, ses uzaktan.

## ⚠️ Sık yapılan hata: relay alanına uygulama adresi yazmak
"Özel relay" alanına **yalnızca** relay.py/Worker gibi GERÇEK proxy adresleri yazılır. Uygulama tünel adresi (…trycloudflare.com) relay DEĞİLDİR — o adres tarayıcıda AÇILIR. HTML dosyası artık bunu tespit eder: relay'in example.com'u gerçekten proxy'leyip proxy'lemediğine bakar; proxy gibi davranmıyorsa "⚠ Relay DOĞRULANAMADI" uyarısı verir.

## Diğer sitelerden çekemiyorsa (dayanıklılık katmanları)
Tarama sırası şöyle derinleşir; çoğu sitenin birinde mutlaka tutar:
1. Ana sayfada gömülü doğrudan liste/akışlar
2. Sayfa içi `href` linkleri → kanal sayfaları paralel gezilir (300'e kadar, 8 paralel)
3. Kanal sayfasında player yoksa **iframe/embed 2. katman** açılır (liste → izle → player zinciri)
4. Sayfa kodundaki **api/ajax/wp-json uçları** bulunup denenir (JS ile yüklenen listeler için)
5. Sayfalama (`?page=2,3…`) listeleme sayfaları gezilir
6. Hepsi CORS'a takılırsa **proxy yarışı**: 5 genel proxy'ye paralel istek → en hızlı sağlıklı olan kazanır ve **hedef-host başına önbelleklenir** (sonraki istekler tek vuruşta); "Rate limit exceeded", "error code: 522" gibi hata sayfaları içerik doğrulamasıyla reddedilir; art arda hata yapan proxy tarama boyunca dinlenmeye çekilir; proxy modunda paralellik otomatik düşürülür (429 yememek için)
Yine de çözülemeyenler: Referer/token korumalı linkler, DRM'li akışlar, tamamen JS-render + gizli oturum isteyen siteler (bunlar tarayıcıdan imkânsız, Python + oturum gerekir).

> Not: Genel proxy'ler topluluk servisleridir ve anlık çökebilirler (522, rate-limit…). O yüzden birincil yol **direkt çekim** (CORS `*` gönderen siteler: bu panel, TVVOO vb. Stremio addonları), ikincil yol **kendi relay'in**, üçüncül yol genel proxy'lerdir.

## Çıktı biçimleri
- `yayinlar.m3u` → `#EXTINF:-1 tvg-name="..." group-title="GRUP",KANAL ADI` + link (VLC, IPTV Smarters, TiviMate vb. direkt açar)
- `yayinlar.txt` → gruplanmış düz metin listesi: `KANAL ADI | LINK`

## Notlar
- Çok site tararken grupların başına site adresi eklenir, listeler tek dosyada birleşir.
- Aynı link birden çok sitede varsa teke düşürülür.
- Gezedilecek sayfa limiti: `--max-pages 350` (gerekirse artır/azalt).
- ⚠️ Yalnızca erişiminde olduğun ve kullanmaya yetkili olduğun içerik için kullan; linkler servis sağlayıcısına aittir.

## 🔒 Sertifika-Modu (relay v3)

**Yukarı-taraf-yayın-sunucuları** (bozuk / süresi-geçmiş / self-signed sertifikalı):
relay artık bunları **otomatik bypass eder** — doğrulama-kapalı (v3-default). Bu yayınlar
relayden geçince player'a GEÇERLİ bir bağlantı olarak ulaşır → her playerde açılır:
`http://<IP>:8899/relay/?url=<şifreli-yayın>`

**Relay'in KENDİ HTTPS'i** ( players https-URL istiyorsa):
```
python relay.py --port 8899 --key ANAHTARIN --sertifika
```
- Sertifika otomatik üretilir: `relay_sertifika.pem` (self-signed, 825 gün, openssl gerekir)
- Tarayıcıda ilk açılışta uyarı çıkar: **Gelişmiş → devamlı-ilerle** (bir-kerelik)
- VLC / IPTV uygulamaları genelde sorunsuz kabul eder
- Adres: `https://<IP>:8899` — UI Görünüm-kartına bunu gir

⚠ Dürüst-not: **Cloudflare-Worker** relay'i yukarı-taraf-sertifika-bypass'ını yapamaz
(platform-kuralı) — bozuk-sertifikalı-sunucular için **python-relay** şart.

## 🌐 CORS-aşma (deploy-seçenekleri)

UI ⚡Dene-zinciri: direkt → kişisel-relay → **genel-relay'ler** (allorigins/codetabs — kurulum-yok, ücretsiz; bazen-yavaş/ölü-olabilir) → bot.

**GARANTİLİ-relay (önerilen)**:
- **Cloudflare-Workers**: relay_worker.js'i workers.dev'e-deploy-et → https://<ad>.workers.dev'i-Ayarlar→Relay'e-gir (https — player-ve-cihaz-çekimi-açar).
- **Termux/PC**: `python relay.py --port 8899 --key ANAHTARIN --sertifika` → https://<IP>:8899.

## 78 — Ömür-boyu-relay (SENDE-hesap-yok)
- **Genel-relay-zinciri ZATEN-KURULU** (repoda, bakımcı: sahibi-değil-ben): allorigins(/raw) → allorigins(/get-JSON) → codetabs → cors.lol — 9sn-timeout-her-biri, ⚡Dene-OTOMATİK-aşar. Servis-düşerse-repo-güncellemesiyle-yeni-servis-eklenir (sen-hiçbir-şey-yapmazsın).
- 🩺 **Relay-Testi**: kişisel-relay + genel-zincir-sağlığı-senin-cihazından-gösterir ("🌐 Genel-zincir: 3/4 canlı").
- ☁️ Tek-Tık-Cloudflare-deploy = İSTEĞE-BAĞLI-garanti-katmanı (hesap-açarsan-bir-gün).
