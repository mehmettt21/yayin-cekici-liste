# -*- coding: utf-8 -*-
"""SPOR-SİNEMA-AJANI (v123d) — sadece-SPOR+SİNEMA-kanalları, SADECE-AKTİF-yayınlar.

Kurallar (kullanıcı-isteği):
  1. hepsi.m3u'dan yalnız 📡 Spor + 📡 Sinema-grupları seçilir
  2. BENZERLER ELENİR (isim-normalizasyonu: HD/4K/dekor-etiketleri-sıyırılır;
     aynı-kanaldan-bir-tane kalır)
  3. CANLILIK-TESTİ: her-akış-gerçekten-açılıyor-mu (paralel-48-thread,
     kısa-timeout) → ÖLÜ-LİNKLER LİSTEYE GİRMEZ
  4. çıktı: spor_sinema.m3u + sporsinema.json (istatistik)
"""
import json, os, re, time, unicodedata
from concurrent.futures import ThreadPoolExecutor
import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125 Safari/537.36",
      "Accept": "*/*"}
DEKOR = re.compile(
    r"\b(hd|fhd|uhd|sd|4k|8k|1080p?|720p?|480p?|hevc|h265|h264|ultra|plus|\+|vip|"
    r"yedek|backup|tr|turk|turkiye|kanal|canli|livE|web|mob|tv)\b", re.I)
EMOJI = re.compile(r"[\U0001F000-\U0001FAFF\u2600-\u27BF]")


def _normal(ad):
    """benzer-eleme-anahtarı: dekor+emoji+kalite-sıyır → küçük-harf-çekirdek"""
    a = EMOJI.sub("", ad).lower()
    a = a.replace("ı", "i").replace("ş", "s").replace("ğ", "g").replace("ü", "u").replace("ö", "o").replace("ç", "c")
    a = DEKOR.sub(" ", a)
    a = re.sub(r"[^\w\s]", " ", a)
    a = re.sub(r"\s+", " ", a).strip()
    return a


def _oku_m3u(p):
    gir, cur = [], None
    for s in open(p, encoding="utf-8", errors="replace"):
        s = s.strip("\ufeff").rstrip("\n\r")
        if s.startswith("#EXTINF"):
            ad = s.rsplit(",", 1)[-1].strip()
            g = re.search(r'group-title="([^"]*)"', s)
            cur = {"ad": ad, "grup": (g.group(1) if g else ""), "url": ""}
        elif s and not s.startswith("#") and cur is not None:
            cur["url"] = s.strip()
            gir.append(cur)
            cur = None
    return gir


def _canli_mi(u, sn=8):
    """gerçek-canlılık: bağlanır+bir-parça-okur; playlist(#EXTM3U)=canlı sayılır"""
    try:
        r = requests.get(u, headers=UA, timeout=(5, sn), stream=True, allow_redirects=True)
        if r.status_code >= 400:
            r.close()
            return False
        ct = (r.headers.get("Content-Type") or "").lower()
        parca = b""
        for c in r.iter_content(2048):
            parca += c
            break
        r.close()
        if parca.startswith(b"#EXTM3U"):
            return True
        if "mpegurl" in ct or "mp2t" in ct or "video/" in ct or "octet-stream" in ct:
            return True
        return len(parca) > 64   # sessiz-html-/error-sayfaları-ölü-sayılır
    except Exception:
        return False


def uret(root, log=None, butce_sn=620):
    def L(m):
        if log:
            try:
                log(m)
            except Exception:
                pass
    hp = os.path.join(root, "hepsi.m3u")
    if not os.path.exists(hp):
        L("hepsi.m3u-yok — atlandı")
        return None
    tum = _oku_m3u(hp)
    hedef = [e for e in tum if re.search(r"spor|sinema|cinema", (e["grup"] or "").lower())]
    L("seçim: %d spor/sinema-(hepsi %d)" % (len(hedef), len(tum)))
    # benzer-eleme
    gorulen, tek = set(), []
    for e in hedef:
        k = _normal(e["ad"])
        if not k or k in gorulen:
            continue
        gorulen.add(k)
        tek.append(e)
    L("benzer-elenen: %d → %d tekil" % (len(hedef) - len(tek), len(tek)))
    # canlılık-testi (bütçeli)
    t0 = time.time()
    sonuc = {}
    with ThreadPoolExecutor(max_workers=48) as ex:
        futs = {ex.submit(_canli_mi, e["url"]): e for e in tek}
        for f in futs:
            if time.time() - t0 > butce_sn:
                break
            e = futs[f]
            try:
                sonuc[e["url"]] = f.result()
            except Exception:
                sonuc[e["url"]] = False
    canli = [e for e in tek if sonuc.get(e["url"])]
    L("test: %d/%d-(%.0fs) → canlı: %d · ölü-elenen: %d"
      % (len(sonuc), len(tek), time.time() - t0, len(canli), len(tek) - len(canli)))
    # m3u-yaz (grup-korunur; Sadece-Spor+Sinema başlığı)
    satirlar = ["#EXTM3U", "# ⚽🎬 SPOR+SİNEMA — SADECE-AKTİF (benzer-elenmiş · ölü-yok · otopilot-taze)"]
    for e in canli:
        satirlar.append('#EXTINF:-1 tvg-name="%s" group-title="%s",%s' % (e["ad"].replace('"', "'"), e["grup"], e["ad"]))
        satirlar.append(e["url"])
    p = os.path.join(root, "spor_sinema.m3u")
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(satirlar) + "\n")
    ist = {"spor": sum(1 for e in canli if "spor" in (e["grup"] or "").lower()),
           "sinema": sum(1 for e in canli if re.search(r"sinema|cinema", (e["grup"] or "").lower())),
           "girilen": len(hedef), "benzer_elenen": len(hedef) - len(tek),
           "test_edilen": len(sonuc), "olu_elenen": len(tek) - len(canli),
           "kanal": len(canli), "zaman": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    with open(os.path.join(root, "sporsinema.json"), "w", encoding="utf-8") as f:
        json.dump(ist, f, ensure_ascii=False, indent=1)
    L("⚽ spor: %d · 🎬 sinema: %d → spor_sinema.m3u" % (ist["spor"], ist["sinema"]))
    return ist
