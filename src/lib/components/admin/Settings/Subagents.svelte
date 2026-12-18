<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import AdminSettingField from './AdminSettingField.svelte';
	import AdminSettingRow from './AdminSettingRow.svelte';
	import AdminSettingSaveButton from './AdminSettingSaveButton.svelte';
	import AdminSettingSection from './AdminSettingSection.svelte';
	import { getChangedKeys } from '$lib/utils';
	import { getContext, onMount, tick } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { config as appConfig, baseModels } from '$lib/stores';
	import { getBackendConfig } from '$lib/apis';
	import { getSubagentsConfig, setSubagentsConfig } from '$lib/apis/configs';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import Textarea from '$lib/components/common/Textarea.svelte';
	import ModelSelector from '$lib/components/chat/ModelSelector/Selector.svelte';

	const i18n = getContext('i18n');

	const inputClass =
		'w-full h-7 rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';
	const textareaClass =
		'w-full rounded-lg border border-base-100/50 bg-base-50/40 px-2 py-1.5 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';

	let loading = true;
	let saving = false;
	let enabled = false;
	let maxConcurrent: number | null = null;
	let maxAsync: number | null = null;
	let maxIterations: number | null = null;
	let maxOutput: number | null = null;
	let systemPrompt = '';
	let modelIds: string[] = [];

	let savedConfig: Record<string, any> | null = null;

	export let dirty = false;
	$: dirty = getChangedKeys(savedConfig, settings).length > 0;
	$: settings = {
		ENABLE_SUBAGENTS: enabled,
		SUBAGENTS_MAX_CONCURRENT: maxConcurrent,
		SUBAGENTS_MAX_ASYNC: maxAsync,
		SUBAGENTS_MAX_ITERATIONS: maxIterations,
		SUBAGENTS_MAX_OUTPUT: maxOutput,
		SUBAGENTS_SYSTEM_PROMPT: systemPrompt,
		SUBAGENTS_MODEL_IDS: modelIds
	};
	$: settingLabels = {
		ENABLE_SUBAGENTS: $i18n.t('settings.admin.subagents.enableSubAgents.label'),
		SUBAGENTS_MAX_CONCURRENT: $i18n.t('settings.admin.subagents.maxConcurrent.label'),
		SUBAGENTS_MAX_ASYNC: $i18n.t('settings.admin.subagents.maxBackground.label'),
		SUBAGENTS_MAX_ITERATIONS: $i18n.t('settings.admin.subagents.maxIterations.label'),
		SUBAGENTS_MAX_OUTPUT: $i18n.t('settings.admin.subagents.maxOutput.label'),
		SUBAGENTS_SYSTEM_PROMPT: $i18n.t('settings.admin.subagents.systemPrompt.label'),
		SUBAGENTS_MODEL_IDS: $i18n.t('settings.admin.subagents.models.label')
	};
	$: modelItems = [
		...$baseModels
			.filter((model) => !('owner_id' in model && model.owner_id))
			.map((model) => ({ value: model.id, label: model.name || model.id, model })),
		...modelIds
			.filter((id) => !$baseModels.some((model) => model.id === id))
			.map((id) => ({
				value: id,
				label: id,
				model: { id, name: id, owned_by: 'openai' as const, external: false }
			}))
	];

	onMount(async () => {
		try {
			const config = await getSubagentsConfig(getAccessToken());
			enabled = config?.ENABLE_SUBAGENTS ?? false;
			maxConcurrent = config?.SUBAGENTS_MAX_CONCURRENT ?? null;
			maxAsync = config?.SUBAGENTS_MAX_ASYNC ?? null;
			maxIterations = config?.SUBAGENTS_MAX_ITERATIONS ?? null;
			maxOutput = config?.SUBAGENTS_MAX_OUTPUT ?? null;
			systemPrompt = config?.SUBAGENTS_SYSTEM_PROMPT ?? '';
			modelIds = config?.SUBAGENTS_MODEL_IDS ?? [];
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			loading = false;
		}

		await tick();
		savedConfig = structuredClone(settings);
	});

	const save = async () => {
		saving = true;
		try {
			await setSubagentsConfig(getAccessToken(), {
				ENABLE_SUBAGENTS: enabled,
				SUBAGENTS_MAX_CONCURRENT: maxConcurrent ?? null,
				SUBAGENTS_MAX_ASYNC: maxAsync ?? null,
				SUBAGENTS_MAX_ITERATIONS: maxIterations ?? null,
				SUBAGENTS_MAX_OUTPUT: maxOutput ?? null,
				SUBAGENTS_SYSTEM_PROMPT: systemPrompt,
				SUBAGENTS_MODEL_IDS: modelIds
			});
			savedConfig = structuredClone(settings);
			await appConfig.set(await getBackendConfig());
			toast.success($i18n.t('Settings saved successfully!'));
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			saving = false;
		}
	};
