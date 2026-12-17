<script lang="ts">
	import { getContext, onDestroy } from 'svelte';
	import {
		searchFiles,
		type MachineTarget,
		type MachineFileSearchResult
	} from '$lib/apis/machines';
	import { settings } from '$lib/stores';
	import { matchKeybinding, Shortcut } from '$lib/shortcuts';
	import Modal from '$lib/components/common/Modal.svelte';
	import KeyPill from '$lib/components/common/KeyPill.svelte';
	import Icon from '../FileNav/Icon.svelte';
	import { fileIconName } from '../FileNav/fileIcon';

	const i18n = getContext<any>('i18n');
	export let target: MachineTarget;
	export let chatId: string | null = null;
	export let onclose: () => void;
	export let onselect: (path: string) => void;

	let query = '';
	let results: MachineFileSearchResult[] = [];
	let loading = false;
	let failed = false;
	let selectedIndex = 0;
	let timer: ReturnType<typeof setTimeout>;
	let requestVersion = 0;

	const queueSearch = (query: string, target: MachineTarget, chatId: string | null) => {
		clearTimeout(timer);
		const version = ++requestVersion;
		results = [];
		selectedIndex = 0;
		failed = false;
		loading = !!query.trim();
		if (!loading) return;
		timer = setTimeout(async () => {
			const path = query.trim().replace(/\\/g, '/');
			const slash = path.lastIndexOf('/');
			const response = await searchFiles(
				target,
				path.slice(slash + 1),
				slash < 0 ? '.' : path.slice(0, slash) || '/',
				50,
				'file',
				localStorage.getItem('fileNav:showHidden') === 'true'
			).catch(() => null);
			if (version !== requestVersion) return;
			results = (response?.results ?? []).filter((result) => result.type === 'file');
			failed = !response;
			loading = false;
		}, 200);
	};

	$: queueSearch(query, target, chatId);
	onDestroy(() => {
		clearTimeout(timer);
		requestVersion++;
	});

	const selectResult = (result: MachineFileSearchResult) => {
		onclose();
		onselect(result.path);
	};

	const handleKeydown = (event: KeyboardEvent) => {
		if (event.isComposing) return;
		if ($settings?.keyboardShortcuts !== false && matchKeybinding(event) === Shortcut.QUICK_OPEN) {
			event.preventDefault();
			event.stopPropagation();
			onclose();
		} else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
			event.preventDefault();
			event.stopPropagation();
			selectedIndex = Math.max(
				0,
				Math.min(results.length - 1, selectedIndex + (event.key === 'ArrowDown' ? 1 : -1))
			);
			document
				.getElementById(`quick-open-result-${selectedIndex}`)
				?.scrollIntoView({ block: 'nearest' });
		} else if (event.key === 'Enter' && results[selectedIndex]) {
			event.preventDefault();
			event.stopPropagation();
			selectResult(results[selectedIndex]);
		}
	};
</script>

<Modal
	autofocus
	size="sm"
	ariaLabel={$i18n.t('settings.personal.shortcuts.quickOpen.label')}
	onRequestClose={onclose}
	className="bg-base-0 dark:bg-base-850 rounded-xl overflow-hidden !border-base-100 dark:!border-base-800 text-base-700 dark:text-base-100 font-normal"
>
	<div class="flex h-10 items-center gap-2 px-3">
		<span class="shrink-0 text-base-500 dark:text-base-400"
			><Icon name="search" class="size-3.5" /></span
		>
		<input
			bind:value={query}
			role="combobox"
			aria-label={$i18n.t('Search Files')}
			aria-autocomplete="list"
			aria-expanded={results.length > 0}
			aria-controls="quick-open-results"
			aria-activedescendant={results.length ? `quick-open-result-${selectedIndex}` : undefined}
			autocomplete="off"
			spellcheck="false"
			placeholder={$i18n.t('Search Files')}
			class="h-8 min-w-0 flex-1 bg-transparent text-[0.8125rem] font-normal outline-none placeholder:text-base-400 dark:placeholder:text-base-500"
			on:keydown={handleKeydown}
		/>
		<button type="button" aria-label={$i18n.t('Close')} on:click={onclose}>
			<KeyPill text="Esc" />
		</button>
	</div>
	<div
		id="quick-open-results"
		role="listbox"
		aria-label={$i18n.t('Search Files')}
		aria-busy={loading}
		class="max-h-[min(20rem,60dvh)] overflow-y-auto px-1 pb-1"
	>
		{#each results as result, index (result.path)}
			<button
				type="button"
				role="option"
				tabindex="-1"
				id="quick-open-result-{index}"
				aria-selected={index === selectedIndex}
				class="flex h-[1.6875rem] w-full items-center gap-2 rounded-lg px-2 text-start text-[0.8125rem] font-normal transition-colors duration-75 {index ===
				selectedIndex
					? 'bg-base-100/60 dark:bg-base-800/60'
					: 'hover:bg-base-50/40 dark:hover:bg-base-800/40'}"
				on:click={() => selectResult(result)}
			>
				<span class="shrink-0 text-base-500 dark:text-base-400"
					><Icon name={fileIconName(result.name)} class="size-3.5" /></span
				>
				<span class="min-w-0 flex-1 truncate">{result.name}</span>
				<span
					class="max-w-[55%] truncate text-[0.6875rem] text-base-400 dark:text-base-500"
					title={result.path}>{result.path}</span
				>
			</button>
		{/each}
	</div>
	{#if !results.length}
		<div role="status" class="px-3 pb-3 pt-1 text-[0.6875rem] text-base-400 dark:text-base-500">
			{#if loading}{$i18n.t('Searching...')}
			{:else if failed}{$i18n.t('Failed to search files')}
			{:else if query.trim()}{$i18n.t('No files found')}
			{:else}{$i18n.t('Type a file name or path to search.')}{/if}
		</div>
	{/if}
</Modal>
