<script lang="ts">
	import type { MachineContext } from '$lib/types';
	import type { FolderSection } from '$lib/utils/folders';
	import type { Writable } from 'svelte/store';
	import { toast } from 'svelte-sonner';
	import { marked } from 'marked';
	import DOMPurify from 'dompurify';

	import { onMount, getContext, tick, createEventDispatcher } from 'svelte';
	import { blur, fade } from 'svelte/transition';

	const dispatch = createEventDispatcher();

	import { updateFolderById } from '$lib/apis/folders';

	import {
		canUseArtifacts,
		config,
		user,
		selectedFolder,
		activity,
		activityView,
		homeSections,
		refreshActivity,
		type HomeSection
	} from '$lib/stores';
	import { sanitizeResponseContent, extractCurlyBraceWords } from '$lib/utils';
	import {
		resolveLocalizedModelDescription,
		resolveLocalizedModelName,
		resolveLocalizedModelPromptSuggestions,
		resolveLocalizedPromptSuggestions
	} from '$lib/utils/localizedContent';
	import { WEBUI_API_BASE_URL, WEBUI_BASE_URL } from '$lib/constants';
	import { firstNameOf, getGreeting } from '$lib/utils/greeting';

	import Suggestions from './Suggestions.svelte';
	import ContinueFolders from './ContinueFolders.svelte';
	import Activity from './Activity.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import EyeSlash from '$lib/components/icons/EyeSlash.svelte';
	import MessageInput from './MessageInput.svelte';
	import FolderPlaceholder from './Placeholder/FolderPlaceholder.svelte';
	import HomeMenu from './Placeholder/HomeMenu.svelte';
	import HomeWidgets from './Placeholder/HomeWidgets.svelte';
	import { getChatContext } from '$lib/components/chat/context';

	const { models: _models, temporary } = getChatContext();

	const i18n: any = getContext('i18n');

	export let createMessagePair: Function;
	export let stopResponse: Function;

	export let autoScroll = false;
	export let callActive = false;
	export let callEnabled = true;

	export let atSelectedModel: Model | undefined;
	export let selectedModels: [''];
	export let onModelSelect: (models: string[]) => void = () => {};
	export let chatFiles: any[] = [];
	export let params: Record<string, any> = {};
	export let onParamChange: (key: string, value: unknown) => void = () => {};

	export let history;
	export let chatId = '';
	export let onNewFolderChat: () => void = () => {};
	export let folderTabActions: import('svelte').Snippet | undefined = undefined;

	export let prompt = '';
	export let files = [];
	export let machineContext: MachineContext | null = null;
	export let machineSelectionEnabled = true;
	export let disabled = false;
	export let placeholder = '';
	export let selectedMachineId: Pick<Writable<string | null>, 'subscribe' | 'set'>;
	export let machineSkills: Writable<any[]>;
	export let messageInput = null;
	export let autofocus = true;

	export let selectedToolIds = [];
	export let selectedSkillIds = [];
	export let selectedFilterIds = [];
	export let pendingOAuthTools = [];

	export let showCommands = false;

	export let imageGenerationEnabled = false;
	export let selectedImageModelId = '';
	export let videoGenerationEnabled = false;
	export let selectedVideoModelId = '';
	export let codeInterpreterEnabled = false;
	export let webSearchEnabled = false;
	export let toolApprovalMode = 'full';
	export let onToolApprovalModeChange: Function = () => {};
	export let oauthRedirectHandler: Function = () => {};

	export let onUpload: Function = (e) => {};
	export let onUpdate: (data?: { file?: any }) => void = () => {};
	export let onSelect = (e) => {};
	export let onTemporaryChange: ((value: boolean) => void) | null = null;
	export let onChange = (e) => {};
	export let onWebSearchToggle: Function = () => {};
	export let messageQueue: { id: string; prompt: string; files: any[] }[] = [];
	export let onQueueSendNow: (id: string) => void = () => {};
	export let onQueueEdit: (id: string) => void = () => {};
	export let onQueueDelete: (id: string) => void = () => {};
	export let askUser = {
		show: false,
		questions: [],
		allowOther: true,
		timeoutMs: null,
		onConfirm: (_value: any) => {},
		onCancel: () => {}
	};

	export let dragged = false;

	// Height of the floating folder composer, so lists can scroll clear of it.
	let composerHeight = 0;
	// The composer belongs with the folder's overview, chats and files, not its notes or automations.
	export let folderSection: FolderSection = 'overview';
	$: folderComposer = ['overview', 'chats', 'files'].includes(folderSection);

	let models = [];
	export let selectedModelIdx = 0;
	let selectedModel;
	let selectedModelName = '';
	let selectedModelDescription = '';
	let selectedSuggestionPrompts = [];

	$: models = selectedModels.map((id) => ($_models ?? []).find((m) => m.id === id));
	$: selectedModel = atSelectedModel ?? models[selectedModelIdx];
	$: selectedModelName = resolveLocalizedModelName(selectedModel, $i18n.language);
	$: selectedModelDescription =
		$config?.license_metadata?.chat_placeholder_description ||
		resolveLocalizedModelDescription(selectedModel, $i18n.language);

	// Time-of-day greeting, unless the model (or license) gives the placeholder a description.
	$: firstName = firstNameOf($user?.name);
	$: showGreeting = !!firstName && !selectedModelDescription;
	$: greeting = getGreeting((key, options) => $i18n.t(key, options), firstName);
	// The model's own suggestions come first, then activity, then the default suggestions.
	$: modelSuggestionPrompts =
		resolveLocalizedModelPromptSuggestions(atSelectedModel, $i18n.language) ??
		resolveLocalizedModelPromptSuggestions(models[selectedModelIdx], $i18n.language);
	// A filtered list stays even when empty, so its menu can clear the filter.
	$: showActivity =
		!modelSuggestionPrompts?.length &&
		(($activity?.length ?? 0) > 0 || !!($activityView.show || $activityView.actor));
	// Until activity first loads, show neither rather than flash the defaults.
	$: waitingForActivity = !modelSuggestionPrompts?.length && $activity === null;
	$: selectedSuggestionPrompts =
		modelSuggestionPrompts ??
		resolveLocalizedPromptSuggestions(
			$config?.default_prompt_suggestions,
			$config?.default_prompt_suggestions_i18n ?? {},
			$i18n.language,
			(key) => $i18n.t(key)
		);

	onMount(() => {
		refreshActivity(localStorage.token);
	});

	// Sections keep their place in the document and only their order changes, so nothing being typed or shown in
	// them starts over.
	$: homeOrder = Object.fromEntries(
		$homeSections.map((section, index) => [section.id, index])
	) as Record<HomeSection['id'], number>;
	$: hiddenSections = new Set($homeSections.filter(({ hidden }) => hidden).map(({ id }) => id));

	// True when viewing a shared folder the current user doesn't own AND lacks write access
	$: folderReadOnly =
		$selectedFolder != null &&
		$user?.role !== 'admin' &&
		$selectedFolder.user_id !== $user?.id &&
		!$selectedFolder.write_access;
