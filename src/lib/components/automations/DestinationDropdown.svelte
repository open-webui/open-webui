<script lang="ts">
	import { getContext, tick } from 'svelte';
	import { fly } from 'svelte/transition';

	import { decodeString } from '$lib/utils';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import ChatBubble from '$lib/components/icons/ChatBubble.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import ChevronLeft from '$lib/components/icons/ChevronLeft.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import Folder from '$lib/components/icons/Folder.svelte';
	import Hashtag from '$lib/components/icons/Hashtag.svelte';
	import Search from '$lib/components/icons/Search.svelte';
	import Switch from '$lib/components/common/Switch.svelte';

	const i18n = getContext('i18n');

	export let target_type: 'chat' | 'channel' = 'chat';
	export let channel_id = '';
	export let folder_id = '';
	/** Off: every run continues one chat (or channel thread) instead of starting a new one. */
	export let start_new = true;
	/** Channel only. Off: the reply posts in the channel instead of a thread. */
	export let reply_in_thread = true;
	export let folders: any[] = [];
	export let channels: any[] = [];
	export let side: 'top' | 'bottom' = 'top';
	export let align: 'start' | 'end' = 'start';
	/** Render the trigger as a bare value, for label | value rows. */
	export let plain = false;
	export let onChange: () => void = () => {};

	let show = false;
	let tab: '' | 'folders' | 'channels' = '';
	let folderSearch = '';
	let channelSearch = '';

	const folderName = (folder: any) => decodeString(folder?.name ?? $i18n.t('Folder'));
	const channelName = (channel: any) => channel?.name || $i18n.t('Channel');

	$: folderById = new Map((folders ?? []).map((folder) => [folder.id, folder]));
	$: folderOptions = (folders ?? [])
		.filter((folder) => folder.write_access)
		.sort((a, b) => folderName(a).localeCompare(folderName(b)));
	$: channelOptions = (channels ?? [])
		.filter((channel) => channel?.id && channel.type !== 'dm')
		.sort((a, b) => channelName(a).localeCompare(channelName(b)));
	// An ongoing thread always replies in it.
	$: replyInThread = !start_new || reply_in_thread;
	$: selectedFolder = folderById.get(folder_id);
	$: selectedChannel = channelOptions.find((channel) => channel.id === channel_id);

	const folderPath = (folder: any) => {
		const names: string[] = [];
		const seen = new Set<string>();
		let current = folder;

		while (current?.parent_id && !seen.has(current.parent_id)) {
			seen.add(current.parent_id);
			const parent = folderById.get(current.parent_id);
			if (!parent) break;
			names.unshift(folderName(parent));
			current = parent;
		}

		return names.join(' / ');
	};

	$: destinationLabel =
		target_type === 'channel'
			? selectedChannel
				? `#${channelName(selectedChannel)}`
				: $i18n.t('Choose channel')
			: selectedFolder
				? folderName(selectedFolder)
				: folder_id
					? $i18n.t('Folder')
					: start_new
						? $i18n.t('New chat')
						: $i18n.t('Ongoing chat');
	$: normalizedFolderSearch = folderSearch.trim().toLowerCase();
	$: filteredFolderOptions = normalizedFolderSearch
		? folderOptions.filter((folder) =>
				`${folderName(folder)} ${folderPath(folder)}`.toLowerCase().includes(normalizedFolderSearch)
			)
		: folderOptions;
	$: normalizedChannelSearch = channelSearch.trim().toLowerCase();
	$: filteredChannelOptions = normalizedChannelSearch
		? channelOptions.filter((channel) =>
				channelName(channel).toLowerCase().includes(normalizedChannelSearch)
			)
		: channelOptions;

	let menuElement: HTMLElement;
	let folderButton: HTMLButtonElement;
	let channelButton: HTMLButtonElement;
	let previousTab = tab;

	const focusTabItem = async (fromTab: string) => {
		await tick();
		if (tab !== '') menuElement.querySelector('button')?.focus();
		else if (fromTab === 'folders') folderButton.focus();
		else channelButton.focus();
	};

	$: if (tab !== previousTab) {
		if (show && menuElement.contains(document.activeElement)) focusTabItem(previousTab);
		previousTab = tab;
	}

	const selectChat = () => {
		target_type = 'chat';
		channel_id = '';
		folder_id = '';
		show = false;
		tab = '';
		onChange();
	};

	const selectFolder = (id: string) => {
		target_type = 'chat';
		channel_id = '';
		folder_id = id;
		show = false;
		tab = '';
		folderSearch = '';
		onChange();
	};

	const selectChannel = (id: string) => {
		target_type = 'channel';
		channel_id = id;
		folder_id = '';
		show = false;
		tab = '';
		channelSearch = '';
		onChange();
	};
