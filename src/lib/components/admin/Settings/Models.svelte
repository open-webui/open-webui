<script lang="ts">
	import Comments from '$lib/components/comments/Comments.svelte';
	import type { CommentsRequest } from '$lib/components/comments/CommentsPanel.svelte';
	let comments: CommentsRequest | null = null;
	import { marked } from 'marked';
	import Sortable from 'sortablejs';
	import fileSaver from 'file-saver';
	const { saveAs } = fileSaver;

	import { onMount, onDestroy, getContext, tick } from 'svelte';
	const i18n: any = getContext('i18n');

	import {
		config,
		models as _models,
		pinnedModels,
		settings,
		showSettings,
		user
	} from '$lib/stores';
	import {
		createNewModel,
		deleteAllModels,
		deleteModelById,
		getAllModels,
		getModelById,
		exportModels,
		toggleModelById,
		updateModelById,
		updateModelAccessGrants,
		importModels
	} from '$lib/apis/models';
	import { copyToClipboard } from '$lib/utils';
	import { updateUserSettings } from '$lib/apis/users';

	import { getBackendConfig, getModels } from '$lib/apis';
	import {
		getConnectionsConfig,
		getModelsConfig,
		setConnectionsConfig,
		setModelsConfig
	} from '$lib/apis/configs';
	import ArrowPath from '$lib/components/icons/ArrowPath.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import AdminSettingRow from './AdminSettingRow.svelte';
	import Search from '$lib/components/icons/Search.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import FilterMenu from '$lib/components/workspace/common/FilterMenu.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';

	import ModelEditor from '$lib/components/workspace/Models/ModelEditor.svelte';
	import { toast } from 'svelte-sonner';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import ManageModelsModal from './Models/ManageModelsModal.svelte';
	import ModelDefaultsPanel from './Models/ModelDefaultsPanel.svelte';
	import RouterModelsPanel from './Models/RouterModelsPanel.svelte';
	import ModelMenu from '$lib/components/admin/Settings/Models/ModelMenu.svelte';
	import EllipsisHorizontal from '$lib/components/icons/EllipsisHorizontal.svelte';
	import EyeSlash from '$lib/components/icons/EyeSlash.svelte';
	import Eye from '$lib/components/icons/Eye.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import CheckCircle from '$lib/components/icons/CheckCircle.svelte';
	import GarbageBin from '$lib/components/icons/GarbageBin.svelte';
	import Minus from '$lib/components/icons/Minus.svelte';
	import DocumentArrowUp from '$lib/components/icons/DocumentArrowUp.svelte';
	import Download from '$lib/components/icons/Download.svelte';
	import EllipsisVertical from '$lib/components/icons/EllipsisVertical.svelte';
	import Wrench from '$lib/components/icons/Wrench.svelte';
	import Pin from '$lib/components/icons/Pin.svelte';
	import PinSlash from '$lib/components/icons/PinSlash.svelte';
	import GlobeAlt from '$lib/components/icons/GlobeAlt.svelte';
	import LockClosed from '$lib/components/icons/LockClosed.svelte';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import { goto } from '$app/navigation';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import { isMachine } from '$lib/utils/machines';

	type ModelListItem = { id: string; name?: string; owned_by?: string };

	let shiftKey = false;

	export let tabState: Record<string, unknown> | null = null;

	let modelsImportInProgress = false;
	let importFiles;
	let modelsImportInputElement: HTMLInputElement;
	let modelListElement: HTMLDivElement;
	let sortable = null;

	let models = null;
	let modelsConfig = null;
	let modelOrderList: string[] = [];
	let defaultModelIds: string[] = [];
	let defaultPinnedModelIds: string[] = [];
	let defaultModelIdSet = new Set<string>();
	let defaultPinnedModelIdSet = new Set<string>();

	let savedModels: ModelListItem[] = [];
	let allModels: ModelListItem[] = [];
	let availableModelIds = new Set<string>();

	let filteredModels = [];
	let selectedModelId: string | null = null;

	let showManageModal = false;
	let showResetModal = false;
	let showDeleteModal = false;
	let modelToDelete: ModelListItem | null = null;
	let savingModelOrder = false;
	let savingModelsSettings = false;
	let modelOrderDirty = false;
	let modelDefaultsPanel = null;
	let modelDefaultsDirty = false;

	let tags: string[] = [];
	// One pick per section, '' being "All".
	let filters: Record<string, string> = {};

	let hoveredModelId: string | null = null;
	let selectedModelIds = new Set<string>();
	let selectionAnchor: string | null = null;
	let selectionBusy = false;

	$: if (typeof tabState?.id === 'string' && tabState.id) {
		selectedModelId = tabState.id;
		tabState = null;
	}

	const isPublicModel = (model) => {
		return (model?.access_grants ?? []).some(
			(g) => g.principal_type === 'user' && g.principal_id === '*' && g.permission === 'read'
		);
	};

	const isSharedModel = (model) => (model?.access_grants ?? []).length > 0 && !isPublicModel(model);

	const isPresetModel = (model: any) =>
		!!(model?.preset || model?.base_model_id || model?.info?.base_model_id);
	const canResetModel = (model: ModelListItem | null) =>
		!!model && !isPresetModel(model) && availableModelIds.has(model.id);
	const modelTags = (model: any): string[] =>
		(model?.meta?.tags ?? [])
			.map((tag) => (typeof tag === 'string' ? tag : tag?.name))
			.filter(Boolean);

	const modelAccessLabel = (model) => {
		if (isPublicModel(model)) {
			return $i18n.t('Public');
		}
		if (isSharedModel(model)) {
			return $i18n.t('Shared');
		}
		return $i18n.t('Private');
	};

	const modelAccessClass = (model) => {
		if (isPublicModel(model)) {
			return 'text-[#4f7a5a] dark:text-[#8db395]';
		}
		if (isSharedModel(model)) {
			return 'text-[#4f6f93] dark:text-[#8ba6c6]';
		}
		return 'text-base-500 dark:text-base-400';
	};

	$: defaultModelIdSet = new Set(defaultModelIds);
	$: defaultPinnedModelIdSet = new Set(defaultPinnedModelIds);

	$: modelTests = {
		source: {
			base: (m) => !isPresetModel(m) && m?.owned_by !== 'router',
			workspace: (m) => isPresetModel(m),
			router: (m) => m?.owned_by === 'router'
		},
		availability: {
			available: (m) => availableModelIds.has(m.id) || isPresetModel(m),
			unavailable: (m) => !availableModelIds.has(m.id) && !isPresetModel(m)
		},
		status: {
			enabled: (m) => m?.is_active ?? true,
			disabled: (m) => !(m?.is_active ?? true)
		},
		visibility: {
			visible: (m) => !(m?.meta?.hidden ?? false),
			hidden: (m) => m?.meta?.hidden === true
		},
		access: {
			public: (m) => isPublicModel(m),
			private: (m) => !isPublicModel(m)
		},
		defaults: {
			selected: (m) => defaultModelIdSet.has(m.id),
			pinned: (m) => defaultPinnedModelIdSet.has(m.id)
		},
		tag: Object.fromEntries(tags.map((tag) => [tag, (m) => modelTags(m).includes(tag)]))
	};

	// Leaving one section out gives its counts: what picking each of its items would show.
	$: matchesFilters = (m, skip = '') =>
		(searchValue === '' ||
			m.name.toLowerCase().includes(searchValue.toLowerCase()) ||
			m.id.toLowerCase().includes(searchValue.toLowerCase())) &&
		Object.entries(filters).every(
			([key, value]) => key === skip || !value || modelTests[key][value](m)
		);

	const setFilter = (key: string, value: string) => (filters = { ...filters, [key]: value });

	$: filterSection = (key: string, label: string, items: { value: string; label: string }[]) => {
		const pool = (models ?? []).filter((m) => matchesFilters(m, key));
		return {
			label,
			value: filters[key] ?? '',
			items: [{ value: '', label: $i18n.t('All') }, ...items].map((item) => ({
				...item,
				count: item.value ? pool.filter((m) => modelTests[key][item.value](m)).length : pool.length
			})),
			onChange: (value: string) => setFilter(key, value)
		};
	};

	$: if (models) {
		const modelOrder = new Map(modelOrderList.map((id, idx) => [id, idx]));

		filteredModels = models
			.filter((m) => matchesFilters(m))
			.sort((a, b) => {
				const orderA = modelOrder.get(a.id) ?? Number.MAX_SAFE_INTEGER;
				const orderB = modelOrder.get(b.id) ?? Number.MAX_SAFE_INTEGER;

				if (orderA !== orderB) {
					return orderA - orderB;
				}

				return (a?.name ?? a?.id ?? '').localeCompare(b?.name ?? b?.id ?? '');
			});
	}

	let searchValue = '';
	let searchInput: HTMLInputElement;

	const setModelsActive = async (list, active: boolean) => {
		const changed = list.filter((m) => (m.is_active ?? true) !== active);
		// Optimistic UI update
		changed.forEach((m) => (m.is_active = active));
		models = models;
		// Sync with server
		await Promise.all(
			changed.map((model) => upsertModelHandler(model, { is_active: active }, false))
		);

		await tick();
		await init();
	};

	const setModelsHidden = async (list, hidden: boolean) => {
		const changed = list.filter((m) => (m?.meta?.hidden ?? false) !== hidden);
		// Optimistic UI update
		changed.forEach((m) => {
			m.meta = { ...m.meta, hidden };
		});
		models = models;
		// Sync with server
		await Promise.all(
			changed.map((model) => upsertModelHandler(model, { meta: { ...model.meta, hidden } }, false))
		);

		await tick();
		await init();
	};

	// Private drops every grant, as the one-model toggle does.
	const setModelsPublic = async (list, makePublic: boolean) => {
		await Promise.all(
			list
				.filter((m) => isPublicModel(m) !== makePublic)
				.map((m) =>
					updateModelAccessGrants(
						localStorage.token,
						m.id,
						m.name,
						makePublic
							? [
									...(m?.access_grants ?? []),
									{ principal_type: 'user', principal_id: '*', permission: 'read' }
								]
							: []
					).catch(() => null)
				)
		);

		await init();
	};

	const selectModel = (id: string, shift = false) => {
		if (selectionBusy) return;
		const visible = [...new Set(filteredModels.map((m) => m.id))];
		const index = visible.indexOf(id);
		if (index < 0) return;
		const next = new Set([...selectedModelIds].filter((id) => visible.includes(id)));
		const remove = next.has(id);
		const start = selectionAnchor === null ? -1 : visible.indexOf(selectionAnchor);
		if (shift && !remove && start >= 0) {
			for (const id of visible.slice(Math.min(start, index), Math.max(start, index) + 1)) {
				next.add(id);
			}
		} else if (remove) {
			next.delete(id);
		} else {
			next.add(id);
		}
		if (!shift || start < 0) selectionAnchor = id;
		selectedModelIds = next;
	};

	const clearSelection = () => {
		if (selectionBusy) return;
		selectedModelIds = new Set();
		selectionAnchor = null;
	};

	const applyToSelected = async (action: (list) => Promise<void>) => {
		if (selectionBusy) return;
		selectionBusy = true;
		try {
			await action((models ?? []).filter((m) => selectedModelIds.has(m.id)));
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			selectionBusy = false;
		}
	};

	const downloadModels = async (models) => {
		try {
			const exported = [];
			for (const model of models) exported.push(await getPortableModel(model));
			models = exported;
		} catch (error: any) {
			toast.error(`${error?.detail ?? error}`);
			return;
		}
		let blob = new Blob([JSON.stringify(models)], {
			type: 'application/json'
		});
		saveAs(blob, `models-export-${Date.now()}.json`);
	};

	const init = async () => {
		models = null;

		[modelsConfig, savedModels, allModels] = await Promise.all([
			getModelsConfig(localStorage.token),
			getAllModels(localStorage.token),
			getModels(localStorage.token)
		]);
		_models.set(allModels);

		modelOrderList = modelsConfig?.MODEL_ORDER_LIST ?? [];
		defaultModelIds = (modelsConfig?.DEFAULT_MODELS ?? '').split(',').filter((id) => id);
		defaultPinnedModelIds = (modelsConfig?.DEFAULT_PINNED_MODELS ?? '')
			.split(',')
			.filter((id) => id);

		savedModels = savedModels.filter((model: ModelListItem) => !model.id.startsWith('agent:'));
		tags = [...new Set(savedModels.flatMap(modelTags))].sort();
		if (filters.tag && !tags.includes(filters.tag)) {
			filters = { ...filters, tag: '' };
		}

		allModels = allModels.filter((model: ModelListItem) => !isMachine(model.owned_by));

		// run after /api/models to reuse its cached provider response
		const providerModels = await getModels(localStorage.token, true);
		const allModelIds = new Set<string>(allModels.map((model: ModelListItem) => model.id));
		allModels = [
			...allModels,
			...providerModels.filter((model: ModelListItem) => !allModelIds.has(model.id))
		];
		availableModelIds = new Set(allModels.map((model) => model.id));
		allModels.push(...savedModels.filter((model) => !availableModelIds.has(model.id)));

		models = allModels.map((m: ModelListItem) => {
			const savedModel = savedModels.find((model: ModelListItem) => model.id === m.id);

			if (savedModel) {
				return {
					...m,
					...savedModel
				};
			} else {
				return {
					...m,
					id: m.id,
					name: m.name,

					is_active: true
				};
			}
		});

		modelOrderList = [
			...modelOrderList.filter((id) => models.some((model) => model.id === id)),
			...models
				.map((model: ModelListItem) => model.id)
				.filter((id) => !modelOrderList.includes(id))
				.sort((a, b) => a.localeCompare(b))
		];
		modelOrderDirty = false;
	};

	const saveModelOrder = async (orderedModelIds: string[]) => {
		savingModelOrder = true;

		const res = await setModelsConfig(localStorage.token, {
			DEFAULT_MODELS: defaultModelIds.join(','),
			DEFAULT_PINNED_MODELS: defaultPinnedModelIds.join(','),
			MODEL_ORDER_LIST: orderedModelIds,
			DEFAULT_MODEL_METADATA: modelsConfig?.DEFAULT_MODEL_METADATA ?? null,
			DEFAULT_MODEL_PARAMS: modelsConfig?.DEFAULT_MODEL_PARAMS ?? null
		}).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			modelsConfig = res;
			modelOrderDirty = false;
			toast.success($i18n.t('Model order saved successfully'));
			_models.set(await getModels(localStorage.token));
		}

		savingModelOrder = false;
	};

	const saveModelsSettings = async () => {
		savingModelsSettings = true;

		if (modelOrderDirty) {
			await saveModelOrder(modelOrderList);
		}

		if (modelDefaultsDirty) {
			await modelDefaultsPanel?.save();
		}

		savingModelsSettings = false;
	};

	const saveModelDefaults = async (
		nextDefaultModelIds: string[],
		nextDefaultPinnedModelIds: string[],
		successMessage: string
	) => {
		const previousDefaultModelIds = defaultModelIds;
		const previousDefaultPinnedModelIds = defaultPinnedModelIds;

		defaultModelIds = nextDefaultModelIds;
		defaultPinnedModelIds = nextDefaultPinnedModelIds;

		const res = await setModelsConfig(localStorage.token, {
			DEFAULT_MODELS: nextDefaultModelIds.join(','),
			DEFAULT_PINNED_MODELS: nextDefaultPinnedModelIds.join(','),
			MODEL_ORDER_LIST: modelsConfig?.MODEL_ORDER_LIST ?? [],
			DEFAULT_MODEL_METADATA: modelsConfig?.DEFAULT_MODEL_METADATA ?? null,
			DEFAULT_MODEL_PARAMS: modelsConfig?.DEFAULT_MODEL_PARAMS ?? null
		}).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			modelsConfig = res;
			toast.success(successMessage);
		} else {
			defaultModelIds = previousDefaultModelIds;
			defaultPinnedModelIds = previousDefaultPinnedModelIds;
		}
	};

	const toggleDefaultModelHandler = async (model) => {
		const isSelected = defaultModelIdSet.has(model.id);
		const nextDefaultModelIds = isSelected
			? defaultModelIds.filter((id) => id !== model.id)
			: [...new Set([...defaultModelIds, model.id])];

		await saveModelDefaults(
			nextDefaultModelIds,
			defaultPinnedModelIds,
			isSelected
				? $i18n.t('Model removed from selected models')
				: $i18n.t('Model added to selected models')
		);
	};

	const toggleDefaultPinnedModelHandler = async (model) => {
		const isPinned = defaultPinnedModelIdSet.has(model.id);
		const nextDefaultPinnedModelIds = isPinned
			? defaultPinnedModelIds.filter((id) => id !== model.id)
			: [...new Set([...defaultPinnedModelIds, model.id])];

		await saveModelDefaults(
			defaultModelIds,
			nextDefaultPinnedModelIds,
			isPinned
				? $i18n.t('Model removed from pinned models')
				: $i18n.t('Model added to pinned models')
		);
	};

	const positionChangeHandler = async (event) => {
		const { oldIndex, newIndex, item } = event;

		if (oldIndex === undefined || newIndex === undefined || oldIndex === newIndex) {
			return;
		}

		const parent = item.parentNode;
		const target = parent.children[oldIndex < newIndex ? oldIndex : oldIndex + 1];
		parent.insertBefore(item, target);

		// Anchor on the visible neighbor so filtered-out models keep their place
		const movedModelId = filteredModels[oldIndex].id;
		const anchorModelId = filteredModels[newIndex].id;
		const reorderedIds = modelOrderList.filter((id) => id !== movedModelId);
		const anchorIndex = reorderedIds.indexOf(anchorModelId);
		reorderedIds.splice(oldIndex < newIndex ? anchorIndex + 1 : anchorIndex, 0, movedModelId);

		modelOrderList = reorderedIds;
		modelOrderDirty = true;
	};

	const initSortable = () => {
		if (sortable) {
			sortable.destroy();
			sortable = null;
		}

		if (modelListElement && filteredModels.length > 0) {
			sortable = new Sortable(modelListElement, {
				animation: 150,
				handle: '.model-item-handle',
				onUpdate: positionChangeHandler
			});
		}
	};

	$: if (modelListElement && filteredModels) {
		tick().then(() => {
			initSortable();
		});
	}

	const upsertModelHandler = async (model, overrides = {}, showToast = true) => {
		model = { ...model, ...(isPresetModel(model) ? {} : { base_model_id: null }), ...overrides };

		if (savedModels.find((m: ModelListItem) => m.id === model.id) || isPresetModel(model)) {
			const res = await updateModelById(localStorage.token, model.id, {
				...savedModels.find((m: ModelListItem) => m.id === model.id),
				...model
			}).catch((error) => {
				return null;
			});

			if (res && showToast) {
				toast.success($i18n.t('Model updated successfully'));
			}
			return !!res;
		} else {
			const res = await createNewModel(localStorage.token, {
				meta: {},
				id: model.id,
				name: model.name,
				base_model_id: null,
				params: {},
				access_grants: [],
				...model
			}).catch((error) => {
				return null;
			});

			if (res) {
				savedModels = [...savedModels, res];
			}

			if (res && showToast) {
				toast.success($i18n.t('Model updated successfully'));
				await init().catch((error) => toast.error(`${error}`));
			}
			return !!res;
		}
	};

	const toggleModelHandler = async (model) => {
		if (!savedModels.find((m: ModelListItem) => m.id === model.id) && !isPresetModel(model)) {
			const res = await createNewModel(localStorage.token, {
				id: model.id,
				name: model.name,
				base_model_id: null,
				meta: {},
				params: {},
				access_grants: [],
				is_active: model.is_active
			}).catch((error) => {
				return null;
			});

			if (res) {
				savedModels = [...savedModels, res];
			}
		} else {
			await toggleModelById(localStorage.token, model.id);
		}

		// await init();
		_models.set(await getModels(localStorage.token));
	};

	const deleteModelHandler = async (model: ModelListItem) => {
		try {
			// Read fresh records: visibility and access changes can create saved settings.
			const savedModels = await getAllModels(localStorage.token);
			if (savedModels.some((savedModel: ModelListItem) => savedModel.id === model.id)) {
				const res = await deleteModelById(localStorage.token, model.id);
				if (!res) {
					toast.error($i18n.t('Failed to delete model'));
					return;
				}
			}

			toast.success(
				canResetModel(model)
					? $i18n.t('Model reset successfully')
					: $i18n.t('Deleted {{name}}', { name: model.name })
			);
			await init();
		} catch (error: any) {
			toast.error(`${error?.detail ?? error}`);
		}
	};

	const hideModelHandler = async (model) => {
		const updatedModel = {
			...model,
			meta: {
				...model.meta,
				hidden: !(model?.meta?.hidden ?? false)
			}
		};

		await upsertModelHandler(updatedModel, { meta: updatedModel.meta }, false);
		models = models.map((model) => (model.id === updatedModel.id ? updatedModel : model));
		_models.set(await getModels(localStorage.token));

		toast.success(
			updatedModel.meta.hidden
				? $i18n.t(`Model {{name}} is now hidden`, {
						name: updatedModel.id
					})
				: $i18n.t(`Model {{name}} is now visible`, {
						name: updatedModel.id
					})
		);
	};

	const toggleModelPrivacyHandler = async (model) => {
		const nextAccessGrants = isPublicModel(model)
			? []
			: [
					...(model?.access_grants ?? []),
					{
						principal_type: 'user',
						principal_id: '*',
						permission: 'read'
					}
				];

		const res = await updateModelAccessGrants(
			localStorage.token,
			model.id,
			model.name,
			nextAccessGrants
		).catch(() => null);

		if (res) {
			if (!savedModels.find((m: ModelListItem) => m.id === model.id)) {
				savedModels = [...savedModels, res];
			}
			models = models.map((m) =>
				m.id === model.id ? { ...m, access_grants: res.access_grants ?? nextAccessGrants } : m
			);
			_models.set(await getModels(localStorage.token));
			toast.success(
				isPublicModel({ access_grants: nextAccessGrants })
					? $i18n.t('Model is now public')
					: $i18n.t('Model is now private')
			);
		}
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

	const getFullModel = async (model: any) =>
		savedModels.some((savedModel) => savedModel.id === model.id) || isPresetModel(model)
			? ((await getModelById(localStorage.token, model.id).catch(() => null)) ?? model)
			: model;

	const getPortableModel = async (model: any) =>
		isPresetModel(model)
			? (await exportModels(localStorage.token, [model.id]))[0]
			: getFullModel(model);

	let routerModelsPanel: RouterModelsPanel;

	const openModelHandler = async (model: any) => {
		if (model?.owned_by === 'router') {
			await routerModelsPanel?.openModel(model.id);
			return;
		}

		if (isPresetModel(model)) {
			await goto(`/workspace/models/edit?id=${encodeURIComponent(model.id)}`);
			showSettings.set(false);
			return;
		}

		selectedModelId = model.id;
	};

	const cloneHandler = async (model) => {
		model = await getFullModel(model);
		sessionStorage.model = JSON.stringify({
			...model,
			...(isPresetModel(model) ? {} : { base_model_id: model.id }),
			id: `${model.id}-clone`,
			name: `${model.name} (Clone)`
		});
		await goto('/workspace/models/create');
		showSettings.set(false);
	};

	const exportModelHandler = async (model) => {
		try {
			model = await getPortableModel(model);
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
		await updateUserSettings(localStorage.token, { ui: { pinnedModels: $settings.pinnedModels } });
	};

	// Cached base model list, saved on its own like it was on the Connections page.
	let connectionsConfig: any = null;
	let modelListRefreshing = false;
	let showAdvanced = false;

	const updateConnectionsHandler = async () => {
		const res = await setConnectionsConfig(localStorage.token, connectionsConfig).catch((error) => {
			toast.error(`${error}`);
		});

		if (res) {
			toast.success($i18n.t('Connections settings updated'));
			_models.set(await getModels(localStorage.token, false, true));
			await config.set(await getBackendConfig());
		}
	};

	const refreshModelListHandler = async () => {
		modelListRefreshing = true;

		try {
			_models.set(await getModels(localStorage.token, false, true));
			toast.success($i18n.t('Model list refreshed'));
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			modelListRefreshing = false;
		}
	};

	onMount(async () => {
		if ($user?.role === 'admin') {
			getConnectionsConfig(localStorage.token)
				.then((res) => (connectionsConfig = res))
				.catch((error) => console.error(error));
		}
		await init();

		const onKeyDown = (event) => {
			if (event.key === 'Shift') {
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

		window.addEventListener('keydown', onKeyDown);
		window.addEventListener('keyup', onKeyUp);
		window.addEventListener('blur', onBlur);

		return () => {
			window.removeEventListener('keydown', onKeyDown);
			window.removeEventListener('keyup', onKeyUp);
			window.removeEventListener('blur', onBlur);
		};
	});

	onDestroy(() => {
		if (sortable) {
			sortable.destroy();
		}
	});
</script>

<!-- Capture, so Escape clears the selection before the settings modal closes on it. -->
<svelte:window
	on:keydown|capture={(event) => {
		if (
			event.key === 'Escape' &&
			!event.isComposing &&
			selectedModelIds.size > 0 &&
			!(
				event.target instanceof Element &&
				event.target.closest('[role="menu"], [role="listbox"], [data-dropdown]')
			) &&
			[...document.getElementsByClassName('modal')].at(-1)?.contains(modelListElement)
		) {
			event.preventDefault();
			event.stopPropagation();
			clearSelection();
		}
	}}
/>

<ConfirmDialog
	title={canResetModel(modelToDelete) ? $i18n.t('Reset') : $i18n.t('Delete')}
	message={canResetModel(modelToDelete)
		? $i18n.t(
				'This will reset the saved settings for this base model to their defaults. The model will remain available.'
			)
		: $i18n.t('Are you sure you want to delete **{{modelName}}**?', {
				modelName: modelToDelete?.name
			})}
	confirmLabel={canResetModel(modelToDelete) ? $i18n.t('Reset') : $i18n.t('Delete')}
	bind:show={showDeleteModal}
	onConfirm={async () => {
		if (modelToDelete) await deleteModelHandler(modelToDelete);
	}}
/>

<ConfirmDialog
	title={$i18n.t('Reset All Models')}
	message={$i18n.t('This will delete all models including custom models and cannot be undone.')}
	bind:show={showResetModal}
	onConfirm={async () => {
		const res = await deleteAllModels(localStorage.token);
		if (res) {
			toast.success($i18n.t('All models deleted successfully'));
			await init();
		}
	}}
/>

<ManageModelsModal bind:show={showManageModal} />

{#if models !== null}
	{#if selectedModelId === null}
		<div class="flex h-full min-h-0 flex-col text-sm">
			{#if $user?.role === 'admin'}
				<input
					id="models-import-input"
					bind:this={modelsImportInputElement}
					bind:files={importFiles}
					type="file"
					accept=".json"
					hidden
					on:change={() => {
						if (importFiles.length > 0) {
							const reader = new FileReader();
							reader.onload = async (event) => {
								modelsImportInProgress = true;

								try {
									const models = JSON.parse(String(event.target.result));
									const res = await importModels(localStorage.token, models);

									if (res) {
										toast.success($i18n.t('Models imported successfully'));
										await init();
									} else {
										toast.error($i18n.t('Failed to import models'));
									}
								} catch (e) {
									toast.error(e?.detail ?? $i18n.t('Invalid JSON file'));
									console.error(e);
								}

								modelsImportInProgress = false;
							};
							reader.readAsText(importFiles[0]);
						}
					}}
				/>
			{/if}

			<div class="flex min-h-0 flex-1 flex-col space-y-1">
				<div class="flex shrink-0 items-center w-full gap-2">
					<div class="flex min-w-0 flex-1 items-center gap-1.5">
						<Search className="size-3.5 shrink-0 text-base-400 dark:text-base-600" />
						<div class="sr-only" aria-live="polite" aria-atomic="true">
							{#if searchValue !== '' || Object.values(filters).some(Boolean)}
								{filteredModels.length === 0
									? $i18n.t('No models found')
									: filteredModels.length === 1
										? $i18n.t('1 item')
										: $i18n.t('{{count}} items', { count: filteredModels.length })}
							{/if}
						</div>
						<input
							bind:this={searchInput}
							data-settings-search
							class="min-w-0 flex-1 bg-transparent py-0.5 text-xs text-base-700 outline-hidden placeholder:text-base-300 dark:text-base-300 dark:placeholder:text-base-700"
							bind:value={searchValue}
							placeholder={$i18n.t('Search Models')}
							aria-label={$i18n.t('Search Models')}
						/>
						{#if searchValue}
							<div class="self-center ps-1.5 translate-y-[0.5px] rounded-s-xl bg-transparent">
								<button
									class="py-0.5 rounded-full transition hover:text-base-900 dark:hover:text-base-100 text-base-500 dark:text-base-400 px-0"
									aria-label={$i18n.t('Clear search')}
									on:click={() => {
										searchValue = '';
										searchInput?.focus();
									}}
								>
									<XMark className="size-3" strokeWidth="2" />
								</button>
							</div>
						{/if}
					</div>

					<div class="flex shrink-0 items-center gap-1">
						<FilterMenu
							sections={[
								filterSection('source', $i18n.t('Source'), [
									{ value: 'base', label: $i18n.t('Base Models') },
									{ value: 'workspace', label: $i18n.t('Workspace Models') },
									{ value: 'router', label: $i18n.t('settings.admin.models.routerModels.label') }
								]),
								filterSection('availability', $i18n.t('Availability'), [
									{ value: 'available', label: $i18n.t('Available') },
									{ value: 'unavailable', label: $i18n.t('Unavailable') }
								]),
								filterSection('status', $i18n.t('Status'), [
									{ value: 'enabled', label: $i18n.t('Enabled') },
									{ value: 'disabled', label: $i18n.t('Disabled') }
								]),
								filterSection('visibility', $i18n.t('Visibility'), [
									{ value: 'visible', label: $i18n.t('Visible') },
									{ value: 'hidden', label: $i18n.t('Hidden') }
								]),
								filterSection('access', $i18n.t('Access'), [
									{ value: 'public', label: $i18n.t('Public') },
									{ value: 'private', label: $i18n.t('Private') }
								]),
								filterSection('defaults', $i18n.t('Default'), [
									{ value: 'selected', label: $i18n.t('Selected') },
									{ value: 'pinned', label: $i18n.t('Pinned') }
								]),
								...(tags.length > 0
									? [
											filterSection(
												'tag',
												$i18n.t('Tags'),
												tags.map((tag) => ({ value: tag, label: tag }))
											)
										]
									: [])
							]}
						/>
						<Dropdown closeOnSelect align="end">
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
									{#if $user?.role === 'admin'}
										<button
											class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] disabled:pointer-events-none disabled:opacity-40 hover:text-base-900 dark:hover:text-base-100"
											type="button"
											disabled={modelsImportInProgress}
											on:click={() => {
												modelsImportInputElement?.click();
											}}
										>
											<DocumentArrowUp className="size-3.5" />
											<div class="flex items-center">
												{$i18n.t('settings.admin.models.importModels.label')}
											</div>
										</button>

										<button
											class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
											type="button"
											on:click={() => {
												downloadModels(
													(models ?? []).filter(
														(model) => !filters.tag || modelTags(model).includes(filters.tag)
													)
												);
											}}
										>
											<Download className="size-3.5" />
											<div class="flex items-center">
												{$i18n.t('settings.admin.models.exportModels.label')}
											</div>
										</button>
									{/if}

									<button
										class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
										type="button"
										on:click={() => {
											showManageModal = true;
										}}
									>
										<Wrench className="size-3.5" />
										<div class="flex items-center">
											{$i18n.t('settings.admin.models.manageModels.label')}
										</div>
									</button>

									<button
										class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
										type="button"
										on:click={() => {
											showResetModal = true;
										}}
									>
										<GarbageBin className="size-3.5" />
										<div class="flex items-center">
											{$i18n.t('settings.admin.models.resetModels.label')}
										</div>
									</button>

									<hr class="mx-1 my-0.5 border-base-100 dark:border-base-800" />

									<button
										class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
										type="button"
										on:click={() => {
											setModelsActive(filteredModels, true);
										}}
									>
										<CheckCircle className="size-3.5" />
										<div class="flex items-center">
											{$i18n.t('settings.admin.models.enableAllModels.label')}
										</div>
									</button>

									<button
										class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
										type="button"
										on:click={() => {
											setModelsActive(filteredModels, false);
										}}
									>
										<Minus className="size-3.5" />
										<div class="flex items-center">
											{$i18n.t('settings.admin.models.disableAllModels.label')}
										</div>
									</button>

									<hr class="mx-1 my-0.5 border-base-100 dark:border-base-800" />

									<button
										class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
										type="button"
										on:click={() => {
											setModelsHidden(filteredModels, false).then(() =>
												toast.success($i18n.t('All models are now visible'))
											);
										}}
									>
										<Eye className="size-3.5" />
										<div class="flex items-center">
											{$i18n.t('settings.admin.models.showAllModels.label')}
										</div>
									</button>

									<button
										class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
										type="button"
										on:click={() => {
											setModelsHidden(filteredModels, true).then(() =>
												toast.success($i18n.t('All models are now hidden'))
											);
										}}
									>
										<EyeSlash className="size-3.5" />
										<div class="flex items-center">
											{$i18n.t('settings.admin.models.hideAllModels.label')}
										</div>
									</button>
								</DropdownMenu>
							</div>
						</Dropdown>
					</div>
				</div>

				<div
					class="my-0.5 min-h-0 flex-1 space-y-px {filteredModels.length > 0
						? 'overflow-y-auto scrollbar-hover pe-1.5'
						: 'overflow-hidden'}"
					id="model-list"
					bind:this={modelListElement}
				>
					{#if filteredModels.length > 0}
						{#each filteredModels as model, modelIdx (`${model.id}-${modelIdx}`)}
							<div
								class="group/setting-row flex cursor-pointer transition w-full py-0.5 rounded-lg hover:bg-base-50/70 dark:hover:bg-base-850/50 {selectedModelIds.has(
									model.id
								)
									? 'bg-base-50/70 dark:bg-base-850/50'
									: ''} {model?.meta?.hidden ? 'opacity-50 dark:opacity-50' : ''}"
								id="model-item-{model.id}"
								on:mouseenter={() => (hoveredModelId = model.id)}
								on:mouseleave={() => (hoveredModelId = null)}
							>
								{#if selectedModelIds.size > 0}
									<button
										type="button"
										role="checkbox"
										aria-checked={selectedModelIds.has(model.id)}
										disabled={selectionBusy}
										aria-label={$i18n.t('Select {{name}}', { name: model.name })}
										class="me-1.5 flex size-3.5 shrink-0 self-center items-center justify-center rounded border disabled:opacity-40 {selectedModelIds.has(
											model.id
										)
											? 'border-base-900 bg-base-900 text-base-0 dark:border-base-200 dark:bg-base-200 dark:text-base-900'
											: 'border-base-300 dark:border-base-600'}"
										on:click={(event) => selectModel(model.id, event.shiftKey)}
									>
										{#if selectedModelIds.has(model.id)}<Check
												className="size-2.5"
												strokeWidth="2"
											/>{/if}
									</button>
								{:else}
									<div class="self-center pe-1 text-base-400 dark:text-base-600">
										<Tooltip content={$i18n.t('Drag to reorder')}>
											<EllipsisVertical className="size-3.5 cursor-move model-item-handle" />
										</Tooltip>
									</div>
								{/if}

								<button
									class="flex group/item gap-2.5 w-full min-w-0 flex-1 select-none text-start cursor-pointer"
									type="button"
									on:click={(event) => {
										if (!event.metaKey && !event.ctrlKey && !event.altKey) {
											if (event.shiftKey || selectedModelIds.size > 0) {
												selectModel(model.id, event.shiftKey);
												return;
											}
											if (!selectionBusy) selectionAnchor = model.id;
										}
										openModelHandler(model);
									}}
								>
									<div class="self-center">
										<div class="flex rounded-xl">
											<div
												class="{(model?.is_active ?? true)
													? ''
													: 'opacity-50 dark:opacity-50'} bg-transparent rounded-xl"
											>
												<img
													src={`${WEBUI_API_BASE_URL}/models/model/profile/image?id=${model.id}&lang=${$i18n.language}&v=${model.updated_at}`}
													alt={$i18n.t('modelfile profile')}
													class=" rounded-md size-5 object-cover"
													loading="lazy"
													decoding="async"
													on:error={(e) => {
														// LICENSE covers this Open WebUI fallback logo.
														// Do not alter, remove, obscure, or replace it except as LICENSE permits:
														// https://docs.openwebui.com/license.
														if (!e.target.src.endsWith('/favicon.png'))
															e.target.src = '/favicon.png';
													}}
												/>
											</div>
										</div>
									</div>

									<div
										class="flex min-w-0 flex-1 pe-1 self-center {(model?.is_active ?? true)
											? ''
											: 'text-base-500'}"
									>
										<Tooltip
											content={marked.parse(
												!!model?.meta?.description
													? model?.meta?.description
													: model?.ollama?.digest
														? `${model?.ollama?.digest} **(${model?.ollama?.modified_at})**`
														: model.id,
												{ async: false }
											)}
											allowHTML={true}
											className="min-w-0 flex-1"
											placement="top-start"
										>
											<div class="flex min-w-0 items-center gap-1.5 text-xs font-normal leading-4">
												<span
													class="min-w-0 truncate text-base-800 dark:text-base-200 transition-colors duration-150 group-hover/setting-row:text-base-900 group-focus-within/setting-row:text-base-900 dark:group-hover/setting-row:text-white dark:group-focus-within/setting-row:text-white"
													>{model.name}</span
												>

												<span
													class="shrink-0 text-[0.6875rem] font-normal leading-4 {modelAccessClass(
														model
													)}"
												>
													{modelAccessLabel(model)}
												</span>

												{#if defaultModelIdSet.has(model.id)}
													<span
														class="shrink-0 text-[0.6875rem] font-normal leading-4 text-base-500 dark:text-base-400"
													>
														{$i18n.t('Selected')}
													</span>
												{/if}

												{#if defaultPinnedModelIdSet.has(model.id)}
													<span
														class="shrink-0 text-[0.6875rem] font-normal leading-4 text-base-500 dark:text-base-400"
													>
														{$i18n.t('Pinned')}
													</span>
												{/if}
											</div>
										</Tooltip>
									</div>
								</button>
								<div class="flex shrink-0 flex-row gap-0.5 items-center self-center">
									{#if shiftKey && hoveredModelId === model.id && selectedModelIds.size === 0}
										<Tooltip content={model?.meta?.hidden ? $i18n.t('Show') : $i18n.t('Hide')}>
											<button
												aria-label={model?.meta?.hidden ? $i18n.t('Show') : $i18n.t('Hide')}
												class="self-center w-fit text-sm p-1.5 dark:text-base-300 dark:hover:text-base-0 hover:bg-base-1000/5 dark:hover:bg-base-0/5 rounded-xl"
												type="button"
												on:click={() => {
													hideModelHandler(model);
												}}
											>
												{#if model?.meta?.hidden}
													<EyeSlash />
												{:else}
													<Eye />
												{/if}
											</button>
										</Tooltip>

										<Tooltip
											content={defaultModelIdSet.has(model.id)
												? $i18n.t('Remove Selected Model')
												: $i18n.t('Set as Selected Model')}
										>
											<button
												class="self-center w-fit text-sm p-1.5 rounded-xl hover:bg-base-1000/5 dark:hover:bg-base-0/5 {defaultModelIdSet.has(
													model.id
												)
													? 'text-base-900 dark:text-base-0'
													: 'text-base-500 dark:text-base-400 dark:hover:text-base-0'}"
												type="button"
												aria-label={defaultModelIdSet.has(model.id)
													? $i18n.t('Remove Selected Model')
													: $i18n.t('Set as Selected Model')}
												on:click={() => {
													toggleDefaultModelHandler(model);
												}}
											>
												<Check className="size-3.5" />
											</button>
										</Tooltip>

										<Tooltip
											content={defaultPinnedModelIdSet.has(model.id)
												? $i18n.t('Remove Pinned Model')
												: $i18n.t('Set as Pinned Model')}
										>
											<button
												class="self-center w-fit text-sm p-1.5 rounded-xl hover:bg-base-1000/5 dark:hover:bg-base-0/5 {defaultPinnedModelIdSet.has(
													model.id
												)
													? 'text-base-900 dark:text-base-0'
													: 'text-base-500 dark:text-base-400 dark:hover:text-base-0'}"
												type="button"
												aria-label={defaultPinnedModelIdSet.has(model.id)
													? $i18n.t('Remove Pinned Model')
													: $i18n.t('Set as Pinned Model')}
												on:click={() => {
													toggleDefaultPinnedModelHandler(model);
												}}
											>
												{#if defaultPinnedModelIdSet.has(model.id)}
													<PinSlash className="size-3.5" />
												{:else}
													<Pin className="size-3.5" />
												{/if}
											</button>
										</Tooltip>

										<Tooltip
											content={isPublicModel(model)
												? $i18n.t('Make Private')
												: $i18n.t('Make Public')}
										>
											<button
												class="self-center w-fit text-sm p-1.5 rounded-xl text-base-500 hover:bg-base-1000/5 dark:text-base-400 dark:hover:bg-base-0/5 dark:hover:text-base-0"
												type="button"
												aria-label={isPublicModel(model)
													? $i18n.t('Make Private')
													: $i18n.t('Make Public')}
												on:click={() => {
													toggleModelPrivacyHandler(model);
												}}
											>
												{#if isPublicModel(model)}
													<LockClosed className="size-3.5" />
												{:else}
													<GlobeAlt className="size-3.5" />
												{/if}
											</button>
										</Tooltip>
									{/if}

									<button
										class="hidden sm:flex self-center w-fit text-sm p-1.5 dark:text-base-300 dark:hover:text-base-0 hover:bg-base-1000/5 dark:hover:bg-base-0/5 rounded-xl"
										type="button"
										aria-label={$i18n.t('Edit')}
										on:click={() => {
											openModelHandler(model);
										}}
									>
										<svg
											xmlns="http://www.w3.org/2000/svg"
											fill="none"
											viewBox="0 0 24 24"
											stroke-width="1.5"
											stroke="currentColor"
											class="size-3.5"
										>
											<path
												stroke-linecap="round"
												stroke-linejoin="round"
												d="m16.862 4.487 1.687-1.688a1.875 1.875 0 1 1 2.652 2.652L6.832 19.82a4.5 4.5 0 0 1-1.897 1.13l-2.685.8.8-2.685a4.5 4.5 0 0 1 1.13-1.897L16.863 4.487Zm0 0L19.5 7.125"
											/>
										</svg>
									</button>

									<ModelMenu
										onComment={(request) => (comments = request)}
										user={$user}
										{model}
										deleteLabel={canResetModel(model) ? $i18n.t('Reset') : $i18n.t('Delete')}
										deleteHandler={() => {
											modelToDelete = model;
											showDeleteModal = true;
										}}
										exportHandler={() => {
											exportModelHandler(model);
										}}
										hideHandler={() => {
											hideModelHandler(model);
										}}
										privacyHandler={() => {
											toggleModelPrivacyHandler(model);
										}}
										isDefaultSelected={defaultModelIdSet.has(model.id)}
										isDefaultPinned={defaultPinnedModelIdSet.has(model.id)}
										defaultSelectedHandler={() => {
											toggleDefaultModelHandler(model);
										}}
										defaultPinnedHandler={() => {
											toggleDefaultPinnedModelHandler(model);
										}}
										pinModelHandler={() => {
											pinModelHandler(model.id);
										}}
										copyLinkHandler={() => {
											copyLinkHandler(model);
										}}
										cloneHandler={() => {
											cloneHandler(model);
										}}
										onClose={() => {}}
									>
										<button
											class="self-center w-fit text-sm p-1.5 dark:text-base-300 dark:hover:text-base-0 hover:bg-base-1000/5 dark:hover:bg-base-0/5 rounded-xl"
											type="button"
											aria-label={$i18n.t('More Options')}
										>
											<EllipsisHorizontal className="size-3.5" />
										</button>
									</ModelMenu>

									<div class="ms-1">
										<Tooltip
											content={(model?.is_active ?? true)
												? $i18n.t('Enabled')
												: $i18n.t('Disabled')}
										>
											<Switch
												bind:state={model.is_active}
												ariaLabel={$i18n.t('Enabled')}
												on:change={async () => {
													toggleModelHandler(model);
												}}
											/>
										</Tooltip>
									</div>
								</div>
							</div>
						{/each}
					{:else}
						<div class="flex h-full w-full items-center justify-center py-10">
							<div class="max-w-md text-center">
								<div class="mb-2 text-xl">😕</div>
								<div class="mb-1 text-sm text-base-700 dark:text-base-300">
									{$i18n.t('No models found')}
								</div>
								<div class=" text-base-500 text-center text-xs">
									{$i18n.t('Try adjusting your search or filter to find what you are looking for.')}
								</div>
							</div>
						</div>
					{/if}
				</div>

				{#if selectedModelIds.size > 0}
					<div
						class="flex shrink-0 items-center justify-between gap-1 px-2 py-0.5 text-[0.6875rem] text-base-500 dark:text-base-400"
						aria-busy={selectionBusy}
					>
						<span role="status"
							>{$i18n.t('{{count}} selected', { count: selectedModelIds.size })}</span
						>
						<div class="flex items-center gap-0.5">
							<Tooltip content={$i18n.t('Enable')}>
								<button
									type="button"
									aria-label={$i18n.t('Enable')}
									disabled={selectionBusy}
									class="flex size-6 items-center justify-center rounded-md hover:bg-base-100 hover:text-base-900 dark:hover:bg-base-850 dark:hover:text-base-100 disabled:opacity-40"
									on:click={() => applyToSelected((list) => setModelsActive(list, true))}
								>
									<CheckCircle className="size-3.5" />
								</button>
							</Tooltip>
							<Tooltip content={$i18n.t('Disable')}>
								<button
									type="button"
									aria-label={$i18n.t('Disable')}
									disabled={selectionBusy}
									class="flex size-6 items-center justify-center rounded-md hover:bg-base-100 hover:text-base-900 dark:hover:bg-base-850 dark:hover:text-base-100 disabled:opacity-40"
									on:click={() => applyToSelected((list) => setModelsActive(list, false))}
								>
									<Minus className="size-3.5" />
								</button>
							</Tooltip>
							<Tooltip content={$i18n.t('Show')}>
								<button
									type="button"
									aria-label={$i18n.t('Show')}
									disabled={selectionBusy}
									class="flex size-6 items-center justify-center rounded-md hover:bg-base-100 hover:text-base-900 dark:hover:bg-base-850 dark:hover:text-base-100 disabled:opacity-40"
									on:click={() => applyToSelected((list) => setModelsHidden(list, false))}
								>
									<Eye className="size-3.5" />
								</button>
							</Tooltip>
							<Tooltip content={$i18n.t('Hide')}>
								<button
									type="button"
									aria-label={$i18n.t('Hide')}
									disabled={selectionBusy}
									class="flex size-6 items-center justify-center rounded-md hover:bg-base-100 hover:text-base-900 dark:hover:bg-base-850 dark:hover:text-base-100 disabled:opacity-40"
									on:click={() => applyToSelected((list) => setModelsHidden(list, true))}
								>
									<EyeSlash className="size-3.5" />
								</button>
							</Tooltip>
							<Tooltip content={$i18n.t('Make Public')}>
								<button
									type="button"
									aria-label={$i18n.t('Make Public')}
									disabled={selectionBusy}
									class="flex size-6 items-center justify-center rounded-md hover:bg-base-100 hover:text-base-900 dark:hover:bg-base-850 dark:hover:text-base-100 disabled:opacity-40"
									on:click={() => applyToSelected((list) => setModelsPublic(list, true))}
								>
									<GlobeAlt className="size-3.5" />
								</button>
							</Tooltip>
							<Tooltip content={$i18n.t('Make Private')}>
								<button
									type="button"
									aria-label={$i18n.t('Make Private')}
									disabled={selectionBusy}
									class="flex size-6 items-center justify-center rounded-md hover:bg-base-100 hover:text-base-900 dark:hover:bg-base-850 dark:hover:text-base-100 disabled:opacity-40"
									on:click={() => applyToSelected((list) => setModelsPublic(list, false))}
								>
									<LockClosed className="size-3.5" />
								</button>
							</Tooltip>
							<Tooltip content={$i18n.t('Export')}>
								<button
									type="button"
									aria-label={$i18n.t('Export')}
									disabled={selectionBusy}
									class="flex size-6 items-center justify-center rounded-md hover:bg-base-100 hover:text-base-900 dark:hover:bg-base-850 dark:hover:text-base-100 disabled:opacity-40"
									on:click={() => applyToSelected(downloadModels)}
								>
									<Download className="size-3.5" />
								</button>
							</Tooltip>
							<Tooltip content={$i18n.t('Clear selection')}>
								<button
									type="button"
									disabled={selectionBusy}
									class="flex h-6 items-center justify-center rounded-md hover:text-base-900 dark:hover:text-base-100 disabled:opacity-40 text-base-500 dark:text-base-400 px-0"
									aria-label={$i18n.t('Clear selection')}
									on:click={clearSelection}
								>
									<XMark className="size-3.5" strokeWidth="1.7" />
								</button>
							</Tooltip>
						</div>
					</div>
				{/if}

				<div class="shrink-0 space-y-1 pt-2">
					<RouterModelsPanel bind:this={routerModelsPanel} initHandler={init} />

					<ModelDefaultsPanel
						bind:this={modelDefaultsPanel}
						bind:dirty={modelDefaultsDirty}
						initHandler={init}
					/>

					{#if connectionsConfig}
						<div class="shrink-0 -mx-1">
							<button
								class="flex w-full items-center justify-between gap-2 rounded-md px-1 py-1.5 text-start text-xs font-normal text-base-600 focus-visible:outline focus-visible:outline-2 dark:text-base-400"
								type="button"
								aria-expanded={showAdvanced}
								on:click={() => (showAdvanced = !showAdvanced)}
							>
								<span>{$i18n.t('Advanced')}</span>
								<ChevronRight
									className={`size-3 text-base-400 transition-transform ${showAdvanced ? 'rotate-90' : ''}`}
								/>
							</button>

							{#if showAdvanced}
								<div class="flex flex-col gap-2 pb-2 ps-4 pe-1 pt-1">
									<AdminSettingRow
										label={$i18n.t('settings.admin.connections.cacheBaseModelList.label')}
										description={$i18n.t(
											'settings.admin.connections.cacheBaseModelList.description'
										)}
										let:labelId
									>
										<div class="flex items-center gap-1.5">
											{#if connectionsConfig.ENABLE_BASE_MODELS_CACHE}
												<Tooltip
													content={$i18n.t('settings.admin.connections.refreshModels.label')}
												>
													<button
														class="flex size-6 items-center justify-center rounded-lg text-base-400 transition-colors hover:bg-base-1000/5 hover:text-base-700 disabled:cursor-not-allowed disabled:opacity-50 dark:text-base-600 dark:hover:bg-base-0/5 dark:hover:text-base-300"
														type="button"
														disabled={modelListRefreshing}
														on:click={refreshModelListHandler}
														aria-label={$i18n.t('settings.admin.connections.refreshModels.label')}
													>
														{#if modelListRefreshing}
															<Spinner className="size-3.5" />
														{:else}
															<ArrowPath className="size-4" />
														{/if}
													</button>
												</Tooltip>
											{/if}

											<Switch
												bind:state={connectionsConfig.ENABLE_BASE_MODELS_CACHE}
												on:change={async () => {
													updateConnectionsHandler();
												}}
												ariaLabelledbyId={labelId}
											/>
										</div>
									</AdminSettingRow>
								</div>
							{/if}
						</div>
					{/if}
				</div>

				<div class="flex justify-end pt-3 text-sm font-normal">
					<button
						class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0 disabled:cursor-not-allowed"
						type="button"
						disabled={(!modelOrderDirty && !modelDefaultsDirty) ||
							savingModelOrder ||
							savingModelsSettings}
						on:click={async () => {
							await saveModelsSettings();
						}}
					>
						{$i18n.t('Save')}
						{#if savingModelOrder || savingModelsSettings}
							<span class="shrink-0">
								<Spinner className="size-3" />
							</span>
						{/if}
					</button>
				</div>
			</div>
		</div>
	{:else}
		<ModelEditor
			admin
			edit
			model={models.find((m) => m.id === selectedModelId)}
			providerModel={allModels.find((m) => m.id === selectedModelId)}
			preset={false}
			onAccessUpdate={(model) => {
				savedModels = [...savedModels.filter((m) => m.id !== model.id), model];
			}}
			onSubmit={async (model) => {
				console.log(model);
				if (!(await upsertModelHandler(model))) {
					toast.error($i18n.t('Failed to save model'));
					return false;
				}
				selectedModelId = null;
				await init().catch((error) => toast.error(`${error}`));
				return true;
			}}
			onBack={async () => {
				selectedModelId = null;
				await init();
			}}
		/>
	{/if}
{:else}
	<div class=" h-full w-full flex justify-center items-center">
		<Spinner className="size-5" />
	</div>
{/if}

<Comments modal bind:view={comments} />