</script>

{#snippet composer(defaultPlaceholder = '')}
	<MessageInput
		{selectedMachineId}
		{autofocus}
		{machineSelectionEnabled}
		{disabled}
		{machineSkills}
		{chatId}
		{onTemporaryChange}
		bind:machineContext
		{callActive}
		{callEnabled}
		bind:this={messageInput}
		{history}
		bind:selectedModels
		{onModelSelect}
		bind:chatFiles
		bind:params
		{onParamChange}
		bind:files
		bind:prompt
		bind:autoScroll
		bind:selectedToolIds
		bind:selectedSkillIds
		bind:selectedFilterIds
		bind:imageGenerationEnabled
		bind:selectedImageModelId
		bind:videoGenerationEnabled
		bind:selectedVideoModelId
		bind:codeInterpreterEnabled
		bind:webSearchEnabled
		bind:atSelectedModel
		bind:showCommands
		bind:dragged
		{pendingOAuthTools}
		{oauthRedirectHandler}
		{toolApprovalMode}
		{onToolApprovalModeChange}
		{stopResponse}
		{createMessagePair}
		placeholder={placeholder || defaultPlaceholder}
		{onChange}
		{onUpload}
		{onUpdate}
		{messageQueue}
		{onQueueSendNow}
		{onQueueEdit}
		{onQueueDelete}
		{askUser}
		{onWebSearchToggle}
		on:chatVariables
		on:submit={(e) => {
			dispatch('submit', e.detail);
		}}
	/>
{/snippet}

<div
	class="w-full {$selectedFolder
		? 'flex h-full min-h-0 flex-col overflow-hidden'
		: 'm-auto max-w-[58rem] overflow-x-clip px-1 md:@3xl:px-20 py-24'} text-center"
