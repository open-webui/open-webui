<script lang="ts">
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
	import { v4 as uuidv4 } from 'uuid';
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

	import { WEBUI_NAME, user, skills as _skills } from '$lib/stores';

	import {
		getSkills,
		getSkillItems,
		getSkillOwners,
		exportSkills,
		deleteSkillById,
		toggleSkillById
	} from '$lib/apis/skills';
	import { capitalizeFirstLetter } from '$lib/utils';
	import { announce } from '$lib/utils/announce';
	import TagInput from '$lib/components/common/Tags/TagInput.svelte';

	import Tooltip from '../common/Tooltip.svelte';
	import FilterMenu, {
		workspaceSections,
		type WorkspaceFilters
	} from '$lib/components/workspace/common/FilterMenu.svelte';
	import FilterChips from '$lib/components/workspace/common/FilterChips.svelte';
	import SplitCreateButton from '$lib/components/common/SplitCreateButton.svelte';
	import ProfilePreview from '$lib/components/channel/Messages/Message/ProfilePreview.svelte';
	import ProfileImage from '$lib/components/chat/Messages/ProfileImage.svelte';
	import ConfirmDialog from '../common/ConfirmDialog.svelte';
	import DeleteConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import EllipsisHorizontal from '../icons/EllipsisHorizontal.svelte';
	import GarbageBin from '../icons/GarbageBin.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import XMark from '../icons/XMark.svelte';
	import Spinner from '../common/Spinner.svelte';
	import Badge from '$lib/components/common/Badge.svelte';
	import Switch from '../common/Switch.svelte';
	import SkillMenu from './Skills/SkillMenu.svelte';
	import CommunityDiscover from './common/CommunityDiscover.svelte';
	import { config } from '$lib/stores';
	let stopSkillShare = () => {};
	const shareHandler = (skill: { id: string }) => {
		stopSkillShare();
		const tab = window.open('https://openwebui.com/post?type=skill', '_blank');
		if (!tab) {
			toast.error($i18n.t('Please allow popups to share your skill.'));
			return;
		}
		const receiveLoaded = async (event: MessageEvent) => {
			if (
				event.origin !== 'https://openwebui.com' ||
				event.source !== tab ||
				event.data !== 'loaded'
			)
				return;
			stopSkillShare();
			try {
				const exported = JSON.parse(
					await (await exportSkillBundle(getAccessToken(), 'json', [skill.id])).text()
				);
				const { id, name, description, files } = Array.isArray(exported) ? exported[0] : exported;
				const data = JSON.stringify({ id, name, description, files });
				if (new Blob([data]).size > 15 * 1024 * 1024)
					throw new Error('Community skill JSON exceeds 15 MiB');
				tab.postMessage(data, 'https://openwebui.com');
			} catch (error) {
				toast.error(skillError(error));
			}
		};
		window.addEventListener('message', receiveLoaded);
		stopSkillShare = () => window.removeEventListener('message', receiveLoaded);
	};
	import SkillImport from './Skills/SkillImport.svelte';
	import ImportModal from '$lib/components/ImportModal.svelte';
	import { cloneSkill, exportSkillBundle, loadSkillByUrl, skillError } from '$lib/apis/skills';
	let showImport = false;
	let showImportFromLink = false;
	let bundleFiles: File[] = [];
	let folderImportInput: HTMLInputElement;
	import Pagination from '../common/Pagination.svelte';
	import ChevronDown from '../icons/ChevronDown.svelte';
	import ChevronUp from '../icons/ChevronUp.svelte';

	let shiftKey = false;
	let loaded = false;

	let importInputElement: HTMLInputElement;

	let query = '';
	let searchDebounceTimer: ReturnType<typeof setTimeout>;
	let searchController: AbortController;

	let selectedSkill = null;
	let showDeleteConfirm = false;

	let filteredItems = null;
	let total = null;

	let owners: { id: string; name: string }[] = [];
	let filters: WorkspaceFilters = { viewOption: '', permission: '', owners: [], tags: [] };
	let filterMenu: FilterMenu;
	$: filterSections = workspaceSections($i18n, $user?.id, filters, owners, null, (change) => {
		filters = { ...filters, ...change };
		page = 1;
	});
	$: hasFilters = Boolean(
		query || filters.viewOption || filters.permission || filters.owners.length
	);

	let sortKey = 'updated_at';
	let sortDirection = 'desc';
	let openSkillMenuId: string | null = null;
	let page = 1;

	$: createActions = [
		{
			id: 'skills-new',
			label: $i18n.t('Create'),
			href: '/workspace/skills/create',
			visible: $user?.role === 'admin' || $user?.permissions?.workspace?.skills
		},
		{
			id: 'skills-import',
			label: $i18n.t('Import'),
			onClick: () => importInputElement?.click(),
			visible: $user?.role === 'admin' || $user?.permissions?.workspace?.skills_import
		},
		{
			id: 'skills-import-url',
			label: $i18n.t('Import from URL'),
			onClick: () => {
				showImportFromLink = true;
			},
			visible: $user?.role === 'admin'
		},
		{
			id: 'skills-import-folder',
			label: $i18n.t('Import folder'),
			onClick: () => folderImportInput?.click(),
			visible: $user?.role === 'admin' || $user?.permissions?.workspace?.skills_import
		},
		{
			id: 'skills-export-zip',
			label: $i18n.t('Export ZIP'),
			onClick: async () => {
				try {
					saveAs(await exportSkillBundle(getAccessToken(), 'zip'), 'skills.zip');
				} catch (error) {
					toast.error(skillError(error));
				}
			},
			visible: $user?.role === 'admin' || $user?.permissions?.workspace?.skills_export
		},
		{
			id: 'skills-export',
			label: $i18n.t('Export JSON'),
			onClick: async () => {
				const _skills = await exportSkills(getAccessToken()).catch((error) => {
					toast.error(`${error}`);
					return null;
				});
				if (_skills) {
					let blob = new Blob([JSON.stringify(_skills)], {
						type: 'application/json'
					});
					saveAs(blob, `skills-export-${Date.now()}.json`);
				}
			},
			visible: $user?.role === 'admin' || $user?.permissions?.workspace?.skills_export
		}
	];

	const loadSkillItems = async () => {
		if (!loaded) return;

		clearTimeout(searchDebounceTimer);
		searchController?.abort();
		searchController = new AbortController();
		const { signal } = searchController;

		try {
			const res = await getSkillItems(
				getAccessToken(),
				query,
				filters.viewOption,
				page,
				sortKey,
				sortDirection,
				signal,
				filters.owners,
				filters.permission
			).catch((error) => {
				if (!signal.aborted) toast.error(`${error}`);
				return null;
			});

			if (signal.aborted) return;

			if (res) {
				filteredItems = res.items;
				total = res.total;
				workspaceCounts.update((counts) => ({ ...counts, skills: total }));
				owners = await getSkillOwners(getAccessToken()).catch(() => owners);
			}
		} catch (err) {
			console.error(err);
		}
	};

	const handleSearchInput = () => {
		searchController?.abort();
		clearTimeout(searchDebounceTimer);
		searchDebounceTimer = setTimeout(() => {
			if (page !== 1) {
				page = 1;
			} else {
				loadSkillItems();
			}
		}, 300);
	};

	// Immediate response to page/filter changes
	$: if (
		loaded &&
		page &&
		filters !== undefined &&
		sortKey !== undefined &&
		sortDirection !== undefined
	) {
		loadSkillItems();
	}

	const sortOrderId = `sort-order-${uuidv4()}`;

	const setSortKey = (key: string) => {
		if (sortKey === key) {
			sortDirection = sortDirection === 'asc' ? 'desc' : 'asc';
		} else {
			sortKey = key;
			sortDirection = key === 'updated_at' ? 'desc' : 'asc';
		}
		page = 1;
		announce(sortDirection === 'asc' ? $i18n.t('Ascending') : $i18n.t('Descending'));
	};

	const openSkill = (skill) => {
		goto(`/workspace/skills/edit?id=${encodeURIComponent(skill.id)}`);
	};

	const shouldIgnoreRowClick = (target: EventTarget | null) => {
		return target instanceof Element && !!target.closest('button, a, input, [role="menu"]');
	};

	const cloneHandler = async (skill) => {
		try {
			const suffix = uuidv4().slice(0, 7);
			const result = await cloneSkill(
				getAccessToken(),
				skill.id,
				`${skill.name} (${suffix})`,
				`${skill.id}-${suffix}`
			);
			await goto(`/workspace/skills/edit?id=${result.id}`);
		} catch (error) {
			toast.error(skillError(error));
		}
	};

	const exportHandler = async (skill, format: 'json' | 'zip' | 'skill' = 'json') => {
		try {
			saveAs(
				await exportSkillBundle(getAccessToken(), format, [skill.id]),
				`${skill.id}.${format}`
			);
		} catch (error) {
			toast.error(skillError(error));
		}
	};

	const deleteHandler = async (skill) => {
		const res = await deleteSkillById(getAccessToken(), skill.id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			toast.success($i18n.t('Skill deleted successfully'));
		}

		page = 1;
		await loadSkillItems();
		await _skills.set(await getSkills(getAccessToken()));
	};

	onMount(async () => {
		filters = { ...filters, viewOption: localStorage?.workspaceViewOption || '' };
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
		stopSkillShare();
		searchController?.abort();
		clearTimeout(searchDebounceTimer);
	});
	import PageTitle from '$lib/components/common/PageTitle.svelte';