</script>

<Dropdown
	role="dialog"
	ariaLabel={$i18n.t('Destination')}
	bind:show
	{side}
	{align}
	onOpenChange={(state) => {
		if (!state) {
			tab = '';
			folderSearch = '';
			channelSearch = '';
		}
	}}
>
	<button
		type="button"
		class={plain
			? 'flex w-full min-w-0 items-center text-start text-xs font-normal leading-6 text-base-700 dark:text-base-300'
			: 'relative h-8 max-w-[11rem] flex items-center gap-1.5 px-2.5 py-1.5 bg-transparent rounded-2xl text-xs font-normal text-base-600 transition hover:text-base-900 dark:text-base-400 dark:hover:text-base-100'}
	>
		{#if plain}{:else if target_type === 'channel'}
			<Hashtag className="size-3.5 shrink-0" />
		{:else if folder_id}
			<Folder className="size-3.5 shrink-0" />
		{:else}
			<ChatBubble className="size-3.5 shrink-0" />
		{/if}
		<span
			class:sr-only={!plain && target_type === 'chat' && !folder_id && start_new}
			class="min-w-0 truncate"
		>
			{destinationLabel}
		</span>
		{#if !plain}<ChevronDown className="size-2.5 shrink-0" strokeWidth="2.5" />{/if}
	</button>

	<!-- svelte-ignore a11y-no-static-element-interactions -->
	<div
		slot="content"
		bind:this={menuElement}
		on:keydown={(event) => {
			if (event.isComposing || event.keyCode === 229) return;
			if (event.key === 'Escape' && tab !== '') {
				event.stopPropagation();
				tab = '';
			}
		}}
	>
		<DropdownMenu className="w-72 max-h-72 overflow-hidden shadow-lg">
			{#if tab === ''}
				<div
					role="menu"
					class="max-h-72 overflow-y-auto overflow-x-hidden scrollbar-thin"
					in:fly={{ x: -20, duration: 150 }}
				>
					<button
						role="menuitemradio"
						aria-checked={target_type === 'chat' && !folder_id}
						type="button"
						class="flex h-[1.6875rem] w-full cursor-pointer items-center justify-between gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:bg-base-50/40 hover:text-base-900 dark:hover:bg-base-800/40 dark:hover:text-base-100 {target_type ===
							'chat' && !folder_id
							? 'text-base-900 dark:text-base-100'
							: 'text-base-700 dark:text-base-300'}"
						on:click={selectChat}
					>
						<div class="flex min-w-0 items-center gap-1.5">
							<ChatBubble className="size-3.5 shrink-0" />
							<span class="min-w-0 truncate">{$i18n.t('New chat')}</span>
						</div>
						{#if target_type === 'chat' && !folder_id}
							<Check className="size-3.5 shrink-0" strokeWidth="2" />
						{/if}
					</button>

					<button
						role="menuitemradio"
						aria-checked={target_type === 'chat' && !!folder_id}
						type="button"
						class="flex h-[1.6875rem] w-full cursor-pointer items-center justify-between gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:bg-base-50/40 hover:text-base-900 dark:hover:bg-base-800/40 dark:hover:text-base-100 {target_type ===
							'chat' && folder_id
							? 'text-base-900 dark:text-base-100'
							: 'text-base-700 dark:text-base-300'}"
						bind:this={folderButton}
						on:click={() => (tab = 'folders')}
					>
						<div class="flex min-w-0 items-center gap-1.5">
							<Folder className="size-3.5 shrink-0" />
							<span class="min-w-0 truncate">
								{selectedFolder ? folderName(selectedFolder) : $i18n.t('Folder')}
							</span>
						</div>
						<div class="flex shrink-0 items-center gap-1 text-base-500">
							{#if target_type === 'chat' && folder_id}
								<Check className="size-3.5" strokeWidth="2" />
							{/if}
							<ChevronRight />
						</div>
					</button>

					<button
						role="menuitemradio"
						aria-checked={target_type === 'channel'}
						type="button"
						class="flex h-[1.6875rem] w-full cursor-pointer items-center justify-between gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:bg-base-50/40 hover:text-base-900 dark:hover:bg-base-800/40 dark:hover:text-base-100 {target_type ===
						'channel'
							? 'text-base-900 dark:text-base-100'
							: 'text-base-700 dark:text-base-300'}"
						bind:this={channelButton}
						on:click={() => (tab = 'channels')}
					>
						<div class="flex min-w-0 items-center gap-1.5">
							<Hashtag className="size-3.5 shrink-0" />
							<span class="min-w-0 truncate">
								{selectedChannel ? channelName(selectedChannel) : $i18n.t('Channel')}
							</span>
						</div>
						<div class="flex shrink-0 items-center gap-1 text-base-500">
							{#if target_type === 'channel'}
								<Check className="size-3.5" strokeWidth="2" />
							{/if}
							<ChevronRight />
						</div>
					</button>

					<hr class="mx-1 my-0.5 border-base-50/30 dark:border-base-800/30" />

					{#if target_type === 'channel'}
						<button
							type="button"
							role="menuitemcheckbox"
							aria-checked={replyInThread}
							class="flex h-[1.6875rem] w-full items-center justify-between gap-2 px-2 text-[0.8125rem] text-base-700 dark:text-base-300"
							on:click={() => {
								reply_in_thread = !replyInThread;
								// A reply in the channel can't continue a thread.
								if (!reply_in_thread) start_new = true;
								onChange();
							}}
						>
							<span class="min-w-0 truncate">{$i18n.t('Reply in thread')}</span>
							<div class="shrink-0" inert><Switch state={replyInThread} /></div>
						</button>
					{/if}

					<button
						type="button"
						role="menuitemcheckbox"
						aria-checked={start_new}
						class="flex h-[1.6875rem] w-full items-center justify-between gap-2 px-2 text-[0.8125rem] text-base-700 dark:text-base-300 {target_type ===
							'channel' && !replyInThread
							? 'hidden'
							: ''}"
						on:click={() => {
							start_new = !start_new;
							onChange();
						}}
					>
						<span class="min-w-0 truncate">
							{target_type === 'channel'
								? $i18n.t('Start each run in new thread')
								: $i18n.t('Start each run in new chat')}
						</span>
						<div class="shrink-0" inert><Switch state={start_new} /></div>
					</button>
				</div>
			{:else if tab === 'folders'}
				<div class="flex max-h-72 flex-col overflow-hidden" in:fly={{ x: 20, duration: 150 }}>
					<div role="menu" class="shrink-0">
						<button
							type="button"
							class="flex h-[1.6875rem] w-full shrink-0 cursor-pointer items-center gap-2 rounded-xl px-2 text-[0.8125rem] hover:bg-base-50/40 dark:hover:bg-base-800/40"
							on:click={() => (tab = '')}
						>
							<ChevronLeft />
							<span>{$i18n.t('Folders')}</span>
						</button>
					</div>

					<div class="flex shrink-0 items-center gap-1.5 px-2 py-1">
						<Search className="size-3.5 shrink-0" strokeWidth="2.5" />
						<div class="sr-only" aria-live="polite" aria-atomic="true">
							{#if folderSearch}
								{filteredFolderOptions.length === 0
									? $i18n.t('No results found')
									: filteredFolderOptions.length === 1
										? $i18n.t('1 item')
										: $i18n.t('{{count}} items', { count: filteredFolderOptions.length })}
							{/if}
						</div>
						<input
							bind:value={folderSearch}
							class="w-full bg-transparent text-[0.8125rem] outline-hidden"
							placeholder={$i18n.t('Search folders')}
							autocomplete="off"
							on:click|stopPropagation
						/>
					</div>

					<div
						role={filteredFolderOptions.length ? 'menu' : undefined}
						class="overflow-y-auto scrollbar-thin"
					>
						{#each filteredFolderOptions as folder (folder.id)}
							{@const path = folderPath(folder)}
							<button
								role="menuitemradio"
								aria-checked={target_type === 'chat' && folder_id === folder.id}
								type="button"
								class="flex h-[1.6875rem] w-full cursor-pointer items-center justify-between gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:bg-base-50/40 hover:text-base-900 dark:hover:bg-base-800/40 dark:hover:text-base-100 {target_type ===
									'chat' && folder_id === folder.id
									? 'text-base-900 dark:text-base-100'
									: 'text-base-700 dark:text-base-300'}"
								title={path ? `${path} / ${folderName(folder)}` : folderName(folder)}
								on:click={() => selectFolder(folder.id)}
							>
								<div class="flex min-w-0 items-center gap-1.5">
									<Folder className="size-3.5 shrink-0" />
									<span class="min-w-0 truncate">{folderName(folder)}</span>
									{#if path}
										<span
											class="min-w-0 truncate text-[0.6875rem] text-base-400 dark:text-base-500"
										>
											{path}
										</span>
									{/if}
								</div>
								{#if target_type === 'chat' && folder_id === folder.id}
									<Check className="size-3.5 shrink-0" strokeWidth="2" />
								{/if}
							</button>
						{:else}
							<div class="px-2 py-1 text-[0.6875rem] text-base-500 dark:text-base-400">
								{folderOptions.length > 0 ? $i18n.t('No results found') : $i18n.t('No folders')}
							</div>
						{/each}
					</div>
				</div>
			{:else if tab === 'channels'}
				<div class="flex max-h-72 flex-col overflow-hidden" in:fly={{ x: 20, duration: 150 }}>
					<div role="menu" class="shrink-0">
						<button
							type="button"
							class="flex h-[1.6875rem] w-full shrink-0 cursor-pointer items-center gap-2 rounded-xl px-2 text-[0.8125rem] hover:bg-base-50/40 dark:hover:bg-base-800/40"
							on:click={() => (tab = '')}
						>
							<ChevronLeft />
							<span>{$i18n.t('Channels')}</span>
						</button>
					</div>

					<div class="flex shrink-0 items-center gap-1.5 px-2 py-1">
						<Search className="size-3.5 shrink-0" strokeWidth="2.5" />
						<div class="sr-only" aria-live="polite" aria-atomic="true">
							{#if channelSearch}
								{filteredChannelOptions.length === 0
									? $i18n.t('No results found')
									: filteredChannelOptions.length === 1
										? $i18n.t('1 item')
										: $i18n.t('{{count}} items', { count: filteredChannelOptions.length })}
							{/if}
						</div>
						<input
							bind:value={channelSearch}
							class="w-full bg-transparent text-[0.8125rem] outline-hidden"
							placeholder={$i18n.t('Search channels')}
							autocomplete="off"
							on:click|stopPropagation
						/>
					</div>

					<div
						role={filteredChannelOptions.length ? 'menu' : undefined}
						class="overflow-y-auto scrollbar-thin"
					>
						{#each filteredChannelOptions as channel (channel.id)}
							<button
								role="menuitemradio"
								aria-checked={target_type === 'channel' && channel_id === channel.id}
								type="button"
								class="flex h-[1.6875rem] w-full cursor-pointer items-center justify-between gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:bg-base-50/40 hover:text-base-900 dark:hover:bg-base-800/40 dark:hover:text-base-100 {target_type ===
									'channel' && channel_id === channel.id
									? 'text-base-900 dark:text-base-100'
									: 'text-base-700 dark:text-base-300'}"
								on:click={() => selectChannel(channel.id)}
							>
								<div class="flex min-w-0 items-center gap-1.5">
									<Hashtag className="size-3.5 shrink-0" />
									<span class="min-w-0 truncate">{channelName(channel)}</span>
								</div>
								{#if target_type === 'channel' && channel_id === channel.id}
									<Check className="size-3.5 shrink-0" strokeWidth="2" />
								{/if}
							</button>
						{:else}
							<div class="px-2 py-1 text-[0.6875rem] text-base-500 dark:text-base-400">
								{channelOptions.length > 0 ? $i18n.t('No results found') : $i18n.t('No channels')}
							</div>
						{/each}
					</div>
				</div>
			{/if}
		</DropdownMenu>
	</div>
</Dropdown>
