// ريل طولي 1080×1920: جملة شدّ في الأول ← نفس شاشات الفصل بتقريب أكبر ← ترجمة كلمة بكلمة ← ختام. REEL من reels.py
CH.dur += 99;                                          // آخر جملة في الفصل: المشهد يقفل عادي قبل الختام
const T0 = a(REEL.from), T1 = CUES[REEL.to - 1].at(-1)[2];
const menu = STEPS.filter(s => s.p >= REEL.from && s.p <= REEL.to && s.win === 'الواجهة الرئيسية');
if (menu.length && menu.at(-1).t < T0 + .6) STEPS = STEPS.filter(s => !menu.includes(s));   // قايمة بتظهر لحظة وتختفي ← نبدأ من الشاشة على طول
const BOX = { w: 1040, y: 480, vh: 836, k: 1.35, bar: 52 };          // مكان الشاشة في الريل
/** الريلز اللي كروت مش شاشات: SCENES[id] بيعمل مشاهده بنفسه، في المساحة من y=490 لـ 1370 */
const SCENES = {
  draft() {
    scene([T0 - .3, a(8) - .2], () => {
      const first = put('أهم قاعدة<br>في البرنامج كله', 0, 700, 1080, 0, 'txt'); first.style.cssText += ';font-size:110px;font-weight:700;text-align:center'; enter(first, T0, 'pop'); hide(first, a(7, 'المسوده') - .35, .3);
      card('edit', 'مسودة', 'لا تؤثر في شيء', 90, 500, 900, 200, { t: a(7, 'المسوده'), color: MUT, row: true, size: 74 });
      arrow(540, 725, 540, 880, { t: a(7, 'والترحيل'), color: '#fff', w: 11 }); badge('ترحيل', 600, 755, 260, { t: a(7, 'والترحيل'), color: GOLD, size: 50 });
      card('check', 'مرحّل ✔', 'يحرّك الحسابات', 90, 905, 900, 200, { t: a(7, 'هو'), row: true, size: 74 });
      card('box', 'المخزون', '', 560, 1170, 430, 170, { t: a(7, 'يحرك'), color: GOLD, row: true, size: 52 }); card('book', 'الأرصدة', '', 90, 1170, 430, 170, { t: a(7, 'الحسابات'), color: BLUE, row: true, size: 52 });
    });
    scene([a(8) - .2, T1 + .35], () => {
      [['اكتب', 'اكتب'], ['احفظ', 'واحفظ'], ['راجع', 'وراجع']].forEach(([n, w], i) => badge(n, 720 - i * 315, 500, 270, { t: a(8, w), light: true, size: 58 }));
      card('eyeoff', 'مفيش رصيد هيتغيّر', '', 90, 650, 900, 140, { t: a(8, 'مفيش'), color: MUT, row: true, size: 56 }); card('box', 'ولا بضاعة هتتحرّك', '', 90, 815, 900, 140, { t: a(8, 'بضاعه'), color: MUT, row: true, size: 56 });
      badge('إلا لما تدوس «ترحيل»', 190, 990, 700, { t: a(8, 'تدوس'), color: GOLD, size: 60 });
      card('return', 'إلغاء الترحيل', 'يرجع مسودة… تعدّله وترحّله تاني', 60, 1140, 960, 200, { t: a(8, 'الغاء'), color: RED, row: true, size: 60 });
    });
  },
  posted() {
    scene([T0 - .3, T1 + .35], () => {
      card('invoice', 'فاتورة البيع', 'مرحّلة ✔', 200, 500, 680, 180, { t: T0, row: true, size: 64 });
      [['store', 'المخزن', 'خرجت 3 لوحات', G, 'خرجت', 3, '−'], ['users', 'العميل', 'عليه لنا', BLUE, 'وزاد', 33516, '+'], ['book', 'القيد', 'الإيراد وتكلفته', PURPLE, 'وسجل']].forEach(([ic, n, sub, c, w, num, pre], i) => {
        const y = 750 + i * 210, t = a(11, w); arrow(540, y - 65, 540, y - 14, { t: t - .2, color: '#fff', w: 9 });
        card(ic, n, sub, 50, y, 980, 150, { t, color: c, row: true, size: 58, from: 'right' });
        if (num) count([[t, 1], [t + .35, num]], 90, y + 24, 380, 80, { color: c, pre }); else badge('متوازن ✔', 90, y + 28, 330, { t: a(11, 'متوازن'), color: c, size: 52 });
      });
    });
  },
};

$('#hook').innerHTML = REEL.hook;
tw('#hook', -99, .1, { s: [1.22, 1.22], y: [430, 430] });
tw('#hook', T0 - .75, .6, { s: [1.22, 1], y: [430, 0] }, 'io');
if (SCENES[REEL.id]) SCENES[REEL.id](); else scene([T0 - .3, T1 + .35], () => walk(REEL.from, REEL.to, BOX));

// ---- الترجمة: كام كلمة في المرة، والكلمة اللي بتتقال ملوّنة
const plain = w => w.replace(/[\u064b-\u0652\u0670\u0640]/g, '');
const chunks = [];
for (const line of CUES.slice(REEL.from - 1, REEL.to)) {
  let now = [];
  const close = () => { if (now.length) chunks.push(now); now = []; };
  for (const [word, t, e] of line) {
    if (plain(word).startsWith('واحد') && now.at(-1)?.w === 'إف') { Object.assign(now.at(-1), { w: 'F1', e }); if (now.length > 2) close(); continue; }
    const w = plain(word), size = now.reduce((n, x) => n + x.w.length + 1, 0);
    if (size + w.length > 32) close();
    now.push({ w: w.replace(/[.،:؛]+$/, ''), t, e });
    if (/[.:؟]$/.test(w) || (/،$/.test(w) && now.length > 2)) close();
  }
  close();
}
for (let i = chunks.length - 1; i > 0; i--)                          // كلمة لوحدها ← تلزق في اللي قبلها، أو تاخد منها كلمة
  if (chunks[i].length === 1 && chunks[i][0].t - chunks[i - 1].at(-1).e < .5) {
    if ([...chunks[i - 1], ...chunks[i]].map(x => x.w).join(' ').length <= 34) chunks[i - 1].push(...chunks.splice(i, 1)[0]);
    else if (chunks[i - 1].length > 3) chunks[i].unshift(chunks[i - 1].pop());
  }
on(t => {
  const i = chunks.findLastIndex(c => t >= c[0].t - .08), c = chunks[i], el = $('#say');
  if (!c || t > T1 + .35) { el.innerHTML = ''; return; }
  const at = c.findLastIndex(x => t >= x.t - .04);
  el.innerHTML = c.map((x, n) => `<span class="${n === at ? 'now' : ''}">${x.w}</span>`).join(' ');
  if (REEL.line) el.style.fontSize = Math.min(70, 2170 / c.map(x => x.w).join(' ').length) + 'px';      // سطر واحد: السطر التاني بيغطّيه إنستجرام
  el.style.transform = `scale(${(.94 + .06 * prog(t, c[0].t - .08, .16)).toFixed(4)})`;
});
on(t => { $('#bar u').style.width = (clamp((t - T0) / (T1 - T0)) * 100).toFixed(2) + '%'; });
tw('#bar', T0 - .3, .3, { o: [0, 1] });

$('#last').innerHTML = '<b>A-H CODE</b><span>برنامج الحسابات</span>';
for (const q of ['#hook', '#bar', '#brand']) tw(q, T1 + .3, .3, { o: [1, 0] });
tw('#last', T1 + .5, .5, { o: [0, 1], s: [.8, 1] }, 'back');
ready();
