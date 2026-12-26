// مكتبة المشاهد المشتركة لكل الفصول. الأماكن بالبكسل على 1920×1080، والتوقيت بثانية الصوت الأصلي.
// a(فقرة، كلمة، مرة) = وقت الكلمة من cues · CUES وSHOTS وCH بيتحقنوا من render.py
const G = '#137A38', GD = '#0F6B30', RED = '#DC2626', BLUE = '#19569A', GOLD = '#C27C0E', NAVY = '#1F3A5F', PURPLE = '#6D28D9', MUT = '#64748B', INK = '#111827', TEAL = '#0E7490';
const TINT = { [G]: '#E7F6EC', [GD]: '#E7F6EC', [RED]: '#FDE8E8', [BLUE]: '#E6EFFA', [GOLD]: '#FDF1DC', [NAVY]: '#E5EBF3', [PURPLE]: '#F0E9FD', [MUT]: '#EEF2F6', [TEAL]: '#E0F2F7' };
Object.assign(ICONS, {
  user: '<circle cx="12" cy="8" r="4.500"/><path d="M3.500 21c1-5 4.500-7 8.500-7s7.500 2 8.500 7"/>',
  users: '<circle cx="9" cy="8" r="4"/><path d="M2 21c.6-5 3.500-7 7-7s6.400 2 7 7M16 4.500a4 4 0 0 1 0 7M18 14.500c2.400.8 3.700 3 4 6.500"/>',
  check: '<path d="M4 12.500 9.500 18 20 6.500"/>', x: '<path d="M6 6l12 12M18 6 6 18"/>',
  search: '<circle cx="10.500" cy="10.500" r="6.500"/><path d="M15.500 15.500 21 21"/>', bell: '<path d="M6 17V11a6 6 0 0 1 12 0v6l2 2H4zM10 21h4"/>',
  coin: '<circle cx="12" cy="12" r="9"/><path d="M15 9c-.6-1.300-1.700-1.800-3-1.800-1.700 0-3 .9-3 2.300 0 3.200 6 1.600 6 4.900 0 1.500-1.300 2.400-3 2.400-1.500 0-2.700-.7-3.200-2M12 5.500v13"/>',
  percent: '<path d="M19 5 5 19"/><circle cx="7.500" cy="7.500" r="2.500"/><circle cx="16.500" cy="16.500" r="2.500"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 2v5M16 2v5"/>', bank: '<path d="M3 10 12 4l9 6zM5 10v8M10 10v8M14 10v8M19 10v8M3 21h18"/>',
  car: '<path d="M3 16v-4l3-6h12l3 6v4zM3 12h18"/><circle cx="7" cy="17" r="2"/><circle cx="17" cy="17" r="2"/>', print: '<path d="M7 8V3h10v5M7 17H3V9h18v8h-4"/><rect x="7" y="14" width="10" height="7"/>',
  copy: '<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 8V3H3v13h5"/>', shield: '<path d="M12 2 4 5v6c0 6 3.500 9 8 11 4.500-2 8-5 8-11V5z"/>',
  db: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.700 3.600 3 8 3s8-1.300 8-3V5M4 12c0 1.700 3.600 3 8 3s8-1.300 8-3"/>', pc: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>',
  doc: '<path d="M6 2h9l4 4v16H6z"/><path d="M9 9h7M9 13h7M9 17h4"/>', edit: '<path d="M4 20l1-5L16 4l4 4L9 19zM14 6l4 4"/>', tree: '<rect x="9" y="2" width="6" height="5" rx="1"/><rect x="2" y="16" width="6" height="5" rx="1"/><rect x="16" y="16" width="6" height="5" rx="1"/><path d="M12 7v5M5 16v-4h14v4"/>',
  scale: '<path d="M12 3v18M7 21h10M4 7h16M4 7l-2.500 7h5zM20 7l-2.500 7h5z"/>', clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.500 2"/>', map: '<path d="M3 6l6-3 6 3 6-3v15l-6 3-6-3-6 3zM9 3v15M15 6v15"/>', eyeoff: '<path d="M3 3l18 18M10 6c5-1 9 2 11 6-.7 1.400-1.600 2.600-2.800 3.600M6 8c-1.300 1-2.400 2.400-3 4 2 4 6 7 11 6"/>', return: '<path d="M9 14 4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3"/>', id: '<rect x="2" y="5" width="20" height="14" rx="2"/><circle cx="8" cy="11" r="2.500"/><path d="M4.500 16c.6-1.600 2-2.200 3.500-2.200s2.900.6 3.500 2.200M14 10h5M14 14h4"/>',
});
const nrm = w => { w = w.replace(/[\u064b-\u0652\u0670\u0640]|[^\p{L}\p{N}]/gu, ''); for (const [x, y] of ['أا', 'إا', 'آا', 'ىي', 'ةه', 'ؤو', 'ئي']) w = w.replaceAll(x, y); return w; };
function a(p, word, n = 0) {
  if (word === undefined) return CUES[p - 1][0][1];
  const hits = CUES[p - 1].filter(([w]) => nrm(w).startsWith(nrm(word)));
  if (!hits[n]) throw new Error(`الفصل ${CH.no}: مفيش كلمة «${word}» رقم ${n} في الفقرة ${p}`);
  return hits[n][1];
}
const end = p => p < CUES.length ? CUES[p][0][1] : CH.dur;
let ids = 0, cur = null;                    // cur = المشهد اللي بيتبني

