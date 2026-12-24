#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Yayın Çekici — site(ler)deki tüm yayın linklerini player açmadan otomatik toplar,
M3U + TXT üretir ve indirme seçeneği sunar.

Kullanım:
  python yayin_cekici.py                                  → web arayüzü (http://127.0.0.1:8099)
  python yayin_cekici.py http://site1 http://site2 ...    → komut satırı taraması
  python yayin_cekici.py http://site -u KULLANICI -p SIFRE

Tarama stratejileri (otomatik, sırayla dener):
  1) Doğrudan M3U listesi      → / , /index.m3u, /playlist.m3u, /get.php ... yollarını dener
  2) Xtream Codes API          → player_api.php ile oturum açıp tüm canlı yayınları çeker
  3) Otomatik giriş + tarama   → JSON/form login dener, sonra kanal sayfalarını kendisi gezer
  4) Anonim tarama             → giriş gerekmeyen sitelerde sayfaları gezer, .m3u8/.mpd/.mp4/.ts toplar

Sadece Python standart kütüphanesi kullanır; kurulum gerektirmez.
Uyarı: Yalnızca erişimine/auth olan ve kullanmaya yetkili olduğun içerik için kullan.
"""

import argparse
import gzip
import json
import os
import re
import sys
import threading
import time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from html import unescape
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import request as urlreq
from urllib.error import HTTPError
from urllib.parse import urljoin, urlparse, urlencode, quote, unquote_plus

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36")

STREAM_RE = re.compile(
    r"https?://[^\s\"'<>`\\]+?\.(?:m3u8|mpd|mp4|ts|flv|webm|mkv|m4v|mov|mp3|aac)"
    r"(?:\?[^\s\"'<>`\\]*)?", re.I)
AKIS_RE = re.compile(
    r"\b(?:rtmpe?|rtsp|udp|rtp|mms)s?://[^\s\"'<>`\\]+", re.I)
REL_STREAM_RE = re.compile(
    r"""["'](/[^\s"']*?\.(?:m3u8|mpd)(?:\?[^\s"']*)?)["']""", re.I)
HREF_RE = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.I)
PASS_RE = re.compile(r"""type\s*=\s*["']?password""", re.I)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
CHAN_HINT = re.compile(r"(izle|kanal|canli|watch|channel|stream|yayin|live|video|play|tv)", re.I)
SKIP_WORDS = re.compile(r"(login|giris|register|kayit|hesap|logout|cikis|admin|signin|signup|oauth|cikis-yap)", re.I)
SKIP_EXT = (".css", ".js", ".mjs", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico",
            ".woff", ".woff2", ".ttf", ".webp", ".pdf", ".zip", ".rar", ".xml", ".txt")

M3U_PATHS = [
    "/", "/index.m3u", "/index.m3u8", "/playlist.m3u", "/playlist.m3u8",
    "/playlist", "/channels.m3u", "/channel.m3u", "/kanallar.m3u",
    "/list.m3u", "/liste.m3u", "/m3u", "/all.m3u", "/live.m3u", "/tv.m3u",
    "/stream.m3u", "/yayinlar.m3u", "/api/m3u", "/api/playlist",
    "/api/channels.m3u", "/api/live.m3u", "/get.php?type=m3u_plus", "/enigma2.php",
]

LOGIN_PATHS = ["/login", "/giris", "/auth", "/auth/login", "/api/login",
               "/oturum", "/account/login", "/user/login"]

CIKTI_KLASOR = "cikti"


# ---------------------------------------------------------------- yardımcılar

def hget(headers, name):
    for k in headers:
        if k.lower() == name.lower():
            return headers[k] or ""
    return ""


def decode(body):
    for enc in ("utf-8", "cp1254", "latin-1"):
        try:
            return body.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return body.decode("utf-8", "replace")


def _fetch_tek(opener, url, data=None, headers=None, timeout=15):
    h = {"User-Agent": UA, "Accept": "*/*", "Accept-Language": "tr,en;q=0.8"}
    if headers:
        h.update(headers)
    req = urlreq.Request(url, data=data, headers=h)
    try:
        with opener.open(req, timeout=timeout) as r:
            body = r.read()
            if "gzip" in hget(dict(r.headers), "Content-Encoding"):
                try:
                    body = gzip.decompress(body)
                except Exception:
                    pass
            return r.status, dict(r.headers), body
    except HTTPError as e:
        try:
            body = e.read()
        except Exception:
            body = b""
        return e.code, dict(e.headers or {}), body
    except Exception as e:
        return 0, {}, str(e).encode()


def fetch(opener, url, data=None, headers=None, timeout=15):
    """v121-MOTOR: tek-fetch + geçici-hata-(0/429/5xx)-için-1-retry-(jitter-
    backoff) + sağlık-kaydı. POST'lar-dahil-TÜM-stratejiler-sağlamlaşır."""
    st, hd, body = _fetch_tek(opener, url, data, headers, timeout)
    if st in (0, 429, 500, 502, 503, 504):
        try:
            import motor as _m
            _m.durum_kaydet(url, False)
        except Exception:
            pass
        import random as _rd
        time.sleep(0.7 + _rd.random() * 0.9)
        st, hd, body = _fetch_tek(opener, url, data, headers, timeout)
    try:
        import motor as _m
        _m.durum_kaydet(url, 200 <= st < 400)
    except Exception:
        pass
    return st, hd, body


def make_opener():
    return urlreq.build_opener(urlreq.HTTPCookieProcessor(CookieJar()))


def origin_of(url):
    p = urlparse(url)
    scheme = p.scheme or "http"
    return f"{scheme}://{p.netloc}"


def looks_m3u(text, ctype=""):
    head = text[:400].lstrip().lower()
    if head.startswith("#extm3u"):
        return True
    ct = ctype.lower()
    if ("mpegurl" in ct) and ("extinf" in text.lower() or "#extm3u" in head):
        return True
    return False


def extinf_fields(line):
    name = ""
    if "," in line:
        name = line.split(",", 1)[1].strip()
    g = re.search(r'group-title="([^"]*)"', line)
    t = re.search(r'tvg-name="([^"]*)"', line)
    return name, (g.group(1) if g else ""), (t.group(1) if t else "")


def parse_m3u(text):
    """(üst meta satırları, entry listesi) döndürür."""
    meta, entries = [], []
    cur = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.upper().startswith("#EXTINF"):
            cur = {"extinf": line}
            entries.append(cur)
        elif line.startswith("#"):
            if not entries:
                meta.append(line)
        else:
            if cur is not None:
                cur["url"] = line
                cur = None
    out = []
    for e in entries:
        url = e.get("url")
        if not url:
            continue
        name, group, tvg = extinf_fields(e["extinf"])
        if not name:
            name = os.path.splitext(urlparse(url).path)[-1].lstrip("/") or urlparse(url).netloc
        out.append({"extinf": e["extinf"], "url": url, "name": name,
                    "group": group, "tvg": tvg or name})
    return meta, out


def mk_entry(name, group, url, tvg=None, embed=False):
    name = re.sub(r"\s+", " ", (name or "").strip()) or "Kanal"
    name = name.replace('"', "'")
    group = (group or "").strip().replace('"', "'")
    if tvg is None:
        tvg = name
    tvg = str(tvg).replace('"', "'")
    extinf = f'#EXTINF:-1 tvg-name="{tvg}" group-title="{group}",{name}'
    e = {"extinf": extinf, "url": url, "name": name, "group": group, "tvg": tvg}
    if embed:
        e["embed"] = 1
    return e


EMBED_IFRAME_RE = re.compile(
    r'<iframe[^>]+(?:data-src|src)="((?:https?:)?//[^"]+)"', re.I)
EMBED_VIDEO_RE = re.compile(
    r'<(?:video|source)[^>]+(?:data-src|src)="((?:https?:)?//[^"]+)"', re.I)
EMBED_KIRLI = ("histats", "googletag", "doubleclick", "adservice",
               "sendbeacon", "recaptcha", "youtube.com/embed")


def extract_embeds(text, page_url):
    """Sayfadaki gömülü oynatıcıları (iframe/video) topla — herhangi bir
    siteden 'tarayıcıda oynar' yayın yakalama."""
    text = text.replace("\\/", "/")
    aday = [m.group(1).replace("&amp;", "&")
            for m in EMBED_IFRAME_RE.finditer(text)]
    aday += [m.group(1).replace("&amp;", "&")
             for m in EMBED_VIDEO_RE.finditer(text)]
    out, gor = [], set()
    for u in aday:
        u = u.strip()
        if u.startswith("//") and not u.startswith("http"):
            u = "https:" + u
        if not u or u in gor or u.startswith("#"):
            continue
        dusuk = u.lower()
        if any(x in dusuk for x in EMBED_KIRLI):
            continue
        gor.add(u)
        try:
            mutlak = urljoin(page_url, u)
        except Exception:
            continue
        if not mutlak.startswith("http"):
            continue
        out.append(mutlak)
        if len(out) >= 40:
            break
    return out


# ------------------------------------------------------ strateji 0: Stremio

def stremio_tabani(url):
    url = re.sub(r"^stremio://", "https://", url.strip(), flags=re.I)
    p = urlparse(url)
    if not p.path.lower().endswith("manifest.json"):
        return None
    return url.split("?")[0][: -len("manifest.json")]


def manifest_dict_mu(d):
    """Stremio manifest GEÇERLİLİĞİ: id + resources/catalogs/types yeterli.
    resources string-VE-dict karışık olabilir; 'stream' DAHİL-OLMAYABİLİR —
    katalog/meta addon'ları (örn. Cinemeta) GEÇERLİDİR (yayın-çıkması ayrı
    konu; onlar için neden-kutusu dürüst-cevap verir)."""
    if not isinstance(d, dict) or not d.get("id"):
        return None
    if d.get("resources") or d.get("catalogs") or d.get("types"):
        return d
    return None


def manifest_mu(body):
    try:
        d = json.loads(decode(body))
    except Exception:
        return None
    return manifest_dict_mu(d)


