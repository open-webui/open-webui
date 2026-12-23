<script lang="ts">
	import { getContext, onDestroy } from 'svelte';
	import type { MachineTarget } from '$lib/apis/machines';
	import {
		cloneRepository,
		getGitAccount,
		needsGitSignIn,
		type GitAccount
	} from '$lib/apis/machines/git';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import MachineSettingsModal from '../MachineSettingsModal.svelte';
	import Icon from './Icon.svelte';
	import { announce } from '$lib/utils/announce';

	const i18n = getContext<any>('i18n');
	export let machine: MachineTarget;

	export let directory: string;
	export let disabled = false;
	export let onCloned: (path: string) => void;
	export let onCancel: () => void;
	let url = '';
	let cloning = false;
	let cloningDirectory = '';
	let error = '';
	// The URL's host and who this machine is signed in to it as; none for other hosts.
	let host: GitAccount | null = null;
	let checked = '';
	let showGitAccounts = false;
	const controller = new AbortController();
	onDestroy(() => controller.abort());

	const checkHost = async () => {
		const value = url.trim();
		if (value === checked) return;
		checked = value;
		const found = value ? await getGitAccount(machine, value).catch(() => null) : null;
		if (checked === value) host = found;
	};

	async function submit() {
		if (disabled || cloning) return;
		cloning = true;
		announce($i18n.t('Cloning…'));
		cloningDirectory = directory;
		error = '';
		try {
			void checkHost();
			const path = await cloneRepository(machine, directory, url, controller.signal);
			if (!controller.signal.aborted) onCloned(path);
		} catch (err) {
			if (!controller.signal.aborted)
				error = err instanceof Error ? err.message : $i18n.t('Failed to clone repository');
		} finally {
			cloning = false;
		}
	}
</script>

<form class="space-y-2 text-xs" on:submit|preventDefault={submit} aria-busy={cloning}>
	<div class="sr-only" aria-live="polite" aria-atomic="true">{error}</div>

	<div class="space-y-2 px-2">
		<label class="block">
			<span class="text-base-600 dark:text-base-400">{$i18n.t('Repository URL')}</span>
			<input
				class="mt-1 w-full h-7 rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500 disabled:opacity-50"
				type="text"
				autocapitalize="off"
				autocorrect="off"
				spellcheck="false"
				bind:value={url}
				placeholder="https://github.com/owner/repository.git"
				required
				disabled={cloning}
				on:change={checkHost}
			/>
		</label>
		{#if host}<div class="flex items-center gap-1.5 text-base-500 dark:text-base-400">
				<span
					class="size-1.5 shrink-0 rounded-full {host.account
						? 'bg-green-500 dark:bg-green-400'
						: 'bg-base-300 dark:bg-base-700'}"
				></span>
				<span class="min-w-0 truncate"
					>{host.account
						? $i18n.t('{{host}} · signed in as {{account}}', {
								host: host.host,
								account: host.account
							})
						: $i18n.t('{{host}} · not signed in', { host: host.host })}</span
				>
				{#if !host.account}<button
						type="button"
						class="shrink-0 underline decoration-base-300 underline-offset-2 hover:text-base-700 dark:decoration-base-700 dark:hover:text-base-200"
						on:click={() => (showGitAccounts = true)}>{$i18n.t('Sign in…')}</button
					>{/if}
			</div>{/if}

		{#if error}<div
				class="max-h-24 overflow-y-auto whitespace-pre-wrap break-words text-red-600 dark:text-red-400"
			>
				{error}
				{#if host && needsGitSignIn(error)}<button
						type="button"
						class="ms-1 underline underline-offset-2"
						on:click={() => (showGitAccounts = true)}
						>{$i18n.t('Sign in to {{host}}…', { host: host.host })}</button
					>{/if}
			</div>{/if}
	</div>
	<div class="flex items-center gap-2 px-2">
		<div
			class="min-w-0 flex-1 truncate text-base-500"
			title={cloning ? cloningDirectory : directory}
		>
			{$i18n.t('Clone into {{directory}}', { directory: cloning ? cloningDirectory : directory })}
		</div>
		<button
			type="button"
			class="h-7 shrink-0 rounded-lg px-2 hover:bg-base-100 dark:hover:bg-base-850 disabled:opacity-50"
			disabled={cloning}
			on:click={onCancel}>{$i18n.t('Cancel')}</button
		>
		<button
			type="submit"
			class="flex h-7 shrink-0 items-center gap-1.5 rounded-lg bg-base-900 px-2 text-base-0 hover:bg-base-1000 dark:bg-base-100 dark:text-base-900 {cloning
				? 'cursor-wait'
				: 'disabled:cursor-not-allowed disabled:opacity-50'}"
			disabled={disabled || cloning || !url.trim()}
			aria-busy={cloning}
		>
			{#if cloning}<Spinner className="size-4 shrink-0" />{:else}<Icon
					name="git-branch"
					class="size-3.5"
				/>{/if}
			{cloning ? $i18n.t('Cloning…') : $i18n.t('Clone repository')}
		</button>
	</div>
</form>

{#if showGitAccounts}
	<MachineSettingsModal
		tab="git"
		target={machine}
		host={url.trim()}
		onClose={() => {
			showGitAccounts = false;
			checked = '';
			error = '';
			void checkHost();
		}}
	/>
{/if}
