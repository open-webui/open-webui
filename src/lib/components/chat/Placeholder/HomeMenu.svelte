<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy } from 'svelte';
	import { toast } from 'svelte-sonner';

	import {
		canUseArtifacts,
		homeBuiltins,
		homeWidgetLabels,
		homeWidgets,
		isHomeOwn,
		settings,
		withHomeWidget,
		type HomeWidget
	} from '$lib/stores';
	import { searchArtifacts, type Artifact } from '$lib/apis/artifacts';
	import { getAutomationItems } from '$lib/apis/automations';
	import { searchNotes } from '$lib/apis/notes';
	import { updateUserSettings } from '$lib/apis/users';
	import { getTimeZones } from '$lib/utils/timezones';

	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import DropdownSub from '$lib/components/common/DropdownSub.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import SearchInput from '$lib/components/chat/MessageInput/InputMenu/SearchInput.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import HomeWidgetPicker from './HomeWidgetPicker.svelte';

	/** Whether widgets are being moved and resized. */
	export let editing = false;
	/** Puts a request for a new widget in the message box. */
	export let onAsk: (prompt: string) => void;

	const i18n: typeof i18nType = getContext('i18n');

	const row =
		'flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] hover:bg-base-50/60 dark:hover:bg-base-800/60';

	let show = false;

	const save = async (widgets: HomeWidget[]) => {
		settings.set({ ...$settings, homeWidgets: widgets });
		await updateUserSettings(getAccessToken(), { ui: { homeWidgets: widgets } }).catch((error) =>
			toast.error(`${error}`)
		);
	};

	// Back to how Home starts out. Only widgets someone added are worth asking about: the rest is a click to redo.
	let showResetConfirm = false;
	$: changed = !!$settings?.homeWidgets?.length;
	const reset = () => save([]);
	const requestReset = () => {
		show = false;
		if ($homeWidgets.some(({ id }) => !isHomeOwn(id))) showResetConfirm = true;
		else reset();
	};

	// Adding a widget

	const isOnHome = (id: string) => $homeWidgets.some((widget) => widget.id === id);

	const add = (id: string) => {
		show = false;
		// To put it where it should go.
		editing = true;
		save(
			isHomeOwn(id)
				? $homeWidgets.map((widget) => (widget.id === id ? { ...widget, hidden: false } : widget))
				: withHomeWidget($homeWidgets, id)
		);
	};

	// The widgets about one thing, with where to find it.
	$: pickers = {
		automation: {
			placeholder: $i18n.t('Search automations'),
			// One that only runs code, or posts in a channel, has no reply to show.
			search: async (query: string) =>
				(await getAutomationItems(getAccessToken(), query, null, 1, null, 'mine')).items.filter(
					({ data }) => data.action.type === 'prompt' && data.action.target?.type !== 'channel'
				)
		},
		note: {
			placeholder: $i18n.t('Search notes'),
			search: async (query: string) =>
				(await searchNotes(getAccessToken(), query)).items.map(
					({ id, title }: { id: string; title: string }) => ({ id, name: title })
				)
		},
		clock: {
			placeholder: $i18n.t('Search cities'),
			search: async (query: string) =>
				[
					{ id: 'local', name: $i18n.t('Current location') },
					...getTimeZones($i18n.language)
				].filter(({ name }) => matches(name, query))
		}
	} as Record<
		string,
		{ placeholder: string; search: (query: string) => Promise<{ id: string; name: string }[]> }
	>;

	const matches = (name: string, query: string) =>
		name.toLowerCase().includes(query.trim().toLowerCase());

	// One search for all widgets: Home's own and built-in ones by name, and artifacts.
	let query = '';
	let found: Artifact[] | null = null;
	let searchTimer: ReturnType<typeof setTimeout>;

	const search = async (text: string) => {
		const result = await searchArtifacts(getAccessToken(), { query: text.trim() }).catch(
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

	$: labels = homeWidgetLabels((key) => $i18n.t(key));
	// Home's own are always in the list, so one that was removed is there but hidden.
	$: addableBuiltins = [
		...$homeWidgets.filter(({ hidden }) => hidden).map(({ id }) => id),
		...$homeBuiltins.filter((builtin) => !$homeWidgets.some(({ id }) => id === builtin))
	].filter((id) => matches(labels[id], query));
	$: addable = found?.filter(({ id }) => !$homeWidgets.some((widget) => widget.id === id)) ?? [];

	onDestroy(() => clearTimeout(searchTimer));
</script>

<ConfirmDialog
	bind:show={showResetConfirm}
	title={$i18n.t('Reset Home?')}
	message={$i18n.t('The widgets you added will be removed from Home. What they show is kept.')}
	confirmLabel={$i18n.t('Reset')}
	onConfirm={reset}
/>

<!-- Heard before the bar's tooltip, which would keep it; a widget's open menu, or a question it asks, closes first. -->
<svelte:window
	on:keydown|capture={(event) => {
		if (
			editing &&
			event.key === 'Escape' &&
			!document.querySelector('[role="menu"], [aria-modal="true"]')
		)
			editing = false;
	}}
/>

{#if editing}
	<Tooltip content={$i18n.t('Done')}>
		<button
			type="button"
			class="flex size-7 items-center justify-center rounded-full text-base-300 transition hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
			aria-label={$i18n.t('Done')}
			on:click={() => (editing = false)}
		>
			<Icon name="check" class="size-3.5" />
		</button>
	</Tooltip>
{:else}
	<Dropdown bind:show side="top" align="end">
		<Tooltip content={$i18n.t('Edit Home')}>
			<button
				type="button"
				class="flex size-7 items-center justify-center rounded-full transition hover:text-base-700 dark:hover:text-base-300 {show
					? 'text-base-700 dark:text-base-300'
					: 'text-base-300 dark:text-base-600'}"
				aria-label={$i18n.t('Edit Home')}
			>
				<Icon name="pencil" class="size-3.5" />
			</button>
		</Tooltip>

		<DropdownMenu slot="content" className="w-48">
			<button
				type="button"
				role="menuitem"
				class={row}
				on:click={() => {
					show = false;
					editing = true;
				}}
			>
				<span class="flex-1 truncate">{$i18n.t('Edit layout')}</span>
			</button>
			<DropdownSub
				role="dialog"
				ariaLabel={$i18n.t('Add widget')}
				contentClass="select-none z-50 w-60 max-w-[calc(100vw-2rem)]"
				maxWidth={240}
				sideOffset={6}
			>
				<button slot="trigger" type="button" class="{row} cursor-pointer outline-hidden">
					<span class="flex-1">{$i18n.t('Add widget')}</span>
					<Icon name="chevron-right" class="size-3.5 text-base-400 rtl:rotate-180" />
				</button>

				<SearchInput bind:value={query} placeholder={$i18n.t('Search widgets')} />
				<div role="menu" class="dropdown-items">
					{#each addableBuiltins as id (id)}
						{@const picker = pickers[id]}
						{#if picker}
							<DropdownSub
								role="dialog"
								ariaLabel={labels[id]}
								contentClass="select-none z-50 w-60 max-w-[calc(100vw-2rem)]"
								maxWidth={240}
								sideOffset={6}
							>
								<button slot="trigger" type="button" class="{row} cursor-pointer outline-hidden">
									<span class="flex-1 truncate">{labels[id]}</span>
									<Icon name="chevron-right" class="size-3.5 text-base-400 rtl:rotate-180" />
								</button>

								<HomeWidgetPicker
									placeholder={picker.placeholder}
									search={async (query) =>
										(await picker.search(query)).filter((item) => !isOnHome(`${id}:${item.id}`))}
									onPick={(picked) => add(`${id}:${picked}`)}
								/>
							</DropdownSub>
						{:else}
							<button type="button" class={row} on:click={() => add(id)}>
								<span class="flex-1 truncate">{labels[id]}</span>
							</button>
						{/if}
					{/each}
					{#if addable.length}
						{#if addableBuiltins.length}
							<hr class="border-base-50/30 dark:border-base-800/30" />
						{/if}
						<div class="max-h-56 overflow-y-auto scrollbar-thin">
							{#each addable as artifact (artifact.id)}
								<button type="button" role="menuitem" class={row} on:click={() => add(artifact.id)}>
									<span class="truncate" dir="auto">{artifact.title}</span>
								</button>
							{/each}
						</div>
					{:else if !addableBuiltins.length && (found || !$canUseArtifacts)}
						<p class="px-2 py-1 text-[0.8125rem] text-base-400 dark:text-base-500">
							{$i18n.t('No results found')}
						</p>
					{/if}

					{#if $canUseArtifacts}
						<hr class="border-base-50/30 dark:border-base-800/30" />
						<button
							type="button"
							class={row}
							on:click={() => {
								show = false;
								onAsk(`${$i18n.t('Make a widget for my Home that shows')} `);
							}}>{$i18n.t('Ask a model for a new one')}</button
						>
					{/if}
				</div>
			</DropdownSub>

			{#if changed}
				<hr class="border-base-50/30 dark:border-base-800/30" />
				<button type="button" role="menuitem" class={row} on:click={requestReset}>
					<span class="flex-1 truncate">{$i18n.t('Reset to Defaults')}</span>
				</button>
			{/if}
		</DropdownMenu>
	</Dropdown>
{/if}
