<script lang="ts">
	import { getAccessToken, clearAccessToken } from '$lib/stores/session';
	import { getBackendConfig, getModels } from '$lib/apis';
	import { getAdminConfig, updateAdminConfig } from '$lib/apis/auths';
	import { getChatConfig, updateChatConfig } from '$lib/apis/chats';
	import { getBaseModels } from '$lib/apis/models';
	import { onMount, getContext, tick } from 'svelte';
	import { toast } from 'svelte-sonner';

	import Switch from '$lib/components/common/Switch.svelte';
	import Textarea from '$lib/components/common/Textarea.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';
	import SensitiveInput from '$lib/components/common/SensitiveInput.svelte';
	import ExperimentalBadge from '$lib/components/common/ExperimentalBadge.svelte';
	import AdminSettingField from './AdminSettingField.svelte';
	import AdminSettingRow from './AdminSettingRow.svelte';
	import AdminSettingSection from './AdminSettingSection.svelte';
	import AdminSettingSaveButton from './AdminSettingSaveButton.svelte';
	import { getChangedKeys } from '$lib/utils';
	import { config } from '$lib/stores';
	import { isMachine } from '$lib/utils/machines';

	export let saveHandler: () => void;

	const i18n: any = getContext('i18n');

	let adminConfig: any = null;
	let chatConfig: any = null;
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
	let saving = false;

	let savedConfig: Record<string, any> | null = null;

	export let dirty = false;
	$: dirty = getChangedKeys(savedConfig, settings).length > 0;
	// An empty engine would show an empty dropdown; start from the default engine.
	$: if (adminConfig?.ENABLE_TOOL_SANDBOX && !adminConfig.TOOL_SANDBOX_ENGINE) {
		adminConfig.TOOL_SANDBOX_ENGINE = 'monty';
	}
	$: settings = {
		...adminConfig,
		...chatConfig,
		TOOL_SEARCH_ALWAYS_LOADED: toolSearchAlwaysLoaded
	};
	$: settingLabels = {
		ENABLE_COMMUNITY_SHARING: $i18n.t('settings.admin.general.communitySharing.label'),
		ENABLE_MESSAGE_RATING: $i18n.t('settings.admin.general.messageRating.label'),
		ENABLE_FOLDERS: $i18n.t('settings.admin.general.folders.label'),
		FOLDER_MAX_FILE_COUNT: $i18n.t('settings.admin.general.folderMaxFileCount.label'),
		ENABLE_MEMORIES: $i18n.t('settings.admin.general.memories.label'),
		ENABLE_MEMORY_SYSTEM_CONTEXT: $i18n.t('settings.admin.general.memorySystemContext.label'),
		ENABLE_MEMORY_BACKGROUND_REVIEW: $i18n.t('settings.admin.general.memoryBackgroundReview.label'),
		MEMORIES_REVIEW_INTERVAL_TURNS: $i18n.t('settings.admin.general.memoryReviewInterval.label'),
		MEMORIES_USER_CHAR_LIMIT: $i18n.t('settings.admin.general.memoryUserCharLimit.label'),
		MEMORIES_CONTEXT_CHAR_LIMIT: $i18n.t('settings.admin.general.memoryContextCharLimit.label'),
		ENABLE_SKILL_LAZY_LOADING: $i18n.t('settings.admin.general.skillLazyLoading.label'),
		SKILL_CONTENT_MAX_CHARS: $i18n.t('settings.admin.general.skillContentMaxChars.label'),
		SKILL_PREVIEW_MAX_CHARS: $i18n.t('settings.admin.general.skillPreviewMaxChars.label'),
		VIEW_CHAT_MAX_CHARS: $i18n.t('settings.admin.general.viewChatMaxChars.label'),
		TOOL_OUTPUT_MAX_CHARS: $i18n.t('settings.admin.general.toolOutputMaxChars.label'),
		ENABLE_TOOL_SANDBOX: $i18n.t('settings.admin.general.toolSandbox.label'),
		TOOL_SANDBOX_ENGINE: $i18n.t('settings.admin.general.toolSandboxEngine.label'),
		ENABLE_NOTES: $i18n.t('settings.admin.general.notes.label'),
		ENABLE_COMMENTS: $i18n.t('settings.admin.general.comments.label'),
		ENABLE_NOTIFICATIONS: $i18n.t('settings.admin.general.notifications.label'),
		ENABLE_CHANNELS: $i18n.t('settings.admin.general.channels.label'),
		ENABLE_TEAMS: $i18n.t('settings.admin.general.teams.label'),
		ENABLE_TASKS: $i18n.t('settings.admin.general.tasks.label'),
		ENABLE_CANVAS: $i18n.t('settings.admin.general.canvas.label'),
		ENABLE_ARTIFACTS: $i18n.t('settings.admin.general.artifacts.label'),
		ENABLE_ENCRYPTED_CHANNELS: $i18n.t('settings.admin.general.encryptedChannels.label'),
		CHANNEL_MODEL_RESPONSE_MODE: $i18n.t('settings.admin.general.modelResponseMode.label'),
		ENABLE_APPS: $i18n.t('settings.admin.general.apps.label'),
		ENABLE_TETHER: $i18n.t('settings.admin.general.tether.label'),
		ENABLE_CALENDAR: $i18n.t('settings.admin.general.calendar.label'),
		ENABLE_CALENDAR_SUBSCRIPTIONS: $i18n.t('settings.admin.general.calendarSubscriptions.label'),
		ENABLE_CALENDAR_PUBLISHING: $i18n.t('settings.admin.general.calendarPublishing.label'),
		ENABLE_CALENDAR_CALDAV: $i18n.t('settings.admin.general.calendarCaldav.label'),
		ENABLE_AUTOMATIONS: $i18n.t('settings.admin.general.automations.label'),
		ENABLE_AUTOMATION_WEBHOOKS: $i18n.t('settings.admin.general.automationWebhooks.label'),
		AUTOMATION_CODE_TIMEOUT: $i18n.t('settings.admin.general.automationCodeTimeout.label'),
		AUTOMATION_MAX_COUNT: $i18n.t('settings.admin.general.automationMaxCount.label'),
		AUTOMATION_MIN_INTERVAL: $i18n.t('settings.admin.general.automationMinInterval.label'),
		AUTOMATION_MAX_CONCURRENT: $i18n.t('settings.admin.general.automationMaxConcurrent.label'),
		AUTOMATION_AUTH_TOKEN_EXPIRES_IN: $i18n.t(
			'settings.admin.general.automationAuthTokenExpiresIn.label'
		),
		ENABLE_USER_WEBHOOKS: $i18n.t('settings.admin.general.userWebhooks.label'),
		ENABLE_USER_STATUS: $i18n.t('settings.admin.general.userStatus.label'),
		RESPONSE_WATERMARK: $i18n.t('settings.admin.general.responseWatermark.label'),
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
		VISUALIZATION_PROMPT_TEMPLATE: $i18n.t('settings.admin.interface.visualizationPrompt.label')
	};
	const sensitiveKeys = [
		'TOOL_PERMISSIONS_AUTO_DECISIONS_API_KEY',
		'TOOL_SEARCH_DECISIONS_API_KEY'
	];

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
			const [res, updatedChatConfig] = await Promise.all([
				updateAdminConfig(getAccessToken(), {
					...adminConfig,
					SKILL_CONTENT_MAX_CHARS: adminConfig.SKILL_CONTENT_MAX_CHARS ?? null,
					SKILL_PREVIEW_MAX_CHARS: adminConfig.SKILL_PREVIEW_MAX_CHARS ?? null,
					VIEW_CHAT_MAX_CHARS: adminConfig.VIEW_CHAT_MAX_CHARS ?? null,
					TOOL_OUTPUT_MAX_CHARS: adminConfig.TOOL_OUTPUT_MAX_CHARS ?? null,
					AUTOMATION_CODE_TIMEOUT: adminConfig.AUTOMATION_CODE_TIMEOUT || null
				}),
				updateChatConfig(getAccessToken(), {
					...chatConfig,
					TOOL_SEARCH_ALWAYS_LOADED: toolSearchAlwaysLoaded
						.split(',')
						.map((item) => item.trim())
						.filter((item) => item !== '')
				})
			]);
			if (!res) throw new Error($i18n.t('Failed to update settings'));
			if (res.sessions_revoked) {
				clearAccessToken();
				window.location.href = '/auth?state=logout&form=signin';
				return;
			}
			chatConfig = updatedChatConfig;
			toolSearchAlwaysLoaded = (chatConfig.TOOL_SEARCH_ALWAYS_LOADED ?? []).join(', ');
			readChatConfigMetadata();
			await config.set(await getBackendConfig());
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
			[adminConfig, chatConfig, workspaceModels, baseModels] = await Promise.all([
				getAdminConfig(getAccessToken()),
				getChatConfig(getAccessToken()),
				getBaseModels(getAccessToken()),
				getModels(getAccessToken())
			]);
			toolSearchAlwaysLoaded = (chatConfig.TOOL_SEARCH_ALWAYS_LOADED ?? []).join(', ');
			readChatConfigMetadata();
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

