<script lang="ts">
	import { getContext, afterUpdate, tick } from 'svelte';
	import { normalizeMachinePath } from '$lib/apis/machines';
	import type { GitFile } from '$lib/apis/machines/git';
	export let gitFile: GitFile | null = null;
	export let gitDiffOpen = false;
	export let onToggleGitDiff: () => void = () => {};
	import Spinner from '../../common/Spinner.svelte';
	import Tooltip from '../../common/Tooltip.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Icon from './Icon.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import { formatFileSize } from '$lib/utils';
	import { getDragData } from '$lib/utils/drop';

	export let dragType = 'application/x-machine-file-move';
	export let dragContext = '';
	const i18n: any = getContext('i18n');

	export let breadcrumbs: { label: string; path: string }[] = [];
	export let selectedFile: string | null = null;
	export let fileSize: number | undefined = undefined;
	export let loading = false;
	export let writable = true;
	export let viewMode: 'grid' | 'list' | null = null;
	export let onViewModeChange: (mode: 'grid' | 'list') => void = () => {};

	export let onNavigate: (path: string) => void = () => {};
	export let onGoToPath: ((path: string) => void) | null = null;
	export let listFolders: ((path: string) => Promise<string[]>) | null = null;
	export let onRefresh: () => void = () => {};
	export let showSearch = false;
	export let onToggleSearch: (() => void) | null = null;
	export let onNewFolder: () => void = () => {};
	export let onNewFile: () => void = () => {};
	export let onUploadFiles: (files: File[]) => void = () => {};
	export let onUploadFolder: (() => void) | null = null;
	export let onDownloadDir: () => void = () => {};
	export let onMove: (sources: string[], destFolder: string) => void | Promise<void> = () => {};
	export let showHidden = false;
	export let onToggleHidden: () => void = () => {};

	// Sort controls
	export let sortBy: 'name' | 'size' | 'date' | 'created' = 'name';
	export let sortAsc: boolean = true;
	export let showDateAdded = false;
	export let onSort: (mode: 'name' | 'size' | 'date' | 'created') => void = () => {};

	// Back / forward navigation
	export let canGoBack = false;
	export let canGoForward = false;
	export let onGoBack: () => void = () => {};
	export let onGoForward: () => void = () => {};

	let dragOverCrumb: number | null = null;
	let sortMenuOpen = false;
	let actionsMenuOpen = false;

	let uploadInput: HTMLInputElement;
	let breadcrumbEl: HTMLDivElement;

	let typingPath = false;
	let pathInput: HTMLInputElement;

	const openPathInput = async () => {
		typingPath = true;
		completions = null;
		await tick();
		pathInput?.select();
	};

	// Absolute folder path for typed text: relative to the current folder, '..' and '.' collapsed
	const resolve = (text: string) => {
		let path = text.trim();
		if (!/^([a-z]:(?:[\\/]|$)|\/)/i.test(path)) path = (breadcrumbs.at(-1)?.path ?? '') + path;
		path = normalizeMachinePath(path);

		const drive = path.match(/^[a-z]:(?=\/|$)/i)?.[0] ?? '';
		const parts: string[] = [];
		for (const part of path.slice(drive.length).split('/')) {
			if (part === '..') parts.pop();
			else if (part && part !== '.') parts.push(part);
		}
		return `${drive}/${parts.map((part) => `${part}/`).join('')}`;
	};

	const goToPath = () => {
		typingPath = false;
		if (pathInput.value.trim()) (onGoToPath ?? onNavigate)(resolve(pathInput.value));
	};

	// Tab / Shift+Tab cycle through the folders matching the last name typed
	let completions: { dir: string; names: string[]; index: number } | null = null;

	const completePath = async (step: 1 | -1) => {
		if (!listFolders) return;
		const text = pathInput.value;

		if (completions && text === completions.dir + completions.names[completions.index]) {
			const count = completions.names.length;
			completions.index = (completions.index + step + count) % count;
		} else {
			const split =
				(/^[a-z]:\//i.test(resolve(text))
					? Math.max(text.lastIndexOf('/'), text.lastIndexOf('\\'))
					: text.lastIndexOf('/')) + 1;
			const dir = text.slice(0, split);
			const typed = text.slice(split).toLowerCase();

			const names = (await listFolders(resolve(dir)))
				.filter(
					(name) =>
						name.toLowerCase().startsWith(typed) && (typed.startsWith('.') || !name.startsWith('.'))
				)
				.sort((a, b) => a.localeCompare(b));
			if (!typingPath || pathInput.value !== text || !names.length) return;

			completions = { dir, names, index: step === 1 ? 0 : names.length - 1 };
		}
		pathInput.value = completions.dir + completions.names[completions.index];
	};

	const showSeparator = (index: number) =>
		index > 0 && (breadcrumbs[0]?.label !== '/' || index > 1);

	// Scroll breadcrumb to the end after every DOM update
	afterUpdate(() => {
		if (breadcrumbEl) breadcrumbEl.scrollLeft = breadcrumbEl.scrollWidth;
	});
