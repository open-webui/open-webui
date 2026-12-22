<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { toast } from 'svelte-sonner';
	import { config, models, settings } from '$lib/stores';
	import { getContext, onMount, tick } from 'svelte';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	import {
		getPipelineValves,
		getPipelineValvesSpec,
		updatePipelineValves,
		getPipelines,
		getModels,
		getPipelinesList,
		downloadPipeline,
		deletePipeline,
		uploadPipeline
	} from '$lib/apis';

	import Spinner from '$lib/components/common/Spinner.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import AdminSettingField from './AdminSettingField.svelte';
	import AdminSettingRow from './AdminSettingRow.svelte';
	import AdminSettingSection from './AdminSettingSection.svelte';
	import AdminSettingSaveButton from './AdminSettingSaveButton.svelte';
	import { getChangedKeys } from '$lib/utils';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';

	const i18n: Writable<i18nType> = getContext('i18n');

	export let saveHandler: Function;

	let downloading = false;
	let uploading = false;

	let pipelineFiles: any = null;

	let PIPELINES_LIST: any[] | null = null;
	let selectedPipelinesUrlIdx = '';

	let pipelines: any[] | null = null;

	let valves: any = null;
	let valves_spec: any = null;
	let selectedPipelineIdx = 0;
	let showDeleteConfirm = false;

	let savedConfig: Record<string, any> | null = null;

	export let dirty = false;
	$: dirty = getChangedKeys(savedConfig, valves).length > 0;
	$: settingLabels = Object.fromEntries(
		Object.entries(valves_spec?.properties ?? {}).map(([property, spec]: [string, any]) => [
			property,
			spec.title
		])
	);

	let pipelineDownloadUrl = '';
	const inputClass =
		'w-full h-7 rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';
	const actionButtonClass =
		'shrink-0 text-xs text-base-500 transition-colors hover:text-base-900 disabled:opacity-50 dark:text-base-500 dark:hover:text-base-0';
	const mutedMessageClass = 'text-xs text-base-400 dark:text-base-600';

	const updateHandler = async () => {
		if (!pipelines) {
			toast.error($i18n.t('No valves to update'));
			return;
		}

		const pipeline = pipelines[selectedPipelineIdx];

		if (pipeline && (pipeline?.valves ?? false)) {
			for (const property in valves_spec.properties) {
				if (valves_spec.properties[property]?.type === 'array') {
					valves[property] = (valves[property] ?? '').split(',').map((v: string) => v.trim());
				}
			}

			const res = await updatePipelineValves(
				getAccessToken(),
				pipeline.id,
				valves,
				selectedPipelinesUrlIdx
			).catch((error) => {
				toast.error(`${error}`);
			});

			if (res) {
				toast.success($i18n.t('Valves updated successfully'));
				setPipelines();
				models.set(await getModels(getAccessToken()));
				saveHandler();
			}
		} else {
			toast.error($i18n.t('No valves to update'));
		}
	};

	const getValves = async (idx: number) => {
		if (!pipelines?.[idx]) {
			return;
		}

		valves = null;
		valves_spec = null;
		savedConfig = null;

		valves_spec = await getPipelineValvesSpec(
			getAccessToken(),
			pipelines[idx].id,
			selectedPipelinesUrlIdx
		);
		valves = await getPipelineValves(getAccessToken(), pipelines[idx].id, selectedPipelinesUrlIdx);

		for (const property in valves_spec.properties) {
			if (valves_spec.properties[property]?.type === 'array') {
				valves[property] = valves[property].join(',');
			}
		}

		savedConfig = structuredClone(valves);
	};

	const setPipelines = async () => {
		pipelines = null;
		valves = null;
		valves_spec = null;
		savedConfig = null;

		if ((PIPELINES_LIST ?? []).length > 0) {
			console.debug(selectedPipelinesUrlIdx);
			const loadedPipelines = await getPipelines(getAccessToken(), selectedPipelinesUrlIdx);
			pipelines = loadedPipelines;

			if (loadedPipelines.length > 0) {
				selectedPipelineIdx = 0;
				await getValves(selectedPipelineIdx);
			}
		} else {
			pipelines = [];
		}
	};

	const addPipelineHandler = async () => {
		downloading = true;
		const res = await downloadPipeline(
			getAccessToken(),
			pipelineDownloadUrl,
			selectedPipelinesUrlIdx
		).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			toast.success($i18n.t('Pipeline downloaded successfully'));
			setPipelines();
			models.set(await getModels(getAccessToken()));
		}

		downloading = false;
	};

	const uploadPipelineHandler = async () => {
		uploading = true;

		if (pipelineFiles && pipelineFiles.length !== 0) {
			const file = pipelineFiles[0];

			console.log(file);

			const res = await uploadPipeline(getAccessToken(), file, selectedPipelinesUrlIdx).catch(
				(error) => {
					console.error(error);
					toast.error($i18n.t('Something went wrong :/'));
					return null;
				}
			);

			if (res) {
				toast.success($i18n.t('Pipeline downloaded successfully'));
				setPipelines();
				models.set(await getModels(getAccessToken()));
			}
		} else {
			toast.error($i18n.t('No file selected'));
		}

		pipelineFiles = null;
		const pipelineUploadInputElement = document.getElementById(
			'pipelines-upload-input'
		) as HTMLInputElement | null;

		if (pipelineUploadInputElement) {
			pipelineUploadInputElement.value = '';
		}

		uploading = false;
	};

	const deletePipelineHandler = async () => {
		const pipeline = pipelines?.[selectedPipelineIdx];
		if (!pipeline) {
			return;
		}

		const res = await deletePipeline(getAccessToken(), pipeline.id, selectedPipelinesUrlIdx).catch(
			(error) => {
				toast.error(`${error}`);
				return null;
			}
		);

		if (res) {
			toast.success($i18n.t('Pipeline deleted successfully'));
			setPipelines();
			models.set(await getModels(getAccessToken()));
		}
	};

	onMount(async () => {
		PIPELINES_LIST = await getPipelinesList(getAccessToken());
		console.log(PIPELINES_LIST);

		const pipelinesList = PIPELINES_LIST ?? [];
		if (pipelinesList.length > 0) {
			selectedPipelinesUrlIdx = pipelinesList[0]['idx'].toString();
		}

		await setPipelines();
	});
