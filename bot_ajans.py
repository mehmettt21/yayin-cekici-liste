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
    def tr(k):
        g = (k.get("group") or "").lower()
        return (g.startswith("tr ") or g.startswith("tr |")
                or "turkey" in g or "türkiye" in g or "turkiye" in g
                or "| tr |" in g or g.endswith("| tr")
                or "tvvoo" in g or "elfhosted" in g
                or "beyazelma" in g or "bigbull" in g
                or "wiospor" in g or "ntv" in g
                or "apk" in g or "nuvio" in g or "cloudstream" in g
                or "stremio" in g or "dosya" in g)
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
    # TÜM kanallar (ülke filtresiz) — CDN'e tum.m3u olarak gider
    try:
        tum_kan = []
        for e in tum_ent:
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
