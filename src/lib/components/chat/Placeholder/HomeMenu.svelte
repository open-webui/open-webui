<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy } from 'svelte';
	import { toast } from 'svelte-sonner';
	import Sortable from 'sortablejs';

	import {
		canUseArtifacts,
		HOME_ACTIVITY,
		homeSections,
		homeWidgets,
		settings,
		withHomeWidget,
		type HomeSection,
		type HomeWidget
	} from '$lib/stores';
	import { searchArtifacts, type Artifact } from '$lib/apis/artifacts';
	import { updateUserSettings } from '$lib/apis/users';

	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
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
		widgets: $i18n.t('Widgets')
	};
	$: widgetsHidden = $homeSections.some(({ id, hidden }) => id === 'widgets' && hidden);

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

	// Something was added to the widgets, so they show again if they were hidden.
	const saveShown = (widgets: HomeWidget[]) =>
		save({
			homeWidgets: widgets,
			homeSections: $homeSections.map((section) =>
				section.id === 'widgets' ? { id: section.id } : section
			)
		});

	$: activityHidden =
		widgetsHidden || !!$homeWidgets.find(({ id }) => id === HOME_ACTIVITY)?.hidden;
	const toggleActivity = () => {
		const hidden = !activityHidden;
		const next = $homeWidgets.map((widget) =>
			widget.id === HOME_ACTIVITY ? { ...widget, hidden } : widget
		);
		if (hidden) save({ homeWidgets: next });
		else saveShown(next);
	};

	// Back to how Home starts out. Only widgets someone added are worth asking about: the rest is a click to redo.
	let showResetConfirm = false;
	$: changed = !!($settings?.homeSections?.length || $settings?.homeWidgets?.length);
	const reset = () => save({ homeSections: [], homeWidgets: [] });
	const requestReset = () => {
		show = false;
		if ($homeWidgets.some(({ id }) => id !== HOME_ACTIVITY)) showResetConfirm = true;
		else reset();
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
	$: addable = found?.filter(({ id }) => !$homeWidgets.some((widget) => widget.id === id)) ?? [];

	const add = (id: string) => {
		show = false;
		saveShown(withHomeWidget($homeWidgets, id));
	};

	onDestroy(() => clearTimeout(searchTimer));
</script>

<ConfirmDialog
	bind:show={showResetConfirm}
	title={$i18n.t('Reset Home?')}
	message={$i18n.t('The widgets you added will be removed from Home. Their artifacts are kept.')}
	confirmLabel={$i18n.t('Reset')}
	onConfirm={reset}
/>

<Dropdown bind:show side="top" align="end">
	<button
		type="button"
		class="flex size-7 items-center justify-center rounded-full transition hover:text-base-700 dark:hover:text-base-300 {show
			? 'text-base-700 dark:text-base-300'
			: 'text-base-300 dark:text-base-600'}"
		aria-label={$i18n.t('Edit Home')}
		title={$i18n.t('Edit Home')}
	>
		<Icon name="pencil" class="size-3.5" />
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
					class="{row} {section.hidden ? 'text-base-400 dark:text-base-500' : ''} "
					on:click={() => toggle(section)}
					on:keydown={(event) => {
						if (!event.altKey || !['ArrowUp', 'ArrowDown'].includes(event.key)) return;
						event.preventDefault();
						event.stopPropagation();
						move(index, index + (event.key === 'ArrowUp' ? -1 : 1));
					}}
				>
					<Icon name="menu" class="size-3 cursor-grab text-base-300 dark:text-base-600" />
					<span class="flex-1 truncate">{labels[section.id]}</span>
					{#if section.id !== 'composer' && !section.hidden}
						<Icon name="check" class="size-3" />
					{/if}
				</button>
			{/each}
		</div>

		<hr class="border-base-50/30 dark:border-base-800/30" />
		<button
			type="button"
			role="menuitemcheckbox"
			aria-checked={!activityHidden}
			class="{row} {activityHidden ? 'text-base-400 dark:text-base-500' : ''}"
			on:click={toggleActivity}
		>
			<span class="flex-1 truncate">{$i18n.t('Activity')}</span>
			{#if !activityHidden}
				<Icon name="check" class="size-3" />
			{/if}
		</button>

		{#if $canUseArtifacts}
			<hr class="border-base-50/30 dark:border-base-800/30" />
			<DropdownSub
				contentClass="select-none z-50 w-60 max-w-[calc(100vw-2rem)]"
				maxWidth={240}
				sideOffset={6}
			>
				<button slot="trigger" type="button" class="{row} cursor-pointer outline-hidden">
					<span class="flex-1">{$i18n.t('Add widget')}</span>
					<Icon name="chevron-right" class="size-3.5 text-base-400 rtl:rotate-180" />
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

		{#if changed}
			<hr class="border-base-50/30 dark:border-base-800/30" />
			<button type="button" role="menuitem" class={row} on:click={requestReset}>
				<span class="flex-1 truncate">{$i18n.t('Reset to Defaults')}</span>
			</button>
		{/if}
	</DropdownMenu>
</Dropdown>