def try_stremio(base, opener, timeout, log, limit=1200, max_sn=None, neden=None):
    """Stremio eklenti manifesti → catalog (TÜM sayfalar) → meta → stream.
    Direkt erişim engellenirse proxy-hop zinciri devreye girer."""
    hop = {"log": log}
    st, hd, body = fetch(opener, base + "manifest.json", timeout=timeout)
    mf = manifest_mu(body)
    if not mf:
        if neden is not None and not neden:
            neden[:] = ["manifest doğrudan JSON-dönmedi — proxy-zinciri "
                        "deneniyor (yavaş olabilir)…"]
        d = fetch_json_hops(opener, base + "manifest.json", timeout, hop)
        mf = manifest_dict_mu(d) if d else None
    if not mf:
        if neden is not None:
            neden[:] = ["manifest.json çözülemedi — JSON yerine HTML/düz-metin döndü "
                        "(addon-sunucusu bot-isteklerini engelliyor ya da link ölü)"]
        return []
    ad = str(mf.get("name") or "Stremio").replace('"', ' ').replace("|", ' ').strip() or "Stremio"
    try:
        has_stream = any(((r.get("name") if isinstance(r, dict) else str(r)) == "stream")
                         for r in (mf.get("resources") or []))
    except Exception:
        has_stream = "stream" in json.dumps(mf, default=str)[:40000]
    if neden is not None and not has_stream:
        neden[:] = [ad + " SADECE katalog/meta addon'u (poster/bilgi verir) — "
                    "stream-içermiyor; yayın-linki başka addon'dadır"]
    log(f"  ✓ Stremio eklentisi: {ad} (v{mf.get('version', '?')})")
    metalar = []
    gorulen_meta = set()
    for k in mf.get("catalogs") or []:
        try:
            kt = str(k.get("type") or "tv")
            kurl = base + f"catalog/{quote(kt)}/{k.get('id')}.json"
            # 'search' zorunlu katalog listelenemez; 'genre' zorunlusu seçeneklerden çekilir
            zor = [x for x in (k.get("extra") or []) if x.get("isRequired")]
            if any(x.get("name") == "search" for x in zor):
                log(f"  … katalog atlandı (arama gerektiriyor): {k.get('name') or k.get('id')}")
                continue
            geks = []
            gx = [x for x in (k.get("extra") or []) if x.get("name") == "genre"]
            if gx:
                geks = gx[0].get("options") or []
            ms, ids = [], set()

            def ekle(yeni):
                for m in yeni:
                    mid = m.get("id")
                    if mid and mid not in ids:
                        ids.add(mid)
                        ms.append(m)

            def cek(u):
                d = fetch_json_hops(opener, u, timeout, hop)
                return (d or {}).get("metas") or []

            ekle(cek(kurl))
            if not has_stream:
                log(f'  ℹ "{k.get("name") or k.get("id")}" — stream-yok addon: '
                    'katalog-önizleme yeterli')
            # SAYFALAMA: skip=100..1000 — her katalogda TÜM içerik çekilir
            for skip in (range(100, 1001, 100) if has_stream else ()):
                yeni = cek(kurl + "?skip=" + str(skip))
                if not yeni:
                    break
                onceki = len(ms)
                ekle(yeni)
                if len(ms) == onceki:
                    break  # hepsi tekrarlı — sayfa bitti
            # tür bazlı ek çekim (genre opsiyonları — ilk sayfalar)
            for g0 in (geks[:12] if has_stream else ()):
                ekle(cek(kurl + "?genre=" + quote(g0)))
            log(f'  ✓ Katalog "{k.get("name") or k.get("id")}" → {len(ms)} içerik')
        except Exception as _ke:
            log("  ⚠ katalog atlandı (%s): %s" % (k.get('name') or k.get('id'), type(_ke).__name__))
            continue
        for m in ms:
            mid = m.get("id")
            if not mid or mid in gorulen_meta:
                continue
            gorulen_meta.add(mid)
            jener = ((m.get("genres") or [""])[0]) if m.get("genres") else ""
            metalar.append((kt, mid, m.get("name") or mid or "Kanal", jener))
    if not metalar:
        if neden is not None:
            neden[:] = ["katalog/içerik çekilemedi (boş ya da sunucu-engeli) — 0 yayın"]
        return []
    metalar = metalar[:limit]
    if not has_stream:
        log("  ℹ stream-resource yok — addon katalog/meta-only; HTTP-yayın-çıkmaz")
        return []
    log(f"  → {len(metalar)} içeriğin stream adresleri çözülüyor…")
    if neden is not None and has_stream:
        neden[:] = ["%d içeriğin stream'leri çözülüyor — doğrudan-HTTP-link arıyor "
                    "(torrent/iframe-tabanlılar listeye giremez)" % len(metalar)]
    gorulen, out, kalan = set(), [], []

    def _isci_direkt(u):
        """Stream-JSON DİREKT çekilir: proxy-zinciri stream-fazında bütçeyi
        yakıyordu (her ölü-hop ~22 sn asılı-bekleme). Yanıt yoksa None."""
        try:
            _st, _hd, body = fetch(opener, u, timeout=min(timeout, 8))
            if not body:
                return None
            d = json.loads(decode(body))
            if isinstance(d, dict) and isinstance(d.get("contents"), str) \
                    and len(d) <= 3:
                try:
                    ic = json.loads(d["contents"])
                    if isinstance(ic, dict):
                        d = ic
                except Exception:
                    pass
            return d if isinstance(d, dict) else None
        except Exception:
            return None

    def isci(m):
        kt, mid, mad, jener = m
        sid = str(mid).replace("|", "%7C")
        d = _isci_direkt(base + f"stream/{quote(kt)}/{sid}.json")
        if not d:
            return None
        for s in d.get("streams") or []:
            u = s.get("url")
            if isinstance(u, str) and re.match(r"^(https?|rtmp|rtsp)://", u, re.I):
                grup = f"{ad} | {jener}" \
                    if jener and jener.strip() != ad else ad
                return mk_entry(mad, grup, u)
        return None

    t0 = time.time()
    ex = ThreadPoolExecutor(max_workers=24)
    try:
        for i, r in enumerate(ex.map(isci, metalar), 1):
            if i % 100 == 0:
                log(f"  … {i}/{len(metalar)} çözüldü")
            if r and r["url"] not in gorulen:
                gorulen.add(r["url"])
                out.append(r)
            elif r is None:
                kalan.append(metalar[i - 1])
            if max_sn and i < len(metalar) and (time.time() - t0) > max_sn:
                log(f"  ⏱ süre doluyor — {len(out)} yayınla KISMİ teslim ({i}/{len(metalar)})")
                break
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    # TEKRAR GEÇİŞİ: ilk geçişte hata/boş dönenler için tek retry — retry hatası ASLA ana sonucu yok edemez
    if kalan and len(kalan) <= len(metalar) // 2:
        log(f"  … retry geçişi: {len(kalan)} içerik")
        ex2 = ThreadPoolExecutor(max_workers=24)
        try:
            for r in ex2.map(isci, kalan):
                if r and r["url"] not in gorulen:
                    gorulen.add(r["url"])
                    out.append(r)
        except Exception as _re:
            log(f"  ⚠ retry geçişi atlandı: {type(_re).__name__}")
        finally:
            ex2.shutdown(wait=False, cancel_futures=True)
    # v114b: KAYNAK-ATRİBÜSYONU — addon-yayınları kendi-manifest-URL'sine
    # yazılır (panel-kaynak_durum bu-URL ile birebir-eşleşir; CDN-hostlere
    # dağılıp "4 yayın" görmek yerine gerçek-sayacı gösterir)
    for _e in out:
        _e["kaynak"] = base + "manifest.json"
    if not out and neden is not None:
        if has_stream:
            neden[:] = ["stream'ler torrent/iframe-tabanlı — doğrudan HTTP yayın-linki yok "
                        "(debrid-uygulamaları çalar; statik-listeye giremez)"]
    return out


# --------------------------------------------------- ajan: Cloudstream repo
def cloudstream_repo_mu(body):
    """repo.json tarzı CLOUDSTREAM eklenti-LİSTESİ: kod paketidir, doğrudan
    yayın içermez — hızlı-dürüst sonuç döner (sonsuz 'bekleniyor' olmaz)."""
    try:
        d = json.loads(decode(body))
    except Exception:
        return False
    return isinstance(d, dict) and isinstance(d.get("pluginLists"), list) \
        and not d.get("catalogs") and not isinstance(d.get("resources"), list)


def _metinden_site_cek(metin, sinir=6):
    """JS/JSON metninden kaynak-SITE uçları çıkarır (mainUrl öncelikli;
    altyapı/CDN adresleri elenir)."""
    bul, gor = [], set()
    for m in re.finditer(r'(?:mainUrl|baseUrl|BASE_URL|MAIN_URL|apiUrl|API_URL|host|HOST)\s*[:=]\s*["\'](https?://[^"\']+?)["\']',
                         metin):
        u = m.group(1).strip().rstrip("/")
        if u not in gor and _site_uygun_mu(u):
            gor.add(u)
            bul.append(u)
    for m in re.finditer(r'https?://[A-Za-z0-9\.\-_]+\.[A-Za-z]{2,}(?::\d+)?(?:/[A-Za-z0-9\./_\-]*)?',
                         metin):
        u = m.group(0).rstrip("/")
        if u not in gor and _site_uygun_mu(u):
            gor.add(u)
            bul.append(u)
    return bul[:sinir]


_ALTYAPI_HOST = ("github.com", "gitlab.com", "raw.githubusercontent", "jsdelivr",
                 "schema.org", "w3.org", "android.com", "googleapis", "gstatic",
                 "google.com", "facebook", "telegram", "t.me", "youtube",
                 "discord", "twitter", "cloudflare-dns", "openssl", "apache",
                 "example.com", "wikipedia", "sentry", "firebase", "gravatar",
                 "akamai", "unpkg", "kotlinlang", "jetbrains", "mozilla",
                 "adobe", "apple.com", "microsoft", "npmjs")


def _site_uygun_mu(u):
    h = u.split("://", 1)[-1].split("/")[0].lower()
    return h and not any(x in h for x in _ALTYAPI_HOST)


def try_cloudstream_repo(site, tarayici, opener, timeout, log):
    """Cloudstream repo.json → eklenti (.cs3) JS'lerindeki kaynak-SITE
    adreslerini çıkarır ve her siteyi DOĞRUDAN tarar (uzantı→yayın)."""
    st, hd, body = fetch(opener, site, timeout=timeout)
    try:
        d = json.loads(decode(body))
    except Exception:
        return []
    eklentiler = []
    for l in d.get("pluginLists") or []:
        if isinstance(l, dict):
            for k in ("url", "cs3", "plugin", "file"):
                if isinstance(l.get(k), str) and l[k].startswith("http"):
                    eklentiler.append(l[k])
    for l in d.get("plugins") or []:
        if isinstance(l, dict):
            for k in ("url", "file", "cs3"):
                if isinstance(l.get(k), str) and l[k].startswith("http"):
                    eklentiler.append(l[k])
    log("  ☁ Cloudstream repo: %d eklenti — kaynak-siteler çıkarılıyor…" % len(eklentiler))
    ent = []
    for cs in eklentiler[:8]:
        try:
            st2, hd2, b2 = fetch(opener, cs, timeout=timeout)
            metin = decode(b2 or b'')
        except Exception:
            continue
        for s in _metinden_site_cek(metin, 4):
            if tarayici._derinlik >= 1 or len(ent) >= 1500:
                break
            try:
                tarayici._derinlik += 1
                e, yontem = tarayici.site_tara(s)
                if e:
                    log("  ✓ %s → %s yayın" % (s[:54], len(e)))
                    ent += e
            except Exception:
                pass
            finally:
                tarayici._derinlik -= 1
    # v114b: paket-içi-tüm-yayınlar → paket-URL'sine-attribute (panel-gerçek-sayım)
    for _e in ent:
        _e["kaynak"] = site
    return ent


def try_nuvio_paket(site, tarayici, opener, timeout, log):
    """Nuvio manifest → (1) Stremio-uyumlu addon manifestleri tam-tarama,
    (2) scraper JS'lerindeki kaynak-siteleri çıkar-tara."""
    st, hd, body = fetch(opener, site, timeout=timeout)
    try:
        d = json.loads(decode(body))
    except Exception:
        return []
    ent = []
    for a in d.get("addons") or []:
        if isinstance(a, dict) and isinstance(a.get("manifestUrl"), str):
            stab = stremio_tabani(a["manifestUrl"])
            if stab and len(ent) < 1200:
                try:
                    e = try_stremio(stab, opener, timeout, log, max_sn=180)
                    if e:
                        log("  ✓ addon %s → %s yayın" % (stab[:50], len(e)))
                        ent += e
                except Exception:
                    pass
    jsler = []
    for s in d.get("scrapers") or []:
        if isinstance(s, dict) and isinstance(s.get("filename"), str):
            jsler.append(s["filename"])
    log("  🧩 Nuvio: %d scraper — kaynak-siteler çıkarılıyor…" % len(jsler))
    for js in jsler[:4]:
        try:
            st2, hd2, b2 = fetch(opener, js, timeout=timeout)
            metin = decode(b2 or b'')
        except Exception:
            continue
        for s in _metinden_site_cek(metin, 4):
            if tarayici._derinlik >= 1 or len(ent) >= 1500:
                break
            try:
                tarayici._derinlik += 1
                e, yontem = tarayici.site_tara(s)
                if e:
                    log("  ✓ %s → %s yayın" % (s[:54], len(e)))
                    ent += e
            except Exception:
                pass
            finally:
                tarayici._derinlik -= 1
    # v114b: paket-içi-tüm-yayınlar → paket-URL'sine-attribute (panel-gerçek-sayım)
    for _e in ent:
        _e["kaynak"] = site
    return ent


import base64 as _b64mod
import struct as _stmod

try:
    from Crypto.Cipher import AES as _AESmod
    _aes_kutuphane = True
except Exception:
    _aes_kutuphane = False

_BLOK_HOST = ("schemas.android.com", "w3.org", "xmlpull.org", "apache.org",
              "json-schema.org", "example.com", "example.org", "schema.org",
              "github.com", "google.com", "android.com", "googleapis.com",
              "gstatic.com", "ns.adobe.com", "purl.org", "xml.org",
              "youtube.com", "youtu.be", "ytimg.com", "googlevideo.com",
              "ggpht.com", "play.google.com", "docs.google.com",
              "firebaseio.com", "crashlytics.com", "sentry.io",
              "app-measurement.com", "doubleclick.net",
              "googleadservices.com")


def _dex_stringler(v):
    """classes.dex string-pool: uygulama kodundaki TÜM düz-stringler
    (URL uçları, anahtarlar, endpointler burada yaşar)."""
    out = []
    try:
        if len(v) < 64:
            return out
        boy, of = _stmod.unpack_from("<II", v, 0x38)
        if not boy or boy > 60000 or of < 0x70 or of + boy * 4 > len(v):
            return out
        for i in range(min(boy, 8000)):
            p = _stmod.unpack_from("<I", v, of + i * 4)[0]
            if p >= len(v):
                continue
            uz, s = 0, 0
            while p < len(v):
                b = v[p]
                p += 1
                uz |= (b & 0x7F) << s
                if not b & 0x80:
                    break
                s += 7
            q = p
            while q < len(v) and v[q] != 0 and q - p < 4000:
                q += 1
            if q > p + 3:
                try:
                    s2 = v[p:q].decode("utf-8", "replace")
                    if len(s2) > 3:
                        out.append(s2)
                except Exception:
                    pass
    except Exception:
        pass
    return out


def _axml_stringler(v):
    """Binary-XML (AndroidManifest.xml + res/*.xml DERLENMİŞ hali) string-
    pool: düz-metin-aramada GÖRÜNMEYEN meta-data API-hostları + strings.xml."""
    out = []
    try:
        if len(v) < 36 or v[0] != 3 or v[1] != 0:
            return out
        tur, hs, boy, adet, stil, bayrak, ss, _ = _stmod.unpack_from("<HH6I", v, 8)
        if tur != 1 or adet > 5000 or ss < 28 or ss >= boy:
            return out
        utf8 = bool(bayrak & 0x100)
        for i in range(adet):
            o = 8 + ss + _stmod.unpack_from("<I", v, 8 + 28 + i * 4)[0]
            if o >= len(v):
                continue
            if utf8:
                c = v[o]
                o += 1
                if c & 0x80:
                    c = ((c & 0x7F) << 8) | v[o]
                    o += 1
                bl = v[o]
                o += 1
                if bl & 0x80:
                    bl = ((bl & 0x7F) << 8) | v[o]
                    o += 1
                if 0 < bl and o + bl <= len(v):
                    s = v[o:o + bl].decode("utf-8", "replace")
                    if s:
                        out.append(s)
            else:
                n = _stmod.unpack_from("<H", v, o)[0]
                o += 2
                if n & 0x8000:
                    n = ((n & 0x7FFF) << 16) | _stmod.unpack_from("<H", v, o)[0]
                    o += 2
                if 0 < n and o + n * 2 <= len(v):
                    s = v[o:o + n * 2].decode("utf-16-le", "replace")
                    if s:
                        out.append(s)
    except Exception:
        pass
    return out


