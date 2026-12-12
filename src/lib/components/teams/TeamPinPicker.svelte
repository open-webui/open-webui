<script lang="ts">
	import { getContext } from 'svelte';

	import type { TeamItems, TeamItemType, TeamPin } from '$lib/apis/teams';

	import Modal from '$lib/components/common/Modal.svelte';
	import Checkbox from '$lib/components/common/Checkbox.svelte';
	// Iconoir icons only.
	import XMark from '$lib/components/layout/Sidebar/icons/XMark.svelte';
	import Search from '$lib/components/layout/Sidebar/icons/Search.svelte';
	import TeamItemIcon from './TeamItemIcon.svelte';

	const i18n = getContext<any>('i18n');

	export let show = false;
	export let items: TeamItems;
	export let onSave: (pins: TeamPin[]) => void | Promise<void> = () => {};

	// Everything shared with the team can be pinned, grouped like the Workspace page.
	const kinds: [TeamItemType, string][] = [
		['folder', 'Folders'],
		['model', 'Models'],
		['knowledge', 'Knowledge'],
		['prompt', 'Prompts'],
		['skill', 'Skills'],
		['tool', 'Tools']
	];

	let pins: TeamPin[] = [];
	let query = '';
	let saving = false;

	$: if (show) {
		pins = items.pinned.map(({ type, id }) => ({ type, id }));
		query = '';
	}

	const isPinned = (type: TeamItemType, id: string, list: TeamPin[]) =>
		list.some((pin) => pin.type === type && pin.id === id);
	const toggle = (type: TeamItemType, id: string) => {
		pins = isPinned(type, id, pins)
			? pins.filter((pin) => !(pin.type === type && pin.id === id))
			: [...pins, { type, id }];
	};

	$: groups = kinds
		.map(([kind, label]) => ({
			kind,
			label,
			list: items[kind].filter((item) =>
				item.name.toLowerCase().includes(query.trim().toLowerCase())
			)
		}))
		.filter(({ list }) => list.length > 0);

	const submitHandler = async () => {
		saving = true;
		await onSave(pins);
		saving = false;
		show = false;
	};
</script>

<!-- The share dialog's Add Access layout, with the member picker's search and rows. -->
<Modal ariaLabel={$i18n.t('Pinned')} size="sm" bind:show>
	<div class="flex justify-between px-4 pt-3 mb-1 dark:text-base-100">
		<div class="self-center text-sm font-medium">{$i18n.t('Pinned')}</div>
		<button
			aria-label={$i18n.t('Close')}
			class="self-center rounded-lg px-0 py-1 text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200"
			on:click={() => (show = false)}
		>
			<XMark className="size-4" />
		</button>
	</div>

	<form
		class="flex w-full flex-col px-3 pb-3 dark:text-base-200"
		on:submit|preventDefault={submitHandler}
	>
		<div class="mb-1 flex items-center gap-1.5 px-1 py-1 text-base-400">
			<Search className="size-3.5 shrink-0" />
			<div class="sr-only" aria-live="polite" aria-atomic="true">
				{#if query}
					{groups.reduce((n, { list }) => n + list.length, 0) === 0
						? $i18n.t('No results found')
						: groups.reduce((n, { list }) => n + list.length, 0) === 1
							? $i18n.t('1 item')
							: $i18n.t('{{count}} items', {
									count: groups.reduce((n, { list }) => n + list.length, 0)
								})}
				{/if}
			</div>
			<input
				class="min-w-0 flex-1 border-0 bg-transparent p-0 text-xs text-base-900 shadow-none outline-none placeholder:text-base-400 focus:ring-0 dark:text-base-100"
				bind:value={query}
				placeholder={$i18n.t('Search')}
				aria-label={$i18n.t('Search')}
			/>
		</div>

		<div class="max-h-96 overflow-y-auto">
			{#each groups as { kind, label, list } (kind)}
				<div class="mx-1 mt-2 mb-1 text-xs text-base-500">{$i18n.t(label)}</div>
				{#each list as item (item.id)}
					<div class="flex w-full items-center justify-between text-xs">
						<button
							type="button"
							class="flex min-w-0 flex-1 items-center gap-2 px-3 py-1.5 text-start font-normal text-base-900 dark:text-base-0"
							on:click={() => toggle(kind, item.id)}
						>
							<TeamItemIcon type={kind} {item} />
							<span class="truncate">{item.name}</span>
						</button>
						<div class="px-3 py-1">
							<Checkbox
								ariaLabel={item.name}
								state={isPinned(kind, item.id, pins) ? 'checked' : 'unchecked'}
								on:change={() => toggle(kind, item.id)}
							/>
						</div>
					</div>
				{/each}
			{:else}
				<div class="px-10 py-5 text-center text-xs text-base-500">
					{$i18n.t('No results found')}
				</div>
			{/each}
		</div>

		<div class="flex justify-end pt-2">
			<button
				class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
				type="submit"
				disabled={saving}
			>
				{$i18n.t('Save')}
			</button>
		</div>
	</form>
</Modal>
