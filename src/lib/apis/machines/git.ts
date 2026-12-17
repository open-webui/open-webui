import { get } from 'svelte/store';
import { config } from '$lib/stores';
import {
	joinMachinePath,
	machineRequest,
	machineHeaders,
	type MachineTarget,
	type MachineProcessOutput
} from './index';

export type GitFile = {
	path: string;
	original_path?: string;
	status: string;
	staged: boolean;
	unstaged: boolean;
	additions: number;
	deletions: number;
	binary?: boolean;
};
export type GitStatus = {
	is_repo: boolean;
	root?: string;
	branch: string;
	head?: string;
	upstream?: string;
	remote_url?: string;
	ahead: number;
	behind: number;
	files: GitFile[];
};
export type GitCommit = {
	hash: string;
	short_hash: string;
	author: string;
	date: string;
	message: string;
};
export type GitBranch = { name: string; current: boolean; upstream: string; is_local?: boolean };
// The repository's host as Open Terminal sees it: which forge, who is signed in, and its counts.
export type GitHost = {
	available: boolean;
	provider?: 'github' | 'gitlab' | 'gitea' | 'forgejo' | null;
	host?: string | null;
	base?: string | null;
	account?: string | null;
	default_branch?: string;
	issues?: boolean;
	open_pull_requests?: number | null;
	open_issues?: number | null;
};

export function gitRemoteWebUrl(remote = ''): string {
	const scp = remote.match(/^[^/@:\s]+@([^/:\s]+):(.+)$/);
	try {
		const url = new URL(scp ? `https://${scp[1]}/${scp[2]}` : remote);
		if (url.protocol === 'ssh:') {
			return new URL(`https://${url.hostname}${url.pathname.replace(/\.git\/?$/, '')}`).href;
		}
		if (!['http:', 'https:'].includes(url.protocol)) return '';
		url.username = url.password = url.search = url.hash = '';
		url.pathname = url.pathname.replace(/\.git\/?$/, '');
		return url.href;
	} catch {
		return '';
	}
}

export async function gitRequest<T>(
	target: MachineTarget,
	directory: string,
	operation: string,
	params: Record<string, string> = {},
	body?: Record<string, unknown>,
	method = body ? 'POST' : 'GET'
): Promise<T> {
	if (!get(config)?.features?.enable_tool_servers) throw new Error('Tool servers are disabled');
	const query = new URLSearchParams({ root: directory, ...params });
	const response = await fetch(`${target.baseUrl}/git/${operation}?${query}`, {
		method,
		headers: {
			...machineHeaders(target),
			...(body ? { 'Content-Type': 'application/json' } : {})
		},
		...(body ? { body: JSON.stringify({ root: directory, ...body }) } : {})
	});
	if (!response.ok) {
		const error = await response.json().catch(() => null);
		if (response.status === 404 && error?.detail === 'Not Found') {
			throw new Error(
				'Git support is unavailable on this connection. Update and restart Open Terminal.'
			);
		}
		throw new Error(
			typeof error?.detail === 'string'
				? error.detail
				: typeof error?.error === 'string'
					? error.error
					: `Git request failed (${response.status})`
		);
	}
	return response.json();
}

export function gitAction<T>(
	target: MachineTarget,
	directory: string,
	action: string,
	fields: Record<string, unknown>
) {
	let operation = action;
	let method = 'POST';
	let body: Record<string, unknown> = { ...fields };
	if (['stage', 'unstage', 'discard'].includes(action)) body = { files: fields.paths };
	if (action === 'branch') body = { name: fields.branch };
	if (action === 'worktree') {
		operation = 'worktrees';
		body = { branch: fields.branch, path: fields.target };
	}
	if (action === 'publish') {
		operation = 'push';
		body = { set_upstream: true };
	}
	if (action === 'rename_branch') {
		operation = 'branch';
		method = 'PATCH';
		body = { old_name: fields.branch, new_name: fields.target };
	}
	if (action === 'delete_branch') {
		operation = 'branch';
		method = 'DELETE';
		body = { name: fields.branch };
	}
	return gitRequest<T>(target, directory, operation, {}, body, method);
}