/** scene([من، إلى]، f) — dark = خلفية خضرا غامقة. العناصر جوه f بأوقاتها. */
function scene(range, f, { dark = false } = {}) {
  const [t0, t1] = typeof range === 'number' ? [a(range), end(range)] : range;
  const el = document.createElement('section'); el.className = 'scene' + (dark ? ' dark' : ''); $('#stage').append(el);
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); svg.setAttribute('class', 'lines'); el.append(svg);
  cur = { el, svg, t0, t1 };
  tw(el, t0 - .1, .35, { o: [0, 1] });
  if (t1 < CH.dur - .05) tw(el, t1 - .12, .35, { o: [1, 0], y: [0, -34] }, 'in');
  f(t0, t1);
}
function put(html, x, y, w, h, cls = '') {
  const el = document.createElement('div'); el.className = 'abs ' + cls; el.id = 'e' + ids++;
  el.style.cssText = `left:${x}px;top:${y}px;${w ? `width:${w}px;` : ''}${h ? `height:${h}px;` : ''}`;
  el.innerHTML = html; cur.el.append(el); return el;
}
const enter = (el, t, from = 'up') => {
  if (from === 'pop') pop(el, t); else tw(el, t, .55, { o: [0, 1], ...(from === 'right' ? { x: [160, 0] } : from === 'left' ? { x: [-160, 0] } : from === 'none' ? {} : { y: [44, 0] }) });
  return el;
};
const head = (txt, t = cur.t0, sub = '') => enter(put(`<h1>${txt}</h1>${sub ? `<p>${sub}</p>` : ''}`, 0, 52, 1920, 0, 'head'), t);
const text = (txt, x, y, w, size, { t = cur.t0, color = INK, weight = 700, align = 'center', from = 'up' } = {}) =>
  enter(put(txt, x, y, w, 0, 'txt'), t, from).style.cssText += `;font-size:${size}px;color:${color};font-weight:${weight};text-align:${align}`;
