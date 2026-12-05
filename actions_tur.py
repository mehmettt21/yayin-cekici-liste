#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
actions_tur.py — GitHub Actions içinde tarama turu (PARALEL + BÜTÇELİ).

İki mod:
  python actions_tur.py <URL>   → HIZLI TUR: sadece bu kaynak taranır, mevcut
                                  listelere birleştirilir (~2-4 dk). Eklediğin
                                  sitenin kanalları hızlıca listelere düşer.
  python actions_tur.py         → TAM TUR: tüm kaynaklar PARALEL taranır
                                  (saatlik cron tazelemesi).

Sağlamlaştırma (asılı tarama probleminin tekrar etmemesi için):
  1. TAM TUR'da tüm kaynaklar AYRI SÜREÇLERDE ve EŞZAMANLI çalışır —
     toplam duvar süresi toplamın değil, EN YAVAŞ kaynağın süresidir (~5-9 dk).
  2. Her kaynağın ayrı süre bütçesi vardır; aşılırsa terminate+kill ile
     ZORLA durdurulur — tek bir asılı istek tüm turu asla bloklayamaz.
  3. Tüm tur için toplam bütçe TAM_BUTCE (varsayılan 900 sn = 15 dk).
     Job'un timeout-minutes sınırına asla dayanılmaz.
  4. Bu turda çekilemeyen kaynakların eski kanalları önceki tum.m3u'dan
     TAŞINIR — bütçe hatası listelerin boşalmasına yol açmaz.
  5. TR kanal sayısı 0'a düşerse çıktılar ESKİ SÜRÜMDE bırakılır (exit 2);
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
import threading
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
TAM_BUTCE = int(os.environ.get("TUR_BUTCE_SN", "900"))   # tüm tur: 15 dk cap
TUR_BAS = time.time()
KAYNAK_BUTCESI = {
    "klasik": 540,   # Tarayici (geil/tvvoo/92.5/dizilla/freedomx)
    "ntv": 540,      # ntv.cx (önbellekli; iyi günde ~40 sn)
    "hdf": 240,      # hdfilmcehennemi (embed modu)
    "beyaz": 240,    # beyazelma78
    "vod": 420,      # film/dizi + TMDB zenginleştirme (idempotent)
    "hizli": 600,    # hızlı turda tek kaynak
}
HIZLI_TAM_BUTCE = int(os.environ.get("HIZLI_BUTCE_SN", "900"))


def _kalan(toplam):
    return toplam - (time.time() - TUR_BAS)


def butce_ayir(ad, tam_butce=None):
    """Kaynağa ayrılacak bütçe: kaynak limiti ile kalan sürenin min. 60 sn
    payı bırakarak kesimi."""
    tam_butce = TAM_BUTCE if tam_butce is None else tam_butce
    return max(0, min(KAYNAK_BUTCESI.get(ad, 300), _kalan(tam_butce) - 60))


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


def _log_pref(pref):
    def log(m):
        print("[%s] %s" % (pref, m), flush=True)
    return log


def ntv_tur(url):
    """ntv.cx özel turu: SPA sitenin kendi API'si ile 1300+ kanal →
    ntv.m3u + ntv.json (ana TR/TÜM listeler değişmez)."""
    import ntv_fetcher
    kaynak_ekle(url)
    print("📡 NTVSTREAM özel turu:", url, flush=True)

    def _is():
        ent, rap = ntv_fetcher.cek(log=_log_pref("ntv"), ROOT=ROOT)
        ntv_fetcher.yaz_cikti(ROOT, ent)
        return ent

    ok, sure, ent = guvenli_cek("ntv", _is, butce_ayir("ntv", HIZLI_TAM_BUTCE))
    if ok and isinstance(ent, list) and ent:
        print("✔ ntv.m3u + ntv.json hazır —", len(ent), "kanal / %.0f sn"
              % sure, flush=True)
    else:
        print("⚠ ntv turu başarısız (%s) — eski ntv.m3u dokunulmadı" % ent,
              flush=True)


