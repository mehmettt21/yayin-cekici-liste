#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
actions_tur.py — GitHub Actions içinde tarama turu (SAĞLAMLAŞTIRILMIŞ).

İki mod:
  python actions_tur.py <URL>   → HIZLI TUR: sadece bu kaynak taranır, mevcut
                                  listelere birleştirilir (~2-4 dk). Eklediğin
                                  sitenin kanalları hızlıca listelere düşer.
  python actions_tur.py         → TAM TUR: tüm kaynaklar yeniden taranır
                                  (saatlik cron tazelemesi).

Sağlamlaştırma (asılı tarama probleminin tekrar etmemesi için):
  1. Her ağır kaynak AYRI SÜREÇTE çalışır; süre bütçesi aşılırsa terminate+kill
     ile ZORLA durdurulur — tek bir asılı istek tüm turu bloklayamaz.
  2. Tüm tur için toplam bütçe TUR_BUTCE_SN (varsayılan 1500 sn = 25 dk).
     Bütçe bitince kalan kaynaklar atlanır, doğrudan çıktı yazımına gidilir.
     Job'un timeout-minutes sınırına (45 dk) asla dayanılmaz.
  3. Bu turda çekilemeyen kaynakların eski kanalları önceki tum.m3u'dan
     TAŞINIR — bütçe hatası listelerin boşalmasına yol açmaz.
  4. TR kanal sayısı 0'a düşerse çıktılar ESKİ SÜRÜMDE bırakılır (exit 2);
     "Yayinla" adımı if: always() olduğu için yine de koşar ama boş liste
     push edilmez.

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
import multiprocessing as mp
import os
import re
import sys
import time
from datetime import datetime
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

try:
    mp.set_start_method("fork")
except RuntimeError:
    pass  # zaten ayarlı

# ── Süre bütçeleri (sn) ────────────────────────────────────────────────
TAM_BUTCE = int(os.environ.get("TUR_BUTCE_SN", "1500"))   # tüm tur: 25 dk
TUR_BAS = time.time()
KAYNAK_BUTCESI = {
    "klasik": 600,   # Tarayici (geil/tvvoo/92.5/dizilla/freedomx)
    "ntv": 600,      # ntv.cx (önbellekli; iyi günde ~40 sn)
    "hdf": 300,      # hdfilmcehennemi (embed modu)
    "beyaz": 240,    # beyazelma78
    "vod": 480,      # film/dizi + TMDB zenginleştirme (idempotent)
    "hizli": 600,    # hızlı turda tek kaynak
}
# Hızlı-turda bütçe: kalan tura değil kendi turuna göre hesaplanmalı
HIZLI_TAM_BUTCE = int(os.environ.get("HIZLI_BUTCE_SN", "900"))


def _kalan(toplam):
    return toplam - (time.time() - TUR_BAS)


def butce_ayir(ad, tam_butce=None):
    """Kaynağa ayrılacak bütçe: kaynak limiti ile kalan sürenin min. 90 sn
    payı bırakarak kesimi."""
    tam_butce = TAM_BUTCE if tam_butce is None else tam_butce
    return max(0, min(KAYNAK_BUTCESI.get(ad, 300), _kalan(tam_butce) - 90))


def guvenli_cek(ad, hedef, butce_sn, *args):
    """hedef(*args) ayrı süreçte çalışır; butce_sn içinde bitmezse zorla ölür.
    Dönüş: (basarili, sure_sn, sonuc_veya_hata)."""
    if butce_sn < 30:
        return False, 0.0, "bütçe kalmadı (%.0f sn)" % butce_sn
    q = mp.Queue()

    def _cocuk():
        try:
            q.put(("ok", hedef(*args)))
        except BaseException as e:  # süreç içinde her hata yakalanır
            q.put(("hata", "%s: %s" % (type(e).__name__, e)))

    p = mp.Process(target=_cocuk, daemon=True)
    t0 = time.time()
    p.start()
    p.join(butce_sn)
    if p.is_alive():
        for f in (p.terminate, p.kill):
            try:
                f()
            except Exception:
                pass
            p.join(5)
            if not p.is_alive():
                break
        return False, time.time() - t0, (
            "SÜRE BÜTÇESİ AŞILDI (%d sn) — zorla durduruldu" % int(butce_sn))
    try:
        durum, r = q.get(timeout=10)
    except Exception:
        return False, time.time() - t0, "süreç çıktı vermeden sonlandı"
    return (durum == "ok"), time.time() - t0, r


