#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
actions_tur.py — GitHub Actions içinde tarama turu.

İki mod:
  python actions_tur.py <URL>   → HIZLI TUR: sadece bu kaynak taranır, mevcut
                                  listelere birleştirilir (~2-4 dk). Eklediğin
                                  sitenin kanalları hızlıca listelere düşer.
  python actions_tur.py         → TAM TUR: tüm kaynaklar yeniden taranır
                                  (saatlik cron tazelemesi).

Üretir (repo köküne):
  liste.m3u       → SADECE TÜRKİYE kanalları
  tum.m3u         → TÜM kanallar (her ülke)
  get.php         → TR liste (Xtream form, kullanıcı+şifre gömülü)
  player_api.php  → Xtream login yanıtı (25 bağlantı)
  yayinlar.json   → TR kanallar (Pages okur)
  tum.json        → tüm kanallar
  guncellik.json  → zaman damgası
"""
import json
import os
import re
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


def m3u_oku(yol):
    """Mevcut m3u_plus dosyasını entry listesine çevirir (birleştirme için)."""
    ent, bek = [], None
    try:
        with open(os.path.join(ROOT, yol), encoding="utf-8") as f:
            satirlar = f.read().splitlines()
    except Exception:
        return ent
    for s in satirlar:
        s = s.strip()
        if s.startswith("#EXTINF"):
            ad = s[s.rfind(",") + 1:] or "Kanal"
            m = re.search(r'group-title="([^"]*)"', s)
            g = m.group(1) if m else "Diger"
            m2 = re.search(r'tvg-id="([^"]*)"', s)
            tvg = m2.group(1) if m2 else ""
            bek = {"name": ad, "group": g, "tvg": tvg, "url": ""}
        elif s and not s.startswith("#") and bek:
            bek["url"] = s
            ent.append(bek)
            bek = None
    return ent


def kanal_listesi(ent):
    cik = []
    for e in ent:
        k = {"ad": e["name"], "grup": e["group"], "tvg": e["tvg"],
             "url": e["url"]}
        if e.get("embed"):
            k["embed"] = 1
        cik.append(k)
    return cik


def yaz(yol, icerik):
    with open(os.path.join(ROOT, yol), "wb") as f:
        f.write(icerik)


def ciktilari_yaz(tr_ent, tum_ent):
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
    yaz("liste.m3u", gy._m3u_plus(tr_ent))
    yaz("get.php", gy._m3u_plus(tr_ent))
    yaz("tum.m3u", gy._m3u_plus(tum_ent))
    yaz("player_api.php", login)
    yaz("yayinlar.json", json.dumps({
        "olusturma": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "toplam": len(tr_ent),
        "kanallar": kanal_listesi(tr_ent),
    }, ensure_ascii=False).encode("utf-8"))
    yaz("tum.json", json.dumps({
        "olusturma": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "toplam": len(tum_ent),
        "kanallar": kanal_listesi(tum_ent),
    }, ensure_ascii=False).encode("utf-8"))
    yaz("guncellik.json", json.dumps({
        "guncelleme": time.strftime("%Y-%m-%dT%H:%M:%S")}).encode("utf-8"))


def ntv_tur(url):
    """ntv.cx özel turu: SPA sitenin kendi API'si ile 1300+ kanal →
    ntv.m3u + ntv.json (ana TR/TÜM listeler değişmez)."""
    import ntv_fetcher
    kaynak_ekle(url)
    print("📡 NTVSTREAM özel turu:", url, flush=True)
    ent, rapor = ntv_fetcher.cek(log=print, ROOT=ROOT)
    ntv_fetcher.yaz_cikti(ROOT, ent)
    print("✔ ntv.m3u + ntv.json hazır —", len(ent), "kanal", flush=True)


def hdf_tur(url):
    """hdfilmcehennemi özel turu: TR dublajlı filmler → hd.json/hd.m3u +
    filmler.json'a TR-dublaj grubu olarak merge."""
    import hd_fetcher
    kaynak_ekle(url)
    print("🎬 HDFilmCehennemi özel turu:", url, flush=True)
    n = hd_fetcher.cek(ROOT, log=print)
    print("✔ HDFilmCehennemi tamam —", n, "film", flush=True)


def beyaz_tur(url):
    """beyazelma78 özel turu: canlı maç + kanal embed yayınları → mevcut
    listelere merge (grup: beyazelma78 | …)."""
    import beyaz_fetcher
    kaynak_ekle(url)
    print("⚽ Beyazelma özel turu:", url, flush=True)
    ent = beyaz_fetcher.cek(log=print)
    eski_tum = m3u_oku("tum.m3u")
    urlset = {e["url"] for e in eski_tum}
    eklenen = [e for e in ent if e["url"] not in urlset]
    tum_ent = eski_tum + eklenen
    tr_ent = ba.turkiye_filtresi(tum_ent)
    print("🇹🇷 Yeni eklenen: {} kanal → listelerde toplam: TR={}, TÜM={}"
          .format(len(eklenen), len(tr_ent), len(tum_ent)), flush=True)
    ciktilari_yaz(tr_ent, tum_ent)
    print("✔ Beyazelma tamam —", len(ent), "yayın", flush=True)


