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

FILM_SAYFA = 8      # v119: 8 sayfa (~800 film-kataloğu)
SERI_ADET = 80      # v119: 80 dizi (40→80)
SEZON_LIMIT = 8     # seri başına 8 sezon-kataloğu
BOLUM_LIMIT = 40    # seri başına en fazla bölüm kaydı
MAX_BOLUM_TOPLAM = 2400  # v119: tur-bütçesi-güvenlik-capı (1500→2400)
VOD_STAT = {"film_katalog": 0, "film_ok": 0, "film_supurge": 0, "film_olu": 0,
            "film_direkt": 0, "film_dusen": 0,
            "dizi_katalog": 0, "dizi_ok_meta": 0, "bolum_katalog": 0,
            "bolum_ok": 0, "bolum_supurge": 0, "bolum_direkt": 0, "bolum_dusen": 0}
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


# ── v119 LİNK-ÇEKME-KÖK-ÇÖZÜMÜ ──────────────────────────────────────────
# Kanıt (canlı-test): dood.yt/to/watch→301-playmogo; playmogo /e/
# CLOUDFLARE-TURNSTILE (sitekey 0x4AAAAAACFq32tMjwLTJaKk) → server-tarafı
# İMKANSIZ; voe.sx DDoS-Guard-403; veev.to 521; playmogo /w/ 404. Yani
# dood-fleet linkleri NE oynatılabilir NE çözülebilir → sona-alınır/düşer.
# mixdrop /e/ sayfası p,a,c,k,e,d-packed → MDCore.wurl → DİREKT-mp4
# (kanıt: HTTP-206 video/mp4 — mxcontent.net/v2/....mp4?s=…&e=…).
OLU_FLEET = ("dood", "playmogo", "voe.", "veev.", "vidoza")  # v119b: vidoza /w/-404-ölü
PK_RX = re.compile(
    r"eval\(function\(p,a,c,k,e,d\)\{.*?\}\('(.*?)',(\d+),(\d+),'(.*?)'\.split\('\|'\)",
    re.S)


def istek_html(url, sn=15, referer=None):
    h = {"User-Agent": UA}
    if referer:
        h["Referer"] = referer
    req = Request(url, headers=h)
    with urlopen(req, timeout=sn) as r:
        return r.read().decode("utf-8", "replace")


def _pack_ac(p, a, c, k):
    """Klasik p,a,c,k,e,d JS-packer-çözücü."""
    ALPH = "0123456789abcdefghijklmnopqrstuvwxyz"
    def anahtar(i):
        s = ""
        while True:
            s = ALPH[i % a] + s
            i //= a
            if i == 0:
                break
        return s
    dd = {anahtar(i): (k[i] if i < len(k) else anahtar(i)) for i in range(c)}
    return re.sub(r"\b\w+\b", lambda m: dd.get(m.group(0), m.group(0)), p)


def mixdrop_direkt(url, sn=15):
    """mixdrop /e|/f/<kod> → MDCore.wurl → https-direkt-mp4 (yoksa None)."""
    m = re.search(r"/(?:e|f)/([A-Za-z0-9_-]+)", url or "")
    if not m:
        return None
    kod = m.group(1)
    for den in range(2):
        try:
            pg = istek_html("https://mixdrop.ps/e/%s" % kod, sn=sn)
            mm = PK_RX.search(pg)
            if not mm:
                return None
            coz = _pack_ac(mm.group(1), int(mm.group(2)), int(mm.group(3)),
                           mm.group(4).split("|"))
            wu = re.search(r'MDCore\.wurl="([^"]+)"', coz)
            if not wu:
                return None
            w = wu.group(1)
            if w.startswith("//"):
                w = "https:" + w
            if w.startswith("http") and ".mp4" in w:
                return w
            return None
        except Exception:
            time.sleep(0.6 + den)
    return None


