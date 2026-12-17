<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext } from 'svelte';

	import Modal from '$lib/components/common/Modal.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import FileNavIcon from '$lib/components/chat/FileNav/Icon.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import FilterMenu, {
		type FilterSection
	} from '$lib/components/workspace/common/FilterMenu.svelte';
	import { getNoteGraph, type NoteGraph as NoteGraphData } from '$lib/apis/notes';
	import NoteGraph from './NoteGraph.svelte';
	import type { NoteTarget } from './links';

	const i18n: any = getContext('i18n');

	export let show = false;
	export let onOpen: (target: NoteTarget, event?: MouseEvent) => void;

	let graph: NoteGraphData | null = null;
	let search = '';
	// Obsidian's graph filters: what to draw besides pages and their links.
	let shown: string[] = ['orphans'];

	$: if (show)
		getNoteGraph(getAccessToken())
			.then((result) => (graph = result))
			.catch(() => (graph = null));

	$: sections = [
		{
			label: $i18n.t('Show'),
			icon: 'eye',
			value: shown,
			items: [
				{ value: 'tags', label: $i18n.t('Tags') },
				{ value: 'orphans', label: $i18n.t('Orphans') },
				{ value: 'unresolved', label: $i18n.t('Unresolved links') }
			],
			onChange: (value: string[]) => (shown = value)
		}
	] as FilterSection[];
</script>

<Modal bind:show size="xl" ariaLabel={$i18n.t('Graph view')}>
	<div class="flex h-[min(52rem,85dvh)] flex-col">
		<div class="flex justify-between px-4 pt-3 pb-2 dark:text-base-100">
			<div class="self-center text-sm font-medium">{$i18n.t('Graph view')}</div>
			<button
				aria-label={$i18n.t('Close')}
				class="self-center rounded-lg px-0 py-1 text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200"
				on:click={() => (show = false)}
			>
				<XMark className="size-4" />
			</button>
		</div>

		<!-- The Notes list toolbar: search on the left, the filter circle on the right. -->
		<div class="flex h-8 items-center gap-1 px-3">
			<label
				class="flex h-full min-w-0 flex-1 items-center gap-2 px-1 text-base-400 dark:text-base-500"
			>
				<FileNavIcon name="search" class="size-3.5 shrink-0" />
				<input
					class="min-w-0 flex-1 bg-transparent text-[0.8125rem] text-base-800 outline-hidden placeholder:text-base-400 dark:text-base-100 dark:placeholder:text-base-500"
					bind:value={search}
					placeholder={$i18n.t('Search pages')}
					aria-label={$i18n.t('Search pages')}
				/>
				{#if search}
					<button
						type="button"
						class="flex size-4 shrink-0 items-center justify-center rounded-full hover:text-base-700 dark:hover:text-base-200"
						aria-label={$i18n.t('Clear search')}
						on:click={() => (search = '')}
					>
						<XMark className="size-3" strokeWidth="2" />
					</button>
				{/if}
			</label>
			<FilterMenu {sections} />
		</div>

		<div class="min-h-0 flex-1">
			{#if graph}
				<NoteGraph
					{graph}
					{search}
					showTags={shown.includes('tags')}
					showOrphans={shown.includes('orphans')}
					showUnresolved={shown.includes('unresolved')}
					onOpen={(target, event) => {
						show = false;
						onOpen(target, event);
					}}
				/>
			{:else}
				<div class="flex h-full items-center justify-center"><Spinner className="size-4" /></div>
			{/if}
		</div>
	</div>
</Modal>
