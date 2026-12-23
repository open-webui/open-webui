<script lang="ts">
	import { getContext, onMount } from 'svelte';
	import type { MachineTarget } from '$lib/apis/machines';
	import { getGitIdentity, setGitIdentity } from '$lib/apis/machines/git';
	import { user } from '$lib/stores';
	import Spinner from '../common/Spinner.svelte';

	export let target: MachineTarget;

	const i18n = getContext<any>('i18n');
	const inputClass =
		'min-w-0 flex-1 h-7 rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500 disabled:opacity-50';

	let loading = true;
	let saving = false;
	let saved = { name: '', email: '' };
	let isSaved = false;
	let name = '';
	let email = '';
	let error = '';

	$: changed = !isSaved || name.trim() !== saved.name || email.trim() !== saved.email;

	const show = (identity: { name: string; email: string; saved: boolean }) => {
		isSaved = identity.saved;
		saved = { name: identity.name, email: identity.email };
		// Not saved yet: suggest the GitHub account's, else this Open WebUI account's.
		name = identity.name || $user?.name || '';
		email = identity.email || $user?.email || '';
	};

	const save = async () => {
		if (saving) return;
		saving = true;
		error = '';
		try {
			show(await setGitIdentity(target, name, email));
		} catch (err) {
			error = err instanceof Error ? err.message : String(err);
		}
		saving = false;
	};

	onMount(async () => {
		try {
			show(await getGitIdentity(target));
		} catch (err) {
			error = err instanceof Error ? err.message : String(err);
		}
		loading = false;
	});
</script>

<section
	aria-label={$i18n.t('Commit as')}
	class="px-4 pb-4 text-xs text-base-600 dark:text-base-400"
>
	<div class="sr-only" aria-live="polite" aria-atomic="true">{error}</div>

	<div class="text-base-800 dark:text-base-200">{$i18n.t('Commit as')}</div>
	<div class="pt-0.5 pb-2 text-base-500 dark:text-base-400">
		{isSaved || loading
			? $i18n.t('The name and email on commits made on this machine.')
			: $i18n.t('Not set on this machine yet. Save a name and email to commit.')}
	</div>
	{#if loading}
		<div class="flex justify-center py-2"><Spinner className="size-4" /></div>
	{:else}
		<form class="flex flex-wrap items-center gap-2" on:submit|preventDefault={save}>
			<input
				class={inputClass}
				bind:value={name}
				placeholder={$i18n.t('Name')}
				aria-label={$i18n.t('Name')}
				autocomplete="off"
				required
				disabled={saving}
			/>
			<input
				class={inputClass}
				type="email"
				bind:value={email}
				placeholder={$i18n.t('Email')}
				aria-label={$i18n.t('Email')}
				autocomplete="off"
				required
				disabled={saving}
			/>
			<button
				type="submit"
				class="flex h-7 shrink-0 items-center gap-1.5 rounded-lg bg-base-900 px-2 text-base-0 hover:bg-base-1000 dark:bg-base-100 dark:text-base-900 {saving
					? 'cursor-wait'
					: 'disabled:cursor-not-allowed disabled:opacity-50'}"
				disabled={saving || !changed || !name.trim() || !email.trim()}
			>
				{#if saving}<Spinner className="size-4 shrink-0" />{/if}
				{$i18n.t('Save')}
			</button>
		</form>
	{/if}
	{#if error}<div class="pt-1 break-words text-red-600 dark:text-red-400">
			{error}
		</div>{/if}
</section>
