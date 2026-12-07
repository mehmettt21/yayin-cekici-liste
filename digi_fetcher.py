# Yayın Çekici — digitaliptvx.com GİRİŞLİ-portal fetcher
# Kapalı-portal: POST /login {u,p} → session-cookie → authlu /izle + api-uçları.
# Entry-şekli: {"name","group","tvg","url"} (beyaz/ntv-fetcher-ile-aynı).
# Başarı → entry-listesi; başarısız → hatA-METNİ (string) döner.
import json
import re

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/139 Safari/537.36")
_API_UCLARI = ("/api/channels", "/api/streams", "/api/me", "/channels.json",
               "/playlist.m3u8", "/api/playlist", "/api/live")


def _m3u_metin(t, out):
    ad = grp = logo = None
    for satir in t.splitlines():
        satir = satir.strip()
        if satir.startswith("#EXTINF"):
            m = re.search(r',\s*([^,].{1,90})$', satir)
            ad = m.group(1).strip() if m else None
            g = re.search(r'group-title="([^"]*)"', satir)
            grp = g.group(1).strip() if g else None
            l = re.search(r'tvg-logo="([^"]*)"', satir)
            logo = l.group(1).strip() if l else None
        elif satir and not satir.startswith("#"):
            out.append({"name": (ad or "digitaliptvx-%02d" % (len(out) + 1)),
                        "group": ("digitaliptvx | " + grp) if grp
                        else "digitaliptvx | Canlı",
                        "tvg": "", "logo": logo or "", "url": satir})
            ad = grp = logo = None


def _json_gez(obj, out):
    if isinstance(obj, dict):
        u = None
        for k in ("url", "stream", "streamUrl", "src", "source"):
            v = obj.get(k)
            if isinstance(v, str) and (".m3u8" in v or ".mpd" in v):
                u = v
                break
        if u:
            ad = None
            for k in ("name", "title", "ad", "kanal", "channel"):
                if isinstance(obj.get(k), str) and obj.get(k):
                    ad = obj[k]
                    break
            out.append({"name": str(ad)[:80] if ad else
                        "digitaliptvx-%02d" % (len(out) + 1),
                        "group": "digitaliptvx | Canlı", "tvg": "",
                        "logo": "", "url": u})
        for v in obj.values():
            _json_gez(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _json_gez(v, out)


def cek(u, p, log=print):
    """Giriş yapar, authlu yüzeyleri tarar. Entry-listesi (başarı) veya
    hata-metni (string = başarısız-sinyali) döner."""
    import requests
    s = requests.Session()
    s.headers.update({"User-Agent": _UA, "Referer": "https://digitaliptvx.com/",
                      "Origin": "https://digitaliptvx.com",
                      "X-Requested-With": "XMLHttpRequest"})
    r = s.post("https://digitaliptvx.com/login", json={"u": u, "p": p},
               timeout=25)
    try:
        d = r.json()
    except Exception:
        d = {}
    if not d.get("ok"):
        err = str(d.get("err") or ("HTTP %s" % r.status_code))
        log("🔒 digi giriş-RED:", err)
        return "giris-RED: " + err
    log("🔑 digi giriş-OK — kişisel-M3U çekiliyor (/izle-m3u)")
    out, gor = [], set()
    try:
        r = s.get("https://digitaliptvx.com/izle-m3u", timeout=30)
        if r.status_code == 200 and "#EXTM3U" in (r.text or "")[:20]:
            _m3u_metin(r.text, out)
            log("• /izle-m3u → %d yayın" % len(out))
            if out:
                return out
    except Exception as _e:
        log("⚠ /izle-m3u:", _e)

    def _ekle(ad, url):
        url = url.replace("\\/", "/").strip()
        if not url.startswith("http") or url in gor:
            return
        gor.add(url)
        out.append({"name": (str(ad)[:80] if ad else
                             "digitaliptvx-%02d" % (len(out) + 1)),
                    "group": "digitaliptvx | Canlı", "tvg": "",
                    "logo": "", "url": url})

    html = s.get("https://digitaliptvx.com/izle", timeout=25).text
    log("authlu /izle: %d B" % len(html))
    for m in re.finditer(r'["\']([^"\']{2,70})["\']\s*:\s*["\']'
                         r'(https?://[^"\']+?\.(?:m3u8|mpd)[^"\']*)["\']',
                         html):
        _ekle(m.group(1), m.group(2))
    for m in re.finditer(r'(https?://[^\s"\'<>\\]+?\.(?:m3u8|mpd)'
                         r'(?:\?[^\s"\'<>\\]*)?)', html):
        _ekle(None, m.group(1))
    for ep in _API_UCLARI:
        try:
            rr = s.get("https://digitaliptvx.com" + ep, timeout=15)
            t = (rr.text or "").strip()
            if rr.status_code != 200 or not t or t == "OK":
                continue
            if t.startswith("#EXTM3U") or ".m3u8" in t[:400]:
                _m3u_metin(t, out)
                log("• %s → m3u-benzeri %d B" % (ep, len(t)))
            elif t[0] in "[{":
                once = len(out)
                try:
                    _json_gez(json.loads(t), out)
                except Exception:
                    pass
                if len(out) > once:
                    log("• %s → JSON %d yayın" % (ep, len(out) - once))
        except Exception:
            pass
    log("digi sonuc: %d yayın" % len(out))
    if out:
        return out
    return ("giris-OK ama authlu-yüzeyde yayın-URL bulunamadı "
            "(portal-yapısı-farklı — logdan-gör)")
