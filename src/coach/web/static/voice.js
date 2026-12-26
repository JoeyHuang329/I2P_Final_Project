// 手機播提示（v4 PA1；docs/v4/E14 §5）。同時只播一句；安全提示（L0）可以打斷其他語音；沒有語音檔時用短嗶聲。
"use strict";
window.PhoneVoice = class {
  constructor(cfg, make = () => new (window.AudioContext || window.webkitAudioContext)()) {
    this.cfg = cfg; this.make = make; this.ctx = null;
    this.clips = new Map();                                  // "lang/cue" → AudioBuffer；null = 沒有檔案
    this.last = new Map(); this.now = null; this.next = null;
    try { this.muted = localStorage.getItem("coach-voice") === "off"; } catch { this.muted = false; }
  }

  // 一定要在使用者點擊的當下呼叫：iOS 不允許網頁自己開始出聲
  async unlock() {
    if (!this.ctx) {
      try { this.ctx = this.make(); } catch { return; }
      try { if (navigator.audioSession) navigator.audioSession.type = "playback"; } catch { /* 舊版 iOS 沒有 */ }
      const s = this.ctx.createBufferSource();
      s.buffer = this.ctx.createBuffer(1, 1, 22050);
      s.connect(this.ctx.destination);
      s.start();
      (async () => { for (const c of this.cfg.preload) await this.load(c, this.cfg.lang); })();      // 一個一個載，不跟骨架搶網路
    }
    await this.resume();
  }

  async resume() {
    if (!this.ctx) return;
    if (this.ctx.state !== "running") this.stop();           // 停住時 onended 不會來，不清掉就會一直卡著
    try { await this.ctx.resume(); } catch { /* 沒有聲音也照樣計數 */ }
  }

  mute(on) {
    this.muted = on;
    if (on) this.stop();
    try { localStorage.setItem("coach-voice", on ? "off" : "on"); } catch { /* 私密瀏覽 */ }
  }

  async load(cue, lang) {
    const key = `${lang}/${cue}`;
    if (this.clips.has(key)) return this.clips.get(key);
    let clip = null;
    try {
      const r = await fetch(`/voice/${lang}/${cue}.wav`);
      if (r.ok) clip = await this.ctx.decodeAudioData(await r.arrayBuffer());
      else if (r.status !== 404) return null;                // 網路問題：下次再試
    } catch { return null; }
    this.clips.set(key, clip);
    return clip;
  }

  play(cue, level, lang) {
    if (this.muted || !this.ctx) return;
    if (this.ctx.state !== "running") { this.resume(); return; }
    const t = performance.now(), key = `${lang}/${cue}`;
    if (t - (this.last.get(key) ?? -1e9) < this.cfg.cooldown * 1000) return;
    this.last.set(key, t);
    const want = { key, cue, lang, rank: Number(String(level).slice(1)) || (level === "L0" ? 0 : 3), at: t };
    if (!this.now) this.start(want);
    else if (want.rank === 0 && this.now.rank !== 0) { this.stop(); this.start(want); }
    else if (!this.next || want.rank <= this.next.rank) this.next = want;      // 只排一句，重要的優先
  }

  start(want) {
    const clip = this.clips.get(want.key);
    if (clip === undefined) this.load(want.cue, want.lang);  // 這次先嗶一聲，下次就有
    let s;
    if (clip) { s = this.ctx.createBufferSource(); s.buffer = clip; s.connect(this.ctx.destination); }
    else {
      const g = this.ctx.createGain();
      s = this.ctx.createOscillator(); s.frequency.value = 880; g.gain.value = 0.25;
      s.connect(g); g.connect(this.ctx.destination);
    }
    this.now = { ...want, s };
    s.onended = () => {
      if (this.now?.s !== s) return;
      this.now = null;
      const n = this.next;
      this.next = null;
      if (n && performance.now() - n.at < 2000) this.start(n);                 // 太舊的提示已經沒有意義
    };
    s.start();
    if (!clip) s.stop(this.ctx.currentTime + 0.12);
  }

  stop() {
    const s = this.now?.s;
    this.now = this.next = null;
    try { s?.stop(); } catch { /* 已經停了 */ }
  }
};
