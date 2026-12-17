const { test } = require('node:test');
const assert = require('node:assert/strict');
const { watchJob } = require('../static/job_status.js');

test('download labels follow native extensions and MIME types', () => {
	const { mediaFormatLabel } = require('../static/media_formats.js');
	const cases = [
		['interview.ogg', '', 'OGG'], ['clip.webm', '', 'WEBM'],
		['voice.opus', '', 'OPUS'], ['recording.m4a', '', 'M4A'],
		['legacy.mp3', '', 'MP3'], ['video.mkv', '', 'MKV'],
		['', 'audio/wav', 'WAV'], ['', 'audio/ogg; codecs=opus', 'OGG'],
		['', 'audio/webm', 'WEBM'], ['', 'audio/mp4', 'M4A'],
		['', '', ''], ['<script>', '', ''],
	];
	assert.deepEqual(cases.map(([name, mime]) => mediaFormatLabel(name, mime)),
		cases.map(([, , expected]) => expected));
});

function setup(fetchStatus, onData = () => false, onError = () => {}) {
	const pending = new Map();
	let nextId = 0;
	const stop = watchJob('job', onData, onError, {
		fetchStatus,
		schedule: (fn) => { pending.set(++nextId, fn); return nextId; },
		cancel: (id) => pending.delete(id),
	});
	return {
		stop, pending,
		async tick() {
			const [id, fn] = pending.entries().next().value;
			pending.delete(id);
			await fn();
		},
	};
}

test('ten independent jobs complete without persistent connections', async () => {
	const seen = [];
	const monitors = Array.from({ length: 10 }, (_, id) => setup(
		async () => ({ status: 'done', text: String(id) }),
		data => { seen.push(data.text); },
	));
	await Promise.all(monitors.map(m => m.tick()));
	assert.equal(seen.length, 10);
	assert.equal(new Set(seen).size, 10);
	assert.ok(monitors.every(m => m.pending.size === 0));
});

test('awaits asynchronous completion handlers and never schedules a second poll', async () => {
	let finish;
	const completion = new Promise(resolve => { finish = resolve; });
	const monitor = setup(async () => ({ status: 'done' }), () => completion);
	const ticking = monitor.tick();
	assert.equal(monitor.pending.size, 0);
	finish(true);
	await ticking;
	assert.equal(monitor.pending.size, 0);
});

test('running work keeps polling after one temporary network failure', async () => {
	let calls = 0;
	let completed = false;
	const monitor = setup(async () => {
		calls++;
		if (calls === 1) throw new Error('temporarily offline');
		return { status: calls === 2 ? 'processing' : 'done' };
	}, data => { completed = data.status === 'done'; });
	await monitor.tick();
	await monitor.tick();
	assert.equal(completed, false);
	await monitor.tick();
	assert.equal(completed, true);
	assert.equal(monitor.pending.size, 0);
});

test('persistent transport errors report once and stop', async () => {
	const errors = [];
	const monitor = setup(
		async () => { throw new Error('offline'); },
		() => false, error => errors.push(error.message),
	);
	await monitor.tick();
	await monitor.tick();
	await monitor.tick();
	assert.deepEqual(errors, ['offline']);
	assert.equal(monitor.pending.size, 0);
});

test('canceling in flight prevents late updates or further polls', async () => {
	let resolve;
	const response = new Promise(done => { resolve = done; });
	let updates = 0;
	const monitor = setup(() => response, () => { updates++; });
	const ticking = monitor.tick();
	monitor.stop();
	resolve({ status: 'done' });
	await ticking;
	assert.equal(updates, 0);
	assert.equal(monitor.pending.size, 0);
});
