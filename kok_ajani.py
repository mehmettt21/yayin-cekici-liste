# -*- coding: utf-8 -*-
"""KÖK-AJANI (v123e) — 'ölü' sanılan kaynakların KÖKÜNE/ARŞİVİNE iner.

Kullanıcı-kuralı: panelde ÖLÜ görünen o linkler aktif — bot, kaynağın
ASIL-yapısına-inip-yayınları-çıkaracak:
  1. Stremio manifest.json  → catalogs[] → /catalog/{type}/{id}.json → metas
  2. Nuvio repo.json        → addons[].manifestUrl → manifest → catalogs → metas
  3. CloudStream repo.json  → manifests[].manifestUrl → içindeki .m3u/m3u8
  4. düz m3u (pomf2/envs/lain…): BÜYÜK-dosya-modu (30sn-stream·12MB)
  5. genel-derin-süpürge: metindeki-tüm-.m3u/.m3u8/get.php-linkleri-tek-tek
Her-adım-budget'lı; 502/dalgalanma-için-2-hızlı-retry.
Dönüş: kanal-listesi [{extinf,url,name,group,tvg}] (parse_m3u-formatı).
"""
import json, os, re, time
import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125 Safari/537.36",
      "Accept": "*/*"}
_CAP = 500   # katalog-başına-metas-tavanı


def _get(u, sn=20, max_mb=12):
    """2-retry'lı-getir → metin (sonraş-dalgalanma-toleranslı)"""
    for deneme in range(2):
        try:
            r = requests.get(u, headers=UA, timeout=(6, sn), stream=True)
            if r.status_code >= 400:
                r.close()
                if deneme == 0:
                    time.sleep(2.5)
                    continue
                return None
            parcalar, toplam = [], 0
            for c in r.iter_content(65536):
                parcalar.append(c)
                toplam += len(c)
                if toplam > max_mb * 1024 * 1024:
                    break
            r.close()
            return b"".join(parcalar).decode("utf-8", "replace")
        except Exception:
            if deneme == 0:
                time.sleep(2.5)
    return None


def _extinf(name, grup, url, logo=""):
    ad = (name or "Yayın").replace('"', "'")[:90]
    return {'extinf': '#EXTINF:-1 tvg-name="%s"%s group-title="%s",%s'
                     % (ad, (' tvg-logo="%s"' % logo) if logo else "",
                        (grup or "Kök | Ajan").replace('"', "'"), ad),
            "url": url, "name": ad, "group": grup or "Kök | Ajan", "tvg": ad}


def _m3u_ayristir(metin, grup=None):
    """m3u-metni → kanal-listesi (TÜM-gruplar-korunur)"""
    try:
        satirlar = [s.strip("\ufeff").rstrip("\r") for s in metin.splitlines()]
        kanal, cur = [], None
        for s in satirlar:
            if s.startswith("#EXTINF"):
                ad = s.rsplit(",", 1)[-1].strip()
                g = re.search(r'group-title="([^"]*)"', s)
                lg = re.search(r'tvg-logo="([^"]*)"', s)
                cur = {"ad": ad or "Yayın",
                       "grup": g.group(1) if g else (grup or "Kök | m3u"),
                       "logo": lg.group(1) if lg else ""}
            elif s and not s.startswith("#") and cur is not None:
                if s.startswith("http"):
                    kanal.append(_extinf(cur["ad"], cur["grup"], s.strip(), cur["logo"]))
                cur = None
        return kanal
    except Exception:
        return []


def _stremio_kataloglar(base, man, log):
    kanal = []
    try:
        kats = man.get("catalogs") or []
        n = 0
        for c in kats[:8]:
            tip, cid = c.get("type"), c.get("id")
            if not tip or not cid:
                continue
            u = "%s/catalog/%s/%s.json" % (base.rstrip("/"), tip, cid)
            j = _get(u, sn=18)
            n += 1
            if not j:
                continue
            try:
                metas = json.loads(j).get("metas") or []
            except Exception:
                continue
            for m in metas[:_CAP]:
                url = m.get("url") or ""
                ad = m.get("name") or m.get("title") or ""
                if str(url).startswith("http") and ad:
                    kanal.append(_extinf(str(ad), "%s" % cid, str(url).split("|")[0],
                                         m.get("logo") or ""))
            if len(kanal) >= 900:
                break
        log("  🕳 stremio: %d-katalog-tarandı → %d kanal" % (n, len(kanal)))
    except Exception:
        pass
    return kanal


def _manifest_coz(u, metin, log):
    base = u.split("manifest.json")[0] if "manifest.json" in u else u.rsplit("/", 1)[0] + "/"
    kanal = []
    try:
        man = json.loads(metin)
    except Exception:
        man = None
    if isinstance(man, dict):
        kanal += _stremio_kataloglar(base, man, log)
    return kanal