</script>

<form class="flex h-full flex-col justify-between text-sm" on:submit|preventDefault={save}>
	<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
		{#if loading}
			<div class="flex justify-center py-8"><Spinner className="size-5" /></div>
		{:else}
			<AdminSettingSection title={$i18n.t('settings.admin.subagents.title')} first>
				<AdminSettingRow
					label={$i18n.t('settings.admin.subagents.enableSubAgents.label')}
					description={$i18n.t(
						'Allow the AI to delegate tasks to subagents. Each subagent creates a real chat with full tool access. Uses additional LLM calls.'
					)}
					let:labelId
				>
					<Switch ariaLabelledbyId={labelId} bind:state={enabled} />
				</AdminSettingRow>

				{#if enabled}
					<AdminSettingRow
						label={$i18n.t('settings.admin.subagents.models.label')}
						description={$i18n.t('settings.admin.subagents.models.description')}
					>
						<div class="flex min-w-0 max-w-64 items-center justify-end gap-2">
							{#if modelIds.length}
								<button
									type="button"
									class="shrink-0 whitespace-nowrap text-xs text-base-500 hover:text-base-700 dark:hover:text-base-300"
									on:click={() => {
										modelIds = [];
									}}
								>
									{$i18n.t('Clear')}
								</button>
							{/if}
							<div class="min-w-0">
								<ModelSelector
									id="subagents-models"
									items={modelItems}
									bind:values={modelIds}
									multipleEnabled={true}
									compareEnabled={true}
									selectionOnly={true}
									includeHidden={true}
									placeholder={$i18n.t('Current Model')}
									triggerClassName="text-xs"
									align="end"
								/>
							</div>
						</div>
					</AdminSettingRow>

					<AdminSettingRow
						label={$i18n.t('settings.admin.subagents.maxConcurrent.label')}
						description={$i18n.t('settings.admin.subagents.maxConcurrent.description')}
						let:labelId
					>
						<div class="w-24">
							<input
								id={`${labelId}-control`}
								class={inputClass}
								type="number"
								min="1"
								step="1"
								placeholder={$i18n.t('No limit')}
								bind:value={maxConcurrent}
							/>
						</div>
					</AdminSettingRow>

					<AdminSettingRow
						label={$i18n.t('settings.admin.subagents.maxBackground.label')}
						description={$i18n.t('settings.admin.subagents.maxBackground.description')}
						let:labelId
					>
						<div class="w-24">
							<input
								id={`${labelId}-control`}
								class={inputClass}
								type="number"
								min="1"
								step="1"
								placeholder={$i18n.t('No limit')}
								bind:value={maxAsync}
							/>
						</div>
					</AdminSettingRow>

					<AdminSettingRow
						label={$i18n.t('settings.admin.subagents.maxIterations.label')}
						description={$i18n.t('settings.admin.subagents.maxIterations.description')}
						let:labelId
					>
						<div class="w-24">
							<input
								id={`${labelId}-control`}
								class={inputClass}
								type="number"
								min="1"
								step="1"
								placeholder={$i18n.t('No limit')}
								bind:value={maxIterations}
							/>
						</div>
					</AdminSettingRow>

					<AdminSettingRow
						label={$i18n.t('settings.admin.subagents.maxOutput.label')}
						description={$i18n.t('settings.admin.subagents.maxOutput.description')}
						let:labelId
					>
						<div class="w-24">
							<input
								id={`${labelId}-control`}
								class={inputClass}
								type="number"
								min="1"
								step="1"
								placeholder={$i18n.t('No limit')}
								bind:value={maxOutput}
							/>
						</div>
					</AdminSettingRow>

					<AdminSettingField
						forId="subagents-system-prompt"
						label={$i18n.t('settings.admin.subagents.systemPrompt.label')}
						description={$i18n.t('settings.admin.subagents.systemPrompt.description')}
					>
						<Textarea
							id="subagents-system-prompt"
							className={textareaClass}
							placeholder={$i18n.t('You are a subagent...')}
							bind:value={systemPrompt}
							minSize={100}
						/>
					</AdminSettingField>
				{/if}
			</AdminSettingSection>
		{/if}
	</div>

	{#if !loading}
		<div class="flex justify-end pt-3 text-sm font-normal">
			<AdminSettingSaveButton {settings} {savedConfig} labels={settingLabels} disabled={saving} />
		</div>
	{/if}
</form>
