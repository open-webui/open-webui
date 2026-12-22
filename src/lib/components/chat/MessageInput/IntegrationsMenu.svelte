<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { resolveLocalizedResource, resolveLocalizedFunction } from '$lib/utils/localizedContent';
	import { functions as localizedFunctions } from '$lib/stores';
	import { getContext, onDestroy, onMount, tick } from 'svelte';
	import type { Readable, Writable } from 'svelte/store';
	import { fly } from 'svelte/transition';

	import {
		config,
		settings,
		machines,
		user,
		showSettings,
		tools as _tools,
		skills as _skills,
		imageModels as _imageModels,
		videoModels as _videoModels
	} from '$lib/stores';

	import { deleteOAuthSession } from '$lib/apis/auths';
	import { getTools } from '$lib/apis/tools';
	import { getSkills } from '$lib/apis/skills';
	import { getImageModels } from '$lib/apis/images';
	import { getVideoModels } from '$lib/apis/videos';
	import { listMachineSkills, resolveMachineTarget, type MachineSkill } from '$lib/apis/machines';

	import { toast } from 'svelte-sonner';

	import Knobs from '$lib/components/icons/Knobs.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import SearchInput from './InputMenu/SearchInput.svelte';
	import Wrench from '$lib/components/icons/Wrench.svelte';
	import { WEBUI_BASE_URL } from '$lib/constants';
	import Cube from '$lib/components/icons/Cube.svelte';
	import Sparkles from '$lib/components/icons/Sparkles.svelte';
	import GlobeAlt from '$lib/components/icons/GlobeAlt.svelte';
	import Photo from '$lib/components/icons/Photo.svelte';
	import VideoCamera from '$lib/components/icons/VideoCamera.svelte';
	import Terminal from '$lib/components/icons/Terminal.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import ChevronLeft from '$lib/components/icons/ChevronLeft.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import LinkSlash from '$lib/components/icons/LinkSlash.svelte';
	import Cog6 from '$lib/components/icons/Cog6.svelte';
	import { getChatContext } from '$lib/components/chat/context';
	import { isMachine } from '$lib/utils/machines';

	const { chatId } = getChatContext();

	const i18n = getContext('i18n') as any;
	export let selectedMachineId: Readable<string | null>;
	/** Off when Machine sits directly above, in the same group. */
	export let divider = true;
	export let machineSkills: Writable<any[]>;

	type IntegrationItem = {
		id: string;
		name: string;
		description?: string;
		meta?: { description?: string; profile_image_url?: string };
		is_active?: boolean;
		authenticated?: boolean;
		has_user_valves?: boolean;
		[key: string]: any;
	};

	export let selectedToolIds: string[] = [];
	export let selectedSkillIds: string[] = [];

	export let selectedModels: string[] = [];
	export let fileUploadCapableModels: string[] = [];
	export let oauthRedirectHandler: Function = () => {};

	export let toggleFilters: {
		id: string;
		name: string;
		description?: string;
		icon?: string;
		has_user_valves?: boolean;
	}[] = [];
	export let selectedFilterIds: string[] = [];

	export let showWebSearchButton = false;
	export let webSearchEnabled = false;
	export let showImageGenerationButton = false;
	export let imageGenerationEnabled = false;
	export let selectedImageModelId = '';
	export let showVideoGenerationButton = false;
	export let videoGenerationEnabled = false;
	export let selectedVideoModelId = '';
	export let showCodeInterpreterButton = false;
	export let codeInterpreterEnabled = false;
	export let showSkillsButton = true;

	export let onShowValves: Function;
	export let onWebSearchToggle: Function = () => {};

	export let show = false;
	export let tab = '';

	let tools: Record<string, IntegrationItem> | null = null;
	let skills: Record<string, IntegrationItem> | null = null;
	let toolQuery = '';
	let skillQuery = '';
	let searchedToolQuery = '';
	let searchedSkillQuery = '';
	let toolSearchDebounceTimer: ReturnType<typeof setTimeout>;
	let skillSearchDebounceTimer: ReturnType<typeof setTimeout>;
	let toolRequestId = 0;
	let skillRequestId = 0;
	let imageModelQuery = '';
	let videoModelQuery = '';

	const isDeviceTool = (id: string) =>
		id.startsWith('server:tether:') || id.startsWith('server:mcp:tether:');

	$: toolIds = Object.keys(tools ?? {});
	$: toolGroups = [
		[$i18n.t('Workspace'), toolIds.filter((id) => !id.startsWith('server:'))],
		[$i18n.t('Connectors'), toolIds.filter((id) => id.startsWith('server:') && !isDeviceTool(id))],
		[$i18n.t('Your devices'), toolIds.filter(isDeviceTool)]
	].filter(([, ids]) => ids.length > 0);
	$: skillIds = Object.keys(skills ?? {});
	$: skillGroups = [
		[$i18n.t('Workspace'), skillIds.filter((id) => !isMachine(skills?.[id]?.source))],
		[
			($machines ?? []).find((server) => server.id === $selectedMachineId)?.name ||
				$i18n.t('Machine'),
			skillIds.filter((id) => isMachine(skills?.[id]?.source))
		]
	].filter(([, ids]) => ids.length > 0);

	$: if (show && toolQuery !== searchedToolQuery) {
		scheduleToolSearch();
	}

	$: if (show && skillQuery !== searchedSkillQuery) {
		scheduleSkillSearch();
	}

	$: imageModelOptions = $_imageModels ?? [];
	$: videoModelOptions = $_videoModels ?? [];
	$: selectedVideoModel = videoModelOptions.find((model) => model.id === selectedVideoModelId);
	$: videoModelGroups = Object.entries(
		videoModelOptions
			.filter((model) =>
				`${model.name} ${model.model} ${model.connection_name}`
					.toLowerCase()
					.includes(videoModelQuery.trim().toLowerCase())
			)
			.reduce<Record<string, typeof videoModelOptions>>((groups, model) => {
				(groups[model.connection_name] ??= []).push(model);
				return groups;
			}, {})
	);
	$: selectedImageModel = imageModelOptions.find((model) => model.id === selectedImageModelId);
	$: imageModelGroups = Object.entries(
		imageModelOptions
			.filter((model) =>
				`${model.name} ${model.model} ${model.connection_name}`
					.toLowerCase()
					.includes(imageModelQuery.trim().toLowerCase())
			)
			.reduce<Record<string, typeof imageModelOptions>>((groups, model) => {
				(groups[model.connection_name] ??= []).push(model);
				return groups;
			}, {})
	);

	// This content mounts already open; initialize after the derived lists have been set up.
	onMount(() => {
		void init();
	});

	let fileUploadEnabled = true;
	$: fileUploadEnabled =
		fileUploadCapableModels.length === selectedModels.length &&
		($user?.role === 'admin' || $user?.permissions?.chat?.file_upload);

	const init = async () => {
		await Promise.all([loadTools(), loadSkills(), loadImageModels(), loadVideoModels()]);
	};

	const loadImageModels = async () => {
		if (!showImageGenerationButton) return;
		if ($_imageModels === null) {
			_imageModels.set(await getImageModels(getAccessToken()).catch(() => []));
		}
		// A pick the user can no longer use (removed or restricted by an admin) falls back to the default.
		if (selectedImageModelId && !($_imageModels ?? []).some((m) => m.id === selectedImageModelId)) {
			selectedImageModelId = '';
		}
	};

	const loadVideoModels = async () => {
		if (!showVideoGenerationButton) return;
		if ($_videoModels === null) {
			_videoModels.set(await getVideoModels(getAccessToken()).catch(() => []));
		}
		// A pick the user can no longer use (removed or restricted by an admin) falls back to the default.
		if (selectedVideoModelId && !($_videoModels ?? []).some((m) => m.id === selectedVideoModelId)) {
			selectedVideoModelId = '';
		}
	};

	const setTools = (toolItems: IntegrationItem[] | null, query = '') => {
		const q = query.trim().toLowerCase();
		const items = (toolItems ?? [])
			.filter(
				(tool) =>
					!q ||
					`${tool.name} ${resolveLocalizedResource(tool, $i18n.language)} ${resolveLocalizedResource(tool, $i18n.language, 'description')}`
						.toLowerCase()
						.includes(q)
			)
			.reduce<Record<string, IntegrationItem>>((a, tool) => {
				a[tool.id] = {
					...tool,
					name: tool.name,
					description: tool.meta?.description
				};
				return a;
			}, {});

		tools = items;

		if (!q) {
			selectedToolIds = selectedToolIds.filter((id) => Object.keys(tools ?? {}).includes(id));
		}
	};

	const setSkills = (skillItems: IntegrationItem[] | null, query = '') => {
		skills = (skillItems ?? [])
			.filter(
				(skill) =>
					skill.is_active &&
					(!query.trim() ||
						`${skill.name} ${resolveLocalizedResource(skill, $i18n.language)} ${resolveLocalizedResource(skill, $i18n.language, 'description')}`
							.toLowerCase()
							.includes(query.trim().toLowerCase()))
			)
			.reduce<Record<string, IntegrationItem>>((a, skill) => {
				a[skill.id] = {
					...skill,
					name: skill.name,
					description: skill.description
				};
				return a;
			}, {});

		if (!query.trim()) {
			selectedSkillIds = selectedSkillIds.filter((id) => Object.keys(skills ?? {}).includes(id));
		}
	};

	const getMachineSkillItems = async (): Promise<MachineSkill[]> => {
		const target = resolveMachineTarget($selectedMachineId, $machines ?? [], getAccessToken(), {
			chatId: $chatId || null,
			modelId: selectedModels[0] ?? null
		});
		const items = await listMachineSkills(target).catch(() => []);
		machineSkills.set(items);
		return items;
	};

	const loadTools = async (query = toolQuery) => {
		const requestId = ++toolRequestId;
		const q = query.trim();
		searchedToolQuery = query;

		if ($_tools === null) {
			await _tools.set(await getTools(getAccessToken()));
		}
		if (requestId !== toolRequestId) return;
		setTools($_tools, q);
	};

	const loadSkills = async (query = skillQuery) => {
		const requestId = ++skillRequestId;
		const q = query.trim();
		searchedSkillQuery = query;

		if ($_skills === null) {
			await _skills.set(await getSkills(getAccessToken()));
		}
		if (requestId !== skillRequestId) return;
		const machineItems = await getMachineSkillItems();
		if (requestId !== skillRequestId) return;
		setSkills([...($_skills ?? []), ...machineItems], q);
	};

	const scheduleToolSearch = () => {
		clearTimeout(toolSearchDebounceTimer);
		toolSearchDebounceTimer = setTimeout(() => {
			loadTools();
		}, 200);
	};

	const scheduleSkillSearch = () => {
		clearTimeout(skillSearchDebounceTimer);
		skillSearchDebounceTimer = setTimeout(() => {
			loadSkills();
		}, 200);
	};

	const toggleTool = async (toolId: string, e: MouseEvent) => {
		const tool = tools?.[toolId];
		if (!tool) return;

		if (!(tool.authenticated ?? true)) {
			e.preventDefault();

			const parts = toolId.split(':');
			oauthRedirectHandler({
				id: toolId,
				serverId: parts.at(-1) ?? toolId,
				authType: parts.length > 1 ? (parts[0] === 'server' ? parts[1] : parts[0]) : null
			});
			return;
		}

		const state = !selectedToolIds.includes(toolId);
		await tick();

		if (state) {
			selectedToolIds = [...selectedToolIds, toolId];
		} else {
			selectedToolIds = selectedToolIds.filter((id) => id !== toolId);
		}
	};

	const toggleSkill = async (skillId: string) => {
		const skill = skills?.[skillId];
		if (!skill) return;

		const state = !selectedSkillIds.includes(skillId);
		await tick();

		if (state) {
			selectedSkillIds = [...selectedSkillIds, skillId];
		} else {
			selectedSkillIds = selectedSkillIds.filter((id) => id !== skillId);
		}
	};

	onDestroy(() => {
		clearTimeout(toolSearchDebounceTimer);
		clearTimeout(skillSearchDebounceTimer);
	});
