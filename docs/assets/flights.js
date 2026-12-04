/* 機票追蹤儀表板：讀 flights/data.json（scripts/flights/track.py 產生），畫低價清單、假期 × 目的地矩陣、價格走勢 */
(() => {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const nt = p => 'NT$' + Math.round(p).toLocaleString('en-US');
  const md = iso => iso.slice(5).replace('-', '/');
  const mean = a => a.reduce((s, x) => s + x, 0) / a.length;
  const sd = a => { const m = mean(a); return Math.sqrt(a.reduce((s, x) => s + (x - m) ** 2, 0) / (a.length - 1)); };

  let D;

  // 和 track.py 的 zscore / threshold 同一套規則
  function stats(rows, dest) {
    const hist = rows.slice(0, -1).map(r => Math.log(r[1]));
    const price = rows[rows.length - 1][1];
    const c = D.config;
    const n = hist.length < c.min_samples ? null : dest.n + (hist.length < c.mature_samples ? c.n_young_extra : 0);
    let z = null, m = null, s = null;
    if (hist.length >= 2) {
      m = mean(hist); s = sd(hist);
      if (s > 0) z = (Math.log(price) - m) / s;
    }
    return { price, z, n, samples: hist.length, mean: m, sd: s, cheap: z != null && n != null && z <= -n };
  }

  function combosOf(code, hstart) {
    const dest = D.destinations.find(d => d.code === code);
    return Object.entries(D.series)
      .filter(([k, rows]) => k.startsWith(`${code}|${hstart}|`) && rows[rows.length - 1][0] === D.updated)
      .map(([k, rows]) => {
        const [dep, ret] = k.split('|')[2].split('_');
        return { key: k, rows, dest, dep, ret, flights: rows[rows.length - 1][2], ...stats(rows, dest) };
      });
  }

  // 一格的代表：有 z 的取 z 最低（和 issue 一致），否則取最便宜
  function best(list) {
    if (!list.length) return null;
    const withZ = list.filter(c => c.z != null);
    return withZ.length ? withZ.reduce((a, b) => (b.z < a.z ? b : a)) : list.reduce((a, b) => (b.price < a.price ? b : a));
  }

  const bucket = c => (c.z == null || c.n == null) ? 'na'
    : c.cheap ? 'c2' : c.z <= -0.5 ? 'c1' : c.z < 0.5 ? 'mid' : c.z < 1.5 ? 'e1' : 'e2';

  const gf = (code, dep, ret) => 'https://www.google.com/travel/flights?q=' +
    encodeURIComponent(`Flights to ${code} from ${D.config.origin[0]} on ${dep} through ${ret} nonstop`);

  const zText = c => c.z == null ? '—' : c.z.toFixed(2);

  function render() {
    const last = D.runs[D.runs.length - 1];
    $('meta').textContent = `${D.config.origin.join('/')} 出發・更新 ${D.updated}` +
      (last && last.failed ? `・⚠️ 這次 ${last.failed} 筆抓取失敗` : '');

    const cells = [];
    for (const d of D.destinations) for (const h of D.holidays) {
      const b = best(combosOf(d.code, h.start));
      if (b) cells.push({ d, h, b });
    }

    const deals = cells.filter(x => x.b.cheap).sort((a, b) => a.b.z - b.b.z);
    $('deals').innerHTML = deals.length
      ? '<ul class="deals">' + deals.map(({ d, h, b }) =>
          `<li><button type="button" data-code="${d.code}" data-h="${h.start}">✓ <strong>${esc(h.name)}</strong> ${esc(d.name)}・${nt(b.price)}・z ${zText(b)}</button></li>`).join('') + '</ul>'
      : '<p class="note">目前沒有低於門檻的。</p>';

    $('legend').innerHTML = [['c2', '低於門檻 ✓'], ['c1', '偏低'], ['mid', '一般'], ['e1', '偏高'], ['e2', '很貴'], ['na', '累積中']]
      .map(([k, t]) => `<span><i class="sw b-${k}"></i>${t}</span>`).join('');

    const byKey = Object.fromEntries(cells.map(x => [`${x.d.code}|${x.h.start}`, x.b]));
    $('matrix').innerHTML =
      '<thead><tr><th scope="col">目的地</th>' + D.holidays.map(h =>
        `<th scope="col">${esc(h.name)}<small>${md(h.start)}–${md(h.end)}・${h.days} 天</small></th>`).join('') + '</tr></thead><tbody>' +
      D.destinations.map(d => `<tr><th scope="row">${esc(d.name)}<small>${d.code}</small></th>` + D.holidays.map(h => {
        const b = byKey[`${d.code}|${h.start}`];
        if (!b) return '<td class="empty">—</td>';
        const tip = `${d.name} ${h.name}：${nt(b.price)}，z ${zText(b)}，樣本 ${b.samples}`;
        return `<td class="b-${bucket(b)}"><button type="button" data-code="${d.code}" data-h="${h.start}" title="${esc(tip)}">` +
          `${b.cheap ? '✓ ' : ''}${Math.round(b.price / 100) / 10}k<small>${b.n == null ? '累積中' : 'z ' + zText(b)}</small></button></td>`;
      }).join('') + '</tr>').join('') + '</tbody>';

    $('runs').innerHTML = '<p class="note">' + D.runs.slice(-10).reverse().map(r =>
      `${r.date}：${r.ok} 成功${r.failed ? `・<strong>${r.failed} 失敗</strong>` : ''}`).join('<br>') + '</p>';
  }

  function detail(code, hstart, key) {
    const h = D.holidays.find(x => x.start === hstart);
    const list = combosOf(code, hstart).sort((a, b) => a.dep.localeCompare(b.dep) || a.ret.localeCompare(b.ret));
    const sel = list.find(c => c.key === key) || best(list);
    const el = $('detail');
    el.hidden = false;
    el.innerHTML = `<h2>${esc(sel.dest.name)}・${esc(h.name)}</h2>
      <table class="combos"><thead><tr><th>去 → 回</th><th>現價</th><th>z</th><th>樣本</th><th>航班</th></tr></thead><tbody>` +
      list.map(c => `<tr class="${c === sel ? 'is-sel' : ''}"><td><button type="button" data-code="${code}" data-h="${hstart}" data-key="${esc(c.key)}">${md(c.dep)} → ${md(c.ret)}</button></td>` +
        `<td>${nt(c.price)}</td><td>${c.n == null ? '累積中' : (c.cheap ? '✓ ' : '') + zText(c)}</td><td>${c.samples}</td>` +
        `<td>${esc(c.flights)} <a href="${gf(code, c.dep, c.ret)}" target="_blank" rel="noopener">Google Flights</a></td></tr>`).join('') +
      '</tbody></table>' + chart(sel);
    el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    bindChart(el.querySelector('.chart'), sel);
  }

  // 單一序列折線＋平均線＋門檻線（單軸）
  const W = 640, H = 220, P = { l: 56, r: 72, t: 12, b: 26 };
  function geom(c) {
    const t = c.rows.map(r => Date.parse(r[0]));
    const avg = c.mean != null ? Math.exp(c.mean) : null;
    const thr = c.mean != null && c.sd && c.n != null ? Math.exp(c.mean - c.n * c.sd) : null;
    const ys = c.rows.map(r => r[1]).concat([avg, thr].filter(v => v != null));
    let lo = Math.min(...ys), hi = Math.max(...ys);
    const pad = (hi - lo || hi * 0.1) * 0.1; lo -= pad; hi += pad;
    const t0 = t[0], t1 = t[t.length - 1] === t0 ? t0 + 864e5 : t[t.length - 1];
    const x = v => P.l + (v - t0) / (t1 - t0) * (W - P.l - P.r);
    const y = v => P.t + (hi - v) / (hi - lo) * (H - P.t - P.b);
    return { t, x, y, avg, thr, lo, hi };
  }

  function chart(c) {
    const g = geom(c);
    const pts = c.rows.map((r, i) => [g.x(g.t[i]), g.y(r[1])]);
    const ref = (v, cls, label) => v == null ? '' :
      `<line class="${cls}" x1="${P.l}" x2="${W - P.r}" y1="${g.y(v)}" y2="${g.y(v)}"/>` +
      `<text class="ref-label" x="${W - P.r + 6}" y="${g.y(v) + 4}">${label}</text>`;
    const ticks = [g.lo, (g.lo + g.hi) / 2, g.hi].map(v =>
      `<line class="grid" x1="${P.l}" x2="${W - P.r}" y1="${g.y(v)}" y2="${g.y(v)}"/><text class="axis" x="${P.l - 6}" y="${g.y(v) + 4}" text-anchor="end">${Math.round(v / 100) / 10}k</text>`).join('');
    return `<figure class="chart-fig"><figcaption>${md(c.dep)} → ${md(c.ret)} 的價格走勢（查詢日 × 來回總價）</figcaption>
      <div class="chart-box"><svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="價格走勢，共 ${c.rows.length} 筆">
      ${ticks}
      ${ref(g.avg, 'ref-avg', '平均')}
      ${ref(g.thr, 'ref-thr', `−${c.n?.toFixed(1)}σ`)}
      <polyline class="line" points="${pts.map(p => p.join(',')).join(' ')}"/>
      ${pts.map(p => `<circle class="dot" cx="${p[0]}" cy="${p[1]}" r="${pts.length > 40 ? 0 : 3}"/>`).join('')}
      <text class="axis" x="${P.l}" y="${H - 6}">${md(c.rows[0][0])}</text>
      <text class="axis" x="${W - P.r}" y="${H - 6}" text-anchor="end">${md(c.rows[c.rows.length - 1][0])}</text>
      <line class="cross" y1="${P.t}" y2="${H - P.b}" visibility="hidden"/><circle class="hover-dot" r="5" visibility="hidden"/>
      <rect class="hit" x="${P.l}" y="0" width="${W - P.l - P.r}" height="${H}"/>
      </svg><div class="tip" hidden></div></div></figure>`;
  }

  function bindChart(svg, c) {
    const g = geom(c), tip = svg.nextElementSibling;
    const cross = svg.querySelector('.cross'), dot = svg.querySelector('.hover-dot');
    const hide = () => { tip.hidden = true; cross.setAttribute('visibility', 'hidden'); dot.setAttribute('visibility', 'hidden'); };
    svg.querySelector('.hit').addEventListener('pointermove', e => {
      const box = svg.getBoundingClientRect();
      const vx = (e.clientX - box.left) / box.width * W;
      let i = 0;
      g.t.forEach((t, j) => { if (Math.abs(g.x(t) - vx) < Math.abs(g.x(g.t[i]) - vx)) i = j; });
      const px = g.x(g.t[i]), py = g.y(c.rows[i][1]);
      cross.setAttribute('x1', px); cross.setAttribute('x2', px); cross.setAttribute('visibility', 'visible');
      dot.setAttribute('cx', px); dot.setAttribute('cy', py); dot.setAttribute('visibility', 'visible');
      tip.hidden = false;
      tip.innerHTML = `<strong>${c.rows[i][0]}</strong><br>${nt(c.rows[i][1])}<br><small>${esc(c.rows[i][2])}</small>`;
      const left = px / W * box.width;
      tip.style.left = Math.min(Math.max(left, 70), box.width - 70) + 'px';
      tip.style.top = (py / H * box.height) + 'px';
    });
    svg.querySelector('.hit').addEventListener('pointerleave', hide);
  }

  document.addEventListener('click', e => {
    const b = e.target.closest('button[data-code]');
    if (b) detail(b.dataset.code, b.dataset.h, b.dataset.key);
  });

  fetch('data.json', { cache: 'no-cache' })
    .then(r => r.json())
    .then(d => { D = d; render(); })
    .catch(() => { $('meta').textContent = '還沒有資料（scripts/flights/track.py 跑過一次才會有）'; });
})();
