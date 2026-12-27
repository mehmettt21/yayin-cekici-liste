// MEHMETPLAY — Kişisel-KAPI Worker (v120g)
// ============================================================
// TÜM yayın-verisi PRIVAT GitHub-reposundan (yayin-cekici-eski)
// server-side GH_TOKEN ile okunur — anahtarsız kimse-alamaz.
// Giriş: herhangi-sayfa?k=ANAHTAR  → cookie-set (sonra-sorulmaz)
// Uçlar: /panel /admin /vip/* /f/DOSYA(GET|PUT|DELETE) /tetikle /run /ping
// Secrets: GH_TOKEN (classic), VERI_ANAHTAR (MP-...), VERI_REPO (ops), PANEL_REPO (ops)
// ============================================================
export default {
  async fetch(req, env) {
    const u = new URL(req.url);
    const CORS = {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Headers': '*',
      'Access-Control-Allow-Methods': 'GET,PUT,POST,DELETE,OPTIONS'
    };
    if (req.method === 'OPTIONS') return new Response(null, { headers: CORS });
    const jso = (d, extra, kod) => new Response(JSON.stringify(d), {
      status: kod || 200, headers: Object.assign({'Content-Type': 'application/json'}, CORS, extra || {})
    });

    if (u.pathname === '/ping') return jso({ ok: true, ad: 'MEHMETPLAY-KAPI', surum: 1 });

    const k = u.searchParams.get('k') || '';
    const cok = ((req.headers.get('Cookie') || '').match(/(?:^|;\s*)mpk=([^;]+)/) || [])[1] || '';
    // v122: PATH-ANAHTAR — /<VERI_ANAHTAR>/get.php şeklinde-yol-içinde-anahtar
    // (Xtream-API-appleri host'a-path-koyar; cookie/query-KULLANAMAZ)
    // v122d: KISA-KOD alias — /KISA_KOD/get.m3u gibi-KISA-linkler (secret'ta-tanımlı)
    // v122e: segment-PATH-İN-HERHANGİ-BİR-YERİNDE-olabilir (app-ön-ekleri-toleranslı)
    const _strip = (ad) => {
      const i = u.pathname.indexOf('/' + ad + '/');
      if (i >= 0) {
        u.pathname = u.pathname.slice(i + ad.length + 1);
        if (!u.pathname.startsWith('/')) u.pathname = '/' + u.pathname;
        return true;
      }
      return false;
    };
    let pathK = '';
    if (env.VERI_ANAHTAR && _strip(env.VERI_ANAHTAR)) pathK = env.VERI_ANAHTAR;
    else if (env.KISA_KOD && _strip(env.KISA_KOD)) pathK = env.VERI_ANAHTAR;
    // v122e: .m3u_plus-uzantısı → .m3u (Xtream-alışkanlığı; get.m3u_plus dahil)
    if (/\.m3u_plus$/i.test(u.pathname)) u.pathname = u.pathname.replace(/\.m3u_plus$/i, '.m3u');
    const okKey = (k && k === env.VERI_ANAHTAR) || (cok && cok === env.VERI_ANAHTAR) || (pathK && pathK === env.VERI_ANAHTAR);
    // v122g: Xtream-KİMLİK-fallback — eski-panel-formu-(username=yayin&password=…)
    // app-kayıtlarında-anahtarsız-kaldıysa-BİLE-geçer (kimlik-kadar-güçlü-credential)
    if (!okKey && u.searchParams.get('username') === 'yayin' && u.searchParams.get('password') === 'cekici6703') {
      // geçerli-Xtream-kimliği → anahtar-sayılır
    } else if (!okKey) return jso({ hata: 'kapi-kilitli — k=ANAHTAR gerekli' }, null, 403);
    const AUTH = { 'Set-Cookie': 'mpk=' + env.VERI_ANAHTAR + '; Path=/; Max-Age=31536000; SameSite=Lax' };

    const repo = env.VERI_REPO || 'mehmettt21/yayin-cekici-eski';
    const panelRepo = env.PANEL_REPO || 'mehmettt21/yayin-cekici-liste';
    const GH = { 'Authorization': 'Bearer ' + (env.GH_TOKEN || ''), 'User-Agent': 'mp-kapi', 'Accept': 'application/vnd.github+json' };
    const api = (yol, opt) => fetch('https://api.github.com' + yol, Object.assign({ headers: GH }, opt || {}));

    // ── özel uçlar ──────────────────────────────────────────────
    if (u.pathname === '/tetikle') {
      if (req.method !== 'POST') return jso({ hata: 'POST-gerekli' }, null, 405);
      let g = {}; try { g = await req.json(); } catch (e) {}
      const r = await api('/repos/' + panelRepo + '/actions/workflows/kaynak-ekle.yml/dispatches', {
        method: 'POST',
        body: JSON.stringify({ ref: 'main', inputs: { url: g.url || '', sil: g.sil || '', vod: g.vod || '', arsiv: g.arsiv || '', httpmod: g.httpmod || '', hizli: g.hizli || '' } })
      });
      return jso({ ok: r.status === 204, kod: r.status }, AUTH);
    }
    if (u.pathname === '/run') {
      const r = await api('/repos/' + panelRepo + '/actions/workflows/kaynak-ekle.yml/runs?per_page=1');
      try {
        const d = await r.json();
        const run = (d.workflow_runs || [])[0] || null;
        return jso({ run: run ? { status: run.status, conclusion: run.conclusion, created_at: run.created_at } : null }, AUTH);
      } catch (e) { return jso({ run: null }, AUTH); }
    }

    // ── dosya-yaz (PUT) ────────────────────────────────────────
    if (req.method === 'PUT') {
      const yol = decodeURIComponent(u.pathname.replace(/^\/f\//, ''));
      if (!yol || yol.includes('..')) return jso({ hata: 'kotu-yol' }, null, 400);
      const metin = await req.text();
      const b64 = btoa(unescape(encodeURIComponent(metin)));
      let sha = null;
      const g = await api('/repos/' + repo + '/contents/' + yol + '?ref=main');
      if (g.status === 200) { try { sha = (await g.json()).sha; } catch (e) {} }
      const p = await api('/repos/' + repo + '/contents/' + yol, {
        method: 'PUT',
        body: JSON.stringify({ message: 'kapi-yaz ' + yol + ' ' + new Date().toISOString().slice(0, 19), content: b64, branch: 'main', sha: sha || undefined })
      });
      return jso({ ok: p.status === 200 || p.status === 201, kod: p.status }, AUTH);
    }
    if (req.method === 'DELETE') {
      const yol = decodeURIComponent(u.pathname.replace(/^\/f\//, ''));
      const g = await api('/repos/' + repo + '/contents/' + yol + '?ref=main');
      if (g.status !== 200) return jso({ ok: false, kod: g.status }, AUTH);
      const sha = (await g.json()).sha;
      const p = await api('/repos/' + repo + '/contents/' + yol, {
        method: 'DELETE',
        body: JSON.stringify({ message: 'kapi-sil ' + yol, sha: sha, branch: 'main' })
      });
      return jso({ ok: p.status === 200, kod: p.status }, AUTH);
    }

    // ── dosya-okuma (GET) — panel/admin/vip/her-dosya ──────────
    let yol = decodeURIComponent(u.pathname).replace(/^\/+/, '');
    if (yol.startsWith('f/')) yol = yol.slice(2);   // v120g2: /f/önek-sıyır (GET-kolu-bug-fix)
    if (u.pathname === '/panel') yol = 'index.html';
    if (u.pathname === '/admin') yol = 'admin.html';
    // v122: Xtream-API-appleri-için-kök-rotalar (statik-emülasyon-dosyaları)
    if (u.pathname === '/get.php' || u.pathname === '/get.m3u') yol = 'get.php';
    if (u.pathname === '/player_api.php') yol = 'player_api.php';
    if (yol === 'vip' || yol === 'vip/') yol = 'vip/index.html';
    if (!yol) yol = 'index.html';
    if (yol.includes('..')) return jso({ hata: 'kotu-yol' }, null, 400);
    const r = await api('/repos/' + repo + '/contents/' + encodeURI(yol) + '?ref=main', {
      headers: Object.assign({}, GH, { 'Accept': 'application/vnd.github.raw' })
    });
    if (r.status !== 200) return jso({ hata: 'dosya-yok', yol: yol }, AUTH, 404);
    // v123 HIZ-ÖNBELLEĞİ — GH-contents-API ~0.5-1.5s/istek yavaş; izolate-içi
    // cache: m3u/json-45sn · html/js/css-10dk → sayfa-açılış/sekme-ağır-lığı-SON
    const _DC = globalThis.__dCache = globalThis.__dCache || new Map();
    const _cttl = /\.(m3u|json|php)$/i.test(yol) ? 45000 : 600000;
    const _hit = _DC.get(yol);
    if (_hit && Date.now() - _hit.t < _cttl) {
      const mime0 = MIME[(yol.toLowerCase().match(/\.[a-z0-9]+$/) || [''])[0]] || 'application/octet-stream';
      return new Response(_hit.b, { headers: Object.assign({ 'Content-Type': mime0, 'Cache-Control': 'no-store', 'Access-Control-Allow-Origin': '*', 'X-Cache': 'HIT' }, AUTH) });
    }
    const govde = await r.arrayBuffer();
    if (govde.byteLength < 9 * 1024 * 1024) {
      if (_DC.size > 40) _DC.clear();
      _DC.set(yol, { t: Date.now(), b: govde });
    }
    const alt = yol.toLowerCase();
    const MIME = {
      '.html': 'text/html; charset=utf-8', '.m3u': 'audio/x-mpegurl', '.m3u8': 'audio/x-mpegurl', '.m3u_plus': 'audio/x-mpegurl',
      '.json': 'application/json', '.php': 'text/plain; charset=utf-8', '.txt': 'text/plain; charset=utf-8',
      '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.jpg': 'image/jpeg',
      '.svg': 'image/svg+xml', '.webmanifest': 'application/manifest+json', '.webp': 'image/webp',
      '.ico': 'image/x-icon', '.xml': 'application/xml', '.apk': 'application/vnd.android.package-archive',
      '.wgt': 'application/widget'
    };
    const mime = MIME[(alt.match(/\.[a-z0-9]+$/) || [''])[0]] || 'application/octet-stream';
    return new Response(govde, {
      headers: Object.assign({
        'Content-Type': mime,
        'Cache-Control': 'no-store',
        'Access-Control-Allow-Origin': '*'
      }, AUTH)
    });
  }
};