>
	<!-- In a folder, temporary mode shows on the composer alone. -->
	{#if $temporary && !$selectedFolder}
		<Tooltip
			content={$i18n.t("This chat won't appear in history and your messages will not be saved.")}
			className="w-full flex justify-center mb-0.5"
			placement="top"
		>
			<div class="flex items-center gap-1.5 text-base-500 text-xs my-1 w-fit">
				<EyeSlash strokeWidth="2" className="size-3.5" />{$i18n.t('Temporary Chat')}
			</div>
		</Tooltip>
	{/if}

	{#if $selectedFolder}
		<div
			class="relative min-h-0 w-full flex-1"
			style="--folder-composer-space: {folderReadOnly || !folderComposer ? 0 : composerHeight}px"
		>
			<FolderPlaceholder
				folder={$selectedFolder}
				readOnly={folderReadOnly}
				bind:folderTabActions
				bind:folderSection
				onNewChat={onNewFolderChat}
			/>

			{#if !folderReadOnly}
				<!-- Same mount as the in-chat composer, floating over the list and board. -->
				<div
					class="pointer-events-none absolute inset-x-0 bottom-0 bg-linear-to-t from-base-0 from-40% to-transparent pt-8 pb-[max(0.5rem,calc(env(safe-area-inset-bottom)/2))] text-start dark:from-base-900 {dragged
						? 'z-0'
						: 'z-10'}"
					class:hidden={!folderComposer}
					bind:clientHeight={composerHeight}
				>
					<div class="pointer-events-auto">
						{@render composer()}
					</div>
				</div>
			{/if}
		</div>
	{:else}
		<div class="flex flex-col">
			<div
				class="w-full shrink-0 text-3xl text-base-800 dark:text-base-100 text-center flex items-center gap-4"
				class:hidden={hiddenSections.has('greeting')}
				style="order: {homeOrder.greeting}"
			>
				<div class="w-full flex flex-col justify-center items-center">
					{#if showGreeting}
						<h2 class="px-5 max-w-xl mb-1 text-2xl line-clamp-1" in:fade={{ duration: 100 }}>
							{greeting}
						</h2>
					{:else}
						<div class="flex flex-row justify-center gap-2.5 @sm:gap-3 w-fit px-5 max-w-xl">
							<div class="flex shrink-0 justify-center">
								<div class="flex -space-x-4 mb-0.5" in:fade={{ duration: 100 }}>
									{#each models as model, modelIdx}
										<Tooltip
											content={(models[modelIdx]?.info?.meta?.tags ?? [])
												.map((tag) => tag.name.toUpperCase())
												.join(', ')}
											placement="top"
										>
											<button
												aria-hidden={models.length <= 1}
												tabindex={models.length > 1 ? 0 : -1}
												aria-label={$i18n.t('Get information on {{name}} in the UI', {
													name: models[modelIdx]?.name
												})}
												on:click={() => {
													selectedModelIdx = modelIdx;
												}}
											>
												<img
													src={`${WEBUI_API_BASE_URL}/models/model/profile/image?id=${model?.id}&lang=${$i18n.language}&v=${model?.info?.updated_at}`}
													class=" size-9 @sm:size-10 rounded-[25%]"
													aria-hidden="true"
													draggable="false"
													on:error={(e) => {
														// LICENSE covers this Open WebUI fallback logo.
														// Do not alter, remove, obscure, or replace it except as LICENSE permits:
														// https://docs.openwebui.com/license.
														if (!e.currentTarget.src.endsWith('/favicon.png'))
															e.currentTarget.src = '/favicon.png';
													}}
												/>
											</button>
										</Tooltip>
									{/each}
								</div>
							</div>

							<h2
								class=" text-2xl @sm:text-2xl line-clamp-1 flex items-center"
								in:fade={{ duration: 100 }}
							>
								{#if selectedModelName}
									<Tooltip
										as="span"
										content={selectedModelName}
										placement="top"
										className=" flex items-center "
									>
										<span class="line-clamp-1">
											{selectedModelName}
										</span>
									</Tooltip>
								{:else}
									{$i18n.t('Hello, {{name}}', { name: $user?.name })}
								{/if}
							</h2>
						</div>
					{/if}

					<div class="flex mt-1 mb-2">
						<div in:fade={{ duration: 100, delay: 50 }}>
							{#if selectedModelDescription}
								<Tooltip
									className=" w-fit"
									content={DOMPurify.sanitize(
										marked.parse(
											sanitizeResponseContent(selectedModelDescription).replaceAll('\n', '<br>'),
											{ async: false }
										)
									)}
									allowHTML={true}
									placement="top"
								>
									<div
										class="mt-0.5 px-2 text-sm font-normal text-base-500 dark:text-base-400 line-clamp-2 max-w-xl markdown"
									>
										{@html DOMPurify.sanitize(
											marked.parse(
												sanitizeResponseContent(selectedModelDescription).replaceAll('\n', '<br>'),
												{ async: false }
											)
										)}
									</div>
								</Tooltip>

								{#if models[selectedModelIdx]?.info?.meta?.user && (!models[selectedModelIdx]?.info?.meta?.user.community || $config?.features.enable_community_sharing)}
									<div class="mt-0.5 text-sm font-normal text-base-400 dark:text-base-500">
										{$i18n.t('By')}
										{#if models[selectedModelIdx]?.info?.meta?.user.community}
											<a
												href="https://openwebui.com/m/{models[selectedModelIdx]?.info?.meta?.user
													.username}"
												>{models[selectedModelIdx]?.info?.meta?.user.name
													? models[selectedModelIdx]?.info?.meta?.user.name
													: `@${models[selectedModelIdx]?.info?.meta?.user.username}`}</a
											>
										{:else}
											{models[selectedModelIdx]?.info?.meta?.user.name}
										{/if}
									</div>
								{/if}
							{/if}
						</div>
					</div>
				</div>
			</div>

			<div
				class="relative text-base font-normal mx-auto @md:max-w-3xl py-3 w-full {atSelectedModel
					? 'mt-2'
					: ''} mb-3"
				style="order: {homeOrder.composer}"
			>
				<!-- Soft halo, like the denser fade around the in-chat composer, so it doesn't float on a vivid background. -->
				<div
					aria-hidden="true"
					class="pointer-events-none absolute -inset-x-8 -inset-y-3 rounded-[3rem] bg-base-0/40 blur-2xl dark:hidden"
				></div>
				<div class="relative">
					{@render composer($i18n.t('How can I help you today?'))}
				</div>
			</div>

			{#if !$temporary && $canUseArtifacts && !hiddenSections.has('widgets')}
				<div
					class="mx-auto w-full max-w-3xl px-2"
					style="order: {homeOrder.widgets}"
					in:fade={{ duration: 200, delay: 200 }}
				>
					<HomeWidgets />
				</div>
			{/if}

			{#if !$temporary && !hiddenSections.has('continue')}
				<div
					class="mx-auto w-full max-w-2xl px-5"
					style="order: {homeOrder.continue}"
					in:fade={{ duration: 200, delay: 200 }}
				>
					<ContinueFolders />
				</div>
			{/if}

			{#if !hiddenSections.has('activity')}
				<!-- Held at the height of either list, so the centred composer doesn't jump when it arrives. -->
				<div
					class="mx-auto min-h-[10.5rem] w-full max-w-2xl px-5"
					style="order: {homeOrder.activity}"
					in:fade={{ duration: 200, delay: 200 }}
				>
					{#if showActivity}
						<div in:fade={{ duration: 150 }}>
							<Activity
								items={$activity ?? []}
								showIdentifier={!selectedSuggestionPrompts?.length}
							/>
						</div>
					{:else if !waitingForActivity}
						<div in:fade={{ duration: 150 }}>
							<Suggestions
								suggestionPrompts={selectedSuggestionPrompts}
								inputValue={prompt}
								{onSelect}
							/>
						</div>
					{/if}
				</div>
			{/if}
		</div>

		{#if !$temporary}
			<!-- In the corner of a wide pane, away from everything; below the content of a narrow one. -->
			<div class="mt-4 flex justify-center @3xl:absolute @3xl:end-3 @3xl:bottom-3 @3xl:mt-0">
				<HomeMenu onAsk={(text) => messageInput?.setText(text)} />
			</div>
		{/if}
	{/if}
</div>
