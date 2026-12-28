import { describe, expect, it } from 'vitest';
import {
	createMarkdownParseScheduler,
	STREAMING_MARKDOWN_PARSE_INTERVAL_MS
} from './markdownParseScheduler';

function createFakeClock() {
	let current = 0;
	let nextId = 1;
	const timers = new Map<number, { at: number; callback: () => void }>();

	return {
		now: () => current,
		setTimer: (callback: () => void, delay: number) => {
			const id = nextId++;
			timers.set(id, { at: current + delay, callback });
			return id as unknown as ReturnType<typeof setTimeout>;
		},
		clearTimer: (timer: ReturnType<typeof setTimeout>) => {
			timers.delete(timer as unknown as number);
		},
		advance(ms: number) {
			const target = current + ms;
			while (true) {
				let nextId: number | null = null;
				let nextTime = Infinity;
				for (const [id, timer] of timers) {
					if (timer.at <= target && timer.at < nextTime) {
						nextId = id;
						nextTime = timer.at;
					}
				}
				if (nextId === null) break;
				const timer = timers.get(nextId)!;
				timers.delete(nextId);
				current = timer.at;
				timer.callback();
			}
			current = target;
		},
		pendingCount: () => timers.size
	};
}

describe('createMarkdownParseScheduler', () => {
	it('parses initial content immediately', () => {
		const clock = createFakeClock();
		let latest = 'first';
		const parsed: string[] = [];
		const scheduler = createMarkdownParseScheduler(() => parsed.push(latest), clock);

		scheduler.parseNow();

		expect(parsed).toEqual(['first']);
		expect(clock.pendingCount()).toBe(0);
	});

	it('coalesces streaming updates and always parses the latest content', () => {
		const clock = createFakeClock();
		let latest = 'a';
		const parsed: string[] = [];
		const scheduler = createMarkdownParseScheduler(() => parsed.push(latest), clock);

		scheduler.parseNow();
		latest = 'ab';
		scheduler.schedule();
		latest = 'abc';
		scheduler.schedule();

		expect(clock.pendingCount()).toBe(1);
		clock.advance(STREAMING_MARKDOWN_PARSE_INTERVAL_MS - 1);
		expect(parsed).toEqual(['a']);
		clock.advance(1);
		expect(parsed).toEqual(['a', 'abc']);
		expect(clock.pendingCount()).toBe(0);
	});

	it('caps parses to one per interval while chunks keep arriving', () => {
		const clock = createFakeClock();
		let parseCount = 0;
		const scheduler = createMarkdownParseScheduler(() => parseCount++, clock);

		scheduler.parseNow();
		for (let elapsed = 0; elapsed < 320; elapsed += 10) {
			clock.advance(10);
			scheduler.schedule();
		}

		// Initial parse plus one per 80ms interval over 320ms (t=80, 160, 240, 320).
		expect(parseCount).toBe(5);
		expect(clock.pendingCount()).toBeLessThanOrEqual(1);
	});

	it('flushes a pending update immediately for the final parse', () => {
		const clock = createFakeClock();
		let latest = 'a';
		const parsed: string[] = [];
		const scheduler = createMarkdownParseScheduler(() => parsed.push(latest), clock);

		scheduler.parseNow();
		latest = 'ab';
		scheduler.schedule();
		latest = 'abc';
		scheduler.flush();

		expect(parsed).toEqual(['a', 'abc']);
		expect(clock.pendingCount()).toBe(0);
		clock.advance(STREAMING_MARKDOWN_PARSE_INTERVAL_MS);
		expect(parsed).toEqual(['a', 'abc']);

		// Flushing with nothing pending is a no-op.
		scheduler.flush();
		expect(parsed).toEqual(['a', 'abc']);
	});

	it('cancels pending timers and ignores later work after dispose', () => {
		const clock = createFakeClock();
		const parse = () => {};
		const scheduler = createMarkdownParseScheduler(parse, clock);

		scheduler.schedule();
		expect(clock.pendingCount()).toBe(1);
		scheduler.dispose();
		expect(clock.pendingCount()).toBe(0);

		clock.advance(STREAMING_MARKDOWN_PARSE_INTERVAL_MS * 2);
		scheduler.schedule();
		scheduler.flush();
		scheduler.parseNow();
		expect(clock.pendingCount()).toBe(0);
	});
});
