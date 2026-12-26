<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	export let modelId: string | null = null;
	import { resolveLocalizedResource } from '$lib/utils/localizedContent';
	import { getContext, onDestroy } from 'svelte';
	import type { Readable, Writable } from 'svelte/store';
	import { getPrompts } from '$lib/apis/prompts';
	import { getSkillItems } from '$lib/apis/skills';
	import { listMachineSkills, resolveMachineTarget, type MachineSkill } from '$lib/apis/machines';
	import { user, settings, machines, selectedFolder, visibleControls } from '$lib/stores';
	import { folderSessionId } from '$lib/utils/chatId';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import ChatBubbleDotted from '$lib/components/icons/ChatBubbleDotted.svelte';
	import ChatBubbleDottedChecked from '$lib/components/icons/ChatBubbleDottedChecked.svelte';
	import Cube from '$lib/components/icons/Cube.svelte';
	import Knobs from '$lib/components/icons/Knobs.svelte';
	import Annotation from '$lib/components/icons/Annotation.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import Sparkles from '$lib/components/icons/Sparkles.svelte';
	import Mic from '$lib/components/icons/Mic.svelte';
	import { getChatContext } from '$lib/components/chat/context';

	const { chatId } = getChatContext();

	const i18n: any = getContext('i18n');

	export let query = '';
	export let selectedMachineId: Readable<string | null>;
	export let machineSkills: Writable<any[]>;
	export let onSelect = (e) => {};
	export let canCompact = false;
	export let canCompare = false;
	export let compactDisabled = false;
	export let canStatus = false;
	export let canComments = false;
	export let canRecord = false;
	export let canSide = false;
	export let canFork = false;
	export let forkDisabled = false;
	export let canTemporary = false;
	export let temporaryEnabled = false;
	export let hasChatContent = false;
	export let canCreateSkill: boolean = false;
	export let contextPercent = 0;
	export let contextHasThreshold = false;

	let selectedIdx = 0;
	export let filteredItems = [];

	let prompts = [];
	let skills = [];
	let searchDebounceTimer: ReturnType<typeof setTimeout>;

	$: contextCirclePercent = contextHasThreshold
		? Math.min(Math.max(0, Math.round(contextPercent)), 100)
		: 0;
	$: contextCircleOffset = 50.27 * (1 - contextCirclePercent / 100);

	$: commandItems = [
		...(canSide && ['side', 'btw'].some((name) => name.startsWith(query.toLowerCase()))
			? [{ type: 'command', data: { id: 'side' } }]
			: []),
		...(canTemporary && 'temporary'.startsWith(query.toLowerCase())
			? [{ type: 'command', data: { id: 'temporary' } }]
			: []),
		...(canCompact && 'compact'.startsWith(query.toLowerCase())
			? [{ type: 'command', data: { id: 'compact' } }]
			: []),
		...(canFork && $visibleControls['chat.fork'] && 'fork'.startsWith(query.toLowerCase())
			? [{ type: 'command', data: { id: 'fork' } }]
			: []),
		...(canStatus && $visibleControls['chat.status'] && 'status'.startsWith(query.toLowerCase())
			? [{ type: 'command', data: { id: 'status' } }]
			: []),
		...(canComments && 'comments'.startsWith(query.toLowerCase())
			? [{ type: 'command', data: { id: 'comments' } }]
			: []),
		...(canRecord && 'record'.startsWith(query.toLowerCase())
			? [{ type: 'command', data: { id: 'record' } }]
			: []),
		...($visibleControls['chat.model_command'] && 'model'.startsWith(query.toLowerCase())
			? [{ type: 'command', data: { id: 'model' } }]
			: []),
		...($visibleControls['chat.settings_command'] && 'settings'.startsWith(query.toLowerCase())
			? [{ type: 'command', data: { id: 'settings' } }]
			: []),
		...(canCompare && $visibleControls['chat.compare'] && 'compare'.startsWith(query.toLowerCase())
			? [{ type: 'command', data: { id: 'compare' } }]
			: []),
		...(hasChatContent &&
		canCreateSkill &&
		($user?.role === 'admin' || $user?.permissions?.workspace?.skills) &&
		'skills:create'.startsWith(query.toLowerCase())
			? [{ type: 'command', data: { id: 'skills:create' } }]
			: [])
	];

	$: filteredPrompts = prompts
		.filter((p) => p.command.toLowerCase().includes(query.toLowerCase()))
		.sort((a, b) => a.name.localeCompare(b.name));

	$: filteredItems = [
		...commandItems,
		...filteredPrompts.map((data) => ({ type: 'prompt', data })),
		...skills.map((data) => ({ type: 'skill', data }))
	];

	$: if (query) {
		selectedIdx = 0;
	}

	$: selectedIdx = Math.min(selectedIdx, Math.max(filteredItems.length - 1, 0));

	$: if (query !== undefined) {
		clearTimeout(searchDebounceTimer);
		searchDebounceTimer = setTimeout(() => {
			getItems();
		}, 200);
	}

	onDestroy(() => {
		clearTimeout(searchDebounceTimer);
	});

	const getMachineItems = async (query = ''): Promise<MachineSkill[]> => {
		const target = resolveMachineTarget($selectedMachineId, $machines ?? [], getAccessToken(), {
			chatId:
				$chatId ||
				($selectedFolder?.id && $user?.id ? folderSessionId($selectedFolder.id, $user.id) : null),
			modelId: modelId
		});
		const items = await listMachineSkills(target).catch(() => []);
		machineSkills.set(items);
		const q = query.trim().toLowerCase();
		return q
			? items.filter((skill) => `${skill.name} ${skill.description}`.toLowerCase().includes(q))
			: items;
	};

	const getItems = async () => {
		const [promptRes, skillRes, machineItems] = await Promise.all([
			getPrompts(getAccessToken()).catch(() => null),
			getSkillItems(getAccessToken(), query).catch(() => null),
			getMachineItems(query)
		]);

		if (promptRes) {
			prompts = promptRes;
		}

		skills = [...(skillRes?.items ?? []), ...machineItems];
	};

	export const selectUp = () => {
		selectedIdx = Math.max(0, selectedIdx - 1);
	};

	export const selectDown = () => {
		selectedIdx = Math.min(selectedIdx + 1, filteredItems.length - 1);
	};

	export const select = async () => {
		const item = filteredItems[selectedIdx];
		if (item?.type === 'command' && item.data?.id === 'compact' && compactDisabled) {
			return;
		}
		if (item?.type === 'command' && item.data?.id === 'fork' && forkDisabled) {
			return;
		}
		if (item) {
			onSelect(item);
		}
	};

	const escapeTooltipText = (value = '') =>
		String(value)
			.replaceAll('&', '&amp;')
			.replaceAll('<', '&lt;')
			.replaceAll('>', '&gt;')
			.replaceAll('"', '&quot;')
			.replaceAll("'", '&#39;');

	const getSkillTooltipContent = (skill) => {
		const name = escapeTooltipText(resolveLocalizedResource(skill, $i18n.language));
		const description = escapeTooltipText(
			resolveLocalizedResource(skill, $i18n.language, 'description')
		);

		return `<div class="max-w-80 whitespace-normal text-start leading-snug">
			<span class="break-words font-normal">${name}</span>${description ? `: <span class="break-words opacity-80">${description}</span>` : ''}
		</div>`;
	};
