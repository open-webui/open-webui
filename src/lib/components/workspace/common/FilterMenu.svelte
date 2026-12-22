<script context="module" lang="ts">
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import { tagDot } from '$lib/utils/tags';

	export type FilterItem = {
		value: string;
		label: string;
		image?: string;
		dot?: string;
		count?: number;
	};

	// A string value picks one item, '' being "All"; an array picks several.
	export type FilterSection = {
		label: string;
		value: string | string[];
		items: FilterItem[];
		onChange(value: string | string[]): void;
		search?: string;
		// A FileNavIcon name, or 'tag', as the Notes filter shows them.
		icon?: string;
	};

	export const clearSections = (sections: FilterSection[]) =>
		sections.forEach((section) => {
			if (section.value.length) section.onChange(Array.isArray(section.value) ? [] : '');
		});

	// The filters every workspace list shares, as Notes has them. Tags only where items have tags.
	export type WorkspaceFilters = {
		viewOption: string;
		permission: string;
		owners: string[];
		tags: string[];
	};
	type I18n = { t(key: string): string };

	// Pick people by name; what is shared with you is never your own.
	export const ownerSection = (
		i18n: I18n,
		owners: { id: string; name: string }[],
		value: string[],
		excludeId: string | undefined,
		onChange: (owners: string[]) => void
	): FilterSection => ({
		label: i18n.t('Owner'),
		icon: 'user',
		value,
		items: owners
			.filter((owner) => owner.id !== excludeId)
			.map((owner) => ({
				value: owner.id,
				label: owner.name,
				image: `${WEBUI_API_BASE_URL}/users/${owner.id}/profile/image`
			})),
		search: i18n.t('Find users…'),
		onChange
	});

	// The Library lists share this choice, as they share their layout.
	export const folderSection = (
		i18n: I18n,
		value: string,
		onChange: (folderOption: string) => void
	): FilterSection => ({
		label: i18n.t('Folder'),
		icon: 'folder',
		value,
		items: [{ value: 'none', label: i18n.t('No folder') }],
		onChange: (folderOption: string) => {
			localStorage.libraryFolderOption = folderOption;
			onChange(folderOption);
		}
	});

	export const workspaceSections = (
		i18n: I18n,
		userId: string | undefined,
		filters: WorkspaceFilters,
		owners: { id: string; name: string }[],
		tags: string[] | null,
		set: (change: Partial<WorkspaceFilters>) => void
	): FilterSection[] => [
		{
			label: i18n.t('Show'),
			icon: 'eye',
			value: filters.viewOption,
			items: [
				{ value: 'created', label: i18n.t('Created by you') },
				{ value: 'shared', label: i18n.t('Shared with you') }
			],
			onChange: (viewOption: string) => {
				localStorage.workspaceViewOption = viewOption;
				// What you made is yours and you can write it, so Access and Owner have nothing to pick.
				set(viewOption === 'created' ? { viewOption, permission: '', owners: [] } : { viewOption });
			}
		},
		...(filters.viewOption === 'created'
			? []
			: [
					{
						label: i18n.t('Access'),
						icon: 'lock',
						value: filters.permission,
						items: [
							{ value: 'write', label: i18n.t('Write') },
							{ value: 'read_only', label: i18n.t('Read Only') }
						],
						onChange: (permission: string) => set({ permission })
					},
					ownerSection(
						i18n,
						owners,
						filters.owners,
						filters.viewOption === 'shared' ? userId : undefined,
						(owners) => set({ owners })
					)
				]),
		...(tags?.length
			? [
					{
						label: i18n.t('Tags'),
						icon: 'tag',
						value: filters.tags,
						items: [
							{
								value: '',
								label: i18n.t('Untagged'),
								dot: 'border border-dashed border-base-400 dark:border-base-500'
							},
							...tags.map((tag) => ({
								value: tag,
								label: tag,
								dot: tagDot({ id: tag, name: tag })
							}))
						],
						search: tags.length > 8 ? i18n.t('Find tags…') : undefined,
						onChange: (tags: string[]) => set({ tags })
					}
				]
			: [])
	];
</script>

<script lang="ts">
	import { getContext, tick } from 'svelte';

	import { settings } from '$lib/stores';
	import { focusIfLost } from '$lib/utils/listFocus';
	import { getPageContext } from '$lib/utils/page';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import DropdownSub from '$lib/components/common/DropdownSub.svelte';
	import FileNavIcon from '$lib/components/chat/FileNav/Icon.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import TagIcon from '$lib/components/icons/Tag.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const { active: pageActive } = getPageContext();

	// $i18n.t('Select view')
	export let sections: FilterSection[] = [];

	let dropdown: Dropdown;
	let trigger: HTMLButtonElement;
	let queries: Record<string, string> = {};

	export const open = () => dropdown?.openWithFocus();
	export const focus = () => focusIfLost(trigger);

	$: active = sections.some((section) => section.value.length);

	const matches = (section: FilterSection, query = '') =>
		section.items.filter((item) => item.label.toLowerCase().includes(query.trim().toLowerCase()));

	const toggle = (section: FilterSection, value: string) => {
		const values = section.value as string[];
		section.onChange(
			values.includes(value) ? values.filter((item) => item !== value) : [...values, value]
		);
	};

	// Same single-key shortcut as Notes and the folder view: F opens the filter.
	const shortcut = (event: KeyboardEvent) => {
		if ($settings?.keyboardShortcuts === false) return;
		if (event.key !== 'f' || event.defaultPrevented) return;
		if (event.metaKey || event.ctrlKey || event.altKey) return;
		if (!$pageActive || !trigger?.offsetParent) return;
		const target = event.target as HTMLElement | null;
		if (
			target?.closest('input, textarea, select, [contenteditable=""], [contenteditable="true"]') ||
			document.querySelector('[aria-modal="true"]')
		)
			return;
		event.preventDefault();
		open();
	};

	const subRow =
		'flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] outline-hidden';