def _ascii_stringler(v, sinir=4000):
    """Native .so kütüphanelerinden düz-ascii stringler (gömülü-hostlar)."""
    return [m.decode("latin-1", "replace")
            for m in re.findall(rb"[ -~]{8,}", v[:8 * 1024 * 1024])[:sinir]]


def _url_hasat(metin):
    bul = []
    for m in re.finditer(r'https?://[^\s"\'<>\\]{6,}', metin):
        u = m.group(0).rstrip(".,;)]}'\">")
        if len(u) > 220:
            continue
        h = u.split("://", 1)[-1].split("/")[0].lower()
        if not re.match(r"^[a-z0-9.\-]+\.[a-z]{2,}", h):
            continue
        if any(x in h for x in _BLOK_HOST):
            continue
        bul.append(u)
    return bul


def _string_coz(t):
    """Dex/axml stringleri üzerine hafif-çözüm bataryası (b64 2-katman,
    hex, ters)."""
    cik = []
    if not t or len(t) < 12 or len(t) > 2048:
        return cik
    t = t.strip()
    if re.fullmatch(r"[A-Za-z0-9+/=]{24,}", t) and len(t) % 4 == 0:
        try:
            d = _b64mod.b64decode(t).decode("utf-8", "replace")
            cik.append(d)
            t2 = d.strip()
            if re.fullmatch(r"[A-Za-z0-9+/=]{24,}", t2) and len(t2) % 4 == 0:
                cik.append(_b64mod.b64decode(t2).decode("utf-8", "replace"))
        except Exception:
            pass
    if re.fullmatch(r"[0-9a-fA-F]{32,}", t) and len(t) % 2 == 0:
        try:
            cik.append(bytes.fromhex(t).decode("utf-8", "replace"))
        except Exception:
            pass
    cik.append(t[::-1])
    return cik


def _gizli_katman(v, anahtarlar):
    """Tek-dosya DERİN-ÇÖZÜM: base64(2-katman)/hex/ters/XOR-tek-bayt-brute/
    XOR-çok-anahtar(dex'ten-hasat)/AES-CBC-anahtar-dene. Çözülen metinler."""
    cikti = []
    if not v or len(v) > 3 * 1024 * 1024:
        return cikti
    metin = v.decode("utf-8", "replace")
    temiz = re.sub(r"\s+", "", metin)
    if temiz and re.fullmatch(r"[A-Za-z0-9+/=]{24,}", temiz) and len(temiz) % 4 == 0:
        try:
            b = _b64mod.b64decode(temiz)
            cikti.append(b.decode("utf-8", "replace"))
            t2 = re.sub(r"\s+", "", b.decode("utf-8", "replace"))
            if t2 and re.fullmatch(r"[A-Za-z0-9+/=]{24,}", t2) and len(t2) % 4 == 0:
                cikti.append(_b64mod.b64decode(t2).decode("utf-8", "replace"))
        except Exception:
            pass
    if temiz and re.fullmatch(r"[0-9a-fA-F]{48,}", temiz) and len(temiz) % 2 == 0:
        try:
            cikti.append(bytes.fromhex(temiz[:8192]).decode("utf-8", "replace"))
        except Exception:
            pass
    if metin:
        cikti.append(metin[::-1])
    if len(v) <= 262144:
        n = min(len(v), 4096)
        for k in range(1, 256):
            ornek = bytes(x ^ k for x in v[:n])
            yaz = sum(1 for x in ornek if 32 <= x < 127 or x in (9, 10, 13))
            if yaz > n * 0.86:
                cikti.append(bytes(x ^ k for x in v).decode("latin-1", "replace"))
        for key in (anahtarlar or [])[:40]:
            if not key:
                continue
            kb = key.encode("latin-1", "replace")
            tum = bytes(x ^ kb[i % len(kb)] for i, x in enumerate(v))
            if b"http" in tum:
                cikti.append(tum.decode("latin-1", "replace"))
    if _aes_kutuphane and len(v) <= 65536:
        aday = []
        if len(v) % 16 == 0:
            aday.append(v)
        if temiz and re.fullmatch(r"[A-Za-z0-9+/=]{48,}", temiz) and len(temiz) % 4 == 0:
            try:
                bb = _b64mod.b64decode(temiz)
                if len(bb) % 16 == 0:
                    aday.append(bb)
            except Exception:
                pass
        for key in (anahtarlar or []):
            if len(key) not in (16, 24, 32):
                continue
            kb = key.encode("latin-1", "replace")
            for blk in aday[:12]:
                for iv in (b"\x00" * 16, kb[:16]):
                    try:
                        pt = _AESmod.new(kb, _AESmod.MODE_CBC, iv).decrypt(blk)
                        if b"http" in pt:
                            cikti.append(pt.decode("utf-8", "replace"))
                    except Exception:
                        pass
    return cikti


def try_apk(site, opener, timeout, log, limit=5000):
    """APK dosyasının İÇİNDEN yayın-ayarları hasat eder:
    1) assets/ + res/raw: .m3u/.m3u8/.json/.txt/.cfg yapıları
    2) DERİN-KATMAN (gizli/şifreli): classes.dex string-pool + binary-XML
       (AXML — derlenmiş manifest/res) + native-.so stringleri + şifre-çözüm
       bataryası (b64/hex/ters/XOR-brute/XOR-anahtar/AES-dene)"""
    import io as _io
    import zipfile as _zipfile
    st, hd, body = fetch(opener, site, timeout=max(timeout, 30))
    if not body or len(body) < 800:
        # v119n: WAF/CORS-aşma — proxy-hop zinciriyle tekrar dene (en-ayrıntı)
        for _ph in PROXY_HOP:
            try:
                _st, _hd, _b2 = fetch(opener, _ph(site), timeout=max(timeout, 30))
                if _b2 and len(_b2) > 800:
                    body = _b2
                    log("  🪜 APK-proxy-hop: %s" % _ph(site).split("/")[2][:44])
                    break
            except Exception:
                continue
    if not body or len(body) < 800:
        return []
    if len(body) > 300 * 1024 * 1024:  # v120: kök-modu-300MB (150-yetti-değil)
        log("  ⚠ APK çok büyük (%.0f MB) — atlandı" % (len(body) / 1048576))
        return []
    try:
        zf = _zipfile.ZipFile(_io.BytesIO(body))
    except Exception:
        return []
    adlar = zf.namelist()
    if not any("AndroidManifest.xml" == n or n.endswith(".dex") for n in adlar[:60]):
        return []
    apk_ad = site.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
    apk_ad = re.sub(r"\.apk$", "", apk_ad, flags=re.I) or "APK"
    log("  📦 APK paketi: %s (%.1f MB, %d dosya) — derin-tarama…"
        % (apk_ad[:30], len(body) / 1048576, len(adlar)))
    dexler, axmller, soler, metinler, diger = [], [], [], [], []
    for n in adlar:
        nl = n.lower()
        try:
            boy = zf.getinfo(n).file_size
        except Exception:
            continue
        if boy <= 0:
            continue
        if nl.endswith(".dex"):  # v120 kök: 8→16 dex · 24MB→40MB
            if len(dexler) < 16 and boy < 41943040:
                dexler.append(n)
        elif nl == "androidmanifest.xml" or (nl.endswith(".xml") and nl.startswith("res/")):
            if len(axmller) < 200:  # v120 kök: 80→200
                axmller.append(n)
        elif nl.endswith(".so"):  # v120 kök: 8→16 · 8MB→16MB
            if len(soler) < 16 and boy < 16777216:
                soler.append(n)
        elif ("assets/" in nl or "res/raw" in nl or nl == "resources.arsc") and boy < 16777216:
            if len(metinler) < 400:  # v120 kök: 120→400 · 8MB→16MB
                metinler.append(n)
        elif boy < 1048576:  # v120 kök: 0.5MB→1MB
            if len(diger) < 250:  # v120 kök: 80→250
                diger.append(n)
        if len(dexler) + len(axmller) + len(soler) + len(metinler) + len(diger) >= 900:
            break
    log("  🔎 derin-çıkarma: %d dex · %d xml · %d .so · %d asset · %d diğer"
        % (len(dexler), len(axmller), len(soler), len(metinler), len(diger)))
    kanal, havuz, anahtarlar = [], {}, []

    def url_ekle(u, gizli):
        u = u.rstrip(".,;)]}'\">")
        if not u.startswith("http") or len(u) > 220:
            return
        h = u.split("://", 1)[-1].split("/")[0].lower()
        if not re.match(r"^[a-z0-9.\-]+\.[a-z]{2,}", h):
            return
        if any(x in h for x in _BLOK_HOST):
            return
        if u not in havuz:
            havuz[u] = bool(gizli)
        elif not gizli:
            havuz[u] = False

    def url_tara(metin, gizli):
        for u in _url_hasat(metin or ""):
            url_ekle(u, gizli)

    okunan = dexler + axmller + soler + metinler + diger
    for n in okunan:
        try:
            v = zf.read(n)
        except Exception:
            continue
        nl = n.lower()
        if nl.endswith(".dex"):
            for s in _dex_stringler(v):
                if re.match(r"^[\x20-\x7e]{4,32}$", s) and len(anahtarlar) < 40:
                    anahtarlar.append(s)
                url_tara(s, False)
                for coz in _string_coz(s):
                    url_tara(coz, True)
        elif nl == "androidmanifest.xml" or (nl.endswith(".xml") and nl.startswith("res/")):
            if v[:2] == b"\x03\x00":
                for s in _axml_stringler(v):
                    if re.match(r"^[\x20-\x7e]{4,32}$", s) and len(anahtarlar) < 40:
                        anahtarlar.append(s)
                    url_tara(s, False)
            else:
                url_tara(v.decode("utf-8", "replace"), False)
        elif nl.endswith(".so"):
            for s in _ascii_stringler(v):
                url_tara(s, False)
        else:
            metin = v.decode("utf-8", "replace")
            parca = []
            if "#EXTINF" in metin or nl.endswith((".m3u", ".m3u8")):
                parca = _m3u_metin_ayristir(metin)
            elif nl.endswith(".json"):
                try:
                    parca = json_playlist_ayristir(json.loads(metin)) or []
                except Exception:
                    parca = []
            for e in parca[:5000]:  # v120 kök: 600→5000 (TÜM-kanallar)
                u = e.get("url")
                if not u or u in havuz:
                    continue
                alt = (e.get("group") or "").strip()
                grup = "APK | " + apk_ad + ((" | " + alt) if alt and alt != "JSON" else "")
                kanal.append(mk_entry(e.get("name") or "Yayın", grup, u))
            url_tara(metin, False)
            for coz in _gizli_katman(v, anahtarlar):
                url_tara(coz, True)
    gizli_say = 0
    gor = {e.get("url") for e in kanal}
    for u, gz in havuz.items():
        if u in gor:
            continue
        gor.add(u)
        if gz:
            gizli_say += 1
        kanal.append(mk_entry(u.rsplit("/", 1)[-1][:44] or "Yayın",
                              "APK | " + apk_ad + (" | Gizli" if gz else " | Uygulama"), u))
    if kanal:
        log("  ✔ APK-derin: %d yayın (%d gizli-katmandan çözüldü)"
            % (len(kanal), gizli_say))
    else:
        # v119t: İnat-BOX-tipi nativ-API dürüst-tespit — JNI-sabitleri-.so-stringlerinde
        _imza = ("baseUrl_playHost", "baseUrl_playSH", "dataTypeLiveUrl",
                 "baseUrl_ChannelName", "dataTypeXLive")
        _bul = set()
        for _n in soler[:8]:
            try:
                _v = zf.read(_n)
            except Exception:
                continue
            for _s in _ascii_stringler(_v):
                for _im in _imza:
                    if _im in _s and len(_s) < 90:
                        _bul.add(_im)
        if _bul:
            log("  🔒 nativ-şifreli-API-tespit (JNI: %s) — yayın-URLleri-sunucu-tarafında-üretiliyor, "
                "APK-içinde-gömülü-değil (İnat-BOX-tipi). Kanallar site-listelerinden+taramadan-gelir"
                % ", ".join(sorted(_bul)[:3]))
    return kanal[:limit]


def nuvio_manifest_mu(body):
    """Nuvio sağlayıcı-manifesti (scrapers/addons): CİHAZ-ÜZERİ KOD paketidir
    — statik yayın listesi İÇERMEZ (akışlar JS çalıştırılarak çözülür).
    Dürüst-hızlı sonuç döner: sonsuz bekleme/yanlış-şikayet olmaz."""
    try:
        d = json.loads(decode(body))
    except Exception:
        return False
    if not isinstance(d, dict):
        return False
    for anahtar in ("scrapers", "addons"):
        l = d.get(anahtar)
        if isinstance(l, list) and l:
            return True
    return False