/** بطاقة: أيقونة + عنوان + سطر. small = أفقية. */
function card(ic, title, sub, x, y, w, h, { t = cur.t0, color = G, from = 'pop', row = false, size = 40, fill = false } = {}) {
  const el = put(`<div class="ic" style="background:${fill ? 'rgba(255,255,255,.18)' : TINT[color]};color:${fill ? '#fff' : color}">${ICONS[ic] ? icon(ic) : `<b>${ic}</b>`}</div><div class="tx"><b style="font-size:${size}px">${title}</b>${sub ? `<span style="font-size:${Math.round(size * .74)}px">${sub}</span>` : ''}</div>`, x, y, w, h, 'card kard' + (row ? ' row' : ''));
  if (fill) el.style.cssText += `;background:${color};color:#fff`;
  return enter(el, t, from);
}
const badge = (txt, x, y, w, { t = cur.t0, color = G, size = 40, from = 'pop', light = false } = {}) => {
  const el = put(txt, x, y, w, 0, 'badge'); el.style.cssText += `;font-size:${size}px;${light ? `background:${TINT[color]};color:${color}` : `background:${color};color:#fff`}`; return enter(el, t, from);
};
/** سهم من نقطة لنقطة بيترسم في وقته. bend = انحناء · dash = متقطّع ومتحرك */
function arrow(x1, y1, x2, y2, { t = cur.t0, color = G, w = 7, bend = 0, dash = false, tip = true, until } = {}) {
  const mx = (x1 + x2) / 2, my = (y1 + y2) / 2, L = Math.hypot(x2 - x1, y2 - y1), nx = -(y2 - y1) / L * bend, ny = (x2 - x1) / L * bend;
  const g = document.createElementNS('http://www.w3.org/2000/svg', 'g'), ang = Math.atan2(y2 - my - ny, x2 - mx - nx) * 180 / Math.PI;
  g.innerHTML = `<path d="M${x1} ${y1}Q${mx + nx} ${my + ny} ${x2} ${y2}" fill="none" stroke="${color}" stroke-width="${w}" stroke-linecap="round" pathLength="${dash ? '' : 1}"/>${tip ? `<path d="M-24 -17 2 0-24 17" transform="translate(${x2},${y2}) rotate(${ang})" fill="none" stroke="${color}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>` : ''}`;
  cur.svg.append(g); const [p, h] = g.children; if (!dash) p.style.strokeDasharray = '1 1'; else { p.removeAttribute('pathLength'); p.style.strokeDasharray = '4 18'; }
  on(T => { const k = prog(T, t, .5, 'io'), off = until ? 1 - prog(T, until, .3) : 1; g.style.opacity = k <= 0 ? 0 : (dash ? k : 1) * off; p.style.strokeDashoffset = dash ? -T * 40 : 1 - k; if (h) h.style.opacity = k > .85 ? 1 : 0; });
}
/** عنصر بيتحرك من مكان لمكان (صندوق · فلوس · مستند) */
function fly(ic, from, to, t, d = 1, { color = G, size = 110, stay = false, label = '' } = {}) {
  const el = put(`<div class="ic" style="background:${color};color:#fff">${icon(ic)}</div>${label ? `<b>${label}</b>` : ''}`, from[0] - size / 2, from[1] - size / 2, size, 0, 'fly');
  el.querySelector('.ic').style.cssText += `;width:${size}px;height:${size}px;padding:${size * .22}px`;
  tw(el, t, .25, { o: [0, 1], s: [.4, 1] }); tw(el, t + .15, d, { x: [0, to[0] - from[0]], y: [0, to[1] - from[1]] }, 'io');
  if (!stay) tw(el, t + d, .3, { o: [1, 0], s: [1, .5] }); return el;
}
/** رقم بيعدّ. steps = [[وقت، قيمة]…] */
function count(steps, x, y, w, size, { color = INK, dec = 0, pre = '', suf = '', align = 'center', t = steps[0][0], d = .8 } = {}) {
  const el = put('', x, y, w, 0, 'txt'); el.style.cssText += `;font-size:${size}px;color:${color};font-weight:700;text-align:${align}`; enter(el, t, 'none');
  on(T => { let v = steps[0][1]; for (let i = 1; i < steps.length; i++) v += (steps[i][1] - steps[i - 1][1]) * prog(T, steps[i][0], d, 'io');
    el.innerHTML = `<span class="num">${pre}${v.toLocaleString('en-US', { minimumFractionDigits: dec, maximumFractionDigits: dec })}${suf}</span>`; });
  return el;
}
/** جدول: cols = [[عنوان، عرض fr]…] · rows = [[خلايا…، وقت، ستايل]] */
function table(title, cols, rows, x, y, w, { t = cur.t0, size = 34, color = G, from = 'left' } = {}) {
  const tpl = cols.map(c => c[1] + 'fr').join(' '), cell = c => /^[-+()\d.,%\s✓]+$/.test(c) && c ? `<span class="num">${c}</span>` : `<span>${c}</span>`;
  const el = put(`${title ? `<h2 style="background:${color};font-size:${size * 1.2}px">${title}</h2>` : ''}<div class="tr th" style="grid-template-columns:${tpl}">${cols.map(c => `<span>${c[0]}</span>`).join('')}</div>`, x, y, w, 0, 'card tbl');
  el.style.fontSize = size + 'px'; enter(el, t, from);
  rows.forEach(([cells, rt, st = '']) => { const r = document.createElement('div'); r.className = 'tr'; r.style.cssText = `grid-template-columns:${tpl};${st}`; r.innerHTML = cells.map(cell).join(''); el.append(r); tw(r, rt ?? t + .3, .4, { o: [0, 1], x: [-40, 0] }); });
  return el;
}
const TOTAL = 'font-weight:700;background:#ECFDF3;color:#0F6B30';
/** قايمة نقط على اليمين جنب نافذة البرنامج: [[وقت، أيقونة، عنوان، شرح، لون]] */
function points(list, { x = 1370, y = 210, w = 480, gap = 24, h = 138, size = 36 } = {}) { list.forEach(([t, ic, title, sub, color = G], i) => card(ic, title, sub, x, y + i * (h + gap), w, h, { t, color, from: 'right', row: true, size })); }
const user = (name, x, y, { t = cur.t0, color = G, size = 170, icon: ic = 'user' } = {}) => enter(put(`<div class="ic" style="background:${color};color:#fff;width:${size}px;height:${size}px;border-radius:50%;padding:${size * .22}px;margin:auto">${icon(ic)}</div><p>${name}</p>`, x - 160, y, 320, 0, 'who'), t, 'pop');