def _repo_coz(u, metin, log):
    """Nuvio-repo(addons[]) / CloudStream-repo(manifests[]) → derin-çöz"""
    kanal = []
    try:
        repo = json.loads(metin)
    except Exception:
        repo = None
    altlar = []
    if isinstance(repo, dict):
        for a in (repo.get("addons") or []):
            mu = (a or {}).get("manifestUrl") or (a or {}).get("url")
            if mu:
                altlar.append(mu if str(mu).startswith("http") else str(u).rsplit("/", 1)[0] + "/" + str(mu))
        for m in (repo.get("manifests") or []):
            mu = (m or {}).get("manifestUrl") or (m or {}).get("url")
            if mu:
                altlar.append(mu if str(mu).startswith("http") else str(u).rsplit("/", 1)[0] + "/" + str(mu))
    altlar = list(dict.fromkeys(altlar))[:10]
    log("  🕳 repo: %d alt-manifest" % len(altlar))
    for mu in altlar:
        mt = _get(mu, sn=18)
        if not mt:
            continue
        if "#EXTINF" in mt[:4000]:
            kanal += _m3u_ayristir(mt, "Kök | repo-m3u")
            continue
        kanal += _manifest_coz(mu, mt, log)
        if len(kanal) >= 900:
            break
    # repo-metninde-direkt-m3u-linkleri (CloudStream-tipik)
    if not kanal:
        for mm in re.findall(r'https?://[^\s"\']+\.m3u8?[^\s"\']*', metin)[:8]:
            t2 = _get(mm, sn=16)
            if t2 and "#EXTINF" in t2[:4000]:
                kanal += _m3u_ayristir(t2, "Kök | repo-m3u")
            if len(kanal) >= 900:
                break
    return kanal


def _github_kok(u, log):
    """raw.githubusercontent → repo-ARŞİVİNİN-KÖKÜ: git-tree-recursive-tarama →
    içindeki TÜM .m3u/.m3u8-dosyalarını-çek (cap 6 dosya·900 kanal)"""
    kanal = []
    try:
        m = re.match(r"https://raw\.githubusercontent\.com/([^/]+)/([^/]+)/([^/]+)/(.*)", u)
        if not m:
            return kanal
        repo, br = m.group(1) + "/" + m.group(2), m.group(3)
        H = dict(UA)
        tok = os.environ.get("GH_T") or os.environ.get("GH_TOKEN")
        if tok:
            H["Authorization"] = "Bearer " + tok
        H["Accept"] = "application/vnd.github+json"
        r = None
        for _d in range(2):
            r = requests.get("https://api.github.com/repos/%s/git/trees/%s?recursive=1"
                             % (repo, br), headers=H, timeout=20)
            if r.status_code == 200:
                break
            time.sleep(2)

        if r.status_code != 200:
            log("  🕳 tree-yok (%d)" % r.status_code)
            return kanal
        dosyalar = [x["path"] for x in (r.json().get("tree") or [])
                    if str(x.get("path", "")).lower().endswith((".m3u", ".m3u8"))][:6]
        log("  🕳 GITHUB-KÖK: %d m3u-dosyası-bulundu (%s)" % (len(dosyalar), repo))
        for p in dosyalar:
            t = _get("https://raw.githubusercontent.com/%s/%s/%s" % (repo, br, p), sn=18)
            if t and "#EXTINF" in t[:4000]:
                kanal += _m3u_ayristir(t, "Kök | " + p.rsplit("/", 1)[-1])
            if len(kanal) >= 900:
                break
    except Exception:
        pass
    return kanal


def kok_coz(u, log=None, sn=14):
    """ana-giriş: kaynağın-köküne-iner → kanal-listesi-veya-None"""
    def L(m):
        if log:
            try:
                log(m)
            except Exception:
                pass
    p = u.split("?")[0].lower()
    metin = _get(u, sn=sn + 10)
    if not metin:
        L("  🕳 kök-erişim-yok: %s" % u[:60])
        return None
    kanal = []
    if "#EXTINF" in metin[:5000]:
        kanal = _m3u_ayristir(metin, "Kök | m3u")
        L("  🕳 m3u-kök: %d kanal" % len(kanal))
    elif "manifest.json" in p or '"catalogs"' in metin[:3000]:
        kanal = _manifest_coz(u, metin, L)
    elif "repo.json" in p or '"addons"' in metin[:1200] or '"manifests"' in metin[:1200]:
        kanal = _repo_coz(u, metin, L)
    else:
        # genel-süpürge: metindeki-tüm-.m3u/.m3u8/get.php → sırayla-derin-çek
        aday = re.findall(r'https?://[^\s"\'<>]+', metin)
        aday = [a for a in aday
                if a.lower().split("?")[0].endswith((".m3u", ".m3u8"))
                or "get.php" in a.lower()][:10]
        L("  🕳 süpürge: %d m3u-adayı" % len(aday))
        for a in aday:
            t2 = _get(a, sn=16)
            if t2 and "#EXTINF" in t2[:4000]:
                kanal += _m3u_ayristir(t2, "Kök | süpürge")
            if len(kanal) >= 900:
                break
    if not kanal and "raw.githubusercontent.com" in u:
        # v123e GITHUB-ARŞİV-KÖKÜ: repo-içi-TÜM-m3u-dosyalarını-tara
        kanal = _github_kok(u, L)
    if not kanal:
        return None
    # tekilleştir
    gor, tek = set(), []
    for e in kanal:
        if e["url"] in gor:
            continue
        gor.add(e["url"])
        tek.append(e)
    L("  🕳 KÖK-SONUÇ: %d kanal — %s" % (len(tek), u[:56]))
    return tek