def fetch_bytes(opener, url, timeout):
    st, hd, body = fetch(opener, url, timeout=timeout)
    return body or b""


# --------------------------------------------------- ajan: proxy-hop zinciri
# Direkt erişim engellenen siteler (IP kısıtı / WAF) için anahtar-siz açık
# geçitler. Sıra önemli: test edilmiş güvenilir olan önce.
PROXY_HOP = [
    lambda u: "https://api.allorigins.win/raw?url=" + quote(u, safe=""),
    lambda u: "https://api.allorigins.win/get?url=" + quote(u, safe=""),
    lambda u: "https://api.codetabs.com/v1/proxy?quest=" + quote(u, safe=""),
]


def _anlamli_json(d):
    """Boş/hata yanıtlarını ({'metas':[]}, {'error':'...'}) ayıklar."""
    atla = ("error", "status", "message", "hata")
    for k, v in d.items():
        if str(k).lower() in atla:
            continue
        if isinstance(v, list) and v:
            return True
        if isinstance(v, str) and v.strip():
            return True
        if isinstance(v, dict) and v:
            return True
    return False


def fetch_json_hops(opener, url, timeout, hop_durum=None):
    """DİREKT HER ZAMAN ÖNCE (sağlıklı siteyi asla yavaşlatmaz); direkt
    başarısızsa proxy zinciri: bilinen-iyi proxy öne, sonra diğerleri,
    sonda direkt'e bir tekrar. ANLAMLI yanıt kazanan proxy 'tercih edilen
    fallback' olarak hatırlanır (bir sonraki direkt-fail'de ilk denenir).
    Boş/hata yanıtları ({'metas':[]}, {'error':...}) 'son çare' olur.
    {'contents': '<json>'} sarmalayıcıları otomatik açılır."""
    bilinen = hop_durum.get("hop") if hop_durum else None
    denemeler = [None]
    if bilinen is not None:
        denemeler.append(bilinen)
    denemeler += [h for h in (0, 1, 2) if h != bilinen]
    denemeler.append(None)  # direkt'e ikinci şans (tek seferlik ağ titremesi)
    son_care = None
    for h in denemeler:
        u = url if h is None else PROXY_HOP[h](url)
        try:
            st, hd, body = fetch(opener, u, timeout=min(timeout + 10, 30))
            if not body:
                continue
            d = json.loads(decode(body))
            if isinstance(d, dict) and isinstance(d.get("contents"), str) \
                    and len(d) <= 3:
                try:
                    ic = json.loads(d["contents"])
                    if isinstance(ic, dict):
                        d = ic
                except Exception:
                    pass
            if not isinstance(d, dict):
                continue
            if _anlamli_json(d):
                if hop_durum is not None:
                    if h is not None and hop_durum.get("hop") != h:
                        hop_durum["hop"] = h
                        if not hop_durum.get("uyarildi"):
                            hop_durum["uyarildi"] = True
                            if callable(hop_durum.get("log")):
                                try:
                                    hop_durum["log"]("… direkt erişim engelli"
                                                     " → proxy-hop devrede")
                                except Exception:
                                    pass
                    elif h is None:
                        hop_durum["hop"] = None  # direkt düzeldi — pin temizle
                return d
            if son_care is None:
                son_care = d
        except Exception:
            continue
    return son_care


# --------------------------------------------------- ajan: Xtream (URL-kimlikli)
def xtream_url_kimlik(site):
    """get.php/player_api linkinde gömülü username/password'ı ayıklar."""
    try:
        q = urlparse(site).query
        p = dict(x.split("=", 1) for x in q.split("&") if "=" in x)
        u = p.get("username") or p.get("user")
        s = p.get("password") or p.get("pass") or p.get("pw")
        if u and s:
            return u, s
    except Exception:
        pass
    return None, None


# ----------------------------------------------------- strateji 0b: mHub v2

def mhub_manifest_mu(body):
    try:
        d = json.loads(decode(body))
    except Exception:
        return None
    if not isinstance(d, dict) or not d.get("id"):
        return None
    if isinstance(d.get("addons"), list) and d["addons"]:
        return {"repo": d}
    if isinstance(d.get("catalogs"), list) or \
            any("catalog" in str(x) for x in (d.get("resources") or [])):
        return {"addon": d}
    return None


def try_mhub(site, opener, timeout, log, limit=1000, sayfa_limit=15):
    """mHub Addon Protocol v2: depo → addon → katalog (nextCursor) → resolve."""
    p = urlparse(site if "://" in site else "http://" + site)
    kok = f"{p.scheme or 'http'}://{p.netloc}/"
    st, hd, body = fetch(opener, kok + "mhub-addon.json", timeout=timeout)
    mf = mhub_manifest_mu(body)
    if not mf:
        return []
    gorulen, cikti = set(), []
    cozulen = 0
    if "repo" in mf:
        log(f"  ✓ mHub manifesti: depo — {mf['repo'].get('name') or mf['repo'].get('id')}")
        addonlar = []
        for a in mf["repo"].get("addons") or []:
            if a.get("enabled") is False:
                continue
            u = a.get("url") or ""
            addonlar.append(urljoin(kok, u))
        if not addonlar:
            return []
    else:
        log(f"  ✓ mHub manifesti: addon — {mf['addon'].get('name') or mf['addon'].get('id')}")
        addonlar = [kok]
    for adres in addonlar:
        if cozulen >= limit:
            break
        abase = adres if adres.endswith("/") else adres + "/"
        st, hd, body = fetch(opener, abase + "mhub-addon.json", timeout=timeout)
        amf = mhub_manifest_mu(body)
        if not amf or "addon" not in amf or not (amf["addon"].get("catalogs") or []):
            continue
        ad = str(amf["addon"].get("name") or amf["addon"].get("id") or "mHub")
        log(f"  ✓ mHub addon: {ad} → {len(amf['addon']['catalogs'])} katalog")
        for c in amf["addon"]["catalogs"]:
            if cozulen >= limit:
                break
            if any(x.get("isRequired") for x in (c.get("extra") or [])):
                continue
            tur = c.get("type") or "video"
            cat = abase + f"catalog/{quote(tur)}/{c.get('id')}.json"
            metalar, imle, onceki, sayfa = [], None, None, 0
            while True:
                cu = cat + (("&" if "?" in cat else "?") + "cursor=" + quote(str(imle)) if imle else "")
                st, hd, body = fetch(opener, cu, timeout=timeout)
                try:
                    d = json.loads(decode(body))
                except Exception:
                    break
                items = d.get("items") or []
                if not items:
                    break
                metalar.extend(items)
                onceki, imle, sayfa = imle, str(d.get("nextCursor")) if d.get("nextCursor") else None, sayfa + 1
                if sayfa == 1:
                    log(f'  ✓ Katalog "{c.get("name") or c.get("id")}" → {len(items)} öğe (sayfa 1)')
                if not imle or imle == onceki or sayfa >= sayfa_limit or len(metalar) >= limit:
                    break
            if sayfa > 1:
                log(f"  → {sayfa} sayfa gezildi (nextCursor), toplam {len(metalar)} öğe")
            for it in metalar:
                if cozulen >= limit:
                    break
                kanal_ad = str(it.get("name") or it.get("id") or "Kanal")
                akis = None
                for s in it.get("sources") or []:
                    u = s.get("url") if isinstance(s, dict) else None
                    if isinstance(u, str) and re.match(r"^(https?|rtmp|rtsp)://", u, re.I):
                        akis = u
                        break
                if not akis and isinstance(it.get("url"), str):
                    st, hd, body = fetch(opener, abase + "resolve?url=" + quote(it["url"], safe=""),
                                         timeout=timeout)
                    cozulen += 1
                    if cozulen % 150 == 0:
                        log(f"  … {cozulen}/{limit} stream çözüldü")
                    try:
                        rd = json.loads(decode(body))
                        if isinstance(rd.get("url"), str):
                            akis = rd["url"]
                    except Exception:
                        pass
                if not akis or not re.match(r"^(https?|rtmp|rtsp)://", akis, re.I) or akis in gorulen:
                    continue
                gorulen.add(akis)
                etiket = (it.get("tags") or [""])[0] if it.get("tags") else ""
                grup = f"{ad} | {etiket}" if etiket else ad
                tvg = ((it.get("ids") or {}).get("tvg")) or kanal_ad
                cikti.append(mk_entry(kanal_ad, grup, akis, tvg))
        if cikti:
            log(f"  ✔ {len(cikti)} yayın hazır")
    return cikti


# ------------------------------------------------------------- strateji 1: M3U

def try_direct_m3u(base, opener, timeout, log):
    o = origin_of(base)
    candidates = [base.rstrip("/"), o + "/"]
    for p in M3U_PATHS:
        candidates.append(o + p)
    seen, ordered = set(), []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            ordered.append(c)
    for url in ordered:
        st, hd, body = fetch(opener, url, timeout=timeout)
        text = decode(body)
        if st == 200 and looks_m3u(text, hget(hd, "Content-Type")):
            meta, ent = parse_m3u(text)
            if ent:
                log(f"  ✓ Doğrudan M3U bulundu: {url} → {len(ent)} yayın")
                return meta, ent, url
    return None, None, None


# --------------------------------------------------------- strateji 2: Xtream

def try_xtream(base, user, password, opener, timeout):
    o = origin_of(base)
    api = f"{o}/player_api.php?username={quote(user or '')}&password={quote(password or '')}"
    st, hd, body = fetch(opener, api, timeout=timeout)
    try:
        d = json.loads(decode(body))
    except Exception:
        return None
    if not str(d.get("user_info", {}).get("auth", "0")).lower() in ("1", "true"):
        return None
    cats = {}
    st, hd, body = fetch(opener, api + "&action=get_live_categories", timeout=timeout)
    try:
        for c in json.loads(decode(body)):
            cats[str(c.get("category_id"))] = c.get("category_name", "")
    except Exception:
        pass
    entries = []
    st, hd, body = fetch(opener, api + "&action=get_live_streams", timeout=timeout)
    try:
        streams = json.loads(decode(body))
    except Exception:
        streams = []
    for s in streams if isinstance(streams, list) else []:
        name = s.get("name", "Kanal")
        grp = cats.get(str(s.get("category_id")), "")
        sid = s.get("stream_id")
        if not sid:
            continue
        url = f"{o}/live/{quote(user)}/{quote(password)}/{sid}.m3u8"
        entries.append(mk_entry(name, grp, url, tvg=s.get("name", name)))
    if entries:
        # HER ŞEY kuralı: panel canlı veriyorsa VOD bölümünü de ekle
        try:
            vent = xtream_vod_cek(base, user, password, opener, timeout)
            if vent:
                entries = entries + vent
        except Exception:
            pass
        return entries
    st, hd, body = fetch(opener, f"{o}/get.php?username={quote(user)}&password={quote(password)}"
                                 f"&type=m3u_plus&output=ts", timeout=timeout)
    text = decode(body)
    if looks_m3u(text, hget(hd, "Content-Type")):
        meta, ent = parse_m3u(text)
        if ent:
            return ent
    return None


def xtream_vod_cek(base, user, password, opener, timeout):
    """Xtream panelin VOD (get_vod_streams) bölümünü de çeker — 'her şey' kuralı."""
    o = origin_of(base)
    api = f"{o}/player_api.php?username={quote(user or '')}&password={quote(password or '')}"
    st, hd, body = fetch(opener, api + "&action=get_vod_streams", timeout=timeout)
    try:
        streams = json.loads(decode(body))
    except Exception:
        return []
    cats = {}
    st, hd, body = fetch(opener, api + "&action=get_vod_categories", timeout=timeout)
    try:
        for c in json.loads(decode(body)):
            cats[str(c.get("category_id"))] = c.get("category_name", "")
    except Exception:
        pass
    ent = []
    for s in streams if isinstance(streams, list) else []:
        sid = s.get("stream_id")
        if not sid:
            continue
        ad = s.get("name", "Film")
        uz = s.get("container_extension") or "mp4"
        url = f"{o}/movie/{quote(user)}/{quote(password)}/{sid}.{uz}"
        grp = cats.get(str(s.get("category_id")), "VOD")
        ent.append(mk_entry(ad, grp, url, tvg=ad))
    return ent


# -------------------------------------------------------- strateji 3: giriş

class FormParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.forms = []
        self.cur = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        tag = tag.lower()
        if tag == "form":
            self.cur = {"action": a.get("action") or "",
                        "method": (a.get("method") or "get").lower(),
                        "inputs": []}
            self.forms.append(self.cur)
        elif tag == "input" and self.cur is not None:
            self.cur["inputs"].append({"name": a.get("name") or "",
                                       "type": (a.get("type") or "text").lower(),
                                       "value": a.get("value") or ""})

    def handle_endtag(self, tag):
        if tag.lower() == "form":
            self.cur = None