def _host(u):
    try:
        return (urlparse(u).netloc or "").lower()
    except Exception:
        return ""


def _embed_tahmin(url):
    ul = (url or "").lower()
    return 1 if ("/embed" in ul or "embed?" in ul or "embed=" in ul) else 0


# Bu turda çekilemeyen kaynakların eski entryleri tum.m3u'dan bunlarla taşınır
TASINABILIR = [
    ("ntv.cx",      lambda u, g: "ntv.cx" in _host(u) or g.startswith("ntv.cx")),
    ("beyazelma78", lambda u, g: "beyazelma" in _host(u) or "beyazelma" in g),
    ("freedomx",    lambda u, g: "freedomx" in _host(u) or "freedomx" in g),
    ("geil.to",     lambda u, g: "geil" in _host(u)),
    ("tvvoo",       lambda u, g: "tvvoo" in _host(u) or "elfhosted" in _host(u)),
    ("92.5.19.59",  lambda u, g: _host(u) == "92.5.19.59"),
    ("dizilla",     lambda u, g: "dizilla" in _host(u) or "dizilla" in g),
]
# klasik siteler URL'inden taşıma-adı eşleme
KLASIK_TASIMA = {"geil": "geil.to", "tvvoo": "tvvoo", "elfhosted": "tvvoo",
                 "92.5.19.59": "92.5.19.59", "dizilla": "dizilla",
                 "freedomx": "freedomx"}


def eski_tasimalar(basarisiz):
    """Önceki tum.m3u'dan, bu turda çekilemeyen kaynaklara ait entryleri döndürür."""
    kosullar = [(ad, k) for ad, k in TASINABILIR if ad in basarisiz]
    if not kosullar:
        return []
    eski = m3u_oku("tum.m3u")
    cik = []
    for e in eski:
        u = (e.get("url") or "").lower()
        g = (e.get("group") or "").lower()
        for _ad, k in kosullar:
            if k(u, g):
                e2 = dict(e)
                if not e2.get("embed") and _embed_tahmin(e2.get("url")):
                    e2["embed"] = 1
                cik.append(e2)
                break
    return cik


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

    def _is():
        ent, rap = ntv_fetcher.cek(log=print, ROOT=ROOT)
        ntv_fetcher.yaz_cikti(ROOT, ent)
        return ent

    ok, sure, ent = guvenli_cek("ntv", _is, butce_ayir("ntv", HIZLI_TAM_BUTCE))
    if ok and isinstance(ent, list) and ent:
        print("✔ ntv.m3u + ntv.json hazır —", len(ent), "kanal / %.0f sn"
              % sure, flush=True)
    else:
        print("⚠ ntv turu başarısız (%s) — eski ntv.m3u/nvt.json dokunulmadı"
              % ent, flush=True)


def hdf_tur(url):
    """hdfilmcehennemi özel turu: TR dublajlı filmler → hd.json/hd.m3u +
    filmler.json'a TR-dublaj grubu olarak merge."""
    import hd_fetcher
    kaynak_ekle(url)
    print("🎬 HDFilmCehennemi özel turu:", url, flush=True)
    ok, sure, n = guvenli_cek("hdf", lambda: hd_fetcher.cek(ROOT, log=print),
                              butce_ayir("hdf", HIZLI_TAM_BUTCE))
    if ok and isinstance(n, int) and n >= 0:
        print("✔ HDFilmCehennemi tamam —", n, "film / %.0f sn" % sure,
              flush=True)
    else:
        print("⚠ hdf turu başarısız (%s) — eski hd.json dokunulmadı" % n,
              flush=True)


