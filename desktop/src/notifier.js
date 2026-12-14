'use strict';
/* Decides which job changes deserve a desktop notification. Pure: feed it consecutive /api/jobs snapshots.
   Only real transitions are reported (running/queued -> done/failed); nothing is shown for jobs that were already finished at first look. */
const LABEL = { transcribe: 'Transcription', analyze: 'Moment detection', render_clip: 'Clip render', export: 'Export', ingest: 'Import', import: 'Import', proxy: 'Preview', autopilot: 'Autopilot' };

class JobNotifier {
  constructor() { this.seen = new Map(); this.primed = false; }

  /** @param {{id:number,type:string,status:string,error?:string|null,title?:string|null}[]} jobs */
  update(jobs) {
    const out = [];
    const bursts = { done: [], failed: [] };
    for (const j of jobs) {
      const prev = this.seen.get(j.id);
      this.seen.set(j.id, j.status);
      if (!this.primed) continue;
      const wasActive = prev === undefined || prev === 'queued' || prev === 'running' || prev === 'pending';
      if (!wasActive) continue;
      if (j.status === 'done' || j.status === 'succeeded') bursts.done.push(j);
      else if (j.status === 'failed') bursts.failed.push(j);
    }
    this.primed = true;
    const name = (j) => LABEL[j.type] || j.type;
    for (const kind of ['failed', 'done']) {
      const list = bursts[kind];
      if (!list.length) continue;
      const types = [...new Set(list.map(name))];
      if (kind === 'failed') {
        out.push({ title: list.length === 1 ? `${name(list[0])} failed` : `${list.length} jobs failed`, body: (list[0].error || 'Open Clip Factory to see why.').slice(0, 200), level: 'error' });
      } else if (list.some((j) => j.type === 'export' || j.type === 'autopilot' || j.type === 'analyze' || j.type === 'transcribe')) {
        // render_clip finishes in dozens; only announce meaningful milestones, and summarise renders
        const milestone = list.filter((j) => j.type !== 'render_clip' && j.type !== 'proxy' && j.type !== 'ingest' && j.type !== 'import');
        const renders = list.filter((j) => j.type === 'render_clip').length;
        out.push({ title: milestone.length === 1 ? `${name(milestone[0])} finished` : `${milestone.length} jobs finished`, body: renders ? `${renders} clip(s) rendered too.` : 'Open Clip Factory to continue.', level: 'info' });
      } else if (list.some((j) => j.type === 'render_clip')) {
        out.push({ title: `${list.length} clip${list.length > 1 ? 's' : ''} ready`, body: 'Rendering finished.', level: 'info' });
      } else if (types.length) {
        // imports/proxies alone are not worth interrupting for
      }
    }
    // forget old ids so the map stays small
    if (this.seen.size > 2000) for (const k of [...this.seen.keys()].slice(0, 1000)) this.seen.delete(k);
    return out;
  }
}

module.exports = { JobNotifier };
