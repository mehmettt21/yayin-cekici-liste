# -*- coding: utf-8 -*-
"""v108 ARSIV-AJANI — kaynak-eklendiği AN sitenin TÜM arşivini süpürür.
Katmanlar: sitemap/robots → kategori/arşiv-linkleri → sayfalama-örüntüleri
→ her-sayfadan-yayın-çıkarımı (m3u/EXTINF + stream-regex + escape-katmanları).
Bot-turu içinden guvenli_cek ile AYRI süreçte çağrılır (bütçe-korumalı)."""
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urljoin, urlparse
from urllib.request import Request, urlopen

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120"
SAYFA_LIMIT = 60          # kaynak başına en fazla sayfa
LOC_LIMIT = 150           # sitemap-loc-limiti
ANCHOR_LIMIT = 40         # kategori-link-limiti
SAYFA_SN = 10             # sayfa-zaman-aşımı
WORKERS = 6
MAX_BOS = 4               # üst-üstte-boş-sayfa-duruşu

KOTU = ("schemas.android.com", "w3.org", "google.com", "googleapis.com",
        "gstatic.com", "youtube.com", "youtu.be", "facebook.com",
        "instagram.com", "doubleclick.net", "twitter.com", "x.com",
        "apple.com", "microsoft.com", "github.com", "schema.org")
RX_STREAM = re.compile(
    r'https?://[^\s"\'<>\\]+?\.(?:m3u8|m3u|mpd|mp4|ts|flv)(?:\?[^\s"\'<>\\]*)?',
    re.I)
RX_ANCHOR = re.compile(r'href=["\']([^"\'#]{6,220})["\']', re.I)
RX_SLOC = re.compile(r'<loc>\s*([^<\s]+)\s*</loc>', re.I)
RX_TIT = re.compile(r'<title[^>]*>([^<]{2,80})</title>', re.I)


def _host(u):
    try:
        return (urlparse(u).hostname or "").lower().replace("www.", "")
    except Exception:
        return ""


def _kotu(u):
    h = _host(u)
    return (not h) or any(k in h for k in KOTU)


def istek(url, sn=SAYFA_SN, metin=True):
    # v115: WAF-merdiveni ilk-deneme (TLS-taklidi + render; sitemap-ARŞİV-erişimi)
    try:
        import waf_fetcher
        _ok, _m, _k = waf_fetcher.get(url, sn=max(SAYFA_SN, sn))
        if _ok and _m:
            return _m if metin else _m.encode("utf-8", "replace")
    except Exception:
        pass
    req = Request(url, headers={"User-Agent": UA,
                                "Accept": "*/*",
                                "Accept-Language": "tr,en;q=0.8"})
    with urlopen(req, timeout=sn) as r:
        govde = r.read(3_000_000)
    return govde.decode("utf-8", "replace") if metin else govde


def _temiz_ad(s):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s[:70] or "Yayin"


def _sayfa_kanallar(metin, grup, baz):
    """Bir-sayfadan-yayın-çıkarımı (JS-metinKanallar-python-kardeşi)."""
    out, gor = [], set()

    def it(ad, u):
        u = str(u or "").strip().rstrip(',)]}')
        if not u or len(u) < 12 or u in gor or _kotu(u):
            return
        gor.add(u)
        out.append({"name": _temiz_ad(ad), "group": grup, "tvg": "",
                    "logo": "", "url": u})

    # 1) EXTINF-m3u-satır-çiftleri
    ad = ""
    for s in metin.splitlines():
        s = s.strip()
        if s.startswith("#EXTINF"):
            ad = s[s.rfind(",") + 1:].strip()
            continue
        if s and not s.startswith("#") and s.lower().startswith(("http", "//")):
            it(ad or None, s if s.lower().startswith("http") else "https:" + s)
            ad = ""

    # 2) escape-katmanları + stream-regex
    T = metin.replace("\\u002F", "/").replace("\\/", "/")
    T = re.sub(r"&#x2[fF];", "/", T)
    for m in RX_STREAM.finditer(T):
        u = m.group(0)
        it(None, u)
    # 3) HTML-video-attr
    for m in re.finditer(
            r'(?:src|data-src|data-url|data-video|file|source)'
            r'\s*[:=]\s*["\']([^"\']{12,})["\']', T, re.I):
        u = m.group(1)
        if not re.match(r'^https?://', u):
            u = urljoin(baz, u)
        it(None, u)
    return out


