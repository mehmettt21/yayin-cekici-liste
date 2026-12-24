#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
beyaz_fetcher.py — beyazelma78.com (canlı maç + spor kanalları) çıkarıcı.

Site Next.js (RSC): her /kanal/<slug> ve /mac/<slug> sayfasının HTML'i
içinde server-rendered `"streamUrl":"/api/embed?u=<token>"` bulunur.
Token URL-safe → regex ile doğrudan çıkarılır; /api/embed?u=... sayfası
tarayıcıda/gömülü oynatıcıda oynar (embed=1).

Çıktı: (entries) — actions_tur akışına girer (tum/TR listeleri + sayaç).
"""
import re
import time
from urllib.request import Request, urlopen

KOK = "https://beyazelma78.com"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/122"
TOKEN_RE = re.compile(r'/api/embed\?u=[A-Za-z0-9_\-]{20,}')
MAC_RE = re.compile(r'href="/mac/([a-z0-9-]{5,90})"')
KANAL_RE = re.compile(r'href="/kanal/([a-z0-9-]{3,90})"')
TITLE_RE = re.compile(r'"title":"([^"]{3,90})"')


def istek(url, sn=14):
    req = Request(url, headers={"User-Agent": UA, "Accept-Language": "tr-TR,tr;q=0.9",
                                "Referer": KOK + "/"})
    with urlopen(req, timeout=sn) as r:
        return r.read().decode("utf-8", "replace")


def sayfadan_cek(yol, tur):
    """Bir /kanal|/mac sayfası → entry veya None."""
    try:
        html = istek(KOK + yol)
    except Exception:
        return None
    m = TOKEN_RE.search(html)
    if not m:
        return None
    t = TITLE_RE.search(html)
    ad = t.group(1).strip() if t else yol.rstrip("/").rsplit("/", 1)[-1].replace("-", " ").title()
    ad = ad.replace('"', "'")
    if tur == "mac":
        grup = "beyazelma78 | Canlı Maç"
    else:
        grup = "beyazelma78 | Spor & Kanal"
    return {"name": ad, "group": grup, "tvg": "",
            "url": KOK + m.group(0), "embed": True}


def cek(log=print, mac_limit=400, kanal_limit=400):
    """Ana sayfa + /kanallar → maç + kanal embed entry'leri."""
    t0 = time.time()
    gor, yollar = set(), []
    for kaynak in (KOK + "/", KOK + "/kanallar"):
        try:
            html = istek(kaynak)
        except Exception as e:
            log("  ⚠ beyazelma sayfası açılamadı %s: %s" % (kaynak, e))
            continue
        for m in MAC_RE.finditer(html):
            y = "/mac/" + m.group(1) + "/"
            if y not in gor:
                gor.add(y)
                yollar.append(("mac", y))
        for m in KANAL_RE.finditer(html):
            y = "/kanal/" + m.group(1) + "/"
            if y not in gor:
                gor.add(y)
                yollar.append(("kanal", y))
    log("  → beyazelma: %d sayfa adayı (%d maç + %d kanal)" % (
        len(yollar),
        sum(1 for t, _ in yollar if t == "mac"),
        sum(1 for t, _ in yollar if t == "kanal")))
    limit = {"mac": mac_limit, "kanal": kanal_limit}
    sayilan = {"mac": 0, "kanal": 0}
    ent, gorulen = [], set()
    for tur, y in yollar:
        if sayilan[tur] >= limit[tur]:
            continue
        sayilan[tur] += 1
        r = sayfadan_cek(y, tur)
        if r and r["url"] not in gorulen:
            gorulen.add(r["url"])
            ent.append(r)
        time.sleep(0.08)
    log("  ✓ beyazelma: %d embed yayın (%.0f sn)" % (len(ent), time.time() - t0))
    return ent


if __name__ == "__main__":
    import sys
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ent = cek()
    print("bitti —", len(ent), "yayın")
    for e in ent[:6]:
        print(" •", e["name"][:40], "|", e["group"], "|", e["url"][:70])