</script>

<svelte:window on:keydown={shortcut} />

<!-- Same circle trigger and menu as the filter in Automations, Notes and the folder page. -->
<Dropdown bind:this={dropdown} align="end">
	<button
		bind:this={trigger}
		type="button"
		class="relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0 {active
			? 'text-base-800 dark:text-base-100'
			: 'text-base-500 dark:text-base-400'}"
		aria-label={$i18n.t('Filter')}
		title={`${$i18n.t('Filter')}  F`}
	>
		<svg
			class="size-3.75"
			viewBox="0 0 16 16"
			fill="none"
			stroke="currentColor"
			stroke-width="1.5"
			stroke-linecap="round"
			aria-hidden="true"><path d="M2.5 4h11M4.5 8h7M6.5 12h3" /></svg
		>
		{#if active}
			<span class="absolute -end-0.5 -top-0.5 size-1.5 rounded-full bg-base-800 dark:bg-base-100"
			></span>
		{/if}
	</button>

	<DropdownMenu slot="content" className="w-48">
		{#each sections as section (section.label)}
			{@const multiple = Array.isArray(section.value)}
			{@const items = multiple
				? matches(section, queries[section.label])
				: section.items.some((item) => item.value === '')
					? section.items
					: [{ value: '', label: $i18n.t('All') }, ...section.items]}
			<DropdownSub
				role={section.search ? 'dialog' : 'menu'}
				ariaLabel={section.label}
				contentClass="select-none z-50 max-h-80 overflow-y-auto"
				maxWidth={multiple ? 224 : 320}
				sideOffset={6}
			>
				<button slot="trigger" type="button" class={subRow}>
					{#if section.icon}
						<span class="text-base-500 dark:text-base-400"
							>{#if section.icon === 'tag'}<TagIcon
									className="size-3.5"
									strokeWidth="1.5"
								/>{:else}<FileNavIcon name={section.icon} class="size-3.5" />{/if}</span
						>
					{/if}
					<span class="min-w-0 flex-1 truncate text-start">{section.label}</span>
					{#if multiple}
						{#if section.value.length}<span class="text-xs tabular-nums text-base-400"
								>{section.value.length}</span
							>{/if}
					{:else}
						<span class="max-w-24 truncate text-base-500 dark:text-base-400"
							>{items.find((item) => item.value === section.value)?.label ?? ''}</span
						>
					{/if}
					<ChevronRight className="size-3.5 shrink-0 text-base-400 rtl:rotate-180" />
				</button>

				{#if section.search}
					<div class="flex h-[1.6875rem] items-center gap-2 px-2">
						<FileNavIcon name="search" class="size-3 shrink-0 text-base-400 dark:text-base-500" />
						<input
							class="min-w-0 flex-1 bg-transparent text-[0.8125rem] outline-none placeholder:text-base-400 dark:placeholder:text-base-500"
							aria-label={section.search}
							placeholder={section.search}
							bind:value={queries[section.label]}
						/>
					</div>
				{/if}
				<div role={section.search && items.length ? 'menu' : 'group'} class="dropdown-items">
					{#each items as item (item.value)}
						{@const checked = multiple
							? (section.value as string[]).includes(item.value)
							: section.value === item.value}
						<button
							type="button"
							role={multiple ? 'menuitemcheckbox' : 'menuitemradio'}
							aria-checked={checked}
							on:click={() =>
								multiple ? toggle(section, item.value) : section.onChange(item.value)}
						>
							{#if item.image}
								<img src={item.image} alt="" class="size-3.5 shrink-0 rounded-full object-cover" />
							{:else if item.dot}
								<span class="flex size-3.5 shrink-0 items-center justify-center"
									><span class="size-2 rounded-full {item.dot}"></span></span
								>
							{/if}
							<span class="min-w-0 flex-1 truncate text-start" title={item.label}>{item.label}</span
							>
							{#if item.count !== undefined}<span class="text-xs tabular-nums text-base-400"
									>{item.count}</span
								>{/if}
							{#if checked}<Check className="size-3! shrink-0" />{/if}
						</button>
					{:else}
						<div class="px-2 py-1.5 text-xs text-base-400 dark:text-base-500">
							{$i18n.t('No results')}
						</div>
					{/each}
				</div>
			</DropdownSub>
		{/each}

		{#if active}
			<hr class="border-base-50/30 dark:border-base-800/30" />
			<button
				type="button"
				on:click={() => {
					dropdown?.close();
					clearSections(sections);
					tick().then(focus);
				}}
			>
				<XMark className="size-3.5" />{$i18n.t('Clear filters')}
			</button>
		{/if}
	</DropdownMenu>
</Dropdown>