// ---- شكل كل فصل: كارت البداية + اسم الفصل وشريط التقدم تحت
function frame() {
  const c = $('#card'); c.innerHTML = `<div class="dots"></div><div id="cn">${CH.no}</div><div id="ct">${CH.title}</div><div id="cl"></div>`;
  tw('#cn', -1.6, .5, { o: [0, 1], s: [.6, 1] }, 'back'); tw('#ct', -1.35, .5, { o: [0, 1], y: [50, 0] }); on(t => { $('#cl').style.width = 420 * prog(t, -1.3, .8) + 'px'; });
  tw('#card', .15, .55, { o: [1, 1], y: [0, -1100] }, 'in');
  $('#foot').innerHTML = `<span><b>A-H CODE</b> • ${CH.title}</span><i><u></u></i>`; const u = $('#foot u'); on(t => { u.style.width = Math.round(clamp(CH.from + Math.max(0, t) / CH.dur * CH.part) * 1920) + 'px'; });
}

// ---- walk: شاشات البرنامج الحقيقية خطوة بخطوة بالماوس (STEPS من play.py)
const CURSOR = '<svg viewBox="0 0 28 40"><path d="M3 2v29l7-6.500 4.500 11 5-2-4.500-10.700H25z" fill="#111827" stroke="#fff" stroke-width="2.400" stroke-linejoin="round"/></svg>';
/** خطوات الجمل من p0 لـ p1، وكل شاشة نافذة لوحدها. until = الشاشة الأخيرة تختفي إمتى · small = عرض نافذة صغيرة (الدخول)
 *  vh = ارتفاع الجزء اللي باين (ريل طولي: التقريب بيتحسب من مقاس العنصر) · k = تكبير الماوس والكلام · bar = ارتفاع الشريط */
