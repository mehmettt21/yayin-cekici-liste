import re
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
bot_ajans.py — Otomatik yayın yenileme ajanı.

Ne yapar?
  bot_siteler.txt içindeki siteleri düzenli aralıklarla tarar, taze stream
  linklerini cikti/yayinlar.m3u + .txt + .json olarak yeniler, geçmişi tutar.
  Token bazlı linklerin (GEIL.TO vb.) eskimesine karşı linkler hep taze kalır.

Ayarlar (ortam değişkeni veya düzenleme):
  BOT_ARALIK   taramalar arası süre (saniye, varsayılan 7200 = 2 saat)
  BOT_LIMIT    kanal limiti (varsayılan 1000)

Siteler: bot_siteler.txt — her satıra bir adres, # ile yorum.
"""

import importlib.util
import json
import os
import sys
import time
from datetime import datetime

KLASOR = os.path.dirname(os.path.abspath(__file__))
AYAR = os.path.join(KLASOR, "bot_siteler.txt")
CIKTI = os.path.join(KLASOR, "cikti")
GECMIS = os.path.join(CIKTI, "bot_gecmis.json")
GUNLUK = os.path.join(CIKTI, "bot_gunluk.txt")
TETIK = os.path.join(CIKTI, "bot_tetikle")

ARALIK_SN = int(os.environ.get("BOT_ARALIK", 2 * 3600))
LIMIT = int(os.environ.get("BOT_LIMIT", 1000))

spec = importlib.util.spec_from_file_location(
    "yc", os.path.join(KLASOR, "yayin_cekici.py"))
yc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(yc)


def siteler():
    try:
        with open(AYAR, encoding="utf-8") as f:
            return [l.strip() for l in f
                    if l.strip() and not l.strip().startswith("#")]
    except Exception:
        return ["https://geil.to"]


def turkiye_filtresi(ent):
    """Sadece TÜRKİYE yayınlarını alır (grup başına site öneki eklenebilir):
    - 'turkey/türkiye/turkiye' içerir (GEIL.TO Live TV | Turkey)
    - '| TR |' içerir, '| TR' ile biter veya 'tr ' ile başlar (panel/freedomx)
    - 'tvvoo' / 'elfhosted' içerir (cfg-tr Türkçe paketi)
    - 'beyazelma' içerir (beyazelma78 canlı maç/kanal — TR içerik)
    """
    # v119u: yabancı-ülke-tagleri — WORD-BOUNDARY regex ("ulusal"→usa-hatası-yok)
    _YAB_RX = re.compile(
        r"\b(arabia|france|russia|united kingdom|germany|spain|poland|"
        r"portugal|netherlands|romania|albania|bulgaria|italy|greece|"
        r"ukraine|serbia|croatia|hungary|austria|switzerland|belgium|"
        r"sweden|norway|denmark|finland|czech|slovakia|israel|iran|iraq|"
        r"egypt|morocco|tunisia|algeria|kurdistan|india|pakistan|usa|"
        r"united states|canada|australia|japan|china|vietnam|thailand|"
        r"korea|brazil|mexico|nigeria|kenya|africa)\b", re.I)
    # TR-liste-hatı-(Yosemite)-kategori-seti — bunlar-zaten-Türkiye-listesi
    _TR_ETIKET = {"tüm kanallar (a-z sıralı)", "top 50", "yerel", "haber",
                  "müzik", "spor", "kültür & dini", "çocuk",
                  "sinema & dizi", "belgesel"}

    def tr(k):
        g = (k.get("group") or "").strip()
        gl = g.lower()
        if _YAB_RX.search(gl) and not (
                "turkey" in gl or "türkiye" in gl or "turkiye" in gl):
            return False
        if gl in _TR_ETIKET:
            return True
        # v119v: 🇹🇷-emoji-gruplar (falsisdev/mooncrown TR-listeleri) + TR-Dublaj/Yerli-film
        if ("\U0001f1f9\U0001f1f7" in g or "\U0001f1f9\U0001f1f7" in gl
                or "tr dbl" in gl or "yerli film" in gl or "yerli" in gl
                or "türk" in gl or "turk" in gl or "turkish" in gl):
            return True
        # v120e: REBUILD-KÖPRÜSÜ — ciktilari_yaz PROFESYONEL-kategori-gruplariyla
        # yazar; arsiv/temizle/hizli-turlari tum.m3u'yu okuyup yeniden-filtrelerken
        # bu gruplar TAKILIYORDU (5181→134-sökülme). Bu-gruplar zaten-TR-filtreli-
        # yazildigi icin yeniden-gecmek GUVENLI:
        if (gl.startswith(("\U0001f4e1", "\U0001f3ac", "\U0001f4fa",
                           "\U0001f4f0", "\U0001f39e", "\U0001f3a5",
                           "\u26bd", "\U0001f3b5", "\U0001f9e2", "\U0001f4da"))
                or "tr dublaj" in gl or "vavoo" in gl or "geil" in gl
                or "filmler" in gl or "diziler" in gl):
            return True
        return (gl.startswith("tr ") or gl.startswith("tr |")
                or "turkey" in gl or "türkiye" in gl or "turkiye" in gl
                or "| tr |" in gl or gl.endswith("| tr")
                or "tvvoo" in gl or "elfhosted" in gl
                or "beyazelma" in gl or "bigbull" in gl
                or "wiospor" in gl or "ntv" in gl
                or "apk" in gl or "nuvio" in gl or "cloudstream" in gl
                or "stremio" in gl or "dosya" in gl)
    return [e for e in ent if tr(e)]


def bir_tur():
    gunluk_satirlari = []

    def log_fn(m):
        gunluk_satirlari.append(str(m))
        print("   " + str(m), flush=True)

    tar = yc.Tarayici(siteler(), cikti_klasor=CIKTI, log_fn=log_fn)
    ent, rapor = tar.tara()
    tum_ent = ent
    tum = len(ent)
    ent = turkiye_filtresi(ent)
    print("🇹🇷 Türkiye filtresi: {} → {} kanal (yabancı ülkeler elendi)".format(
        tum, len(ent)), flush=True)
    tar.entries = ent
    if ent:
        tar.dosyalari_yaz()
    # v119u: SADECE-TÜRKİYE — tum-çıkışı-da TR-filtreli
    try:
        tum_kan = []
        for e in turkiye_filtresi(tum_ent):
            k = {"ad": e["name"], "grup": e["group"], "tvg": e["tvg"],
                 "url": e["url"]}
            if e.get("embed"):
                k["embed"] = 1
            tum_kan.append(k)
        with open(os.path.join(CIKTI, "tum.json"), "w", encoding="utf-8") as f:
            json.dump({"olusturma": datetime.now().isoformat(timespec="seconds"),
                       "toplam": len(tum_kan), "kanallar": tum_kan},
                      f, ensure_ascii=False)
    except Exception as e:
        print("tum.json yazılamadı:", e, flush=True)
    bilgi = {
        "zaman": datetime.now().isoformat(timespec="seconds"),
        "kanal": len(ent),
        "rapor": rapor,
    }
    os.makedirs(CIKTI, exist_ok=True)
    gecmis = []
    try:
        with open(GECMIS, encoding="utf-8") as f:
            gecmis = json.load(f)
    except Exception:
        pass
    gecmis.insert(0, bilgi)
    gecmis = gecmis[:30]
    with open(GECMIS, "w", encoding="utf-8") as f:
        json.dump(gecmis, f, ensure_ascii=False, indent=2)
    with open(GUNLUK, "a", encoding="utf-8") as f:
        f.write("--- {} — {} kanal ---\n{}\n\n".format(
            bilgi["zaman"], len(ent), "\n".join(gunluk_satirlari)))
    # GitHub CDN'e push (SABİT liste adresi) — token yoksa sessizce atlanır
    try:
        import github_yayinci
        url = github_yayinci.yayinla()
        print("📌 SABİT ADRES tazelendi:", url, flush=True)
    except Exception as e:
        print("☁ GitHub CDN atlandı:", e, flush=True)
    return bilgi


def bekle_ve_dinle(sn):
    """Normal aralık kadar bekler; cikti/bot_tetikle dosyası konursa hemen keser.
    (Arayüz '⚡ Şimdi Tazele' dediğinde bu dosya konur.)"""
    gecen = 0
    while gecen < sn:
        if os.path.exists(TETIK):
            try:
                os.remove(TETIK)
            except Exception:
                pass
            print("⚡ Tetik algılandı — hemen tarama!", flush=True)
            return
        adim = min(10, sn - gecen)
        time.sleep(adim)
        gecen += adim


def main():
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    print("🤖 Yayın Botu başladı | siteler: {} | aralık: {} dk | limit: {}".format(
        siteler(), ARALIK_SN // 60, LIMIT), flush=True)
    tur = 0
    while True:
        tur += 1
        print("▶ TUR {}: {} — siteler: {}".format(
            tur, datetime.now().strftime("%d.%m %H:%M"), siteler()), flush=True)
        try:
            b = bir_tur()
            print("✔ Tur {} bitti: {} kanal — dosyalar tazelendi".format(
                tur, b["kanal"]), flush=True)
        except Exception as e:
            print("✗ Tur {} hatası: {}".format(tur, e), flush=True)
        bekle_ve_dinle(ARALIK_SN)


if __name__ == "__main__":
    main()