def form_login_attempts(page, base_url, u, p):
    fp = FormParser()
    try:
        fp.feed(page)
    except Exception:
        return []
    out = []
    for f in fp.forms:
        if not any(i["type"] == "password" for i in f["inputs"]):
            continue
        data, uname, pasw = {}, None, None
        for i in f["inputs"]:
            nm = i["name"].lower()
            if i["type"] == "password":
                pasw = i["name"]
            elif i["type"] in ("submit", "button", "hidden", "checkbox", "radio"):
                if i["name"]:
                    data[i["name"]] = i["value"]
            elif (i["type"] == "email" or "mail" in nm or "user" in nm or
                  "kullan" in nm or nm in ("u", "username", "login", "nick", "adi")):
                if uname is None:
                    uname = i["name"]
            elif i["name"]:
                data[i["name"]] = i["value"]
        if pasw and uname:
            data[uname] = u
            data[pasw] = p
            action = urljoin(base_url, f["action"] or base_url)
            if f["method"] == "get":
                out.append((action + ("&" if "?" in action else "?") + urlencode(data),
                            "get", None))
            else:
                out.append((action, "form", urlencode(data)))
    return out


def try_login(opener, origin, u, p, timeout, log):
    """Oturum açmayı dener. Başarılıysa True döner."""
    st0, _, b0 = fetch(opener, origin + "/", timeout=timeout)
    page0 = decode(b0)
    if not (st0 == 200 and PASS_RE.search(page0.lower())):
        return True  # giriş sayfası yok; taramaya devam
    attempts = []
    for path in LOGIN_PATHS:
        attempts.append((origin + path, "json", {"u": u, "p": p}))
        attempts.append((origin + path, "json", {"username": u, "password": p}))
        attempts.append((origin + path, "form", {"u": u, "p": p}))
        attempts.append((origin + path, "form", {"username": u, "password": p}))
    for action, kind, payload in form_login_attempts(page0, origin + "/", u, p):
        attempts.append((action, kind, payload))
    logged = False
    for action, kind, payload in attempts:
        if kind == "json":
            data = json.dumps(payload).encode()
            hdrs = {"Content-Type": "application/json"}
        elif kind == "get":
            data, hdrs = None, {}
        else:
            data = payload.encode()
            hdrs = {"Content-Type": "application/x-www-form-urlencoded"}
        st, hd, body = fetch(opener, action, data=data, headers=hdrs, timeout=timeout)
        if st == 0:
            continue
        okflag = st in (301, 302, 303)
        try:
            d = json.loads(decode(body))
            if isinstance(d, dict):
                okflag = okflag or bool(d.get("ok")) or bool(d.get("success")) \
                    or bool(d.get("token")) or bool(d.get("redirect"))
        except Exception:
            pass
        if not okflag:
            continue
        st2, _, b2 = fetch(opener, origin + "/", timeout=timeout)
        page2 = decode(b2)
        if st2 == 200 and not PASS_RE.search(page2.lower()):
            logged = True
            log(f"  ✓ Otomatik giriş başarılı: {action} ({kind})")
            break
    if not logged:
        log("  ✗ Otomatik giriş denemeleri başarısız; anonim tarama deneniyor")
    return logged


# --------------------------------------------------------- strateji 4: tarama

def collect_links(base, html_text):
    base_p = urlparse(base)
    out, seen = [], set()
    for m in HREF_RE.finditer(html_text):
        href = unescape(m.group(1)).strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:", "data:")):
            continue
        url = urljoin(base, href).split("#")[0]
        p = urlparse(url)
        if p.scheme not in ("http", "https") or p.netloc != base_p.netloc:
            continue
        path = p.path or "/"
        low = path.lower()
        if low.endswith(SKIP_EXT) or low.rstrip("/") == "":
            continue
        if SKIP_WORDS.search(low):
            continue
        segs = [s for s in low.split("/") if s]
        if not (CHAN_HINT.search(low) or len(segs) >= 2):
            continue
        if url.rstrip("/") == base.rstrip("/"):
            continue
        if url not in seen:
            seen.add(url)
            out.append(url)
    return out


def extract_streams(text, page_url):
    text = text.replace("\\/", "/")
    found = [m.group(0).replace("&amp;", "&") for m in STREAM_RE.finditer(text)]
    found += [m.group(0).replace("&amp;", "&") for m in AKIS_RE.finditer(text)]
    found += [urljoin(page_url, m.group(1)) for m in REL_STREAM_RE.finditer(text)]

    def rank(u):
        low = u.lower()
        if low.startswith(("rtmp", "rtsp", "udp", "rtp", "mms")):
            return 1
        for i, k in enumerate(("m3u8", "mpd", "ts", "mp4")):
            if f".{k}" in low:
                return i
        return 9

    uniq, seen = [], set()
    for u in sorted(found, key=rank):
        if u not in seen:
            seen.add(u)
            uniq.append(u)
    return uniq


def page_name(html_text, page_url):
    m = TITLE_RE.search(html_text)
    name = ""
    if m:
        name = unescape(m.group(1)).strip()
        for sep in (" | ", " – ", " — ", " - "):
            if sep in name:
                name = name.split(sep)[0].strip()
                break
    if not name:
        segs = [s for s in urlparse(page_url).path.split("/") if s]
        name = segs[-1] if segs else urlparse(page_url).netloc
    return re.sub(r"\s+", " ", name)


def crawl_site(base, opener, timeout, max_pages, workers, log):
    st, hd, body = fetch(opener, base, timeout=timeout)
    page = decode(body)
    entries = []
    inline = extract_streams(page, base)
    links = collect_links(base, page)
    if inline and len(inline) >= 3 and not links:
        nm = page_name(page, base)
        for u in inline[:100]:
            entries.append(mk_entry(nm, "", u))
        return entries
    if not links:
        emb = extract_embeds(page, base)
        if emb:
            nm = page_name(page, base)
            for i2, u2 in enumerate(emb, 1):
                ad2 = nm if len(emb) == 1 else f"{nm} {i2}"
                entries.append(mk_entry(ad2, "", u2, embed=True))
            log(f"  ✓ {len(emb)} gömülü oynatıcı bulundu (tarayıcıda oynar)")
        return entries
    log(f"  → {len(links)} kanal sayfası bulundu; player sayfaları otomatik geziliyor…")
    to_crawl = links[:max_pages]
    results = {}

    def work(u):
        s, _, b = fetch(opener, u, timeout=timeout)
        if s != 200 or not b:
            return (u, [], "", False)
        t = decode(b)
        akis = extract_streams(t, u)[:1]
        if akis:
            return (u, akis, page_name(t, u), False)
        emb = extract_embeds(t, u)
        if emb:
            return (u, emb[:1], page_name(t, u), True)
        return (u, [], "", False)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(work, u): u for u in to_crawl}
        done_n = 0
        for fut in as_completed(futs):
            done_n += 1
            if done_n % 25 == 0:
                log(f"  … {done_n}/{len(to_crawl)} sayfa tarandı")
            try:
                u, streams, nm, emb_bayrak = fut.result()
            except Exception:
                continue
            if streams:
                results[u] = (streams[0], nm, emb_bayrak)
    for u in to_crawl:
        if u in results:
            url, nm, emb_bayrak = results[u]
            entries.append(mk_entry(nm, "", url, embed=emb_bayrak))
    if not entries:
        emb = extract_embeds(page, base)
        if emb:
            nm = page_name(page, base)
            for i2, u2 in enumerate(emb, 1):
                ad2 = nm if len(emb) == 1 else f"{nm} {i2}"
                entries.append(mk_entry(ad2, "", u2, embed=True))
            log(f"  ✓ alt sayfalarda yayın yok; ana sayfada {len(emb)} gömülü oynatıcı alındı")
    return entries


# ---------------------------------------------------------------- orkestrasyon

def json_playlist_ayristir(d):
    """JSON playlist → entry listesi. Desteklenen biçimler:
    • kendi şemamız: {"kanallar":[{ad,grup,url,…}]} (hepsi.json dahil)
    • IPTV-JSON: {"channels"/"items"/"streams"/"data"/"list"/"entries":[…]}
    • Xtream-benzeri bölümler: {"live"/"movie"/"series"/"movies"/"tv":[…]}
    • iç-içe bir seviye: {"data":{"channels":[…]}}
    • üst-seviye dizi: [{name|title|ad|channel, url|src|stream|stream_url|…}]"""
    kay = None
    if isinstance(d, list):
        kay = d
    elif isinstance(d, dict):
        for an in ("kanallar", "channels", "items", "streams", "data", "list",
                   "entries", "canallar", "live", "tv", "movie", "movies",
                   "series", "playlist"):
            v = d.get(an)
            if isinstance(v, dict):
                for an2 in ("channels", "items", "kanallar", "list", "streams",
                            "live", "tv", "movie", "series"):
                    if isinstance(v.get(an2), list):
                        kay = v[an2]
                        break
            elif isinstance(v, list):
                kay = v
            if kay is not None:
                break
        if kay is None:
            # derin tarama: dict içindeki İLK büyük liste (esnek şema)
            for v in d.values():
                if isinstance(v, list) and v and isinstance(v[0], dict) \
                        and any(isinstance(x.get("url") or x.get("src") or "", str)
                                and (x.get("url") or x.get("src")).startswith("http")
                                for x in v[:5] if isinstance(x, dict)):
                    kay = v
                    break
        if kay is None:
            return []
    else:
        return []
    ent = []
    for x in kay:
        if not isinstance(x, dict):
            continue
        url = x.get("url") or x.get("src") or x.get("stream") or x.get("link") \
            or x.get("file") or x.get("stream_url") or x.get("direct_url") or ""
        if isinstance(url, list):
            url = next((u for u in url if isinstance(u, str)
                        and u.startswith("http")), "")
        if not isinstance(url, str) or not url.startswith("http"):
            continue
        ad = (x.get("name") or x.get("title") or x.get("ad") or x.get("kanal")
              or x.get("channel") or "Kanal")
        g = (x.get("group") or x.get("group_title") or x.get("grup")
             or x.get("category") or x.get("kategori") or x.get("genre")
             or "JSON")
        tvg = x.get("tvg") or x.get("tvg-id") or ""
        e = {"name": str(ad), "group": str(g), "tvg": str(tvg), "url": url}
        lg = x.get("logo") or x.get("tvg-logo") or x.get("icon")
        if isinstance(lg, str) and lg.startswith("http"):
            e["logo"] = lg
        ent.append(e)
    return ent


def _m3u_metin_ayristir(metin):
    """#EXTM3U metni → entry listesi (JSON içinde gömülü playlist için)."""
    ent, bek = [], None
    for s in metin.splitlines():
        s = s.strip()
        if s.startswith("#EXTINF"):
            ad = s[s.rfind(",") + 1:] or "Kanal"
            g = ""
            m = re.search(r'group-title="([^"]*)"', s)
            if m:
                g = m.group(1)
            bek = {"name": ad, "group": g or "JSON", "tvg": "", "url": ""}
        elif s and not s.startswith("#") and bek:
            bek["url"] = s
            ent.append(bek)
            bek = None
    return ent


def try_json_playlist(site, opener, timeout, log):
    """JSON-format kaynak: .json uçlarını playlist olarak okur (girdi-desteği)."""
    try:
        bayt = fetch_bytes(opener, site, timeout)
    except Exception:
        return []
    if not bayt:
        return []
    bas = bayt[:64].lstrip()
    if not (bas.startswith(b"{") or bas.startswith(b"[")):
        return []
    try:
        d = json.loads(bayt.decode("utf-8", "replace"))
    except Exception:
        return []
    ent = json_playlist_ayristir(d)
    if not ent and isinstance(d, dict):
        # m3u-içinde-JSON: string alanlarda gömülü #EXTM3U ara
        for v in d.values():
            if isinstance(v, str) and "#EXTM3U" in v:
                ent = _m3u_metin_ayristir(v)
                if ent:
                    log("  ✓ JSON içinde gömülü M3U → %d yayın" % len(ent))
                    return ent
    if ent:
        log("  ✓ JSON playlist → %d yayın (kanallar/channels şeması)" % len(ent))
    return ent