</script>

{#if commandItems.length > 0}
	<div class="app-muted mb-0.5 px-2 pt-1 pb-0.5 text-[0.625rem] leading-none">
		{$i18n.t('Commands')}
	</div>

	{#each commandItems as item, commandIdx}
		{#if item.data.id === 'temporary'}
			<Tooltip content={$i18n.t('Toggle temporary chat for this new chat.')} placement="top">
				<button
					type="button"
					aria-label={$i18n.t('Temporary: toggle temporary chat for this new chat.')}
					class="slash-command-row flex items-center gap-2 w-full h-6 px-2 rounded-xl text-[0.8125rem] text-start transition-colors duration-75 hover:bg-base-50/40 dark:hover:bg-base-800/40
						{commandIdx === selectedIdx ? 'app-interactive-active selected-command-option-button' : ''}"
					on:mousedown={(e) => e.preventDefault()}
					on:click={() => {
						onSelect(item);
					}}
					on:mouseenter={() => {
						selectedIdx = commandIdx;
					}}
					on:focus={() => {}}
					data-selected={commandIdx === selectedIdx}
				>
					<span class="app-icon-muted flex items-center justify-center w-4 shrink-0">
						{#if temporaryEnabled}
							<ChatBubbleDottedChecked className="size-3.5" strokeWidth="1.6" />
						{:else}
							<ChatBubbleDotted className="size-3.5" strokeWidth="1.6" />
						{/if}
					</span>
					<span class="flex-1 min-w-0 flex items-center gap-2 overflow-hidden">
						<span class="min-w-0 flex-1 truncate">{$i18n.t('Temporary')}</span>
						<span class="app-muted max-w-24 shrink-0 truncate text-[0.625rem]">
							{temporaryEnabled ? $i18n.t('On') : $i18n.t('Off')}
						</span>
					</span>
				</button>
			</Tooltip>
		{:else if item.data.id === 'compact'}
			<Tooltip
				content={$i18n.t('Shorten older messages so this chat can keep going.')}
				placement="top"
			>
				<button
					type="button"
					aria-label={$i18n.t('Compact: shorten older messages so this chat can keep going.')}
					class="slash-command-row flex items-center gap-2 w-full h-6 px-2 rounded-xl text-[0.8125rem] text-start transition-colors duration-75 hover:bg-base-50/40 dark:hover:bg-base-800/40
						{commandIdx === selectedIdx
						? 'app-interactive-active selected-command-option-button'
						: ''} disabled:opacity-50"
					disabled={compactDisabled}
					on:mousedown={(e) => e.preventDefault()}
					on:click={() => {
						if (!compactDisabled) {
							onSelect(item);
						}
					}}
					on:mouseenter={() => {
						selectedIdx = commandIdx;
					}}
					on:focus={() => {}}
					data-selected={commandIdx === selectedIdx}
				>
					<span class="app-icon-muted flex items-center justify-center w-4 shrink-0">
						{#if contextHasThreshold}
							<svg class="size-3.5 -rotate-90" viewBox="0 0 20 20" aria-hidden="true">
								<circle
									cx="10"
									cy="10"
									r="8"
									fill="none"
									stroke="currentColor"
									stroke-width="2"
									class="opacity-20"
								/>
								<circle
									cx="10"
									cy="10"
									r="8"
									fill="none"
									stroke="currentColor"
									stroke-width="2"
									stroke-linecap="round"
									stroke-dasharray="50.27"
									style={`stroke-dashoffset: ${contextCircleOffset};`}
								/>
							</svg>
						{/if}
					</span>
					<span class="flex-1 min-w-0 flex items-center gap-2 overflow-hidden">
						<span class="min-w-0 flex-1 truncate">{$i18n.t('Compact')}</span>
						{#if contextHasThreshold}
							<span class="app-muted max-w-24 shrink-0 truncate text-[0.625rem]">
								{$i18n.t('{{percent}}% full', { percent: contextCirclePercent })}
							</span>
						{/if}
					</span>
				</button>
			</Tooltip>
		{:else if item.data.id === 'fork'}
			<Tooltip content={$i18n.t('Fork the current chat branch into a new chat.')} placement="top">
				<button
					type="button"
					aria-label={$i18n.t('Fork: fork the current chat branch into a new chat.')}
					class="slash-command-row flex items-center gap-2 w-full h-6 px-2 rounded-xl text-[0.8125rem] text-start transition-colors duration-75 hover:bg-base-50/40 dark:hover:bg-base-800/40
						{commandIdx === selectedIdx
						? 'app-interactive-active selected-command-option-button'
						: ''} disabled:opacity-50"
					disabled={forkDisabled}
					on:mousedown={(e) => e.preventDefault()}
					on:click={() => {
						if (!forkDisabled) {
							onSelect(item);
						}
					}}
					on:mouseenter={() => {
						selectedIdx = commandIdx;
					}}
					on:focus={() => {}}
					data-selected={commandIdx === selectedIdx}
				>
					<span class="app-icon-muted flex items-center justify-center w-4 shrink-0">
						<svg
							class="size-3.5"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="1.8"
							stroke-linecap="round"
							stroke-linejoin="round"
							aria-hidden="true"
						>
							<path d="M4 12H9" />
							<path d="M9 12C12.5 12 12.5 7 16 7H20" />
							<path d="M17 4L20 7L17 10" />
							<path d="M9 12C12.5 12 12.5 17 16 17H20" />
							<path d="M17 14L20 17L17 20" />
						</svg>
					</span>
					<span class="flex-1 min-w-0 flex items-center gap-2 overflow-hidden">
						<span class="min-w-0 flex-1 truncate">{$i18n.t('Fork')}</span>
						<span class="app-muted max-w-24 shrink-0 truncate text-[0.625rem]">
							{$i18n.t('Current branch')}
						</span>
					</span>
				</button>
			</Tooltip>
		{:else if item.data.id === 'status'}
			<Tooltip content={$i18n.t('Check what is running in this chat.')} placement="top">
				<button
					type="button"
					aria-label={$i18n.t('Status: check what is running in this chat.')}
					class="slash-command-row flex items-center gap-2 w-full h-6 px-2 rounded-xl text-[0.8125rem] text-start transition-colors duration-75 hover:bg-base-50/40 dark:hover:bg-base-800/40
						{commandIdx === selectedIdx ? 'app-interactive-active selected-command-option-button' : ''}"
					on:mousedown={(e) => e.preventDefault()}
					on:click={() => {
						onSelect(item);
					}}
					on:mouseenter={() => {
						selectedIdx = commandIdx;
					}}
					on:focus={() => {}}
					data-selected={commandIdx === selectedIdx}
				>
					<span class="app-icon-muted flex items-center justify-center w-4 shrink-0">
						<svg
							class="size-3.5"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="1.75"
							stroke-linecap="round"
							stroke-linejoin="round"
							aria-hidden="true"
						>
							<path d="M12 14l4-4" />
							<path d="M3.34 19a10 10 0 1 1 17.32 0" />
						</svg>
					</span>
					<span class="flex-1 min-w-0 flex items-center gap-2 overflow-hidden">
						<span class="min-w-0 flex-1 truncate">{$i18n.t('Status')}</span>
						<span class="app-muted max-w-24 shrink-0 truncate text-[0.625rem]">
							{$i18n.t('Check what is running in this chat.')}
						</span>
					</span>
				</button>
			</Tooltip>
		{:else if item.data.id === 'comments' || item.data.id === 'side' || item.data.id === 'record'}
			<button
				type="button"
				aria-label={item.data.id === 'side'
					? $i18n.t('Side chat')
					: item.data.id === 'record'
						? $i18n.t('Record')
						: $i18n.t('Comments')}
				class="slash-command-row flex items-center gap-2 w-full h-6 px-2 rounded-xl text-[0.8125rem] text-start transition-colors duration-75 hover:bg-base-50/40 dark:hover:bg-base-800/40
					{commandIdx === selectedIdx ? 'app-interactive-active selected-command-option-button' : ''}"
				on:mousedown={(e) => e.preventDefault()}
				on:click={() => onSelect(item)}
				on:mouseenter={() => (selectedIdx = commandIdx)}
				on:focus={() => {}}
				data-selected={commandIdx === selectedIdx}
			>
				<span class="app-icon-muted flex items-center justify-center w-4 shrink-0">
					{#if item.data.id === 'side'}
						<Icon name="chat-lines" class="size-3.5" />
					{:else if item.data.id === 'record'}
						<Mic className="size-3.5" />
					{:else}
						<Annotation className="size-3.5" />
					{/if}
				</span>
				<span class="flex-1 min-w-0 flex items-center gap-2 overflow-hidden">
					<span class="min-w-0 flex-1 truncate"
						>{item.data.id === 'side'
							? $i18n.t('Side chat')
							: item.data.id === 'record'
								? $i18n.t('Record')
								: $i18n.t('Comments')}</span
					>
					<span class="app-muted max-w-24 shrink-0 truncate text-[0.625rem]">/{item.data.id}</span>
				</span>
			</button>
		{:else if item.data.id === 'model'}
			<Tooltip content={$i18n.t('Show or switch the current model.')} placement="top">
				<button
					type="button"
					aria-label={$i18n.t('Model: show or switch the current model.')}
					class="slash-command-row flex items-center gap-2 w-full h-6 px-2 rounded-xl text-[0.8125rem] text-start transition-colors duration-75 hover:bg-base-50/40 dark:hover:bg-base-800/40
						{commandIdx === selectedIdx ? 'app-interactive-active selected-command-option-button' : ''}"
					on:mousedown={(e) => e.preventDefault()}
					on:click={() => {
						onSelect(item);
					}}
					on:mouseenter={() => {
						selectedIdx = commandIdx;
					}}
					on:focus={() => {}}
					data-selected={commandIdx === selectedIdx}
				>
					<span class="app-icon-muted flex items-center justify-center w-4 shrink-0">
						<Sparkles className="size-3.5" />
					</span>
					<span class="flex-1 min-w-0 flex items-center gap-2 overflow-hidden">
						<span class="min-w-0 flex-1 truncate">{$i18n.t('Model')}</span>
						<span class="app-muted max-w-24 shrink-0 truncate text-[0.625rem]">/model</span>
					</span>
				</button>
			</Tooltip>
		{:else if item.data.id === 'compare'}
			<button
				type="button"
				aria-label={$i18n.t('Compare text')}
				class="slash-command-row flex items-center gap-2 w-full h-6 px-2 rounded-xl text-[0.8125rem] text-start transition-colors duration-75 hover:bg-base-50/40 dark:hover:bg-base-800/40
					{commandIdx === selectedIdx ? 'app-interactive-active selected-command-option-button' : ''}"
				on:mousedown={(e) => e.preventDefault()}
				on:click={() => onSelect(item)}
				on:mouseenter={() => (selectedIdx = commandIdx)}
				on:focus={() => {}}
				data-selected={commandIdx === selectedIdx}
			>
				<span class="app-icon-muted flex items-center justify-center w-4 shrink-0">
					<svg
						class="size-3.5"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="1.5"
						stroke-linecap="round"
						stroke-linejoin="round"
						aria-hidden="true"
					>
						<rect x="3" y="4" width="18" height="16" rx="2" />
						<path d="M12 4v16M5.5 12h4M14.5 12h4M16.5 10v4" />
					</svg>
				</span>
				<span class="flex-1 min-w-0 flex items-center gap-2 overflow-hidden">
					<span class="min-w-0 flex-1 truncate">{$i18n.t('Compare text')}</span>
					<span class="app-muted max-w-24 shrink-0 truncate text-[0.625rem]">/compare</span>
				</span>
			</button>
		{:else if item.data.id === 'skills:create'}
			<Tooltip content={$i18n.t('Create a reusable machine skill from this chat.')} placement="top">
				<button
					type="button"
					aria-label={$i18n.t('Create skill: create a reusable machine skill from this chat.')}
					class="slash-command-row flex items-center gap-2 w-full h-6 px-2 rounded-xl text-[0.8125rem] text-start transition-colors duration-75 hover:bg-base-50/40 dark:hover:bg-base-800/40
						{commandIdx === selectedIdx ? 'app-interactive-active selected-command-option-button' : ''}"
					on:mousedown={(e) => e.preventDefault()}
					on:click={() => {
						onSelect(item);
					}}
					on:mouseenter={() => {
						selectedIdx = commandIdx;
					}}
					on:focus={() => {}}
					data-selected={commandIdx === selectedIdx}
				>
					<span class="app-icon-muted flex items-center justify-center w-4 shrink-0">
						<Plus className="size-3.5" />
					</span>
					<span class="flex-1 min-w-0 flex items-center gap-2 overflow-hidden">
						<span class="min-w-0 flex-1 truncate">{$i18n.t('Create skill')}</span>
						<span class="app-muted max-w-24 shrink-0 truncate text-[0.625rem]">/skills:create</span>
					</span>
				</button>
			</Tooltip>
		{:else if item.data.id === 'settings'}
			<Tooltip content={$i18n.t('Open settings.')} placement="top">
				<button
					type="button"
					aria-label={$i18n.t('Settings: open settings.')}
					class="slash-command-row flex items-center gap-2 w-full h-6 px-2 rounded-xl text-[0.8125rem] text-start transition-colors duration-75 hover:bg-base-50/40 dark:hover:bg-base-800/40
						{commandIdx === selectedIdx ? 'app-interactive-active selected-command-option-button' : ''}"
					on:mousedown={(e) => e.preventDefault()}
					on:click={() => {
						onSelect(item);
					}}
					on:mouseenter={() => {
						selectedIdx = commandIdx;
					}}
					on:focus={() => {}}
					data-selected={commandIdx === selectedIdx}
				>
					<span class="app-icon-muted flex items-center justify-center w-4 shrink-0">
						<Knobs className="size-3.5" />
					</span>
					<span class="flex-1 min-w-0 flex items-center gap-2 overflow-hidden">
						<span class="min-w-0 flex-1 truncate">{$i18n.t('Settings')}</span>
						<span class="app-muted max-w-24 shrink-0 truncate text-[0.625rem]">/settings</span>
					</span>
				</button>
			</Tooltip>
		{/if}
	{/each}
{/if}

{#if filteredPrompts.length > 0}
	<div class="app-muted mb-0.5 px-2 pt-1 pb-0.5 text-[0.625rem] leading-none">
		{$i18n.t('Prompts')}
	</div>

	{#each filteredPrompts as promptItem, promptIdx}
		{@const itemIdx = commandItems.length + promptIdx}
		<Tooltip content={promptItem.name} placement="top-start">
			<button
				class="flex h-6 w-full items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] transition-colors duration-75 hover:bg-base-50/40 dark:hover:bg-base-800/40 {itemIdx ===
				selectedIdx
					? 'app-interactive-active selected-command-option-button'
					: ''}"
				type="button"
				on:click={() => {
					onSelect({ type: 'prompt', data: promptItem });
				}}
				on:mousemove={() => {
					selectedIdx = itemIdx;
				}}
				on:focus={() => {}}
				data-selected={itemIdx === selectedIdx}
			>
				<span class="min-w-0 flex-1 truncate font-normal">
					{promptItem.command}
				</span>

				<span class="app-muted max-w-24 shrink-0 truncate text-[0.625rem]">
					{promptItem.name}
				</span>
			</button>
		</Tooltip>
	{/each}
{/if}

{#if skills.length > 0}
	<div class="app-muted mb-0.5 px-2 pt-1 pb-0.5 text-[0.625rem] leading-none">
		{$i18n.t('Skills')}
	</div>

	{#each skills as skill, skillIdx}
		{@const itemIdx = commandItems.length + filteredPrompts.length + skillIdx}
		<Tooltip
			content={getSkillTooltipContent(skill)}
			allowHTML={true}
			placement="top-start"
			tippyOptions={{ maxWidth: '20rem' }}
		>
			<button
				class="flex h-6 w-full items-center rounded-xl px-2 text-start text-[0.8125rem] transition-colors duration-75 hover:bg-base-50/40 dark:hover:bg-base-800/40 {itemIdx ===
				selectedIdx
					? 'app-interactive-active selected-command-option-button'
					: ''}"
				type="button"
				on:click={() => {
					onSelect({ type: 'skill', data: skill });
				}}
				on:mousemove={() => {
					selectedIdx = itemIdx;
				}}
				on:focus={() => {}}
				data-selected={itemIdx === selectedIdx}
			>
				<div class="flex w-full min-w-0 items-center gap-2">
					<div class="app-icon-muted flex w-4 shrink-0 items-center justify-center">
						<Cube className="size-3.5" />
					</div>
					<div class="truncate min-w-0 flex-1">
						{resolveLocalizedResource(skill, $i18n.language)}
					</div>
					<div class="app-muted max-w-24 shrink-0 truncate text-[0.625rem]">
						{skill.source === 'machine' ? $i18n.t('Machine') : skill.id}
					</div>
				</div>
			</button>
		</Tooltip>
	{/each}
{/if}
