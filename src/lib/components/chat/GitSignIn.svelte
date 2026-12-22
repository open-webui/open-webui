<script lang="ts">
	import { getContext, onDestroy, onMount } from 'svelte';
	import type { MachineTarget } from '$lib/apis/machines';
	import { connectGitHost, getGitAccount, type GitAccount } from '$lib/apis/machines/git';
	import { mobile } from '$lib/stores';
	import { copyToClipboard } from '$lib/utils';
	import { announce } from '$lib/utils/announce';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Icon from './FileNav/Icon.svelte';

	const i18n = getContext<any>('i18n');

	export let target: MachineTarget;
	export let account: GitAccount;
	export let onConnected: () => void;

	let useToken = !account.methods.includes('device');
	let token = '';
	let tokenInput: HTMLInputElement;
	let device: { code: string; url: string } | null = null;
	let connecting = false;
	let error = '';
	let closed = false;
	onDestroy(() => (closed = true));

	// A browser sign-in keeps running on the machine until it is approved or its code expires.
	const follow = async (result: GitAccount) => {
		while (!closed && result.login?.code && result.login.url) {
			device = { code: result.login.code, url: result.login.url };
			result = await getGitAccount(target, account.host, 1);
		}
		if (result.login?.error) throw new Error(result.login.error);
		if (!closed) onConnected();
	};

	const run = async (step: () => Promise<GitAccount>) => {
		if (connecting) return;
		connecting = true;
		error = '';
		try {
			await follow(await step());
		} catch (err) {
			if (!closed) error = err instanceof Error ? err.message : $i18n.t('Failed to connect');
		} finally {
			connecting = false;
			device = null;
		}
	};

	const submit = () =>
		run(() => connectGitHost(target, account.host, useToken ? 'token' : 'device', token));

	// Reopening shows the code of a sign-in that is still waiting.
	onMount(() => {
		if (!$mobile) tokenInput?.focus();
		if (account.login?.code) void run(async () => account);
	});
</script>

<div class="sr-only" aria-live="polite" aria-atomic="true">{device?.code ?? ''}</div>

<form class="space-y-2 text-xs" on:submit|preventDefault={submit} aria-busy={connecting}>
	<div class="space-y-2">
		{#if !useToken}
			{#if device}
				<div class="flex items-center gap-2">
					<button
						type="button"
						class="font-mono text-sm tracking-wider text-base-800 dark:text-base-200 hover:text-base-600 dark:hover:text-base-400"
						title={$i18n.t('Copy')}
						on:click={async () => {
							if (device && (await copyToClipboard(device.code))) announce($i18n.t('Copied'));
						}}>{device.code}</button
					>
					<a
						class="flex items-center gap-1 text-base-500 hover:text-base-700 dark:hover:text-base-300"
						href={device.url}
						target="_blank"
						rel="noopener noreferrer"
						>{$i18n.t('Open {{host}}', { host: new URL(device.url).host })}<Icon
							name="external-link"
							class="size-2.5"
						/></a
					>
				</div>
			{/if}
		{:else}
			<label class="block">
				<span class="text-base-600 dark:text-base-400">{$i18n.t('Access token')}</span>
				<input
					bind:this={tokenInput}
					class="mt-1 w-full h-7 rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500 disabled:opacity-50"
					type="password"
					autocomplete="off"
					bind:value={token}
					required
					disabled={connecting}
				/>
			</label>
			<div class="text-base-500">
				{$i18n.t('Needs read and write access to repositories and issues.')}
				<a
					class="inline-flex items-center gap-1 text-base-600 hover:text-base-800 dark:text-base-400 dark:hover:text-base-200"
					href={account.token_url}
					target="_blank"
					rel="noopener noreferrer"
					>{$i18n.t('Create a token')}<Icon name="external-link" class="size-2.5" /></a
				>
			</div>
		{/if}
		{#if account.methods.length > 1}<button
				type="button"
				class="text-base-500 hover:text-base-700 dark:hover:text-base-300 disabled:opacity-50"
				disabled={connecting}
				on:click={() => {
					useToken = !useToken;
					error = '';
				}}
				>{useToken
					? $i18n.t('Use a one-time code instead')
					: $i18n.t('Use an access token instead')}</button
			>{/if}
		{#if error}<div
				role="alert"
				class="max-h-24 overflow-y-auto whitespace-pre-wrap break-words text-red-600 dark:text-red-400"
			>
				{error}
			</div>{/if}
	</div>
	<div class="flex justify-end">
		<button
			type="submit"
			class="flex h-7 shrink-0 items-center gap-1.5 rounded-lg bg-base-900 px-2 text-base-0 hover:bg-base-1000 dark:bg-base-100 dark:text-base-900 {connecting
				? 'cursor-wait'
				: 'disabled:cursor-not-allowed disabled:opacity-50'}"
			disabled={connecting || (useToken && !token.trim())}
		>
			{#if connecting}<Spinner className="size-4 shrink-0" />{/if}
			{connecting
				? device
					? $i18n.t('Waiting for approval…')
					: $i18n.t('Connecting…')
				: useToken
					? $i18n.t('Connect')
					: $i18n.t('Sign in with GitHub')}
		</button>
	</div>
</form>