class Tarayici:
    def __init__(self, siteler, user="", password="", cikti_klasor=CIKTI_KLASOR,
                 timeout=12, max_pages=350, workers=12, log_fn=print,
                 max_sn=None, neden_kutu=None):
        self.siteler = [s.strip() for s in siteler if s and s.strip()]
        self.user = user or ""
        self.password = password or ""
        self.cikti_klasor = cikti_klasor
        self.timeout = timeout
        self.max_pages = max_pages
        self.workers = workers
        self.log_fn = log_fn or (lambda m: None)
        self.max_sn = max_sn
        self._derinlik = 0
        self.son_neden = ""
        self.neden_kutu = neden_kutu if isinstance(neden_kutu, list) else None
        self.entries = []
        self.rapor = []
        self.dosya_m3u = None
        self.dosya_txt = None

    def log(self, msg):
        try:
            self.log_fn(msg)
        except Exception:
            pass

    def _neden_koy(self, t):
        """son_neden'i ayarla ve (bütçe-kill'e karşı) CANLI olarak dış-kutuya yaz."""
        self.son_neden = t or ""
        if self.neden_kutu is not None:
            try:
                self.neden_kutu[:] = [self.son_neden]
            except Exception:
                pass

    def site_tara(self, site):
        opener = make_opener()
        o = origin_of(site)
        # 0a) APK paketi — İÇİNDEN yayın-ayarları hasat edilir
        if site.lower().split("?")[0].rstrip("/").endswith(".apk"):
            try:
                ent = try_apk(site, opener, self.timeout, self.log)
                if ent:
                    return ent, "APK paketi (içinden yayın-çekimi)"
                self.log("  … APK içinde yayın-ayarı bulunamadı")
                self._neden_koy("APK içinde yayın-listesi yok (paket-gömülü değil ya da sunucudan çekiyor)")
            except Exception as e:
                self.log(f"  … APK hatası: {e}")
        # 0) Stremio eklenti manifesti
        stab = stremio_tabani(site)
        if stab:
            kutu = ["Stremio addon'u taranıyor: %s" % stab[:60]]
            try:
                ent = try_stremio(stab, opener, self.timeout, self.log,
                                  max_sn=self.max_sn, neden=kutu)
            except Exception:
                ent = []
                kutu[:] = ["Stremio addon'una erişilemedi (ağ hatası / bot-engeli)"]
            if ent:
                return ent, "Stremio eklenti (manifest)"
            if kutu:
                self._neden_koy(kutu[-1])
            if site.lower().rstrip("/").endswith(".json"):
                # v114: Nuvio-SKRAPER-paketi (id-siz manifest.json: scrapers/
                # addons-anahtarlı) → addon-manifestler+scraper-kaynak-taraması.
                # Önceki-davranış: erken-return bu-paketi HİÇ-açmıyordu.
                try:
                    if nuvio_manifest_mu(fetch_bytes(opener, site, self.timeout)):
                        self.log("  🧩 Nuvio-scraper-paketi tespit edildi — açılıyor…")
                        ent = try_nuvio_paket(site, self, opener, self.timeout,
                                              self.log)
                        if ent:
                            return ent, "Nuvio paketi (addon+scraper-tarama)"
                        self.log("  … Nuvio-paketi yayın-vermedi (scraper gizli-API)")
                except Exception:
                    pass
                # manifest-URL: HTML-site-yöntemleri (crawl) JSON'u tarayamaz —
                # bütçeyi-yakmadan dürüst-sonuç:
                self.log("  ✗ Stremio addon'u yayın-vermedi — manifest-URL, "
                         "standart-site-taraması atlandı")
                return [], "Stremio eklenti (yayın-yok)"
            self.log("  … Stremio zinciri sonuç vermedi; standart yöntemler deneniyor")
        # 0c) Cloudstream repo → eklenti JS'lerinden kaynak-siteler → TARAMA
        if self._derinlik == 0 and "repo.json" in site.lower():
            try:
                if cloudstream_repo_mu(fetch_bytes(opener, site, self.timeout)):
                    ent = try_cloudstream_repo(site, self, opener, self.timeout,
                                               self.log)
                    if ent:
                        return ent, "Cloudstream repo (eklenti→site-tarama)"
                    self.log("  … Cloudstream eklentilerinden kaynak-site çıkmadı")
                    self._neden_koy("Cloudstream eklentilerinden kaynak-site çıkarılamadı")
                    return [], "Cloudstream repo (yayın yok)"
            except Exception:
                pass
        # 0c2) Nuvio paketi → addon-manifestler + scraper JS kaynak-siteleri
        if self._derinlik == 0:
            try:
                if nuvio_manifest_mu(fetch_bytes(opener, site, self.timeout)):
                    ent = try_nuvio_paket(site, self, opener, self.timeout,
                                          self.log)
                    if ent:
                        return ent, "Nuvio paketi (addon+scraper-tarama)"
                    self.log("  … Nuvio paketinden yayın çıkmadı (scraper "
                             "gizli-API'li olabilir)")
                    self._neden_koy("Nuvio scraper'ları gizli-API (statik-çıkaramıyor) ya da boş")
                    return [], "Nuvio paketi (yayın yok)"
            except Exception:
                pass
        # 0d) Xtream panel — URL'de gömülü kimlik (kullanıcının eklediği panel linki)
        xu, xs = xtream_url_kimlik(site)
        if xu and xs:
            try:
                ent = try_xtream(site, xu, xs, opener, self.timeout)
                if ent:
                    return ent, "Xtream panel (URL kimlikli) — canlı+VOD"
                self.log("  … URL kimlikli Xtream yanıt vermedi")
            except Exception as e:
                self.log(f"  … Xtream ajan hatası: {e}")
        ent = try_mhub(site, opener, self.timeout, self.log)
        if ent:
            return ent, "mHub eklenti (manifest)"
        # 1a) JSON playlist (kendi şemamız / IPTV-JSON / üst-seviye dizi)
        try:
            ent = try_json_playlist(site, opener, self.timeout, self.log)
            if ent:
                return ent, "JSON playlist"
        except Exception:
            pass
        # 1) doğrudan M3U
        meta, ent, url = try_direct_m3u(site, opener, self.timeout, self.log)
        if ent:
            return ent, "Doğrudan M3U listesi"
        # 2) Xtream API
        if self.user:
            ent = try_xtream(site, self.user, self.password, opener, self.timeout)
            if ent:
                self.log(f"  ✓ Xtream API yanıt verdi → {len(ent)} yayın")
                return ent, "Xtream API"
            # 3) otomatik giriş + tarama
            if try_login(opener, o, self.user, self.password, self.timeout, self.log):
                ent = crawl_site(o, opener, self.timeout, self.max_pages,
                                 self.workers, self.log)
                if ent:
                    return ent, "Giriş + otomatik tarama"
        # 4) anonim tarama
        ent = crawl_site(o, opener, self.timeout, self.max_pages, self.workers, self.log)
        if ent:
            return ent, "Anonim otomatik tarama"
        # v115: WAF-geçiş-fallback — tüm-yöntemler-0 → tarayıcı-merdiveni
        try:
            import waf_fetcher as _wf
            _we = _wf.site_tara(site, self.log, butce_sn=70, max_sayfa=24)
            if _we:
                return _we, "WAF-geçiş (tarayıcı-merdiveni)"
            if _wf.pw_var_mi() or _wf.uc_var_mi():
                _we = _wf.browser_tara(site, self.log, butce_sn=110, max_sayfa=16)
                if _we:
                    return _we, "WAF-geçiş (gerçek-Chrome)"
        except Exception as _wex:
            self.log("  🧱 WAF-merdiveni atlandı: %s" % type(_wex).__name__)
        if not self.son_neden:
            # v119v: DÜRÜST-ölüm-mesajı — durum-koduna-göre (404-yol-ölü ≠ engel)
            try:
                _st, _hd, _bd = fetch(opener, site, timeout=20)
                _bl = (_bd or b"")[:4000].lower()
                if _st == 404:
                    self._neden_koy("☐ yol/repo-ölü (HTTP-404) — kaynağı-Sil'e-bas ya da doğru-linki-yapıştır")
                elif _st == 401:
                    self._neden_koy("🔑 kimlik-ölü (HTTP-401 kullanıcı/şifre-hatalı) — bu-kaynağı-Sil")
                elif _st == 403 and (b"just a moment" in _bl or b"challenge" in _bl):
                    self._neden_koy("🛡 Cloudflare-interactive-engeli (headless-çözülemez — gerçek-tarayıcıda-açılır; her-tur-dener)")
                elif _st == 403:
                    self._neden_koy("🛡 403-erişim-engeli (WAF/IP) — merdiven-her-tur-yeniden-dener")
                else:
                    self._neden_koy("🛡 WAF-CAPTCHA: site-bot-isteklerini-kapattı "
                                    "(sizin-tarayıcınızda-açılır — bot-dünyadan-"
                                    "engelli; infra-her-tur-yeniden-dener)")
            except Exception:
                self._neden_koy("🛡 WAF-CAPTCHA: site-bot-isteklerini-kapattı "
                                "(sizin-tarayıcınızda-açılır — bot-dünyadan-"
                                "engelli; infra-her-tur-yeniden-dener)")
        return [], ""

    def tara(self):
        tumu, rapor = [], []
        tek_site = len(self.siteler) == 1
        for i, site in enumerate(self.siteler, 1):
            if not urlparse(site).scheme:
                site = "http://" + site
            self.log(f"[{i}/{len(self.siteler)}] {site} taranıyor…")
            self._neden_koy("")
            try:
                entries, yontem = self.site_tara(site)
            except Exception as e:
                entries, yontem = [], ""
                if not self.son_neden:
                    self._neden_koy("erişim/tarama hatası: %s — sunucu bot-isteklerini "
                                    "engelliyor ya da bağlantı ölü" % str(e)[:70])
                self.log(f"  ✗ Hata: {e}")
            if entries and not tek_site:
                host = urlparse(site).netloc
                for e in entries:
                    e["group"] = f"{host} | {e['group']}" if e["group"] else host
                    e["extinf"] = re.sub(r'group-title="[^"]*"',
                                         f'group-title="{e["group"]}"', e["extinf"])
            tumu.extend(entries)
            rapor.append({"site": site, "yontem": yontem or "bulunamadı", "neden": (self.son_neden or "")[:160],
                          "kanal": len(entries)})
            if entries:
                self.log(f"  ✔ {len(entries)} yayın eklendi (yöntem: {yontem})")
            else:
                self.log("  ✗ Yayın bulunamadı")
        seen, son = set(), []
        for e in tumu:
            if e["url"] in seen:
                continue
            seen.add(e["url"])
            son.append(e)
        self.entries = son
        self.rapor = rapor
        if son:
            self.dosyalari_yaz()
        return son, rapor

    def dosyalari_yaz(self):
        os.makedirs(self.cikti_klasor, exist_ok=True)
        self.dosya_m3u = os.path.join(self.cikti_klasor, "yayinlar.m3u")
        self.dosya_txt = os.path.join(self.cikti_klasor, "yayinlar.txt")
        self.dosya_json = os.path.join(self.cikti_klasor, "yayinlar.json")
        with open(self.dosya_m3u, "w", encoding="utf-8") as f:
            f.write("#EXTM3U\n")
            for e in self.entries:
                f.write(e["extinf"] + "\n" + e["url"] + "\n")
        gruplar = {}
        for e in self.entries:
            g = e["group"] or "Diğer"
            gruplar.setdefault(g, []).append(e)
        with open(self.dosya_txt, "w", encoding="utf-8-sig") as f:
            f.write(f"TOPLAM {len(self.entries)} YAYIN — {time.strftime('%d.%m.%Y %H:%M')}\n")
            f.write("=" * 60 + "\n\n")
            for g in sorted(gruplar, key=lambda x: (-len(gruplar[x]), x)):
                f.write(f"### {g} ({len(gruplar[g])} yayın)\n")
                for e in gruplar[g]:
                    nm = e["name"].replace("|", "/")
                    f.write(f"{nm}  |  {e['url']}\n")
                f.write("\n")
        with open(self.dosya_json, "w", encoding="utf-8") as f:
            json.dump({
                "olusturma": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "toplam": len(self.entries),
                "gruplar": {g: len(v) for g, v in gruplar.items()},
                "kaynaklar": self.rapor,
                "kanallar": [{"ad": e["name"], "grup": e["group"],
                              "tvg": e["tvg"], "url": e["url"]} for e in self.entries],
            }, f, ensure_ascii=False, indent=2)
        self.log(f"  💾 Kaydedildi: {self.dosya_m3u} + {self.dosya_txt} + {self.dosya_json}")


# ------------------------------------------------------------------ web arayüz