def beyaz_tur(url):
    """beyazelma78 özel turu: canlı maç + kanal embed yayınları → mevcut
    listelere merge (grup: beyazelma78 | …)."""
    import beyaz_fetcher
    kaynak_ekle(url)
    print("⚽ Beyazelma özel turu:", url, flush=True)
    ok, sure, ent = guvenli_cek("beyaz", lambda: beyaz_fetcher.cek(log=print),
                                butce_ayir("beyaz", HIZLI_TAM_BUTCE))
    if not (ok and isinstance(ent, list) and ent):
        print("⚠ beyaz turu başarısız (%s) — listeler dokunulmadı" % ent,
              flush=True)
        return
    eski_tum = m3u_oku("tum.m3u")
    urlset = {e["url"] for e in eski_tum}
    eklenen = [e for e in ent if e["url"] not in urlset]
    tum_ent = eski_tum + eklenen
    tr_ent = ba.turkiye_filtresi(tum_ent)
    print("🇹🇷 Yeni eklenen: {} kanal → listelerde toplam: TR={}, TÜM={}"
          .format(len(eklenen), len(tr_ent), len(tum_ent)), flush=True)
    ciktilari_yaz(tr_ent, tum_ent)
    print("✔ Beyazelma tamam —", len(ent), "yayın / %.0f sn" % sure,
          flush=True)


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

    def _is():
        tar = yc.Tarayici([url], cikti_klasor="/tmp/cikti", log_fn=print)
        ent, rapor = tar.tara()
        return ent

    ok, sure, ent = guvenli_cek("hizli", _is, butce_ayir("hizli", HIZLI_TAM_BUTCE))
    if not ok:
        print("⚠ Hızlı tur süresi aşıldı/hata (%s) — kaynak kayıtlı, listeler"
              " dokunulmadı; saatlik turlar yeniden deneyecek." % ent, flush=True)
        return
    if not ent:
        print("ℹ Bu kaynak şimdilik 0 kanal verdi — kaynak kayıtlı, listeler"
              " dokunulmadı; saatlik turlar yeniden deneyecek.", flush=True)
        return
    print("   📥 Kaynak %s kanal verdi (%.0f sn)" % (len(ent), sure), flush=True)
    eski_tum = m3u_oku("tum.m3u")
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
    print("⏱ Bütçeler: toplam %s sn | kaynak: %s" % (TAM_BUTCE, KAYNAK_BUTCESI),
          flush=True)

    ent, basarisiz = [], set()

    # ── 1) klasik siteler (ayrı süreç, bütçeli) ─────────────────────────
    def _klasik_is():
        tar = yc.Tarayici(siteler, cikti_klasor="/tmp/cikti", log_fn=print)
        e, rapor = tar.tara()
        return e

    b = butce_ayir("klasik")
    if b < 30:
        print("⏱ Klasik taramaya bütçe kalmadı — eski veriler taşınacak",
              flush=True)
        basarisiz |= {ad for s in siteler
                      for ana, ad in KLASIK_TASIMA.items() if ana in s.lower()}
    else:
        ok, sure, r = guvenli_cek("klasik", _klasik_is, b)
        if ok and isinstance(r, list) and r:
            ent = r
            print("✅ Klasik tarama: %s kanal (%.0f sn)" % (len(r), sure),
                  flush=True)
        else:
            basarisiz |= {ad for s in siteler
                          for ana, ad in KLASIK_TASIMA.items()
                          if ana in s.lower()}
            print("⚠ Klasik tarama başarısız (%s) — eski veriler taşınacak"
                  % r, flush=True)

    # ── 2) ntv.cx (ayrı süreç, bütçeli) ─────────────────────────────────
    if ntv_siteler:
        def _ntv_is():
            import ntv_fetcher
            e, rap = ntv_fetcher.cek(log=print, ROOT=ROOT)
            ntv_fetcher.yaz_cikti(ROOT, e)
            return e

        b = butce_ayir("ntv")
        ok, sure, r = guvenli_cek("ntv", _ntv_is, b)
        if ok and isinstance(r, list) and r:
            ent = ent + r
            print("✅ ntv.cx: %s kanal (%.0f sn) — ntv.m3u/ntv.json yenilendi"
                  % (len(r), sure), flush=True)
        else:
            basarisiz.add("ntv.cx")
            print("⚠ ntv.cx başarısız (%s) — eski kanallar taşınacak" % r,
                  flush=True)

    # ── 3) hdfilmcehennemi (ayrı süreç, bütçeli) ────────────────────────
    if hdf_siteler:
        def _hdf_is():
            import hd_fetcher
            return hd_fetcher.cek(ROOT, log=print)

        ok, sure, r = guvenli_cek("hdf", _hdf_is, butce_ayir("hdf"))
        if ok and isinstance(r, int) and r >= 0:
            print("✅ HDFilmCehennemi: %s film (%.0f sn)" % (r, sure),
                  flush=True)
        else:
            print("⚠ HDFilmCehennemi turu atlandı (%s) — eski hd.json kalır"
                  % r, flush=True)

    # ── 4) beyazelma78 (ayrı süreç, bütçeli) ────────────────────────────
    if beyaz_siteler:
        def _beyaz_is():
            import beyaz_fetcher
            return beyaz_fetcher.cek(log=print)

        ok, sure, bent = guvenli_cek("beyaz", _beyaz_is, butce_ayir("beyaz"))
        if ok and isinstance(bent, list) and bent:
            urlset = {e["url"] for e in ent}
            yeni = [b for b in bent if b["url"] not in urlset]
            ent = ent + yeni
            print("✅ Beyazelma: %s yayın (%.0f sn), %s yeni"
                  % (len(bent), sure, len(yeni)), flush=True)
        else:
            basarisiz.add("beyazelma78")
            print("⚠ Beyazelma turu atlandı (%s) — eski kanallar taşınacak"
                  % bent, flush=True)

    # ── 5) VOD (film/dizi + TMDB; ayrı süreç, bütçeli) ──────────────────
    def _vod_is():
        import vod_fetcher
        return vod_fetcher.cek(ROOT, log=print)

    ok, sure, r = guvenli_cek("vod", _vod_is, butce_ayir("vod"))
    if ok:
        print("✅ VOD turu tamam (%.0f sn)" % sure, flush=True)
    else:
        print("⚠ VOD turu atlandı (%s) — eski VOD verileri kalır" % r,
              flush=True)

    # ── 6) çekilemeyen kaynakların eski kanallarını taşı ────────────────
    if basarisiz:
        tasinan = eski_tasimalar(basarisiz)
        urlset = {e["url"] for e in ent}
        ekle = [t for t in tasinan if t["url"] not in urlset]
        if ekle:
            ent = ent + ekle
            print("♻ Çekilemeyen kaynaklardan %s eski kanal taşındı: %s"
                  % (len(ekle), ", ".join(sorted(basarisiz))), flush=True)

    if not ent:
        print("✗✗ TARAMA 0 KANAL DÖNDÜRDÜ — çıktılar ESKİ SÜRÜMDE BIRAKILDI.",
              flush=True)
        sys.exit(2)
    tum_ent = ent
    tr_ent = ba.turkiye_filtresi(ent)
    if not tr_ent:
        print("✗✗ TR kanal 0 — liste boşalmasın diye çıktılar dokunulmadı.",
              flush=True)
        sys.exit(2)
    print("🇹🇷 Türkiye filtresi: {} → {} kanal (tur süresi %.0f sn)".format(
        len(tum_ent), len(tr_ent), time.time() - TUR_BAS), flush=True)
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