</script>

<form
	class="flex h-full flex-col justify-between text-sm"
	on:submit|preventDefault={async () => {
		updateHandler();
	}}
>
	<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
		{#if PIPELINES_LIST !== null}
			{#if PIPELINES_LIST.length > 0}
				<input
					id="pipelines-upload-input"
					bind:files={pipelineFiles}
					type="file"
					accept=".py"
					hidden
				/>

				<AdminSettingSection
					title={$i18n.t('settings.admin.pipelines.sections.source.title')}
					first
				>
					<AdminSettingField
						label={$i18n.t('settings.admin.pipelines.pipelineUrl.label')}
						description={$i18n.t('settings.admin.pipelines.pipelineUrl.description')}
						forId="pipelines-url"
					>
						<SettingsSelect
							id="pipelines-url"
							bind:value={selectedPipelinesUrlIdx}
							className="w-full"
							placeholder={$i18n.t('Select a pipeline url')}
							on:change={async () => {
								await tick();
								await setPipelines();
							}}
						>
							<option value="" selected disabled class="bg-base-100 dark:bg-base-700"
								>{$i18n.t('Select a pipeline url')}</option
							>

							{#each PIPELINES_LIST as pipelines}
								<option value={pipelines.idx.toString()} class="bg-base-100 dark:bg-base-700"
									>{pipelines.url}</option
								>
							{/each}
						</SettingsSelect>
					</AdminSettingField>

					<AdminSettingField
						label={$i18n.t('settings.admin.pipelines.uploadPipeline.label')}
						description={$i18n.t('settings.admin.pipelines.uploadPipeline.description')}
					>
						<div class="flex gap-2">
							<button
								class="h-7 flex-1 rounded-lg border border-dashed border-base-100/50 bg-transparent px-2 text-start text-xs text-base-500 transition-colors hover:bg-base-1000/5 hover:text-base-900 dark:border-base-0/[0.04] dark:text-base-500 dark:hover:bg-base-0/5 dark:hover:text-base-0"
								type="button"
								on:click={() => {
									document.getElementById('pipelines-upload-input')?.click();
								}}
							>
								{#if pipelineFiles}
									{$i18n.t('{{COUNT}} pipeline(s) selected', { COUNT: pipelineFiles.length })}
								{:else}
									{$i18n.t('settings.admin.pipelines.selectAPyFile.label')}
								{/if}
							</button>

							<button
								class={actionButtonClass}
								on:click={() => {
									uploadPipelineHandler();
								}}
								disabled={uploading}
								type="button"
							>
								{uploading ? $i18n.t('Uploading') : $i18n.t('Upload')}
							</button>
						</div>
					</AdminSettingField>

					<AdminSettingField
						label={$i18n.t('settings.admin.pipelines.githubUrl.label')}
						description={`${$i18n.t('Pipelines are a plugin system with arbitrary code execution.')} ${$i18n.t("Don't fetch random pipelines from sources you don't trust.")}`}
						forId="pipelines-github-url"
					>
						<div class="flex gap-2">
							<input
								id="pipelines-github-url"
								class={inputClass}
								placeholder={$i18n.t('Enter GitHub Raw URL')}
								bind:value={pipelineDownloadUrl}
							/>
							<button
								class={actionButtonClass}
								on:click={() => {
									addPipelineHandler();
								}}
								disabled={downloading}
								type="button"
							>
								{downloading
									? $i18n.t('settings.admin.pipelines.installing.label')
									: $i18n.t('settings.admin.pipelines.install.label')}
							</button>
						</div>
					</AdminSettingField>
				</AdminSettingSection>

				{#if pipelines !== null}
					{#if pipelines.length > 0}
						<AdminSettingSection
							title={$i18n.t('settings.admin.pipelines.sections.pipelines.title')}
						>
							<AdminSettingField
								label={$i18n.t('settings.admin.pipelines.pipeline.label')}
								description={$i18n.t('settings.admin.pipelines.pipeline.description')}
								forId="pipeline"
							>
								<div class="flex gap-2">
									<SettingsSelect
										id="pipeline"
										bind:value={selectedPipelineIdx}
										className="w-full"
										placeholder={$i18n.t('Select a pipeline')}
										on:change={async () => {
											await tick();
											await getValves(selectedPipelineIdx ?? 0);
										}}
									>
										{#each pipelines as pipeline, idx}
											<option value={idx} class="bg-base-100 dark:bg-base-700">
												{pipeline.name} ({pipeline.type ?? 'pipe'})
											</option>
										{/each}
									</SettingsSelect>

									<button
										class={actionButtonClass}
										on:click={() => {
											showDeleteConfirm = true;
										}}
										type="button"
									>
										{$i18n.t('Delete')}
									</button>
								</div>
							</AdminSettingField>
						</AdminSettingSection>

						<AdminSettingSection title={$i18n.t('settings.admin.pipelines.sections.valves.title')}>
							{#if pipelines[selectedPipelineIdx ?? 0]?.valves}
								{#if valves && valves_spec}
									{#each Object.keys(valves_spec.properties) as property}
										<div>
											<AdminSettingRow
												let:labelId
												label={valves_spec.properties[property].title}
												description={valves_spec.properties[property]?.description ?? ''}
											>
												<button
													id={`${labelId}-control`}
													class={actionButtonClass}
													type="button"
													on:click={() => {
														valves[property] = (valves[property] ?? null) === null ? '' : null;
													}}
												>
													{(valves[property] ?? null) === null
														? $i18n.t('None')
														: $i18n.t('Custom')}
												</button>
											</AdminSettingRow>

											{#if (valves[property] ?? null) !== null}
												<div class="mt-1">
													{#if valves_spec.properties[property]?.enum ?? null}
														<SettingsSelect
															ariaLabel={valves_spec.properties[property].title}
															bind:value={valves[property]}
															className="w-full"
														>
															{#each valves_spec.properties[property].enum as option}
																<option value={option} selected={option === valves[property]}>
																	{option}
																</option>
															{/each}
														</SettingsSelect>
													{:else if (valves_spec.properties[property]?.type ?? null) === 'boolean'}
														<AdminSettingRow
															label={valves[property] ? $i18n.t('Enabled') : $i18n.t('Disabled')}
															labelClassName="text-base-500 dark:text-base-400"
															let:labelId
														>
															<Switch bind:state={valves[property]} ariaLabelledbyId={labelId} />
														</AdminSettingRow>
													{:else}
														<input
															class={inputClass}
															type="text"
															placeholder={valves_spec.properties[property].title}
															bind:value={valves[property]}
															autocomplete="off"
															required
														/>
													{/if}
												</div>
											{/if}
										</div>
									{/each}
								{:else}
									<div class="flex justify-center py-2">
										<Spinner className="size-4" />
									</div>
								{/if}
							{:else}
								<div class={mutedMessageClass}>{$i18n.t('No valves')}</div>
							{/if}
						</AdminSettingSection>
					{:else}
						<AdminSettingSection
							title={$i18n.t('settings.admin.pipelines.sections.pipelines.title')}
						>
							<div class={mutedMessageClass}>{$i18n.t('Pipelines Not Detected')}</div>
						</AdminSettingSection>
					{/if}
				{:else}
					<div class="flex justify-center py-4">
						<Spinner className="size-4" />
					</div>
				{/if}
			{:else}
				<AdminSettingSection
					title={$i18n.t('settings.admin.pipelines.sections.source.title')}
					first
				>
					<div class={mutedMessageClass}>{$i18n.t('Pipelines Not Detected')}</div>
				</AdminSettingSection>
			{/if}
		{:else}
			<div class="flex justify-center h-full">
				<div class="my-auto">
					<Spinner className="size-5" />
				</div>
			</div>
		{/if}
	</div>

	{#if PIPELINES_LIST !== null && PIPELINES_LIST.length > 0}
		<div class="flex justify-end pt-3 text-sm font-normal">
			<AdminSettingSaveButton settings={valves} {savedConfig} labels={settingLabels} />
		</div>
	{/if}
</form>

<ConfirmDialog
	bind:show={showDeleteConfirm}
	title={$i18n.t('Delete {{name}}?', { name: pipelines?.[selectedPipelineIdx]?.name ?? '' })}
	confirmLabel={$i18n.t('Delete')}
	on:confirm={deletePipelineHandler}
/>