PAGE = r"""<!doctype html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Yayın Çekici</title><style>
*{box-sizing:border-box}body{margin:0;min-height:100dvh;background:radial-gradient(ellipse at 15% 0%,#2c2330 0,transparent 50%),radial-gradient(ellipse at 100% 100%,#1f2035 0,transparent 45%),#0a0b12;color:#f4f1ec;font-family:system-ui,'Segoe UI',Roboto,sans-serif;padding:28px 16px}
.wrap{width:min(100%,860px);margin:0 auto}
header{display:flex;gap:14px;align-items:center;margin-bottom:26px}
.logo{width:52px;height:52px;display:grid;place-items:center;background:linear-gradient(145deg,#f2d8ac,#ad7e4a);border-radius:15px;color:#20170f;font-size:22px;box-shadow:0 10px 34px #c08c4d33}
h1{font-size:26px;margin:0;letter-spacing:-.03em}
header p{margin:4px 0 0;color:#a9a6b0;font-size:13px}
.card{background:linear-gradient(145deg,rgba(30,30,41,.96),rgba(18,18,27,.98));border:1px solid rgba(232,203,163,.14);border-radius:18px;padding:24px;margin-bottom:18px;box-shadow:0 24px 70px #0008}
label{display:block;font-size:12px;font-weight:700;color:#d1cbd0;margin:0 0 7px}
textarea,input{font:inherit}
textarea{width:100%;padding:13px;background:#11121a;border:1px solid #ffffff17;border-radius:11px;color:#fff;outline:0;resize:vertical;font-size:13px;line-height:1.6}
textarea:focus,input:focus{border-color:#c5a36f;box-shadow:0 0 0 3px #d7b07b1a}
input{width:100%;padding:12px 13px;background:#11121a;border:1px solid #ffffff17;border-radius:11px;color:#fff;outline:0;font-size:14px}
.row{display:flex;gap:12px;margin-top:14px}.row>div{flex:1}
button{cursor:pointer;border:0;border-radius:11px;background:linear-gradient(110deg,#f0d6aa,#c69d69);color:#21170e;font-weight:800;font-size:14px;padding:14px 22px;margin-top:18px}
button:hover{filter:brightness(1.07)}button:disabled{opacity:.55;cursor:wait}
.stats{display:flex;gap:12px;margin-bottom:16px}
.stat{flex:1;background:#11121a;border:1px solid #ffffff12;border-radius:13px;padding:14px 16px}
.stat b{display:block;font-size:24px;color:#f4d9ac}.stat span{font-size:11px;color:#a9a6b0;font-weight:700;letter-spacing:.06em;text-transform:uppercase}
pre{background:#0c0d15;border:1px solid #ffffff10;border-radius:11px;padding:14px;font-size:12px;line-height:1.7;max-height:260px;overflow:auto;color:#bfb9c4;margin:0 0 14px;white-space:pre-wrap}
table{width:100%;border-collapse:collapse;font-size:13px;margin-bottom:16px}
th{text-align:left;color:#9d99a6;font-size:11px;text-transform:uppercase;letter-spacing:.08em;padding:8px 10px;border-bottom:1px solid #ffffff14}
td{padding:9px 10px;border-bottom:1px solid #ffffff0a}
td.ok{color:#a9d9bb;font-weight:700}
.dl{display:flex;gap:12px;flex-wrap:wrap}
.dl a{display:inline-block;text-decoration:none;font-weight:800;font-size:14px;padding:13px 22px;border-radius:11px}
.dl a.on{background:linear-gradient(110deg,#f0d6aa,#c69d69);color:#21170e}
.dl a.off{background:#1a1b26;color:#6f6c78;pointer-events:none;border:1px solid #ffffff10}
.badge{display:inline-block;background:#1c2436;color:#9fc0e8;font-size:11px;font-weight:700;padding:3px 9px;border-radius:20px}
</style></head><body><div class="wrap">
<header><div class="logo">▶</div><div><h1>Yayın Çekici</h1><p>Player açmadan tüm yayınları otomatik bulur · M3U + TXT üretir</p></div></header>
<section class="card">
 <label for="siteler">Site adresleri — her satıra bir site</label>
 <textarea id="siteler" rows="4" placeholder="http://92.5.19.59:1907
http://diger-panel.com"></textarea>
 <div class="row">
  <div><label for="u">Kullanıcı adı (giriş gerekiyorsa)</label><input id="u" autocomplete="off" placeholder="boş bırakılabilir"></div>
  <div><label for="p">Şifre</label><input id="p" type="password" autocomplete="off" placeholder="boş bırakılabilir"></div>
 </div>
 <button id="btn">Taramayı Başlat</button>
</section>
<section class="card" id="sonuc" style="display:none">
 <div class="stats">
  <div class="stat"><b id="sSite">0</b><span>Site</span></div>
  <div class="stat"><b id="sKanal">0</b><span>Yayın</span></div>
  <div class="stat"><b id="sGrup">0</b><span>Grup</span></div>
 </div>
 <table id="raporTab"><thead><tr><th>Site</th><th>Yöntem</th><th>Yayın</th></tr></thead><tbody></tbody></table>
 <pre id="log"></pre>
 <p id="botNot" style="font-size:12px;color:#9fc0e8;margin:0 0 12px"></p>
 <div class="dl">
  <a id="dlm3u" class="off" href="/indir/m3u" download="yayinlar.m3u">⬇ M3U İNDİR</a>
  <a id="dltxt" class="off" href="/indir/txt" download="yayinlar.txt">⬇ TXT İNDİR</a>
  <a id="dljson" class="off" href="/indir/json" download="yayinlar.json">⬇ JSON İNDİR</a>
 </div>
</section>
</div>
<script>
let timer=null,grupSay=0;
const $=id=>document.getElementById(id);
function esc(s){const d=document.createElement('div');d.textContent=s;return d.innerHTML}
async function poll(){
 try{
  const r=await fetch('/api/durum');const d=await r.json();
  if(d.calisiyor||d.log.length){$('sonuc').style.display='block'}
  $('log').textContent=d.log.join('\n');
  $('sSite').textContent=d.rapor.length;
  $('sKanal').textContent=d.toplam;
  let g=0;if(d.rapor.length&&d.bitti&&d.toplam>0){try{const t=await (await fetch('/indir/txt')).text();g=(t.match(/^### /gm)||[]).length}catch(e){}}
  $('sGrup').textContent=g;
  const tb=$('raporTab').querySelector('tbody');
  tb.innerHTML=d.rapor.map(r=>'<tr><td>'+esc(r.site)+'</td><td><span class="badge">'+esc(r.yontem)+'</span></td><td class="'+(r.kanal?'ok':'')+'">'+r.kanal+'</td></tr>').join('');
  const hazir=!d.calisiyor&&(d.toplam>0||(d.dosya&&d.dosya.kanal>0));
  $('dlm3u').className=hazir?'on':'off';$('dltxt').className=hazir?'on':'off';$('dljson').className=hazir?'on':'off';
  $('botNot').textContent=d.dosya&&d.dosya.kanal?('🤖 Son otomatik güncelleme: '+d.dosya.zaman+' — '+d.dosya.kanal+' kanal hazır (bot düzenli yeniler)'):'';
  $('btn').disabled=d.calisiyor;
  $('btn').textContent=d.calisiyor?'Taranıyor…':(d.bitti?'Tekrar Tara':'Taramayı Başlat');
 }catch(e){}
}
$('btn').onclick=async()=>{
 $('btn').disabled=true;$('btn').textContent='Taranıyor…';
 await fetch('/api/tara',{method:'POST',headers:{'content-type':'application/json'},
  body:JSON.stringify({siteler:$('siteler').value,u:$('u').value,p:$('p').value})});
 if(!timer)timer=setInterval(poll,1200);
};
timer=setInterval(poll,1200);poll();
</script></body></html>"""


# ------------------------------------------------ yeni nesil arayüzler + kumanda
from arayuz import APP_HTML, KUMANDA_HTML  # telefon uygulaması + kumanda sayfası

RELAY_KEY = "6703ebd9c619"
KUMANDA_KUYRUK = {"tv": [], "telefon": []}
KUMANDA_LOCK = threading.Lock()

MANIFEST = {
    "name": "Yayın Çekici",
    "short_name": "YayınÇekici",
    "start_url": "/",
    "display": "standalone",
    "background_color": "#0a0b12",
    "theme_color": "#0a0b12",
    "icons": [{"src": "/icons/icon-192.png", "sizes": "192x192",
               "type": "image/png", "purpose": "any"},
              {"src": "/icons/icon-512.png", "sizes": "512x512",
               "type": "image/png", "purpose": "any maskable"}],
}

SW_JS = """const CACHE='yc-v1';
const CEKIRDEK=['/','/kumanda','/manifest.webmanifest','/icons/icon-512.png'];
self.addEventListener('install',function(e){
 e.waitUntil(caches.open(CACHE).then(function(c){return c.addAll(CEKIRDEK)}).then(function(){return self.skipWaiting()}));
});
self.addEventListener('activate',function(e){
 e.waitUntil(caches.keys().then(function(k){
  return Promise.all(k.filter(function(x){return x!==CACHE}).map(function(x){return caches.delete(x)}))
 }).then(function(){return self.clients.claim()}));
});
self.addEventListener('fetch',function(e){
 var u=new URL(e.request.url);
 if(u.pathname.indexOf('/api/')===0||u.pathname.indexOf('/indir/')===0||u.pathname.indexOf('/relay/')===0)return;
 if(e.request.method!=='GET')return;
 e.respondWith(caches.match(e.request).then(function(h){
  return h||fetch(e.request).then(function(r){
   var k=r.clone();caches.open(CACHE).then(function(c){c.put(e.request,k)});return r;
  }).catch(function(){return caches.match('/')});
 }));
});
"""


# ------------------------------------------------ Xtream Codes API emülatörü
XTREAM_KULLANICI = "yayin"
XTREAM_SIFRE = "cekici6703"


def _json_kanallar():
    try:
        jp = os.path.join(CIKTI_KLASOR, "yayinlar.json")
        with open(jp, encoding="utf-8") as f:
            return json.load(f).get("kanallar", [])
    except Exception:
        return []


def _grup_map(kanallar):
    gruplar = sorted({(k.get("grup") or "Diğer") for k in kanallar})
    return gruplar, {g: str(i + 1) for i, g in enumerate(gruplar)}


def xtream_m3u_uret():
    """m3u_plus tarzı liste — DOĞRUDAN stream URL'leri (native oynatıcı için)."""
    kan = _json_kanallar()
    satir = ["#EXTM3U"]
    for k in kan:
        ad = (k.get("ad") or "Kanal").replace('"', "'")
        g = (k.get("grup") or "Diğer").replace('"', "'")
        tvg = k.get("tvg") or ""
        satir.append('#EXTINF:-1 tvg-id="%s" tvg-name="%s" tvg-logo="" '
                     'group-title="%s",%s' % (tvg, ad, g, ad))
        satir.append(k.get("url") or "")
    return ("\n".join(satir) + "\n").encode("utf-8")


def xtream_api_yanit(sorgu):
    kan = _json_kanallar()
    gruplar, gid = _grup_map(kan)
    kullanici = (sorgu.get("username") or [""])[0] or XTREAM_KULLANICI
    sifre = (sorgu.get("password") or [""])[0] or XTREAM_SIFRE
    aksiyon = (sorgu.get("action") or [""])[0]
    if aksiyon == "get_live_categories":
        return [{"category_id": gid[g], "category_name": g, "parent_id": 0}
                for g in gruplar]
    if aksiyon == "get_live_streams":
        cik = []
        for i, k in enumerate(kan):
            cik.append({
                "num": str(i + 1), "name": k.get("ad") or "",
                "stream_type": "live", "stream_id": str(i + 1),
                "stream_icon": "", "epg_channel_id": k.get("tvg") or "",
                "added": "0", "category_id": gid.get(k.get("grup") or "Diğer", "0"),
                "custom_sid": "", "tv_archive": 0,
                "direct_source": k.get("url") or "", "tv_archive_duration": 0,
            })
        return cik
    if aksiyon in ("get_vod_streams", "get_series", "get_series_categories",
                   "get_vod_categories", "get_subcategory_categories",
                   "get_simple_data_table", "get_short_epg", "get_epg"):
        if aksiyon.startswith("get_short_epg") or aksiyon == "get_epg":
            return {"epg_listings": []}
        return []
    return {
        "user_info": {
            "username": kullanici, "password": sifre, "message": "",
            "auth": 1, "status": "Active", "exp_date": None,
            "is_trial": "0", "active_conns": "0", "created_at": "0",
            "max_connections": "25",
            "allowed_output_formats": ["m3u8", "ts"],
        },
        "server_info": {
            "url": "raw.githubusercontent.com", "port": "443",
            "https_port": "443", "server_protocol": "https",
            "rtmp_port": "0", "timezone": "Europe/Istanbul",
            "timestamp_now": int(time.time()), "time_offset": "0",
        },
    }


class Durum:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.calisiyor = False
        self.bitti = False
        self.loglar = []
        self.rapor = []
        self.toplam = 0
        self.hata = ""

    def log_ekle(self, msg):
        with self.lock:
            self.loglar.append(str(msg))


DURUM = Durum()


