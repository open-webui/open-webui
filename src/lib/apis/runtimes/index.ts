import { WEBUI_API_BASE_URL } from '$lib/constants';
import type { SSHTarget } from '$lib/apis/machines';

export type RuntimeType = 'llama.cpp' | 'ollama';

export type RuntimeTarget = { id: string; ssh?: SSHTarget & { host_key: string } };

export type RuntimeOffer = {
	type: RuntimeType;
	name: string;
	website: string;
	available: boolean;
	reason: string | null;
	build: string | null;
	version?: string;
	port: number;
};

export type Runtime = {
	id: string;
	type: RuntimeType;
	name: string;
	port: number;
	local?: Record<string, never>;
	ssh?: SSHTarget;
	build?: string;
	version?: string;
	enabled?: boolean;
	root?: string;
	status: 'installing' | 'ready' | 'error';
	error?: string | null;
	url: string; // the connection's URL
	connection: 'openai' | 'ollama';
};

const request = async <T>(
	token: string,
	path: string,
	method = 'GET',
	body?: unknown
): Promise<T> => {
	const res = await fetch(`${WEBUI_API_BASE_URL}/runtimes${path}`, {
		method,
		headers: {
			...(token && { Authorization: `Bearer ${token}` }),
			...(body !== undefined ? { 'Content-Type': 'application/json' } : {})
		},
		...(body !== undefined ? { body: JSON.stringify(body) } : {})
	});
	const data = await res.json().catch(() => null);
	if (!res.ok) {
		const detail = data?.detail;
		throw new Error(
			typeof detail === 'string'
				? detail
				: Array.isArray(detail)
					? detail.map((item) => item?.msg ?? String(item)).join('; ')
					: res.statusText
		);
	}
	return data as T;
};

export const getRuntimes = (token: string) => request<Runtime[]>(token, '/');

export const probeRuntimes = (token: string, target: RuntimeTarget) =>
	request<{ system: string; runtimes: RuntimeOffer[] }>(token, '/probe', 'POST', target);

export const installRuntime = (
	token: string,
	form: RuntimeTarget & { type: RuntimeType; name: string; port: number }
) => request<{ id: string; status: string; url: string }>(token, '/', 'POST', form);

export const restartRuntime = (token: string, id: string) =>
	request<{ status: boolean }>(token, `/${id}/restart`, 'POST');

export const setRuntimeEnabled = (token: string, id: string, enabled: boolean) =>
	request<{ status: boolean }>(token, `/${id}/enabled`, 'POST', { enabled });

export const updateRuntime = (token: string, id: string) =>
	request<{ updating: boolean; version: string | null }>(token, `/${id}/update`, 'POST');

export const streamRuntimeLogs = async (
	token: string,
	id: string,
	onText: (text: string) => void,
	signal: AbortSignal
) => {
	const res = await fetch(`${WEBUI_API_BASE_URL}/runtimes/${id}/logs`, {
		headers: { ...(token && { Authorization: `Bearer ${token}` }) },
		signal
	});
	if (!res.ok || !res.body) {
		const data = await res.json().catch(() => null);
		throw new Error(typeof data?.detail === 'string' ? data.detail : res.statusText);
	}
	const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
	let rest = '';
	for (;;) {
		const { value, done } = await reader.read();
		if (done) break;
		const parts = (rest + value).split('\n');
		rest = parts.pop() ?? '';
		if (parts.length) onText(parts.map((part) => JSON.parse(part)).join(''));
	}
};

export const removeRuntime = (token: string, id: string, force = false) =>
	request<{ status: boolean }>(token, `/${id}${force ? '?force=true' : ''}`, 'DELETE');

export type HuggingFaceVariant = {
	stem: string; // file name without shard numbers: what to pull, and the model's name
	name: string;
	files: string[];
	size: number;
	vision: boolean;
};

export const searchHuggingFace = (token: string, query: string) =>
	request<{ repo: string; downloads: number; likes: number }[]>(
		token,
		`/huggingface/search?q=${encodeURIComponent(query)}`
	);

export const getHuggingFaceVariants = (token: string, repo: string) =>
	request<HuggingFaceVariant[]>(token, `/huggingface?repo=${encodeURIComponent(repo)}`);

export const getRuntimeModels = (token: string, id: string) =>
	request<{ name: string; size: number }[]>(token, `/${id}/models`);

export type RuntimeModelInfo = {
	file: string;
	version: number;
	tensor_count: number;
	metadata: Record<string, unknown>;
};

export const getRuntimeModelInfo = (token: string, id: string, name: string) =>
	request<RuntimeModelInfo[]>(token, `/${id}/models/${encodeURIComponent(name)}`);

export const pullRuntimeModel = (token: string, id: string, repo: string, stem: string) =>
	request<{ status: string }>(token, `/${id}/models`, 'POST', { repo, stem });

export const cancelRuntimePull = (token: string, id: string) =>
	request<{ status: boolean }>(token, `/${id}/models/pull`, 'DELETE');

export const deleteRuntimeModel = (token: string, id: string, name: string) =>
	request<{ status: boolean }>(token, `/${id}/models/${encodeURIComponent(name)}`, 'DELETE');
