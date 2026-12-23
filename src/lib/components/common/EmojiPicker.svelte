<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import VirtualList from '@sveltejs/svelte-virtual-list';

	import { getContext } from 'svelte';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import Emoji from '$lib/components/common/Emoji.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Search from '$lib/components/icons/Search.svelte';

	import emojiShortCodes from '$lib/emoji-shortcodes.json';

	import { settings } from '$lib/stores';
	import { updateUserSettings } from '$lib/apis/users';

	const i18n = getContext('i18n');

	export let onClose = () => {};
	export let onSubmit = (name) => {};
	export let side = 'top';
	export let align = 'start';
	export let user = null;
	export let selected: string | null = null;

	const MAX_RECENT = 30;

	let show = false;
	let emojiGroups: Record<string, string[]> | null = null;
	let emojis = emojiShortCodes;
	let search = '';
	let flattenedEmojis = [];
	let emojiRows = [];

	$: if (show && !emojiGroups) {
		void import('$lib/emoji-groups.json')
			.then((module) => {
				emojiGroups = module.default;
			})
			.catch(() => {});
	}

	let saveDebounceTimer: ReturnType<typeof setTimeout> | null = null;

	$: recentEmojiNames = ($settings?.recentEmojis ?? [])
		.filter((name) => emojiShortCodes[name])
		.slice(0, MAX_RECENT);

	function saveRecentEmoji(emojiName: string) {
		// Remove if already present, then prepend
		const updated = [emojiName, ...recentEmojiNames.filter((n) => n !== emojiName)].slice(
			0,
			MAX_RECENT
		);

		// Update store immediately (reactive UI)
		settings.set({ ...$settings, recentEmojis: updated });

		// Debounce backend save (avoid API spam on rapid picks)
		if (saveDebounceTimer) clearTimeout(saveDebounceTimer);
		saveDebounceTimer = setTimeout(async () => {
			await updateUserSettings(getAccessToken(), { ui: { recentEmojis: updated } });
		}, 1000);
	}

	// Reactive statement to filter the emojis based on search query
	$: {
		if (search) {
			emojis = Object.keys(emojiShortCodes).reduce((acc, key) => {
				if (key.includes(search.toLowerCase())) {
					acc[key] = emojiShortCodes[key];
				} else {
					if (Array.isArray(emojiShortCodes[key])) {
						const filtered = emojiShortCodes[key].filter((emoji) =>
							emoji.includes(search.toLowerCase())
						);
						if (filtered.length) {
							acc[key] = filtered;
						}
					} else {
						if (emojiShortCodes[key].includes(search.toLowerCase())) {
							acc[key] = emojiShortCodes[key];
						}
					}
				}
				return acc;
			}, {});
		} else {
			emojis = emojiShortCodes;
		}
	}
	// Flatten emoji groups and group them into rows of 9 for virtual scrolling
	$: if (emojiGroups) {
		flattenedEmojis = [];

		// Add "Recently Used" group first (only when not searching)
		if (!search && recentEmojiNames.length > 0) {
			flattenedEmojis.push({ type: 'group', label: $i18n.t('Recently Used') });
			flattenedEmojis.push(
				...recentEmojiNames.map((emoji) => ({
					type: 'emoji',
					name: emoji,
					shortCodes:
						typeof emojiShortCodes[emoji] === 'string'
							? [emojiShortCodes[emoji]]
							: emojiShortCodes[emoji]
				}))
			);
		}

		Object.entries(emojiGroups).forEach(([group, names]) => {
			const groupEmojis = names.filter((emoji) => emojis[emoji]);
			if (groupEmojis.length > 0) {
				flattenedEmojis.push({ type: 'group', label: group });
				flattenedEmojis.push(
					...groupEmojis.map((emoji) => ({
						type: 'emoji',
						name: emoji,
						shortCodes:
							typeof emojiShortCodes[emoji] === 'string'
								? [emojiShortCodes[emoji]]
								: emojiShortCodes[emoji]
					}))
				);
			}
		});
		// Group emojis into rows of 9
		emojiRows = [];
		let currentRow = [];
		flattenedEmojis.forEach((item) => {
			if (item.type === 'emoji') {
				currentRow.push(item);
				if (currentRow.length === 9) {
					emojiRows.push(currentRow);
					currentRow = [];
				}
			} else if (item.type === 'group') {
				if (currentRow.length > 0) {
					emojiRows.push(currentRow); // Push the remaining row
					currentRow = [];
				}
				emojiRows.push([item]); // Add the group label as a separate row
			}
		});
		if (currentRow.length > 0) {
			emojiRows.push(currentRow); // Push the final row
		}
	}
	const ROW_HEIGHT = 48; // Approximate height for a row with multiple emojis
	// Handle emoji selection
	function selectEmoji(emoji) {
		const selectedCode = emoji.shortCodes[0];
		saveRecentEmoji(emoji.name);
		if (selected === selectedCode) {
			onSubmit(null);
		} else {
			onSubmit(selectedCode);
		}
		show = false;
	}
