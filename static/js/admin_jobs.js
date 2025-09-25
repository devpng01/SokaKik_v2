// static/js/admin_jobs.js
(() => {
  const base = window.location.origin;
  const token = (() => {
    // read the admin token from a meta tag if you prefer; by default pages use header auth via fetch.
    const el = document.querySelector('meta[name="admin-token"]');
    return el ? el.getAttribute('content') : null;
  })();

  const headers = token ? { "X-Admin-Token": token } : {};

  function qs(sel, root = document) { return root.querySelector(sel); }
  function qsa(sel, root = document) { return Array.from(root.querySelectorAll(sel)); }
  function show(el) { el.classList.remove('d-none'); }
  function hide(el) { el.classList.add('d-none'); }

  async function fetchJob(jobId) {
    const res = await fetch(`${base}/admin/job/${jobId}`, { headers });
    if (!res.ok) throw new Error(`Failed to fetch job ${jobId}: ${res.status}`);
    return res.json();
  }

  function renderMeta(meta) {
    try { return JSON.stringify(meta, null, 2); }
    catch (e) { return String(meta); }
  }

  function maybeShowDownload(meta) {
    const link = qs('#download-link');
    if (!meta) { link.classList.add('d-none'); return; }
    const path = meta.p preds_csv || meta.preds_csv || meta.preds || null;
  }

  // handle click on job list entry
  document.addEventListener('click', async (ev) => {
    const btn = ev.target.closest('.job-entry');
    if (!btn) return;
    ev.preventDefault();
    const jobId = btn.dataset.jobId;
    if (!jobId) return;

    const detailCard = qs('#job-detail-card');
    const title = qs('#job-detail-title');
    const statusEl = qs('#job-detail-status');
    const idEl = qs('#job-id');
    const taskEl = qs('#job-task');
    const roundEl = qs('#job-round');
    const startedEl = qs('#job-started');
    const finishedEl = qs('#job-finished');
    const metaEl = qs('#job-meta');
    const downloadLink = qs('#download-link');
    const refreshBtn = qs('#refresh-btn');
    const jobErrors = qs('#job-errors');

    function updateFrom(job) {
      title.textContent = `Job #${job.id}`;
      statusEl.textContent = job.status;
      idEl.textContent = job.id;
      taskEl.textContent = job.task;
      roundEl.textContent = (job.meta && job.meta.round) ? job.meta.round : '—';
      startedEl.textContent = job.started_at || '—';
      finishedEl.textContent = job.finished_at || '—';
      metaEl.textContent = renderMeta(job.meta || job.meta_json || {});
      jobErrors.textContent = job.meta && job.meta.error ? job.meta.error : '';
      // download link
      const preds = (job.meta && (job.meta.preds_csv || job.meta.preds)) || job.meta_json || null;
      let predsPath = null;
      if (job.meta && job.meta.preds_csv) predsPath = job.meta.preds_csv;
      else if (job.meta && job.meta.preds) predsPath = job.meta.preds;
      else if (typeof job.meta_json === 'string') {
        try { const mj = JSON.parse(job.meta_json); predsPath = mj.preds_csv || mj.preds; } catch(e) {}
      }
      if (predsPath) {
        downloadLink.href = `/admin/artifact?path=${encodeURIComponent(predsPath)}`;
        downloadLink.classList.remove('d-none');
      } else {
        downloadLink.classList.add('d-none');
      }
    }

    // initial load
    try {
      const job = await fetchJob(jobId);
      updateFrom(job);
      show(detailCard);
      hide(qs('#job-empty'));
    } catch (err) {
      console.error(err);
      alert('Failed to load job details');
      return;
    }

    // polling for running/queued status
    let polling = true;
    const poll = async () => {
      try {
        const job = await fetchJob(jobId);
        updateFrom(job);
        if (!['queued','running'].includes(job.status)) polling = false;
      } catch (err) {
        console.warn('poll error', err);
      }
      if (polling) setTimeout(poll, 1000);
    };
    // start polling only if status is queued/running
    const status = statusEl.textContent;
    if (['queued','running'].includes(status)) setTimeout(poll, 1000);

    refreshBtn.onclick = async () => {
      try {
        const job = await fetchJob(jobId);
        updateFrom(job);
      } catch (err) {
        console.warn(err);
      }
    };
  });
})();
