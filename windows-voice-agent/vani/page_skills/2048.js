// match: 2048|play2048
// Vani page skill: play 2048 to win. Runs inside the page; reads the board, never a screenshot.
// Board reading: the game's own saved state in localStorage if present, otherwise canvas pixel colours.
// Brain: expectimax over every empty cell (depth 2-4 by how full the board is) with a
// monotonicity + smoothness + empty-cells heuristic, on a 64-bit packed board with lookup tables.
(() => {
  if (window.__vaniStop === undefined) window.__vaniStop = false;
  const S = window.__vani = { status: 'playing', steps: 0, best: 0, note: '' };

  // ---- rows packed as 4 nibbles (tile exponent), board = 4 rows ----
  const LEFT = new Uint16Array(65536), RIGHT = new Uint16Array(65536), HEUR = new Float64Array(65536), SCORE = new Float64Array(65536);
  for (let r = 0; r < 65536; r++) {
    const line = [r & 15, (r >> 4) & 15, (r >> 8) & 15, (r >> 12) & 15];
    // heuristic (well-known weights)
    let empty = 0, merges = 0, prev = 0, counter = 0, sum = 0;
    for (const v of line) { sum += Math.pow(v, 3.5); if (!v) empty++; else { if (prev === v) counter++; else if (counter > 0) { merges += 1 + counter; counter = 0; } prev = v; } }
    if (counter > 0) merges += 1 + counter;
    let ml = 0, mr = 0;
    for (let i = 1; i < 4; i++) {
      if (line[i - 1] > line[i]) ml += Math.pow(line[i - 1], 4) - Math.pow(line[i], 4);
      else mr += Math.pow(line[i], 4) - Math.pow(line[i - 1], 4);
    }
    HEUR[r] = 200000 + 270 * empty + 700 * merges - 47 * Math.min(ml, mr) - 11 * sum;
    let sc = 0; for (const v of line) if (v >= 2) sc += (v - 1) * (1 << v);
    SCORE[r] = sc;
    // move left
    const t = line.filter(v => v), out = [];
    for (let i = 0; i < t.length; i++) { if (i + 1 < t.length && t[i] === t[i + 1] && t[i] < 15) { out.push(t[i] + 1); i++; } else out.push(t[i]); }
    while (out.length < 4) out.push(0);
    const res = out[0] | (out[1] << 4) | (out[2] << 8) | (out[3] << 12);
    LEFT[r] = res;
    const rev = x => ((x & 15) << 12) | (((x >> 4) & 15) << 8) | (((x >> 8) & 15) << 4) | ((x >> 12) & 15);
    RIGHT[rev(r)] = rev(res);
  }
  // board as array of 4 row ints (exponents)
  const transpose = b => { const t = [0, 0, 0, 0]; for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) t[j] |= ((b[i] >> (4 * j)) & 15) << (4 * i); return t; };
  function move(b, d) { // 0 up 1 down 2 left 3 right
    if (d === 2) return b.map(r => LEFT[r]);
    if (d === 3) return b.map(r => RIGHT[r]);
    const t = transpose(b);
    return transpose(d === 0 ? t.map(r => LEFT[r]) : t.map(r => RIGHT[r]));
  }
  const same = (a, b) => a[0] === b[0] && a[1] === b[1] && a[2] === b[2] && a[3] === b[3];
  const heur = b => { const t = transpose(b); return HEUR[b[0]] + HEUR[b[1]] + HEUR[b[2]] + HEUR[b[3]] + HEUR[t[0]] + HEUR[t[1]] + HEUR[t[2]] + HEUR[t[3]]; };
  const empties = b => { let n = 0; for (const r of b) for (let j = 0; j < 4; j++) if (!((r >> (4 * j)) & 15)) n++; return n; };
  let cache;
  function maxNode(b, depth, prob) {
    let best = 0;
    for (let d = 0; d < 4; d++) { const nb = move(b, d); if (!same(nb, b)) best = Math.max(best, chanceNode(nb, depth, prob)); }
    return best;
  }
  function chanceNode(b, depth, prob) {
    if (depth <= 0 || prob < 0.0001) return heur(b);
    const key = b.join(',') + '|' + depth;
    const c = cache.get(key); if (c !== undefined) return c;
    let total = 0, n = 0;
    for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) {
      if ((b[i] >> (4 * j)) & 15) continue;
      n++;
      const b2 = b.slice(); b2[i] |= 1 << (4 * j); total += 0.9 * maxNode(b2, depth - 1, prob * 0.9);
      const b4 = b.slice(); b4[i] |= 2 << (4 * j); total += 0.1 * maxNode(b4, depth - 1, prob * 0.1);
    }
    const v = n ? total / n : heur(b);
    cache.set(key, v); return v;
  }
  function bestMove(b) {
    const e = empties(b), depth = e >= 8 ? 2 : e >= 4 ? 3 : 4;
    cache = new Map();
    let bd = -1, bv = -1;
    for (let d = 0; d < 4; d++) { const nb = move(b, d); if (same(nb, b)) continue; const v = chanceNode(nb, depth, 1); if (v > bv) { bv = v; bd = d; } }
    return bd;
  }
  // exported for offline testing
  window.__vani2048 = { move, bestMove, same };
  if (typeof document === 'undefined' || window.__vaniTestOnly) return 'loaded';

  // ---- reading the board from the page ----
  const PAL = { 0: [0xbd, 0xac, 0x97], 1: [0xee, 0xe4, 0xda], 2: [0xed, 0xe0, 0xc8], 3: [0xf2, 0xb1, 0x79], 4: [0xf5, 0x95, 0x63], 5: [0xf6, 0x7c, 0x5f],
    6: [0xf6, 0x5e, 0x3b], 7: [0xed, 0xcf, 0x72], 8: [0xed, 0xcc, 0x61], 9: [0xed, 0xc8, 0x50], 10: [0xed, 0xc5, 0x3f], 11: [0xed, 0xc2, 0x2e] };
  const canvas = document.querySelector('canvas');
  let x = null;
  if (canvas) { const tmp = document.createElement('canvas'); tmp.width = 4096; tmp.height = 4096; x = tmp.getContext('2d', { willReadFrequently: true }); }
  // find the 4x4 grid on the canvas once: cells sit on the board colour; sample the centres of a 4x4 split of the board box
  let cells = null;
  function locate() {
    x.drawImage(canvas, 0, 0);
    const w = canvas.width, h = canvas.height, img = x.getImageData(0, 0, w, h).data;
    // the grid lines between cells (dark beige, about #9c8b7c) outline the board, whatever its size or position
    const isBoard = (px, py) => { const k = (py * w + px) * 4; return img[k + 3] > 200 && Math.abs(img[k] - 0x9c) < 16 && Math.abs(img[k + 1] - 0x8b) < 16 && Math.abs(img[k + 2] - 0x7c) < 16; };
    let x0 = w, y0 = h, x1 = 0, y1 = 0;
    for (let py = 0; py < h; py++) for (let px = 0; px < w; px++) if (isBoard(px, py)) { if (px < x0) x0 = px; if (px > x1) x1 = px; if (py < y0) y0 = py; if (py > y1) y1 = py; }
    if (x1 - x0 < 100) { cells = []; for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) cells.push([62 + 120 * j, 62 + 120 * i]); return; }
    const cw = (x1 - x0) / 4, ch = (y1 - y0) / 4;
    cells = []; for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) cells.push([Math.round(x0 + cw * (j + 0.5)), Math.round(y0 + ch * (i + 0.25))]);
  }
  let size = '';
  function readCanvas() {
    const now = canvas.width + 'x' + canvas.height + 'x' + canvas.clientWidth;
    if (now !== size) { size = now; cells = null; }
    if (!cells) locate();
    x.drawImage(canvas, 0, 0);
    const b = [0, 0, 0, 0];
    cells.forEach(([px, py], k) => {
      const d = x.getImageData(px, py, 1, 1).data; let bv = 0, bd = 1e9;
      for (const v in PAL) { const p = PAL[v]; const dd = (d[0] - p[0]) ** 2 + (d[1] - p[1]) ** 2 + (d[2] - p[2]) ** 2; if (dd < bd) { bd = dd; bv = +v; } }
      b[k >> 2] |= bv << (4 * (k & 3));
    });
    return b;
  }
  function readDom() { // classic DOM version: .tile-position-X-Y with .tile-N
    const tiles = document.querySelectorAll('.tile'); if (!tiles.length) return null;
    const b = [0, 0, 0, 0];
    tiles.forEach(t => { const m = t.className.match(/tile-(\d+)\b.*tile-position-(\d)-(\d)/) || t.className.match(/tile-position-(\d)-(\d).*tile-(\d+)\b/);
      if (!m) return; let v, col, row; if (/^tile-\d+/.test(m[0])) { v = +m[1]; col = +m[2] - 1; row = +m[3] - 1; } else { col = +m[1] - 1; row = +m[2] - 1; v = +m[3]; }
      const e = Math.log2(v); const cur = (b[row] >> (4 * col)) & 15; if (e > cur) b[row] = (b[row] & ~(15 << (4 * col))) | (e << (4 * col)); });
    return b;
  }
  const read = () => readDom() || readCanvas();
  window.__vani2048.read = () => { const b = read(); return b.map(r => [0, 1, 2, 3].map(j => { const e = (r >> (4 * j)) & 15; return e ? 1 << e : 0; })); };
  window.__vani2048.cells = () => cells;
  const KEYS = [['ArrowUp', 38], ['ArrowDown', 40], ['ArrowLeft', 37], ['ArrowRight', 39]];
  function press(d) {
    const [k, code] = KEYS[d];
    // a focused button or field swallows arrow keys (games ignore keys aimed at controls): take focus off it
    const a = document.activeElement;
    if (a && a !== document.body && /^(BUTTON|A|INPUT|SELECT|TEXTAREA)$/.test(a.tagName)) a.blur();
    for (const type of ['keydown', 'keyup'])
      document.body.dispatchEvent(new KeyboardEvent(type, { key: k, code: k, keyCode: code, which: code, bubbles: true, cancelable: true }));
  }

  // keys stopped working: a pop-up or another element took them. Close pop-ups (never links that leave), refocus the game.
  function unblock() {
    cells = null;  // the page may have redrawn the board at another size: find the grid again
    const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden'; };
    const btns = [...document.querySelectorAll('button, [role=button], [aria-label]')].filter(vis).filter(e => !e.closest('a[href]'));
    const pick = btns.find(e => /^(keep going|continue|close|dismiss|no thanks|not now|got it|ok|×|✕)$/i.test((e.innerText || e.getAttribute('aria-label') || '').trim()));
    S.note = 'keys stopped working' + (pick ? `; closed "${(pick.innerText || pick.getAttribute('aria-label')).trim()}"` : '; no pop-up found') +
             '; page says: ' + document.body.innerText.replace(/\s+/g, ' ').slice(0, 120);
    if (pick) pick.click();
    for (const type of ['keydown', 'keyup']) document.dispatchEvent(new KeyboardEvent(type, { key: 'Escape', code: 'Escape', keyCode: 27, bubbles: true }));
    if (canvas) { canvas.tabIndex = canvas.tabIndex || 0; canvas.focus(); } else document.body.focus();
  }
  let last = null, stuck = 0;
  function tick() {
    if (window.__vaniStop) { S.status = 'stopped'; return; }
    // in a background tab Chrome stops drawing the board, so moves look like they change nothing: wait instead
    if (document.hidden) { S.note = 'waiting: the tab is in the background'; stuck = 0; S._prev = null; setTimeout(tick, 500); return; }
    if (S.note && S.note.startsWith('waiting')) S.note = '';
    if (/game over/i.test(document.body.innerText)) { S.status = 'lost'; return; }
    const b = read();
    // tiles slide and pop for ~100 ms: act only on a settled board (two reads in a row agree)
    if (!S._prev || !same(b, S._prev)) { S._prev = b; setTimeout(tick, 25); return; }
    S._prev = null;
    let best = 0; for (const r of b) for (let j = 0; j < 4; j++) best = Math.max(best, (r >> (4 * j)) & 15);
    S.best = best ? 1 << best : 0;
    if (best >= 11) { S.status = 'won'; return; }
    if (!best) { S.note = 'cannot read the board'; stuck++; if (stuck > 20) { S.status = 'error: cannot read the board'; return; } setTimeout(tick, 100); return; }
    if (last && same(b, last)) {
      stuck++;
      if (stuck === 3 || stuck === 12) unblock();
      if (stuck > 30) { S.status = 'error: moves change nothing'; return; }
    } else stuck = 0;
    last = b;
    const d = bestMove(b);
    if (d < 0) { S.status = 'lost'; return; }
    press(d); S.steps++;
    setTimeout(tick, 90);
  }
  tick();
  return 'playing 2048';
})()
