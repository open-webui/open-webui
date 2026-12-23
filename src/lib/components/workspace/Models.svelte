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
	import dayjs from 'dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';
	import { toast } from 'svelte-sonner';
	import Sortable from 'sortablejs';

	import fileSaver from 'file-saver';
	const { saveAs } = fileSaver;

	import { onMount, getContext, tick, onDestroy } from 'svelte';

	const i18n = getContext<any>('i18n');
	const { workspaceCounts } = getContext<WorkspaceContext>('workspace');
	dayjs.extend(relativeTime);

	import {
		WEBUI_NAME,
		config,
		mobile,
		models as _models,
		pinnedModels,
		settings,
		user
	} from '$lib/stores';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import {
		exportModels,
		importModels,
		deleteModelById,
		getModelById,
		getModelItems as getWorkspaceModels,
		getModelOwners,
		getModelTags,
		toggleModelById,
		updateModelById
	} from '$lib/apis/models';

	import { getModels } from '$lib/apis';
	import { updateUserSettings } from '$lib/apis/users';

	import { capitalizeFirstLetter, copyToClipboard } from '$lib/utils';
	import {
		resolveLocalizedModelDescription,
		resolveLocalizedModelName
	} from '$lib/utils/localizedContent';
	import { announce } from '$lib/utils/announce';

	import EllipsisHorizontal from '../icons/EllipsisHorizontal.svelte';
	import ArrowRight from '../icons/ArrowRight.svelte';
	import CheckCircle from '../icons/CheckCircle.svelte';
	import Minus from '../icons/Minus.svelte';
	import ModelMenu from './Models/ModelMenu.svelte';
	import ModelDeleteConfirmDialog from '../common/ConfirmDialog.svelte';
	import Tooltip from '../common/Tooltip.svelte';
	import FilterMenu, {
		workspaceSections,
		type WorkspaceFilters
	} from '$lib/components/workspace/common/FilterMenu.svelte';
	import FilterChips from '$lib/components/workspace/common/FilterChips.svelte';
	import SplitCreateButton from '$lib/components/common/SplitCreateButton.svelte';
	import ProfilePreview from '$lib/components/channel/Messages/Message/ProfilePreview.svelte';
	import ProfileImage from '$lib/components/chat/Messages/ProfileImage.svelte';
	import GarbageBin from '../icons/GarbageBin.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import Switch from '../common/Switch.svelte';
	import Spinner from '../common/Spinner.svelte';
	import XMark from '../icons/XMark.svelte';
	import EyeSlash from '../icons/EyeSlash.svelte';
	import Eye from '../icons/Eye.svelte';
	import ChevronDown from '../icons/ChevronDown.svelte';
	import ChevronUp from '../icons/ChevronUp.svelte';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import CommunityDiscover from './common/CommunityDiscover.svelte';
	import Pagination from '../common/Pagination.svelte';
	import Badge from '$lib/components/common/Badge.svelte';

	let shiftKey = false;

	let importFiles;
	let modelsImportInputElement: HTMLInputElement;

	let loaded = false;

	let showModelDeleteConfirm = false;

	let selectedModel = null;
	let updatingModels: Record<string, boolean> = {};

	let tags = [];
	let owners: { id: string; name: string }[] = [];

	let query = '';
	let filters: WorkspaceFilters = { viewOption: '', permission: '', owners: [], tags: [] };
	let filterMenu: FilterMenu;
	$: filterSections = workspaceSections($i18n, $user?.id, filters, owners, tags, (change) => {
		filters = { ...filters, ...change };
		page = 1;
	});
	$: hasFilters = Boolean(
		query ||
		filters.viewOption ||
		filters.permission ||
		filters.owners.length ||
		filters.tags.length
	);

	let sortKey = 'updated_at';
	let sortDirection = 'desc';

	let page = 1;
	let models = null;
	let total = null;

	let searchDebounceTimer: ReturnType<typeof setTimeout>;
	let searchController: AbortController;

	onDestroy(() => {
		clearTimeout(searchDebounceTimer);
		searchController?.abort();
	});

	$: createActions = [
		{
			id: 'models-new',
			label: $i18n.t('Create'),
			href: '/workspace/models/create'
		},
		{
			id: 'models-import',
			label: $i18n.t('Import JSON'),
			onClick: () => modelsImportInputElement?.click(),
			visible: $user?.role === 'admin' || $user?.permissions?.workspace?.models_import
		},
		{
			id: 'models-export',
			label: $i18n.t('Export JSON'),
			onClick: async () => {
				await downloadModels();
			},
			visible: $user?.role === 'admin' || $user?.permissions?.workspace?.models_export
		}
	];

	$: if (
		loaded &&
		page !== undefined &&
		filters !== undefined &&
		sortKey !== undefined &&
		sortDirection !== undefined
	) {
		getModelList();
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

	const openModel = (model) => {
		if (model.write_access) {
			goto(`/workspace/models/edit?id=${encodeURIComponent(model.id)}`);
		}
	};

	const shouldIgnoreRowClick = (target: EventTarget | null) => {
		return target instanceof Element && !!target.closest('button, a, input, [role="menu"]');
	};

	const confirmDeleteModel = (model: any) => {
		selectedModel = model;
		showModelDeleteConfirm = true;
	};

	const toggleModelHandler = async (model: any) => {
		if (updatingModels[model.id]) return;
		const previousState = !model.is_active;
		updatingModels = { ...updatingModels, [model.id]: true };

		try {
			const updatedModel = await toggleModelById(getAccessToken(), model.id);
			model.is_active = updatedModel.is_active;
			models = models;
		} catch (error: any) {
			model.is_active = previousState;
			models = models;
			toast.error(`${error?.detail ?? error}`);
			return;
		} finally {
			updatingModels = { ...updatingModels, [model.id]: false };
		}

		try {
			_models.set(await getModels(getAccessToken()));
		} catch (error: any) {
			toast.error(`${error?.detail ?? error}`);
		}
	};

	const getModelList = async () => {
		if (!loaded) return;

		clearTimeout(searchDebounceTimer);
		searchController?.abort();
		searchController = new AbortController();
		const { signal } = searchController;

		try {
			const res = await getWorkspaceModels(
				getAccessToken(),
				query,
				filters.viewOption,
				filters.tags,
				sortKey,
				sortDirection,
				page,
				signal,
				filters.owners,
				filters.permission
			).catch((error) => {
				if (!signal.aborted) toast.error(`${error}`);
				return null;
			});

			if (signal.aborted) return;

			if (res) {
				models = res.items;
				total = res.total;
				workspaceCounts.update((counts) => ({ ...counts, models: total }));

				// get tags and owners
				const [fetchedTags, fetchedOwners] = await Promise.all([
					getModelTags(getAccessToken()).catch((error) => {
						if (!signal.aborted) toast.error(`${error}`);
						return [];
					}),
					getModelOwners(getAccessToken()).catch(() => owners)
				]);
				if (!signal.aborted) {
					tags = fetchedTags;
					owners = fetchedOwners;
				}
			}
		} catch (err) {
			console.error(err);
		}
	};

	const deleteModelHandler = async (model) => {
		const res = await deleteModelById(getAccessToken(), model.id).catch((e) => {
			toast.error(`${e}`);
			return null;
		});

		if (res) {
			toast.success($i18n.t(`Deleted {{name}}`, { name: model.id }));

			page = 1;
			await getModelList();
		}

		await _models.set(await getModels(getAccessToken()));
	};

	const getFullModel = async (model: any) =>
		(await getModelById(getAccessToken(), model.id).catch(() => null)) ?? model;

	const cloneModelHandler = async (model) => {
		model = await getFullModel(model);
		sessionStorage.model = JSON.stringify({
			...model,
			id: `${model.id}-clone`,
			name: `${model.name} (Clone)`
		});
		goto('/workspace/models/create');
	};

	const shareModelHandler = async (model) => {
		// LICENSE covers this Open WebUI Community wordmark.
		// Do not alter, remove, obscure, or replace it except as LICENSE permits:
		// https://docs.openwebui.com/license.
		toast.success($i18n.t('Redirecting you to Open WebUI Community'));

		const url = 'https://openwebui.com';
		const fullModel = getFullModel(model);

		const tab = await window.open(`${url}/post?type=model`, '_blank');

		const messageHandler = async (event) => {
			if (event.origin !== url) return;
			if (event.data === 'loaded') {
				tab.postMessage(JSON.stringify(await fullModel), '*');
				window.removeEventListener('message', messageHandler);
			}
		};

		window.addEventListener('message', messageHandler, false);
	};

	const hideModelHandler = async (model) => {
		const updatedModel = {
			...model,
			meta: {
				...model.meta,
				hidden: !(model?.meta?.hidden ?? false)
			}
		};

		const res = await updateModelById(getAccessToken(), updatedModel.id, updatedModel);

		if (res) {
			models = models.map((model) => (model.id === updatedModel.id ? updatedModel : model));
			toast.success(
				$i18n.t(`Model {{name}} is now {{status}}`, {
					name: updatedModel.id,
					status: updatedModel.meta.hidden ? 'hidden' : 'visible'
				})
			);

			page = 1;
			await getModelList();
		}

		await _models.set(await getModels(getAccessToken()));
	};

	const copyLinkHandler = async (model) => {
		const baseUrl = window.location.origin;
		const res = await copyToClipboard(`${baseUrl}/?model=${encodeURIComponent(model.id)}`);

		if (res) {
			toast.success($i18n.t('Copied link to clipboard'));
		} else {
			toast.error($i18n.t('Failed to copy link'));
		}
	};

	const downloadModels = async (models = null) => {
		try {
			models = await exportModels(
				getAccessToken(),
				models ? models.map((model: { id: string }) => model.id) : undefined
			);
		} catch (error: any) {
			toast.error(`${error?.detail ?? error}`);
			return;
		}
		let blob = new Blob([JSON.stringify(models)], {
			type: 'application/json'
		});
		saveAs(blob, `models-export-${Date.now()}.json`);
	};

	const exportModelHandler = async (model) => {
		try {
			[model] = await exportModels(getAccessToken(), [model.id]);
		} catch (error: any) {
			toast.error(`${error?.detail ?? error}`);
			return;
		}
		let blob = new Blob([JSON.stringify([model])], {
			type: 'application/json'
		});
		saveAs(blob, `${model.id}-${Date.now()}.json`);
	};

	const pinModelHandler = async (modelId) => {
		settings.set({
			...$settings,
			pinnedModels: $pinnedModels.includes(modelId)
				? $pinnedModels.filter((id) => id !== modelId)
				: [...$pinnedModels, modelId]
		});
		await updateUserSettings(getAccessToken(), { ui: { pinnedModels: $settings.pinnedModels } });
	};

	const fetchAllWorkspaceModels = async () => {
		// Fetch all workspace models across every page
		const allModels = [];
		let currentPage = 1;
		let fetchedTotal = 0;

		while (true) {
			const res = await getWorkspaceModels(
				getAccessToken(),
				query,
				filters.viewOption,
				filters.tags,
				null,
				null,
				currentPage,
				undefined,
				filters.owners,
				filters.permission
			);
			if (!res || !res.items || res.items.length === 0) break;
			allModels.push(...res.items);
			fetchedTotal = res.total;
			if (allModels.length >= fetchedTotal) break;
			currentPage++;
		}

		return allModels;
	};

	const enableAllHandler = async () => {
		const allModels = await fetchAllWorkspaceModels();
		const modelsToEnable = allModels.filter((m) => !(m.is_active ?? true));
		if (modelsToEnable.length === 0) return;
		// Optimistic UI update for current page
		(models ?? []).forEach((m) => (m.is_active = true));
		models = models;
		// Sync with server
		await Promise.all(modelsToEnable.map((model) => toggleModelById(getAccessToken(), model.id)));
		await getModelList();
	};

	const disableAllHandler = async () => {
		const allModels = await fetchAllWorkspaceModels();
		const modelsToDisable = allModels.filter((m) => m.is_active ?? true);
		if (modelsToDisable.length === 0) return;
		// Optimistic UI update for current page
		(models ?? []).forEach((m) => (m.is_active = false));
		models = models;
		// Sync with server
		await Promise.all(modelsToDisable.map((model) => toggleModelById(getAccessToken(), model.id)));
		await getModelList();
	};

	const showAllHandler = async () => {
		const allModels = await fetchAllWorkspaceModels();
		const modelsToShow = allModels.filter((m) => m?.meta?.hidden === true);
		if (modelsToShow.length === 0) return;
		// Optimistic UI update for current page
		(models ?? []).forEach((m) => {
			m.meta = { ...m.meta, hidden: false };
		});
		models = models;
		// Sync with server
		await Promise.all(
			modelsToShow.map((model) => {
				model.meta = { ...model.meta, hidden: false };
				return updateModelById(getAccessToken(), model.id, model);
			})
		);
		await getModelList();
		toast.success($i18n.t('All models are now visible'));
	};

	const hideAllHandler = async () => {
		const allModels = await fetchAllWorkspaceModels();
		const modelsToHide = allModels.filter((m) => !(m?.meta?.hidden ?? false));
		if (modelsToHide.length === 0) return;
		// Optimistic UI update for current page
		(models ?? []).forEach((m) => {
			m.meta = { ...m.meta, hidden: true };
		});
		models = models;
		// Sync with server
		await Promise.all(
			modelsToHide.map((model) => {
				model.meta = { ...model.meta, hidden: true };
				return updateModelById(getAccessToken(), model.id, model);
			})
		);
		await getModelList();
		toast.success($i18n.t('All models are now hidden'));
	};

	onMount(async () => {
		filters = { ...filters, viewOption: localStorage.workspaceViewOption ?? '' };
		page = 1;

		await tick();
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
			window.removeEventListener('focusin', onFocusIn);
			window.removeEventListener('keydown', onKeyDown);
			window.removeEventListener('keyup', onKeyUp);
			window.removeEventListener('blur', onBlur);
		};
	});
	import PageTitle from '$lib/components/common/PageTitle.svelte';