def sunucu_coz_sec(ss):
    """v119: ölü-fleet-SONA → mixdrop-direkt-çöz → (secilen, direkt|None, embed_yedek).
    Yalnız-ölü-fleet-kalırsa (None, None, '') → çağrıcı kaydı-düşer."""
    if not ss:
        return None, None, ""
    def guc(s):
        u = (s.get("url") or "").lower()
        if "mixdrop" in u:
            return 0
        if any(x in u for x in OLU_FLEET):
            return 3
        return 1
    def dprior(s):
        dill = (s.get("languages") or ["zz"])[0]
        return DIL_ONCE.index(dill) if dill in DIL_ONCE else 50
    sirali = sorted(ss, key=lambda s: (guc(s), dprior(s)))
    for s in sirali:
        if "mixdrop" in (s.get("url") or "").lower():
            d = mixdrop_direkt(s.get("url"))
            if d:
                m = re.search(r"/(?:e|f)/([A-Za-z0-9_-]+)", s.get("url") or "")
                emb = "https://mixdrop.ps/e/%s" % (m.group(1) if m else "")
                return s, d, emb
    sec = sirali[0]
    if any(x in (sec.get("url") or "").lower() for x in OLU_FLEET):
        return None, None, ""
    # v119b: filemoon /d|/w → /e (embed-player-sayfası, X-Frame-Options-YOK
    # — kanıt: /e/-200-spa-video-embed-mode; /d/-download-sayfası-oynatmaz)
    _mfm = re.search(r"(filemoon\.[a-z.]+)/[dw]/([A-Za-z0-9]+)", sec.get("url") or "")
    if _mfm:
        sec = dict(sec)
        sec["url"] = "https://%s/e/%s" % (_mfm.group(1), _mfm.group(2))
    emb = ""
    if "mixdrop" in (sec.get("url") or "").lower():
        m = re.search(r"/(?:e|f)/([A-Za-z0-9_-]+)", sec.get("url") or "")
        emb = "https://mixdrop.ps/e/%s" % (m.group(1) if m else "")
    return sec, None, emb


def poster_kucult(u):
    return re.sub(r"/original/", "/w500/", u or "")


def _diller_etiket(ss):
    dil = set()
    for s in ss:
        dil.update(s.get("languages") or [])
    return sorted(dil)