</script>

<Dropdown
	role="dialog"
	ariaLabel={$i18n.t('Emoji')}
	bind:show
	{align}
	{side}
	onOpenChange={(state) => {
		if (state === false) {
			search = '';
			onClose();
		}
	}}
>
	<slot />

	<div slot="content">
		<div
			class="max-w-full w-84 border border-base-100 dark:border-base-800 bg-base-0 dark:bg-base-850 rounded-2xl z-9999 shadow-lg dark:text-base-0"
		>
			<div class="flex items-center gap-2 mb-0.5 px-3 pt-2 pb-1.5">
				<Search className="size-3.5 shrink-0 text-base-500" />
				<div class="sr-only" aria-live="polite" aria-atomic="true">
					{#if search}
						{Object.keys(emojis).length === 0
							? $i18n.t('No results')
							: Object.keys(emojis).length === 1
								? $i18n.t('1 item')
								: $i18n.t('{{count}} items', { count: Object.keys(emojis).length })}
					{/if}
				</div>
				<input
					type="text"
					class="min-w-0 flex-1 text-[0.8125rem] bg-transparent outline-hidden"
					placeholder={$i18n.t('Search all emojis')}
					aria-label={$i18n.t('Search all emojis')}
					bind:value={search}
				/>
			</div>

			<!-- Virtualized Emoji List -->
			<div
				role={emojiRows.length ? 'menu' : undefined}
				aria-label={$i18n.t('Emoji')}
				class="w-full flex justify-start h-96 overflow-y-auto px-2.5 pb-2.5 text-[0.8125rem]"
			>
				{#if emojiGroups && emojiRows.length === 0}
					<div class="text-center text-xs text-base-500 dark:text-base-400">
						{$i18n.t('No results')}
					</div>
				{:else if emojiGroups}
					<div class="w-full h-full">
						<VirtualList rowHeight={ROW_HEIGHT} items={emojiRows} height="100%" let:item>
							<div class="w-full mb-2.5">
								{#if item.length === 1 && item[0].type === 'group'}
									<!-- Render group header -->
									<div
										class="px-0.25 text-[0.6875rem] font-normal -mb-1 text-base-500 dark:text-base-400"
									>
										{item[0].label}
									</div>
								{:else}
									<!-- Render emojis in a row -->
									<div class="flex items-center gap-1.5 w-full px-0.5">
										{#each item as emojiItem}
											<Tooltip
												content={emojiItem.shortCodes.map((code) => `:${code}:`).join(', ')}
												placement="top"
											>
												<button
													aria-current={selected === emojiItem.shortCodes[0] ? 'true' : undefined}
													class="p-1 rounded-lg cursor-pointer hover:bg-base-200 dark:hover:bg-base-700 transition {selected ===
													emojiItem.shortCodes[0]
														? 'bg-base-200 dark:bg-base-700'
														: ''}"
													on:click={() => selectEmoji(emojiItem)}
												>
													<Emoji shortCode={emojiItem.shortCodes[0]} className="size-5" />
												</button>
											</Tooltip>
										{/each}
									</div>
								{/if}
							</div>
						</VirtualList>
					</div>
				{/if}
			</div>
		</div>
	</div>
</Dropdown>
