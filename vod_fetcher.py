#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
vod_fetcher.py — FİLM & DİZİ bölümü içeriğini çeker.

Zincir:
  TMDB katalogu (mhub.mx/tmdb, language=tr → Türkçe başlıklar + posterler)
  → geil.to /vod/source/video/{id}.json → sunucular (dood/filemoon/voe/…)
  → dizilerde: item/series → sezon katalogları (season_{id}_{s}) → bölüm
    kaynakları (id = tmdb:seri:sezon:bölüm)

Çıktılar (cikti/ + kök):
  filmler.json / filmler.m3u   — film listesi (poster, yıl, dil, sunucular)
  diziler.json  / diziler.m3u  — bölüm listesi (seri posteri, sezon/bölüm)

Not: 404 hem "kaynak yok" hem "rate-limit" olabilir → her istek 1 kez
yeniden denenir (gecikmeli).
"""
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.parse import quote
from urllib.request import Request, urlopen

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120"
TMDB = "https://www.mhub.mx/tmdb"
GEIL = "https://geil.to/vod"

FILM_SAYFA = 3      # her sayfa ~100 film
SERI_ADET = 16      # ilk N dizi
SEZON_LIMIT = 3     # seri başına en fazla sezon kataloğu
BOLUM_LIMIT = 40    # seri başına en fazla bölüm kaydı
DIL_ONCE = ["tr", "en", "de", "fr", "it", "es"]

# ---- önbellek: saatlik turda 4 saatten taze değilse atla ----
TAZE_DK = 240


def istek(url, sn=15, json_mi=True):
    req = Request(url, headers={"User-Agent": UA,
                                "Accept": "application/json"})
    with urlopen(req, timeout=sn) as r:
        govde = r.read()
        return json.loads(govde.decode("utf-8", "replace")) if json_mi else govde


def kaynak_cek(mid, deneme=2):
    """geil source/video/{id}.json → sunucu listesi (yoksa [])."""
    mid = str(mid)
    if ":" not in mid:
        mid = "tmdb:" + mid  # idPrefixes: id mutlaka önekli olmalı
    for i in range(deneme):
        try:
            d = istek("%s/source/video/%s.json" % (GEIL, quote(mid)))
            return d.get("sources") or []
        except Exception:
            time.sleep(1.2 + i)
    return []


def sunucu_sec(ss):
    """En iyi sunucuyu seç: dil önceliği (tr>en>…) sonra kalite."""
    def puan(s):
        dil = (s.get("languages") or ["zz"])[0]
        d = DIL_ONCE.index(dil) if dil in DIL_ONCE else 50
        q = {"1080p": 0, "HD": 1, "800p": 2, "720p": 3}.get(s.get("quality") or "", 4)
        return (d, q)
    return sorted(ss, key=puan)


def poster_kucult(u):
    return re.sub(r"/original/", "/w500/", u or "")


def _diller_etiket(ss):
    dil = set()
    for s in ss:
        dil.update(s.get("languages") or [])
    return sorted(dil)


def filmleri_cek(log=print):
    """TMDB popüler film kataloğu + geil sunucuları → film kayıtları."""
    ent, cursor, sayfa = [], None, 0
    while sayfa < FILM_SAYFA:
        u = TMDB + "/catalog/video/movie.json?language=tr"
        if cursor:
            u += "&cursor=" + quote(str(cursor))
        try:
            d = istek(u)
        except Exception:
            break
        items = d.get("items") or []
        if not items:
            break
        log("   … film kataloğu sayfa %d: %d film" % (sayfa + 1, len(items)))
        ent.extend(items)
        cursor = d.get("nextCursor")
        if not cursor:
            break
        sayfa += 1

    def isi(m):
        try:
            time.sleep(0.1)
            ss = sunucu_sec(kaynak_cek(m.get("id")))
            if not ss:
                return None
            item = None
            try:
                time.sleep(0.1)
                item = istek("%s/item/video/%s.json?language=tr" % (TMDB, quote(str(m.get("id")))))
            except Exception:
                item = m
            im = (item or {})
            poster = ""
            img = (im.get("images") or {}).get("poster") or ""
            if img:
                poster = poster_kucult(img)
            yil = str(im.get("releaseDate") or m.get("releaseDate") or "")[:4]
            kal = next((s.get("quality") for s in ss if s.get("quality")), "") or ""
            dil = _diller_etiket(ss)
            return {
                "ad": "%s (%s)" % (im.get("name") or m.get("name"), yil or "----"),
                "grup": "🎬 Filmler | geil VOD",
                "tvg": "", "url": ss[0].get("url"),
                "poster": poster, "yil": yil, "kalite": kal,
                "kaynak": "geil.to",
                "puan": (im.get("ratings") or {}).get("imdb")
                        or (im.get("ratings") or {}).get("tmdb"),
                "ozet": (im.get("description") or "").strip(),
                "diller": dil,
                "sunucular": [{"ad": s.get("name") or "Server",
                               "url": s.get("url"),
                               "kalite": s.get("quality") or "",
                               "diller": s.get("languages") or []} for s in ss],
            }
        except Exception:
            return None

    out = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        for i, r in enumerate(ex.map(isi, ent), 1):
            if r:
                out.append(r)
            if i % 100 == 0:
                log("   … %d/%d film işlendi → %d kaynaklı" % (i, len(ent), len(out)))
    return out


def dizileri_cek(log=print):
    """TMDB dizi kataloğu → sezonlar → bölümler → geil sunucuları."""
    try:
        d = istek(TMDB + "/catalog/series/series.json?language=tr")
    except Exception:
        return []
    seriler = (d.get("items") or [])[:SERI_ADET]
    log("   … dizi kataloğu: %d seri alınacak" % len(seriler))
    out = []

    for si, s in enumerate(seriler, 1):
        sid = s.get("id")
        try:
            time.sleep(0.1)
            it = istek("%s/item/series/%s.json?language=tr" % (TMDB, quote(str(sid))))
        except Exception:
            continue
        poster = poster_kucult((it.get("images") or {}).get("poster") or "")
        ad = it.get("name") or s.get("name") or "Dizi"
        yil = str(it.get("releaseDate") or s.get("releaseDate") or "")[:4]
        seasons = [c for c in (it.get("catalogs") or [])
                   if (c.get("type") == "video" and c.get("season"))][:SEZON_LIMIT]
        bolum_adet = 0
        for c in seasons:
            cn = c.get("id")
            try:
                time.sleep(0.1)
                cd = istek("%s/catalog/video/%s.json?language=tr" % (TMDB, quote(str(cn))))
            except Exception:
                continue
            eps = (cd.get("items") or [])[:BOLUM_LIMIT]
            for ep in eps:
                time.sleep(0.1)
                eid = ep.get("id")
                ss = sunucu_sec(kaynak_cek(eid))
                if not ss:
                    continue
                sez = ep.get("season") or c.get("season") or ""
                bol = ep.get("episode") or ""
                dil = _diller_etiket(ss)
                kal = next((x.get("quality") for x in ss if x.get("quality")), "") or ""
                out.append({
                    "ad": "%s S%02dB%02d" % (ad, int(sez or 0), int(bol or 0)),
                    "grup": "📺 Diziler | %s (%s)" % (ad, yil or "----"),
                    "tvg": "", "url": ss[0].get("url"),
                    "poster": poster, "yil": yil, "kalite": kal,
                    "kaynak": "geil.to",
                    "puan": (it.get("ratings") or {}).get("imdb")
                            or (it.get("ratings") or {}).get("tmdb"),
                    "ozet": (it.get("description") or "").strip(),
                    "diller": dil,
                    "sunucular": [{"ad": x.get("name") or "Server",
                                   "url": x.get("url"),
                                   "kalite": x.get("quality") or "",
                                   "diller": x.get("languages") or []} for x in ss],
                })
                bolum_adet += 1
                if bolum_adet >= BOLUM_LIMIT:
                    break
            if bolum_adet >= BOLUM_LIMIT:
                break
        log("   ✔ %d/%d «%s» → %d bölüm kaynaklı" % (si, len(seriler), ad, bolum_adet))
    return out


def yaz_cikti(ROOT, filmler, diziler):
    """filmler.{json,m3u} + diziler.{json,m3u} → cikti/ ve kök."""
    def m3u(ent, grup):
        sat = ["#EXTM3U"]
        for e in ent:
            logo = e.get("poster") or ""
            # PLAIN-GRUP: emoji/VOD-öneklerini at ('Filmler | Tür | Dil') —
            # app-keyword-eşleştiricileri (FİLMLER/DİZİLER sekmeleri) için
            grp = re.sub(r'^[^A-Za-zÇĞİÖŞÜçğıöşü0-9]*\s*(?:VOD\s+)?'
                         r'(Filmler|Diziler)', r'\1',
                         (e.get("grup") or grup or "").strip())
            sat.append('#EXTINF:-1 tvg-id="" tvg-name="%s" tvg-logo="%s" '
                       'group-title="%s",%s' % (e["ad"].replace('"', "'"),
                                                logo, grp,
                                                e["ad"].replace('"', "'")))
            sat.append(e["url"])
        return ("\n".join(sat) + "\n").encode("utf-8")

    cik = {}
    for ad, ent in (("filmler", filmler), ("diziler", diziler)):
        js = json.dumps({
            "olusturma": datetime.now().isoformat(timespec="seconds"),
            "toplam": len(ent),
            "kanallar": ent,
        }, ensure_ascii=False).encode("utf-8")
        m = m3u(ent, ad)
        for base in (ROOT, os.path.join(ROOT, "cikti")):
            try:
                with open(os.path.join(base, ad + ".json"), "wb") as f:
                    f.write(js)
                with open(os.path.join(base, ad + ".m3u"), "wb") as f:
                    f.write(m)
            except Exception:
                pass
        cik[ad] = len(ent)
    return cik


def taze_mi(ROOT):
    """cikti/filmler.json TAZE_DK'dan yeni ise True (saatlik turda atla)."""
    try:
        p = os.path.join(ROOT, "cikti", "filmler.json")
        yas = (time.time() - os.path.getmtime(p)) / 60.0
        return yas < TAZE_DK
    except Exception:
        return False