def filmleri_cek(log=print, t0=None, butce_sn=720):
    """TMDB popüler film kataloğu + geil sunucuları → film kayıtları.
    v108h: bütçe-farkındalıklı — süpürge-bütçe-dar-işe-yaramazsa-atlanır
    (1.katman-sonucu KESİN yazılır; bütçe-katili-işlemi-öldürmez)."""
    t0 = t0 if t0 is not None else time.time()
    katalog, cursor, sayfa = [], None, 0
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
        katalog.extend(items)
        cursor = d.get("nextCursor")
        if not cursor:
            break
        sayfa += 1
    VOD_STAT["film_katalog"] = len(katalog)

    def isi(m, deneme=2):
        try:
            kay = kaynak_cek(m.get("id"), deneme=deneme)
            sec, dUrl, emb = sunucu_coz_sec(kay)
            if not sec:
                VOD_STAT["film_dusen"] += 1
                return None
            if dUrl:
                VOD_STAT["film_direkt"] += 1
            item = None
            try:
                item = istek("%s/item/video/%s.json?language=tr" % (TMDB, quote(str(m.get("id")))))
            except Exception:
                item = m
            im = (item or {})
            poster = ""
            img = (im.get("images") or {}).get("poster") or ""
            if img:
                poster = poster_kucult(img)
            yil = str(im.get("releaseDate") or m.get("releaseDate") or "")[:4]
            kal = sec.get("quality") or ""
            dil = _diller_etiket(kay)
            _sun = [s for s in kay
                    if not any(x in (s.get("url") or "").lower() for x in OLU_FLEET)]
            return {
                "ad": "%s (%s)" % (im.get("name") or m.get("name"), yil or "----"),
                "grup": "🎬 Filmler | geil VOD",
                "tvg": "", "url": dUrl or sec.get("url"),
                "embed_yedek": emb,
                "poster": poster, "yil": yil, "kalite": kal,
                "kaynak": "geil.to",
                "puan": (im.get("ratings") or {}).get("imdb")
                        or (im.get("ratings") or {}).get("tmdb"),
                "ozet": (im.get("description") or "").strip(),
                "diller": dil,
                "sunucular": [{"ad": s.get("name") or "Server",
                               "url": s.get("url"),
                               "kalite": s.get("quality") or "",
                               "diller": s.get("languages") or []} for s in (_sun or [sec])],
            }
        except Exception:
            return None

    ex = ThreadPoolExecutor(max_workers=10)
    r_lis = []
    try:
        for r in ex.map(lambda m: isi(m, 2), katalog):
            r_lis.append(r)
            if t0 is not None and (time.time() - t0) > butce_sn * 0.55:
                log("   ⏱ bütçe-darı — film-çıktısı KISMEN yazılacak (%d/%d)"
                    % (len(r_lis), len(katalog)), flush=True)
                break
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    out = [r for r in r_lis if r]
    VOD_STAT["film_ok"] = len(out)
    VOD_STAT["film_olu"] = len(katalog) - len(out)
    log("   ✔ film 1.katman: %d/%d kaynaklı" % (len(out), len(katalog)))

    # ── SÜPÜRGE: 1.katmanda kaynak-bulunamayanlar deneme=4 ile yeniden avlanır
    _butce_dar = t0 is not None and (time.time() - t0) > butce_sn * 0.30
    if len(out) < len(katalog) and not _butce_dar:
        basarisiz = [katalog[i] for i, r in enumerate(r_lis) if not r]
        log("   🧨 SÜPÜRGE: %d başarısız-film 2.katmanda (deneme=4)…" % len(basarisiz),
            flush=True)
        if t0 is not None and (time.time() - t0) > butce_sn * 0.40:
            log("   🧨 SÜPÜRGE-kısaltıldı (bütçe) — kurtarılanlar-ekleniyor", flush=True)
            return out
        with ThreadPoolExecutor(max_workers=8) as ex:
            kurt = [r for r in ex.map(lambda m: isi(m, 4), basarisiz) if r]
        VOD_STAT["film_supurge"] = len(kurt)
        out.extend(kurt)
        log("   🧨 SÜPÜRGE-kazanımı: +%d film → toplam %d" % (len(kurt), len(out)),
            flush=True)
    return out