def arka_tarama(siteler, user, password):
    try:
        tar = Tarayici(siteler, user=user, password=password,
                       cikti_klasor=CIKTI_KLASOR, log_fn=DURUM.log_ekle)
        entries, rapor = tar.tara()
        with DURUM.lock:
            DURUM.rapor = rapor
            DURUM.toplam = len(entries)
            DURUM.bitti = True
            if entries:
                DURUM.loglar.append("BİTTİ ✓ — indirme butonları hazır.")
            else:
                DURUM.loglar.append("BİTTİ — hiç yayın bulunamadı.")
    except Exception as e:
        with DURUM.lock:
            DURUM.hata = str(e)
            DURUM.loglar.append(f"HATA: {e}")
            DURUM.bitti = True
    finally:
        with DURUM.lock:
            DURUM.calisiyor = False


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, ctype, body, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        yol, _, qs = self.path.partition("?")
        sorgu = {}
        for parca in qs.split("&"):
            if "=" in parca:
                k, v = parca.split("=", 1)
                sorgu.setdefault(unquote_plus(k), []).append(unquote_plus(v))
        if yol in ("/", "/index.html"):
            self._send(200, "text/html; charset=utf-8", APP_HTML.encode("utf-8"))
        elif yol == "/tara":
            self._send(200, "text/html; charset=utf-8", PAGE.encode("utf-8"))
        elif yol == "/kumanda":
            self._send(200, "text/html; charset=utf-8", KUMANDA_HTML.encode("utf-8"))
        elif yol == "/tv":
            try:
                tv = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "samsung_wgt", "index.html")
                with open(tv, "rb") as f:
                    self._send(200, "text/html; charset=utf-8", f.read())
            except Exception:
                self._send(404, "text/plain; charset=utf-8", b"tv uygulamasi yok")
        elif yol == "/manifest.webmanifest":
            self._send(200, "application/manifest+json; charset=utf-8",
                       json.dumps(MANIFEST, ensure_ascii=False).encode("utf-8"))
        elif yol == "/sw.js":
            self._send(200, "application/javascript; charset=utf-8",
                       SW_JS.encode("utf-8"))
        elif yol.startswith("/icons/") and yol.split("/")[-1] in (
                "icon-512.png", "icon-192.png"):
            try:
                ikon = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "icons", yol.split("/")[-1])
                with open(ikon, "rb") as f:
                    self._send(200, "image/png", f.read(),
                               {"Cache-Control": "public, max-age=86400"})
            except Exception:
                self._send(404, "image/png", b"")
        elif yol == "/api/kanallar":
            jp = os.path.join(CIKTI_KLASOR, "yayinlar.json")
            if not os.path.exists(jp):
                self._send(404, "application/json; charset=utf-8",
                           b'{"toplam":0,"kanallar":[]}')
                return
            try:
                with open(jp, encoding="utf-8") as f:
                    j = json.load(f)
                zaman = datetime.fromtimestamp(
                    os.path.getmtime(jp)).strftime("%d.%m %H:%M")
                d = {"toplam": j.get("toplam", len(j.get("kanallar", []))),
                     "zaman": zaman, "kanallar": j.get("kanallar", [])}
                self._send(200, "application/json; charset=utf-8",
                           json.dumps(d, ensure_ascii=False).encode("utf-8"))
            except Exception as e:
                self._send(500, "application/json; charset=utf-8",
                           json.dumps({"hata": str(e)}).encode("utf-8"))
        elif yol == "/api/bot":
            siteler_liste = []
            try:
                bp = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "bot_siteler.txt")
                with open(bp, encoding="utf-8") as f:
                    ham = f.read()
                siteler_liste = [l.strip() for l in ham.splitlines()
                                 if l.strip() and not l.strip().startswith("#")]
            except Exception:
                pass
            son = {}
            try:
                gp = os.path.join(CIKTI_KLASOR, "bot_gecmis.json")
                with open(gp, encoding="utf-8") as f:
                    g = json.load(f)
                if g:
                    son = {"zaman": g[0].get("zaman", "").replace("T", " "),
                           "kanal": g[0].get("kanal")}
            except Exception:
                pass
            self._send(200, "application/json; charset=utf-8",
                       json.dumps({"siteler": siteler_liste, "son_tur": son},
                                  ensure_ascii=False).encode("utf-8"))
        elif yol == "/player_api.php" or yol == "/player_api":
            d = xtream_api_yanit(sorgu)
            self._send(200, "application/json; charset=utf-8",
                       json.dumps(d, ensure_ascii=False).encode("utf-8"))
        elif yol == "/get.php" or yol == "/enigma2.php":
            self._send(200, "audio/x-mpegurl; charset=utf-8", xtream_m3u_uret())
        elif yol.startswith("/live/"):
            parca = yol.split("/")
            dosya = parca[-1] if parca[-1] else parca[-2]
            try:
                sid = int(dosya.split(".")[0])
            except Exception:
                self._send(400, "text/plain; charset=utf-8", b"kotu kanal id")
                return
            kan = _json_kanallar()
            if sid < 1 or sid > len(kan):
                self._send(404, "text/plain; charset=utf-8", b"kanal yok")
                return
            hedef = kan[sid - 1].get("url") or ""
            self.send_response(302)
            self.send_header("Location", hedef)
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif yol == "/xmltv.php":
            bos = (b'<?xml version="1.0" encoding="UTF-8"?>'
                   b'<tv source-info-name="yayin-cekici"></tv>')
            self._send(200, "application/xml; charset=utf-8", bos)
        elif yol == "/api/kumanda/oku":
            if (sorgu.get("key") or [""])[0] != RELAY_KEY:
                self._send(403, "application/json; charset=utf-8",
                           b'{"hata":"gecersiz key"}')
                return
            hedef = (sorgu.get("hedef") or ["tv"])[0]
            if hedef not in KUMANDA_KUYRUK:
                hedef = "tv"
            with KUMANDA_LOCK:
                liste = KUMANDA_KUYRUK[hedef]
                KUMANDA_KUYRUK[hedef] = []
            self._send(200, "application/json; charset=utf-8",
                       json.dumps({"komutlar": liste},
                                  ensure_ascii=False).encode("utf-8"))
        elif yol == "/api/durum":
            with DURUM.lock:
                d = {"calisiyor": DURUM.calisiyor, "bitti": DURUM.bitti,
                     "log": DURUM.loglar[-400:], "rapor": DURUM.rapor,
                     "toplam": DURUM.toplam, "hata": DURUM.hata}
            try:
                jp = os.path.join(CIKTI_KLASOR, "yayinlar.json")
                if os.path.exists(jp):
                    with open(jp, encoding="utf-8") as f:
                        j = json.load(f)
                    d["dosya"] = {"kanal": j.get("toplam", 0),
                                  "zaman": datetime.fromtimestamp(
                                      os.path.getmtime(jp)).strftime("%d.%m %H:%M")}
            except Exception:
                pass
            self._send(200, "application/json; charset=utf-8",
                       json.dumps(d, ensure_ascii=False).encode("utf-8"))
        elif self.path == "/indir/m3u":
            self._dosya("yayinlar.m3u", "application/vnd.apple.mpegurl")
        elif self.path == "/indir/txt":
            self._dosya("yayinlar.txt", "text/plain; charset=utf-8")
        elif self.path == "/indir/json":
            self._dosya("yayinlar.json", "application/json")
        else:
            self._send(404, "text/plain; charset=utf-8", b"404")

    def _dosya(self, name, ctype):
        path = os.path.join(CIKTI_KLASOR, name)
        if not os.path.exists(path):
            self._send(404, "text/plain; charset=utf-8",
                       "Önce tarama yapın.".encode("utf-8"))
            return
        with open(path, "rb") as f:
            body = f.read()
        self._send(200, ctype, body,
                   {"Content-Disposition": f'attachment; filename="{name}"'})

    def do_POST(self):
        yol, _, qs = self.path.partition("?")
        sorgu = {}
        for parca in qs.split("&"):
            if "=" in parca:
                k, v = parca.split("=", 1)
                sorgu.setdefault(unquote_plus(k), []).append(unquote_plus(v))
        if yol == "/api/kumanda":
            if (sorgu.get("key") or [""])[0] != RELAY_KEY:
                self._send(403, "application/json; charset=utf-8",
                           b'{"hata":"gecersiz key"}')
                return
            ln = int(self.headers.get("Content-Length") or 0)
            try:
                d = json.loads(self.rfile.read(ln).decode("utf-8"))
            except Exception:
                d = {}
            hedef = d.get("hedef") if d.get("hedef") in ("tv", "telefon") else "tv"
            komut = {"komut": str(d.get("komut") or "")[:32],
                     "deger": d.get("deger"),
                     "ts": time.strftime("%H:%M:%S")}
            with KUMANDA_LOCK:
                kuyruk = KUMANDA_KUYRUK.setdefault(hedef, [])
                kuyruk.append(komut)
                if len(kuyruk) > 50:
                    del kuyruk[:-50]
            self._send(200, "application/json; charset=utf-8", b'{"ok":true}')
            return
        if yol == "/api/bot":
            ln = int(self.headers.get("Content-Length") or 0)
            try:
                d = json.loads(self.rfile.read(ln).decode("utf-8"))
            except Exception:
                d = {}
            ham = str(d.get("siteler") or "")
            satirlar = []
            for l in ham.replace(",", "\n").splitlines():
                l = l.strip()
                if not l or l.startswith("#"):
                    continue
                if l.lower().startswith(("http://", "https://", "stremio://")):
                    satirlar.append(l)
            if not satirlar:
                self._send(400, "application/json; charset=utf-8",
                           b'{"hata":"gecerli adres yok (http/https ile baslamali)"}')
                return
            bp = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "bot_siteler.txt")
            with open(bp, "w", encoding="utf-8") as f:
                f.write("# bot_ajans.py site listesi (arayuzden guncellendi "
                        + time.strftime("%d.%m %H:%M") + ")\n")
                f.write("\n".join(satirlar) + "\n")
            self._send(200, "application/json; charset=utf-8",
                       json.dumps({"ok": True, "adet": len(satirlar)}).encode("utf-8"))
            return
        if yol == "/api/bot/ekle":
            """Tek link ekle + botu HEMEN tetikle (kullanıcı isteği: eklediğim
            linkin yayınları otomatik çekilip kullandığım listeye eklesin)."""
            ln = int(self.headers.get("Content-Length") or 0)
            try:
                d = json.loads(self.rfile.read(ln).decode("utf-8"))
            except Exception:
                d = {}
            ham = str(d.get("url") or "").strip()
            if not ham.lower().startswith(("http://", "https://", "stremio://")):
                self._send(400, "application/json; charset=utf-8",
                           b'{"hata":"gecerli link yok (http/https ile baslamali)"}')
                return
            bp = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "bot_siteler.txt")
            mevcut = []
            try:
                with open(bp, encoding="utf-8") as f:
                    mevcut = [l.strip() for l in f
                              if l.strip() and not l.strip().startswith("#")]
            except Exception:
                pass
            zaten = ham in mevcut
            if not zaten:
                mevcut.append(ham)
                with open(bp, "w", encoding="utf-8") as f:
                    f.write("# bot_ajans.py site listesi (arayuzden guncellendi "
                            + time.strftime("%d.%m %H:%M") + ")\n")
                    f.write("\n".join(mevcut) + "\n")
            try:
                with open(os.path.join(CIKTI_KLASOR, "bot_tetikle"), "w") as f:
                    f.write(time.strftime("%H:%M:%S"))
            except Exception:
                pass
            self._send(200, "application/json; charset=utf-8",
                       json.dumps({"ok": True, "adet": len(mevcut),
                                   "zaten": zaten}).encode("utf-8"))
            return
        if yol == "/api/bot/tetikle":
            tp = os.path.join(CIKTI_KLASOR, "bot_tetikle")
            try:
                with open(tp, "w") as f:
                    f.write(time.strftime("%H:%M:%S"))
                self._send(200, "application/json; charset=utf-8", b'{"ok":true}')
            except Exception as e:
                self._send(500, "application/json; charset=utf-8",
                           json.dumps({"hata": str(e)}).encode("utf-8"))
            return
        if yol != "/api/tara":
            self._send(404, "application/json", b'{"err":"bilinmeyen yol"}')
            return
        ln = int(self.headers.get("Content-Length") or 0)
        try:
            d = json.loads(self.rfile.read(ln).decode("utf-8"))
        except Exception:
            d = {}
        siteler = d.get("siteler") or []
        if isinstance(siteler, str):
            siteler = siteler.replace(",", "\n").splitlines()
        siteler = [s.strip() for s in siteler if s and s.strip()]
        if not siteler:
            self._send(400, "application/json", b'{"err":"site adresi gerekli"}')
            return
        with DURUM.lock:
            if DURUM.calisiyor:
                self._send(409, "application/json", b'{"err":"tarama suruyor"}')
                return
            DURUM.reset()
            DURUM.calisiyor = True
        threading.Thread(target=arka_tarama,
                         args=(siteler, d.get("u", ""), d.get("p", "")),
                         daemon=True).start()
        self._send(200, "application/json", b'{"ok":true}')


# ------------------------------------------------------------------------ CLI

def konsol_tarama(args):
    tar = Tarayici(args.siteler, user=args.kullanici, password=args.sifre,
                   cikti_klasor=args.cikti, timeout=args.timeout,
                   max_pages=args.max_pages, log_fn=print)
    entries, rapor = tar.tara()
    if entries:
        gruplar = {}
        for e in entries:
            g = e["group"] or "Diğer"
            gruplar[g] = gruplar.get(g, 0) + 1
        print("\nTOPLAM: {} yayın".format(len(entries)))
        print("Gruplar:")
        for g in sorted(gruplar, key=lambda x: (-gruplar[x], x)):
            print(f"  - {g} ({gruplar[g]})")
        print("\nKaydedildi:")
        print("  " + str(tar.dosya_m3u))
        print("  " + str(tar.dosya_txt))
        if tar.dosya_json:
            print("  " + str(tar.dosya_json))
    else:
        print("Hiç yayın bulunamadı.")
        for r in rapor:
            print(f"  {r['site']} → {r['yontem']}")


def main():
    global CIKTI_KLASOR
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(
        description="Yayın Çekici — site(ler)deki yayınları M3U + TXT yapar")
    ap.add_argument("siteler", nargs="*", help="taranacak site adresleri")
    ap.add_argument("-u", "--kullanici", default="", help="kullanıcı adı (gerekirse)")
    ap.add_argument("-p", "--sifre", default="", help="şifre (gerekirse)")
    ap.add_argument("--cikti", default=CIKTI_KLASOR, help="çıktı klasörü (varsayılan: cikti)")
    ap.add_argument("--port", type=int, default=8099, help="web arayüzü portu (varsayılan: 8099)")
    ap.add_argument("--timeout", type=int, default=12, help="istek zaman aşımı (sn)")
    ap.add_argument("--max-pages", type=int, default=350, help="gezedilecek maks. kanal sayfası")
    args = ap.parse_args()
    CIKTI_KLASOR = args.cikti
    if args.siteler:
        konsol_tarama(args)
        return
    sunucu = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    print(f"Yayın Çekici hazır → http://127.0.0.1:{args.port}")
    print("(Durdurmak için Ctrl+C)")
    try:
        sunucu.serve_forever()
    except KeyboardInterrupt:
        print("\nKapatıldı.")


if __name__ == "__main__":
    main()
