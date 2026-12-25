import { request } from './room-state.js';

const names = ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'];
const noteName = midi => names[midi % 12] + (Math.floor(midi / 12) - 1);
const playhead = .23;

// Use the audio output time directly. The chart has no timer of its own.
function draw(canvas, notes, position, shift, low, high, seconds) {
  const width = canvas.clientWidth, height = canvas.clientHeight;
  if (!width || !height) return '';
  const scale = window.devicePixelRatio || 1;
  if (canvas.width !== Math.round(width * scale)) canvas.width = Math.round(width * scale);
  if (canvas.height !== Math.round(height * scale)) canvas.height = Math.round(height * scale);
  const ctx = canvas.getContext('2d');
  if (!ctx) return '';
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  ctx.clearRect(0, 0, width, height);

  const size = Math.max(12, Math.min(24, height * .165, width * .05));
  const cursor = width * playhead, speed = width / seconds;
  const x = time => cursor + (time - position) * speed;
  const y = midi => size * 1.6 + (height - size * 2.25) * (high - midi) / (high - low);
  const thickness = Math.max(4, size * .39);
  ctx.lineCap = 'round';
  ctx.lineWidth = 1;
  ctx.strokeStyle = '#ffffff38';
  ctx.beginPath();
  for (let i = 0; i <= 2; i++) {
    const row = y(low + i * (high - low) / 2);
    ctx.moveTo(0, row);
    ctx.lineTo(width, row);
  }
  ctx.stroke();
  ctx.fillStyle = '#ffffffa8';
  ctx.fillRect(cursor - .75, 2, 1.5, height - 4);

  ctx.font = `600 ${size}px system-ui, sans-serif`;
  ctx.textAlign = 'center';
  let current = '', lastLabel = -Infinity, previous = null;
  for (const [start, end, midi] of notes) {
    if (x(end) < 0) continue;
    if (x(start) >= width) break;
    const a = x(start), b = x(end), row = y(midi + shift);
    const active = start <= position && position < end;
    const name = noteName(midi + shift);
    if (active) current = name;
    const pad = Math.min((b - a) / 3, thickness * .8);
    if (previous && start - previous.end <= .08) {
      ctx.beginPath();
      ctx.moveTo(previous.x, previous.y);
      ctx.lineTo(a + pad, row);
      ctx.lineWidth = thickness * .45;
      ctx.strokeStyle = '#fff9eb88';
      ctx.stroke();
    }
    previous = {x:b - pad, y:row, end};
    ctx.beginPath();
    ctx.moveTo(a + pad, row);
    ctx.lineTo(b - pad, row);
    ctx.lineWidth = thickness;
    ctx.strokeStyle = active ? '#ffbf51' : end <= position ? '#ffffff85' : '#fff9eb';
    ctx.stroke();

    // Keep the current name in the fixed readout even in a run of short notes.
    const half = ctx.measureText(name).width / 2;
    const centre = (a + b) / 2;
    if (centre - half > Math.max(lastLabel + 7, 0) && centre + half < width &&
        (active || b - a >= half * 1.5)) {
      ctx.fillStyle = ctx.strokeStyle;
      ctx.strokeStyle = '#111319a8';
      ctx.lineWidth = 2.5;
      ctx.strokeText(name, centre, row - thickness * 1.55);
      ctx.fillText(name, centre, row - thickness * 1.55);
      lastLabel = centre + half;
    }
    if (active) {
      ctx.beginPath();
      ctx.arc(cursor, row, thickness * .9, 0, 2 * Math.PI);
      ctx.fillStyle = '#ffbf51';
      ctx.fill();
      ctx.strokeStyle = '#fff9eb';
      ctx.lineWidth = 1.5;
      ctx.stroke();
    }
  }
  return current || '—';
}

export class MelodyGuide {
  constructor(panel, button) {
    this.panel = panel;
    this.canvas = panel.querySelector('canvas');
    this.readout = panel.querySelector('.melody-current');
    this.status = panel.querySelector('.melody-status');
    const key = 'karaokeMelody';
    const enable = value => {
      this.enabled = value;
      button.setAttribute('aria-pressed', String(value));
      button.title = value ? '隐藏主唱旋律和音名' : '显示主唱旋律和音名';
      this.render();
    };
    let saved = false;
    try { saved = localStorage.getItem(key) === 'on'; } catch { /* Page-local preference. */ }
    enable(saved);
    button.onclick = () => {
      enable(!this.enabled);
      try { localStorage.setItem(key, this.enabled ? 'on' : 'off'); } catch { /* Still usable. */ }
    };
    window.addEventListener('storage', event => {
      if (event.key === key) enable(event.newValue === 'on');
    });
    new ResizeObserver(() => this.render()).observe(panel.parentElement);
  }

  update(song, position, shift, visible) {
    this.song = song;
    this.position = position;
    this.shift = shift;
    this.visible = visible;
    this.render();
  }

  async load(song) {
    const controller = this.controller = new AbortController();
    this.message = '正在分析主唱音高…';
    try {
      const hash = key => new URL(song.artifacts[key], location.href).searchParams.get('v');
      const query = new URLSearchParams({lead:hash('lead_vocals'), subtitles:hash('subtitles')});
      const {notes, raised} = await request(`/v1/jobs/${song.job_id}/melody?${query}`, null, 30000, controller);
      if (this.controller !== controller) return;
      const pitches = notes.map(note => note[2]);
      // Fix the vertical scale for the whole song, including the full ±6 range.
      this.low = Math.min(...pitches) - 6;
      this.high = Math.max(...pitches) + 6;
      this.notes = notes;
      this.raised = raised;
      this.message = notes.length ? '' : '这首歌没有可标注的稳定音高';
    } catch {
      if (this.controller !== controller) return;
      this.message = '音高暂不可用，重新开启可重试';
    }
    this.render();
  }

  render() {
    const song = this.song;
    if (this.source && (!this.enabled || song?.status !== 'completed' || song.job_id !== this.source.job_id ||
        song.artifacts.lead_vocals !== this.source.artifacts.lead_vocals ||
        song.artifacts.subtitles !== this.source.artifacts.subtitles)) {
      this.controller?.abort();
      this.source = this.notes = this.controller = null;
      this.readout.textContent = '';
    }
    if (!this.enabled || !this.visible || song?.status !== 'completed') {
      this.panel.toggleAttribute('hidden', true);
      return;
    }
    if (!this.source) {
      this.source = song;
      this.panel.classList.toggle('with-readings', ['Cantonese', 'Japanese'].includes(song.language));
      this.load(song);
    }
    if (this.status.textContent !== this.message) this.status.textContent = this.message;
    this.canvas.toggleAttribute('hidden', Boolean(this.message));
    this.readout.toggleAttribute('hidden', Boolean(this.message));
    const time = this.position, screen = this.panel.parentElement;
    const seconds = Math.min(screen.clientWidth, screen.clientHeight * 16/9) < 560 ? 3 : 5;
    const left = time - seconds * playhead;
    this.panel.toggleAttribute('hidden', !this.message && !this.notes.some(([a,b]) => a < left + seconds && b > left));
    if (this.panel.hidden || this.message) return;
    this.panel.classList.toggle('raised', this.raised.some(([a,b]) => time >= a && time < b));
    const name = draw(this.canvas, this.notes, time, this.shift, this.low, this.high, seconds);
    if (this.readout.textContent !== name) this.readout.textContent = name;
  }
}
