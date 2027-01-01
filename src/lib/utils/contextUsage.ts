import { getUsageTokenCount, isRasterImageContentType } from '$lib/utils';

export type ContextBreakdown = { system: number; tools: number; summary: number };

type ContextMessage = {
	role?: string;
	content?: unknown;
	output?: unknown[];
	tool_calls?: unknown;
	files?: { url?: string }[];
	usage?: Record<string, unknown>;
	info?: { usage?: Record<string, unknown> };
	id?: string;
	contextSummary?: string | null;
	context_summary?: string | null;
	contextSummaryReplyId?: string | null;
	error?: unknown;
	contextBreakdown?: ContextBreakdown;
};

type CheckpointItem = { type?: string; status?: string; call_id?: string; summary?: string };

export const estimateTokens = (value: unknown): number => {
	if (value === null || value === undefined || value === '') return 0;
	if (typeof value !== 'string') {
		try {
			value = JSON.stringify(value);
		} catch {
			value = String(value);
		}
	}
	return Math.max(1, Math.floor(String(value).length / 4));
};

// Not counted: our own bookkeeping, plus reasoning ciphertext whose length says nothing about its tokens.
const OUTPUT_METADATA_KEYS = new Set([
	'encrypted_content',
	'id',
	'original_arguments',
	'display_labels',
	'embeds',
	'tool_id',
	'tool_type',
	'started_at',
	'ended_at',
	'duration',
	'files'
]);

const isImage = (item: unknown): boolean => {
	const { type, content_type } = (item ?? {}) as { type?: string; content_type?: string };
	return type === 'image' || type === 'input_image' || isRasterImageContentType(content_type);
};

const estimatePartsTokens = (parts: unknown[]): number =>
	parts.reduce<number>((total, part) => {
		// Rough estimate, same as the backend; actual tokens vary by model and image size.
		if (isImage(part)) return total + 2000;
		return total + estimateTokens((part as { text?: string })?.text || part);
	}, 0);

const estimateOutputTokens = (output: unknown[]): number =>
	output.reduce<number>((total, item) => {
		if (!item || typeof item !== 'object') return total + estimateTokens(item);
		const sent = Object.fromEntries(
			Object.entries(item).filter(([key]) => !OUTPUT_METADATA_KEYS.has(key))
		);
		if (Array.isArray(sent.output)) {
			total += estimatePartsTokens(sent.output);
			delete sent.output;
		}
		return total + estimateTokens(sent);
	}, 0);

export const estimateMessagesTokens = (messages: ContextMessage[]): number =>
	messages.reduce((total, message) => {
		// Structured output already includes the assistant text and tool calls.
		let next = total + 4;
		next += message.output?.length
			? estimateOutputTokens(message.output)
			: estimateTokens(message.content) + estimateTokens(message.tool_calls);
		let files = message.files ?? [];
		if (message.role === 'user') {
			// Images are sent as image parts, not file tags. Without a URL they are not sent.
			next += estimatePartsTokens(files.filter((file) => isImage(file) && file.url));
			files = files.filter((file) => !isImage(file));
		}
		if (files.length) {
			next += estimateTokens(
				JSON.stringify(files).replace(/data:[\w/+.;=%-]*;base64,[A-Za-z0-9+/=]*/g, '')
			);
		}
		return next;
	}, 0);

// Usage objects survive message copies between streaming events. Weak keys let old
// checkpoints disappear when a new usage snapshot or chat replaces them.
const usageCheckpoints = new WeakMap<object, number>();

export const captureUsageCheckpoint = (message: ContextMessage): void => {
	const usage = message.usage ?? message.info?.usage;
	// Tool results that end the reply came back after the report.
	const output = [...(message.output ?? [])] as { type?: string }[];
	while (output.at(-1)?.type === 'function_call_output') output.pop();
	if (usage) usageCheckpoints.set(usage, estimateMessagesTokens([{ ...message, output }]));
};

export const estimateUsageGrowth = (message: ContextMessage): number => {
	const usage = message.usage ?? message.info?.usage;
	if (!usage) return 0;
	const tokens = estimateMessagesTokens([message]);
	if (!usageCheckpoints.has(usage)) {
		// shortcut: loaded chats anchor here; persist checkpoints if reloads must retain in-flight estimates.
		captureUsageCheckpoint(message);
	}
	return Math.max(0, tokens - usageCheckpoints.get(usage)!);
};

