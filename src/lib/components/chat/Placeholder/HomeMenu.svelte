<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy } from 'svelte';
	import { toast } from 'svelte-sonner';
	import Sortable from 'sortablejs';

	import { canUseArtifacts, homeSections, settings, type HomeSection } from '$lib/stores';
	import { searchArtifacts, type Artifact } from '$lib/apis/artifacts';
	import { updateUserSettings } from '$lib/apis/users';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import DropdownSub from '$lib/components/common/DropdownSub.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import SearchInput from '$lib/components/chat/MessageInput/InputMenu/SearchInput.svelte';

	/** Puts a request for a new widget in the message box. */
	export let onAsk: (prompt: string) => void;

	const i18n: typeof i18nType = getContext('i18n');

	const row =
		'flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] hover:bg-base-50/60 dark:hover:bg-base-800/60';

	let show = false;

	$: labels = {
		greeting: $i18n.t('Greeting'),
		composer: $i18n.t('Message box'),
		widgets: $i18n.t('Widgets'),
		continue: $i18n.t('Continue'),
		activity: $i18n.t('Activity')
	};

	const save = async (ui: Pick<typeof $settings, 'homeSections' | 'homeWidgets'>) => {
		settings.set({ ...$settings, ...ui });
		await updateUserSettings(localStorage.token, { ui }).catch((error) => toast.error(`${error}`));
	};

	const move = (from: number, to: number) => {
		if (to < 0 || to >= $homeSections.length) return;
		const next = [...$homeSections];
		next.splice(to, 0, ...next.splice(from, 1));
		save({ homeSections: next });
	};

	// Home always has the message box.
	const toggle = ({ id }: HomeSection) => {
		if (id === 'composer') return;
		save({
			homeSections: $homeSections.map((section) =>
				section.id === id ? { id, hidden: !section.hidden } : section
			)
		});
	};

	const sortable = (list: HTMLElement) => {
		const instance = new Sortable(list, {
			animation: 150,
			onUpdate: ({ item, from, oldIndex, newIndex }: any) => {
				// Svelte puts the rows in their new order, so give it back the one it knows.
				item.remove();
				from.insertBefore(item, from.children[oldIndex] ?? null);
				move(oldIndex, newIndex);
			}
		});
		return { destroy: () => instance.destroy() };
	};

	// Adding a widget

	let query = '';
	let found: Artifact[] | null = null;
	let searchTimer: ReturnType<typeof setTimeout>;

	const search = async (text: string) => {
		const result = await searchArtifacts(localStorage.token, { query: text.trim() }).catch(
			(error) => {
				toast.error(`${error}`);
				return null;
			}
		);
		if (text === query) found = result?.items ?? [];
	};
	const searchSoon = (text: string) => {
		clearTimeout(searchTimer);
		searchTimer = setTimeout(() => search(text), found ? 200 : 0);
	};
	$: if (show && $canUseArtifacts) searchSoon(query);
	$: if (!show) {
		query = '';
		found = null;
	}
	$: widgets = $settings?.homeWidgets ?? [];
	$: addable = found?.filter(({ id }) => !widgets.some((widget) => widget.id === id)) ?? [];

	const add = (id: string) => {
		show = false;
		save({
			homeWidgets: [...widgets, { id }],
			homeSections: $homeSections.map((section) =>
				section.id === 'widgets' ? { id: section.id } : section
			)
		});
	};

	onDestroy(() => clearTimeout(searchTimer));
</script>

<Dropdown bind:show side="top" align="end">
	<button
		type="button"
		class="flex size-7 items-center justify-center rounded-full transition hover:text-base-700 dark:hover:text-base-300 {show
			? 'text-base-700 dark:text-base-300'
			: 'text-base-300 dark:text-base-600'}"
		aria-label={$i18n.t('Edit Home')}
		title={$i18n.t('Edit Home')}
	>
		<Icon name="pencil" size={14} />
	</button>

	<DropdownMenu slot="content" className="w-48">
		<div use:sortable>
			{#each $homeSections as section, index (section.id)}
				<button
					type="button"
					role="menuitemcheckbox"
					aria-checked={!section.hidden}
					aria-disabled={section.id === 'composer'}
					aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown"
					class="{row} {section.hidden ? 'text-base-400 dark:text-base-500' : ''} {section.id ===
						'widgets' && !$canUseArtifacts
						? 'hidden!'
						: ''}"
					on:click={() => toggle(section)}
					on:keydown={(event) => {
						if (!event.altKey || !['ArrowUp', 'ArrowDown'].includes(event.key)) return;
						event.preventDefault();
						event.stopPropagation();
						move(index, index + (event.key === 'ArrowUp' ? -1 : 1));
					}}
				>
					<Icon name="menu" size={12} class="cursor-grab text-base-300 dark:text-base-600" />
					<span class="flex-1 truncate">{labels[section.id]}</span>
					{#if section.id !== 'composer' && !section.hidden}
						<Icon name="check" size={12} />
					{/if}
				</button>
			{/each}
		</div>

		{#if $canUseArtifacts}
			<hr class="border-base-50/30 dark:border-base-800/30" />
			<DropdownSub
				contentClass="select-none z-50 w-60 max-w-[calc(100vw-2rem)]"
				maxWidth={240}
				sideOffset={6}
			>
				<button slot="trigger" type="button" class="{row} cursor-pointer outline-hidden">
					<span class="flex-1">{$i18n.t('Add widget')}</span>
					<Icon name="chevron-right" size={14} class="text-base-400 rtl:rotate-180" />
				</button>

				<SearchInput bind:value={query} placeholder={$i18n.t('Search artifacts')} />
				{#if addable.length}
					<div class="max-h-56 overflow-y-auto scrollbar-thin">
						{#each addable as artifact (artifact.id)}
							<button type="button" role="menuitem" class={row} on:click={() => add(artifact.id)}>
								<span class="truncate" dir="auto">{artifact.title}</span>
							</button>
						{/each}
					</div>
				{/if}
				<hr class="border-base-50/30 dark:border-base-800/30" />
				<button
					type="button"
					class={row}
					on:click={() => {
						show = false;
						onAsk(`${$i18n.t('Make a widget for my Home that shows')} `);
					}}>{$i18n.t('Ask a model for a new one')}</button
				>
			</DropdownSub>
		{/if}
	</DropdownMenu>
</Dropdown>
