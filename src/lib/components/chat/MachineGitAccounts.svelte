<script lang="ts">
	import { getContext, onMount, tick } from 'svelte';
	import type { MachineTarget } from '$lib/apis/machines';
	import { disconnectGitHost, getGitAccount, type GitAccount } from '$lib/apis/machines/git';
	import { focusIfLost, withListFocus } from '$lib/utils/listFocus';
	import Spinner from '../common/Spinner.svelte';
	import GitSignIn from './GitSignIn.svelte';
	import Icon from './FileNav/Icon.svelte';

	export let target: MachineTarget;
	/** A host name or clone URL to open on, such as the one a clone was refused by. */
	export let host = '';

	const i18n = getContext<any>('i18n');
	const providers = { github: 'GitHub', gitlab: 'GitLab', gitea: 'Gitea', forgejo: 'Forgejo' };
	type Row = { name: string; account?: GitAccount; error?: string };
	let rows: Row[] = [];
	let loading = true;
	let open = '';
	let busy = '';
	let adding = false;
	let server = '';
	let addError = '';
	let checking = false;
	let accountList: HTMLDivElement;
	let serverInput: HTMLInputElement;
	let addServerButton: HTMLButtonElement;
	// Public servers people use most, offered while adding one; any address works.
	const servers = [
		{ host: 'codeberg.org', provider: 'Forgejo' },
		{ host: 'gitea.com', provider: 'Gitea' }
	];
	$: suggestions = servers.filter(
		(item) =>
			!rows.some((row) => row.name === item.host) && item.host.includes(server.trim().toLowerCase())
	);

	const read = (name: string): Promise<Row> =>
		getGitAccount(target, name).then(
			(account) => ({ name: account.host, account }),
			(err) => ({ name, error: err instanceof Error ? err.message : String(err) })
		);

	// GitHub and GitLab always show; other hosts once the machine has a sign-in for them,
	// or when a link names one.
	const fixed = ['github.com', 'gitlab.com'];
	const load = async () => {
		const first = await read('github.com');
		const names = ['gitlab.com', ...(first.account?.hosts ?? []), ...(host ? [host] : [])];
		const loaded = [first, ...(await Promise.all(names.map(read)))];
		rows = loaded.filter((row, i) => loaded.findIndex((other) => other.name === row.name) === i);
		const linked = host ? loaded.at(-1) : null;
		open =
			rows.find((row) => row.account?.login?.code)?.name ??
			(linked?.account && !linked.account.account ? linked.name : '');
		loading = false;
	};

	const refresh = async (name: string) => {
		const row = await read(name);
		rows = rows.map((other) => (other.name === name ? row : other));
	};

	const signOut = async (name: string) => {
		busy = name;
		try {
			await disconnectGitHost(target, name);
		} catch (err) {
			rows = rows.map((row) =>
				row.name === name
					? { ...row, error: err instanceof Error ? err.message : String(err) }
					: row
			);
		}
		await refresh(name);
		busy = '';
		forget(name);
	};

	// A server leaves the list once the machine has no sign-in for it.
	const forget = (name: string) => {
		if (!fixed.includes(name))
			rows = rows.filter((row) => row.name !== name || row.account?.account || row.error);
	};

	const addServer = async (address = server) => {
		server = address;
		if (checking || !server.trim()) return;
		checking = true;
		addError = '';
		const row = await read(server.trim());
		checking = false;
		if (row.error) {
			addError = row.error;
			await tick();
			focusIfLost(serverInput);
			return;
		}
		if (!rows.some((other) => other.name === row.name)) rows = [...rows, row];
		if (!row.account?.account) open = row.name;
		adding = false;
		server = '';
		await tick();
		focusIfLost(addServerButton);
	};

	onMount(load);
</script>

