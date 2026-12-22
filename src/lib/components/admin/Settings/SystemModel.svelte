<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import {
		getBackendConfig,
		getModels,
		getSystemModelConfig,
		updateSystemModelConfig
	} from '$lib/apis';
	import { getBaseModels } from '$lib/apis/models';
	import { onMount, getContext, tick } from 'svelte';
	import { toast } from 'svelte-sonner';

	import Switch from '$lib/components/common/Switch.svelte';
	import Textarea from '$lib/components/common/Textarea.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';
	import AdvancedParams from '$lib/components/chat/Settings/Advanced/AdvancedParams.svelte';
	import AdminSettingField from './AdminSettingField.svelte';
	import AdminSettingRow from './AdminSettingRow.svelte';
	import AdminSettingSection from './AdminSettingSection.svelte';
	import AdminSettingSaveButton from './AdminSettingSaveButton.svelte';
	import { getChangedKeys } from '$lib/utils';
	import { config as appConfig } from '$lib/stores';
	import { isMachine } from '$lib/utils/machines';

	export let saveHandler: () => void;

	const i18n: any = getContext('i18n');

	let systemModelConfig: any = null;
	let showTaskParameters = false;
	let saving = false;

	let savedConfig: Record<string, any> | null = null;

	export let dirty = false;
	$: dirty = getChangedKeys(savedConfig, settings).length > 0;
	$: settings = {
		...systemModelConfig,
		SYSTEM_MODEL_PARAMS: configuredParams(systemModelConfig?.SYSTEM_MODEL_PARAMS)
	};
	let settingLabels: Record<string, string>;
	$: settingLabels = {
		SYSTEM_MODEL: $i18n.t('settings.admin.interface.localSystemModel.label'),
		SYSTEM_MODEL_EXTERNAL: $i18n.t('settings.admin.interface.externalSystemModel.label'),
		SYSTEM_MODEL_PARAMS: $i18n.t('settings.admin.interface.systemModelParameters.label'),
		TITLE_GENERATION_MODEL: $i18n.t('settings.admin.interface.titleGenerationModel.label'),
		FOLLOW_UP_GENERATION_MODEL: $i18n.t('settings.admin.interface.followUpGenerationModel.label'),
		TAGS_GENERATION_MODEL: $i18n.t('settings.admin.interface.tagsGenerationModel.label'),
		QUERY_GENERATION_MODEL: $i18n.t('settings.admin.interface.queryGenerationModel.label'),
		AUTOCOMPLETE_GENERATION_MODEL: $i18n.t(
			'settings.admin.interface.autocompleteGenerationModel.label'
		),
		ENABLE_TITLE_GENERATION: $i18n.t('settings.admin.interface.titleGeneration.label'),
		TITLE_GENERATION_PROMPT_TEMPLATE: $i18n.t(
			'settings.admin.interface.titleGenerationPrompt.label'
		),
		ENABLE_VOICE_MODE_PROMPT: $i18n.t('settings.admin.interface.voiceModePrompt.label'),
		VOICE_MODE_PROMPT_TEMPLATE: $i18n.t('settings.admin.interface.promptTemplate.label'),
		ENABLE_FOLLOW_UP_GENERATION: $i18n.t('settings.admin.interface.followUpGeneration.label'),
		FOLLOW_UP_GENERATION_PROMPT_TEMPLATE: $i18n.t(
			'settings.admin.interface.followUpGenerationPrompt.label'
		),
		ENABLE_TAGS_GENERATION: $i18n.t('settings.admin.interface.tagsGeneration.label'),
		TAGS_GENERATION_PROMPT_TEMPLATE: $i18n.t('settings.admin.interface.tagsGenerationPrompt.label'),
		ENABLE_RETRIEVAL_QUERY_GENERATION: $i18n.t(
			'settings.admin.interface.retrievalQueryGeneration.label'
		),
		ENABLE_SEARCH_QUERY_GENERATION: $i18n.t(
			'settings.admin.interface.webSearchQueryGeneration.label'
		),
		QUERY_GENERATION_PROMPT_TEMPLATE: $i18n.t(
			'settings.admin.interface.queryGenerationPrompt.label'
		),
		ENABLE_AUTOCOMPLETE_GENERATION: $i18n.t(
			'settings.admin.interface.autocompleteGeneration.label'
		),
		AUTOCOMPLETE_GENERATION_INPUT_MAX_LENGTH: $i18n.t(
			'settings.admin.interface.autocompleteGenerationInputMaxLength.label'
		),
		AUTOCOMPLETE_GENERATION_PROMPT_TEMPLATE: $i18n.t(
			'settings.admin.interface.autocompleteGenerationPrompt.label'
		),
		IMAGE_PROMPT_GENERATION_PROMPT_TEMPLATE: $i18n.t(
			'settings.admin.interface.imagePromptGenerationPrompt.label'
		),
		TOOLS_FUNCTION_CALLING_PROMPT_TEMPLATE: $i18n.t(
			'settings.admin.interface.toolsFunctionCallingPrompt.label'
		)
	};

	const configuredParams = (params: Record<string, any> = {}) =>
		Object.fromEntries(
			Object.entries(params).filter(
				([_, value]) => value !== null && value !== '' && value !== undefined
			)
		);

	let workspaceModels: any[] = [];
	let baseModels: any[] = [];

	let models: any[] | null = null;
	$: modelOptions = models ?? [];
	const normalizeModelSelection = (modelId: string | null | undefined) => {
		if (!modelId) {
			return '';
		}

		const model = modelOptions.find((m: any) => m.id === modelId);
		if (!model) {
			return '';
		}

		if (
			model?.access_grants &&
			!model.access_grants.some(
				(g: any) => g.principal_type === 'user' && g.principal_id === '*' && g.permission === 'read'
			)
		) {
			toast.error($i18n.t('This model is not publicly available. Please select another model.'));
		}

		return model.id;
	};
	const inputClass =
		'w-full h-7 rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';
	const textareaClass =
		'w-full rounded-lg border border-base-100/50 bg-base-50/40 px-2 py-1.5 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';

	const updateHandler = async () => {
		if (saving) return;
		saving = true;
		try {
			systemModelConfig = await updateSystemModelConfig(getAccessToken(), {
				...systemModelConfig,
				SYSTEM_MODEL_PARAMS: configuredParams(systemModelConfig.SYSTEM_MODEL_PARAMS)
			});
			await appConfig.set(await getBackendConfig());
			await tick();
			savedConfig = structuredClone(settings);
			saveHandler();
		} catch (error) {
			toast.error(
				error instanceof Error
					? error.message
					: Array.isArray(error)
						? error.map((entry) => entry.msg).join('\n')
						: String(error)
			);
		} finally {
			saving = false;
		}
	};

	onMount(async () => {
		try {
			[systemModelConfig, workspaceModels, baseModels] = await Promise.all([
				getSystemModelConfig(getAccessToken()),
				getBaseModels(getAccessToken()),
				getModels(getAccessToken())
			]);
			systemModelConfig.SYSTEM_MODEL_PARAMS = systemModelConfig.SYSTEM_MODEL_PARAMS ?? {};
			baseModels = baseModels.filter((model: any) => !isMachine(model.owned_by));
			models = baseModels.map((m: any) => {
				const workspaceModel = workspaceModels.find((wm: any) => wm.id === m.id);
				return workspaceModel ? { ...m, ...workspaceModel } : { ...m, is_active: true };
			});
		} catch (error) {
			toast.error(
				error instanceof Error
					? error.message
					: Array.isArray(error)
						? error.map((entry) => entry.msg).join('\n')
						: String(error)
			);
			models = [];
		}
		await tick();
		savedConfig = structuredClone(settings);
	});
