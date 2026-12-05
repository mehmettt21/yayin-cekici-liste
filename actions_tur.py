#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
actions_tur.py — GitHub Actions içinde bir tarama turu çalıştırır.

Kullanım:
  python actions_tur.py              → bot_siteler.txt'teki kaynakları tara
  python actions_tur.py <URL>        → URL'i kaynak listesine EKLE, sonra tara

Üretir (repo köküne — raw CDN + Pages aynı adreslerden servis eder):
  liste.m3u       → SADECE TÜRKİYE kanalları (m3u_plus)
  tum.m3u         → TÜM kanallar (her ülke, m3u_plus)
  get.php         → TR liste (Xtream form, kullanıcı+şifre gömülü)
  player_api.php  → Xtream login yanıtı (25 bağlantı)
  yayinlar.json   → TR kanallar (Pages okur)
  tum.json        → tüm kanallar (Pages okur)
  guncellik.json  → zaman damgası
"""
import json
import os
import sys
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)


def _yukle(ad, dosya):
    import importlib.util
    spec = importlib.util.spec_from_file_location(ad, os.path.join(ROOT, dosya))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


yc = _yukle("yc", "yayin_cekici.py")
gy = _yukle("gy", "github_yayinci.py")
ba = _yukle("ba", "bot_ajans.py")


def kaynak_ekle(url):
    if not url:
        return False
    url = url.strip()
    if not url.lower().startswith(("http://", "https://", "stremio://")):
        return False
    liste_dosya = os.path.join(ROOT, "bot_siteler.txt")
    mevcut = []
    try:
        with open(liste_dosya, encoding="utf-8") as f:
            mevcut = [l.strip() for l in f
                      if l.strip() and not l.strip().startswith("#")]
    except Exception:
        pass
    if url in mevcut:
        print("ℹ Kaynak zaten listede:", url)
        return False
    mevcut.append(url)
    with open(liste_dosya, "w", encoding="utf-8") as f:
        f.write("# bot kaynak listesi (bot_ajans.py bu dosyayı okur)\n")
        f.write("\n".join(mevcut) + "\n")
    print("➕ Kaynak eklendi:", url)
    return True


def kanal_listesi(ent):
    return [{"ad": e["name"], "grup": e["group"], "tvg": e["tvg"],
             "url": e["url"]} for e in ent]


def yaz(yol, icerik):
    with open(os.path.join(ROOT, yol), "wb") as f:
        f.write(icerik)


def main():
    url = sys.argv[1] if len(sys.argv) > 1 else ""
    kaynak_ekle(url)

    def log(m):
        print("   " + str(m), flush=True)

    siteler = []
    with open(os.path.join(ROOT, "bot_siteler.txt"), encoding="utf-8") as f:
        siteler = [l.strip() for l in f
                   if l.strip() and not l.strip().startswith("#")]
    print("▶ Tarama:", siteler, flush=True)
    tar = yc.Tarayici(siteler, cikti_klasor="/tmp/cikti", log_fn=log)
    ent, rapor = tar.tara()
    if not ent:
        # GÜVENLİK: boş tarama mevcut iyi listeleri EZMESİN —
        # dosyaları eski halinde bırak ve hatayla bitir (workflow failure).
        print("✗✗ TARAMA 0 KANAL DÖNDÜRDÜ — çıktılar ESKİ SÜRÜMDE BIRAKILDI."
              " (Kaynaklar çalıştırıcıdan erişilemedi olabilir)", flush=True)
        sys.exit(2)
    tum_kan = kanal_listesi(ent)
    ent_tr = ba.turkiye_filtresi(ent)
    tr_kan = kanal_listesi(ent_tr)
    print("🇹🇷 Türkiye filtresi: {} → {} kanal".format(
        len(tum_kan), len(tr_kan)), flush=True)

    login = json.dumps({
        "user_info": {"username": "yayin", "password": "cekici6703",
                      "message": "", "auth": 1, "status": "Active",
                      "exp_date": None, "is_trial": "0",
                      "active_conns": "0", "created_at": "0",
                      "max_connections": "25",
                      "allowed_output_formats": ["m3u8", "ts"]},
        "server_info": {"url": "raw.githubusercontent.com", "port": "443",
                        "https_port": "443", "server_protocol": "https",
                        "rtmp_port": "0", "timezone": "Europe/Istanbul",
                        "timestamp_now": int(time.time()), "time_offset": "0"},
    }, ensure_ascii=False).encode("utf-8")

    yaz("liste.m3u", gy._m3u_plus(tr_kan))
    yaz("get.php", gy._m3u_plus(tr_kan))
    yaz("tum.m3u", gy._m3u_plus(tum_kan))
    yaz("player_api.php", login)
    yaz("yayinlar.json", json.dumps({
        "olusturma": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "toplam": len(tr_kan), "kanallar": tr_kan,
    }, ensure_ascii=False).encode("utf-8"))
    yaz("tum.json", json.dumps({
        "olusturma": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "toplam": len(tum_kan), "kanallar": tum_kan,
    }, ensure_ascii=False).encode("utf-8"))
    yaz("guncellik.json", json.dumps({
        "guncelleme": time.strftime("%Y-%m-%dT%H:%M:%S")}).encode("utf-8"))
    print("✔ Tüm çıktılar repo köküne yazıldı —", datetime.now(), flush=True)


if __name__ == "__main__":
    main()
