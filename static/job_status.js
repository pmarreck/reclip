// Short requests keep concurrent jobs from consuming the browser's HTTP/1.1
// connection slots indefinitely. Dependencies are injectable for deterministic tests.
function watchJob(jobId, onData, onError, options = {}) {
	const fetchStatus = options.fetchStatus || (async (id) => {
		const response = await fetch(`/api/status/${encodeURIComponent(id)}`, { cache: 'no-store' });
		if (!response.ok) throw new Error(`Job status: HTTP ${response.status}`);
		return response.json();
	});
	const schedule = options.schedule || setTimeout;
	const cancel = options.cancel || clearTimeout;
	const interval = options.interval || 1000;
	let stopped = false;
	let timer = null;
	let failures = 0;
	function stop() {
		stopped = true;
		if (timer !== null) cancel(timer);
	}
	async function tick() {
		timer = null;
		if (stopped) return;
		try {
			const data = await fetchStatus(jobId);
			if (stopped) return;
			const complete = await onData(data);
			failures = 0;
			if (complete || data.status === 'done' || data.status === 'error' || data.error) {
				stop();
				return;
			}
		} catch (error) {
			if (stopped) return;
			if (++failures >= 3) {
				stop();
				onError(error);
				return;
			}
		}
		if (!stopped) timer = schedule(tick, Math.min(interval * 2 ** failures, 5000));
	}
	timer = schedule(tick, 0);
	return stop;
}

if (typeof module !== 'undefined') module.exports = { watchJob };
