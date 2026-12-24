# MEHMETPLAY — Yayın Çekici Bot (kod-only)

Bot-kaynakları tarayıp yayın listelerini derler. **Listeler PRİVAT-repoda**
(`yayin-cekici-eski`, gizli) tutulur ve kişisel **Cloudflare-Worker kapısı**
(`cekici_kapisi.js`) ile SADECE anahtar sahibine servis edilir.

- Tarama: `actions_tur.py` (GitHub Actions, saatlik + anlık-dispatch)
- Veri-akışı: workflow → PRIVAT-repo pull/push (`VERI_TOKEN` secret)
- Kapı: `cekici_kapisi.js` (worker: /panel /admin /vip /f/ /tetikle /run)
