// ريل طولي 1080×1920: جملة شدّ في الأول ← نفس شاشات الفصل بتقريب أكبر ← ترجمة كلمة بكلمة ← ختام. REEL من reels.py
const T0 = a(REEL.from), T1 = CUES[REEL.to - 1].at(-1)[2];
const BOX = { w: 1040, y: 480, vh: 836, k: 1.35, bar: 52 };          // مكان الشاشة في الريل
/** الريلز اللي كروت مش شاشات: SCENES[id] = () => {…} */
const SCENES = {};

$('#hook').innerHTML = REEL.hook;
tw('#hook', -99, .1, { s: [1.22, 1.22], y: [430, 430] });
tw('#hook', T0 - .75, .6, { s: [1.22, 1], y: [430, 0] }, 'io');
scene([T0 - .3, T1 + .35], () => SCENES[REEL.id] ? SCENES[REEL.id]() : walk(REEL.from, REEL.to, BOX));

// ---- الترجمة: كام كلمة في المرة، والكلمة اللي بتتقال ملوّنة
const plain = w => w.replace(/[\u064b-\u0652\u0670\u0640]/g, '');
const chunks = [];
for (const line of CUES.slice(REEL.from - 1, REEL.to)) {
  let now = [];
  const close = () => { if (now.length) chunks.push(now); now = []; };
  for (const [word, t, e] of line) {
    const w = plain(word), size = now.reduce((n, x) => n + x.w.length + 1, 0);
    if (size + w.length > 30) close();
    now.push({ w: w.replace(/[.،:؛]+$/, ''), t, e });
    if (/[.:؟]$/.test(w) || (/،$/.test(w) && now.length > 2)) close();
  }
  close();
}
for (let i = chunks.length - 1; i > 0; i--)                          // كلمة لوحدها ← تلزق في اللي قبلها لو المكان يكفّي
  if (chunks[i].length === 1 && chunks[i][0].t - chunks[i - 1].at(-1).e < .5 && chunks[i - 1].length < 6) chunks[i - 1].push(...chunks.splice(i, 1)[0]);
on(t => {
  const i = chunks.findLastIndex(c => t >= c[0].t - .08), c = chunks[i], el = $('#say');
  if (!c || t > T1 + .35) { el.innerHTML = ''; return; }
  const at = c.findLastIndex(x => t >= x.t - .04);
  el.innerHTML = c.map((x, n) => `<span class="${n === at ? 'now' : ''}">${x.w}</span>`).join(' ');
  el.style.transform = `scale(${(.94 + .06 * prog(t, c[0].t - .08, .16)).toFixed(4)})`;
});
on(t => { $('#bar u').style.width = (clamp((t - T0) / (T1 - T0)) * 100).toFixed(2) + '%'; });
tw('#bar', T0 - .3, .3, { o: [0, 1] });

$('#last').innerHTML = '<b>A-H CODE</b><span>برنامج الحسابات</span>';
for (const q of ['#hook', '#bar', '#brand']) tw(q, T1 + .3, .3, { o: [1, 0] });
tw('#last', T1 + .5, .5, { o: [0, 1], s: [.8, 1] }, 'back');
ready();
