<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { onMount, onDestroy, getContext, createEventDispatcher, tick } from 'svelte';
	import { config, mobile, user } from '$lib/stores';
	import { searchNotes } from '$lib/apis/notes';
	import { searchKnowledgeBases, searchKnowledgeFiles } from '$lib/apis/knowledge';

	import { decodeString } from '$lib/utils';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import Search from '$lib/components/icons/Search.svelte';
	import Database from '$lib/components/icons/Database.svelte';
	import PageEdit from '$lib/components/icons/PageEdit.svelte';
	import DocumentPage from '$lib/components/icons/DocumentPage.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const dispatch = createEventDispatcher();

	export let onClose: Function = () => {};

	export let show = false;
	export let anchorElement: HTMLElement | null = null;
	export let align: 'start' | 'end' = 'start';
	export let selectedItems = [];
	let dropdown: Dropdown;
	export const close = () => dropdown.close();
	export let disabled = false;
	let inputElement: HTMLInputElement | null = null;

	$: if (disabled && show) show = false;
	let query = '';
	let resultsMessage = '';
	let searchDebounceTimer: ReturnType<typeof setTimeout>;

	let noteItems = [];
	let knowledgeItems = [];
	let fileItems = [];

	let items = [];

	$: canUseNotes =
		($config?.features?.enable_notes ?? false) &&
		($user?.role === 'admin' || ($user?.permissions?.features?.notes ?? true));

	$: items = [...(canUseNotes ? noteItems : []), ...knowledgeItems, ...fileItems].filter(
		(item) =>
			!selectedItems.some((selected) => selected.id === item.id && selected.type === item.type)
	);

	const handleSearchInput = () => {
		clearTimeout(searchDebounceTimer);
		searchDebounceTimer = setTimeout(() => {
			getItems();
		}, 300);
	};

	onDestroy(() => {
		clearTimeout(searchDebounceTimer);
	});

	const getItems = async () => {
		await Promise.all([getNoteItems(), getKnowledgeItems(), getKnowledgeFileItems()]);
		await tick();
		resultsMessage = !query
			? ''
			: items.length === 0
				? $i18n.t('No knowledge found')
				: items.length === 1
					? $i18n.t('1 item')
					: $i18n.t('{{count}} items', { count: items.length });
	};

	const getNoteItems = async () => {
		if (!canUseNotes) return;

		const res = await searchNotes(getAccessToken(), query).catch(() => {
			return null;
		});

		if (res) {
			noteItems = res.items.map((note) => {
				return {
					...note,
					type: 'note',
					name: note.title
				};
			});
		}
	};

	const getKnowledgeItems = async () => {
		const res = await searchKnowledgeBases(getAccessToken(), query).catch(() => {
			return null;
		});

		if (res) {
			knowledgeItems = res.items.map((note) => {
				return {
					...note,
					type: 'collection'
				};
			});
		}
	};

	const getKnowledgeFileItems = async () => {
		const res = await searchKnowledgeFiles(getAccessToken(), query).catch(() => {
			return null;
		});

		if (res) {
			fileItems = res.items.map((file) => {
				return {
					...file,
					type: 'file',
					name: file.meta?.name || file.filename,
					description: file.description || ''
				};
			});
		}
	};

	onMount(async () => {
		getItems();
	});
</script>

<Dropdown
	role="dialog"
	ariaLabel={$i18n.t('Knowledge')}
	bind:this={dropdown}
	{anchorElement}
	{align}
	bind:show
	onOpenChange={async (state) => {
		if (disabled) {
			show = false;
			return;
		}
		if (state) {
			await tick();
			if (!$mobile) inputElement?.focus();
		} else {
			onClose();
			query = '';
			handleSearchInput();
		}
	}}
>
	<slot />
	<div
		slot="content"
		class="flex w-96 max-w-[calc(100vw-2rem)] flex-col rounded-xl border border-base-200 bg-base-0 p-1 text-base-900 shadow-lg dark:border-base-800 dark:bg-base-850 dark:text-base-100"
	>
		<div class="flex items-center gap-2 px-2 py-1">
			<Search className="size-3.5 text-base-500" />
			<div class="sr-only" aria-live="polite" aria-atomic="true">{resultsMessage}</div>
			<input
				bind:this={inputElement}
				bind:value={query}
				on:input={handleSearchInput}
				class="min-w-0 w-full bg-transparent py-0.5 text-xs placeholder:text-base-500 dark:placeholder:text-base-400 outline-hidden"
				aria-label={$i18n.t('Search knowledge')}
				placeholder={$i18n.t('Search knowledge')}
			/>
		</div>
		<div
			role={items.length || (selectedItems.length && $$slots.selected) ? 'menu' : undefined}
			aria-label={$i18n.t('Knowledge')}
			class="max-h-72 overflow-y-auto"
		>
			{#if selectedItems.length && $$slots.selected}
				<div class="px-2 py-1 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('Selected')}
				</div>
				<slot name="selected" />
			{/if}
			{#if items.length === 0 && (query || !selectedItems.length || !$$slots.selected)}
				<div class="px-3 py-4 text-xs leading-5 text-base-500 dark:text-base-400">
					{$i18n.t('No knowledge found')}
					{#if !query}<p>
							{$i18n.t('Upload files or add sources in the Knowledge workspace.')}
						</p>{/if}
				</div>
			{:else}
				{#each items as item, i}
					{#if i === 0 || item.type !== items[i - 1].type}
						<div class="px-2 py-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{item.type === 'note'
								? $i18n.t('Notes')
								: item.type === 'collection'
									? $i18n.t('Knowledge')
									: $i18n.t('Files')}
						</div>
					{/if}
					<button
						type="button"
						{disabled}
						class="flex min-h-7 w-full items-center gap-2 rounded-xl px-2 py-1 text-start text-xs hover:bg-base-50 dark:hover:bg-base-800"
						on:click={() => {
							if (!disabled) dispatch('select', item);
							if (!$mobile) inputElement?.focus();
						}}
					>
						<span class="shrink-0 text-base-500">
							{#if item.type === 'note'}<PageEdit
									className="size-3.5"
								/>{:else if item.type === 'collection'}<Database
									className="size-3.5"
								/>{:else}<DocumentPage className="size-3.5" />{/if}
						</span>
						<span class="truncate">{decodeString(item.name)}</span>
					</button>
				{/each}
			{/if}
		</div>
		<div
			role="menu"
			aria-label={$i18n.t('Actions')}
			class="mt-1 flex items-center justify-between gap-3 px-2 py-1.5 text-xs text-base-500 dark:text-base-400"
		>
			<slot name="actions" />
		</div>
	</div>
</Dropdown>
