<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import Comments from '$lib/components/comments/Comments.svelte';
	import type { CommentsRequest } from '$lib/components/comments/CommentsPanel.svelte';
	let comments: CommentsRequest | null = null;
	import { marked } from 'marked';
	import Fuse from 'fuse.js';
	import { autoUpdate, computePosition, flip, offset, shift, size } from '@floating-ui/dom';

	import dayjs from '$lib/dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';
	dayjs.extend(relativeTime);

	import Spinner from '$lib/components/common/Spinner.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import { flyAndScale } from '$lib/utils/transitions';

	import { getContext, tick } from 'svelte';

	import { deleteModel, getOllamaVersion, pullModel } from '$lib/apis/ollama';
	import { deleteModelById } from '$lib/apis/models';
	import { unloadModel } from '$lib/apis';
	import {
		downloadProviderModel,
		getErrorMessage,
		getOpenAIConfig,
		getProviderModelDownloadStatus
	} from '$lib/apis/openai';

	import {
		user,
		MODEL_DOWNLOAD_POOL,
		mobile,
		settings,
		config,
		showSettings,
		visibleControls
	} from '$lib/stores';
	import { toast } from 'svelte-sonner';
	import { capitalizeFirstLetter, sanitizeResponseContent, splitStream } from '$lib/utils';
	import {
		resolveLocalizedModelDescription,
		resolveLocalizedModelName
	} from '$lib/utils/localizedContent';
	import { getModels } from '$lib/apis';

	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import Download from '$lib/components/icons/Download.svelte';
	import Search from '$lib/components/icons/Search.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import ChatBubbleOval from '$lib/components/icons/ChatBubbleOval.svelte';
	import Keyframes from '$lib/components/icons/Keyframes.svelte';
	import Cog6 from '$lib/components/icons/Cog6.svelte';
	import TagSelector from '$lib/components/workspace/common/TagSelector.svelte';

	import ModelItem from './ModelItem.svelte';
	import { getChatContext } from '$lib/components/chat/context';

	const { models, temporary } = getChatContext();

	const i18n: any = getContext('i18n');

	export let id = '';
	export let value: string | null = '';
	export let values: string[] | null = null;
	export let onModelSelect: (models: string[]) => void = () => {};
	export let compareEnabled = false;
	export let multipleEnabled = false;
	export let disabled = false;
	export let placeholder: string | undefined = undefined;
	export let searchEnabled = true;
	export let searchPlaceholder: string | undefined = undefined;
	export let selectionOnly = false;
	export let includeHidden = false;

	export let items: {
		label: string;
		value: string;
		model: Model;
		// eslint-disable-next-line @typescript-eslint/no-explicit-any
		[key: string]: any;
	}[] = [];

	export let className = 'w-[20rem]';
	export let triggerClassName = 'text-lg';
	export let placement: 'top' | 'bottom' | 'auto' = 'bottom';
	export let align: 'start' | 'end' = 'start';
	export let showSetDefault = false;
	export let onSetDefault: () => Promise<void> | void = () => {};

	export let pinModelHandler: (modelId: string) => void = () => {};

	let show = false;
	let triggerElement: HTMLElement | null = null;
	let contentElement: HTMLElement | null = null;
	const portal = (node: HTMLElement) => {
		document.body.appendChild(node);
		const panel = node.firstElementChild as HTMLElement;
		const update = () => {
			// Let flip measure the full list after content or viewport changes.
			panel.style.maxHeight = '';
			const rect = triggerElement!.getBoundingClientRect();
			const pane = triggerElement!.closest('[data-panel-group]')?.getBoundingClientRect();
			const height = node.offsetHeight + 2;
			const side =
				placement !== 'auto'
					? placement
					: pane && pane.bottom - rect.bottom < height && rect.top - pane.top >= height
						? 'top'
						: 'bottom';
			computePosition(triggerElement!, node, {
				strategy: 'fixed',
				placement: `${side}-${align}`,
				middleware: [
					offset(2),
					placement === 'auto' && flip({ padding: 8, crossAxis: false }),
					shift({ padding: 8 }),
					size({
						padding: 8,
						apply({ availableHeight, availableWidth }) {
							panel.style.maxHeight = `${Math.max(0, availableHeight)}px`;
							panel.style.maxWidth = `${Math.max(0, availableWidth)}px`;
						}
					})
				]
			}).then(({ x, y }) => {
				node.style.left = `${x}px`;
				node.style.top = `${y}px`;
			});
		};
		const cleanup = autoUpdate(triggerElement!, node, update, { animationFrame: true });

		return {
			destroy() {
				cleanup();
				node.remove();
			}
		};
	};

	const focusSearchInput = () => {
		if (!$mobile) {
			document.getElementById('model-search-input')?.focus();
		}
	};
	const focusChatInput = () => {
		if (!$mobile) {
			document
				.getElementById(
					triggerElement?.closest('[data-composer-id]')?.getAttribute('data-composer-id') ??
						'chat-input'
				)
				?.focus();
		}

		if (
			$settings?.highContrastMode &&
			(document.activeElement === document.body || contentElement?.contains(document.activeElement))
		) {
			triggerElement?.focus();
		}
	};

	const toggleOpen = async () => {
		show = !show;
		if (show) {
			searchValue = '';
			listScrollTop = 0;
			if (!selectionOnly) {
				setOllamaVersion();
				setProviderDownloadConnections();
			}
			resetView();
			await tick();
			for (const delay of [0, 50, 150]) {
				window.setTimeout(focusSearchInput, delay);
			}
		} else {
			triggerElement?.blur();
		}
	};

	export const open = async () => {
		if (!show) {
			await toggleOpen();
		}
	};

	const handleWindowClick = (e: MouseEvent) => {
		if (!show || e.detail === 0) return;
		const target = e.target as Node;
		if (
			(triggerElement && triggerElement.contains(target)) ||
			(contentElement && contentElement.contains(target)) ||
			((target as HTMLElement).closest?.('.model-selector-child-menu') ?? false)
		) {
			return;
		}
		e.preventDefault();
		e.stopPropagation();
		show = false;
		triggerElement?.blur();
	};

	const handleKeydown = (e: KeyboardEvent) => {
		if (e.isComposing || e.keyCode === 229) return;
		if (show && e.key === 'Escape') {
			if ((e.target as HTMLElement).closest?.('.model-selector-child-menu')) return;
			e.preventDefault();
			e.stopPropagation();
			show = false;
			if ($settings?.highContrastMode) {
				triggerElement?.focus();
			} else {
				triggerElement?.blur();
			}
		}
	};

	$: tags = Array.from(
		new Set(
			(items ?? [])
				.filter((item) => includeHidden || !(item.model?.info?.meta?.hidden ?? false))
				.flatMap((item) => item.model?.tags ?? [])
				.map((tag) => tag.name.toLowerCase())
		)
	).sort((a, b) => a.localeCompare(b));

	let selectedModel = '';
	$: selectedValues = values ?? (value ? [value] : []);
	$: primaryValue = selectedValues[0] ?? '';
	$: selectedModel = items.find((item) => item.value === primaryValue) ?? '';
	$: selectedCount = selectedValues.filter(Boolean).length;
	$: triggerLabel = selectedModel
		? compareEnabled && selectedCount > 1
			? `${selectedModel.label} +${selectedCount - 1}`
			: selectedModel.label
		: (placeholder ?? $i18n.t('Select a model'));

	let searchValue = '';

	let selectedTag = '';
	let selectedConnectionType = '';
	let selectedFilter = '';
	let modelFilterItems = [];

	let ollamaVersion = null;
	let providerDownloadConnections = [];
	let selectedModelIdx = 0;

	const MANAGEMENT_PROVIDERS = new Set(['llama.cpp', 'lmstudio']);

	const normalizeProvider = (provider = '') => {
		const value = provider.trim().toLowerCase();
		if (value === 'lm studio' || value === 'lm-studio') return 'lmstudio';
		return value;
	};

	const getProviderLabel = (provider = '') => {
		const normalizedProvider = normalizeProvider(provider);
		if (normalizedProvider === 'lmstudio') return $i18n.t('LM Studio');
		if (normalizedProvider === 'llama.cpp') return $i18n.t('llama.cpp');
		return provider;
	};

	const getProviderPoolKey = (connection, model: string) =>
		`${connection.provider}:${connection.idx}:${model}`;

	$: fuse = new Fuse(
		items.map((item) => {
			const _item = {
				...item,
				modelName: resolveLocalizedModelName(item.model, $i18n.language),
				tags: (item.model?.tags ?? []).map((tag) => tag.name).join(' '),
				desc: resolveLocalizedModelDescription(item.model, $i18n.language)
			};
			return _item;
		}),
		{
			keys: ['value', 'tags', 'modelName'],
			threshold: 0.4
		}
	);

	$: matchedItems = (
		searchValue
			? fuse
					.search(searchValue)
					.map((e) => {
						return e.item;
					})
					.filter((item) => {
						if (selectedTag === '') {
							return true;
						}

						return (item.model?.tags ?? [])
							.map((tag) => tag.name.toLowerCase())
							.includes(selectedTag.toLowerCase());
					})
					.filter((item) => {
						if (selectedConnectionType === '') {
							return true;
						} else if (selectedConnectionType === 'local') {
							return item.model?.connection_type === 'local';
						} else if (selectedConnectionType === 'external') {
							return item.model?.connection_type === 'external';
						}
					})
			: items
					.filter((item) => {
						if (selectedTag === '') {
							return true;
						}
						return (item.model?.tags ?? [])
							.map((tag) => tag.name.toLowerCase())
							.includes(selectedTag.toLowerCase());
					})
					.filter((item) => {
						if (selectedConnectionType === '') {
							return true;
						} else if (selectedConnectionType === 'local') {
							return item.model?.connection_type === 'local';
						} else if (selectedConnectionType === 'external') {
							return item.model?.connection_type === 'external';
						}
					})
	).filter((item) => includeHidden || !(item.model?.info?.meta?.hidden ?? false));

	const ITEM_HEIGHT = 32;

	// itemRows maps each model to its row, since rows also holds the group headers and gaps.
	const groupByConnection = (matched: typeof items, grouped: boolean) => {
		const groups = new Map<string, typeof items>();
		const orders = new Map<string, number>();
		for (const item of matched) {
			const name = grouped ? (item.model?.connection_name ?? '') : '';
			if (!groups.has(name)) groups.set(name, []);
			groups.get(name)?.push(item);
			orders.set(
				name,
				Math.min(orders.get(name) ?? Infinity, item.model?.connection_order ?? Infinity)
			);
		}
		const position = (name: string) => orders.get(name) ?? Infinity;
		const sortedGroups = [...groups].sort(([a], [b]) => {
			if (!a || !b) return a ? -1 : b ? 1 : 0;
			return position(a) === position(b) ? 0 : position(a) - position(b);
		});

		const filteredItems: typeof items = [];
		const rows: {
			connectionName?: string;
			item?: (typeof items)[number];
			index: number;
			top: number;
			height: number;
		}[] = [];
		let listHeight = 0;
		const addRow = (row: Omit<(typeof rows)[number], 'top'>) => {
			rows.push({ ...row, top: listHeight });
			listHeight += row.height;
		};
		const itemRows: number[] = [];
		for (const [connectionName, groupItems] of sortedGroups) {
			if (connectionName) {
				addRow({ connectionName, index: -1, height: rows.length ? 32 : 24 });
			} else if (rows.length) {
				addRow({ connectionName, index: -1, height: 12 });
			}
			for (const item of groupItems) {
				itemRows.push(rows.length);
				addRow({ item, index: filteredItems.length, height: ITEM_HEIGHT });
				filteredItems.push(item);
			}
		}

		return { filteredItems, rows, itemRows, listHeight };
	};

	$: ({ filteredItems, rows, itemRows, listHeight } = groupByConnection(
		matchedItems,
		!searchValue
	));

	$: sanitizedSearchValue = searchValue.trim();
	$: downloadTargets =
		!selectionOnly && sanitizedSearchValue && $user?.role === 'admin'
			? [
					...(ollamaVersion
						? [
								{
									id: 'ollama',
									label: $i18n.t('Ollama'),
									poolKey: sanitizedSearchValue,
									download: $MODEL_DOWNLOAD_POOL[sanitizedSearchValue],
									actionLabel: $i18n.t(`Pull "{{searchValue}}" from Ollama.com`, {
										searchValue: searchValue
									}),
									type: 'ollama'
								}
							]
						: []),
					...providerDownloadConnections.map((connection) => {
						const poolKey = getProviderPoolKey(connection, sanitizedSearchValue);
						return {
							...connection,
							id: `${connection.provider}:${connection.idx}`,
							label: getProviderLabel(connection.provider),
							poolKey,
							download: $MODEL_DOWNLOAD_POOL[poolKey],
							actionLabel: $i18n.t(`Download "{{searchValue}}" from {{provider}}`, {
								searchValue: searchValue,
								provider: getProviderLabel(connection.provider)
							}),
							type: 'provider'
						};
					})
				]
			: [];
	$: activeDownloadKeys = new Set(
		downloadTargets.filter((target) => target.download).map((target) => target.poolKey)
	);

	$: if (
		selectedTag !== undefined ||
		selectedConnectionType !== undefined ||
		searchValue !== undefined
	) {
		resetView();
	}

	$: modelFilterItems = [
		...(items.find((item) => item.model?.connection_type === 'local')
			? [{ value: 'connection:local', label: $i18n.t('Local') }]
			: []),
		...(items.find((item) => item.model?.connection_type === 'external')
			? [{ value: 'connection:external', label: $i18n.t('External') }]
			: []),
		...tags.map((tag) => ({ value: `tag:${tag}`, label: tag }))
	];

	$: selectedFilter = selectedConnectionType
		? `connection:${selectedConnectionType}`
		: selectedTag
			? `tag:${selectedTag}`
			: '';

	$: if (selectedTag && !modelFilterItems.some((item) => item.value === `tag:${selectedTag}`)) {
		selectedTag = '';
	}

	$: if (
		selectedConnectionType &&
		!modelFilterItems.some((item) => item.value === `connection:${selectedConnectionType}`)
	) {
		selectedConnectionType = '';
	}

	const setModelFilter = (filterValue: string) => {
		if (!filterValue) {
			selectedConnectionType = '';
			selectedTag = '';
		} else if (filterValue.startsWith('connection:')) {
			selectedConnectionType = filterValue.replace('connection:', '');
			selectedTag = '';
		} else if (filterValue.startsWith('tag:')) {
			selectedConnectionType = '';
			selectedTag = filterValue.replace('tag:', '');
		}
	};

	const resetView = async () => {
		await tick();

		const selectedInFiltered = filteredItems.findIndex((item) => item.value === primaryValue);

		if (selectedInFiltered >= 0) {
			// The selected model is visible in the current filter
			selectedModelIdx = selectedInFiltered;
		} else {
			// The selected model is not visible, default to first item in filtered list
			selectedModelIdx = 0;
		}

		// Set the virtual scroll position so the selected item is rendered and centered
		const targetScrollTop = Math.max(
			0,
			(rows[itemRows[selectedModelIdx]]?.top ?? 0) - 128 + ITEM_HEIGHT / 2
		);
		listScrollTop = targetScrollTop;

		await tick();

		if (listContainer) {
			listContainer.scrollTop = targetScrollTop;
		}

		await tick();
		const item = document.querySelector(`[data-arrow-selected="true"]`);
		item?.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
	};

	const setCompareEnabled = (enabled: boolean) => {
		compareEnabled = enabled;

		if (!enabled && values) {
			values = [primaryValue || selectedValues[0] || ''];
			value = values[0];
			onModelSelect(values);
		}
	};

	const selectItem = (item, index: number) => {
		selectedModelIdx = index;

		if (values) {
			if (compareEnabled) {
				const nextValues = selectedValues.includes(item.value)
					? selectedValues.length > 1
						? selectedValues.filter((selectedValue) => selectedValue !== item.value)
						: selectedValues
					: [...selectedValues.filter(Boolean), item.value];

				values = nextValues.length ? nextValues : [item.value];
				value = values[0];
				onModelSelect(values);
				return;
			}

			values = [item.value];
			value = item.value;
			onModelSelect(values);
			show = false;
			window.setTimeout(focusChatInput, 0);
			return;
		}

		value = item.value;
		show = false;
		window.setTimeout(focusChatInput, 0);
	};

	const setDefaultHandler = async () => {
		await onSetDefault();
	};

	const pullModelHandler = async () => {
		const sanitizedModelTag = searchValue.trim().replace(/^ollama\s+(run|pull)\s+/, '');

		console.log($MODEL_DOWNLOAD_POOL);
		if ($MODEL_DOWNLOAD_POOL[sanitizedModelTag]) {
			toast.error(
				$i18n.t(`Model '{{modelTag}}' is already in queue for downloading.`, {
					modelTag: sanitizedModelTag
				})
			);
			return;
		}
		if (Object.keys($MODEL_DOWNLOAD_POOL).length === 3) {
			toast.error(
				$i18n.t('Maximum of 3 models can be downloaded simultaneously. Please try again later.')
			);
			return;
		}

		const [res, controller] = await pullModel(getAccessToken(), sanitizedModelTag, '0').catch(
			(error) => {
				toast.error(`${error}`);
				return null;
			}
		);

		if (res) {
			const reader = res.body
				.pipeThrough(new TextDecoderStream())
				.pipeThrough(splitStream('\n'))
				.getReader();

			MODEL_DOWNLOAD_POOL.set({
				...$MODEL_DOWNLOAD_POOL,
				[sanitizedModelTag]: {
					...$MODEL_DOWNLOAD_POOL[sanitizedModelTag],
					abortController: controller,
					reader,
					model: sanitizedModelTag,
					done: false
				}
			});

			while (true) {
				try {
					const { value, done } = await reader.read();
					if (done) break;

					let lines = value.split('\n');

					for (const line of lines) {
						if (line !== '') {
							let data = JSON.parse(line);
							console.log(data);
							if (data.error) {
								throw data.error;
							}
							if (data.detail) {
								throw data.detail;
							}

							if (data.status) {
								if (data.digest) {
									let downloadProgress = 0;
									if (data.completed) {
										downloadProgress = Math.round((data.completed / data.total) * 1000) / 10;
									} else {
										downloadProgress = 100;
									}

									MODEL_DOWNLOAD_POOL.set({
										...$MODEL_DOWNLOAD_POOL,
										[sanitizedModelTag]: {
											...$MODEL_DOWNLOAD_POOL[sanitizedModelTag],
											pullProgress: downloadProgress,
											digest: data.digest
										}
									});
								} else {
									toast.success(data.status);

									MODEL_DOWNLOAD_POOL.set({
										...$MODEL_DOWNLOAD_POOL,
										[sanitizedModelTag]: {
											...$MODEL_DOWNLOAD_POOL[sanitizedModelTag],
											done: data.status === 'success'
										}
									});
								}
							}
						}
					}
				} catch (error) {
					console.log(error);
					if (typeof error !== 'string') {
						error = error.message;
					}

					toast.error(getErrorMessage(error));
					// opts.callback({ success: false, error, modelName: opts.modelName });
					break;
				}
			}

			if ($MODEL_DOWNLOAD_POOL[sanitizedModelTag].done) {
				toast.success(
					$i18n.t(`Model '{{modelName}}' has been successfully downloaded.`, {
						modelName: sanitizedModelTag
					})
				);

				models.set(await getModels(getAccessToken()));
			} else {
				toast.error($i18n.t('Download canceled'));
			}

			delete $MODEL_DOWNLOAD_POOL[sanitizedModelTag];

			MODEL_DOWNLOAD_POOL.set({
				...$MODEL_DOWNLOAD_POOL
			});
		}
	};

	const setOllamaVersion = async () => {
		ollamaVersion = await getOllamaVersion(getAccessToken()).catch((error) => false);
	};

	const downloadProviderModelHandler = async (connection) => {
		const model = sanitizedSearchValue;
		const poolKey = getProviderPoolKey(connection, model);

		if ($MODEL_DOWNLOAD_POOL[poolKey]) {
			toast.error(
				$i18n.t(`Model '{{modelTag}}' is already in queue for downloading.`, {
					modelTag: model
				})
			);
			return;
		}
		if (Object.keys($MODEL_DOWNLOAD_POOL).length === 3) {
			toast.error(
				$i18n.t('Maximum of 3 models can be downloaded simultaneously. Please try again later.')
			);
			return;
		}

		const controller = new AbortController();
		MODEL_DOWNLOAD_POOL.set({
			...$MODEL_DOWNLOAD_POOL,
			[poolKey]: {
				abortController: controller,
				model,
				providerLabel: getProviderLabel(connection.provider),
				done: false
			}
		});

		try {
			const res = await downloadProviderModel(
				getAccessToken(),
				connection.idx,
				model,
				controller.signal
			);
			const jobId = res?.job_id;

			if (res?.status) {
				MODEL_DOWNLOAD_POOL.set({
					...$MODEL_DOWNLOAD_POOL,
					[poolKey]: {
						...$MODEL_DOWNLOAD_POOL[poolKey],
						digest: res.status,
						done: ['completed', 'already_downloaded'].includes(res.status)
					}
				});
			}

			if (jobId) {
				while (!controller.signal.aborted) {
					await new Promise((resolve) => setTimeout(resolve, 1500));
					if (controller.signal.aborted) break;

					const status = await getProviderModelDownloadStatus(
						getAccessToken(),
						connection.idx,
						jobId,
						controller.signal
					);
					const total = status?.total_size_bytes ?? 0;
					const downloaded = status?.downloaded_bytes ?? 0;
					const pullProgress = total ? Math.round((downloaded / total) * 1000) / 10 : undefined;

					MODEL_DOWNLOAD_POOL.set({
						...$MODEL_DOWNLOAD_POOL,
						[poolKey]: {
							...$MODEL_DOWNLOAD_POOL[poolKey],
							...(pullProgress !== undefined ? { pullProgress } : {}),
							digest: status?.status ?? ''
						}
					});

					if (status?.status === 'completed') {
						MODEL_DOWNLOAD_POOL.set({
							...$MODEL_DOWNLOAD_POOL,
							[poolKey]: {
								...$MODEL_DOWNLOAD_POOL[poolKey],
								pullProgress: 100,
								done: true
							}
						});
						break;
					}
					if (status?.status === 'failed') {
						throw status?.error ?? 'Download failed';
					}
				}
			} else if (!$MODEL_DOWNLOAD_POOL[poolKey]?.done) {
				MODEL_DOWNLOAD_POOL.set({
					...$MODEL_DOWNLOAD_POOL,
					[poolKey]: {
						...$MODEL_DOWNLOAD_POOL[poolKey],
						pullProgress: 100,
						done: true
					}
				});
			}

			if ($MODEL_DOWNLOAD_POOL[poolKey]?.done) {
				toast.success(
					$i18n.t(`Model '{{modelName}}' has been successfully downloaded.`, {
						modelName: model
					})
				);
				models.set(await getModels(getAccessToken()));
			}
		} catch (error) {
			if (!controller.signal.aborted) {
				toast.error(getErrorMessage(error));
			}
		}

		delete $MODEL_DOWNLOAD_POOL[poolKey];
		MODEL_DOWNLOAD_POOL.set({
			...$MODEL_DOWNLOAD_POOL
		});
	};

	const downloadModelHandler = (target) => {
		if (target.type === 'ollama') {
			pullModelHandler();
			return;
		}

		downloadProviderModelHandler(target);
	};

	const setProviderDownloadConnections = async () => {
		if ($user?.role !== 'admin') {
			providerDownloadConnections = [];
			return;
		}

		const openaiConfig = await getOpenAIConfig(getAccessToken()).catch(() => null);
		providerDownloadConnections = openaiConfig?.ENABLE_OPENAI_API
			? (openaiConfig.OPENAI_API_BASE_URLS ?? [])
					.map((url: string, idx: number) => {
						const config =
							openaiConfig.OPENAI_API_CONFIGS?.[idx] ??
							openaiConfig.OPENAI_API_CONFIGS?.[String(idx)] ??
							openaiConfig.OPENAI_API_CONFIGS?.[url] ??
							{};

						return {
							idx,
							url,
							provider: normalizeProvider(config?.provider ?? '')
						};
					})
					.filter((connection) => MANAGEMENT_PROVIDERS.has(connection.provider))
			: [];
	};

	const cancelModelPullHandler = async (model: string) => {
		const { reader, abortController, providerLabel } = $MODEL_DOWNLOAD_POOL[model];
		if (abortController) {
			abortController.abort();
		}
		if (reader) {
			await reader.cancel();
			delete $MODEL_DOWNLOAD_POOL[model];
			MODEL_DOWNLOAD_POOL.set({
				...$MODEL_DOWNLOAD_POOL
			});
			toast.success($i18n.t('{{model}} download has been canceled', { model: model }));
		} else {
			const displayModel = $MODEL_DOWNLOAD_POOL[model]?.model ?? model;
			delete $MODEL_DOWNLOAD_POOL[model];
			MODEL_DOWNLOAD_POOL.set({
				...$MODEL_DOWNLOAD_POOL
			});
			toast.success(
				$i18n.t('{{model}} download has been canceled', {
					model: providerLabel ? `${displayModel} (${providerLabel})` : displayModel
				})
			);
		}
	};

	const unloadModelHandler = async (model: string) => {
		const res = await unloadModel(getAccessToken(), model).catch((error) => {
			toast.error($i18n.t('Error unloading model: {{error}}', { error }));
		});

		if (res) {
			toast.success($i18n.t('Model unloaded successfully'));
			models.set(await getModels(getAccessToken()));
		}
	};

	let showDeleteConfirm = false;
	let deleteModelTarget: any = null;

	const deleteModelHandler = async (model: any) => {
		show = false;
		deleteModelTarget = model;
		showDeleteConfirm = true;
	};

	const confirmDeleteModel = async () => {
		const model = deleteModelTarget;
		if (!model) return;

		let success = false;

		if (model?.info?.base_model_id) {
			// Workspace model: only delete the workspace model record, not the underlying base model
			const res = await deleteModelById(getAccessToken(), model.id).catch((error) => {
				toast.error($i18n.t('Error deleting model: {{error}}', { error }));
				return null;
			});
			success = !!res;
		} else {
			// Base Ollama model: delete from Ollama directly
			const res = await deleteModel(getAccessToken(), model.id).catch((error) => {
				toast.error($i18n.t('Error deleting model: {{error}}', { error }));
				return null;
			});
			success = !!res;
		}

		if (success) {
			toast.success(
				$i18n.t('Model {{modelName}} deleted successfully', { modelName: model.name ?? model.id })
			);

			// If the deleted model was selected, clear the selection
			if (value === model.id) {
				value = '';
			}

			models.set(await getModels(getAccessToken()));
		}

		deleteModelTarget = null;
	};

	const OVERSCAN = 10;

	let listScrollTop = 0;
	let listContainer;
	let listViewportHeight = 288;

	const trackListViewport = (node: HTMLElement) => {
		const updateHeight = () => {
			listViewportHeight = node.clientHeight || 288;
		};

		updateHeight();

		if (!('ResizeObserver' in window)) {
			return { destroy() {} };
		}

		const observer = new ResizeObserver(updateHeight);
		observer.observe(node);

		return {
			destroy() {
				observer.disconnect();
			}
		};
	};

	$: visibleStart = Math.max(
		0,
		rows.findIndex((row) => row.top + row.height > listScrollTop - OVERSCAN * ITEM_HEIGHT)
	);
	$: firstHiddenRow = rows.findIndex(
		(row) => row.top >= listScrollTop + listViewportHeight + OVERSCAN * ITEM_HEIGHT
	);
	$: visibleEnd = firstHiddenRow === -1 ? rows.length : firstHiddenRow;
