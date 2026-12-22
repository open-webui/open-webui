<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { toast } from 'svelte-sonner';
	import { getContext } from 'svelte';
	const i18n: any = getContext('i18n');

	import { models, MODEL_DOWNLOAD_POOL, settings } from '$lib/stores';
	import { formatFileSize, splitStream } from '$lib/utils';

	import {
		createModel,
		deleteModel,
		downloadModel,
		pullModel,
		uploadModel,
		getOllamaModels,
		showOllamaModel
	} from '$lib/apis/ollama';
	import { getModels } from '$lib/apis';

	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import ModelMetadata, {
		fromOllama,
		type Entry
	} from '$lib/components/common/ModelMetadata.svelte';
	import ModelDeleteConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import ExperimentalBadge from '$lib/components/common/ExperimentalBadge.svelte';
	import ArrowPath from '$lib/components/icons/ArrowPath.svelte';
	import ArrowUpTray from '$lib/components/icons/ArrowUpTray.svelte';
	import Cube from '$lib/components/icons/Cube.svelte';
	import Download from '$lib/components/icons/Download.svelte';
	import GarbageBin from '$lib/components/icons/GarbageBin.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';

	// Two panes like the Vector Database explorer. Left: pull by tag (typing also filters the models), downloads,
	// the instance's models, then create and upload. Right: the chosen model, or the create or upload form.
	// The host modal puts its title (and any instance picker) in the `header` slot.
	export let urlIdx: number | null = null;
	export let onClose: () => void = () => {};

	let modelUploadInputElement: HTMLInputElement;
	let showModelDeleteConfirm = false;

	let loading = true;

	let ollamaModels = [];

	let view: '' | 'model' | 'create' | 'upload' = '';
	let selectedId = '';

	let updateModelId = null;
	let updateProgress = null;
	let updateModelsControllers = {};
	let updateCancelled = false;

	const MAX_PARALLEL_DOWNLOADS = 3;

	let modelLoading = false;
	let modelTag = '';

	let createModelLoading = false;
	let createModelName = '';
	let createModelObject = '';

	let createModelDigest = '';
	let createModelPullProgress = null;

	let modelUploadMode = 'file';
	let modelInputFile: File[] | null = null;
	let modelFileUrl = '';
	let modelFileDigest = '';

	let uploadProgress = null;
	let uploadMessage = '';

	let deleteModelTag = '';

	$: tag = modelTag.trim().replace(/^ollama\s+(run|pull)\s+/, '');
	$: filtered = (ollamaModels ?? []).filter((model) =>
		(model.name ?? '').toLowerCase().includes(tag.toLowerCase())
	);
	$: selected = view === 'model' ? (ollamaModels ?? []).find((m) => m.id === selectedId) : null;

	// What Ollama's /api/show reports for the chosen model, after what its model list says.
	let info: any = null;
	let infoId = '';
	$: if (selected && selected.id !== infoId) loadInfo(selected.id);
	$: metadata = info ? fromOllama(info) : { tags: [], sections: [], texts: [] };
	$: listed = selected
		? ([
				[$i18n.t('Size'), formatFileSize(selected.size)],
				...(selected.modified_at
					? [[$i18n.t('Last Modified'), new Date(selected.modified_at).toLocaleString()]]
					: []),
				...(selected.digest ? [['digest', selected.digest]] : [])
			] as Entry[])
		: [];

	const loadInfo = async (id: string) => {
		infoId = id;
		info = null;
		const found = await showOllamaModel(getAccessToken(), id, urlIdx).catch((error) => {
			if (infoId === id) toast.error(`${error}`);
			return null;
		});
		if (infoId === id) info = found;
	};
	// What is downloading: Update All's current model, then each pull.
	$: pulls = [
		...(updateModelId
			? [
					{
						name: updateModelId,
						label: $i18n.t('Updating "{{modelId}}"', { modelId: updateModelId }),
						percent: updateProgress ?? 0,
						stop: () => cancelUpdateModelHandler(updateModelId)
					}
				]
			: []),
		...Object.keys($MODEL_DOWNLOAD_POOL).map((name) => ({
			name,
			label: name,
			percent: $MODEL_DOWNLOAD_POOL[name]?.pullProgress ?? 0,
			stop: () => cancelModelPullHandler(name)
		}))
	];

	const inputClass =
		'h-7 w-full rounded-lg border border-base-100/50 bg-base-50/40 px-2.5 text-start text-xs text-base-700 outline-hidden transition-colors focus:border-blue-400 disabled:opacity-50 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:focus:border-blue-500';
	const textareaClass =
		'w-full rounded-lg border border-base-100/50 bg-base-50/40 px-2.5 py-2 text-xs text-base-700 outline-hidden transition-colors focus:border-blue-400 disabled:opacity-50 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:focus:border-blue-500';
	const buttonClass =
		'inline-flex h-7 items-center justify-center gap-1.5 rounded-lg border border-base-100/50 bg-base-50/40 px-2.5 text-xs text-base-700 transition-colors hover:bg-base-1000/[0.035] disabled:cursor-not-allowed disabled:opacity-50 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:hover:bg-base-0/[0.06]';
	const label = 'px-2 pb-1 pt-2 text-xs text-base-500 dark:text-base-400';
	const row =
		'flex h-7 w-full shrink-0 items-center gap-2 rounded-lg px-2 text-xs transition-colors duration-75';
	// Matches the Vector Database explorer's rows
	const activeClass = (active: boolean) =>
		active
			? 'text-base-900 dark:text-base-0 bg-base-1000/[0.035] dark:bg-base-0/[0.045]'
			: 'text-base-700 hover:text-base-900 dark:text-base-300 dark:hover:text-base-100';

	const refresh = async () => {
		infoId = ''; // an update or re-create changes what /api/show reports
		ollamaModels = await getOllamaModels(getAccessToken(), urlIdx).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
	};

	const updateModelsHandler = async () => {
		updateCancelled = false;
		let failed = false;
		toast.info('Checking for model updates...');

		for (const model of ollamaModels) {
			if (updateCancelled) {
				break;
			}

			updateModelId = model.id;
			try {
				const [res, controller] = await pullModel(getAccessToken(), model.id, urlIdx);
				updateModelsControllers = { ...updateModelsControllers, [model.id]: controller };

				const reader = res.body
					.pipeThrough(new TextDecoderStream())
					.pipeThrough(splitStream('\n'))
					.getReader();

				while (true) {
					const { value, done } = await reader.read();
					if (done) break;

					for (const line of value.split('\n')) {
						if (line === '') continue;

						const data = JSON.parse(line);
						if (data.error || data.detail) {
							throw data.error ?? data.detail;
						}
						if (data.status && data.digest) {
							updateProgress = data.completed
								? Math.round((data.completed / data.total) * 1000) / 10
								: 100;
						}
					}
				}
			} catch (err) {
				if (err.name !== 'AbortError') {
					failed = true;
					toast.error(`${model.id}: ${err}`);
				}
			}

			delete updateModelsControllers[model.id];
			updateModelsControllers = { ...updateModelsControllers };
		}

		if (updateCancelled) {
			toast.info('Model update cancelled');
		} else if (!failed) {
			toast.success('All models are up to date');
		}
		updateModelId = null;
		updateProgress = null;
		await refresh();
	};

	// Pulls the typed tag, or the given one (Update on a model pulls its own tag again).
	const pullModelHandler = async (value: string = modelTag) => {
		const sanitizedModelTag = value.trim().replace(/^ollama\s+(run|pull)\s+/, '');
		if ($MODEL_DOWNLOAD_POOL[sanitizedModelTag]) {
			toast.error(
				$i18n.t(`Model '{{modelTag}}' is already in queue for downloading.`, {
					modelTag: sanitizedModelTag
				})
			);
			return;
		}
		if (Object.keys($MODEL_DOWNLOAD_POOL).length === MAX_PARALLEL_DOWNLOADS) {
			toast.error(
				$i18n.t('Maximum of 3 models can be downloaded simultaneously. Please try again later.')
			);
			return;
		}

		modelLoading = true;
		const [res, controller] = await pullModel(getAccessToken(), sanitizedModelTag, urlIdx).catch(
			(error) => {
				if (error.name !== 'AbortError') {
					toast.error(`${error}`);
				}
				return [null, null];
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
				} catch (err) {
					if (err.name !== 'AbortError') {
						console.error(err);
						if (typeof err !== 'string') {
							err = err.message;
						}

						toast.error(`${err}`);
					} else {
						break;
					}
				}
			}

			if ($MODEL_DOWNLOAD_POOL[sanitizedModelTag]?.done) {
				toast.success(
					$i18n.t(`Model '{{modelName}}' has been successfully downloaded.`, {
						modelName: sanitizedModelTag
					})
				);

				models.set(await getModels(getAccessToken()));
				if (tag === sanitizedModelTag) modelTag = '';
				await refresh();
			} else {
				toast.error($i18n.t('Download canceled'));
			}

			delete $MODEL_DOWNLOAD_POOL[sanitizedModelTag];

			MODEL_DOWNLOAD_POOL.set({
				...$MODEL_DOWNLOAD_POOL
			});
		}

		modelLoading = false;
	};

	const uploadModelHandler = async () => {
		modelLoading = true;

		let uploaded = false;
		let fileResponse = null;

		if (modelUploadMode === 'file') {
			const file = modelInputFile ? modelInputFile[0] : null;

			if (file) {
				uploadMessage = 'Uploading...';

				fileResponse = await uploadModel(getAccessToken(), file, urlIdx).catch((error) => {
					toast.error(`${error}`);
					return null;
				});
			}
		} else {
			uploadProgress = 0;
			fileResponse = await downloadModel(getAccessToken(), modelFileUrl, urlIdx).catch((error) => {
				toast.error(`${error}`);
				return null;
			});
		}

		if (fileResponse && fileResponse.ok) {
			const reader = fileResponse.body
				.pipeThrough(new TextDecoderStream())
				.pipeThrough(splitStream('\n'))
				.getReader();

			while (true) {
				const { value, done } = await reader.read();
				if (done) break;

				try {
					let lines = value.split('\n');

					for (const line of lines) {
						if (line !== '') {
							let data = JSON.parse(line.replace(/^data: /, ''));

							if (data.progress) {
								if (uploadMessage) {
									uploadMessage = '';
								}
								uploadProgress = data.progress;
							}

							if (data.error) {
								throw data.error;
							}

							if (data.done) {
								modelFileDigest = data.blob;
								uploaded = true;
							}
						}
					}
				} catch (err) {
					console.error(err);
					toast.error(`${err}`);
				}
			}
		} else {
			const error = await fileResponse?.json();
			toast.error(error?.detail ?? error);
		}

		if (uploaded) {
			toast.success($i18n.t('Model created successfully!'));
		}

		modelFileUrl = '';

		if (modelUploadInputElement) {
			modelUploadInputElement.value = '';
		}
		modelInputFile = null;
		modelLoading = false;
		uploadProgress = null;

		models.set(await getModels(getAccessToken()));
		await refresh();
	};

	const deleteModelHandler = async () => {
		const res = await deleteModel(getAccessToken(), deleteModelTag, urlIdx).catch((error) => {
			toast.error(`${error}`);
		});

		if (res) {
			toast.success($i18n.t(`Deleted {{deleteModelTag}}`, { deleteModelTag }));
			if (selectedId === deleteModelTag) view = '';
		}

		deleteModelTag = '';
		models.set(await getModels(getAccessToken()));
		await refresh();
	};

	const cancelUpdateModelHandler = async (model: string) => {
		const controller = updateModelsControllers[model];
		if (controller) {
			controller.abort();
			updateCancelled = true;
		}
	};

	const cancelModelPullHandler = async (model: string) => {
		const { reader, abortController } = $MODEL_DOWNLOAD_POOL[model];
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
		}
	};

	const createModelHandler = async () => {
		createModelLoading = true;

		let modelObject = {};
		// parse createModelObject
		try {
			modelObject = JSON.parse(createModelObject);
		} catch (error) {
			toast.error(`${error}`);
			createModelLoading = false;
			return;
		}

		const res = await createModel(
			getAccessToken(),
			{
				model: createModelName,
				...modelObject
			},
			urlIdx
		).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res && !res.ok) {
			createModelLoading = false;
			const error = await res.json();
			toast.error(error.detail);
			return;
		}

		if (res && res.ok) {
			const reader = res.body
				.pipeThrough(new TextDecoderStream())
				.pipeThrough(splitStream('\n'))
				.getReader();

			while (true) {
				const { value, done } = await reader.read();
				if (done) break;

				try {
					let lines = value.split('\n');

					for (const line of lines) {
						if (line !== '') {
							let data = JSON.parse(line);

							if (data.error) {
								throw data.error;
							}
							if (data.detail) {
								throw data.detail;
							}

							if (data.status) {
								if (
									!data.digest &&
									!data.status.includes('writing') &&
									!data.status.includes('sha256')
								) {
									toast.success(data.status);
								} else {
									if (data.digest) {
										createModelDigest = data.digest;

										if (data.completed) {
											createModelPullProgress =
												Math.round((data.completed / data.total) * 1000) / 10;
										} else {
											createModelPullProgress = 100;
										}
									}
								}
							}
						}
					}
				} catch (err) {
					console.error(err);
					toast.error(`${err}`);
				}
			}
		}

		models.set(await getModels(getAccessToken()));
		await refresh();

		createModelLoading = false;

		createModelName = '';
		createModelObject = '';
		createModelDigest = '';
		createModelPullProgress = null;
	};

	const init = async () => {
		loading = true;
		view = '';
		await refresh();
		loading = false;
	};

	$: if (urlIdx !== null) {
		init();
	}