const normalizeGitUrl = (value: string) =>
	value.trim().replace(/^(https?|ssh):\/\//i, (scheme) => scheme.toLowerCase());

const repositoryFolderName = (url: string) =>
	url
		.trim()
		.replace(/\/+$/, '')
		.split(/[/:]/)
		.pop()
		?.replace(/\.git$/, '') ?? '';

export async function cloneRepository(
	target: Pick<MachineTarget, 'baseUrl' | 'key' | 'context'>,
	directory: string,
	url: string,
	signal?: AbortSignal
): Promise<string> {
	url = normalizeGitUrl(url);
	const name = repositoryFolderName(url);
	if (
		/[\s\x00-\x1f\x7f]/.test(url) ||
		!(/^(https?|ssh):\/\/[^/]+\/.+/.test(url) || /^[\w.-]+@[\w.-]+:.+/.test(url))
	)
		throw new Error('Enter an HTTP(S) or SSH repository URL');
	if (!name || name === '.' || name === '..' || /[/\\\x00-\x1f\x7f]/.test(name))
		throw new Error('Repository URL must include a valid repository name');
	if (!directory) throw new Error('Choose a destination directory');

	const quote = (value: string) => `'${value.replaceAll("'", "'\\''")}'`;
	let result = await machineRequest<MachineProcessOutput>(target, '/execute?wait=1&tail=20', {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({
			command: `git clone -- ${quote(url)} ${quote(`./${name}`)}`,
			cwd: directory,
			env: {
				GIT_TERMINAL_PROMPT: '0',
				GIT_SSH_COMMAND: 'ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -oConnectTimeout=15'
			}
		}),
		signal
	});
	while (result.status === 'running') {
		result = await machineRequest<MachineProcessOutput>(
			target,
			`/execute/${encodeURIComponent(result.id)}/status?wait=1&tail=20`,
			{ signal }
		);
	}
	if (result.status !== 'done' || result.exit_code !== 0) {
		throw new Error(
			result.output
				?.map((entry) => entry.data)
				.join('')
				.trim() || 'Failed to clone repository'
		);
	}
	return joinMachinePath(directory, name);
}

// A host's sign-in on the machine: who is signed in, how to sign in, and a browser sign-in
// waiting for approval. `hosts` lists every host the machine has a sign-in for.
export type GitAccount = {
	provider: 'github' | 'gitlab' | 'gitea' | 'forgejo';
	host: string;
	base: string;
	methods: ('device' | 'token')[];
	token_url: string;
	account: string | null;
	login: { code?: string; url?: string; error?: string } | null;
	hosts: string[];
};

// `host` is a host name or a clone URL; sign-ins belong to the machine, not a repository.
export const getGitAccount = (target: MachineTarget, host: string, wait?: number) =>
	gitRequest<GitAccount>(target, '.', 'account', {
		host: normalizeGitUrl(host),
		...(wait ? { wait: String(wait) } : {})
	});

export const connectGitHost = (
	target: MachineTarget,
	host: string,
	method: 'device' | 'token',
	token = ''
) => gitRequest<GitAccount>(target, '.', 'account', {}, { host, method, token });

export const disconnectGitHost = (target: MachineTarget, host: string) =>
	gitRequest<{ message: string }>(target, '.', 'account', {}, { host }, 'DELETE');

// The name and email the machine commits under. Until `saved`, the values are a suggestion.
export type GitIdentity = { name: string; email: string; saved: boolean };

export const getGitIdentity = (target: MachineTarget) =>
	gitRequest<GitIdentity>(target, '.', 'identity');

export const setGitIdentity = (target: MachineTarget, name: string, email: string) =>
	gitRequest<GitIdentity>(target, '.', 'identity', {}, { name, email });

// Git's own messages when a host wants a sign-in it doesn't have.
export const needsGitSignIn = (message: string) =>
	/could not read (username|password)|authentication failed|invalid username or password|repository not found|returned error: 40[13]/i.test(
		message
	);