def cek(ROOT, log=print, zorla=False):
    """Ana giriş: actions_tur çağırır. (filmler, diziler) döndürür."""
    if not zorla and taze_mi(ROOT):
        log("   ℹ VOD listeleri taze (%d saat içinde) — atlandı" % (TAZE_DK // 60))
        try:
            f = json.load(open(os.path.join(ROOT, "cikti", "filmler.json"))).get("kanallar", [])
            d = json.load(open(os.path.join(ROOT, "cikti", "diziler.json"))).get("kanallar", [])
            return f, d
        except Exception:
            pass
    t0 = time.time()
    log("🎬 Film kataloğu çekiliyor…")
    filmler = filmleri_cek(log)
    log("📺 Dizi kataloğu çekiliyor…")
    diziler = dizileri_cek(log)
    say = yaz_cikti(ROOT, filmler, diziler)
    log("✔ VOD: %d film, %d bölüm (%.0f sn) → %s" % (
        say.get("filmler", 0), say.get("diziler", 0), time.time() - t0,
        "filmler.json + diziler.json"))
    return filmler, diziler


if __name__ == "__main__":
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ROOT = os.path.dirname(os.path.abspath(__file__))
    filmler, diziler = cek(ROOT, log=print, zorla=True)
    print("✔ bitti — film:", len(filmler), "| bölüm:", len(diziler))
