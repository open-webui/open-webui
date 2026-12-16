<script lang="ts">
	import { getContext, onMount } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { WEBUI_NAME, socket, user } from '$lib/stores';
	import { folderStates, loadFolderDetails } from '$lib/stores/folderStates';
	import { getFolderAutomations, type FolderAutomation } from '$lib/apis/automations';

	import PageTitle from '$lib/components/common/PageTitle.svelte';
	import FolderAutomations from '$lib/components/chat/Placeholder/FolderAutomations.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	/** One folder's automations, whoever made them. The folder's Overview opens it in a tab. */
	export let id: string;

	let automations: FolderAutomation[] = [];
	let loading = true;
	let query = '';
	let searchInput: HTMLInputElement;
	let list: FolderAutomations;

	$: if (id) void loadFolderDetails(localStorage.token, id).catch(() => {});
	$: folder = $folderStates[id]?.details ?? null;
	$: canCreate = $user?.role === 'admin' || folder?.user_id === $user?.id || !!folder?.write_access;

	const load = async () => {
		try {
			automations = await getFolderAutomations(localStorage.token, id);
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			loading = false;
		}
	};

	onMount(() => {
		void load();
		const connection = $socket;
		connection?.on('automation:list', load);
		return () => connection?.off('automation:list', load);
	});
</script>

<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
<PageTitle title={$i18n.t('Automations') + ' / ' + $WEBUI_NAME} />

<div class="flex h-full flex-col @container">
	<div class="flex h-8 shrink-0 items-center gap-1 px-3 pb-1">
		<label
			class="flex h-full min-w-0 flex-1 items-center gap-2 px-1 text-base-400 dark:text-base-500"
		>
			<Icon name="search" class="size-3.5 shrink-0" />
			<input
				bind:this={searchInput}
				class="min-w-0 flex-1 bg-transparent text-[0.8125rem] text-base-800 outline-hidden placeholder:text-base-400 dark:text-base-100 dark:placeholder:text-base-500"
				aria-label={$i18n.t('Search Automations')}
				placeholder={$i18n.t('Search Automations')}
				maxlength="256"
				bind:value={query}
				on:keydown={(event) => {
					if (event.isComposing || event.key !== 'Escape') return;
					if (query) query = '';
					else searchInput.blur();
				}}
			/>
			{#if query}
				<button
					type="button"
					class="flex size-4 shrink-0 items-center justify-center rounded-full hover:text-base-700 dark:hover:text-base-200"
					aria-label={$i18n.t('Clear search')}
					on:mousedown|preventDefault
					on:click={() => {
						query = '';
						searchInput?.focus();
					}}><XMark className="size-3" strokeWidth="2" /></button
				>
			{/if}
		</label>
		{#if canCreate}
			<button
				type="button"
				class="relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0"
				aria-label={$i18n.t('New automation')}
				title={$i18n.t('New automation')}
				on:click={() => list?.startNew()}><Plus className="size-3.5" strokeWidth="2" /></button
			>
		{/if}
	</div>
	<div class="min-h-0 flex-1">
		<FolderAutomations
			bind:this={list}
			folderId={id}
			{automations}
			{loading}
			{canCreate}
			{query}
			onReload={load}
		/>
	</div>
</div>
