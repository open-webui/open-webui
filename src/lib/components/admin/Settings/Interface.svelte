<script lang="ts">
	import { getModels, getTaskConfig, updateTaskConfig } from '$lib/apis';
	import { getChatConfig, updateChatConfig } from '$lib/apis/chats';
	import { onMount, getContext, tick } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { getBaseModels } from '$lib/apis/models';

	import Switch from '$lib/components/common/Switch.svelte';
	import Textarea from '$lib/components/common/Textarea.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';
	import SensitiveInput from '$lib/components/common/SensitiveInput.svelte';
	import ExperimentalBadge from '$lib/components/common/ExperimentalBadge.svelte';
	import AdvancedParams from '$lib/components/chat/Settings/Advanced/AdvancedParams.svelte';
	import AdminSettingField from './AdminSettingField.svelte';
	import AdminSettingRow from './AdminSettingRow.svelte';
	import AdminSettingSection from './AdminSettingSection.svelte';
	import AdminSettingSaveButton from './AdminSettingSaveButton.svelte';
	import { getChangedKeys } from '$lib/utils';
	import { config as appConfig } from '$lib/stores';
	import { setInterfaceVisibility } from '$lib/apis/configs';
	import type { Visibility } from '$lib/utils/ui-visibility';
	import { CONTROL_LABELS, type ControlId } from '$lib/utils/ui-visibility';
	import VisibilitySettings from './Interface/Visibility.svelte';
	import { isMachine } from '$lib/utils/machines';

	export let saveHandler: () => void;

	const i18n: any = getContext('i18n');

	let taskConfig = {
		TASK_MODEL: '',
		TASK_MODEL_EXTERNAL: '',
		TASK_MODEL_PARAMS: {},
		ENABLE_TITLE_GENERATION: true,
		TITLE_GENERATION_PROMPT_TEMPLATE: '',
		ENABLE_FOLLOW_UP_GENERATION: true,
		FOLLOW_UP_GENERATION_PROMPT_TEMPLATE: '',
		IMAGE_PROMPT_GENERATION_PROMPT_TEMPLATE: '',
		ENABLE_AUTOCOMPLETE_GENERATION: true,
		AUTOCOMPLETE_GENERATION_INPUT_MAX_LENGTH: -1,
		AUTOCOMPLETE_GENERATION_PROMPT_TEMPLATE: '',
		TAGS_GENERATION_PROMPT_TEMPLATE: '',
		ENABLE_TAGS_GENERATION: true,
		ENABLE_SEARCH_QUERY_GENERATION: true,
		ENABLE_RETRIEVAL_QUERY_GENERATION: true,
		QUERY_GENERATION_PROMPT_TEMPLATE: '',
		TOOLS_FUNCTION_CALLING_PROMPT_TEMPLATE: '',
		ENABLE_VOICE_MODE_PROMPT: true,
		VOICE_MODE_PROMPT_TEMPLATE: ''
	};

	let chatConfig = {
		CONTEXT_COMPACTION_MODEL: '',
		ENABLE_CONTEXT_COMPACTION: false,
		CONTEXT_COMPACTION_TOKEN_THRESHOLD: 80000,
		CONTEXT_COMPACTION_TOKEN_CAP: 80000,
		CONTEXT_COMPACTION_RETENTION_PERCENTAGE: 40,
		CONTEXT_COMPACTION_PROMPT_TEMPLATE: '',
		VISUALIZATION_PROMPT_TEMPLATE: '',
		ENABLE_TOOL_PERMISSIONS: false,
		ENABLE_TOOL_CALL_LABELS: false,
		ENABLE_TOOL_PERMISSIONS_AUTO: false,
		TOOL_PERMISSIONS_AUTO_DECISIONS_API_BASE_URL: 'https://api.openai.com/v1',
		TOOL_PERMISSIONS_AUTO_DECISIONS_API_KEY: '',
		TOOL_PERMISSIONS_AUTO_DECISIONS_MODEL: 'gpt-6-luna',
		TOOL_PERMISSIONS_AUTO_DECISIONS_THRESHOLD: 0.5,
		TOOL_PERMISSIONS_AUTO_ENGINE: '',
		TOOL_PERMISSIONS_AUTO_PROMPT: '',
		ENABLE_TOOL_SEARCH: false,
		TOOL_SEARCH_ENGINE: 'bm25',
		TOOL_SEARCH_DECISIONS_API_BASE_URL: 'https://api.openai.com/v1',
		TOOL_SEARCH_DECISIONS_API_KEY: '',
		TOOL_SEARCH_DECISIONS_MODEL: 'gpt-6-luna',
		TOOL_SEARCH_DECISIONS_THRESHOLD: 0.5,
		TOOL_SEARCH_DECISIONS_PROMPT: '',
		TOOL_SEARCH_STRUCTURED_OUTPUTS_MODEL: '',
		TOOL_SEARCH_DEFER_THRESHOLD: 400,
		TOOL_SEARCH_ALWAYS_LOADED: [] as string[],
		TOOL_SEARCH_DEFER_BUILTIN_TOOLS: true,
		TOOL_SEARCH_LIST_TOOLS: true,
		ENABLE_PROGRAMMATIC_TOOL_CALLING: false,
		PROGRAMMATIC_TOOL_CALLING_TIMEOUT: 30
	};
	let toolSearchAlwaysLoaded = '';
	let defaultDecisionsPrompt = '';
	let defaultPermissionsPrompt = '';
	let toolSearchEmbeddingModel = '';
	const readChatConfigMetadata = () => {
		const {
			DEFAULT_TOOL_SEARCH_DECISIONS_PROMPT = '',
			DEFAULT_TOOL_PERMISSIONS_AUTO_PROMPT = '',
			TOOL_SEARCH_EMBEDDING_MODEL = '',
			...settings
		} = chatConfig as typeof chatConfig & {
			DEFAULT_TOOL_SEARCH_DECISIONS_PROMPT?: string;
			DEFAULT_TOOL_PERMISSIONS_AUTO_PROMPT?: string;
			TOOL_SEARCH_EMBEDDING_MODEL?: string;
		};
		defaultDecisionsPrompt = DEFAULT_TOOL_SEARCH_DECISIONS_PROMPT;
		defaultPermissionsPrompt = DEFAULT_TOOL_PERMISSIONS_AUTO_PROMPT;
		toolSearchEmbeddingModel = TOOL_SEARCH_EMBEDDING_MODEL;
		chatConfig = settings;
	};
	let showTaskParameters = false;
	let visibility: Visibility = { ...($appConfig?.ui?.visibility ?? {}) };

	let savedConfig: Record<string, any> | null = null;

	export let dirty = false;
	$: dirty = getChangedKeys(savedConfig, settings).length > 0;
	$: settings = {
		...Object.fromEntries(
			(Object.keys(CONTROL_LABELS) as ControlId[]).map((id) => [id, visibility[id] !== false])
		),
		...taskConfig,
		TASK_MODEL_PARAMS: configuredParams(taskConfig.TASK_MODEL_PARAMS),
		...chatConfig,
		TOOL_SEARCH_ALWAYS_LOADED: toolSearchAlwaysLoaded
	};
	$: settingLabels = {
		...Object.fromEntries(
			Object.entries(CONTROL_LABELS).map(([id, label]) => [id, $i18n.t(label)])
		),
		TASK_MODEL: $i18n.t('settings.admin.interface.localTaskModel.label'),
		TASK_MODEL_EXTERNAL: $i18n.t('settings.admin.interface.externalTaskModel.label'),
		TASK_MODEL_PARAMS: $i18n.t('settings.admin.interface.taskModelParameters.label'),
		ENABLE_CONTEXT_COMPACTION: $i18n.t('settings.admin.interface.contextCompaction.label'),
		CONTEXT_COMPACTION_MODEL: $i18n.t('settings.admin.interface.contextCompactionModel.label'),
		CONTEXT_COMPACTION_TOKEN_THRESHOLD: $i18n.t('settings.admin.interface.tokenThreshold.label'),
		CONTEXT_COMPACTION_TOKEN_CAP: $i18n.t('settings.admin.interface.tokenCap.label'),
		CONTEXT_COMPACTION_RETENTION_PERCENTAGE: $i18n.t(
			'settings.admin.interface.retainedMessages.label'
		),
		CONTEXT_COMPACTION_PROMPT_TEMPLATE: $i18n.t(
			'settings.admin.interface.contextCompactionPrompt.label'
		),
		ENABLE_TOOL_CALL_LABELS: $i18n.t('settings.admin.interface.toolCallLabels.label'),
		ENABLE_TOOL_PERMISSIONS: $i18n.t('settings.admin.interface.toolPermissions.label'),
		ENABLE_TOOL_PERMISSIONS_AUTO: $i18n.t('settings.admin.interface.toolPermissionsAuto.label'),
		TOOL_PERMISSIONS_AUTO_ENGINE: $i18n.t(
			'settings.admin.interface.toolPermissionsAutoEngine.label'
		),
		TOOL_PERMISSIONS_AUTO_DECISIONS_API_BASE_URL: $i18n.t(
			'settings.admin.interface.toolPermissionsDecisionsUrl.label'
		),
		TOOL_PERMISSIONS_AUTO_DECISIONS_API_KEY: $i18n.t(
			'settings.admin.interface.toolPermissionsDecisionsKey.label'
		),
		TOOL_PERMISSIONS_AUTO_DECISIONS_MODEL: $i18n.t(
			'settings.admin.interface.toolPermissionsDecisionsModel.label'
		),
		TOOL_PERMISSIONS_AUTO_DECISIONS_THRESHOLD: $i18n.t(
			'settings.admin.interface.toolPermissionsDecisionsThreshold.label'
		),
		TOOL_PERMISSIONS_AUTO_PROMPT: $i18n.t(
			'settings.admin.interface.toolPermissionsAutoPrompt.label'
		),
		ENABLE_TOOL_SEARCH: $i18n.t('settings.admin.interface.toolSearch.label'),
		TOOL_SEARCH_ENGINE: $i18n.t('settings.admin.interface.toolSearchEngine.label'),
		TOOL_SEARCH_DECISIONS_API_BASE_URL: $i18n.t(
			'settings.admin.interface.toolSearchDecisionsUrl.label'
		),
		TOOL_SEARCH_DECISIONS_API_KEY: $i18n.t('settings.admin.interface.toolSearchDecisionsKey.label'),
		TOOL_SEARCH_DECISIONS_MODEL: $i18n.t('settings.admin.interface.toolSearchDecisionsModel.label'),
		TOOL_SEARCH_DECISIONS_THRESHOLD: $i18n.t(
			'settings.admin.interface.toolSearchDecisionsThreshold.label'
		),
		TOOL_SEARCH_DECISIONS_PROMPT: $i18n.t(
			'settings.admin.interface.toolSearchDecisionsPrompt.label'
		),
		TOOL_SEARCH_STRUCTURED_OUTPUTS_MODEL: $i18n.t(
			'settings.admin.interface.toolSearchStructuredOutputsModel.label'
		),
		TOOL_SEARCH_DEFER_BUILTIN_TOOLS: $i18n.t(
			'settings.admin.interface.toolSearchDeferBuiltinTools.label'
		),
		TOOL_SEARCH_LIST_TOOLS: $i18n.t('settings.admin.interface.toolSearchListTools.label'),
		TOOL_SEARCH_DEFER_THRESHOLD: $i18n.t('settings.admin.interface.toolSearchThreshold.label'),
		TOOL_SEARCH_ALWAYS_LOADED: $i18n.t('settings.admin.interface.toolSearchAlwaysLoaded.label'),
		ENABLE_PROGRAMMATIC_TOOL_CALLING: $i18n.t(
			'settings.admin.interface.programmaticToolCalling.label'
		),
		PROGRAMMATIC_TOOL_CALLING_TIMEOUT: $i18n.t(
			'settings.admin.interface.programmaticToolCallingTimeout.label'
		),
		VISUALIZATION_PROMPT_TEMPLATE: $i18n.t('settings.admin.interface.visualizationPrompt.label'),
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
	const sensitiveKeys = [
		'TOOL_PERMISSIONS_AUTO_DECISIONS_API_KEY',
		'TOOL_SEARCH_DECISIONS_API_KEY'
	];

	const configuredParams = (params: Record<string, any> = {}) =>
		Object.fromEntries(
			Object.entries(params).filter(
				([_, value]) => value !== null && value !== '' && value !== undefined
			)
		);

	const updateInterfaceHandler = async () => {
		const taskConfigPayload = {
			...taskConfig,
			TASK_MODEL_PARAMS: configuredParams(taskConfig.TASK_MODEL_PARAMS)
		};

		try {
			[taskConfig, chatConfig, visibility] = await Promise.all([
				updateTaskConfig(localStorage.token, taskConfigPayload),
				updateChatConfig(localStorage.token, {
					...chatConfig,
					TOOL_SEARCH_ALWAYS_LOADED: toolSearchAlwaysLoaded
						.split(',')
						.map((item) => item.trim())
						.filter((item) => item !== '')
				}),
				setInterfaceVisibility(localStorage.token, visibility)
			]);
		} catch (error) {
			toast.error(
				Array.isArray(error) ? error.map((entry) => entry.msg).join('\n') : String(error)
			);
			return;
		}
		toolSearchAlwaysLoaded = (chatConfig.TOOL_SEARCH_ALWAYS_LOADED ?? []).join(', ');
		readChatConfigMetadata();
		appConfig.update((current) =>
			current
				? {
						...current,
						ui: { ...current.ui, visibility },
						features: {
							...current.features,
							enable_context_compaction: chatConfig.ENABLE_CONTEXT_COMPACTION,
							enable_tool_permissions: chatConfig.ENABLE_TOOL_PERMISSIONS,
							enable_tool_permissions_auto:
								chatConfig.ENABLE_TOOL_PERMISSIONS && chatConfig.ENABLE_TOOL_PERMISSIONS_AUTO,
							enable_title_generation: taskConfig.ENABLE_TITLE_GENERATION,
							enable_follow_up_generation: taskConfig.ENABLE_FOLLOW_UP_GENERATION,
							enable_tags_generation: taskConfig.ENABLE_TAGS_GENERATION,
							enable_autocomplete_generation: taskConfig.ENABLE_AUTOCOMPLETE_GENERATION
						}
					}
				: current
		);
		await tick();
		savedConfig = structuredClone(settings);
		saveHandler();
	};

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

	const init = async () => {
		try {
			[taskConfig, chatConfig, workspaceModels, baseModels] = await Promise.all([
				getTaskConfig(localStorage.token),
				getChatConfig(localStorage.token),
				getBaseModels(localStorage.token),
				getModels(localStorage.token)
			]);
			taskConfig.TASK_MODEL_PARAMS = taskConfig.TASK_MODEL_PARAMS ?? {};
			toolSearchAlwaysLoaded = (chatConfig.TOOL_SEARCH_ALWAYS_LOADED ?? []).join(', ');
			readChatConfigMetadata();

			baseModels = baseModels.filter((model: any) => !isMachine(model.owned_by));

			models = baseModels.map((m: any) => {
				const workspaceModel = workspaceModels.find((wm: any) => wm.id === m.id);

				if (workspaceModel) {
					return {
						...m,
						...workspaceModel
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

			console.debug('models', models);
		} catch (err) {
			const error = err as { detail?: string; message?: string };
			console.error('Failed to initialize Interface settings:', err);
			toast.error(error?.detail ?? error?.message ?? $i18n.t('Failed to load Interface settings'));
			models = [];
		}
	};

	onMount(async () => {
		await init();
		await tick();
		savedConfig = structuredClone(settings);
	});
</script>

{#if models !== null && taskConfig && chatConfig}
	<form
		class="flex h-full flex-col justify-between text-sm"
		on:submit|preventDefault={() => {
			updateInterfaceHandler();
		}}
	>
		<h2 class="text-sm font-medium text-base-900 dark:text-base-0 mb-4">
			{$i18n.t('settings.admin.interface.title')}
		</h2>

		<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pr-1.5">
			<VisibilitySettings bind:visibility />
			<AdminSettingSection title={$i18n.t('settings.admin.interface.sections.tasks.title')}>
				<div>
					<div class="mb-2">
						<div class="text-xs text-base-600 dark:text-base-400">
							{$i18n.t('settings.admin.interface.taskModel.label')}
						</div>
						<div class="mt-1.5 text-[0.6875rem] text-base-400 dark:text-base-600">
							{$i18n.t('settings.admin.interface.taskModel.description')}
						</div>
					</div>

					<div class="grid w-full grid-cols-1 gap-2.5 sm:grid-cols-2">
						<AdminSettingField
							label={$i18n.t('settings.admin.interface.localTaskModel.label')}
							forId="task-model"
						>
							<SettingsSelect
								id="task-model"
								bind:value={taskConfig.TASK_MODEL}
								className="w-full"
								placeholder={$i18n.t('Select a model')}
								on:change={() => {
									taskConfig.TASK_MODEL = normalizeModelSelection(taskConfig.TASK_MODEL);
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
							label={$i18n.t('settings.admin.interface.externalTaskModel.label')}
							forId="task-model-external"
						>
							<SettingsSelect
								id="task-model-external"
								bind:value={taskConfig.TASK_MODEL_EXTERNAL}
								className="w-full"
								placeholder={$i18n.t('Select a model')}
								on:change={() => {
									taskConfig.TASK_MODEL_EXTERNAL = normalizeModelSelection(
										taskConfig.TASK_MODEL_EXTERNAL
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
							class="flex w-full items-center justify-between gap-4 py-0.5 text-left"
							type="button"
							on:click={() => {
								showTaskParameters = !showTaskParameters;
							}}
						>
							<span class="text-xs text-base-600 dark:text-base-400">
								{$i18n.t('settings.admin.interface.taskModelParameters.label')}
							</span>
							<span class="text-[0.6875rem] text-base-400 dark:text-base-600">
								{showTaskParameters ? $i18n.t('Close') : $i18n.t('Configure')}
							</span>
						</button>

						{#if showTaskParameters}
							<div class="max-h-[24rem] overflow-y-auto pb-2 pr-1 scrollbar-hover">
								<AdvancedParams
									admin={true}
									custom={true}
									bind:params={taskConfig.TASK_MODEL_PARAMS}
								/>
							</div>
						{/if}
					</div>
				</div>
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('settings.admin.interface.sections.chat.title')}>
				<AdminSettingRow
					label={$i18n.t('settings.admin.interface.contextCompaction.label')}
					description={$i18n.t('settings.admin.interface.contextCompaction.description')}
					let:labelId
				>
					<Switch bind:state={chatConfig.ENABLE_CONTEXT_COMPACTION} ariaLabelledbyId={labelId} />
				</AdminSettingRow>

				{#if chatConfig.ENABLE_CONTEXT_COMPACTION}
					<AdminSettingField
						label={$i18n.t('settings.admin.interface.contextCompactionModel.label')}
						description={$i18n.t('settings.admin.interface.contextCompactionModel.description')}
						forId="context-compaction-model"
					>
						<SettingsSelect
							id="context-compaction-model"
							bind:value={chatConfig.CONTEXT_COMPACTION_MODEL}
							className="w-full"
							placeholder={$i18n.t('Select a model')}
							on:change={() => {
								chatConfig.CONTEXT_COMPACTION_MODEL = normalizeModelSelection(
									chatConfig.CONTEXT_COMPACTION_MODEL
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
						label={$i18n.t('settings.admin.interface.tokenThreshold.label')}
						description={$i18n.t('settings.admin.interface.tokenThreshold.description')}
						forId="context-compaction-token-threshold"
					>
						<input
							id="context-compaction-token-threshold"
							type="number"
							min="1"
							step="1"
							class={inputClass}
							bind:value={chatConfig.CONTEXT_COMPACTION_TOKEN_THRESHOLD}
						/>
					</AdminSettingField>

					<AdminSettingField
						label={$i18n.t('settings.admin.interface.tokenCap.label')}
						description={$i18n.t('settings.admin.interface.tokenCap.description')}
						forId="context-compaction-token-cap"
					>
						<input
							id="context-compaction-token-cap"
							type="number"
							min="1"
							step="1"
							class={inputClass}
							bind:value={chatConfig.CONTEXT_COMPACTION_TOKEN_CAP}
						/>
					</AdminSettingField>

					<AdminSettingField
						label={$i18n.t('settings.admin.interface.retainedMessages.label')}
						description={$i18n.t('settings.admin.interface.retainedMessages.description')}
						forId="context-compaction-retained-messages"
					>
						<input
							id="context-compaction-retained-messages"
							type="number"
							min="10"
							max="50"
							step="1"
							class={inputClass}
							bind:value={chatConfig.CONTEXT_COMPACTION_RETENTION_PERCENTAGE}
						/>
					</AdminSettingField>

					<AdminSettingField
						label={$i18n.t('settings.admin.interface.contextCompactionPrompt.label')}
						description={$i18n.t('settings.admin.interface.contextCompactionPrompt.description')}
					>
						<Textarea
							className={textareaClass}
							bind:value={chatConfig.CONTEXT_COMPACTION_PROMPT_TEMPLATE}
							maxSize={300}
							placeholder={$i18n.t(
								'Leave empty to use the default prompt, or enter a custom prompt'
							)}
						/>
						<div class="mt-1 text-[0.6875rem] text-base-400 dark:text-base-600">
							{$i18n.t('settings.admin.interface.availableVariables.label')}:
							<code>{'{{PREVIOUS_SUMMARY}}'}</code>,
							<code>{'{{COMPACTED_MESSAGES}}'}</code>,
							<code>{'{{RECENT_MESSAGES}}'}</code>,
							<code>{'{{MESSAGES}}'}</code>,
							<code>{'{{CURRENT_DATE}}'}</code>
						</div>
					</AdminSettingField>
				{/if}
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('settings.admin.interface.sections.tools.title')}>
				<AdminSettingRow
					label={$i18n.t('settings.admin.interface.toolCallLabels.label')}
					description={$i18n.t('settings.admin.interface.toolCallLabels.description')}
					let:labelId
				>
					<Switch bind:state={chatConfig.ENABLE_TOOL_CALL_LABELS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>

				<AdminSettingRow
					label={$i18n.t('settings.admin.interface.toolPermissions.label')}
					description={$i18n.t('settings.admin.interface.toolPermissions.description')}
					let:labelId
				>
					<div slot="label" class="flex items-center gap-2">
						<span>{$i18n.t('settings.admin.interface.toolPermissions.label')}</span>
						<ExperimentalBadge />
					</div>
					<Switch bind:state={chatConfig.ENABLE_TOOL_PERMISSIONS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>

				{#if chatConfig.ENABLE_TOOL_PERMISSIONS}
					<AdminSettingRow
						label={$i18n.t('settings.admin.interface.toolPermissionsAuto.label')}
						description={$i18n.t('settings.admin.interface.toolPermissionsAuto.description')}
						let:labelId
					>
						<Switch
							bind:state={chatConfig.ENABLE_TOOL_PERMISSIONS_AUTO}
							ariaLabelledbyId={labelId}
						/>
					</AdminSettingRow>
					{#if chatConfig.ENABLE_TOOL_PERMISSIONS_AUTO}
						<AdminSettingRow
							label={$i18n.t('settings.admin.interface.toolPermissionsAutoEngine.label')}
							let:labelId
						>
							<SettingsSelect
								id={`${labelId}-control`}
								bind:value={chatConfig.TOOL_PERMISSIONS_AUTO_ENGINE}
							>
								<option value="">{$i18n.t('Default')}</option>
								<option value="decisions">Decisions API</option>
							</SettingsSelect>
						</AdminSettingRow>
						{#if chatConfig.TOOL_PERMISSIONS_AUTO_ENGINE === 'decisions'}
							<div class="grid grid-cols-1 gap-2 sm:grid-cols-2">
								<AdminSettingField
									label={$i18n.t('settings.admin.interface.toolPermissionsDecisionsUrl.label')}
									description={$i18n.t(
										'settings.admin.interface.toolPermissionsDecisionsUrl.description'
									)}
									forId="tool-permissions-decisions-url"
								>
									<input
										id="tool-permissions-decisions-url"
										type="url"
										class={inputClass}
										bind:value={chatConfig.TOOL_PERMISSIONS_AUTO_DECISIONS_API_BASE_URL}
										required
									/>
								</AdminSettingField>
								<AdminSettingField
									label={$i18n.t('settings.admin.interface.toolPermissionsDecisionsKey.label')}
									forId="tool-permissions-decisions-key"
								>
									<SensitiveInput
										id="tool-permissions-decisions-key"
										type="password"
										variant="settings"
										bind:value={chatConfig.TOOL_PERMISSIONS_AUTO_DECISIONS_API_KEY}
										required={false}
										screenReader={false}
									/>
								</AdminSettingField>
								<AdminSettingField
									label={$i18n.t('settings.admin.interface.toolPermissionsDecisionsModel.label')}
									forId="tool-permissions-decisions-model"
								>
									<input
										id="tool-permissions-decisions-model"
										class={inputClass}
										bind:value={chatConfig.TOOL_PERMISSIONS_AUTO_DECISIONS_MODEL}
										required
									/>
								</AdminSettingField>
								<AdminSettingField
									label={$i18n.t(
										'settings.admin.interface.toolPermissionsDecisionsThreshold.label'
									)}
									description={$i18n.t(
										'settings.admin.interface.toolPermissionsDecisionsThreshold.description'
									)}
									forId="tool-permissions-decisions-threshold"
								>
									<input
										id="tool-permissions-decisions-threshold"
										type="number"
										min="0"
										max="1"
										step="0.01"
										class={inputClass}
										bind:value={chatConfig.TOOL_PERMISSIONS_AUTO_DECISIONS_THRESHOLD}
										required
									/>
								</AdminSettingField>
							</div>
						{/if}
						<AdminSettingField
							label={$i18n.t('settings.admin.interface.toolPermissionsAutoPrompt.label')}
							description={$i18n.t(
								'settings.admin.interface.toolPermissionsAutoPrompt.description'
							)}
							forId="tool-permissions-auto-prompt"
						>
							<Textarea
								id="tool-permissions-auto-prompt"
								className={textareaClass}
								bind:value={chatConfig.TOOL_PERMISSIONS_AUTO_PROMPT}
								maxSize={300}
								placeholder={defaultPermissionsPrompt}
							/>
						</AdminSettingField>
					{/if}
				{/if}

				<AdminSettingRow
					label={$i18n.t('settings.admin.interface.toolSearch.label')}
					description={$i18n.t('settings.admin.interface.toolSearch.description')}
					let:labelId
				>
					<div slot="label" class="flex items-center gap-2">
						<span>{$i18n.t('settings.admin.interface.toolSearch.label')}</span>
						<ExperimentalBadge />
					</div>
					<Switch bind:state={chatConfig.ENABLE_TOOL_SEARCH} ariaLabelledbyId={labelId} />
				</AdminSettingRow>

				{#if chatConfig.ENABLE_TOOL_SEARCH}
					<AdminSettingRow
						label={$i18n.t('settings.admin.interface.toolSearchEngine.label')}
						description={$i18n.t('settings.admin.interface.toolSearchEngine.description')}
						let:labelId
					>
						<SettingsSelect id={`${labelId}-control`} bind:value={chatConfig.TOOL_SEARCH_ENGINE}>
							<option value="bm25">BM25</option>
							<option value="embeddings"
								>{$i18n.t('settings.admin.interface.toolSearchEmbeddings.label')}</option
							>
							<option value="decisions">Decisions API</option>
							<option value="structured_outputs">Structured Outputs</option>
						</SettingsSelect>
					</AdminSettingRow>

					{#if chatConfig.TOOL_SEARCH_ENGINE === 'embeddings'}
						<p class="text-xs text-base-500 dark:text-base-400">
							{$i18n.t('settings.admin.interface.toolSearchEmbeddings.description', {
								model: toolSearchEmbeddingModel || $i18n.t('Not configured')
							})}
							<a class="underline" href="/admin/settings/documents">
								{$i18n.t('settings.admin.interface.toolSearchEmbeddings.settings')}
							</a>
						</p>
					{:else if chatConfig.TOOL_SEARCH_ENGINE === 'decisions' || chatConfig.TOOL_SEARCH_ENGINE === 'structured_outputs'}
						<div class="grid grid-cols-1 gap-2 sm:grid-cols-2">
							{#if chatConfig.TOOL_SEARCH_ENGINE === 'structured_outputs'}
								<AdminSettingField
									label={$i18n.t('settings.admin.interface.toolSearchStructuredOutputsModel.label')}
									description={$i18n.t(
										'settings.admin.interface.toolSearchStructuredOutputsModel.description'
									)}
									forId="tool-search-structured-outputs-model"
								>
									<SettingsSelect
										id="tool-search-structured-outputs-model"
										bind:value={chatConfig.TOOL_SEARCH_STRUCTURED_OUTPUTS_MODEL}
										className="w-full"
										placeholder={$i18n.t('Select a model')}
									>
										<option value="" disabled>{$i18n.t('Select a model')}</option>
										{#each modelOptions as model}
											<option value={model.id} class="bg-base-100 dark:bg-base-700">
												{model.name}
												{model?.connection_type === 'local' ? `(${$i18n.t('Local')})` : ''}
											</option>
										{/each}
									</SettingsSelect>
								</AdminSettingField>
							{:else}
								<AdminSettingField
									label={$i18n.t('settings.admin.interface.toolSearchDecisionsUrl.label')}
									description={$i18n.t(
										'settings.admin.interface.toolSearchDecisionsUrl.description'
									)}
									forId="tool-search-decisions-url"
								>
									<input
										id="tool-search-decisions-url"
										type="url"
										class={inputClass}
										bind:value={chatConfig.TOOL_SEARCH_DECISIONS_API_BASE_URL}
										required
									/>
								</AdminSettingField>
								<AdminSettingField
									label={$i18n.t('settings.admin.interface.toolSearchDecisionsKey.label')}
									forId="tool-search-decisions-key"
								>
									<SensitiveInput
										id="tool-search-decisions-key"
										type="password"
										variant="settings"
										bind:value={chatConfig.TOOL_SEARCH_DECISIONS_API_KEY}
										required={false}
										screenReader={false}
									/>
								</AdminSettingField>
								<AdminSettingField
									label={$i18n.t('settings.admin.interface.toolSearchDecisionsModel.label')}
									forId="tool-search-decisions-model"
								>
									<input
										id="tool-search-decisions-model"
										class={inputClass}
										bind:value={chatConfig.TOOL_SEARCH_DECISIONS_MODEL}
										required
									/>
								</AdminSettingField>
							{/if}
							<AdminSettingField
								label={$i18n.t('settings.admin.interface.toolSearchDecisionsThreshold.label')}
								description={$i18n.t(
									'settings.admin.interface.toolSearchDecisionsThreshold.description'
								)}
								forId="tool-search-decisions-threshold"
							>
								<input
									id="tool-search-decisions-threshold"
									type="number"
									min="0"
									max="1"
									step="0.01"
									class={inputClass}
									bind:value={chatConfig.TOOL_SEARCH_DECISIONS_THRESHOLD}
									required
								/>
							</AdminSettingField>
						</div>
						<AdminSettingField
							label={$i18n.t('settings.admin.interface.toolSearchDecisionsPrompt.label')}
							description={$i18n.t(
								'settings.admin.interface.toolSearchDecisionsPrompt.description'
							)}
							forId="tool-search-decisions-prompt"
						>
							<Textarea
								id="tool-search-decisions-prompt"
								className={textareaClass}
								bind:value={chatConfig.TOOL_SEARCH_DECISIONS_PROMPT}
								maxSize={300}
								placeholder={defaultDecisionsPrompt}
							/>
						</AdminSettingField>
					{/if}

					<AdminSettingRow
						label={$i18n.t('settings.admin.interface.toolSearchDeferBuiltinTools.label')}
						description={$i18n.t(
							'settings.admin.interface.toolSearchDeferBuiltinTools.description'
						)}
						let:labelId
					>
						<Switch
							bind:state={chatConfig.TOOL_SEARCH_DEFER_BUILTIN_TOOLS}
							ariaLabelledbyId={labelId}
						/>
					</AdminSettingRow>

					<AdminSettingRow
						label={$i18n.t('settings.admin.interface.toolSearchListTools.label')}
						description={$i18n.t('settings.admin.interface.toolSearchListTools.description')}
						let:labelId
					>
						<Switch bind:state={chatConfig.TOOL_SEARCH_LIST_TOOLS} ariaLabelledbyId={labelId} />
					</AdminSettingRow>

					<AdminSettingRow
						label={$i18n.t('settings.admin.interface.toolSearchThreshold.label')}
						description={$i18n.t('settings.admin.interface.toolSearchThreshold.description')}
						let:labelId
					>
						<div class="w-24">
							<input
								id={`${labelId}-control`}
								type="number"
								min="0"
								step="1"
								class={inputClass}
								bind:value={chatConfig.TOOL_SEARCH_DEFER_THRESHOLD}
							/>
						</div>
					</AdminSettingRow>

					<AdminSettingField
						label={$i18n.t('settings.admin.interface.toolSearchAlwaysLoaded.label')}
						description={$i18n.t('settings.admin.interface.toolSearchAlwaysLoaded.description')}
						forId="tool-search-always-loaded"
					>
						<input
							id="tool-search-always-loaded"
							class={inputClass}
							type="text"
							placeholder={$i18n.t('settings.admin.interface.toolSearchAlwaysLoaded.placeholder')}
							bind:value={toolSearchAlwaysLoaded}
							autocomplete="off"
						/>
					</AdminSettingField>
				{/if}

				<AdminSettingRow
					label={$i18n.t('settings.admin.interface.programmaticToolCalling.label')}
					description={$i18n.t('settings.admin.interface.programmaticToolCalling.description')}
					let:labelId
				>
					<div slot="label" class="flex items-center gap-2">
						<span>{$i18n.t('settings.admin.interface.programmaticToolCalling.label')}</span>
						<ExperimentalBadge />
					</div>
					<Switch
						bind:state={chatConfig.ENABLE_PROGRAMMATIC_TOOL_CALLING}
						ariaLabelledbyId={labelId}
					/>
				</AdminSettingRow>

				{#if chatConfig.ENABLE_PROGRAMMATIC_TOOL_CALLING}
					<AdminSettingRow
						label={$i18n.t('settings.admin.interface.programmaticToolCallingTimeout.label')}
						description={$i18n.t(
							'settings.admin.interface.programmaticToolCallingTimeout.description'
						)}
						let:labelId
					>
						<div class="w-24">
							<input
								id={`${labelId}-control`}
								type="number"
								min="1"
								step="1"
								class={inputClass}
								bind:value={chatConfig.PROGRAMMATIC_TOOL_CALLING_TIMEOUT}
							/>
						</div>
					</AdminSettingRow>
				{/if}

				<AdminSettingField
					label={$i18n.t('settings.admin.interface.visualizationPrompt.label')}
					description={$i18n.t('settings.admin.interface.visualizationPrompt.description')}
					forId="visualization-prompt"
				>
					<Textarea
						id="visualization-prompt"
						className={textareaClass}
						bind:value={chatConfig.VISUALIZATION_PROMPT_TEMPLATE}
						maxSize={300}
						placeholder={$i18n.t('Leave empty to use the default prompt, or enter a custom prompt')}
					/>
				</AdminSettingField>
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('settings.admin.interface.sections.generation.title')}>
				<AdminSettingRow
					label={$i18n.t('settings.admin.interface.titleGeneration.label')}
					description={$i18n.t('settings.admin.interface.titleGeneration.description')}
					let:labelId
				>
					<Switch bind:state={taskConfig.ENABLE_TITLE_GENERATION} ariaLabelledbyId={labelId} />
				</AdminSettingRow>

				{#if taskConfig.ENABLE_TITLE_GENERATION}
					<AdminSettingField
						label={$i18n.t('settings.admin.interface.titleGenerationPrompt.label')}
						description={$i18n.t('settings.admin.interface.titleGenerationPrompt.description')}
					>
						<Textarea
							className={textareaClass}
							bind:value={taskConfig.TITLE_GENERATION_PROMPT_TEMPLATE}
							maxSize={300}
							placeholder={$i18n.t(
								'Leave empty to use the default prompt, or enter a custom prompt'
							)}
						/>
					</AdminSettingField>
				{/if}

				<AdminSettingRow
					label={$i18n.t('settings.admin.interface.voiceModePrompt.label')}
					description={$i18n.t('settings.admin.interface.voiceModePrompt.description')}
					let:labelId
				>
					<Switch bind:state={taskConfig.ENABLE_VOICE_MODE_PROMPT} ariaLabelledbyId={labelId} />
				</AdminSettingRow>

				{#if taskConfig.ENABLE_VOICE_MODE_PROMPT}
					<AdminSettingField
						label={$i18n.t('settings.admin.interface.promptTemplate.label')}
						description={$i18n.t('settings.admin.interface.promptTemplate.description')}
					>
						<Textarea
							className={textareaClass}
							bind:value={taskConfig.VOICE_MODE_PROMPT_TEMPLATE}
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
					<Switch bind:state={taskConfig.ENABLE_FOLLOW_UP_GENERATION} ariaLabelledbyId={labelId} />
				</AdminSettingRow>

				{#if taskConfig.ENABLE_FOLLOW_UP_GENERATION}
					<AdminSettingField
						label={$i18n.t('settings.admin.interface.followUpGenerationPrompt.label')}
						description={$i18n.t('settings.admin.interface.followUpGenerationPrompt.description')}
					>
						<Textarea
							className={textareaClass}
							bind:value={taskConfig.FOLLOW_UP_GENERATION_PROMPT_TEMPLATE}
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
					<Switch bind:state={taskConfig.ENABLE_TAGS_GENERATION} ariaLabelledbyId={labelId} />
				</AdminSettingRow>

				{#if taskConfig.ENABLE_TAGS_GENERATION}
					<AdminSettingField
						label={$i18n.t('settings.admin.interface.tagsGenerationPrompt.label')}
						description={$i18n.t('settings.admin.interface.tagsGenerationPrompt.description')}
					>
						<Textarea
							className={textareaClass}
							bind:value={taskConfig.TAGS_GENERATION_PROMPT_TEMPLATE}
							maxSize={300}
							placeholder={$i18n.t(
								'Leave empty to use the default prompt, or enter a custom prompt'
							)}
						/>
					</AdminSettingField>
				{/if}

				<AdminSettingRow
					label={$i18n.t('settings.admin.interface.retrievalQueryGeneration.label')}
					description={$i18n.t('settings.admin.interface.retrievalQueryGeneration.description')}
					let:labelId
				>
					<Switch
						bind:state={taskConfig.ENABLE_RETRIEVAL_QUERY_GENERATION}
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
							bind:state={taskConfig.ENABLE_SEARCH_QUERY_GENERATION}
							ariaLabelledbyId={labelId}
						/>
					</AdminSettingRow>
				{/if}

				<AdminSettingField
					label={$i18n.t('settings.admin.interface.queryGenerationPrompt.label')}
					description={$i18n.t('settings.admin.interface.queryGenerationPrompt.description')}
				>
					<Textarea
						className={textareaClass}
						bind:value={taskConfig.QUERY_GENERATION_PROMPT_TEMPLATE}
						maxSize={300}
						placeholder={$i18n.t('Leave empty to use the default prompt, or enter a custom prompt')}
					/>
				</AdminSettingField>

				<AdminSettingRow
					label={$i18n.t('settings.admin.interface.autocompleteGeneration.label')}
					description={$i18n.t('settings.admin.interface.autocompleteGeneration.description')}
					let:labelId
				>
					<Switch
						bind:state={taskConfig.ENABLE_AUTOCOMPLETE_GENERATION}
						ariaLabelledbyId={labelId}
					/>
				</AdminSettingRow>

				{#if taskConfig.ENABLE_AUTOCOMPLETE_GENERATION}
					<AdminSettingField
						label={$i18n.t('settings.admin.interface.autocompleteGenerationInputMaxLength.label')}
						description={$i18n.t(
							'settings.admin.interface.autocompleteGenerationInputMaxLength.description'
						)}
						forId="autocomplete-generation-input-max-length"
					>
						<input
							id="autocomplete-generation-input-max-length"
							type="number"
							min="-1"
							step="1"
							class={inputClass}
							bind:value={taskConfig.AUTOCOMPLETE_GENERATION_INPUT_MAX_LENGTH}
							placeholder={$i18n.t('-1 for no limit, or a positive integer for a specific limit')}
						/>
					</AdminSettingField>

					<AdminSettingField
						label={$i18n.t('settings.admin.interface.autocompleteGenerationPrompt.label')}
						description={$i18n.t(
							'settings.admin.interface.autocompleteGenerationPrompt.description'
						)}
					>
						<Textarea
							className={textareaClass}
							bind:value={taskConfig.AUTOCOMPLETE_GENERATION_PROMPT_TEMPLATE}
							maxSize={300}
							placeholder={$i18n.t(
								'Leave empty to use the default prompt, or enter a custom prompt'
							)}
						/>
					</AdminSettingField>
				{/if}

				<AdminSettingField
					label={$i18n.t('settings.admin.interface.imagePromptGenerationPrompt.label')}
					description={$i18n.t('settings.admin.interface.imagePromptGenerationPrompt.description')}
				>
					<Textarea
						className={textareaClass}
						bind:value={taskConfig.IMAGE_PROMPT_GENERATION_PROMPT_TEMPLATE}
						maxSize={300}
						placeholder={$i18n.t('Leave empty to use the default prompt, or enter a custom prompt')}
					/>
				</AdminSettingField>

				<AdminSettingField
					label={$i18n.t('settings.admin.interface.toolsFunctionCallingPrompt.label')}
					description={$i18n.t('settings.admin.interface.toolsFunctionCallingPrompt.description')}
				>
					<Textarea
						className={textareaClass}
						bind:value={taskConfig.TOOLS_FUNCTION_CALLING_PROMPT_TEMPLATE}
						maxSize={300}
						placeholder={$i18n.t('Leave empty to use the default prompt, or enter a custom prompt')}
					/>
				</AdminSettingField>
			</AdminSettingSection>
		</div>

		<div class="flex justify-end pt-6 text-sm font-normal">
			<AdminSettingSaveButton {settings} {savedConfig} labels={settingLabels} {sensitiveKeys} />
		</div>
	</form>
{:else}
	<div class="flex h-full w-full items-center justify-center">
		<Spinner className="size-5" />
	</div>
{/if}