</script>

<ConfirmDialog
	bind:show={showDeleteConfirm}
	title={$i18n.t('Delete Model')}
	message={$i18n.t('Are you sure you want to delete "{{NAME}}"?', {
		NAME: deleteModelTarget?.name ?? deleteModelTarget?.id ?? ''
	})}
	on:confirm={() => {
		confirmDeleteModel();
	}}
/>

<svelte:window on:click|capture={handleWindowClick} on:keydown|capture={handleKeydown} />

<div class="relative flex w-full">
	<button
		bind:this={triggerElement}
		class="focus-ring relative w-full {($settings?.highContrastMode ?? false)
			? ''
			: 'outline-hidden focus:outline-hidden'}"
		aria-label={selectedModel
			? $i18n.t('Selected model: {{modelName}}', { modelName: triggerLabel })
			: (placeholder ?? $i18n.t('Select a model'))}
		aria-haspopup="listbox"
		aria-expanded={show}
		id="model-selector-{id}-button"
		type="button"
		{disabled}
		on:click={toggleOpen}
	>
		<div
			class="flex w-full min-w-0 text-start px-0.5 bg-transparent {triggerClassName} justify-between {($settings?.highContrastMode ??
			false)
				? 'dark:placeholder-base-100 placeholder-base-800'
				: 'placeholder-base-400'}"
			on:mouseenter={async () => {
				models.set(await getModels(getAccessToken()));
			}}
		>
			<span class="min-w-0 flex-1 truncate">{triggerLabel}</span>
			<ChevronDown className="ms-1 size-2.5 shrink-0 self-center" strokeWidth="2.5" />
		</div>
	</button>

	{#if show}
		<div
			use:portal
			bind:this={contentElement}
			style="position: fixed; z-index: 9999; top: 0; left: 0; width: max-content;"
		>
			<div
				class="z-40 {className ??
					'w-[20rem]'} max-w-[calc(100vw-1rem)] justify-start rounded-xl border border-base-100 bg-base-0 p-0.5 shadow-lg outline-hidden dark:border-base-800 dark:bg-base-850 dark:text-base-0 flex flex-col overflow-hidden"
				transition:flyAndScale
			>
				<slot>
					{#if searchEnabled}
						<div class="my-0.5 flex ms-2 me-0.5 h-[1.6875rem] shrink-0 items-center gap-2">
							<Search className=" size-3.5 shrink-0" strokeWidth="2" />

							<input
								id="model-search-input"
								bind:value={searchValue}
								class="w-full bg-transparent text-[0.8125rem] font-normal outline-hidden placeholder:text-base-400 dark:placeholder:text-base-500"
								placeholder={searchPlaceholder ?? $i18n.t('Search a model')}
								autocomplete="off"
								aria-label={$i18n.t('Search In Models')}
								role="combobox"
								aria-autocomplete="list"
								aria-expanded={filteredItems.length + downloadTargets.length > 0}
								aria-controls="model-selector-list"
								aria-activedescendant={filteredItems.length + downloadTargets.length > 0 &&
								(selectedModelIdx >= filteredItems.length ||
									(itemRows[selectedModelIdx] >= visibleStart &&
										itemRows[selectedModelIdx] < visibleEnd))
									? `model-option-${selectedModelIdx}`
									: undefined}
								on:keydown={(e) => {
									if (e.isComposing || e.keyCode === 229) return;
									if (e.code === 'Enter') {
										if (selectedModelIdx >= filteredItems.length) {
											const target = downloadTargets[selectedModelIdx - filteredItems.length];
											if (target && !target.download) {
												downloadModelHandler(target);
											}
										} else if (filteredItems[selectedModelIdx]) {
											selectItem(filteredItems[selectedModelIdx], selectedModelIdx);
										}
										return; // dont need to scroll on selection
									} else if (e.code === 'ArrowDown') {
										e.stopPropagation();
										selectedModelIdx = Math.min(
											selectedModelIdx + 1,
											Math.max(filteredItems.length - 1 + downloadTargets.length, 0)
										);
									} else if (e.code === 'ArrowUp') {
										e.stopPropagation();
										selectedModelIdx = Math.max(selectedModelIdx - 1, 0);
									} else {
										// if the user types something, reset to the top selection.
										selectedModelIdx = 0;
									}

									if (
										listContainer &&
										selectedModelIdx < filteredItems.length &&
										(itemRows[selectedModelIdx] < visibleStart ||
											itemRows[selectedModelIdx] >= visibleEnd)
									) {
										listScrollTop = Math.max(
											0,
											rows[itemRows[selectedModelIdx]].top - 128 + ITEM_HEIGHT / 2
										);
										listContainer.scrollTop = listScrollTop;
									}

									const item = document.querySelector(`[data-arrow-selected="true"]`);
									item?.scrollIntoView({
										block: 'center',
										inline: 'nearest',
										behavior: 'instant'
									});
								}}
							/>

							{#if modelFilterItems.length > 0 || (multipleEnabled && items.length > 0) || $user?.role === 'admin'}
								<div class="flex min-w-0 shrink-0 items-center">
									{#if multipleEnabled && items.length > 0}
										<Tooltip content={$i18n.t('Compare')}>
											<button
												type="button"
												class="focus-ring flex {($settings?.highContrastMode ?? false)
													? 'size-6'
													: 'size-[1.375rem]'} shrink-0 items-center justify-center rounded-lg transition-colors duration-100 {compareEnabled
													? ($settings?.highContrastMode ?? false)
														? 'bg-base-200 text-base-900 hover:bg-base-200 dark:bg-base-800 dark:text-base-100 dark:hover:bg-base-800'
														: 'bg-base-50 text-base-700 hover:bg-base-50 dark:bg-base-800/60 dark:text-base-200 dark:hover:bg-base-800/60'
													: ($settings?.highContrastMode ?? false)
														? 'text-base-700 hover:bg-base-200 hover:text-base-900 dark:text-base-300 dark:hover:bg-base-800 dark:hover:text-base-100'
														: 'text-base-500 hover:bg-base-50/40 hover:text-base-900 dark:text-base-400 dark:hover:bg-base-800/40 dark:hover:text-base-100'}"
												aria-label={$i18n.t('Compare')}
												aria-pressed={compareEnabled}
												on:click={() => {
													setCompareEnabled(!compareEnabled);
												}}
											>
												<Keyframes className="size-3" strokeWidth="2" />
											</button>
										</Tooltip>
									{/if}

									{#if modelFilterItems.length > 0}
										<TagSelector
											bind:value={selectedFilter}
											placeholder={$i18n.t('All')}
											align="end"
											items={modelFilterItems}
											triggerClass="relative flex h-[1.375rem] max-w-32 items-center gap-0.5 rounded-xl bg-transparent px-1.5 text-[0.6875rem] font-normal transition-colors duration-100 {($settings?.highContrastMode ??
											false)
												? 'text-base-700 hover:bg-base-200 hover:text-base-900 dark:text-base-300 dark:hover:bg-base-800 dark:hover:text-base-100'
												: 'text-base-500 hover:bg-base-50/40 hover:text-base-900 dark:text-base-400 dark:hover:bg-base-800/40 dark:hover:text-base-100'}"
											itemClass="flex h-[1.6875rem] w-full cursor-pointer items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] capitalize {($settings?.highContrastMode ??
											false)
												? 'hover:bg-base-200 hover:text-base-900 dark:hover:bg-base-800 dark:hover:text-base-100'
												: 'hover:bg-base-50/40 hover:text-base-900 dark:hover:bg-base-800/40 dark:hover:text-base-100'}"
											contentClass="min-w-36 model-selector-child-menu"
											onChange={setModelFilter}
										/>
									{/if}

									{#if $user?.role === 'admin'}
										<Tooltip content={$i18n.t('Settings')}>
											<button
												type="button"
												class="focus-ring flex {($settings?.highContrastMode ?? false)
													? 'size-6'
													: 'h-[1.375rem] w-5'} shrink-0 items-center justify-center rounded-lg transition-colors duration-100 {($settings?.highContrastMode ??
												false)
													? 'text-base-700 hover:bg-base-200 hover:text-base-900 dark:text-base-300 dark:hover:bg-base-800 dark:hover:text-base-100'
													: 'text-base-500 hover:bg-base-50/40 hover:text-base-900 dark:text-base-400 dark:hover:bg-base-800/40 dark:hover:text-base-100'}"
												aria-label={$i18n.t('Settings')}
												on:click={() => {
													show = false;
													showSettings.set('admin:connections');
												}}
											>
												<Cog6 className="size-3" />
											</button>
										</Tooltip>
									{/if}
								</div>
							{/if}
						</div>
					{/if}

					<div class="sr-only" aria-live="polite" aria-atomic="true">
						{#if sanitizedSearchValue}
							{filteredItems.length === 0
								? $i18n.t('No results found')
								: filteredItems.length === 1
									? $i18n.t('1 item')
									: $i18n.t('{{count}} items', { count: filteredItems.length })}
						{/if}
					</div>

					<div class="group relative flex min-h-0 flex-1 flex-col">
						{#if filteredItems.length === 0}
							{#if items.length === 0 && $user?.role === 'admin'}
								<div
									class="my-2 flex w-full flex-col items-start justify-center px-4 py-3 text-start"
								>
									<div
										class="mb-0.5 text-xs font-normal leading-4 text-base-800 dark:text-base-100"
									>
										{$i18n.t('No models available')}
									</div>
									<div class="w-full text-[0.6875rem] leading-3.5 text-base-500 dark:text-base-400">
										{$i18n.t('Connect to an AI provider to start chatting')}
									</div>
									<button
										type="button"
										class="focus-ring mt-3 rounded-lg px-0 py-1 text-[0.6875rem] font-normal leading-none text-base-600 underline-offset-2 transition-colors duration-100 hover:text-base-800 hover:underline focus:outline-hidden focus:underline dark:text-base-300 dark:hover:text-base-100"
										on:click={() => {
											show = false;
											showSettings.set('admin:connections');
										}}
									>
										{$i18n.t('Manage Connections')}
									</button>
								</div>
							{:else}
								<div class="">
									<div
										class="flex min-h-8 items-center rounded-xl px-2 text-[0.8125rem] text-base-700 dark:text-base-100"
									>
										{$i18n.t('No results found')}
									</div>
								</div>
							{/if}
						{:else}
							<!-- svelte-ignore a11y-no-static-element-interactions -->
							<div
								class="min-h-0 flex-1 overflow-y-auto"
								style="max-height: 18rem;"
								id="model-selector-list"
								role="listbox"
								aria-label={$i18n.t('Available models')}
								bind:this={listContainer}
								use:trackListViewport
								on:scroll={() => {
									listScrollTop = listContainer.scrollTop;
								}}
							>
								<div style="height: {rows[visibleStart]?.top ?? 0}px;" />
								{#each rows.slice(visibleStart, visibleEnd) as { connectionName, item, index, height } (item ? `model:${item.value}` : `connection:${connectionName}`)}
									{#if item}
										<ModelItem
											onComment={(request) => (comments = request)}
											bind:selectedModelIdx
											{item}
											{index}
											value={primaryValue}
											{pinModelHandler}
											{unloadModelHandler}
											{deleteModelHandler}
											{selectionOnly}
											{compareEnabled}
											{selectedValues}
											onClick={() => {
												selectItem(item, index);
											}}
											onEdit={() => {
												show = false;
											}}
										/>
									{:else}
										<div
											role="presentation"
											style="height: {height}px;"
											class="flex select-none items-end px-2 pb-1 text-[0.6875rem] text-base-500 dark:text-base-400"
										>
											<div class="truncate">{connectionName}</div>
										</div>
									{/if}
								{/each}
								<div style="height: {listHeight - (rows[visibleEnd]?.top ?? listHeight)}px;" />
							</div>
						{/if}

						{#each downloadTargets as target, targetIndex (target.id)}
							{#if target.download}
								<Tooltip
									content={target.download?.digest && target.download.digest !== 'downloading'
										? target.download.digest
										: searchValue}
									placement="top-start"
								>
									<div
										id="model-option-{filteredItems.length + targetIndex}"
										role="option"
										aria-selected={selectedModelIdx === filteredItems.length + targetIndex}
										data-arrow-selected={selectedModelIdx === filteredItems.length + targetIndex}
										class="flex h-8 w-full select-none items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] font-normal text-base-700 outline-hidden transition-colors duration-75 dark:text-base-100 {selectedModelIdx ===
										filteredItems.length + targetIndex
											? ($settings?.highContrastMode ?? false)
												? 'bg-base-200 dark:bg-base-800'
												: 'bg-base-50/70 dark:bg-base-800/60'
											: ''}"
									>
										<Spinner className="size-3 shrink-0 text-base-400 dark:text-base-500" />
										<div class="min-w-0 flex-1 truncate">
											{$i18n.t('Downloading "{{searchValue}}"', { searchValue: searchValue })}
										</div>
										{#if 'pullProgress' in target.download}
											<div
												class="shrink-0 text-[0.6875rem] tabular-nums text-base-500 dark:text-base-400"
											>
												{target.download.pullProgress}%
											</div>
										{/if}
										<button
											class="focus-ring flex size-4 shrink-0 items-center justify-center rounded text-base-400 hover:text-base-600 dark:text-base-500 dark:hover:text-base-300"
											aria-label={$i18n.t('Cancel download of {{model}}', { model: searchValue })}
											on:click|stopPropagation={() => {
												cancelModelPullHandler(target.poolKey);
											}}
										>
											<svg
												class="size-2.5"
												aria-hidden="true"
												xmlns="http://www.w3.org/2000/svg"
												width="24"
												height="24"
												fill="currentColor"
												viewBox="0 0 24 24"
											>
												<path
													stroke="currentColor"
													stroke-linecap="round"
													stroke-linejoin="round"
													stroke-width="2.5"
													d="M6 18 17.94 6M18 18 6.06 6"
												/>
											</svg>
										</button>
									</div>
								</Tooltip>
							{:else}
								<Tooltip content={target.actionLabel} placement="top-start">
									<button
										type="button"
										id="model-option-{filteredItems.length + targetIndex}"
										role="option"
										aria-selected={selectedModelIdx === filteredItems.length + targetIndex}
										data-arrow-selected={selectedModelIdx === filteredItems.length + targetIndex}
										class="focus-ring flex h-8 w-full cursor-pointer select-none items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] font-normal text-base-700 outline-hidden transition-colors duration-75 dark:text-base-100 {($settings?.highContrastMode ??
										false)
											? 'hover:bg-base-200 dark:hover:bg-base-800'
											: 'hover:bg-base-50/40 dark:hover:bg-base-800/40'} {selectedModelIdx ===
										filteredItems.length + targetIndex
											? ($settings?.highContrastMode ?? false)
												? 'bg-base-200 dark:bg-base-800'
												: 'bg-base-50/70 dark:bg-base-800/60'
											: ''}"
										on:click={() => {
											downloadModelHandler(target);
										}}
									>
										<Download className="size-3.5 shrink-0 text-base-400 dark:text-base-500" />
										<div class="min-w-0 flex-1 truncate">
											{$i18n.t('Download "{{searchValue}}"', { searchValue: searchValue })}
										</div>
										<div
											class="shrink-0 truncate text-[0.6875rem] text-base-500 dark:text-base-400"
										>
											{target.label}
										</div>
									</button>
								</Tooltip>
							{/if}
						{/each}

						{#each selectionOnly ? [] : Object.keys($MODEL_DOWNLOAD_POOL).filter((model) => !activeDownloadKeys.has(model)) as model}
							{@const download = $MODEL_DOWNLOAD_POOL[model]}
							{@const downloadName = download?.model ?? model}
							<Tooltip
								content={download?.digest && download.digest !== 'downloading'
									? download.digest
									: downloadName}
								placement="top-start"
							>
								<div
									class="flex h-8 w-full select-none items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] font-normal text-base-700 outline-hidden transition-colors duration-75 dark:text-base-100"
								>
									<Spinner className="size-3 shrink-0 text-base-400 dark:text-base-500" />
									<div class="min-w-0 flex-1 truncate">
										{$i18n.t('Downloading "{{name}}"', {
											name: downloadName
										})}{download?.providerLabel
											? ` ${$i18n.t('from {{provider}}', { provider: download.providerLabel })}`
											: ''}
									</div>
									{#if 'pullProgress' in download}
										<div
											class="shrink-0 text-[0.6875rem] tabular-nums text-base-500 dark:text-base-400"
										>
											{download.pullProgress}%
										</div>
									{/if}
									<button
										class="focus-ring flex size-4 shrink-0 items-center justify-center rounded text-base-400 hover:text-base-600 dark:text-base-500 dark:hover:text-base-300"
										aria-label={$i18n.t('Cancel download of {{model}}', { model: downloadName })}
										on:click|stopPropagation={() => {
											cancelModelPullHandler(model);
										}}
									>
										<svg
											class="size-2.5"
											aria-hidden="true"
											xmlns="http://www.w3.org/2000/svg"
											width="24"
											height="24"
											fill="currentColor"
											viewBox="0 0 24 24"
										>
											<path
												stroke="currentColor"
												stroke-linecap="round"
												stroke-linejoin="round"
												stroke-width="2.5"
												d="M6 18 17.94 6M18 18 6.06 6"
											/>
										</svg>
									</button>
								</div>
							</Tooltip>
						{/each}
					</div>

					{#if showSetDefault && $visibleControls['models.set_default']}
						<div
							class="flex shrink-0 items-center justify-end px-2 leading-none {($settings?.highContrastMode ??
							false)
								? ''
								: 'py-1'}"
						>
							<button
								type="button"
								class="focus-ring {($settings?.highContrastMode ?? false)
									? 'inline-flex min-h-6 items-center'
									: ''} text-[0.65rem] font-normal leading-none text-base-500 underline-offset-2 transition-colors duration-100 hover:text-base-700 hover:underline dark:text-base-500 dark:hover:text-base-300"
								on:click|stopPropagation={setDefaultHandler}
							>
								{$i18n.t('Set as default')}
							</button>
						</div>
					{:else}
						<div class="shrink-0 pb-1"></div>
					{/if}

					<div class="hidden w-[42rem]" />
					<div class="hidden w-[28rem]" />
					<div class="hidden w-[24rem]" />
					<div class="hidden w-[22rem]" />
					<div class="hidden w-[20rem]" />
				</slot>
			</div>
		</div>
	{/if}
</div>

<Comments modal bind:view={comments} />