function walk(p0, p1, { from = cur.t0, until = cur.t1, w = 1720, y = 12, vh = 0, k = 1, bar = 40 } = {}) {
  const all = STEPS.filter(s => s.p >= p0 && s.p <= p1), groups = [];
  all.forEach(s => { const g = groups.at(-1); if (g && g[0].win === s.win) g.push(s); else groups.push([s]); });
  groups.forEach((g, i) => {
    const t0 = i ? Math.max(groups[i - 1].at(-1).t + .55, g[0].t - 1.3) : from, t1 = i < groups.length - 1 ? Math.max(g.at(-1).t + .55, groups[i + 1][0].t - 1.3) : until;
    windowOf(g, t0, t1, w, y, vh, k, bar);
  });
}
const SW = window.WIDTH ?? 1920;
function windowOf(g, t0, t1, w, y, vh, ui, bar) {
  const [W, H] = g[0].size, h = Math.round(w * H / W), top = vh ? y : y + Math.max(0, (1010 - h - 40) / 2), view = vh || h, zMin = view / h;
  const el = put(`<div class="bar"><i></i><i></i><i></i><span>${g[0].win}</span></div><div class="view" style="height:${view}px"><div class="layer" style="height:${h}px"></div></div>`, (SW - w) / 2, top, w, view + bar, 'win');
  tw(el, t0, .5, { o: [0, 1], s: [.96, 1], y: [26, 0] }); if (t1 < CH.dur - .1) tw(el, t1 - .05, .4, { o: [1, 0], s: [1, .97] }, 'in');
  const layer = el.querySelector('.layer'), shown = [];                     // [وقت، صورة، مكان الكتابة أو null]
  const add = (t, shot, box) => { if (shown.at(-1)?.shot === shot) return; const im = document.createElement('img'); im.src = `${SHOTS}/${shot}.jpg`; im.className = 'pic'; layer.append(im); shown.push({ t, shot, box, im }); };
  add(-99, g[0].shot);
  g.forEach((s, i) => { add(s.t - Math.min(s.early ?? .05, i ? Math.max(.05, s.t - g[i - 1].t - .45) : 9), s.shot); add(s.t + .16, s.after, s.kind === 'type' ? s.rect : null); });
  const marks = g.map((s, i) => { const next = g[i + 1], m = document.createElement('div'), r = s.rect, px = .003, py = .005, low = r[1] + r[3] > .84; m.className = 'mark';
    m.style.cssText = `left:${(r[0] - px) * 100}%;top:${(r[1] - py) * 100}%;width:${(r[2] + 2 * px) * 100}%;height:${(r[3] + 2 * py) * 100}%`;
    if (s.label) m.innerHTML = `<em class="${low || (vh && r[1] >= .14) ? 'up' : vh ? (r[3] > .5 ? 'in' : 'down') : ''}${vh && r[2] > .55 ? ' mid' : r[0] + r[2] < .2 ? ' lft' : ''}">${s.label}</em>`; layer.append(m);
    return { m, a: s.t - .12, b: Math.min(s.t + (s.kind !== 'click' ? 2.6 : s.focus && !next?.focus ? .3 : 1.1), next ? next.t - Math.max(.3, next.early ?? 0) : t1) }; });
  const ring = document.createElement('div'); ring.className = 'ring'; layer.append(ring);
  const mouse = document.createElement('div'); mouse.className = 'mouse'; mouse.innerHTML = CURSOR; layer.append(mouse);
  const at = s => { const r = s.rect; return [r[0] + r[2] * (r[2] > .3 ? .62 : .5), r[1] + r[3] * (r[3] > .2 ? .4 : vh ? .9 : .55)]; };
  const fit = f => clamp(Math.min(.86 / f[2], .6 * zMin / f[3]), zMin, 3.4);
  const cam = [[-99, .5, .5, zMin]]; g.forEach((s, i) => { const z = vh ? Math.min(fit(s.rect), s.focus ? 2.1 : 9) : s.zoom ?? (w < 1400 ? 1 : 1.38), gap = i ? s.t - g[i - 1].t : 9; const f = vh ? s.rect : s.focus ?? s.rect; cam.push([s.t - Math.min(.95, gap * .7), f[0] + f[2] / 2, f[1] + f[3] / 2, z, Math.min(.95, gap * .7)]); });
  on(T => {
    if (T < t0 - .2 || T > t1 + .6) return;
    for (const { t, box, im } of shown) {
      const k = clamp((T - t) / (box ? .7 : .16)); im.style.visibility = k > 0 ? 'visible' : 'hidden'; im.style.opacity = box ? 1 : k;
      im.style.clipPath = box && k < 1 ? `inset(${box[1] * 100}% ${(1 - box[0] - box[2] * 1) * 100}% ${(1 - box[1] - box[3]) * 100}% ${(box[0] + box[2] * (1 - k)) * 100}%)` : 'none';
    }
    let [, cx, cy, z] = cam[0]; for (let i = 1; i < cam.length; i++) { const k = prog(T, cam[i][0], cam[i][4], 'io'); cx += (cam[i][1] - cx) * k; cy += (cam[i][2] - cy) * k; z += (cam[i][3] - z) * k; }
    cx = clamp(cx, .5 / z, 1 - .5 / z); cy = clamp(cy, .5 * zMin / z, 1 - .5 * zMin / z);
    layer.style.transform = `translate(${((.5 - cx * z) * w).toFixed(2)}px,${((.5 * zMin - cy * z) * h).toFixed(2)}px) scale(${z.toFixed(4)})`;
    layer.style.setProperty('--z', (ui / z).toFixed(4));
    for (const b of marks) { const o = clamp((T - b.a) / .18) * (1 - clamp((T - b.b) / .2)); b.m.style.opacity = o; b.m.style.visibility = o ? 'visible' : 'hidden'; }
    let x = .55, yy = .72; g.forEach((s, i) => { const gap = i ? s.t - g[i - 1].t : 9, d = Math.min(.8, gap * .65), k = prog(T, s.t - d, d, 'io'), q = at(s); x += (q[0] - x) * k; yy += (q[1] - yy) * k; });
    const hit = g.find(s => s.kind !== 'point' && T >= s.t && T < s.t + .5), c = hit ? (T - hit.t) / .5 : 1;
    mouse.style.left = x * 100 + '%'; mouse.style.top = yy * 100 + '%'; mouse.style.transform = `scale(${((1 - (hit ? Math.sin(Math.PI * Math.min(1, c * 2)) * .2 : 0)) * ui / z).toFixed(4)})`;
    ring.style.left = x * 100 + '%'; ring.style.top = yy * 100 + '%'; ring.style.opacity = hit ? 1 - c : 0; ring.style.transform = `translate(-50%,-50%) scale(${((.3 + c * 1.1) * ui / z).toFixed(4)})`;
  });
}