def hdf_tur(url):
    """hdfilmcehennemi özel turu: TR dublajlı filmler → hd.json/hd.m3u +
    filmler.json'a TR-dublaj grubu olarak merge."""
    import hd_fetcher
    kaynak_ekle(url)
    print("🎬 HDFilmCehennemi özel turu:", url, flush=True)
    ok, sure, n = guvenli_cek("hdf", lambda: hd_fetcher.cek(ROOT, log=_log_pref("hdf")),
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
    ok, sure, ent = guvenli_cek("beyaz", lambda: beyaz_fetcher.cek(log=_log_pref("beyaz")),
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
        tar = yc.Tarayici([url], cikti_klasor="/tmp/cikti", log_fn=_log_pref("hizli"))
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
    siteler = []
    with open(os.path.join(ROOT, "bot_siteler.txt"), encoding="utf-8") as f:
        siteler = [l.strip() for l in f
                   if l.strip() and not l.strip().startswith("#")]
    # özel kaynaklar: SPA/WAF/embed — her biri kendi fetcher'ı ile çekilir
    ntv_siteler = [s for s in siteler if "ntv.cx" in s.lower()]
    siteler = [s for s in siteler if "ntv.cx" not in s.lower()]
    hdf_siteler = [s for s in siteler if "hdfilmcehennemi" in s.lower()]
    siteler = [s for s in siteler if "hdfilmcehennemi" not in s.lower()]
    beyaz_siteler = [s for s in siteler if "beyazelma" in s.lower()]
    siteler = [s for s in siteler if "beyazelma" not in s.lower()]
    print("▶ TAM TUR (PARALEL):", siteler, "+ ntv:", ntv_siteler,
          "+ hdf:", hdf_siteler, "+ beyaz:", beyaz_siteler, flush=True)
    print("⏱ Bütçeler: toplam %s sn | kaynak: %s" % (TAM_BUTCE, KAYNAK_BUTCESI),
          flush=True)

    sonuc = {}  # ad → (ok, sure, r)

    isler = []  # (ad, fn, butce)

    if siteler:
        def _klasik_is():
            tar = yc.Tarayici(siteler, cikti_klasor="/tmp/cikti",
                              log_fn=_log_pref("klasik"))
            e, rapor = tar.tara()
            return e
        isler.append(("klasik", _klasik_is, butce_ayir("klasik")))

    if ntv_siteler:
        def _ntv_is():
            import ntv_fetcher
            e, rap = ntv_fetcher.cek(log=_log_pref("ntv"), ROOT=ROOT)
            ntv_fetcher.yaz_cikti(ROOT, e)
            return e
        isler.append(("ntv", _ntv_is, butce_ayir("ntv")))

    if hdf_siteler:
        def _hdf_is():
            import hd_fetcher
            return hd_fetcher.cek(ROOT, log=_log_pref("hdf"))
        isler.append(("hdf", _hdf_is, butce_ayir("hdf")))

    if beyaz_siteler:
        def _beyaz_is():
            import beyaz_fetcher
            return beyaz_fetcher.cek(log=_log_pref("beyaz"))
        isler.append(("beyaz", _beyaz_is, butce_ayir("beyaz")))

    def _vod_is():
        import vod_fetcher
        return vod_fetcher.cek(ROOT, log=_log_pref("vod"))
    isler.append(("vod", _vod_is, butce_ayir("vod")))

    # ── hepsi EŞZAMANLI başlat; duvar süresi = en yavaş kaynak ─────────
    def _koy(ad, fn, butce):
        sonuc[ad] = guvenli_cek(ad, fn, butce)

    ths = [threading.Thread(target=_koy, args=(ad, fn, b), daemon=True)
           for ad, fn, b in isler]
    for t in ths:
        t.start()
    for t in ths:
        t.join(TAM_BUTCE + 60)
    print("⏱ Kaynak taramaları bitti (%.0f sn)" % (time.time() - TUR_BAS),
          flush=True)
    for ad in ("klasik", "ntv", "hdf", "beyaz", "vod"):
        if ad in sonuc:
            ok, sure, r = sonuc[ad]
            print("  • %-7s %s / %.0f sn" % (ad, "✅" if ok else "⚠ " + str(r)[:60], sure),
                  flush=True)

    ent, basarisiz = [], set()

    ok, sure, r = sonuc.get("klasik", (False, 0, "yok"))
    if ok and isinstance(r, list) and r:
        ent = r
        print("✅ Klasik tarama: %s kanal" % len(r), flush=True)
    else:
        basarisiz |= {ad for s in siteler
                      for ana, ad in KLASIK_TASIMA.items() if ana in s.lower()}
        print("⚠ Klasik tarama başarısız — eski veriler taşınacak", flush=True)

    ok, sure, r = sonuc.get("ntv", (False, 0, "yok"))
    if ok and isinstance(r, list) and r:
        ent = ent + r
        print("✅ ntv.cx: %s kanal — ntv.m3u/ntv.json yenilendi" % len(r),
              flush=True)
    else:
        if ntv_siteler:
            basarisiz.add("ntv.cx")
        print("⚠ ntv.cx başarısız — eski kanallar taşınacak", flush=True)

    ok, sure, r = sonuc.get("hdf", (False, 0, "yok"))
    if ok and isinstance(r, int) and r >= 0:
        print("✅ HDFilmCehennemi: %s film" % r, flush=True)
    else:
        print("⚠ HDFilmCehennemi atlandı — eski hd.json kalır", flush=True)

    ok, sure, bent = sonuc.get("beyaz", (False, 0, None))
    if ok and isinstance(bent, list) and bent:
        urlset = {e["url"] for e in ent}
        yeni = [b for b in bent if b["url"] not in urlset]
        ent = ent + yeni
        print("✅ Beyazelma: %s yayın, %s yeni" % (len(bent), len(yeni)),
              flush=True)
    else:
        if beyaz_siteler:
            basarisiz.add("beyazelma78")
        print("⚠ Beyazelma atlandı — eski kanallar taşınacak", flush=True)

    ok, sure, r = sonuc.get("vod", (False, 0, "yok"))
    if ok:
        print("✅ VOD turu tamam", flush=True)
    else:
        print("⚠ VOD turu atlandı — eski VOD verileri kalır", flush=True)

    # ── çekilemeyen kaynakların eski kanallarını taşı ───────────────────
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