</script>

{#if tab === ''}
	{#if divider}
		<div class="h-px mx-1 my-1 bg-base-100 dark:bg-base-800"></div>
	{/if}
	<div in:fly={{ x: -20, duration: 150 }}>
		{#if tools}
			{#if Object.keys(tools).length > 0}
				<button
					role="menuitem"
					class="flex w-full justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
					on:click={() => {
						tab = 'tools';
					}}
				>
					<Wrench />

					<div class="flex items-center w-full justify-between">
						<div class=" line-clamp-1">
							{$i18n.t('Tools')}
							<span class="ms-0.5 text-base-500">{Object.keys(tools).length}</span>
						</div>

						<div class="flex shrink-0 items-center gap-2 text-base-500">
							{#if selectedToolIds.length > 0}
								<span class="text-xs">
									{$i18n.t('{{COUNT}} selected', { COUNT: selectedToolIds.length })}
								</span>
							{/if}
							<ChevronRight />
						</div>
					</div>
				</button>
			{/if}

			{#if showSkillsButton && skills && Object.keys(skills).length > 0}
				<button
					role="menuitem"
					class="flex w-full justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
					on:click={() => {
						tab = 'skills';
					}}
				>
					<Cube className="size-3.5" strokeWidth="1.75" />

					<div class="flex items-center w-full justify-between">
						<div class=" line-clamp-1">
							{$i18n.t('Skills')}
							<span class="ms-0.5 text-base-500">{Object.keys(skills).length}</span>
						</div>

						<div class="flex shrink-0 items-center gap-2 text-base-500">
							{#if selectedSkillIds.length > 0}
								<span class="text-xs">
									{$i18n.t('{{COUNT}} selected', { COUNT: selectedSkillIds.length })}
								</span>
							{/if}
							<ChevronRight />
						</div>
					</div>
				</button>
			{/if}
		{:else}
			<div class="py-4">
				<Spinner />
			</div>
		{/if}

		{#if toggleFilters && toggleFilters.length > 0}
			{#each toggleFilters.sort( (a, b) => a.name.localeCompare( b.name, undefined, { sensitivity: 'base' } ) ) as filter, filterIdx (filter.id)}
				<Tooltip
					content={resolveLocalizedFunction(
						filter,
						$localizedFunctions,
						$i18n.language,
						'description'
					)}
					placement="top-start"
				>
					<div
						class="flex w-full justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40 has-[[role^=menuitem]:focus-visible]:outline-2 has-[[role^=menuitem]:focus-visible]:-outline-offset-2 has-[[role^=menuitem]:focus-visible]:outline-blue-500"
						role="presentation"
						on:click={() => {
							if (selectedFilterIds.includes(filter.id)) {
								selectedFilterIds = selectedFilterIds.filter((id) => id !== filter.id);
							} else {
								selectedFilterIds = [...selectedFilterIds, filter.id];
							}
						}}
					>
						<button
							type="button"
							class="flex-1 truncate text-start cursor-pointer focus-visible:outline-none!"
							role="menuitemcheckbox"
							aria-checked={selectedFilterIds.includes(filter.id)}
						>
							<div class="flex flex-1 gap-2 items-center">
								<div class="shrink-0">
									{#if filter?.icon}
										<div class="size-3.5 items-center flex justify-center">
											<img
												src={filter.icon}
												class="size-3.5 {filter.icon.includes('data:image/svg')
													? 'dark:invert-[80%]'
													: ''}"
												style="fill: currentColor;"
												alt={resolveLocalizedFunction(filter, $localizedFunctions, $i18n.language)}
											/>
										</div>
									{:else}
										<Sparkles className="size-3.5" strokeWidth="1.75" />
									{/if}
								</div>

								<div class=" truncate">
									{resolveLocalizedFunction(filter, $localizedFunctions, $i18n.language)}
								</div>
							</div>
						</button>

						{#if filter?.has_user_valves && ($user?.role === 'admin' || ($user?.permissions?.chat?.valves ?? true))}
							<div class=" shrink-0">
								<Tooltip content={$i18n.t('Valves')}>
									<button
										aria-label={$i18n.t('Valves')}
										class="self-center w-fit text-sm text-base-600 dark:text-base-400 hover:text-base-700 dark:hover:text-base-300 transition rounded-full"
										type="button"
										on:click={(e) => {
											e.stopPropagation();
											e.preventDefault();
											onShowValves({
												type: 'function',
												id: filter.id
											});
										}}
									>
										<Knobs />
									</button>
								</Tooltip>
							</div>
						{/if}

						<div class=" shrink-0" inert>
							<Switch state={selectedFilterIds.includes(filter.id)} />
						</div>
					</div>
				</Tooltip>
			{/each}
		{/if}

		{#if showImageGenerationButton}
			<Tooltip content={$i18n.t('Generate an image')} placement="top-start">
				<div
					class="flex w-full justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40 has-[[role^=menuitem]:focus-visible]:outline-2 has-[[role^=menuitem]:focus-visible]:-outline-offset-2 has-[[role^=menuitem]:focus-visible]:outline-blue-500"
					role="presentation"
					on:click={() => {
						imageGenerationEnabled = !imageGenerationEnabled;
					}}
				>
					<button
						type="button"
						class="flex-1 truncate text-start cursor-pointer focus-visible:outline-none!"
						role="menuitemcheckbox"
						aria-checked={imageGenerationEnabled}
					>
						<div class="flex flex-1 gap-2 items-center">
							<div class="shrink-0">
								<Photo className="size-3.5" strokeWidth="1.5" />
							</div>

							<div class=" truncate">
								{$i18n.t('Image')}
								{#if imageModelOptions.length > 1}
									<span class="ms-0.5 text-xs text-base-500">
										{selectedImageModel?.name ?? $i18n.t('Default')}
									</span>
								{/if}
							</div>
						</div>
					</button>

					<div class="flex shrink-0 items-center gap-1.5">
						{#if imageModelOptions.length > 1}
							<button
								type="button"
								role="menuitem"
								class="flex items-center text-base-500 hover:text-base-700 dark:hover:text-base-300 transition"
								aria-label={$i18n.t('Choose image model')}
								on:click={(e) => {
									e.stopPropagation();
									tab = 'image';
								}}
							>
								<ChevronRight />
							</button>
						{/if}

						<div inert>
							<Switch state={imageGenerationEnabled} />
						</div>
					</div>
				</div>
			</Tooltip>
		{/if}

		{#if showVideoGenerationButton}
			<Tooltip content={$i18n.t('Generate a video')} placement="top-start">
				<div
					class="flex w-full justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40 has-[[role^=menuitem]:focus-visible]:outline-2 has-[[role^=menuitem]:focus-visible]:-outline-offset-2 has-[[role^=menuitem]:focus-visible]:outline-blue-500"
					role="presentation"
					on:click={() => {
						videoGenerationEnabled = !videoGenerationEnabled;
					}}
				>
					<button
						type="button"
						class="flex-1 truncate text-start cursor-pointer focus-visible:outline-none!"
						role="menuitemcheckbox"
						aria-checked={videoGenerationEnabled}
					>
						<div class="flex flex-1 gap-2 items-center">
							<div class="shrink-0">
								<VideoCamera className="size-3.5" strokeWidth="1.5" />
							</div>

							<div class=" truncate">
								{$i18n.t('Video')}
								{#if videoModelOptions.length > 1}
									<span class="ms-0.5 text-xs text-base-500">
										{selectedVideoModel?.name ?? $i18n.t('Default')}
									</span>
								{/if}
							</div>
						</div>
					</button>

					<div class="flex shrink-0 items-center gap-1.5">
						{#if videoModelOptions.length > 1}
							<button
								type="button"
								role="menuitem"
								class="flex items-center text-base-500 hover:text-base-700 dark:hover:text-base-300 transition"
								aria-label={$i18n.t('Choose video model')}
								on:click={(e) => {
									e.stopPropagation();
									tab = 'video';
								}}
							>
								<ChevronRight />
							</button>
						{/if}

						<div inert>
							<Switch state={videoGenerationEnabled} />
						</div>
					</div>
				</div>
			</Tooltip>
		{/if}

		{#if showWebSearchButton}
			<Tooltip content={$i18n.t('Search the internet')} placement="top-start">
				<button
					class="flex w-full justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
					role="menuitemcheckbox"
					aria-checked={webSearchEnabled}
					on:click={() => {
						webSearchEnabled = !webSearchEnabled;
						// Left open, this menu would swallow the first click on the confirmation dialog
						if (webSearchEnabled && $config?.features?.enable_web_search_confirmation) {
							show = false;
						}
						onWebSearchToggle(webSearchEnabled);
					}}
				>
					<div class="flex-1 truncate">
						<div class="flex flex-1 gap-2 items-center">
							<div class="shrink-0">
								<GlobeAlt className="size-3.5" strokeWidth="1.5" />
							</div>

							<div class=" truncate">{$i18n.t('Web Search')}</div>
						</div>
					</div>

					<div class=" shrink-0" inert>
						<Switch state={webSearchEnabled} />
					</div>
				</button>
			</Tooltip>
		{/if}

		{#if showCodeInterpreterButton}
			<Tooltip content={$i18n.t('Execute code for analysis')} placement="top-start">
				<button
					class="flex w-full justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
					role="menuitemcheckbox"
					aria-checked={codeInterpreterEnabled}
					on:click={() => {
						codeInterpreterEnabled = !codeInterpreterEnabled;
					}}
				>
					<div class="flex-1 truncate">
						<div class="flex flex-1 gap-2 items-center">
							<div class="shrink-0">
								<Terminal className="size-3.5" strokeWidth="1.75" />
							</div>

							<div class=" truncate">{$i18n.t('Code Interpreter')}</div>
						</div>
					</div>

					<div class=" shrink-0" inert>
						<Switch state={codeInterpreterEnabled} />
					</div>
				</button>
			</Tooltip>
		{/if}
	</div>
{:else if tab === 'tools' && tools}
	<div class="flex min-h-0 flex-col gap-0.5 overflow-hidden" in:fly={{ x: 20, duration: 150 }}>
		<div
			role="menu"
			class="flex shrink-0 items-center rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
		>
			<button
				role="menuitem"
				class="flex flex-1 min-w-0 justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl"
				on:click={() => {
					toolQuery = '';
					tab = '';
				}}
			>
				<ChevronLeft />

				<div class="flex items-center w-full justify-between">
					<div>
						{$i18n.t('Tools')}
						<span class="ms-0.5 text-base-500">{toolIds.length}</span>
					</div>
				</div>
			</button>

			{#if $user?.role === 'admin'}
				<Tooltip content={$i18n.t('Settings')} placement="top">
					<button
						type="button"
						aria-label={$i18n.t('Settings')}
						class="me-1.5 p-0.5 rounded-md text-base-400 hover:text-base-600 dark:text-base-500 dark:hover:text-base-300 transition"
						on:click|stopPropagation={() => {
							show = false;
							showSettings.set('admin:integrations');
						}}
					>
						<Cog6 className="size-3.5" />
					</button>
				</Tooltip>
			{/if}
		</div>

		<div class="sr-only" aria-live="polite" aria-atomic="true">
			{#if toolQuery.trim() && toolQuery === searchedToolQuery && tools !== null}
				{toolIds.length === 0
					? $i18n.t('No tools found')
					: toolIds.length === 1
						? $i18n.t('1 item')
						: $i18n.t('{{count}} items', { count: toolIds.length })}
			{/if}
		</div>
		<SearchInput bind:value={toolQuery} placeholder={$i18n.t('Search tools')} />

		<div
			role={toolIds.length ? 'menu' : undefined}
			aria-label={$i18n.t('Tools')}
			class="min-h-0 flex-1 overflow-y-auto overflow-x-hidden scrollbar-thin"
		>
			{#if toolIds.length === 0}
				<div class="text-center text-xs text-base-500 py-3">{$i18n.t('No tools found')}</div>
			{:else}
				<div class="flex flex-col gap-0.5">
					{#each toolGroups as [label, ids]}
						{#if toolGroups.length > 1}
							<div class="truncate px-2 pt-1.5 pb-0.5 text-xs text-base-400 dark:text-base-500">
								{label}
							</div>
						{/if}
						{#each ids as toolId}
							<div
								class="relative flex w-full justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40 has-[[role^=menuitem]:focus-visible]:outline-2 has-[[role^=menuitem]:focus-visible]:-outline-offset-2 has-[[role^=menuitem]:focus-visible]:outline-blue-500"
								role="presentation"
								on:click={async (e) => {
									await toggleTool(toolId, e);
								}}
							>
								{#if !(tools?.[toolId]?.authenticated ?? true)}
									<!-- make it slighly darker and not clickable -->
									<div class="absolute inset-0 opacity-50 rounded-xl cursor-pointer z-10"></div>
								{/if}
								<button
									type="button"
									class="flex-1 truncate text-start cursor-pointer focus-visible:outline-none!"
									role={(tools?.[toolId]?.authenticated ?? true) ? 'menuitemcheckbox' : 'menuitem'}
									aria-checked={(tools?.[toolId]?.authenticated ?? true)
										? selectedToolIds.includes(toolId)
										: undefined}
								>
									<div class="flex flex-1 gap-2 items-center">
										<Tooltip
											content={resolveLocalizedResource(tools?.[toolId], $i18n.language, 'name')}
											placement="top"
											className="flex shrink-0"
										>
											<div class="shrink-0">
												{#if tools?.[toolId]?.meta?.profile_image_url}
													<img
														src={tools[toolId].meta.profile_image_url.startsWith('/')
															? `${WEBUI_BASE_URL}${tools[toolId].meta.profile_image_url}`
															: tools[toolId].meta.profile_image_url}
														alt=""
														class="size-4 rounded object-cover"
													/>
												{:else}
													<Wrench />
												{/if}
											</div>
										</Tooltip>
										<Tooltip
											content={resolveLocalizedResource(
												tools?.[toolId],
												$i18n.language,
												'description'
											)}
											placement="top-start"
											className="flex min-w-0"
										>
											<div class=" truncate">
												{resolveLocalizedResource(tools?.[toolId], $i18n.language, 'name')}
											</div>
										</Tooltip>
									</div>
								</button>

								{#if tools?.[toolId]?.authenticated === true && toolId.startsWith('server:mcp:')}
									<div class="shrink-0">
										<Tooltip content={$i18n.t('Disconnect OAuth')}>
											<button
												aria-label={$i18n.t('Disconnect OAuth')}
												class="self-center w-fit text-sm text-base-600 dark:text-base-400 hover:text-base-700 dark:hover:text-base-300 transition rounded-full"
												type="button"
												on:click={async (e) => {
													e.stopPropagation();
													e.preventDefault();

													const parts = toolId.split(':');
													const serverId = parts.at(-1) ?? toolId;
													const provider = `mcp:${serverId}`;

													try {
														await deleteOAuthSession(getAccessToken(), provider);
														toast.success($i18n.t('OAuth session disconnected'));

														// Refresh tools to update authenticated state
														_tools.set(await getTools(getAccessToken()));
														selectedToolIds = selectedToolIds.filter((id) => id !== toolId);
														await init();
													} catch (err) {
														toast.error(err ?? $i18n.t('Failed to disconnect'));
													}
												}}
											>
												<LinkSlash className="size-3.5" />
											</button>
										</Tooltip>
									</div>
								{/if}

								{#if tools?.[toolId]?.has_user_valves && ($user?.role === 'admin' || ($user?.permissions?.chat?.valves ?? true))}
									<div class=" shrink-0">
										<Tooltip content={$i18n.t('Valves')}>
											<button
												aria-label={$i18n.t('Valves')}
												class="self-center w-fit text-sm text-base-600 dark:text-base-400 hover:text-base-700 dark:hover:text-base-300 transition rounded-full"
												type="button"
												on:click={(e) => {
													e.stopPropagation();
													e.preventDefault();
													onShowValves({
														type: 'tool',
														id: toolId
													});
												}}
											>
												<Knobs />
											</button>
										</Tooltip>
									</div>
								{/if}

								<div class=" shrink-0" inert>
									<Switch state={selectedToolIds.includes(toolId)} />
								</div>
							</div>
						{/each}
					{/each}
				</div>
			{/if}
		</div>
	</div>
{:else if tab === 'skills' && skills}
	<div class="flex min-h-0 flex-col gap-0.5 overflow-hidden" in:fly={{ x: 20, duration: 150 }}>
		<div role="menu" class="shrink-0">
			<button
				role="menuitem"
				class="flex w-full shrink-0 justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
				on:click={() => {
					skillQuery = '';
					tab = '';
				}}
			>
				<ChevronLeft />

				<div class="flex items-center w-full justify-between">
					<div>
						{$i18n.t('Skills')}
						<span class="ms-0.5 text-base-500">{skillIds.length}</span>
					</div>
				</div>
			</button>
		</div>

		<div class="sr-only" aria-live="polite" aria-atomic="true">
			{#if skillQuery.trim() && skillQuery === searchedSkillQuery && skills !== null}
				{skillIds.length === 0
					? $i18n.t('No skills found')
					: skillIds.length === 1
						? $i18n.t('1 item')
						: $i18n.t('{{count}} items', { count: skillIds.length })}
			{/if}
		</div>
		<SearchInput bind:value={skillQuery} placeholder={$i18n.t('Search skills')} />

		<div
			role={skillIds.length ? 'menu' : undefined}
			aria-label={$i18n.t('Skills')}
			class="min-h-0 flex-1 overflow-y-auto overflow-x-hidden scrollbar-thin"
		>
			{#if skillIds.length === 0}
				<div class="text-center text-xs text-base-500 py-3">{$i18n.t('No skills found')}</div>
			{:else}
				<div class="flex flex-col gap-0.5">
					{#each skillGroups as [label, ids]}
						{#if skillGroups.length > 1 || isMachine(skills?.[ids[0]]?.source)}
							<div class="truncate px-2 pt-1.5 pb-0.5 text-xs text-base-400 dark:text-base-500">
								{label}
							</div>
						{/if}
						{#each ids as skillId}
							<button
								class="relative flex w-full justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
								role="menuitemcheckbox"
								aria-checked={selectedSkillIds.includes(skillId)}
								on:click={async () => {
									await toggleSkill(skillId);
								}}
							>
								<div class="flex-1 truncate">
									<div class="flex flex-1 gap-2 items-center">
										<Tooltip
											content={resolveLocalizedResource(skills?.[skillId], $i18n.language, 'name')}
											placement="top"
											className="flex shrink-0"
										>
											<div class="shrink-0">
												<Cube className="size-3.5" strokeWidth="1.75" />
											</div>
										</Tooltip>
										<Tooltip
											content={resolveLocalizedResource(
												skills?.[skillId],
												$i18n.language,
												'description'
											)}
											placement="top-start"
											className="flex min-w-0"
										>
											<div class=" truncate">
												{resolveLocalizedResource(skills?.[skillId], $i18n.language, 'name')}
											</div>
										</Tooltip>
									</div>
								</div>

								<div class=" shrink-0" inert>
									<Switch state={selectedSkillIds.includes(skillId)} />
								</div>
							</button>
						{/each}
					{/each}
				</div>
			{/if}
		</div>
	</div>
{:else if tab === 'image'}
	<div class="flex min-h-0 flex-col gap-0.5 overflow-hidden" in:fly={{ x: 20, duration: 150 }}>
		<div role="menu" class="shrink-0">
			<button
				role="menuitem"
				class="flex w-full shrink-0 justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
				on:click={() => {
					imageModelQuery = '';
					tab = '';
				}}
			>
				<ChevronLeft />

				<div class="flex items-center w-full justify-between">
					<div>
						{$i18n.t('Image model')}
						<span class="ms-0.5 text-base-500">{imageModelOptions.length}</span>
					</div>
				</div>
			</button>
		</div>

		<div class="sr-only" aria-live="polite" aria-atomic="true">
			{#if imageModelQuery.trim()}
				{imageModelGroups.reduce((n, [, models]) => n + models.length, 0) === 0
					? $i18n.t('No image models found')
					: imageModelGroups.reduce((n, [, models]) => n + models.length, 0) === 1
						? $i18n.t('1 item')
						: $i18n.t('{{count}} items', {
								count: imageModelGroups.reduce((n, [, models]) => n + models.length, 0)
							})}
			{/if}
		</div>
		{#if imageModelOptions.length > 6}
			<SearchInput bind:value={imageModelQuery} placeholder={$i18n.t('Search image models')} />
		{/if}

		<div class="min-h-0 flex-1 overflow-y-auto overflow-x-hidden scrollbar-thin">
			<div
				class="flex flex-col gap-0.5"
				role={imageModelGroups.length || !imageModelQuery.trim() ? 'menu' : 'group'}
				aria-label={$i18n.t('Image model')}
			>
				{#if !imageModelQuery.trim()}
					<button
						type="button"
						role="menuitemradio"
						aria-checked={!selectedImageModelId}
						class="flex w-full justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
						on:click={() => {
							selectedImageModelId = '';
							imageGenerationEnabled = true;
							tab = '';
						}}
					>
						<div class="truncate">{$i18n.t('Default')}</div>
						{#if !selectedImageModelId}
							<Check className="size-3.5 shrink-0" strokeWidth="2" />
						{/if}
					</button>
				{/if}

				{#each imageModelGroups as [label, models] (label)}
					{#if imageModelGroups.length > 1}
						<div class="truncate px-2 pt-1.5 pb-0.5 text-xs text-base-400 dark:text-base-500">
							{label}
						</div>
					{/if}

					{#each models as model (model.id)}
						<button
							type="button"
							role="menuitemradio"
							aria-checked={selectedImageModelId === model.id}
							class="flex w-full justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
							on:click={() => {
								selectedImageModelId = model.id;
								imageGenerationEnabled = true;
								imageModelQuery = '';
								tab = '';
							}}
						>
							<div class="flex min-w-0 items-center gap-2">
								<div class="truncate">{model.name}</div>
								<div class="shrink-0 text-xs text-base-400 dark:text-base-500">
									{#if model.image_generation && model.image_edit}
										{$i18n.t('Generate and edit')}
									{:else if model.image_edit}
										{$i18n.t('Edit only')}
									{/if}
								</div>
							</div>

							{#if selectedImageModelId === model.id}
								<Check className="size-3.5 shrink-0" strokeWidth="2" />
							{/if}
						</button>
					{/each}
				{:else}
					<div class="text-center text-xs text-base-500 py-3">
						{$i18n.t('No image models found')}
					</div>
				{/each}
			</div>
		</div>
	</div>
{:else if tab === 'video'}
	<div class="flex min-h-0 flex-col gap-0.5 overflow-hidden" in:fly={{ x: 20, duration: 150 }}>
		<div role="menu" class="shrink-0">
			<button
				role="menuitem"
				class="flex w-full shrink-0 justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
				on:click={() => {
					videoModelQuery = '';
					tab = '';
				}}
			>
				<ChevronLeft />

				<div class="flex items-center w-full justify-between">
					<div>
						{$i18n.t('Video model')}
						<span class="ms-0.5 text-base-500">{videoModelOptions.length}</span>
					</div>
				</div>
			</button>
		</div>

		{#if videoModelOptions.length > 6}
			<SearchInput bind:value={videoModelQuery} placeholder={$i18n.t('Search video models')} />
		{/if}

		<div class="min-h-0 flex-1 overflow-y-auto overflow-x-hidden scrollbar-thin">
			<div
				class="flex flex-col gap-0.5"
				role={videoModelGroups.length || !videoModelQuery.trim() ? 'menu' : 'group'}
				aria-label={$i18n.t('Video model')}
			>
				{#if !videoModelQuery.trim()}
					<button
						type="button"
						role="menuitemradio"
						aria-checked={!selectedVideoModelId}
						class="flex w-full justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
						on:click={() => {
							selectedVideoModelId = '';
							videoGenerationEnabled = true;
							tab = '';
						}}
					>
						<div class="truncate">{$i18n.t('Default')}</div>
						{#if !selectedVideoModelId}
							<Check className="size-3.5 shrink-0" strokeWidth="2" />
						{/if}
					</button>
				{/if}

				{#each videoModelGroups as [label, models] (label)}
					{#if videoModelGroups.length > 1}
						<div class="truncate px-2 pt-1.5 pb-0.5 text-xs text-base-400 dark:text-base-500">
							{label}
						</div>
					{/if}

					{#each models as model (model.id)}
						<button
							type="button"
							role="menuitemradio"
							aria-checked={selectedVideoModelId === model.id}
							class="flex w-full justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
							on:click={() => {
								selectedVideoModelId = model.id;
								videoGenerationEnabled = true;
								videoModelQuery = '';
								tab = '';
							}}
						>
							<div class="flex min-w-0 items-center gap-2">
								<div class="truncate">{model.name}</div>
							</div>

							{#if selectedVideoModelId === model.id}
								<Check className="size-3.5 shrink-0" strokeWidth="2" />
							{/if}
						</button>
					{/each}
				{:else}
					<div class="text-center text-xs text-base-500 py-3">
						{$i18n.t('No video models found')}
					</div>
				{/each}
			</div>
		</div>
	</div>
{/if}