def hizli_tur(url):
    """Yeni eklenen kaynak SADECE bu kaynak taranır, mevcut listeye eklenir."""
    u = url.lower()
    if "ntv.cx" in u:
        ntv_tur(url)
        return
    if "hdfilmcehennemi" in u:
        hdf_tur(url)
        return
    if "beyazelma" in u:
        beyaz_tur(url)
        return
    kaynak_ekle(url)
    print("⚡ HIZLI TUR — kaynak:", url, flush=True)

    def log(m):
        print("   " + str(m), flush=True)

    tar = yc.Tarayici([url], cikti_klasor="/tmp/cikti", log_fn=log)
    ent, rapor = tar.tara()
    eski_tum = m3u_oku("tum.m3u")
    if not ent:
        print("ℹ Bu kaynak şimdilik 0 kanal verdi — kaynak kayıtlı, listeler"
              " dokunulmadı; saatlik turlar yeniden deneyecek.", flush=True)
        return
    urlset = {e["url"] for e in eski_tum}
    eklenen = [e for e in ent if e["url"] not in urlset]
    tum_ent = eski_tum + eklenen
    tr_ent = ba.turkiye_filtresi(tum_ent)
    print("🇹🇷 Yeni eklenen: {} kanal → listelerde toplam: TR={}, TÜM={}"
          .format(len(eklenen), len(tr_ent), len(tum_ent)), flush=True)
    ciktilari_yaz(tr_ent, tum_ent)
    print("✔ Çıktılar yazıldı —", datetime.now(), flush=True)


def tam_tur():
    def log(m):
        print("   " + str(m), flush=True)

    siteler = []
    with open(os.path.join(ROOT, "bot_siteler.txt"), encoding="utf-8") as f:
        siteler = [l.strip() for l in f
                   if l.strip() and not l.strip().startswith("#")]
    # ntv.cx özel: SPA — klasik tarayıcı değil ntv_fetcher ile çekilir
    ntv_siteler = [s for s in siteler if "ntv.cx" in s.lower()]
    siteler = [s for s in siteler if "ntv.cx" not in s.lower()]
    # hdfilmcehennemi özel: TR dublaj filmler — hd_fetcher ile çekilir
    hdf_siteler = [s for s in siteler if "hdfilmcehennemi" in s.lower()]
    siteler = [s for s in siteler if "hdfilmcehennemi" not in s.lower()]
    # beyazelma78 özel: canlı maç/kanal embed — beyaz_fetcher ile çekilir
    beyaz_siteler = [s for s in siteler if "beyazelma" in s.lower()]
    siteler = [s for s in siteler if "beyazelma" not in s.lower()]
    print("▶ TAM TUR:", siteler, "+ ntv özel:", ntv_siteler,
          "+ hdfilm özel:", hdf_siteler, "+ beyaz özel:", beyaz_siteler,
          flush=True)
    tar = yc.Tarayici(siteler, cikti_klasor="/tmp/cikti", log_fn=log)
    ent, rapor = tar.tara()
    if ntv_siteler:
        import ntv_fetcher
        nent, nrap = ntv_fetcher.cek(log=log, ROOT=ROOT)
        ent = ent + nent
        rapor = rapor + nrap
        ntv_fetcher.yaz_cikti(ROOT, nent)
    if hdf_siteler:
        try:
            import hd_fetcher
            hd_fetcher.cek(ROOT, log=log)
        except Exception as e:
            print("⚠ HDFilmCehennemi turu atlandı:", e, flush=True)
    if beyaz_siteler:
        try:
            import beyaz_fetcher
            bent = beyaz_fetcher.cek(log=log)
            urlset = {e["url"] for e in ent}
            ent = ent + [b for b in bent if b["url"] not in urlset]
        except Exception as e:
            print("⚠ Beyazelma turu atlandı:", e, flush=True)
    try:
        import vod_fetcher
        vod_fetcher.cek(ROOT, log=log)
    except Exception as e:
        print("⚠ VOD turu atlandı:", e, flush=True)
    if not ent:
        print("✗✗ TARAMA 0 KANAL DÖNDÜRDÜ — çıktılar ESKİ SÜRÜMDE BIRAKILDI.",
              flush=True)
        sys.exit(2)
    tum_ent = ent
    tr_ent = ba.turkiye_filtresi(ent)
    print("🇹🇷 Türkiye filtresi: {} → {} kanal".format(
        len(tum_ent), len(tr_ent)), flush=True)
    ciktilari_yaz(tr_ent, tum_ent)
    print("✔ Çıktılar yazıldı —", datetime.now(), flush=True)


def main():
    url = sys.argv[1] if len(sys.argv) > 1 else ""
    if url:
        hizli_tur(url)
    else:
        tam_tur()


if __name__ == "__main__":
    main()
