<script lang="ts">
	import { v4 as uuidv4 } from 'uuid';
	import { getAccessToken } from '$lib/stores/session';
	import { withListFocus } from '$lib/utils/listFocus';
	import type { WorkspaceContext } from '$lib/types';
	import { getPageContext } from '$lib/utils/page';
	const { goto } = getPageContext();

	import CommentsDropdown from '$lib/components/comments/CommentsDropdown.svelte';
	import type { CommentsRequest } from '$lib/components/comments/CommentsPanel.svelte';
	let listElement: HTMLElement;
	let searchInput: HTMLInputElement;
	let comments: CommentsRequest | null = null;
	import WorkspaceAccessModal from './common/WorkspaceAccessModal.svelte';
	let accessModal: WorkspaceAccessModal;
	import { resolveLocalizedResource } from '$lib/utils/localizedContent';
	import dayjs from 'dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';
	import { toast } from 'svelte-sonner';
	import fileSaver from 'file-saver';
	const { saveAs } = fileSaver;

	dayjs.extend(relativeTime);

	import { onMount, getContext, onDestroy } from 'svelte';
	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const { workspaceCounts } = getContext<WorkspaceContext>('workspace');

	import { WEBUI_NAME, config, tools as _tools, user } from '$lib/stores';

	import {
		createNewTool,
		loadToolByUrl,
		deleteToolById,
		exportTools,
		getToolById,
		getToolList,
		getTools,
		toggleToolById
	} from '$lib/apis/tools';
	import { capitalizeFirstLetter } from '$lib/utils';
	import { announce } from '$lib/utils/announce';
	import { WEBUI_BASE_URL } from '$lib/constants';

	import Tooltip from '../common/Tooltip.svelte';
	import FilterMenu, {
		workspaceSections,
		type WorkspaceFilters
	} from '$lib/components/workspace/common/FilterMenu.svelte';
	import FilterChips from '$lib/components/workspace/common/FilterChips.svelte';
	import SplitCreateButton from '$lib/components/common/SplitCreateButton.svelte';
	import Switch from '../common/Switch.svelte';
	import ProfilePreview from '$lib/components/channel/Messages/Message/ProfilePreview.svelte';
	import ProfileImage from '$lib/components/chat/Messages/ProfileImage.svelte';
	import ConfirmDialog from '../common/ConfirmDialog.svelte';
	import ToolMenu from './Tools/ToolMenu.svelte';
	import EllipsisHorizontal from '../icons/EllipsisHorizontal.svelte';
	import ValvesModal from './common/ValvesModal.svelte';
	import ManifestModal from './common/ManifestModal.svelte';
	import Heart from '../icons/Heart.svelte';
	import DeleteConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import GarbageBin from '../icons/GarbageBin.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import Spinner from '../common/Spinner.svelte';
	import XMark from '../icons/XMark.svelte';
	import ImportModal from '../ImportModal.svelte';
	import CommunityDiscover from './common/CommunityDiscover.svelte';
	import Badge from '$lib/components/common/Badge.svelte';
	import ChevronDown from '../icons/ChevronDown.svelte';
	import ChevronUp from '../icons/ChevronUp.svelte';

	let shiftKey = false;
	let loaded = false;

	let toolsImportInputElement: HTMLInputElement;
	let importFiles;

	let showConfirm = false;
	let query = '';
	let searchDebounceTimer: ReturnType<typeof setTimeout>;

	let showManifestModal = false;
	let showValvesModal = false;
	let selectedTool = null;

	let showDeleteConfirm = false;

	let tools = null;
	let updatingTools: Record<string, boolean> = {};
	let filteredItems = [];

	let filters: WorkspaceFilters = { viewOption: '', permission: '', owners: [], tags: [] };
	let filterMenu: FilterMenu;
	// Tools load in full, so their owners come from the list, you first.
	type Owner = { id: string; name: string };
	let owners: Owner[] = [];
	$: owners = [
		...new Map<string, Owner>(
			(tools ?? [])
				.filter((tool) => tool.user)
				.map((tool) => [
					tool.user_id,
					{ id: tool.user_id, name: tool.user.name ?? tool.user.email }
				])
		).values()
	].sort(
		(a, b) =>
			Number(a.id !== $user?.id) - Number(b.id !== $user?.id) || a.name.localeCompare(b.name)
	);
	$: filterSections = workspaceSections($i18n, $user?.id, filters, owners, null, (change) => {
		filters = { ...filters, ...change };
	});
	$: hasFilters = Boolean(
		query || filters.viewOption || filters.permission || filters.owners.length
	);

	let sortKey = 'updated_at';
	let sortDirection = 'desc';
	let openToolMenuId: string | null = null;

	let showImportModal = false;

	const toggleToolHandler = async (tool) => {
		if (updatingTools[tool.id]) return;
		const previousState = !tool.is_active;
		updatingTools = { ...updatingTools, [tool.id]: true };
		try {
			const updatedTool = await toggleToolById(getAccessToken(), tool.id);
			tool.is_active = updatedTool.is_active;
			tool.updated_at = updatedTool.updated_at;
			tools = tools;
		} catch (error) {
			tool.is_active = previousState;
			tools = tools;
			toast.error(`${error?.detail ?? error}`);
			return;
		} finally {
			updatingTools = { ...updatingTools, [tool.id]: false };
		}

		try {
			_tools.set(await getTools(getAccessToken()));
		} catch (error) {
			toast.error(`${error?.detail ?? error}`);
		}
	};

	$: createActions = [
		{
			id: 'tools-new',
			label: $i18n.t('Create'),
			href: '/workspace/tools/create'
		},
		{
			id: 'tools-import-link',
			label: $i18n.t('Import from URL'),
			onClick: () => {
				showImportModal = true;
			},
			visible: $user?.role === 'admin'
		},
		{
			id: 'tools-import',
			label: $i18n.t('Import JSON'),
			onClick: () => toolsImportInputElement?.click(),
			visible: $user?.role === 'admin' || $user?.permissions?.workspace?.tools_import
		},
		{
			id: 'tools-export',
			label: $i18n.t('Export JSON'),
			onClick: async () => {
				const _tools = await exportTools(getAccessToken()).catch((error) => {
					toast.error(`${error}`);
					return null;
				});

				if (_tools) {
					let blob = new Blob([JSON.stringify(_tools)], {
						type: 'application/json'
					});
					saveAs(blob, `tools-export-${Date.now()}.json`);
				}
			},
			visible: $user?.role === 'admin' || $user?.permissions?.workspace?.tools_export
		}
	];

	const handleSearchInput = () => {
		clearTimeout(searchDebounceTimer);
		searchDebounceTimer = setTimeout(() => {
			setFilteredItems();
		}, 300);
	};

	$: if (tools && filters !== undefined && sortKey !== undefined && sortDirection !== undefined) {
		setFilteredItems();
	}

	const setFilteredItems = () => {
		const filtered = tools.filter((t) => {
			const { viewOption, permission, owners: ownerIds } = filters;
			const lowerQuery = query.toLowerCase();
			return (
				((t.name || '').toLowerCase().includes(lowerQuery) ||
					resolveLocalizedResource(t, $i18n.language).toLowerCase().includes(lowerQuery) ||
					(t.id || '').toLowerCase().includes(lowerQuery) ||
					(t.user?.name || '').toLowerCase().includes(lowerQuery) || // Search by user name
					(t.user?.email || '').toLowerCase().includes(lowerQuery)) && // Search by user email
				(viewOption === '' ||
					(viewOption === 'created' && t.user_id === $user?.id) ||
					(viewOption === 'shared' && t.user_id !== $user?.id)) &&
				(permission === '' || (permission === 'write') === Boolean(t.write_access)) &&
				(ownerIds.length === 0 || ownerIds.includes(t.user_id))
			);
		});

		filteredItems = [...filtered].sort((a, b) => {
			const direction = sortDirection === 'asc' ? 1 : -1;

			if (sortKey === 'name') {
				return direction * (a.name ?? '').localeCompare(b.name ?? '');
			}

			return direction * ((a.updated_at ?? 0) - (b.updated_at ?? 0));
		});

		workspaceCounts.update((counts) => ({ ...counts, tools: filteredItems.length }));
	};

	const sortOrderId = `sort-order-${uuidv4()}`;

	const setSortKey = (key: string) => {
		if (sortKey === key) {
			sortDirection = sortDirection === 'asc' ? 'desc' : 'asc';
		} else {
			sortKey = key;
			sortDirection = key === 'updated_at' ? 'desc' : 'asc';
		}
		announce(sortDirection === 'asc' ? $i18n.t('Ascending') : $i18n.t('Descending'));
	};

	const openTool = (tool) => {
		goto(`/workspace/tools/edit?id=${encodeURIComponent(tool.id)}`);
	};

	const shouldIgnoreRowClick = (target: EventTarget | null) => {
		return target instanceof Element && !!target.closest('button, a, input, [role="menu"]');
	};

	const shareHandler = async (tool) => {
		const item = await getToolById(getAccessToken(), tool.id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		// LICENSE covers this Open WebUI Community wordmark.
		// Do not alter, remove, obscure, or replace it except as LICENSE permits:
		// https://docs.openwebui.com/license.
		toast.success($i18n.t('Redirecting you to Open WebUI Community'));

		const url = 'https://openwebui.com';

		const tab = await window.open(`${url}/tools/create`, '_blank');

		const messageHandler = (event) => {
			if (event.origin !== url) return;
			if (event.data === 'loaded') {
				tab.postMessage(JSON.stringify(item), '*');
				window.removeEventListener('message', messageHandler);
			}
		};

		window.addEventListener('message', messageHandler, false);
		console.log(item);
	};

	const cloneHandler = async (tool) => {
		const _tool = await getToolById(getAccessToken(), tool.id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (_tool) {
			sessionStorage.tool = JSON.stringify({
				..._tool,
				id: `${_tool.id}_clone`,
				name: `${_tool.name} (Clone)`
			});
			goto('/workspace/tools/create');
		}
	};

	const exportHandler = async (tool) => {
		const _tool = await getToolById(getAccessToken(), tool.id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (_tool) {
			let blob = new Blob([JSON.stringify([_tool])], {
				type: 'application/json'
			});
			saveAs(blob, `tool-${_tool.id}-export-${Date.now()}.json`);
		}
	};

	const deleteHandler = async (tool) => {
		const res = await deleteToolById(getAccessToken(), tool.id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			toast.success($i18n.t('Tool deleted successfully'));
			await init();
		}
	};

	const init = async () => {
		tools = await getToolList(getAccessToken());
		_tools.set(await getTools(getAccessToken()));
	};

	onMount(async () => {
		filters = { ...filters, viewOption: localStorage?.workspaceViewOption || '' };
		await init();
		loaded = true;

		let keyboardFocusedElement: Element | null = null;
		const onFocusIn = (event: FocusEvent) => {
			const target = event.target as Element;
			keyboardFocusedElement = target.matches(':focus-visible:not(input, textarea)')
				? target
				: null;
		};

		const onKeyDown = (event) => {
			if (event.key === 'Shift' && document.activeElement !== keyboardFocusedElement) {
				shiftKey = true;
			}
		};

		const onKeyUp = (event) => {
			if (event.key === 'Shift') {
				shiftKey = false;
			}
		};

		const onBlur = () => {
			shiftKey = false;
		};

		window.addEventListener('focusin', onFocusIn);
		window.addEventListener('keydown', onKeyDown);
		window.addEventListener('keyup', onKeyUp);
		window.addEventListener('blur', onBlur);

		return () => {
			clearTimeout(searchDebounceTimer);
			window.removeEventListener('focusin', onFocusIn);
			window.removeEventListener('keydown', onKeyDown);
			window.removeEventListener('keyup', onKeyUp);
			window.removeEventListener('blur', onBlur);
		};
	});

	onDestroy(() => {
		clearTimeout(searchDebounceTimer);
	});
	import PageTitle from '$lib/components/common/PageTitle.svelte';
</script>

<WorkspaceAccessModal bind:this={accessModal} resourceType="tools" onUpdated={init} />

<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
<PageTitle title={$i18n.t('Tools') + ' / ' + $WEBUI_NAME} />

<h1 class="sr-only">{$i18n.t('Tools')}</h1>

<ImportModal
	bind:show={showImportModal}
	onImport={(tool) => {
		sessionStorage.tool = JSON.stringify({
			...tool
		});
		goto('/workspace/tools/create');
	}}
	loadUrlHandler={async (url) => {
		return await loadToolByUrl(getAccessToken(), url);
	}}
	successMessage={$i18n.t('Tool imported successfully')}
/>

{#if loaded}
	<input
		id="documents-import-input"
		bind:this={toolsImportInputElement}
		bind:files={importFiles}
		type="file"
		accept=".json"
		hidden
		on:change={() => {
			console.log(importFiles);
			showConfirm = true;
		}}
	/>

	<div bind:this={listElement} class="space-y-0">
		<div class="flex h-8 w-full items-center gap-2 pb-1">
			<div class="sr-only" aria-live="polite" aria-atomic="true">
				{#if hasFilters && tools !== null}
					{filteredItems.length === 0
						? $i18n.t('No tools found')
						: filteredItems.length === 1
							? $i18n.t('1 item')
							: $i18n.t('{{count}} items', { count: filteredItems.length })}
				{/if}
			</div>
			<!-- The same search as the Tasks and Chats lists. -->
			<label
				class="flex h-full min-w-0 flex-1 items-center gap-2 px-1 text-base-400 dark:text-base-500"
			>
				<Icon name="search" class="size-3.5 shrink-0" />
				<input
					bind:this={searchInput}
					class="min-w-0 flex-1 bg-transparent text-[0.8125rem] text-base-800 outline-hidden placeholder:text-base-400 dark:text-base-100 dark:placeholder:text-base-500"
					data-focus-fallback
					bind:value={query}
					on:input={handleSearchInput}
					aria-label={$i18n.t('Search Tools')}
					placeholder={$i18n.t('Search Tools')}
				/>
				{#if query}
					<button
						type="button"
						class="flex size-4 shrink-0 items-center justify-center rounded-full hover:text-base-700 dark:hover:text-base-200"
						aria-label={$i18n.t('Clear search')}
						on:mousedown|preventDefault
						on:click={() => {
							query = '';
							handleSearchInput();
							searchInput?.focus();
						}}
					>
						<XMark className="size-3" strokeWidth="2" />
					</button>
				{/if}
			</label>

			<div class="flex shrink-0 items-center gap-1">
				<FilterMenu bind:this={filterMenu} sections={filterSections} />
				<SplitCreateButton actions={createActions} />
			</div>
		</div>

		<FilterChips
			sections={filterSections}
			onOpen={() => filterMenu?.open()}
			onClear={() => filterMenu?.focus()}
		/>

		{#if (filteredItems ?? []).length !== 0}
			<div class="@container">
				<div
					class="grid grid-cols-[minmax(0,1fr)_9rem_8rem_9.5rem] items-center gap-x-4 px-2 @max-[48rem]:grid-cols-[minmax(0,1fr)_7rem_9.5rem] @max-[48rem]:gap-x-3 @max-[36rem]:grid-cols-[minmax(0,1fr)_auto] @max-[36rem]:gap-x-2 min-h-6 text-xs text-base-500 dark:text-base-400"
				>
					<span id={sortOrderId} hidden
						>{sortDirection === 'asc' ? $i18n.t('Ascending') : $i18n.t('Descending')}</span
					>
					<button
						class="flex min-w-0 flex-1 items-center gap-1 py-0.5 text-start"
						type="button"
						on:click={() => setSortKey('name')}
						aria-describedby={sortKey === 'name' ? sortOrderId : undefined}
					>
						{$i18n.t('Name')}
						{#if sortKey === 'name'}
							{#if sortDirection === 'asc'}
								<ChevronUp className="size-2" />
							{:else}
								<ChevronDown className="size-2" />
							{/if}
						{/if}
					</button>

					<div class="@max-[48rem]:hidden">{$i18n.t('Owner')}</div>

					<button
						class="@max-[36rem]:hidden flex min-w-0 items-center gap-1 py-0.5 text-start"
						type="button"
						on:click={() => setSortKey('updated_at')}
						aria-describedby={sortKey === 'updated_at' ? sortOrderId : undefined}
					>
						{$i18n.t('Updated at')}
						{#if sortKey === 'updated_at'}
							{#if sortDirection === 'asc'}
								<ChevronUp className="size-2" />
							{:else}
								<ChevronDown className="size-2" />
							{/if}
						{/if}
					</button>
					<span class="sr-only">{$i18n.t('Actions')}</span>
				</div>

				<div class="grid gap-y-0.5">
					{#each filteredItems as tool}
						<div
							class="grid grid-cols-[minmax(0,1fr)_9rem_8rem_9.5rem] items-center gap-x-4 px-2 @max-[48rem]:grid-cols-[minmax(0,1fr)_7rem_9.5rem] @max-[48rem]:gap-x-3 @max-[36rem]:grid-cols-[minmax(0,1fr)_auto] @max-[36rem]:gap-x-2 min-h-12 rounded-lg py-1.5 hover:bg-base-1000/[0.03] dark:hover:bg-base-0/[0.03] group text-start {tool.write_access
								? 'cursor-pointer'
								: ''}"
							role="presentation"
							on:click={(e) => {
								if (!tool.write_access || shouldIgnoreRowClick(e.target)) return;
								openTool(tool);
							}}
						>
							<div class="flex min-w-0 flex-1 items-center gap-2 overflow-hidden">
								<img
									src={tool.meta?.profile_image_url
										? tool.meta.profile_image_url.startsWith('/')
											? `${WEBUI_BASE_URL}${tool.meta.profile_image_url}`
											: tool.meta.profile_image_url
										: `${WEBUI_BASE_URL}/static/favicon.png`}
									alt=""
									class="size-7 shrink-0 rounded-lg object-cover {tool.is_active
										? ''
										: 'opacity-50'}"
									loading="lazy"
									decoding="async"
								/>
								<div class="flex min-w-0 flex-1 flex-col overflow-hidden">
									<div class="flex min-w-0 items-center gap-2 overflow-hidden">
										<div class="flex min-w-0 flex-1 items-center gap-2 overflow-hidden">
											<Tooltip content={tool.id} className="min-w-0" placement="top-start">
												{#if tool.write_access}
													<a
														href={`/workspace/tools/edit?id=${encodeURIComponent(tool.id)}`}
														class="focus-ring block truncate rounded text-[0.8125rem] leading-5 text-base-800 group-hover:underline focus-visible:underline dark:text-base-200"
														>{resolveLocalizedResource(tool, $i18n.language)}</a
													>
												{:else}
													<span
														class="block truncate text-[0.8125rem] leading-5 text-base-800 dark:text-base-200"
														>{resolveLocalizedResource(tool, $i18n.language)}</span
													>
												{/if}
											</Tooltip>
											{#if !tool.write_access}
												<Badge type="subtle" content={$i18n.t('Read Only')} />
											{/if}

											{#if tool?.meta?.manifest?.version}
												<div
													class="min-w-0 max-w-[40%] shrink-0 truncate text-[0.6875rem] leading-5 text-base-500"
												>
													v{tool?.meta?.manifest?.version ?? ''}
												</div>
											{/if}
										</div>
									</div>

									<div class="mt-0.5 min-w-0">
										{#if resolveLocalizedResource(tool, $i18n.language, 'description')}
											<Tooltip
												content={resolveLocalizedResource(tool, $i18n.language, 'description')}
												className="min-w-0"
												placement="top-start"
											>
												<div class="truncate text-xs leading-4 text-base-500 dark:text-base-400">
													{resolveLocalizedResource(tool, $i18n.language, 'description')}
												</div>
											</Tooltip>
										{/if}
									</div>
								</div>
							</div>

							<div class="@max-[48rem]:hidden min-w-0 text-xs text-base-600 dark:text-base-400">
								<ProfilePreview user={tool?.user ?? null} side="bottom" className="w-full min-w-0">
									<span class="flex w-full min-w-0 items-center gap-2">
										<ProfileImage
											src={tool?.user?.id
												? `/api/v1/users/${tool.user.id}/profile/image`
												: '/user.png'}
											className="size-5 shrink-0 rounded-full!"
										/>
										<span class="min-w-0 truncate">
											{capitalizeFirstLetter(
												tool?.user?.name ?? tool?.user?.email ?? $i18n.t('Deleted User')
											)}
										</span>
									</span>
								</ProfilePreview>
							</div>
							<Tooltip
								content={dayjs(tool.updated_at * 1000)
									.locale($i18n.language)
									.format('LLLL')}
								className="@max-[36rem]:hidden min-w-0"
							>
								<div class="shrink-0 truncate text-xs leading-5 text-base-500 dark:text-base-400">
									{dayjs(tool.updated_at * 1000)
										.locale($i18n.language)
										.fromNow()}
								</div>
							</Tooltip>
							<div class="flex min-w-0 items-center justify-end gap-1.5">
								{#if tool.write_access}
									<div class="flex shrink-0 flex-row items-center gap-1.5 self-center">
										{#if shiftKey}
											<Tooltip content={$i18n.t('Delete')}>
												<button
													class="flex size-6 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
													type="button"
													aria-label={$i18n.t('Delete')}
													on:click={(e) => {
														e.preventDefault();
														e.stopPropagation();
														deleteHandler(tool);
													}}
												>
													<GarbageBin className="size-4" />
												</button>
											</Tooltip>
										{:else}
											{#if tool?.meta?.manifest?.funding_url ?? false}
												<Tooltip content="Support">
													<button
														class="flex size-6 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
														type="button"
														aria-label={$i18n.t('Support')}
														on:click={(e) => {
															e.preventDefault();
															e.stopPropagation();
															selectedTool = tool;
															showManifestModal = true;
														}}
													>
														<Heart className="size-4" />
													</button>
												</Tooltip>
											{/if}

											<Tooltip content={$i18n.t('Valves')}>
												<button
													class="flex size-6 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
													type="button"
													aria-label={$i18n.t('Valves')}
													on:click={(e) => {
														e.preventDefault();
														e.stopPropagation();
														selectedTool = tool;
														showValvesModal = true;
													}}
												>
													<svg
														xmlns="http://www.w3.org/2000/svg"
														fill="none"
														viewBox="0 0 24 24"
														stroke-width="1.5"
														stroke="currentColor"
														class="size-4"
													>
														<path
															stroke-linecap="round"
															stroke-linejoin="round"
															d="M9.594 3.94c.09-.542.56-.94 1.11-.94h2.593c.55 0 1.02.398 1.11.94l.213 1.281c.063.374.313.686.645.87.074.04.147.083.22.127.325.196.72.257 1.075.124l1.217-.456a1.125 1.125 0 0 1 1.37.49l1.296 2.247a1.125 1.125 0 0 1-.26 1.431l-1.003.827c-.293.241-.438.613-.43.992a7.723 7.723 0 0 1 0 .255c-.008.378.137.75.43.991l1.004.827c.424.35.534.955.26 1.43l-1.298 2.247a1.125 1.125 0 0 1-1.369.491l-1.217-.456c-.355-.133-.75-.072-1.076.124a6.47 6.47 0 0 1-.22.128c-.331.183-.581.495-.644.869l-.213 1.281c-.09.543-.56.94-1.11.94h-2.594c-.55 0-1.019-.398-1.11-.94l-.213-1.281c-.062-.374-.312-.686-.644-.87a6.52 6.52 0 0 1-.22-.127c-.325-.196-.72-.257-1.076-.124l-1.217.456a1.125 1.125 0 0 1-1.369-.49l-1.297-2.247a1.125 1.125 0 0 1 .26-1.431l1.004-.827c.292-.24.437-.613.43-.991a6.932 6.932 0 0 1 0-.255c.007-.38-.138-.751-.43-.992l-1.004-.827a1.125 1.125 0 0 1-.26-1.43l1.297-2.247a1.125 1.125 0 0 1 1.37-.491l1.216.456c.356.133.751.072 1.076-.124.072-.044.146-.086.22-.128.332-.183.582-.495.644-.869l.214-1.28Z"
														/>
														<path
															stroke-linecap="round"
															stroke-linejoin="round"
															d="M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z"
														/>
													</svg>
												</button>
											</Tooltip>

											<CommentsDropdown
												bind:view={comments}
												showResource
												className="flex size-6 shrink-0 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
												resource={{ resource_type: 'tool', resource_id: tool.id }}
											/>
											<ToolMenu
												onComment={(request) => (comments = request)}
												resourceId={tool.id}
												accessHandler={$user?.permissions?.sharing?.tools || $user?.role === 'admin'
													? () => accessModal.open(tool.id)
													: null}
												show={openToolMenuId === tool.id}
												editHandler={() => {
													goto(`/workspace/tools/edit?id=${encodeURIComponent(tool.id)}`);
												}}
												shareHandler={() => {
													shareHandler(tool);
												}}
												cloneHandler={() => {
													cloneHandler(tool);
												}}
												exportHandler={() => {
													exportHandler(tool);
												}}
												deleteHandler={async () => {
													selectedTool = tool;
													showDeleteConfirm = true;
												}}
												onClose={() => {
													openToolMenuId = null;
												}}
											>
												<button
													class="flex size-6 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
													type="button"
													data-focus-row={tool.id}
													aria-label={$i18n.t('More')}
													on:click={(e) => {
														e.preventDefault();
														e.stopPropagation();
														openToolMenuId = openToolMenuId === tool.id ? null : tool.id;
													}}
												>
													<EllipsisHorizontal className="size-4" />
												</button>
											</ToolMenu>
											<Tooltip
												content={updatingTools[tool.id]
													? $i18n.t('Saving...')
													: tool.is_active
														? $i18n.t('Enabled')
														: $i18n.t('Disabled')}
											>
												<Switch
													bind:state={tool.is_active}
													disabled={updatingTools[tool.id] ?? false}
													ariaLabel={`${$i18n.t('Enabled')}: ${resolveLocalizedResource(tool, $i18n.language)}`}
													on:change={() => toggleToolHandler(tool)}
												/>
											</Tooltip>
										{/if}
									</div>
								{/if}
								{#if !tool.write_access}
									<CommentsDropdown
										bind:view={comments}
										showResource
										className="flex size-6 shrink-0 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
										resource={{ resource_type: 'tool', resource_id: tool.id }}
									/>
									<span class="size-6 shrink-0" aria-hidden="true"></span>
									<div
										class="flex h-6 items-center"
										role="presentation"
										on:click={(e) => {
											e.stopPropagation();
											e.preventDefault();
										}}
									>
										<Switch
											state={tool.is_active}
											disabled
											tooltip={$i18n.t('Read Only')}
											ariaLabel={`${$i18n.t('Enabled')}: ${resolveLocalizedResource(tool, $i18n.language)}`}
										/>
									</div>
								{/if}
							</div>
						</div>
					{/each}
				</div>
			</div>
		{:else}
			<div class="flex w-full flex-col items-center justify-center py-16 pb-24">
				<div class="max-w-sm text-center text-base-900 dark:text-base-100">
					<div class="mb-1.5 text-sm">
						{hasFilters ? $i18n.t('No tools found') : $i18n.t('No tools yet')}
					</div>
					<div class="text-center text-xs leading-5 text-base-500">
						{hasFilters
							? $i18n.t('Try adjusting your search or filter to find what you are looking for.')
							: $i18n.t('Items you create or that are shared with you will appear here.')}
					</div>
				</div>
			</div>
		{/if}
	</div>

	{#if $config?.features.enable_community_sharing}
		<CommunityDiscover
			href="https://openwebui.com/search?type=tool"
			title={$i18n.t('Discover a tool')}
			description={$i18n.t('Discover, download, and explore custom tools')}
		/>
	{/if}

	<DeleteConfirmDialog
		bind:show={showDeleteConfirm}
		title={$i18n.t('Delete tool?')}
		on:confirm={() => withListFocus(listElement, selectedTool, deleteHandler)}
	>
		<div class=" text-sm text-base-500 truncate">
			{$i18n.t('This will delete')}
			<span class="  font-normal">{resolveLocalizedResource(selectedTool, $i18n.language)}</span>.
		</div>
	</DeleteConfirmDialog>

	<ValvesModal
		bind:show={showValvesModal}
		type="tool"
		id={selectedTool?.id ?? null}
		meta={selectedTool?.meta}
	/>
	<ManifestModal bind:show={showManifestModal} manifest={selectedTool?.meta?.manifest ?? {}} />

	<ConfirmDialog
		bind:show={showConfirm}
		on:confirm={() => {
			const reader = new FileReader();
			reader.onload = async (event) => {
				const _tools = JSON.parse(event.target.result);
				console.log(_tools);

				let imported = false;
				for (const tool of _tools) {
					const res = await createNewTool(getAccessToken(), tool).catch((error) => {
						toast.error(`${error}`);
						return null;
					});
					if (res) imported = true;
				}

				if (imported) toast.success($i18n.t('Tool imported successfully'));
				await init();
				importFiles = null;
				toolsImportInputElement.value = '';
			};

			reader.readAsText(importFiles[0]);
		}}
	>
		<div class="text-sm text-base-500">
			<div class=" bg-yellow-500/20 text-yellow-700 dark:text-yellow-200 rounded-lg px-4 py-3">
				<div>{$i18n.t('Please carefully review the following warnings:')}</div>

				<ul class=" mt-1 list-disc ps-4 text-xs">
					<li>
						{$i18n.t('Tools have a function calling system that allows arbitrary code execution.')}.
					</li>
					<li>{$i18n.t('Do not install tools from sources you do not fully trust.')}</li>
				</ul>
			</div>

			<div class="my-3">
				{$i18n.t(
					'I acknowledge that I have read and I understand the implications of my action. I am aware of the risks associated with executing arbitrary code and I have verified the trustworthiness of the source.'
				)}
			</div>
		</div>
	</ConfirmDialog>
{:else}
	<div class="w-full h-full flex justify-center items-center">
		<Spinner className="size-5" />
	</div>
{/if}
