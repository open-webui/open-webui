<script lang="ts">
	import { getContext, onMount } from 'svelte';
	import type { MachineTarget } from '$lib/apis/machines';
	import { disconnectGitHost, getGitAccount, type GitAccount } from '$lib/apis/machines/git';
	import Spinner from '../common/Spinner.svelte';
	import GitSignIn from './GitSignIn.svelte';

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

	const read = (name: string): Promise<Row> =>
		getGitAccount(target, name).then(
			(account) => ({ name: account.host, account }),
			(err) => ({ name, error: err instanceof Error ? err.message : String(err) })
		);

	// GitHub and GitLab always show; other hosts once the machine has a sign-in for them,
	// or when a link names one.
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
	};

	onMount(load);
</script>

<section aria-label={$i18n.t('Git accounts')} class="text-xs text-base-600 dark:text-base-400">
	<div class="px-4 pb-1 text-base-500 dark:text-base-400">
		{$i18n.t(
			'Sign-ins this machine uses to clone, push and pull, and for pull requests and issues, in the Git panel, terminals and agents.'
		)}
	</div>
	<div class="px-2 pt-2 pb-3">
		{#if loading}
			<div class="flex justify-center py-6"><Spinner className="size-4" /></div>
		{:else}
			{#each rows as row (row.name)}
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
								>{row.account.account
									? `${row.account.account} · ${providers[row.account.provider]}`
									: providers[row.account.provider]}</span
							>{/if}
						<span class="flex-1"></span>
						{#if busy === row.name}
							<Spinner className="size-3.5 shrink-0" />
						{:else if row.account?.account}
							<button
								type="button"
								class="shrink-0 text-base-500 hover:text-base-800 dark:hover:text-base-200"
								on:click={() => signOut(row.name)}>{$i18n.t('Sign out')}</button
							>
						{:else if row.account && !row.account.methods.length}
							<span class="shrink-0 text-base-400 dark:text-base-600"
								>{$i18n.t('Needs GitHub CLI on the machine')}</span
							>
						{:else if row.account && open !== row.name}
							<button
								type="button"
								class="shrink-0 text-base-500 hover:text-base-800 dark:hover:text-base-200"
								on:click={() => (open = row.name)}>{$i18n.t('Sign in')}</button
							>
						{:else if open === row.name}
							<button
								type="button"
								class="shrink-0 text-base-500 hover:text-base-800 dark:hover:text-base-200"
								on:click={() => (open = '')}>{$i18n.t('Cancel')}</button
							>
						{/if}
					</div>
					{#if row.error}<div
							role="alert"
							class="ps-3.5 pt-1 break-words text-red-600 dark:text-red-400"
						>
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
		{/if}
	</div>
</section>