def dizileri_cek(log=print, t0=None, butce_sn=720):
    """TMDB dizi kataloğu → sezonlar → bölümler → geil sunucuları.
    v107: TAM-PARALEL (seri-meta-6, sezon-8, bölüm-8 işçi) + 2-KATMANLI-SÜPÜRGE
    + VOD_STAT. Eski-sıralı-kod: 16-seri-için-dakikalar-sürüp-15-bölüm-bırakıyordu."""
    try:
        d = istek(TMDB + "/catalog/series/series.json?language=tr")
    except Exception:
        VOD_STAT["dizi_katalog"] = 0
        return []
    seriler = (d.get("items") or [])[:SERI_ADET]
    VOD_STAT["dizi_katalog"] = len(seriler)
    log("   … dizi kataloğu: %d seri alınacak" % len(seriler))

    def seri_meta(s):
        sid = s.get("id")
        try:
            it = istek("%s/item/series/%s.json?language=tr" % (TMDB, quote(str(sid))))
        except Exception:
            return None
        poster = poster_kucult((it.get("images") or {}).get("poster") or "")
        ad = it.get("name") or s.get("name") or "Dizi"
        yil = str(it.get("releaseDate") or s.get("releaseDate") or "")[:4]
        seasons = [c for c in (it.get("catalogs") or [])
                   if (c.get("type") == "video" and c.get("season"))][:SEZON_LIMIT]
        return (sid, ad, yil, poster, seasons,
                (it.get("ratings") or {}).get("imdb")
                or (it.get("ratings") or {}).get("tmdb"),
                (it.get("description") or "").strip())

    with ThreadPoolExecutor(max_workers=6) as ex:
        metalar = [m for m in ex.map(seri_meta, seriler) if m]
    VOD_STAT["dizi_ok_meta"] = len(metalar)
    log("   ✔ %d/%d seri-meta hazır" % (len(metalar), len(seriler)), flush=True)

    # tüm sezon-katalogları paralel (8 işçi)
    sezon_gorev = []
    for sid, ad, yil, poster, seasons, puan, ozet in metalar:
        for c in seasons:
            sezon_gorev.append((c.get("id"), ad, yil, poster, puan, ozet))

    def _sezon(g):
        cid, ad, yil, poster, puan, ozet = g
        try:
            cd = istek("%s/catalog/video/%s.json?language=tr" % (TMDB, quote(str(cid))))
        except Exception:
            return []
        outl = []
        for ep in (cd.get("items") or [])[:BOLUM_LIMIT]:
            try:
                sez = int(ep.get("season") or 0)
                boln = int(ep.get("episode") or 0)
            except Exception:
                continue
            outl.append((ep.get("id"), "%s S%02dB%02d" % (ad, sez, boln),
                         "📺 Diziler | %s (%s)" % (ad, yil or "----"), poster, yil,
                         puan, ozet, sez, boln))
        return outl

    bolumler = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for parca in ex.map(_sezon, sezon_gorev):
            bolumler.extend(parca)
    if len(bolumler) > MAX_BOLUM_TOPLAM:
        bolumler = bolumler[:MAX_BOLUM_TOPLAM]
    VOD_STAT["bolum_katalog"] = len(bolumler)
    log("   … %d sezon-kataloğu → %d bölüm-adayı" % (len(sezon_gorev), len(bolumler)),
        flush=True)

    def _bol(bb, deneme=2):
        eid, ad, grup, poster, yil, puan, ozet, sez, boln = bb
        try:
            kay = kaynak_cek(eid, deneme=deneme)
            sec, dUrl, emb = sunucu_coz_sec(kay)
            if not sec:
                VOD_STAT["bolum_dusen"] += 1
                return None
            if dUrl:
                VOD_STAT["bolum_direkt"] += 1
            dil = _diller_etiket(kay)
            kal = sec.get("quality") or ""
            _sun = [x for x in kay
                    if not any(y in (x.get("url") or "").lower() for y in OLU_FLEET)]
            return {
                "ad": ad, "grup": grup, "tvg": "", "url": dUrl or sec.get("url"),
                "embed_yedek": emb,
                "poster": poster, "yil": yil, "kalite": kal, "kaynak": "geil.to",
                "puan": puan, "ozet": ozet, "diller": dil,
                "sunucular": [{"ad": x.get("name") or "Server", "url": x.get("url"),
                               "kalite": x.get("quality") or "",
                               "diller": x.get("languages") or []} for x in (_sun or [sec])],
            }
        except Exception:
            return None

    ex = ThreadPoolExecutor(max_workers=14)
    r_lis = []
    try:
        for r in ex.map(_bol, bolumler):
            r_lis.append(r)
            if t0 is not None and (time.time() - t0) > butce_sn * 0.62:
                log("   ⏱ bütçe-darı — bölüm-çıktısı KISMEN yazılacak (%d/%d)"
                    % (len(r_lis), len(bolumler)), flush=True)
                break
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    out = [r for r in r_lis if r]
    VOD_STAT["bolum_ok"] = len(out)
    log("   ✔ bölüm 1.katman: %d/%d kaynaklı" % (len(out), len(bolumler)), flush=True)

    # ── SÜPÜRGE: bölüm-2.katman (deneme=4) — bütçe-darsa-ATLA (yazım-GARANTİ)
    _dizi_gecen = time.time() - t0
    log("   ⏱ dizi-fazı: %.0f sn / %s sn bütçe" % (_dizi_gecen, butce_sn), flush=True)
    if len(out) < len(bolumler) and _dizi_gecen <= butce_sn * 0.45:
        basarisiz = [bolumler[i] for i, r in enumerate(r_lis) if not r]
        log("   🧨 SÜPÜRGE: %d başarısız-bölüm 2.katmanda (deneme=4)…" % len(basarisiz),
            flush=True)
        with ThreadPoolExecutor(max_workers=8) as ex:
            kurt = [r for r in ex.map(lambda bb: _bol(bb, 4), basarisiz) if r]
        VOD_STAT["bolum_supurge"] = len(kurt)
        out.extend(kurt)
        log("   🧨 SÜPÜRGE-kazanımı: +%d bölüm → toplam %d" % (len(kurt), len(out)),
            flush=True)
    return out


