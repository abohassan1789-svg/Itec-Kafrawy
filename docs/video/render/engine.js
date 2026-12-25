// محرّك حركة صغير: كل لقطة = seek(t) بتوقيت الصوت الأصلي ← نفس الصورة كل مرة، فينفع التصوير بالتوازي.
const E = {
  lin: k => k, out: k => 1 - Math.pow(1 - k, 3), in: k => k * k * k,
  io: k => k < .5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2,
  back: k => 1 + 2.4 * Math.pow(k - 1, 3) + 1.4 * Math.pow(k - 1, 2),
};
const tweens = new Map(), hooks = [];
const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
const prog = (t, t0, d, ease = 'out') => E[ease](clamp((t - t0) / d));
const $ = q => typeof q === 'string' ? document.querySelector(q) : q;

/** tw('#a', 3.7, .6, {o:[0,1], y:[40,0]}, 'back') — o شفافية · x,y بكسل · s تكبير · r درجات · blur · w عرض % */
function tw(q, t0, d, props, ease = 'out') {
  const el = $(q);
  if (!el) throw new Error('مفيش عنصر: ' + q);
  if (!tweens.has(el)) tweens.set(el, {});
  const all = tweens.get(el);
  for (const [p, [a, b]] of Object.entries(props)) (all[p] ||= []).push({ t0, d, a, b, ease });
}
const show = (q, t0, d = .5) => tw(q, t0, d, { o: [0, 1], y: [36, 0] });
const pop = (q, t0, d = .6) => tw(q, t0, d, { o: [0, 1], s: [.5, 1] }, 'back');
const hide = (q, t0, d = .4) => tw(q, t0, d, { o: [1, 0] });
const on = f => hooks.push(f);

function valueAt(list, t) {
  let v = list[0].a;
  for (const k of list) if (t >= k.t0) v = k.a + (k.b - k.a) * E[k.ease](clamp((t - k.t0) / k.d));
  return v;
}
function seek(t) {
  for (const [el, all] of tweens) {
    const v = {};
    for (const p in all) v[p] = valueAt(all[p], t);
    if ('o' in v) { el.style.opacity = clamp(v.o); el.style.visibility = v.o <= .001 ? 'hidden' : 'visible'; }
    if ('w' in v) el.style.width = v.w + '%';
    if ('blur' in v) el.style.filter = v.blur > .05 ? `blur(${v.blur}px)` : 'none';
    if ('x' in v || 'y' in v || 's' in v || 'r' in v)
      el.style.transform = `translate(${v.x || 0}px,${v.y || 0}px) rotate(${v.r || 0}deg) scale(${v.s ?? 1})`;
  }
  hooks.forEach(f => f(t));
}
const ready = () => { for (const all of tweens.values()) for (const p in all) all[p].sort((a, b) => a.t0 - b.t0); };
const money = n => n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const ICONS = {
  invoice: '<path d="M6 2h9l4 4v16l-3-2-2.500 2-2.500-2-2.500 2L6 20z"/><path d="M9 8h6M9 12h7M9 16h4"/>',
  box: '<path d="M12 2 3 7v10l9 5 9-5V7z"/><path d="M3 7l9 5 9-5M12 12v10M7.500 4.500l9 5"/>',
  cheque: '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M5 10h7M5 14h4M14 15c1-2 2 1 3-1s1 0 2 0"/>',
  cash: '<rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="12" cy="12" r="3"/><path d="M5.500 9v0M18.500 15v0"/>',
  cart: '<circle cx="9" cy="20" r="1.500"/><circle cx="18" cy="20" r="1.500"/><path d="M2 3h3l2.500 12h11l2-8H6"/>',
  truck: '<path d="M2 6h12v11H2zM14 10h4l4 4v3h-8z"/><circle cx="7" cy="18" r="2"/><circle cx="18" cy="18" r="2"/>',
  store: '<path d="M3 10 12 3l9 7v11H3z"/><path d="M8 21v-8h8v8M8 17h8"/>',
  safe: '<rect x="3" y="3" width="18" height="17" rx="2"/><circle cx="12" cy="11.500" r="4"/><path d="M12 7.500v2M12 13.500v2M8 11.500h2M14 11.500h2M6 20v2M18 20v2"/>',
  book: '<path d="M4 4a2 2 0 0 1 2-2h14v18H6a2 2 0 0 0-2 2z"/><path d="M4 20a2 2 0 0 1 2-2h14M9 7h7M9 11h5"/>',
  building: '<path d="M4 22V4l9-2v20M13 9h7v13M2 22h20"/><path d="M7 8h3M7 12h3M7 16h3M16 13h1M16 17h1"/>',
  key: '<circle cx="8" cy="15" r="5"/><path d="M12 11l9-9M17 6l3 3"/>',
  gear: '<circle cx="12" cy="12" r="3.500"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4M5 5l2.800 2.800M16.200 16.200 19 19M19 5l-2.800 2.800M7.800 16.200 5 19"/>',
  chart: '<path d="M3 3v18h18"/><path d="M7 17v-5M12 17V8M17 17V5"/>',
  lock: '<rect x="4" y="10" width="16" height="12" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 15v3"/>',
};
const icon = n => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.600" stroke-linecap="round" stroke-linejoin="round">${ICONS[n]}</svg>`;
