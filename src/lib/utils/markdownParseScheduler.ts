/** Fixed parse interval for streaming Markdown (~12.5 parses per second). */
export const STREAMING_MARKDOWN_PARSE_INTERVAL_MS = 80;

type TimerHandle = ReturnType<typeof setTimeout>;

export interface MarkdownParseSchedulerOptions {
	intervalMs?: number;
	now?: () => number;
	setTimer?: (callback: () => void, delayMs: number) => TimerHandle;
	clearTimer?: (timer: TimerHandle) => void;
}

export interface MarkdownParseScheduler {
	/** Parse immediately, cancelling any pending throttled parse. */
	parseNow(): void;
	/** Coalesce streaming updates into at most one parse per interval. */
	schedule(): void;
	/** Run a pending throttled parse now, if there is one. */
	flush(): void;
	/** Cancel any pending timer and ignore future work (component destroy). */
	dispose(): void;
}

export function createMarkdownParseScheduler(
	parse: () => void,
	options: MarkdownParseSchedulerOptions = {}
): MarkdownParseScheduler {
	const intervalMs = options.intervalMs ?? STREAMING_MARKDOWN_PARSE_INTERVAL_MS;
	const now = options.now ?? (() => Date.now());
	const setTimer = options.setTimer ?? ((callback, delayMs) => setTimeout(callback, delayMs));
	const clearTimer = options.clearTimer ?? ((timer) => clearTimeout(timer));

	let timer: TimerHandle | null = null;
	let lastParseAt = -Infinity;
	let disposed = false;

	const clearPending = () => {
		if (timer !== null) {
			clearTimer(timer);
			timer = null;
		}
	};

	const run = () => {
		clearPending();
		if (disposed) return;
		lastParseAt = now();
		parse();
	};

	return {
		parseNow() {
			if (disposed) return;
			run();
		},
		schedule() {
			if (disposed || timer !== null) return;
			const elapsed = now() - lastParseAt;
			const delay = elapsed >= intervalMs ? 0 : intervalMs - elapsed;
			timer = setTimer(() => {
				timer = null;
				run();
			}, delay);
		},
		flush() {
			if (disposed || timer === null) return;
			run();
		},
		dispose() {
			disposed = true;
			clearPending();
		}
	};
}
