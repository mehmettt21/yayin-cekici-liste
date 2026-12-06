// Yayın Çekici — Cloudflare Worker relay (https://…workers.dev)
// PC'siz, internetten-çalışan https relay: workers.dev → Create Worker → yapıştır → Deploy
// Adresi sitede 🎨 Görünüm kartındaki "🌐 Kişisel relay" alanına gir.
export default {
  async fetch(req) {
    const u = new URL(req.url);
    if (u.pathname === '/ping')
      return new Response(JSON.stringify({ok:true,ad:'YayinCekici Worker',surum:3,https:false}),{headers:{'Access-Control-Allow-Origin':'*','Content-Type':'application/json'}});
    const hedef = u.searchParams.get('url');
    if (!hedef) return new Response('url param gerekli', { status: 400 });
    const r = await fetch(hedef, { headers: { 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139 Safari/537.36' } });
    const h = new Headers(r.headers);
    h.set('Access-Control-Allow-Origin', '*');
    return new Response(r.body, { status: r.status, headers: h });
  }
}
