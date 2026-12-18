<script lang="ts" context="module">
	export type NoteCommand = { id: string; title: string; run: () => void | Promise<void> };
</script>

<script lang="ts">
	import { getContext, tick } from 'svelte';

	import Modal from '$lib/components/common/Modal.svelte';
	import type { NoteGraph } from '$lib/apis/notes';
	import type { NoteTarget } from './links';

	const i18n: any = getContext('i18n');

	export let show = false;
	/** Obsidian's two prompts: the quick switcher (Cmd/Ctrl-O) and the command palette (Cmd/Ctrl-P). */
	export let mode: 'switch' | 'commands' = 'switch';
	export let commands: NoteCommand[] = [];
	export let loadGraph: () => Promise<NoteGraph | null>;
	export let onOpen: (target: NoteTarget, event?: KeyboardEvent | MouseEvent) => void;
	export let onCreate: ((title: string) => void) | null = null;

	type Item = { title: string; detail?: string; run: (event?: KeyboardEvent | MouseEvent) => void };

	let query = '';
	let selectedIndex = 0;
	let input: HTMLInputElement;
	let pages: (Item & { search: string })[] = [];

	$: if (show) open();
	async function open() {
		query = '';
		selectedIndex = 0;
		await tick();
		input?.focus();
		if (mode === 'switch') {
			const graph = await loadGraph();
			pages = (graph?.notes ?? []).flatMap((note) =>
				note.pages.map((page, index) => {
					const title = index === 0 ? note.title || $i18n.t('Untitled') : page.title;
					const target = { noteId: note.id, pageId: index === 0 ? null : page.id };
					return {
						title,
						detail: index === 0 ? '' : note.title,
						search: [title, note.title, ...(index === 0 ? note.aliases : [])]
							.join('\n')
							.toLowerCase(),
						run: (event?: KeyboardEvent | MouseEvent) => {
							show = false;
							onOpen(target, event);
						}
					};
				})
			);
		}
	}

	$: search = query.trim().toLowerCase();
	$: items = (
		mode === 'switch'
			? [
					// Titles that start with the query first, then any that contain it.
					...pages.filter((page) => page.title.toLowerCase().startsWith(search)),
					...pages.filter(
						(page) => !page.title.toLowerCase().startsWith(search) && page.search.includes(search)
					),
					...(onCreate && search && !pages.some((page) => page.title.toLowerCase() === search)
						? [
								{
									title: $i18n.t('Create note "{{title}}"', { title: query.trim() }),
									run: () => {
										show = false;
										onCreate?.(query.trim());
									}
								}
							]
						: [])
				]
			: commands
					.filter((command) => command.title.toLowerCase().includes(search))
					.map((command) => ({
						title: command.title,
						run: () => {
							show = false;
							command.run();
						}
					}))
	) as Item[];
	$: if (selectedIndex >= items.length) selectedIndex = Math.max(0, items.length - 1);

	function keydown(event: KeyboardEvent) {
		if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
			event.preventDefault();
			selectedIndex =
				(selectedIndex + (event.key === 'ArrowUp' ? -1 : 1) + items.length) % items.length;
			tick().then(() =>
				document
					.querySelector('.note-palette [aria-selected="true"]')
					?.scrollIntoView({ block: 'nearest' })
			);
		} else if (event.key === 'Enter') {
			event.preventDefault();
			items[selectedIndex]?.run(event);
		}
	}
</script>

<Modal
	bind:show
	size="sm"
	autofocus
	ariaLabel={mode === 'switch' ? $i18n.t('Open page') : $i18n.t('Commands')}
>
	<div class="note-palette flex max-h-[60dvh] flex-col">
		<input
			bind:this={input}
			bind:value={query}
			on:keydown={keydown}
			class="w-full bg-transparent px-3 pt-1 pb-3 text-sm outline-hidden"
			placeholder={mode === 'switch' ? $i18n.t('Find a page...') : $i18n.t('Type a command...')}
			aria-label={mode === 'switch' ? $i18n.t('Find a page') : $i18n.t('Type a command')}
			role="combobox"
			aria-expanded="true"
			aria-controls="note-palette-list"
		/>
		<ul id="note-palette-list" role="listbox" class="min-h-0 overflow-y-auto">
			{#each items as item, index}
				<li role="option" aria-selected={index === selectedIndex}>
					<button
						class="flex w-full items-center gap-2 rounded-xl px-3 py-1.5 text-start text-[0.8125rem] {index ===
						selectedIndex
							? 'bg-base-1000/[0.05] dark:bg-base-0/[0.06]'
							: ''}"
						on:mousemove={() => (selectedIndex = index)}
						on:click={(event) => item.run(event)}
					>
						<span class="min-w-0 flex-1 truncate">{item.title}</span>
						{#if item.detail}
							<span class="max-w-40 shrink-0 truncate text-xs text-base-500">{item.detail}</span>
						{/if}
					</button>
				</li>
			{:else}
				<li class="px-3 py-1.5 text-xs text-base-500">{$i18n.t('No results found')}</li>
			{/each}
		</ul>
	</div>
</Modal>