</script>

<ModelDeleteConfirmDialog
	bind:show={showModelDeleteConfirm}
	on:confirm={() => {
		deleteModelHandler();
	}}
/>

<div class="flex h-[70dvh] min-h-0 flex-col md:flex-row dark:text-base-200">
	<div
		class="flex h-2/5 min-h-0 shrink-0 flex-col border-b border-base-50 dark:border-base-850/30 md:h-auto md:w-1/3 md:border-b-0 md:border-e md:bg-base-50 md:dark:bg-base-950"
	>
		<slot name="header" />

		<div class="flex min-w-0 items-center gap-1.5 px-4 pb-2">
			<Download className="size-3.5 shrink-0 text-base-400 dark:text-base-600" />
			<input
				class="min-w-0 flex-1 bg-transparent py-0.5 text-xs text-base-700 outline-hidden placeholder:text-base-300 dark:text-base-300 dark:placeholder:text-base-700"
				bind:value={modelTag}
				placeholder={$i18n.t('Pull a model from Ollama.com')}
				aria-label={$i18n.t('Pull a model from Ollama.com')}
				autocomplete="off"
				spellcheck="false"
				on:keydown={(e) => {
					if (e.key === 'Enter' && tag && !modelLoading) pullModelHandler();
				}}
			/>
			{#if modelLoading}
				<Spinner className="size-3 shrink-0" />
			{:else if modelTag}
				<button
					class="shrink-0 rounded-lg p-0.5 text-base-400 transition-colors hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
					type="button"
					aria-label={$i18n.t('Clear search')}
					on:click={() => (modelTag = '')}
				>
					<XMark className="size-3" strokeWidth="2" />
				</button>
			{/if}
		</div>

		<div class="min-h-0 flex-1 overflow-y-auto px-2 pb-2 scrollbar-hover">
			{#if tag}
				<button
					class="{row} text-start {activeClass(false)} disabled:opacity-50"
					type="button"
					disabled={modelLoading}
					on:click={() => pullModelHandler()}
				>
					<Download className="size-3.5 shrink-0" />
					<span class="min-w-0 flex-1 truncate"
						>{$i18n.t('Pull "{{searchValue}}" from Ollama.com', { searchValue: tag })}</span
					>
				</button>
			{/if}

			{#if pulls.length}
				<div class={label}>{$i18n.t('Downloading')}</div>
				{#each pulls as pull (pull.label)}
					<div class="{row} text-base-700 dark:text-base-300">
						<span class="min-w-0 flex-1 truncate" title={pull.name}>{pull.label}</span>
						<span class="shrink-0 tabular-nums text-[0.6875rem] text-base-500 dark:text-base-400"
							>{pull.percent}%</span
						>
						<svg
							class="size-3.5 shrink-0 -rotate-90"
							viewBox="0 0 24 24"
							fill="none"
							stroke-width="3"
							role="progressbar"
							aria-label={pull.name}
							aria-valuemin={0}
							aria-valuemax={100}
							aria-valuenow={Math.round(pull.percent)}
						>
							<circle cx="12" cy="12" r="9" class="stroke-base-200 dark:stroke-base-700" />
							<circle
								cx="12"
								cy="12"
								r="9"
								pathLength="100"
								stroke-dasharray={`${pull.percent} 100`}
								stroke-linecap="round"
								class="stroke-base-500 transition-all dark:stroke-base-400"
							/>
						</svg>
						<button
							class="shrink-0 text-base-500 hover:text-base-900 dark:hover:text-base-100"
							type="button"
							on:click={pull.stop}>{$i18n.t('Stop')}</button
						>
					</div>
				{/each}
			{/if}

			<div class="flex items-center justify-between gap-2 {label}">
				<span>{$i18n.t('Models')}</span>
				{#if ollamaModels?.length}
					<Tooltip content={$i18n.t('Update All Models')}>
						<button
							class="flex text-base-400 transition-colors hover:text-base-900 disabled:opacity-50 dark:hover:text-base-100"
							type="button"
							aria-label={$i18n.t('Update All Models')}
							disabled={updateModelId !== null}
							on:click={updateModelsHandler}
						>
							<ArrowPath className="size-3" strokeWidth="2" />
						</button>
					</Tooltip>
				{/if}
			</div>
			{#if loading}
				<div class="flex min-h-20 items-center justify-center">
					<Spinner className="size-5" />
				</div>
			{:else if ollamaModels === null}
				<div class="px-2 py-1.5 text-xs text-base-500 dark:text-base-400">
					{$i18n.t('Failed to fetch models')}
				</div>
			{:else}
				{#each filtered as model (model.id)}
					<div class="group {row} {activeClass(view === 'model' && selectedId === model.id)}">
						<button
							aria-current={view === 'model' && selectedId === model.id ? 'true' : undefined}
							class="flex min-w-0 flex-1 items-center gap-2 text-start"
							type="button"
							title={model.name}
							on:click={() => {
								selectedId = model.id;
								view = 'model';
							}}
						>
							<Cube className="size-3.5 shrink-0" />
							<span class="min-w-0 flex-1 truncate">{model.name}</span>
							<span class="shrink-0 tabular-nums text-[0.6875rem] text-base-500 dark:text-base-400"
								>{formatFileSize(model.size)}</span
							>
						</button>
						<Tooltip content={$i18n.t('Delete')}>
							<button
								class="flex shrink-0 text-base-400 opacity-0 transition hover:text-base-900 focus-visible:opacity-100 group-hover:opacity-100 dark:hover:text-base-100"
								type="button"
								aria-label={`${$i18n.t('Delete')}: ${model.name}`}
								on:click={() => {
									deleteModelTag = model.id;
									showModelDeleteConfirm = true;
								}}
							>
								<GarbageBin className="size-3.5" />
							</button>
						</Tooltip>
					</div>
				{:else}
					<div class="px-2 py-1.5 text-xs text-base-500 dark:text-base-400">
						{tag ? $i18n.t('No results found') : $i18n.t('No models found')}
					</div>
				{/each}
			{/if}
		</div>

		<div class="shrink-0 px-2 pb-2">
			<button
				aria-current={view === 'create' ? 'true' : undefined}
				class="{row} text-start {activeClass(view === 'create')}"
				type="button"
				on:click={() => (view = 'create')}
			>
				<Plus className="size-3.5 shrink-0" />
				<span class="min-w-0 truncate">{$i18n.t('Create a model')}</span>
			</button>
			<button
				aria-current={view === 'upload' ? 'true' : undefined}
				class="{row} text-start {activeClass(view === 'upload')}"
				type="button"
				on:click={() => (view = 'upload')}
			>
				<ArrowUpTray className="size-3.5 shrink-0" />
				<span class="min-w-0 truncate">{$i18n.t('Upload a GGUF model')}</span>
				<ExperimentalBadge />
			</button>
		</div>
	</div>

	<div class="flex min-h-0 min-w-0 flex-1 flex-col">
		<div class="flex items-start justify-between gap-2 px-5 pb-2 pt-3 dark:text-base-100">
			<div class="min-w-0">
				{#if selected}
					<h2 class="truncate text-sm font-medium" title={selected.name}>{selected.name}</h2>
					<div class="truncate text-xs text-base-500">
						{[
							info?.details?.family || selected.details?.family,
							info?.details?.parameter_size || selected.details?.parameter_size,
							info?.details?.quantization_level || selected.details?.quantization_level
						]
							.filter(Boolean)
							.join(' · ')}
					</div>
				{:else if view === 'create'}
					<h2 class="text-sm font-medium">{$i18n.t('Create a model')}</h2>
				{:else if view === 'upload'}
					<h2 class="flex items-center gap-1.5 text-sm font-medium">
						{$i18n.t('Upload a GGUF model')}
						<ExperimentalBadge />
					</h2>
				{/if}
			</div>
			<div class="flex shrink-0 items-center gap-1">
				{#if selected}
					<Tooltip content={$i18n.t('Update')}>
						<button
							class="flex rounded-lg {($settings?.highContrastMode ?? false)
								? 'p-[0.3125rem]'
								: 'p-1'} text-base-500 transition hover:text-base-700 disabled:opacity-50 dark:text-base-400 dark:hover:text-base-200"
							type="button"
							aria-label={$i18n.t('Update')}
							disabled={modelLoading}
							on:click={() => pullModelHandler(selected.id)}
						>
							<ArrowPath className="size-3.5" />
						</button>
					</Tooltip>
					<Tooltip content={$i18n.t('Delete')}>
						<button
							class="flex rounded-lg {($settings?.highContrastMode ?? false)
								? 'p-[0.3125rem]'
								: 'p-1'} text-base-500 transition hover:text-base-700 disabled:opacity-50 dark:text-base-400 dark:hover:text-base-200"
							type="button"
							aria-label={$i18n.t('Delete')}
							on:click={() => {
								deleteModelTag = selected.id;
								showModelDeleteConfirm = true;
							}}
						>
							<GarbageBin className="size-3.5" />
						</button>
					</Tooltip>
				{/if}
				<button
					class="rounded-lg {($settings?.highContrastMode ?? false)
						? 'p-1'
						: 'py-1'} text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200"
					aria-label={$i18n.t('Close')}
					type="button"
					on:click={onClose}
				>
					<XMark className="size-4" />
				</button>
			</div>
		</div>

		<div class="min-h-0 flex-1 overflow-y-auto px-5 pb-5 scrollbar-hover">
			{#if selected}
				<ModelMetadata
					tags={metadata.tags}
					sections={[
						{ title: '', entries: [...listed, ...(metadata.sections[0]?.entries ?? [])] },
						...metadata.sections.slice(1)
					]}
					texts={metadata.texts}
				/>
				{#if info === null}
					<div class="flex min-h-20 items-center justify-center">
						<Spinner className="size-5" />
					</div>
				{/if}
			{:else if view === 'create'}
				<div class="flex flex-col gap-2">
					<input
						class={inputClass}
						aria-label={$i18n.t('Create a model')}
						placeholder={$i18n.t('Enter model tag (e.g. {{modelTag}})', {
							modelTag: 'my-modelfile'
						})}
						bind:value={createModelName}
						disabled={createModelLoading}
					/>
					<textarea
						bind:value={createModelObject}
						class="{textareaClass} resize-none font-mono scrollbar-hidden"
						rows="10"
						aria-label={$i18n.t('Model JSON')}
						placeholder={`e.g. {"model": "my-modelfile", "from": "ollama:7b"})`}
						disabled={createModelLoading}
					></textarea>
					<div class="flex justify-end">
						<button
							class={buttonClass}
							type="button"
							disabled={createModelLoading ||
								createModelName.trim() === '' ||
								createModelObject.trim() === ''}
							on:click={createModelHandler}
						>
							{#if createModelLoading}<Spinner className="size-3.5" />{/if}
							{$i18n.t('Create')}
						</button>
					</div>

					{#if createModelDigest !== ''}
						<div class="flex min-w-0 items-center gap-2 text-xs text-base-700 dark:text-base-300">
							<span class="min-w-0 flex-1 truncate" title={createModelDigest}
								>{createModelName}</span
							>
							<span class="shrink-0 tabular-nums text-[0.6875rem] text-base-500 dark:text-base-400"
								>{createModelPullProgress ?? 0}%</span
							>
							<svg
								class="size-3.5 shrink-0 -rotate-90"
								viewBox="0 0 24 24"
								fill="none"
								stroke-width="3"
								role="progressbar"
								aria-label={createModelName}
								aria-valuemin={0}
								aria-valuemax={100}
								aria-valuenow={Math.round(createModelPullProgress ?? 0)}
							>
								<circle cx="12" cy="12" r="9" class="stroke-base-200 dark:stroke-base-700" />
								<circle
									cx="12"
									cy="12"
									r="9"
									pathLength="100"
									stroke-dasharray={`${createModelPullProgress ?? 0} 100`}
									stroke-linecap="round"
									class="stroke-base-500 transition-all dark:stroke-base-400"
								/>
							</svg>
						</div>
					{/if}
				</div>
			{:else if view === 'upload'}
				<form class="flex flex-col gap-2" on:submit|preventDefault={uploadModelHandler}>
					<div class="flex gap-1">
						{#each [['file', $i18n.t('File Mode')], ['url', $i18n.t('URL Mode')]] as [mode, name] (mode)}
							<button
								aria-pressed={modelUploadMode === mode}
								class="h-7 rounded-lg px-2 text-xs transition-colors duration-75 {activeClass(
									modelUploadMode === mode
								)}"
								type="button"
								on:click={() => (modelUploadMode = mode)}>{name}</button
							>
						{/each}
					</div>

					{#if modelUploadMode === 'file'}
						<input
							bind:this={modelUploadInputElement}
							type="file"
							bind:files={modelInputFile}
							accept=".gguf,.safetensors"
							required
							hidden
						/>
						<button
							type="button"
							class="{inputClass} truncate"
							on:click={() => modelUploadInputElement.click()}
						>
							{#if modelInputFile && modelInputFile.length > 0}
								{modelInputFile[0].name}
							{:else}
								{$i18n.t('Click here to select')}
							{/if}
						</button>
					{:else}
						<input
							class={inputClass}
							type="url"
							required
							bind:value={modelFileUrl}
							aria-label={$i18n.t('Type Hugging Face Resolve (Download) URL')}
							placeholder={$i18n.t('Type Hugging Face Resolve (Download) URL')}
						/>
					{/if}

					<div class="flex items-center justify-between gap-2">
						<div class="text-xs text-base-500 dark:text-base-400">
							{$i18n.t('To access the GGUF models available for downloading,')}
							<a
								class="underline dark:text-base-300"
								href="https://huggingface.co/models?search=gguf"
								target="_blank"
								rel="noopener noreferrer">{$i18n.t('click here.')}</a
							>
						</div>
						<button
							class="{buttonClass} shrink-0"
							type="submit"
							disabled={modelLoading ||
								(modelUploadMode === 'file' ? !modelInputFile?.length : modelFileUrl === '')}
						>
							{#if modelLoading}<Spinner className="size-3.5" />{/if}
							{$i18n.t('Upload Model')}
						</button>
					</div>

					{#if uploadMessage || uploadProgress !== null}
						<div class="flex min-w-0 items-center gap-2 text-xs text-base-700 dark:text-base-300">
							<span class="min-w-0 flex-1 truncate" title={modelFileDigest}
								>{$i18n.t('Upload Progress')}</span
							>
							<span class="shrink-0 tabular-nums text-[0.6875rem] text-base-500 dark:text-base-400"
								>{uploadMessage || `${uploadProgress ?? 0}%`}</span
							>
							{#if uploadMessage}
								<Spinner className="size-3.5 shrink-0" />
							{:else}
								<svg
									class="size-3.5 shrink-0 -rotate-90"
									viewBox="0 0 24 24"
									fill="none"
									stroke-width="3"
									role="progressbar"
									aria-label={$i18n.t('Upload Progress')}
									aria-valuemin={0}
									aria-valuemax={100}
									aria-valuenow={Math.round(uploadProgress ?? 0)}
								>
									<circle cx="12" cy="12" r="9" class="stroke-base-200 dark:stroke-base-700" />
									<circle
										cx="12"
										cy="12"
										r="9"
										pathLength="100"
										stroke-dasharray={`${uploadProgress ?? 0} 100`}
										stroke-linecap="round"
										class="stroke-base-500 transition-all dark:stroke-base-400"
									/>
								</svg>
							{/if}
						</div>
					{/if}
				</form>
			{:else}
				<div
					class="flex h-full flex-col items-center justify-center gap-1 text-center text-xs text-base-500 dark:text-base-400"
				>
					<div>{$i18n.t('Select a model')}</div>
					<div>
						{$i18n.t('To access the available model names for downloading,')}
						<a
							class="underline dark:text-base-300"
							href="https://ollama.com/library"
							target="_blank"
							rel="noopener noreferrer">{$i18n.t('click here.')}</a
						>
					</div>
				</div>
			{/if}
		</div>
	</div>
</div>