const getContextSummary = (message: ContextMessage): string | null => {
	const value = message.contextSummary ?? message.context_summary;
	return typeof value === 'string' && value.trim() ? value : null;
};

const withoutUsage = (message: ContextMessage): ContextMessage => ({
	...message,
	usage: undefined,
	info: message.info && { ...message.info, usage: undefined }
});

const applyLatestSummaryCheckpoint = (messages: ContextMessage[]): [ContextMessage[], string] => {
	for (let idx = messages.length - 1; idx >= 0; idx -= 1) {
		const message = messages[idx];
		const summary = getContextSummary(message);
		if (summary) {
			const [[trimmedMessage]] = applyLatestSummaryCheckpoint([
				{ ...message, contextSummary: null, context_summary: null }
			]);
			// Replies counted before the summary still carry the replaced history's usage.
			messages = [trimmedMessage, ...messages.slice(idx + 1)];
			idx = Math.max(
				0,
				messages.findIndex((entry) => entry.id === message.contextSummaryReplyId)
			);
			return [
				messages.map((entry, position) => (position <= idx ? withoutUsage(entry) : entry)),
				summary
			];
		}

		const output = (message.output ?? []) as CheckpointItem[];
		const marker = output
			.filter((item) => item.type === 'open_webui:context_compaction' && item.summary)
			.at(-1);
		if (!marker?.summary) continue;

		for (let cutIdx = idx; cutIdx >= 0; cutIdx -= 1) {
			const cutOutput = (messages[cutIdx].output ?? []) as CheckpointItem[];
			let start = cutOutput.findIndex(
				(item) => item.type === 'function_call' && item.call_id === marker.call_id
			);
			if (start === -1) {
				if (cutIdx < idx && getContextSummary(messages[cutIdx])) break;
				continue;
			}
			while (start && cutOutput[start - 1].type !== 'function_call_output') start -= 1;

			// No model call answered after the compaction, so the usage up to it predates it.
			const answered =
				!message.error &&
				output
					.slice(output.indexOf(marker) + 1)
					.some((item) => item.type !== 'reasoning' && item.status === 'completed');
			const usableMessages = answered
				? messages
				: messages.map((entry, position) => (position <= idx ? withoutUsage(entry) : entry));
			return [
				[
					...usableMessages.slice(Math.max(0, cutIdx - 1), cutIdx),
					{
						...usableMessages[cutIdx],
						output: cutOutput
							.slice(start)
							.filter((item) => item.type !== 'open_webui:context_compaction')
					},
					...usableMessages.slice(cutIdx + 1)
				],
				marker.summary
			];
		}
	}
	return [messages, ''];
};

export const estimateRequestTokens = (messages: ContextMessage[], system: string): number => {
	const [sentMessages, summary] = applyLatestSummaryCheckpoint(messages);
	// Growth is measured against the untrimmed reply.
	const savedMessages = messages.slice(messages.length - sentMessages.length);
	for (let idx = sentMessages.length - 1; idx >= 0; idx -= 1) {
		const usageTokens = getUsageTokenCount(
			sentMessages[idx].usage ?? sentMessages[idx].info?.usage
		);
		if (usageTokens) {
			return (
				usageTokens +
				estimateUsageGrowth(savedMessages[idx]) +
				estimateMessagesTokens(sentMessages.slice(idx + 1))
			);
		}
	}
	return estimateTokens(system) + estimateTokens(summary) + estimateMessagesTokens(sentMessages);
};

export const getContextBreakdown = (messages: ContextMessage[], total: number) => {
	const parts = messages.findLast((message) => message.contextBreakdown)?.contextBreakdown;
	if (!parts) return null;
	// The parts are chars/4 estimates while the total is usually measured, so split the total by
	// each part's estimated share instead of subtracting estimates from it.
	const [sentMessages, contextSummary] = applyLatestSummaryCheckpoint(messages);
	const conversation = estimateMessagesTokens(sentMessages);
	const summaryTokens = estimateTokens(contextSummary) || parts.summary;
	const scale = total / (parts.system + parts.tools + summaryTokens + conversation || 1);
	const system = Math.round(parts.system * scale);
	const tools = Math.round(parts.tools * scale);
	const summary = Math.round(summaryTokens * scale);
	return { system, tools, summary, conversation: Math.max(0, total - system - tools - summary) };
};