def yaz_cikti(ROOT, filmler, diziler):
    """filmler.{json,m3u} + diziler.{json,m3u} → cikti/ ve kök.
    v108j: TR-Dublaj-grup-zenginleştirme (kullanıcı-kuralı: TR-Dublaj-filtresi
    'TR Dublaj'-grup-şart — Türkçe-dilli-kayıtlar filtrede-HAYA-KALMASIN)."""
    for e in filmler:
        e["grup"] = "🎬 Filmler | TR Dublaj"
        if not (e.get("diller") or []):
            e["diller"] = ["tr"]
    for e in diziler:
        e["grup"] = "📺 Diziler | TR Dublaj"
        if not (e.get("diller") or []):
            e["diller"] = ["tr"]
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
    """cikti/filmler.json olusturma-zamanı TAZE_DK'dan yeni ise True.
    v119-FIX: mtime yerine ZAMAN-DAMGASI — Actions-checkout mtime'ı hep-taze
    olduğundan VOD günlerce atlanıyordu (link-çekme-sıkıntısının 2. kökü)."""
    try:
        d = json.load(open(os.path.join(ROOT, "cikti", "filmler.json"),
                           encoding="utf-8"))
        t = str(d.get("olusturma") or "")
        if not t:
            return False
        from datetime import datetime, timezone
        dt = datetime.fromisoformat(t)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        yas = (datetime.now(timezone.utc) - dt).total_seconds() / 60.0
        return 0 <= yas < TAZE_DK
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
    filmler = filmleri_cek(log, t0=t0, butce_sn=1300)
    log("📺 Dizi kataloğu çekiliyor…")
    diziler = dizileri_cek(log, t0=t0, butce_sn=1300)
    say = yaz_cikti(ROOT, filmler, diziler)
    try:
        yz = yaz_cikti(ROOT, filmler, diziler)
        log("💾 VOD-yazımı: filmler=%s, diziler=%s → cikti/+kök" % (
            yz.get("filmler", 0), yz.get("diziler", 0)), flush=True)
    except Exception as e:
        log("⚠ VOD yaz_cikti başarısız: %s" % e, flush=True)
    log("✔ VOD: %d film, %d bölüm (%.0f sn) → %s" % (
        say.get("filmler", 0), say.get("diziler", 0), time.time() - t0,
        "filmler.json + diziler.json"))
    try:
        rapor = dict(VOD_STAT)
        rapor["sure_sn"] = int(time.time() - t0)
        rapor["zaman"] = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        with open(os.path.join(ROOT, "vod_rapor.json"), "w", encoding="utf-8") as f:
            json.dump(rapor, f, ensure_ascii=False, indent=1)
        log("📋 vod_rapor.json: " + json.dumps(rapor, ensure_ascii=False)[:300], flush=True)
    except Exception as e:
        log("⚠ vod_rapor yazılamadı:", e)
    return filmler, diziler


if __name__ == "__main__":
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ROOT = os.path.dirname(os.path.abspath(__file__))
    filmler, diziler = cek(ROOT, log=print, zorla=True)
    print("✔ bitti — film:", len(filmler), "| bölüm:", len(diziler))