</script>

<WorkspaceAccessModal bind:this={accessModal} resourceType="skills" onUpdated={loadSkillItems} />

<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
<PageTitle title={$i18n.t('Skills') + ' / ' + $WEBUI_NAME} />

<h1 class="sr-only">
	{$i18n.t('Skills')}
</h1>

{#if loaded && filteredItems !== null && total !== null}
	<ImportModal
		bind:show={showImportFromLink}
		loadUrlHandler={(url) => loadSkillByUrl(getAccessToken(), url)}
		transformResult={(packages) => packages}
		successMessage={$i18n.t('Skills loaded for preview')}
		onImport={(packages) => {
			bundleFiles = [
				new File([JSON.stringify(packages)], 'skills.json', { type: 'application/json' })
			];
			showImport = true;
		}}
	/>
	<SkillImport
		bind:show={showImport}
		files={bundleFiles}
		onImported={async () => {
			toast.success($i18n.t('Skill imported successfully'));
			page = 1;
			await loadSkillItems();
			_skills.set(await getSkills(getAccessToken()));
		}}
	/>
	<input
		bind:this={importInputElement}
		type="file"
		accept=".md,.json,.zip,.skill"
		multiple
		hidden
		on:change={() => {
			bundleFiles = Array.from(importInputElement.files || []);
			showImport = true;
			importInputElement.value = '';
		}}
	/>
	<input
		bind:this={folderImportInput}
		type="file"
		webkitdirectory
		multiple
		hidden
		on:change={() => {
			bundleFiles = Array.from(folderImportInput.files || []);
			showImport = true;
			folderImportInput.value = '';
		}}
	/>

	<div bind:this={listElement} class="space-y-0">
		<div class="flex h-8 w-full items-center gap-2 pb-1">
			<div class="sr-only" aria-live="polite" aria-atomic="true">
				{#if hasFilters && total !== null}
					{total === 0
						? $i18n.t('No skills found')
						: total === 1
							? $i18n.t('1 item')
							: $i18n.t('{{count}} items', { count: total })}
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
					aria-label={$i18n.t('Search Skills')}
					placeholder={$i18n.t('Search Skills')}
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

		{#if filteredItems === null}
			<div class="w-full h-full flex justify-center items-center my-16 mb-24">
				<Spinner className="size-5" />
			</div>
		{:else if (filteredItems ?? []).length !== 0}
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
					{#each filteredItems as skill (skill.id)}
						<div
							class="grid grid-cols-[minmax(0,1fr)_9rem_8rem_9.5rem] items-center gap-x-4 px-2 @max-[48rem]:grid-cols-[minmax(0,1fr)_7rem_9.5rem] @max-[48rem]:gap-x-3 @max-[36rem]:grid-cols-[minmax(0,1fr)_auto] @max-[36rem]:gap-x-2 min-h-12 rounded-lg py-1.5 hover:bg-base-1000/[0.03] dark:hover:bg-base-0/[0.03] group cursor-pointer text-start"
							role="presentation"
							on:click={(e) => {
								if (shouldIgnoreRowClick(e.target)) return;
								openSkill(skill);
							}}
						>
							<div class="flex min-w-0 flex-1 items-center gap-1 overflow-hidden">
								<div class="flex min-w-0 flex-1 flex-col overflow-hidden">
									<div class="flex min-w-0 items-center gap-2 overflow-hidden">
										<div class="flex min-w-0 flex-1 items-center gap-2 overflow-hidden">
											<Tooltip content={skill.id} className="min-w-0" placement="top-start">
												<a
													href={`/workspace/skills/edit?id=${encodeURIComponent(skill.id)}`}
													class="focus-ring block truncate rounded text-[0.8125rem] leading-5 text-base-800 group-hover:underline focus-visible:underline dark:text-base-200"
													>{resolveLocalizedResource(skill, $i18n.language)}</a
												>
											</Tooltip>
											{#if !skill.write_access}
												<Badge type="subtle" content={$i18n.t('Read Only')} />
											{/if}

											{#if !skill.is_active}
												<Badge type="muted" content={$i18n.t('Inactive')} />
											{/if}
										</div>
									</div>

									<div class="mt-0.5 min-w-0">
										{#if resolveLocalizedResource(skill, $i18n.language, 'description')}
											<Tooltip
												content={resolveLocalizedResource(skill, $i18n.language, 'description')}
												className="min-w-0"
												placement="top-start"
											>
												<div class="truncate text-xs leading-4 text-base-500 dark:text-base-400">
													{resolveLocalizedResource(skill, $i18n.language, 'description')}
												</div>
											</Tooltip>
										{/if}
									</div>
								</div>
							</div>

							<div class="@max-[48rem]:hidden min-w-0 text-xs text-base-600 dark:text-base-400">
								<ProfilePreview user={skill?.user ?? null} side="bottom" className="w-full min-w-0">
									<span class="flex w-full min-w-0 items-center gap-2">
										<ProfileImage
											src={skill?.user?.id
												? `/api/v1/users/${skill.user.id}/profile/image`
												: '/user.png'}
											className="size-5 shrink-0 rounded-full!"
										/>
										<span class="min-w-0 truncate">
											{capitalizeFirstLetter(
												skill?.user?.name ?? skill?.user?.email ?? $i18n.t('Deleted User')
											)}
										</span>
									</span>
								</ProfilePreview>
							</div>
							<Tooltip
								content={dayjs((skill.updated_at ?? skill.created_at) * 1000)
									.locale($i18n.language)
									.format('LLLL')}
								className="@max-[36rem]:hidden min-w-0"
							>
								<div class="shrink-0 truncate text-xs leading-5 text-base-500 dark:text-base-400">
									{dayjs((skill.updated_at ?? skill.created_at) * 1000)
										.locale($i18n.language)
										.fromNow()}
								</div>
							</Tooltip>
							<div class="flex min-w-0 items-center justify-end gap-1.5">
								{#if skill.write_access}
									<div class="flex shrink-0 flex-row items-center self-center">
										{#if shiftKey}
											<Tooltip content={$i18n.t('Delete')}>
												<button
													class="flex size-6 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
													type="button"
													aria-label={$i18n.t('Delete')}
													on:click={(e) => {
														e.preventDefault();
														e.stopPropagation();
														deleteHandler(skill);
													}}
												>
													<GarbageBin className="size-4" />
												</button>
											</Tooltip>
										{:else}
											<div class="flex shrink-0 flex-row items-center gap-1.5 self-center">
												<CommentsDropdown
													bind:view={comments}
													showResource
													className="flex size-6 shrink-0 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
													resource={{ resource_type: 'skill', resource_id: skill.id }}
												/>
												<SkillMenu
													onComment={(request) => (comments = request)}
													resourceId={skill.id}
													shareHandler={() => shareHandler(skill)}
													accessHandler={$user?.permissions?.sharing?.skills ||
													$user?.role === 'admin'
														? () => accessModal.open(skill.id)
														: null}
													show={openSkillMenuId === skill.id}
													editHandler={() => {
														goto(`/workspace/skills/edit?id=${encodeURIComponent(skill.id)}`);
													}}
													cloneHandler={() => {
														cloneHandler(skill);
													}}
													exportHandler={(format) => {
														exportHandler(skill, format);
													}}
													deleteHandler={async () => {
														selectedSkill = skill;
														showDeleteConfirm = true;
													}}
													onClose={() => {
														openSkillMenuId = null;
													}}
												>
													<button
														class="flex size-6 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
														type="button"
														data-focus-row={skill.id}
														aria-label={$i18n.t('More')}
														on:click={(e) => {
															e.preventDefault();
															e.stopPropagation();
															openSkillMenuId = openSkillMenuId === skill.id ? null : skill.id;
														}}
													>
														<EllipsisHorizontal className="size-4" />
													</button>
												</SkillMenu>

												<div
													class="flex h-6 items-center"
													role="presentation"
													on:click={(e) => {
														e.stopPropagation();
														e.preventDefault();
													}}
												>
													<Tooltip
														content={skill.is_active ? $i18n.t('Enabled') : $i18n.t('Disabled')}
													>
														<Switch
															bind:state={skill.is_active}
															ariaLabel={$i18n.t('Enabled')}
															on:change={async () => {
																await toggleSkillById(getAccessToken(), skill.id);
																_skills.set(await getSkills(getAccessToken()));
															}}
														/>
													</Tooltip>
												</div>
											</div>
										{/if}
									</div>
								{/if}
								{#if !skill.write_access}
									<CommentsDropdown
										bind:view={comments}
										showResource
										className="flex size-6 shrink-0 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
										resource={{ resource_type: 'skill', resource_id: skill.id }}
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
											state={skill.is_active}
											disabled
											tooltip={$i18n.t('Read Only')}
											ariaLabel={`${$i18n.t('Enabled')}: ${resolveLocalizedResource(skill, $i18n.language)}`}
										/>
									</div>
								{/if}
							</div>
						</div>
					{/each}
				</div>
			</div>

			{#if total > 30}
				<div class="flex justify-center mt-4 mb-2">
					<Pagination bind:page count={total} perPage={30} />
				</div>
			{/if}
		{:else}
			<div class="flex w-full flex-col items-center justify-center py-16 pb-24">
				<div class="max-w-sm text-center text-base-900 dark:text-base-100">
					<div class="mb-1.5 text-sm">
						{hasFilters ? $i18n.t('No skills found') : $i18n.t('No skills yet')}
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

	<DeleteConfirmDialog
		bind:show={showDeleteConfirm}
		title={$i18n.t('Delete skill?')}
		on:confirm={() => withListFocus(listElement, selectedSkill, deleteHandler)}
	>
		<div class=" text-sm text-base-500 truncate">
			{$i18n.t('This will delete')}
			<span class="  font-normal">{resolveLocalizedResource(selectedSkill, $i18n.language)}</span>.
		</div>
	</DeleteConfirmDialog>
	{#if $config?.features?.enable_community_sharing}
		<CommunityDiscover
			href="https://openwebui.com/search?type=skill"
			title={$i18n.t('Discover a skill')}
			description={$i18n.t('Discover, download, and explore community skills')}
		/>
	{/if}
{:else}
	<div class="w-full h-full flex justify-center items-center">
		<Spinner className="size-5" />
	</div>
{/if}