<section aria-label={$i18n.t('Git accounts')} class="text-xs text-base-600 dark:text-base-400">
	<div class="sr-only" aria-live="polite" aria-atomic="true">{addError}</div>

	<div class="sr-only" aria-live="polite" aria-atomic="true">
		{[...new Set(rows.map((row) => row.error ?? ''))].join(' ')}
	</div>

	<div class="px-4 pb-1 text-base-500 dark:text-base-400">
		{$i18n.t(
			'Sign-ins this machine uses to clone, push and pull, and for pull requests and issues, in the Git panel, terminals and agents.'
		)}
	</div>
	<div bind:this={accountList} class="px-2 pt-2 pb-3">
		{#if loading}
			<div class="flex justify-center py-6"><Spinner className="size-4" /></div>
		{:else}
			{#each rows.filter((row) => !row.account) as row (row.name)}
				<div class="px-2 py-1.5 break-words text-red-600 dark:text-red-400">
					{row.error}
				</div>
			{/each}
			{#each rows.filter((row) => row.account) as row (row.name)}
				<div
					class="rounded-xl px-2 py-1.5 {open === row.name ? 'bg-base-50/60 dark:bg-base-0/3' : ''}"
				>
					<div class="flex min-h-6 items-center gap-2">
						<span
							class="size-1.5 shrink-0 rounded-full {row.account?.account
								? 'bg-green-500 dark:bg-green-400'
								: 'bg-base-300 dark:bg-base-700'}"
						></span>
						<span class="min-w-0 truncate text-base-800 dark:text-base-200">{row.name}</span>
						{#if row.account}<span class="min-w-0 truncate text-base-500"
								>{[row.account.account, providers[row.account.provider]]
									.filter(Boolean)
									.join(' · ')}</span
							>{/if}
						<span class="flex-1"></span>
						{#if row.account && !row.account.account && !row.account.methods.length}
							<span class="shrink-0 text-base-400 dark:text-base-600"
								>{$i18n.t('Needs GitHub CLI on the machine')}</span
							>
						{:else if row.account}
							<button
								type="button"
								class="shrink-0 text-base-500 hover:text-base-800 dark:hover:text-base-200"
								data-focus-row={row.name}
								aria-expanded={row.account.account ? undefined : open === row.name}
								aria-busy={busy === row.name}
								on:click={() => {
									if (busy) return;
									if (row.account?.account)
										withListFocus(accountList, row.name, signOut, addServerButton);
									else if (open === row.name)
										withListFocus(
											accountList,
											row.name,
											() => {
												open = '';
												forget(row.name);
											},
											addServerButton
										);
									else open = row.name;
								}}
							>
								{#if busy === row.name}
									<Spinner className="size-3.5 shrink-0" />
									<span class="sr-only">{$i18n.t('Sign out')}</span>
								{:else if row.account.account}
									{$i18n.t('Sign out')}
								{:else if open === row.name}
									{$i18n.t('Cancel')}
								{:else}
									{$i18n.t('Sign in')}
								{/if}
							</button>
						{/if}
					</div>
					{#if row.error}<div class="ps-3.5 pt-1 break-words text-red-600 dark:text-red-400">
							{row.error}
						</div>{/if}
					{#if open === row.name && row.account && !row.account.account}
						<div class="ps-3.5 pt-1.5 pb-1">
							<GitSignIn
								{target}
								account={row.account}
								onConnected={async () => {
									open = '';
									await refresh(row.name);
								}}
							/>
						</div>
					{/if}
				</div>
			{/each}
			<div class="px-2 py-1">
				{#if adding}
					<form
						class="flex min-h-6 items-center gap-2"
						on:submit|preventDefault={() => addServer()}
					>
						<span class="flex size-1.5 shrink-0 items-center justify-center text-base-400"
							><Icon name="plus" class="size-2.5" /></span
						>
						<!-- svelte-ignore a11y_autofocus -->
						<input
							bind:this={serverInput}
							class="min-w-0 flex-1 bg-transparent text-xs text-base-800 outline-hidden placeholder:text-base-400 dark:text-base-200 dark:placeholder:text-base-600"
							autocapitalize="off"
							autocorrect="off"
							spellcheck="false"
							bind:value={server}
							placeholder="git.example.com"
							aria-label={$i18n.t('Server address')}
							autofocus
							disabled={checking}
						/>
						{#if checking}
							<Spinner className="size-3.5 shrink-0" />
						{:else}
							<button
								type="submit"
								class="shrink-0 text-base-500 hover:text-base-800 dark:hover:text-base-200 disabled:opacity-50"
								disabled={!server.trim()}>{$i18n.t('Add')}</button
							>
						{/if}
						<button
							type="button"
							class="shrink-0 text-base-500 hover:text-base-800 dark:hover:text-base-200"
							on:click={async () => {
								adding = false;
								server = addError = '';
								await tick();
								focusIfLost(addServerButton);
							}}>{$i18n.t('Cancel')}</button
						>
					</form>
					{#if !checking && suggestions.length}
						<div
							class="flex flex-wrap items-center gap-x-1.5 ps-3.5 text-base-400 dark:text-base-600"
						>
							{#each suggestions as item, i (item.host)}
								{#if i}<span>·</span>{/if}<button
									type="button"
									class="hover:text-base-700 dark:hover:text-base-300"
									title={item.provider}
									on:click={() => addServer(item.host)}>{item.host}</button
								>
							{/each}
						</div>
					{/if}
					{#if addError}<div class="ps-3.5 pt-1 break-words text-red-600 dark:text-red-400">
							{addError}
						</div>{/if}
				{:else}
					<button
						bind:this={addServerButton}
						type="button"
						class="flex min-h-6 w-full items-center gap-2 text-start text-base-500 hover:text-base-800 dark:hover:text-base-200"
						on:click={() => {
							adding = true;
							server = addError = '';
						}}
						><span class="flex size-1.5 shrink-0 items-center justify-center"
							><Icon name="plus" class="size-2.5" /></span
						>{$i18n.t('Add server')}</button
					>
				{/if}
			</div>
		{/if}
	</div>
</section>
