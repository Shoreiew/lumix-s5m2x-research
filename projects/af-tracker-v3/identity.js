'use strict';
// Synthetic identity-scenes for AF Lab v3.3.
//
// A box may carry an optional `look` token (appearance / face / body ID). The
// real camera has no such field in the 0x204 block yet; these scenes only model
// what an upstream PFID/ATR/appearance tracker would provide so the selection
// logic can be tested with and without identity.
const IdentityScenes = (() => {
  const names = ['身份交叉', '遮挡与身份'];

  function make(scene = 0, fps = 30, seed = 538) {
    let s = seed >>> 0;
    const rand = () => ((s = (Math.imul(1664525, s) + 1013904223) >>> 0) / 4294967296);
    const frames = [], width = 1280, height = 720;
    const map = Array.from({length: 779}, (_, j) => j % 41 < 2 || j % 41 > 38 || j < 41 || j >= 738 ? '0' : '1').join('');
    const box = (x, y, w, h) => ({x, y, w, h});
    for (let i = 0; i < fps * 6; i++) {
      const t = 1000 * i / fps, u = t / 6000;
      let a, b = null, visible = true;
      if (scene === 0) {
        a = box(120 + 1040 * u, 360 + Math.sin(u * 6) * 20, 120, 214);
        b = box(1160 - 1040 * u, 360 + Math.sin(u * 6) * 20, 120, 214);
        if (t < 600) b = null;                 // lock A first, then B appears and crosses
      } else {
        a = box(300 + 600 * u, 360, 120, 214);
        if (t >= 2000 && t < 2800) visible = false;
        if (t >= 2000 && t < 3600) {
          const x = t < 2800 ? 300 + 600 * (2400 / 6000) : 300 + 600 * (2400 / 6000) + (t - 2800) * 0.25;
          b = box(x, 360, 120, 214);
        }
      }
      const noise = 4;
      const detect = (src, score, look) => ({
        x: Math.round(src.x + (rand() - .5) * 2 * noise),
        y: Math.round(src.y + (rand() - .5) * 2 * noise),
        w: Math.round(src.w * (.98 + .04 * rand())),
        h: Math.round(src.h * (.98 + .04 * rand())),
        score: Math.round(score), kind: 'person', look
      });
      const boxes = [];
      if (visible) boxes.push(detect(a, 80 + rand() * 12, 'A'));
      if (b) boxes.push(detect(b, 85 + rand() * 8, 'B'));
      if (rand() < .5) boxes.reverse();
      const pd = {frame: i, gate: 0, supported: true, pas: [1, 1, 39, 17], map};
      const distractors = b ? [{...b, kind: 'person', look: 'B'}] : [];
      frames.push({t, frame: i, seq: i, captured: t, count: boxes.length, boxes, pd,
        video: true, truth: {...a, visible}, distractors});
    }
    return {width, height, frames};
  }

  return {names, make};
})();
if (typeof module !== 'undefined') module.exports = IdentityScenes;