</script>

<WorkspaceAccessModal bind:this={accessModal} resourceType="models" onUpdated={getModelList} />

<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
<PageTitle title={$i18n.t('Models') + ' / ' + $WEBUI_NAME} />

<h1 class="sr-only">{$i18n.t('Models')}</h1>

{#if loaded && models !== null && total !== null}
	<ModelDeleteConfirmDialog
		bind:show={showModelDeleteConfirm}
		on:confirm={() => withListFocus(listElement, selectedModel, deleteModelHandler)}
	/>

	<input
		id="models-import-input"
		bind:this={modelsImportInputElement}
		bind:files={importFiles}
		type="file"
		accept=".json"
		hidden
		on:change={() => {
			console.log(importFiles);

			let reader = new FileReader();
			reader.onload = async (event) => {
				let savedModels = [];
				try {
					savedModels = JSON.parse(event.target.result);
					console.log(savedModels);
				} catch (e) {
					toast.error($i18n.t('Invalid JSON file'));
					return;
				}

				if (!Array.isArray(savedModels)) {
					toast.error($i18n.t('Invalid JSON file'));
					return;
				}
				try {
					await importModels(
						getAccessToken(),
						savedModels.map((model) => model.info ?? model)
					);
				} catch (error: any) {
					toast.error(`${error?.detail ?? error}`);
					return;
				}

				await _models.set(await getModels(getAccessToken()));

				page = 1;
				getModelList();
			};

			reader.readAsText(importFiles[0]);
		}}
	/>

	<div bind:this={listElement} class="space-y-0">
		<div class="flex h-8 flex-1 items-center w-full gap-2 pb-1">
			<div class="sr-only" aria-live="polite" aria-atomic="true">
				{#if hasFilters && total !== null}
					{total === 0
						? $i18n.t('No models found')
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
					aria-label={$i18n.t('Search Models')}
					placeholder={$i18n.t('Search Models')}
					maxlength="500"
					on:input={() => {
						searchController?.abort();
						clearTimeout(searchDebounceTimer);
						searchDebounceTimer = setTimeout(() => {
							page = 1;
							getModelList();
						}, 300);
					}}
				/>
				{#if query}
					<button
						type="button"
						class="flex size-4 shrink-0 items-center justify-center rounded-full hover:text-base-700 dark:hover:text-base-200"
						aria-label={$i18n.t('Clear search')}
						on:mousedown|preventDefault
						on:click={() => {
							query = '';
							page = 1;
							getModelList();
							searchInput?.focus();
						}}
					>
						<XMark className="size-3" strokeWidth="2" />
					</button>
				{/if}
			</label>

			<div class="flex shrink-0 items-center gap-1">
				<FilterMenu bind:this={filterMenu} sections={filterSections} />
				<Dropdown align="end">
					<button
						type="button"
						class="relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0"
						aria-label={$i18n.t('Actions')}
						title={$i18n.t('Actions')}
					>
						<EllipsisHorizontal className="size-3.5" />
					</button>

					<div slot="content">
						<DropdownMenu className="min-w-[10.625rem] shadow-sm">
							<button
								class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
								type="button"
								on:click={() => {
									enableAllHandler();
								}}
							>
								<CheckCircle className="size-3.5" />
								<div class="flex items-center">{$i18n.t('Enable All')}</div>
							</button>

							<button
								class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
								type="button"
								on:click={() => {
									disableAllHandler();
								}}
							>
								<Minus className="size-3.5" />
								<div class="flex items-center">{$i18n.t('Disable All')}</div>
							</button>

							<hr class="mx-1 my-0.5 border-base-100 dark:border-base-800" />

							<button
								class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
								type="button"
								on:click={() => {
									showAllHandler();
								}}
							>
								<Eye className="size-3.5" />
								<div class="flex items-center">{$i18n.t('Show All')}</div>
							</button>

							<button
								class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
								type="button"
								on:click={() => {
									hideAllHandler();
								}}
							>
								<EyeSlash className="size-3.5" />
								<div class="flex items-center">{$i18n.t('Hide All')}</div>
							</button>
						</DropdownMenu>
					</div>
				</Dropdown>
				<SplitCreateButton actions={createActions} />
			</div>
		</div>

		<FilterChips
			sections={filterSections}
			onOpen={() => filterMenu?.open()}
			onClear={() => filterMenu?.focus()}
		/>

		{#if models !== null}
			{#if (models ?? []).length !== 0}
				<!-- Previous labels retained for i18n extraction: {$i18n.t('Sort by')} -->
				<div class="@container" id="model-list">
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
						{#each models as model (model.id)}
							{@const localizedModelName = resolveLocalizedModelName(model, $i18n.language)}
							<div
								class="grid grid-cols-[minmax(0,1fr)_9rem_8rem_9.5rem] items-center gap-x-4 px-2 @max-[48rem]:grid-cols-[minmax(0,1fr)_7rem_9.5rem] @max-[48rem]:gap-x-3 @max-[36rem]:grid-cols-[minmax(0,1fr)_auto] @max-[36rem]:gap-x-2 min-h-12 rounded-lg py-1.5 hover:bg-base-1000/[0.03] dark:hover:bg-base-0/[0.03] group text-start {model.write_access
									? 'cursor-pointer'
									: ''} {model?.meta?.hidden ? 'opacity-50 dark:opacity-50' : ''}"
								id="model-item-{model.id}"
								role="presentation"
								on:click={(e) => {
									if (shouldIgnoreRowClick(e.target)) return;
									openModel(model);
								}}
							>
								<div class="flex min-w-0 items-center gap-2">
									<div class="shrink-0 self-center">
										<div
											class="{model.is_active ? '' : 'opacity-50 dark:opacity-50'} bg-transparent"
										>
											<img
												src={`${WEBUI_API_BASE_URL}/models/model/profile/image?id=${model.id}&lang=${$i18n.language}&v=${model.updated_at}`}
												alt=""
												class="size-7 rounded-lg object-cover"
												loading="lazy"
												decoding="async"
												on:error={(e) => {
													// LICENSE covers this Open WebUI fallback logo.
													// Do not alter, remove, obscure, or replace it except as LICENSE permits:
													// https://docs.openwebui.com/license.
													if (!e.target.src.endsWith('/favicon.png')) e.target.src = '/favicon.png';
												}}
											/>
										</div>
									</div>
									<div class="flex min-w-0 flex-1 items-center gap-1 overflow-hidden">
										<div class="flex min-w-0 flex-1 flex-col overflow-hidden">
											<div class="flex min-w-0 items-center gap-2 overflow-hidden">
												<div class="flex min-w-0 flex-1 items-center gap-1 overflow-hidden">
													<Tooltip content={model.id} className="min-w-0" placement="top-start">
														{#if model.write_access}
															<a
																href={`/workspace/models/edit?id=${encodeURIComponent(model.id)}`}
																class="focus-ring block truncate rounded text-[0.8125rem] leading-5 text-base-800 group-hover:underline focus-visible:underline dark:text-base-200"
																>{localizedModelName}</a
															>
														{:else}
															<span
																class="block truncate text-[0.8125rem] leading-5 text-base-800 dark:text-base-200"
																>{localizedModelName}</span
															>
														{/if}
													</Tooltip>
													{#if !model.write_access}
														<Badge type="subtle" content={$i18n.t('Read Only')} />
													{/if}

													<Tooltip
														content={$i18n.t('Try in chat')}
														className="-ms-0.5 h-5 w-4 shrink-0"
														tippyOptions={{ trigger: 'mouseenter focusin' }}
													>
														<a
															href={`/?model=${encodeURIComponent(model.id)}`}
															aria-label={`${$i18n.t('Try in chat')}: ${localizedModelName}`}
															class="focus-ring flex h-5 w-4 items-center justify-center rounded text-base-400 hover:text-base-700 dark:text-base-500 dark:hover:text-base-200"
															><ArrowRight className="size-3 -rotate-45" strokeWidth="2" /></a
														>
													</Tooltip>
												</div>
											</div>

											<div class="mt-0.5 min-w-0">
												<Tooltip
													content={(
														resolveLocalizedModelDescription(model, $i18n.language) ?? ''
													).trim() || $i18n.t('No description')}
													className="min-w-0"
													placement="top-start"
												>
													<div class="truncate text-xs leading-4 text-base-500 dark:text-base-400">
														{(
															resolveLocalizedModelDescription(model, $i18n.language) ?? ''
														).trim() || $i18n.t('No description')}
													</div>
												</Tooltip>
											</div>
										</div>
									</div>
								</div>

								<div class="@max-[48rem]:hidden min-w-0 text-xs text-base-600 dark:text-base-400">
									<ProfilePreview
										user={model?.user ?? null}
										side="bottom"
										className="w-full min-w-0"
									>
										<span class="flex w-full min-w-0 items-center gap-2">
											<ProfileImage
												src={model?.user?.id
													? `/api/v1/users/${model.user.id}/profile/image`
													: '/user.png'}
												className="size-5 shrink-0 rounded-full!"
											/>
											<span class="min-w-0 truncate">
												{capitalizeFirstLetter(
													model?.user?.name ?? model?.user?.email ?? $i18n.t('Deleted User')
												)}
											</span>
										</span>
									</ProfilePreview>
								</div>
								<Tooltip
									content={dayjs(model.updated_at * 1000)
										.locale($i18n.language)
										.format('LLLL')}
									className="@max-[36rem]:hidden min-w-0"
								>
									<span class="text-xs leading-5 text-base-500 dark:text-base-400"
										>{dayjs(model.updated_at * 1000)
											.locale($i18n.language)
											.fromNow()}</span
									>
								</Tooltip>
								<div class="flex min-w-0 items-center justify-end gap-1.5">
									<div class="flex shrink-0 flex-row items-center gap-1.5 self-center">
										{#if shiftKey && model.write_access}
											<Tooltip content={model?.meta?.hidden ? $i18n.t('Show') : $i18n.t('Hide')}>
												<button
													class="flex size-6 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
													type="button"
													aria-label={model?.meta?.hidden ? $i18n.t('Show') : $i18n.t('Hide')}
													on:click={(e) => {
														e.preventDefault();
														e.stopPropagation();
														hideModelHandler(model);
													}}
												>
													{#if model?.meta?.hidden}
														<EyeSlash className="size-4" />
													{:else}
														<Eye className="size-4" />
													{/if}
												</button>
											</Tooltip>

											<Tooltip content={$i18n.t('Delete')}>
												<button
													class="flex size-6 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
													type="button"
													aria-label={$i18n.t('Delete')}
													on:click={(e) => {
														e.preventDefault();
														e.stopPropagation();
														confirmDeleteModel(model);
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
													resource={{ resource_type: 'model', resource_id: model.id }}
												/>
												<ModelMenu
													onComment={(request) => (comments = request)}
													accessHandler={$user?.permissions?.sharing?.models ||
													$user?.role === 'admin'
														? () => accessModal.open(model.id)
														: null}
													user={$user}
													{model}
													writeAccess={model.write_access}
													editHandler={() => {
														goto(`/workspace/models/edit?id=${encodeURIComponent(model.id)}`);
													}}
													shareHandler={() => {
														shareModelHandler(model);
													}}
													cloneHandler={() => {
														cloneModelHandler(model);
													}}
													exportHandler={() => {
														exportModelHandler(model);
													}}
													hideHandler={() => {
														hideModelHandler(model);
													}}
													pinModelHandler={() => {
														pinModelHandler(model.id);
													}}
													copyLinkHandler={() => {
														copyLinkHandler(model);
													}}
													deleteHandler={() => {
														confirmDeleteModel(model);
													}}
													onClose={() => {}}
												>
													<div
														class="flex size-6 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
													>
														<EllipsisHorizontal className="size-4" />
													</div>
												</ModelMenu>

												{#if model.write_access}
													<Tooltip
														content={updatingModels[model.id]
															? $i18n.t('Saving...')
															: model.is_active
																? $i18n.t('Enabled')
																: $i18n.t('Disabled')}
													>
														<Switch
															bind:state={model.is_active}
															disabled={updatingModels[model.id] ?? false}
															ariaLabel={`${$i18n.t('Enabled')}: ${localizedModelName}`}
															on:change={() => toggleModelHandler(model)}
														/>
													</Tooltip>
												{:else}
													<Switch
														state={model.is_active}
														disabled
														tooltip={$i18n.t('Read Only')}
														ariaLabel={`${$i18n.t('Enabled')}: ${localizedModelName}`}
													/>
												{/if}
											</div>
										{/if}
									</div>
								</div>
							</div>
						{/each}
					</div>
				</div>

				{#if total > 30}
					<Pagination bind:page count={total} perPage={30} />
				{/if}
			{:else}
				<div class="flex w-full flex-col items-center justify-center py-16 pb-24">
					<div class="max-w-sm text-center text-base-900 dark:text-base-100">
						<div class="mb-1.5 text-sm">
							{hasFilters ? $i18n.t('No models found') : $i18n.t('No models yet')}
						</div>
						<div class="text-center text-xs leading-5 text-base-500">
							{hasFilters
								? $i18n.t('Try adjusting your search or filter to find what you are looking for.')
								: $i18n.t('Items you create or that are shared with you will appear here.')}
						</div>
					</div>
				</div>
			{/if}
		{:else}
			<div class="w-full h-full flex justify-center items-center py-10">
				<Spinner className="size-4" />
			</div>
		{/if}
	</div>

	{#if $config?.features.enable_community_sharing}
		<CommunityDiscover
			href="https://openwebui.com/search?type=model"
			title={$i18n.t('Discover a model')}
			description={$i18n.t('Discover, download, and explore model presets')}
		/>
	{/if}
{:else}
	<div class="w-full h-full flex justify-center items-center">
		<Spinner className="size-5" />
	</div>
{/if}