</script>

{#snippet taskModelField(key: string)}
	<AdminSettingRow
		label={settingLabels[key]}
		description={$i18n.t('settings.admin.interface.taskModel.description')}
		let:labelId
	>
		<SettingsSelect
			id={`${labelId}-control`}
			bind:value={systemModelConfig[key]}
			placeholder={$i18n.t('Select a model')}
			on:change={() => {
				systemModelConfig[key] = normalizeModelSelection(systemModelConfig[key]);
			}}
		>
			<option value="" selected>{$i18n.t('Default')}</option>
			{#each modelOptions as model}
				<option value={model.id} class="bg-base-100 dark:bg-base-700">
					{model.name}
					{model?.connection_type === 'local' ? `(${$i18n.t('Local')})` : ''}
				</option>
			{/each}
		</SettingsSelect>
	</AdminSettingRow>
{/snippet}

{#if models !== null && systemModelConfig}
	<form
		class="flex h-full flex-col justify-between text-sm"
		on:submit|preventDefault={() => {
			updateHandler();
		}}
	>
		<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
			<AdminSettingSection title={$i18n.t('Model')} first>
				<div>
					<div class="mb-2">
						<div class="text-xs text-base-800 dark:text-base-200">
							{$i18n.t('settings.admin.interface.systemModel.label')}
						</div>
						<div class="mt-1.5 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('settings.admin.interface.systemModel.description')}
						</div>
					</div>

					<div class="grid w-full grid-cols-1 gap-2.5 sm:grid-cols-2">
						<AdminSettingField
							label={$i18n.t('settings.admin.interface.localSystemModel.label')}
							forId="task-model"
						>
							<SettingsSelect
								id="task-model"
								bind:value={systemModelConfig.SYSTEM_MODEL}
								className="w-full"
								placeholder={$i18n.t('Select a model')}
								on:change={() => {
									systemModelConfig.SYSTEM_MODEL = normalizeModelSelection(
										systemModelConfig.SYSTEM_MODEL
									);
								}}
							>
								<option value="" selected>{$i18n.t('Current Model')}</option>
								{#each modelOptions as model}
									<option value={model.id} class="bg-base-100 dark:bg-base-700">
										{model.name}
										{model?.connection_type === 'local' ? `(${$i18n.t('Local')})` : ''}
									</option>
								{/each}
							</SettingsSelect>
						</AdminSettingField>

						<AdminSettingField
							label={$i18n.t('settings.admin.interface.externalSystemModel.label')}
							forId="task-model-external"
						>
							<SettingsSelect
								id="task-model-external"
								bind:value={systemModelConfig.SYSTEM_MODEL_EXTERNAL}
								className="w-full"
								placeholder={$i18n.t('Select a model')}
								on:change={() => {
									systemModelConfig.SYSTEM_MODEL_EXTERNAL = normalizeModelSelection(
										systemModelConfig.SYSTEM_MODEL_EXTERNAL
									);
								}}
							>
								<option value="" selected>{$i18n.t('Current Model')}</option>
								{#each modelOptions as model}
									<option value={model.id} class="bg-base-100 dark:bg-base-700">
										{model.name}
										{model?.connection_type === 'local' ? `(${$i18n.t('Local')})` : ''}
									</option>
								{/each}
							</SettingsSelect>
						</AdminSettingField>
					</div>

					<div class="mt-2.5">
						<button
							class="flex w-full items-center justify-between gap-4 py-0.5 text-start"
							type="button"
							aria-expanded={showTaskParameters}
							on:click={() => {
								showTaskParameters = !showTaskParameters;
							}}
						>
							<span class="text-xs text-base-800 dark:text-base-200">
								{$i18n.t('settings.admin.interface.systemModelParameters.label')}
							</span>
							<span class="text-[0.6875rem] text-base-500 dark:text-base-400">
								{showTaskParameters ? $i18n.t('Close') : $i18n.t('Configure')}
							</span>
						</button>

						{#if showTaskParameters}
							<div class="max-h-[24rem] overflow-y-auto pb-2 pe-1 scrollbar-hover">
								<AdvancedParams
									admin={true}
									custom={true}
									bind:params={systemModelConfig.SYSTEM_MODEL_PARAMS}
								/>
							</div>
						{/if}
					</div>
				</div>
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('Chats')}>
				<AdminSettingRow
					label={$i18n.t('settings.admin.interface.titleGeneration.label')}
					description={$i18n.t('settings.admin.interface.titleGeneration.description')}
					let:labelId
				>
					<Switch
						bind:state={systemModelConfig.ENABLE_TITLE_GENERATION}
						ariaLabelledbyId={labelId}
					/>
				</AdminSettingRow>
				{#if systemModelConfig.ENABLE_TITLE_GENERATION}
					{@render taskModelField('TITLE_GENERATION_MODEL')}
					<AdminSettingField
						forId="title-generation-prompt"
						label={$i18n.t('settings.admin.interface.titleGenerationPrompt.label')}
						description={$i18n.t('settings.admin.interface.titleGenerationPrompt.description')}
					>
						<Textarea
							id="title-generation-prompt"
							className={textareaClass}
							bind:value={systemModelConfig.TITLE_GENERATION_PROMPT_TEMPLATE}
							maxSize={300}
							placeholder={$i18n.t(
								'Leave empty to use the default prompt, or enter a custom prompt'
							)}
						/>
					</AdminSettingField>
				{/if}
				<AdminSettingRow
					label={$i18n.t('settings.admin.interface.followUpGeneration.label')}
					description={$i18n.t('settings.admin.interface.followUpGeneration.description')}
					let:labelId
				>
					<Switch
						bind:state={systemModelConfig.ENABLE_FOLLOW_UP_GENERATION}
						ariaLabelledbyId={labelId}
					/>
				</AdminSettingRow>
				{#if systemModelConfig.ENABLE_FOLLOW_UP_GENERATION}
					{@render taskModelField('FOLLOW_UP_GENERATION_MODEL')}
					<AdminSettingField
						forId="follow-up-generation-prompt"
						label={$i18n.t('settings.admin.interface.followUpGenerationPrompt.label')}
						description={$i18n.t('settings.admin.interface.followUpGenerationPrompt.description')}
					>
						<Textarea
							id="follow-up-generation-prompt"
							className={textareaClass}
							bind:value={systemModelConfig.FOLLOW_UP_GENERATION_PROMPT_TEMPLATE}
							maxSize={300}
							placeholder={$i18n.t(
								'Leave empty to use the default prompt, or enter a custom prompt'
							)}
						/>
					</AdminSettingField>
				{/if}
				<AdminSettingRow
					label={$i18n.t('settings.admin.interface.tagsGeneration.label')}
					description={$i18n.t('settings.admin.interface.tagsGeneration.description')}
					let:labelId
				>
					<Switch
						bind:state={systemModelConfig.ENABLE_TAGS_GENERATION}
						ariaLabelledbyId={labelId}
					/>
				</AdminSettingRow>
				{#if systemModelConfig.ENABLE_TAGS_GENERATION}
					{@render taskModelField('TAGS_GENERATION_MODEL')}
					<AdminSettingField
						forId="tags-generation-prompt"
						label={$i18n.t('settings.admin.interface.tagsGenerationPrompt.label')}
						description={$i18n.t('settings.admin.interface.tagsGenerationPrompt.description')}
					>
						<Textarea
							id="tags-generation-prompt"
							className={textareaClass}
							bind:value={systemModelConfig.TAGS_GENERATION_PROMPT_TEMPLATE}
							maxSize={300}
							placeholder={$i18n.t(
								'Leave empty to use the default prompt, or enter a custom prompt'
							)}
						/>
					</AdminSettingField>
				{/if}
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('Search')}>
				<AdminSettingRow
					label={$i18n.t('settings.admin.interface.retrievalQueryGeneration.label')}
					description={$i18n.t('settings.admin.interface.retrievalQueryGeneration.description')}
					let:labelId
				>
					<Switch
						bind:state={systemModelConfig.ENABLE_RETRIEVAL_QUERY_GENERATION}
						ariaLabelledbyId={labelId}
					/>
				</AdminSettingRow>
				{#if $appConfig?.features?.enable_web_search}
					<AdminSettingRow
						label={$i18n.t('settings.admin.interface.webSearchQueryGeneration.label')}
						description={$i18n.t('settings.admin.interface.webSearchQueryGeneration.description')}
						let:labelId
					>
						<Switch
							bind:state={systemModelConfig.ENABLE_SEARCH_QUERY_GENERATION}
							ariaLabelledbyId={labelId}
						/>
					</AdminSettingRow>
				{/if}
				{@render taskModelField('QUERY_GENERATION_MODEL')}
				<AdminSettingField
					forId="query-generation-prompt"
					label={$i18n.t('settings.admin.interface.queryGenerationPrompt.label')}
					description={$i18n.t('settings.admin.interface.queryGenerationPrompt.description')}
				>
					<Textarea
						id="query-generation-prompt"
						className={textareaClass}
						bind:value={systemModelConfig.QUERY_GENERATION_PROMPT_TEMPLATE}
						maxSize={300}
						placeholder={$i18n.t('Leave empty to use the default prompt, or enter a custom prompt')}
					/>
				</AdminSettingField>
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('Input')}>
				<AdminSettingRow
					label={$i18n.t('settings.admin.interface.autocompleteGeneration.label')}
					description={$i18n.t('settings.admin.interface.autocompleteGeneration.description')}
					let:labelId
				>
					<Switch
						bind:state={systemModelConfig.ENABLE_AUTOCOMPLETE_GENERATION}
						ariaLabelledbyId={labelId}
					/>
				</AdminSettingRow>
				{#if systemModelConfig.ENABLE_AUTOCOMPLETE_GENERATION}
					{@render taskModelField('AUTOCOMPLETE_GENERATION_MODEL')}
					<AdminSettingRow
						label={$i18n.t('settings.admin.interface.autocompleteGenerationInputMaxLength.label')}
						description={$i18n.t(
							'settings.admin.interface.autocompleteGenerationInputMaxLength.description'
						)}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							type="number"
							min="-1"
							step="1"
							class="{inputClass} w-28!"
							bind:value={systemModelConfig.AUTOCOMPLETE_GENERATION_INPUT_MAX_LENGTH}
							placeholder={$i18n.t('-1 for no limit, or a positive integer for a specific limit')}
						/>
					</AdminSettingRow>

					<AdminSettingField
						forId="autocomplete-generation-prompt"
						label={$i18n.t('settings.admin.interface.autocompleteGenerationPrompt.label')}
						description={$i18n.t(
							'settings.admin.interface.autocompleteGenerationPrompt.description'
						)}
					>
						<Textarea
							id="autocomplete-generation-prompt"
							className={textareaClass}
							bind:value={systemModelConfig.AUTOCOMPLETE_GENERATION_PROMPT_TEMPLATE}
							maxSize={300}
							placeholder={$i18n.t(
								'Leave empty to use the default prompt, or enter a custom prompt'
							)}
						/>
					</AdminSettingField>
				{/if}
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('Prompts')}>
				<AdminSettingField
					forId="image-prompt-generation-prompt"
					label={$i18n.t('settings.admin.interface.imagePromptGenerationPrompt.label')}
					description={$i18n.t('settings.admin.interface.imagePromptGenerationPrompt.description')}
				>
					<Textarea
						id="image-prompt-generation-prompt"
						className={textareaClass}
						bind:value={systemModelConfig.IMAGE_PROMPT_GENERATION_PROMPT_TEMPLATE}
						maxSize={300}
						placeholder={$i18n.t('Leave empty to use the default prompt, or enter a custom prompt')}
					/>
				</AdminSettingField>
				<AdminSettingRow
					label={$i18n.t('settings.admin.interface.voiceModePrompt.label')}
					description={$i18n.t('settings.admin.interface.voiceModePrompt.description')}
					let:labelId
				>
					<Switch
						bind:state={systemModelConfig.ENABLE_VOICE_MODE_PROMPT}
						ariaLabelledbyId={labelId}
					/>
				</AdminSettingRow>
				{#if systemModelConfig.ENABLE_VOICE_MODE_PROMPT}
					<AdminSettingField
						forId="voice-mode-prompt"
						label={$i18n.t('settings.admin.interface.promptTemplate.label')}
						description={$i18n.t('settings.admin.interface.promptTemplate.description')}
					>
						<Textarea
							id="voice-mode-prompt"
							className={textareaClass}
							bind:value={systemModelConfig.VOICE_MODE_PROMPT_TEMPLATE}
							maxSize={300}
							placeholder={$i18n.t(
								'Leave empty to use the default prompt, or enter a custom prompt'
							)}
						/>
					</AdminSettingField>
				{/if}
				<AdminSettingField
					forId="tools-function-calling-prompt"
					label={$i18n.t('settings.admin.interface.toolsFunctionCallingPrompt.label')}
					description={$i18n.t('settings.admin.interface.toolsFunctionCallingPrompt.description')}
				>
					<Textarea
						id="tools-function-calling-prompt"
						className={textareaClass}
						bind:value={systemModelConfig.TOOLS_FUNCTION_CALLING_PROMPT_TEMPLATE}
						maxSize={300}
						placeholder={$i18n.t('Leave empty to use the default prompt, or enter a custom prompt')}
					/>
				</AdminSettingField>
			</AdminSettingSection>
		</div>

		<div class="flex justify-end pt-3 text-sm font-normal">
			<AdminSettingSaveButton {settings} {savedConfig} labels={settingLabels} disabled={saving} />
		</div>
	</form>
{:else}
	<div class="flex h-full w-full items-center justify-center">
		<Spinner className="size-5" />
	</div>
{/if}