</script>

<!-- Close on any press outside: the file list cancels pointerdown, so blur alone never fires there -->
<svelte:window
	on:pointerdown|capture={(e) => {
		if (typingPath && e.target !== pathInput) typingPath = false;
	}}
/>

<div class="m-0 flex items-center gap-1 px-1 pb-0.75 shrink-0">
	<div class="flex shrink-0 items-center gap-0.5 px-1">
		<!-- Back -->
		<Tooltip content={$i18n.t('Back')}>
			<button
				type="button"
				class="shrink-0 flex h-5 min-w-6 items-center justify-center rounded px-1.5 transition-colors duration-100 {canGoBack
					? 'text-base-500 dark:text-base-400 hover:text-base-800 dark:hover:text-base-200'
					: 'text-base-200 dark:text-base-700 cursor-default'}"
				on:click={onGoBack}
				disabled={!canGoBack}
				aria-label={$i18n.t('Back')}
			>
				<Icon name="chevron-left" class="size-2.75" strokeWidth={1.5} />
			</button>
		</Tooltip>

		<!-- Forward -->
		<Tooltip content={$i18n.t('Forward')}>
			<button
				type="button"
				class="shrink-0 flex h-5 min-w-6 items-center justify-center rounded px-1.5 transition-colors duration-100 {canGoForward
					? 'text-base-500 dark:text-base-400 hover:text-base-800 dark:hover:text-base-200'
					: 'text-base-200 dark:text-base-700 cursor-default'}"
				on:click={onGoForward}
				disabled={!canGoForward}
				aria-label={$i18n.t('Forward')}
			>
				<Icon name="chevron-right" class="size-2.75" strokeWidth={1.5} />
			</button>
		</Tooltip>
	</div>

	{#if typingPath}
		<input
			bind:this={pathInput}
			value={selectedFile ?? breadcrumbs.at(-1)?.path ?? ''}
			readonly={!!selectedFile && !onGoToPath}
			class="min-w-0 flex-1 bg-transparent text-xs text-base-800 outline-hidden dark:text-base-200"
			aria-label={$i18n.t('Path')}
			on:keydown={(e) => {
				if (e.isComposing || e.keyCode === 229) return;
				if (selectedFile && !onGoToPath && e.key !== 'Escape') return;
				if (e.key === 'Enter') {
					goToPath();
				} else if (e.key === 'Tab' && listFolders) {
					e.preventDefault();
					completePath(e.shiftKey ? -1 : 1);
				} else if (e.key === 'Escape') {
					e.preventDefault();
					e.stopPropagation();
					typingPath = false;
				}
			}}
			on:blur={() => (typingPath = false)}
		/>
	{/if}
	<div
		bind:this={breadcrumbEl}
		class="flex items-center gap-1.5 flex-1 min-w-0 overflow-x-auto scrollbar-none cursor-text"
		class:hidden={typingPath}
		role="textbox"
		tabindex="0"
		aria-label={$i18n.t('Path')}
		on:click={(e) => {
			if (!(e.target as Element).closest('button')) openPathInput();
		}}
		on:keydown={(e) => {
			if (e.target === e.currentTarget && e.key === 'Enter') {
				e.preventDefault();
				openPathInput();
			}
		}}
	>
		{#each breadcrumbs as crumb, i}
			{#if showSeparator(i)}
				<span class="text-base-300 dark:text-base-600 text-xs shrink-0 select-none">/</span>
			{/if}
			<button
				type="button"
				class="text-xs shrink-0 p-0 transition
				{!selectedFile && i === breadcrumbs.length - 1
					? 'text-base-700 dark:text-base-300'
					: 'text-base-400 dark:text-base-500 hover:text-base-600 dark:hover:text-base-400'}
				{dragOverCrumb === i
					? 'bg-base-100 dark:bg-base-0/8 ring-1 ring-base-1000/15 dark:ring-base-0/15'
					: ''}"
				on:click={() => onNavigate(crumb.path)}
				on:dragover={(e) => {
					if (!writable) return;
					if (!e.dataTransfer?.types.includes(dragType)) return;
					e.preventDefault();
					e.stopPropagation();
					dragOverCrumb = i;
				}}
				on:dragleave={() => {
					if (dragOverCrumb === i) dragOverCrumb = null;
				}}
				on:drop={async (e) => {
					if (!writable) return;
					const raw = getDragData(e.dataTransfer, dragType);
					if (!raw) return;
					e.preventDefault();
					e.stopPropagation();
					dragOverCrumb = null;
					try {
						const data = JSON.parse(raw);
						if (data.context !== dragContext) return;
						const paths = (data.paths || (data.path ? [data.path] : [])) as string[];
						await onMove(paths, crumb.path);
					} catch {}
				}}
			>
				{crumb.label}
			</button>
		{/each}
		{#if selectedFile}
			<span class="text-base-300 dark:text-base-600 text-xs shrink-0 select-none">/</span>
			<span class="text-xs shrink-0 p-0 text-base-700 dark:text-base-300">
				{selectedFile.split('/').pop()}
			</span>
			{#if gitFile}
				<span class="flex shrink-0 items-center gap-1 font-mono text-[0.625rem]">
					{#if gitFile.binary}
						<span class="text-base-500 dark:text-base-400"
							>{gitFile.status === 'untracked' ? 'U' : gitFile.status[0].toUpperCase()}</span
						>
					{:else}
						<span class="text-green-600 dark:text-green-400">+{gitFile.additions ?? 0}</span>
						<span class="text-base-500 dark:text-base-400">-{gitFile.deletions ?? 0}</span>
					{/if}
				</span>
			{/if}
		{/if}
	</div>
	{#if selectedFile && fileSize !== undefined}
		<span class="shrink-0 me-1 text-[0.6875rem] text-base-400/75">{formatFileSize(fileSize)}</span>
	{/if}
	{#if selectedFile && (gitFile || gitDiffOpen)}
		<Tooltip content={gitDiffOpen ? $i18n.t('Hide diff') : $i18n.t('Show diff')}>
			<button
				type="button"
				class="shrink-0 flex h-5 w-5 items-center justify-center rounded transition-colors duration-100 {gitDiffOpen
					? 'text-base-800 dark:text-base-200'
					: 'text-base-500 dark:text-base-400 hover:text-base-800 dark:hover:text-base-200'}"
				aria-label={gitDiffOpen ? $i18n.t('Hide diff') : $i18n.t('Show diff')}
				aria-pressed={gitDiffOpen}
				on:click={onToggleGitDiff}
			>
				<Icon name="git-diff" class="size-4" strokeWidth={1.4} />
			</button>
		</Tooltip>
	{/if}
	{#if !writable}
		<span class="text-[0.625rem] text-base-400 dark:text-base-500 shrink-0">
			{$i18n.t('Read-only')}
		</span>
	{/if}

	<Tooltip content={$i18n.t('Refresh')}>
		<button
			type="button"
			class="shrink-0 flex h-5 w-5 items-center justify-center rounded transition-colors duration-100 text-base-500 dark:text-base-400 hover:text-base-800 dark:hover:text-base-200"
			on:click={onRefresh}
			aria-label={$i18n.t('Refresh')}
		>
			<Icon name="refresh" strokeWidth={1.4} class="size-2.5 {loading ? 'animate-spin' : ''}" />
		</button>
	</Tooltip>
	{#if !selectedFile}
		<Dropdown bind:show={sortMenuOpen} align="end" sideOffset={4}>
			<Tooltip content={$i18n.t('Sort')}>
				<button
					type="button"
					class="shrink-0 flex h-5 w-5 items-center justify-center rounded transition-colors duration-100 text-base-500 dark:text-base-400 hover:text-base-800 dark:hover:text-base-200"
					aria-label={$i18n.t('Sort')}
				>
					<Icon name="sort" class="size-2.75" strokeWidth={1.4} />
				</button>
			</Tooltip>

			<div slot="content">
				<DropdownMenu className="min-w-[9.375rem] z-[9999999]">
					<button
						type="button"
						class="select-none flex h-7 w-full items-center gap-2 rounded-lg px-2 text-xs hover:bg-base-50/40 dark:hover:bg-base-0/4 transition"
						on:click={() => {
							onSort('name');
							sortMenuOpen = false;
						}}
					>
						<span class="flex-1 text-start">{$i18n.t('Name')}</span>
						{#if sortBy === 'name'}
							<Icon
								name="chevron-up"
								strokeWidth={1.5}
								class="size-3 text-base-500 dark:text-base-400 transition-transform {sortAsc
									? ''
									: 'rotate-180'}"
							/>
						{/if}
					</button>
					<button
						type="button"
						class="select-none flex h-7 w-full items-center gap-2 rounded-lg px-2 text-xs hover:bg-base-50/40 dark:hover:bg-base-0/4 transition"
						on:click={() => {
							onSort('size');
							sortMenuOpen = false;
						}}
					>
						<span class="flex-1 text-start">{$i18n.t('Size')}</span>
						{#if sortBy === 'size'}
							<Icon
								name="chevron-up"
								strokeWidth={1.5}
								class="size-3 text-base-500 dark:text-base-400 transition-transform {sortAsc
									? ''
									: 'rotate-180'}"
							/>
						{/if}
					</button>
					<button
						type="button"
						class="select-none flex h-7 w-full items-center gap-2 rounded-lg px-2 text-xs hover:bg-base-50/40 dark:hover:bg-base-0/4 transition"
						on:click={() => {
							onSort('date');
							sortMenuOpen = false;
						}}
					>
						<span class="flex-1 text-start">{$i18n.t('Date Modified')}</span>
						{#if sortBy === 'date'}
							<Icon
								name="chevron-up"
								strokeWidth={1.5}
								class="size-3 text-base-500 dark:text-base-400 transition-transform {sortAsc
									? ''
									: 'rotate-180'}"
							/>
						{/if}
					</button>
					{#if showDateAdded}
						<button
							type="button"
							class="select-none flex h-7 w-full items-center gap-2 rounded-lg px-2 text-xs hover:bg-base-50/40 dark:hover:bg-base-0/4 transition"
							on:click={() => {
								onSort('created');
								sortMenuOpen = false;
							}}
						>
							<span class="flex-1 text-start">{$i18n.t('Date Added')}</span>
							{#if sortBy === 'created'}
								<Icon
									name="chevron-up"
									strokeWidth={1.5}
									class="size-3 text-base-500 dark:text-base-400 transition-transform {sortAsc
										? ''
										: 'rotate-180'}"
								/>
							{/if}
						</button>
					{/if}
				</DropdownMenu>
			</div>
		</Dropdown>
		{#if onToggleSearch}
			<Tooltip content={$i18n.t('Search')}>
				<button
					type="button"
					data-file-search-toggle
					class="shrink-0 flex h-5 w-5 items-center justify-center rounded transition-colors duration-100 text-base-500 dark:text-base-400 hover:text-base-800 dark:hover:text-base-200"
					aria-label={$i18n.t('Search')}
					aria-expanded={showSearch}
					on:click={onToggleSearch}
				>
					<Icon name="search" class="size-2.75" strokeWidth={1.4} />
				</button>
			</Tooltip>
		{/if}
		<Dropdown bind:show={actionsMenuOpen} align="end" sideOffset={4}>
			<Tooltip content={$i18n.t('Actions')}>
				<button
					type="button"
					class="shrink-0 flex h-5 w-5 items-center justify-center rounded transition-colors duration-100 text-base-500 dark:text-base-400 hover:text-base-800 dark:hover:text-base-200"
					aria-label={$i18n.t('Actions')}
				>
					<Icon name="three-dots" class="size-2.75" strokeWidth={1.4} />
				</button>
			</Tooltip>

			<div slot="content">
				<DropdownMenu className="min-w-[9.375rem] z-[9999999]">
					<button
						type="button"
						class="select-none flex h-[1.6875rem] w-full cursor-pointer items-center gap-2 rounded-xl bg-transparent px-2 text-xs hover:text-base-900 dark:hover:text-base-100 disabled:opacity-40"
						on:click={() => {
							onNewFile();
							actionsMenuOpen = false;
						}}
						disabled={!writable}
					>
						<Icon name="file-plus" class="size-3.5" strokeWidth={1.5} />
						<span>{$i18n.t('New File')}</span>
					</button>
					<button
						type="button"
						class="select-none flex h-[1.6875rem] w-full cursor-pointer items-center gap-2 rounded-xl bg-transparent px-2 text-xs hover:text-base-900 dark:hover:text-base-100 disabled:opacity-40"
						on:click={() => {
							onNewFolder();
							actionsMenuOpen = false;
						}}
						disabled={!writable}
					>
						<Icon name="folder-plus" class="size-3.5" strokeWidth={1.5} />
						<span>{$i18n.t('New Folder')}</span>
					</button>
					<button
						type="button"
						class="select-none flex h-7 w-full items-center gap-2 rounded-lg px-2 text-xs hover:bg-base-50/40 dark:hover:bg-base-0/4 transition disabled:opacity-40 disabled:hover:bg-transparent"
						on:click={() => {
							actionsMenuOpen = false;
							uploadInput?.click();
						}}
						disabled={!writable}
					>
						<Icon name="upload-tray" class="size-3.5" strokeWidth={1.5} />
						<span>{$i18n.t('Upload')}</span>
					</button>
					{#if onUploadFolder}
						<button
							type="button"
							class="select-none flex h-7 w-full items-center gap-2 rounded-lg px-2 text-xs hover:bg-base-50/40 dark:hover:bg-base-0/4 transition disabled:opacity-40 disabled:hover:bg-transparent"
							disabled={!writable}
							on:click={() => {
								actionsMenuOpen = false;
								onUploadFolder?.();
							}}
						>
							<Icon name="folder-upload" class="size-3.5" strokeWidth={1.5} />
							<span>{$i18n.t('Upload Folder')}</span>
						</button>
					{/if}
					<button
						type="button"
						class="select-none flex h-7 w-full items-center gap-2 rounded-lg px-2 text-xs hover:bg-base-50/40 dark:hover:bg-base-0/4 transition"
						on:click={() => {
							onDownloadDir();
							actionsMenuOpen = false;
						}}
					>
						<Icon name="download-tray" class="size-3.5" strokeWidth={1.5} />
						<span>{$i18n.t('Download')}</span>
					</button>
					<button
						type="button"
						class="select-none flex h-7 w-full items-center gap-2 rounded-lg px-2 text-xs hover:bg-base-50/40 dark:hover:bg-base-0/4 transition"
						on:click={() => {
							onToggleHidden();
							actionsMenuOpen = false;
						}}
					>
						<Icon name={showHidden ? 'eye-off' : 'eye'} class="size-3.5" strokeWidth={1.5} />
						<span>{showHidden ? $i18n.t('Hide Hidden Files') : $i18n.t('Show Hidden Files')}</span>
					</button>
					{#if viewMode !== null}
						<div class="my-1 border-t border-base-100 dark:border-base-0/10" role="separator"></div>
						{#each ['grid', 'list'] as mode}
							<button
								role="menuitemradio"
								aria-checked={viewMode === mode}
								type="button"
								class="select-none flex h-7 w-full items-center gap-2 rounded-lg px-2 text-xs hover:bg-base-50/40 dark:hover:bg-base-0/4 transition"
								on:click={() => {
									onViewModeChange(mode === 'grid' ? 'grid' : 'list');
									actionsMenuOpen = false;
								}}
							>
								<Icon name={mode} class="size-3" strokeWidth={1.4} />
								<span class="flex-1 text-start"
									>{mode === 'grid' ? $i18n.t('Grid view') : $i18n.t('List view')}</span
								>
								{#if viewMode === mode}
									<Check className="size-3.5 shrink-0" strokeWidth="2" />
								{/if}
							</button>
						{/each}
					{/if}
				</DropdownMenu>
			</div>
		</Dropdown>
		<input
			bind:this={uploadInput}
			type="file"
			multiple
			hidden
			on:change={async () => {
				if (!writable || !uploadInput?.files?.length) return;
				onUploadFiles(Array.from(uploadInput.files));
				uploadInput.value = '';
			}}
		/>
	{:else}
		<slot />
	{/if}
</div>