def _ayni_host(u, h):
    return _host(u) == h


def harita_ciz(url, log=print):
    """🗺 HARİTACI-AJANI: sitemap + kategori-linkleri + sayfalama-adayları."""
    h = _host(url)
    kok = url if url.rstrip('/').count('/') <= 2 else url.rsplit('/', 1)[0]
    adaylar = []
    # 1) sitemap
    for sm in ("sitemap.xml", "sitemap_index.xml", "sitemap-index.xml"):
        try:
            t = istek(urljoin(kok + "/", sm), sn=8)
            locs = [l for l in RX_SLOC.findall(t)
                    if _ayni_host(l, h) and not _kotu(l)][:LOC_LIMIT]
            if locs:
                log("   🗺 sitemap: %s → %d loc" % (sm, len(locs)))
                adaylar.extend(locs[:40])
                break
        except Exception:
            pass
    # 2) ana/kök-sayfa-anchorları
    try:
        ana = istek(url, sn=SAYFA_SN)
        tit = (RX_TIT.search(ana) or [None, "Arşiv"])[1] if RX_TIT.search(ana) else "Arşiv"
        gor = set()
        for m in RX_ANCHOR.finditer(ana):
            u = urljoin(url, m.group(1))
            if not _ayni_host(u, h) or _kotu(u) or u in gor:
                continue
            if re.search(r'(izle|video|kanal|canli|dizi|film|arsiv|arşiv|kategori|category|tv|mac|spor)', u, re.I):
                gor.add(u)
                adaylar.append(u)
                if len(gor) >= ANCHOR_LIMIT:
                    break
        log("   🗺 kategori-adayı: %d" % len(gor))
    except Exception as e:
        tit = "Arşiv"
        log("   🗺 ana-sayfa-yok: %s" % str(e)[:60])
    # 3) sayfalama-örüntüleri
    for pat in ("?page=%d", "/page/%d", "?p=%d", "?sayfa=%d"):
        for n in range(2, 13):
            adaylar.append(kok + (pat % n))
    gor2, tek = set(), []
    for a in adaylar:
        if a not in gor2:
            gor2.add(a)
            tek.append(a)
    return tek[:SAYFA_LIMIT], _temiz_ad(tit)


def arsiv_tara(url, log=print, butce_sn=300):
    """📚 ARSIV-AJANI giriş-noktası → [{name,group,tvg,logo,url}]."""
    t0 = time.time()
    h = _host(url)
    grup = "%s | 📚 Arşiv" % h
    adaylar, tit = harita_ciz(url, log=log)
    log("   📚 arşiv-süpürge: %d sayfa-adayı → süpürülüyor…" % len(adaylar))
    tum, gor = [], set()

    def _cikar(u):
        try:
            t = istek(u, sn=SAYFA_SN)
        except Exception:
            return []
        return _sayfa_kanallar(t, grup, u)

    bos_ust_uste = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for i, u in enumerate(adaylar, 1):
            if time.time() - t0 > butce_sn * 0.88:
                log("   📚 bütçe-dolu (%d/%d sayfa) — duruş" % (i - 1, len(adaylar)))
                break
            yeni = ex.submit(_cikar, u)
            kan = yeni.result()
            if kan:
                bos_ust_uste = 0
                for k in kan:
                    if k["url"] not in gor:
                        gor.add(k["url"])
                        tum.append(k)
                log("   📚 %s → +%d (%d toplam)" % (u[:60], len(kan), len(tum)))
            else:
                bos_ust_uste += 1
                if bos_ust_uste >= MAX_BOS and i > 6:
                    log("   📚 %d-boş-sayfa — arşiv-bitti-diyor" % bos_ust_uste)
                    break
    log("✔ ARSIV-AJANI: %s → %d yayın (%.0f sn)" % (h, len(tum), time.time() - t0))
    return tum


if __name__ == "__main__":
    import sys
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    u = sys.argv[1] if len(sys.argv) > 1 else "https://beyazelma78.com/"
    ents = arsiv_tara(u, log=print, butce_sn=120)
    print("SONUÇ:", len(ents), "yayın")
    for e in ents[:8]:
        print("  •", e["name"], "|", e["url"][:80])