{#if adminConfig !== null && chatConfig !== null && models !== null}
	<form
		class="flex h-full flex-col justify-between text-sm"
		on:submit|preventDefault={() => {
			updateHandler();
		}}
	>
		<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
			<AdminSettingSection title={$i18n.t('settings.admin.general.sections.features.title')} first>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.notes.label')}
					description={$i18n.t('settings.admin.general.notes.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_NOTES} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.channels.label')}
					description={$i18n.t('settings.admin.general.channels.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_CHANNELS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				{#if adminConfig.ENABLE_CHANNELS}
					<AdminSettingRow
						label={$i18n.t('settings.admin.general.encryptedChannels.label')}
						description={$i18n.t('settings.admin.general.encryptedChannels.description')}
						labelClassName="text-base-500 dark:text-base-400"
						let:labelId
					>
						<Switch bind:state={adminConfig.ENABLE_ENCRYPTED_CHANNELS} ariaLabelledbyId={labelId} />
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.general.modelResponseMode.label')}
						description={$i18n.t('settings.admin.general.modelResponseMode.description')}
						labelClassName="text-base-500 dark:text-base-400"
						let:labelId
					>
						<SettingsSelect
							id={`${labelId}-control`}
							bind:value={adminConfig.CHANNEL_MODEL_RESPONSE_MODE}
						>
							<option value="thread">{$i18n.t('Thread')}</option>
							<option value="channel">{$i18n.t('Channel')}</option>
						</SettingsSelect>
					</AdminSettingRow>
				{/if}
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.teams.label')}
					description={$i18n.t('settings.admin.general.teams.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_TEAMS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.tasks.label')}
					description={$i18n.t('settings.admin.general.tasks.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_TASKS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.canvas.label')}
					description={$i18n.t('settings.admin.general.canvas.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_CANVAS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.artifacts.label')}
					description={$i18n.t('settings.admin.general.artifacts.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_ARTIFACTS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.userStatus.label')}
					description={$i18n.t('settings.admin.general.userStatus.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_USER_STATUS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.calendar.label')}
					description={$i18n.t('settings.admin.general.calendar.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_CALENDAR} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				{#if adminConfig.ENABLE_CALENDAR}
					<AdminSettingRow
						label={$i18n.t('settings.admin.general.calendarSubscriptions.label')}
						description={$i18n.t('settings.admin.general.calendarSubscriptions.description')}
						let:labelId
					>
						<Switch
							bind:state={adminConfig.ENABLE_CALENDAR_SUBSCRIPTIONS}
							ariaLabelledbyId={labelId}
						/>
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.general.calendarPublishing.label')}
						description={$i18n.t('settings.admin.general.calendarPublishing.description')}
						let:labelId
					>
						<Switch
							bind:state={adminConfig.ENABLE_CALENDAR_PUBLISHING}
							ariaLabelledbyId={labelId}
						/>
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.general.calendarCaldav.label')}
						description={$i18n.t('settings.admin.general.calendarCaldav.description')}
						let:labelId
					>
						<Switch bind:state={adminConfig.ENABLE_CALENDAR_CALDAV} ariaLabelledbyId={labelId} />
					</AdminSettingRow>
				{/if}
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.automations.label')}
					description={$i18n.t('settings.admin.general.automations.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_AUTOMATIONS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				{#if adminConfig.ENABLE_AUTOMATIONS}
					<AdminSettingRow
						label={$i18n.t('settings.admin.general.automationWebhooks.label')}
						description={$i18n.t('settings.admin.general.automationWebhooks.description')}
						let:labelId
					>
						<Switch
							bind:state={adminConfig.ENABLE_AUTOMATION_WEBHOOKS}
							ariaLabelledbyId={labelId}
						/>
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.general.automationCodeTimeout.label')}
						description={$i18n.t('settings.admin.general.automationCodeTimeout.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							class="{inputClass} w-28!"
							type="number"
							min="1"
							step="1"
							bind:value={adminConfig.AUTOMATION_CODE_TIMEOUT}
						/>
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.general.automationMaxCount.label')}
						description={$i18n.t('settings.admin.general.automationMaxCount.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							class="{inputClass} w-28!"
							type="number"
							min="0"
							step="1"
							placeholder={$i18n.t('No limit')}
							bind:value={adminConfig.AUTOMATION_MAX_COUNT}
						/>
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.general.automationMinInterval.label')}
						description={$i18n.t('settings.admin.general.automationMinInterval.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							class="{inputClass} w-28!"
							type="number"
							min="0"
							step="1"
							placeholder={$i18n.t('No limit')}
							bind:value={adminConfig.AUTOMATION_MIN_INTERVAL}
						/>
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.general.automationMaxConcurrent.label')}
						description={$i18n.t('settings.admin.general.automationMaxConcurrent.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							class="{inputClass} w-28!"
							type="number"
							min="1"
							step="1"
							placeholder={$i18n.t('No limit')}
							bind:value={adminConfig.AUTOMATION_MAX_CONCURRENT}
						/>
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.general.automationAuthTokenExpiresIn.label')}
						description={$i18n.t('settings.admin.general.automationAuthTokenExpiresIn.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							class="{inputClass} w-28!"
							type="text"
							placeholder="1h"
							bind:value={adminConfig.AUTOMATION_AUTH_TOKEN_EXPIRES_IN}
						/>
					</AdminSettingRow>
				{/if}
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.apps.label')}
					description={$i18n.t('settings.admin.general.apps.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_APPS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.tether.label')}
					description={$i18n.t('settings.admin.general.tether.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_TETHER} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('Chats')}>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.folders.label')}
					description={$i18n.t('settings.admin.general.folders.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_FOLDERS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				{#if adminConfig.ENABLE_FOLDERS}
					<AdminSettingRow
						label={$i18n.t('settings.admin.general.folderMaxFileCount.label')}
						description={$i18n.t('settings.admin.general.folderMaxFileCount.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							class="{inputClass} w-28!"
							type="number"
							min="0"
							placeholder={$i18n.t('Leave empty for unlimited')}
							bind:value={adminConfig.FOLDER_MAX_FILE_COUNT}
						/>
					</AdminSettingRow>
				{/if}
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.memories.label')}
					description={$i18n.t('settings.admin.general.memories.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_MEMORIES} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				{#if adminConfig.ENABLE_MEMORIES}
					<AdminSettingRow
						label={$i18n.t('settings.admin.general.memorySystemContext.label')}
						description={$i18n.t('settings.admin.general.memorySystemContext.description')}
						labelClassName="text-base-500 dark:text-base-400"
						let:labelId
					>
						<Switch
							bind:state={adminConfig.ENABLE_MEMORY_SYSTEM_CONTEXT}
							ariaLabelledbyId={labelId}
						/>
					</AdminSettingRow>
					{#if adminConfig.ENABLE_MEMORY_SYSTEM_CONTEXT}
						<AdminSettingRow
							label={$i18n.t('settings.admin.general.memoryUserCharLimit.label')}
							description={$i18n.t('settings.admin.general.memoryUserCharLimit.description')}
							labelClassName="text-base-500 dark:text-base-400"
							let:labelId
						>
							<input
								id={`${labelId}-control`}
								class="{inputClass} w-28!"
								type="number"
								min="1"
								step="1"
								bind:value={adminConfig.MEMORIES_USER_CHAR_LIMIT}
							/>
						</AdminSettingRow>
						<AdminSettingRow
							label={$i18n.t('settings.admin.general.memoryContextCharLimit.label')}
							description={$i18n.t('settings.admin.general.memoryContextCharLimit.description')}
							labelClassName="text-base-500 dark:text-base-400"
							let:labelId
						>
							<input
								id={`${labelId}-control`}
								class="{inputClass} w-28!"
								type="number"
								min="1"
								step="1"
								bind:value={adminConfig.MEMORIES_CONTEXT_CHAR_LIMIT}
							/>
						</AdminSettingRow>
					{/if}
					<AdminSettingRow
						label={$i18n.t('settings.admin.general.memoryBackgroundReview.label')}
						description={$i18n.t('settings.admin.general.memoryBackgroundReview.description')}
						labelClassName="text-base-500 dark:text-base-400"
						let:labelId
					>
						<Switch
							bind:state={adminConfig.ENABLE_MEMORY_BACKGROUND_REVIEW}
							ariaLabelledbyId={labelId}
						/>
					</AdminSettingRow>
					{#if adminConfig.ENABLE_MEMORY_BACKGROUND_REVIEW}
						<AdminSettingRow
							label={$i18n.t('settings.admin.general.memoryReviewInterval.label')}
							description={$i18n.t('settings.admin.general.memoryReviewInterval.description')}
							labelClassName="text-base-500 dark:text-base-400"
							let:labelId
						>
							<input
								id={`${labelId}-control`}
								class="{inputClass} w-28!"
								type="number"
								min="1"
								step="1"
								bind:value={adminConfig.MEMORIES_REVIEW_INTERVAL_TURNS}
							/>
						</AdminSettingRow>
					{/if}
				{/if}
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.comments.label')}
					description={$i18n.t('settings.admin.general.comments.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_COMMENTS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.messageRating.label')}
					description={$i18n.t('settings.admin.general.messageRating.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_MESSAGE_RATING} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.communitySharing.label')}
					description={$i18n.t('settings.admin.general.communitySharing.description')}
					let:labelId
				>
					<!-- LICENSE covers this Open WebUI Community wordmark.
					Do not alter, remove, obscure, or replace it except as LICENSE permits:
					https://docs.openwebui.com/license. -->
					<Switch bind:state={adminConfig.ENABLE_COMMUNITY_SHARING} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				<AdminSettingField
					forId="response-watermark"
					label={$i18n.t('settings.admin.general.responseWatermark.label')}
					description={$i18n.t('settings.admin.general.responseWatermark.description')}
				>
					<Textarea
						id="response-watermark"
						className={textareaClass}
						placeholder={$i18n.t('Enter a watermark for the response. Leave empty for none.')}
						bind:value={adminConfig.RESPONSE_WATERMARK}
						maxSize={200}
					/>
				</AdminSettingField>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.viewChatMaxChars.label')}
					description={$i18n.t('settings.admin.general.viewChatMaxChars.description')}
					let:labelId
				>
					<input
						id={`${labelId}-control`}
						class="{inputClass} w-28!"
						type="number"
						min="1"
						step="1"
						placeholder={$i18n.t('No limit')}
						bind:value={adminConfig.VIEW_CHAT_MAX_CHARS}
					/>
				</AdminSettingRow>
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

					<AdminSettingRow
						label={$i18n.t('settings.admin.interface.tokenThreshold.label')}
						description={$i18n.t('settings.admin.interface.tokenThreshold.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							type="number"
							min="1"
							step="1"
							class="{inputClass} w-28!"
							bind:value={chatConfig.CONTEXT_COMPACTION_TOKEN_THRESHOLD}
						/>
					</AdminSettingRow>

					<AdminSettingRow
						label={$i18n.t('settings.admin.interface.tokenCap.label')}
						description={$i18n.t('settings.admin.interface.tokenCap.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							type="number"
							min="1"
							step="1"
							class="{inputClass} w-28!"
							bind:value={chatConfig.CONTEXT_COMPACTION_TOKEN_CAP}
						/>
					</AdminSettingRow>

					<AdminSettingRow
						label={$i18n.t('settings.admin.interface.retainedMessages.label')}
						description={$i18n.t('settings.admin.interface.retainedMessages.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							type="number"
							min="10"
							max="50"
							step="1"
							class="{inputClass} w-28!"
							bind:value={chatConfig.CONTEXT_COMPACTION_RETENTION_PERCENTAGE}
						/>
					</AdminSettingRow>

					<AdminSettingField
						forId="context-compaction-prompt"
						label={$i18n.t('settings.admin.interface.contextCompactionPrompt.label')}
						description={$i18n.t('settings.admin.interface.contextCompactionPrompt.description')}
					>
						<Textarea
							id="context-compaction-prompt"
							className={textareaClass}
							bind:value={chatConfig.CONTEXT_COMPACTION_PROMPT_TEMPLATE}
							maxSize={300}
							placeholder={$i18n.t(
								'Leave empty to use the default prompt, or enter a custom prompt'
							)}
						/>
						<div class="mt-1 text-[0.6875rem] text-base-500 dark:text-base-400">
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

			<AdminSettingSection title={$i18n.t('Notifications')}>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.notifications.label')}
					description={$i18n.t('settings.admin.general.notifications.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_NOTIFICATIONS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.userWebhooks.label')}
					description={$i18n.t('settings.admin.general.userWebhooks.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_USER_WEBHOOKS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('settings.admin.interface.sections.tools.title')}>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.toolOutputMaxChars.label')}
					description={$i18n.t('settings.admin.general.toolOutputMaxChars.description')}
					let:labelId
				>
					<input
						id={`${labelId}-control`}
						class="{inputClass} w-28!"
						type="number"
						min="1"
						step="1"
						placeholder={$i18n.t('No limit')}
						bind:value={adminConfig.TOOL_OUTPUT_MAX_CHARS}
					/>
				</AdminSettingRow>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.toolSandbox.label')}
					description={$i18n.t('settings.admin.general.toolSandbox.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_TOOL_SANDBOX} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				{#if adminConfig.ENABLE_TOOL_SANDBOX}
					<AdminSettingRow
						label={$i18n.t('settings.admin.general.toolSandboxEngine.label')}
						description={$i18n.t('settings.admin.general.toolSandboxEngine.description')}
						labelClassName="text-base-500 dark:text-base-400"
						let:labelId
					>
						<SettingsSelect id={`${labelId}-control`} bind:value={adminConfig.TOOL_SANDBOX_ENGINE}>
							<option value="monty">Monty</option>
						</SettingsSelect>
					</AdminSettingRow>
				{/if}
				<AdminSettingRow
					label={$i18n.t('settings.admin.interface.toolCallLabels.label')}
					description={$i18n.t('settings.admin.interface.toolCallLabels.description')}
					let:labelId
				>
					<Switch bind:state={chatConfig.ENABLE_TOOL_CALL_LABELS} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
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
							<a class="underline" href="/settings/admin/documents">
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
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('Skills')}>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.skillLazyLoading.label')}
					description={$i18n.t('settings.admin.general.skillLazyLoading.description')}
					let:labelId
				>
					<Switch bind:state={adminConfig.ENABLE_SKILL_LAZY_LOADING} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.skillContentMaxChars.label')}
					description={$i18n.t('settings.admin.general.skillContentMaxChars.description')}
					let:labelId
				>
					<input
						id={`${labelId}-control`}
						class="{inputClass} w-28!"
						type="number"
						min="1"
						step="1"
						placeholder={$i18n.t('Default')}
						bind:value={adminConfig.SKILL_CONTENT_MAX_CHARS}
					/>
				</AdminSettingRow>
				<AdminSettingRow
					label={$i18n.t('settings.admin.general.skillPreviewMaxChars.label')}
					description={$i18n.t('settings.admin.general.skillPreviewMaxChars.description')}
					let:labelId
				>
					<input
						id={`${labelId}-control`}
						class="{inputClass} w-28!"
						type="number"
						min="1"
						step="1"
						placeholder={$i18n.t('Default')}
						bind:value={adminConfig.SKILL_PREVIEW_MAX_CHARS}
					/>
				</AdminSettingRow>
			</AdminSettingSection>
		</div>

		<div class="flex justify-end pt-3 text-sm font-normal">
			<AdminSettingSaveButton
				{settings}
				{savedConfig}
				labels={settingLabels}
				{sensitiveKeys}
				disabled={saving}
			/>
		</div>
	</form>
{:else}
	<div class="flex h-full w-full items-center justify-center">
		<Spinner className="size-5" />
	</div>
{/if}
